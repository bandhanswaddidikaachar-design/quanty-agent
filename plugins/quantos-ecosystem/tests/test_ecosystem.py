"""Tests for the quantos-ecosystem plugin (stdlib unittest, no network)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import types
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

import ecosystem_core as core  # noqa: E402
import ecosystem_tools as tools  # noqa: E402


class FakeTransport:
    def __init__(self, handler=None):
        self.calls = []
        self.handler = handler or self._default

    @staticmethod
    def _default(request, timeout):
        return 200, {"content-type": "application/json"}, b"{}"

    def __call__(self, request, timeout):
        headers = {str(k).lower(): str(v) for k, v in request.header_items()}
        body = request.data.decode("utf-8", "replace") if request.data else ""
        call = {
            "method": request.get_method(),
            "url": request.full_url,
            "headers": headers,
            "body": body,
        }
        self.calls.append(call)
        result = self.handler(call, timeout)
        if isinstance(result, Exception):
            raise result
        return result


class FakeResponse:
    def __init__(self, content=None, status_code=200, headers=None):
        self.content = content
        self.status_code = status_code
        self.headers = headers or {}


class FakeRouter:
    def __init__(self):
        self.routes = []

    def _add(self, method, path):
        def decorator(fn):
            self.routes.append(SimpleNamespace(path=path, methods={method}, endpoint=fn))
            return fn
        return decorator

    def get(self, path):
        return self._add("GET", path)

    def post(self, path):
        return self._add("POST", path)


def load_plugin_api(plugin_root: Path, module_name: str):
    if "fastapi" not in sys.modules:
        fake_fastapi = types.ModuleType("fastapi")
        fake_fastapi.APIRouter = FakeRouter
        fake_fastapi.Request = object
        fake_responses = types.ModuleType("fastapi.responses")

        class JSONResponse:
            def __init__(self, content=None, status_code=200, **kwargs):
                self.content = content
                self.status_code = status_code

        fake_responses.JSONResponse = JSONResponse
        fake_fastapi.responses = fake_responses
        sys.modules["fastapi"] = fake_fastapi
        sys.modules["fastapi.responses"] = fake_responses
    api_path = plugin_root / "dashboard" / "plugin_api.py"
    sys.modules.pop(module_name, None)
    import importlib.util

    spec = importlib.util.spec_from_file_location(module_name, api_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


class FakeRequest:
    def __init__(self, state=None, headers=None, query=None, body=None):
        self.state = state if state is not None else SimpleNamespace()
        self.headers = headers or {}
        self.query_params = query or {}
        self._body = body

    async def body(self):
        if self._body is None:
            return b""
        if isinstance(self._body, bytes):
            return self._body
        return json.dumps(self._body).encode("utf-8")


def verified_state(email="owner@quantrinity.in", provider="self-hosted"):
    session = SimpleNamespace(user_id="usr_1", email=email, provider=provider, access_token="sess_access_token_value")
    return SimpleNamespace(session=session)


def response_json(resp):
    if isinstance(resp, dict):
        return resp
    return resp.content


def response_status(resp):
    return getattr(resp, "status_code", 200)


class Sandbox:
    def __init__(self):
        self._saved = {}
        self._tmp = None

    def __enter__(self):
        self._tmp = tempfile.TemporaryDirectory()
        for key in list(os.environ):
            upper = key.upper()
            if upper.startswith("QUANT") or upper == "HERMES_HOME":
                self._saved[key] = os.environ.pop(key)
        os.environ["HERMES_HOME"] = self._tmp.name
        os.environ["QUANTOS_ECOSYSTEM_DATA_DIR"] = str(Path(self._tmp.name) / "data")
        core.reset_store_cache()
        return self

    def __exit__(self, exc_type, exc, tb):
        for key in list(os.environ):
            upper = key.upper()
            if upper.startswith("QUANT") or upper == "HERMES_HOME":
                os.environ.pop(key, None)
        os.environ.update(self._saved)
        core.reset_store_cache()
        if self._tmp is not None:
            self._tmp.cleanup()


class ExistingToolsTests(unittest.TestCase):
    def test_quantos_apps_lists_directory(self):
        with Sandbox():
            data = json.loads(tools.quantos_apps({}))
            self.assertTrue(data["ok"])
            names = [app["name"] for app in data["apps"]]
            self.assertIn("QuantMail", names)
            self.assertIn("QuantGit", names)
            tiers = [tier["tier"] for tier in data["model_tiers"]]
            self.assertEqual(tiers, ["Crust", "Mantle", "Core"])

    def test_quantgit_repos_and_issues(self):
        with Sandbox():
            def fake_request(url, headers=None, timeout=8.0, accept="application/json"):
                if "/repos/search" in url:
                    return {
                        "status": 200,
                        "data": {"ok": True, "data": [{"full_name": "quantadmin/Quant-Ecosystem", "name": "Quant-Ecosystem", "owner": {"login": "quantadmin"}, "description": "Eco", "private": True, "default_branch": "main", "updated_at": "2026-12-19T00:00:00Z"}]},
                        "text": "",
                        "error": None,
                    }
                if "/issues" in url:
                    return {
                        "status": 200,
                        "data": [
                            {"number": 1, "title": "Bug", "state": "open", "user": {"login": "quantadmin"}, "labels": [{"name": "p1"}], "html_url": "https://git.quantrinity.in/quantadmin/Quant-Ecosystem/issues/1"},
                            {"number": 2, "title": "PR", "state": "open", "pull_request": {"url": "x"}},
                        ],
                        "text": "",
                        "error": None,
                    }
                return {"status": 404, "data": None, "text": "not found", "error": None}

            with mock.patch.object(tools, "_request", side_effect=fake_request):
                repos = json.loads(tools.quantos_quantgit_repos({"limit": 5}))
                self.assertTrue(repos["ok"])
                self.assertEqual(repos["count"], 1)
                self.assertEqual(repos["repos"][0]["full_name"], "quantadmin/Quant-Ecosystem")
                issues = json.loads(tools.quantos_quantgit_issues({"owner": "quantadmin", "repo": "Quant-Ecosystem"}))
                self.assertTrue(issues["ok"])
                self.assertEqual(issues["count"], 1)
                self.assertEqual(issues["issues"][0]["number"], 1)

    def test_quantzing_feed_and_quantmail_status(self):
        with Sandbox():
            def fake_request(url, headers=None, timeout=8.0, accept="application/json"):
                if "getAuthorFeed" in url:
                    return {
                        "status": 200,
                        "data": {"feed": [{"post": {"uri": "at://x", "author": {"handle": "quantrinity.quantzing.com", "displayName": "Quantrinity"}, "record": {"text": "Hello", "createdAt": "2026-12-19T00:00:00Z"}, "indexedAt": "2026-12-19T00:00:00Z", "likeCount": 2}}]},
                        "text": "",
                        "error": None,
                    }
                if url.endswith("/health"):
                    return {
                        "status": 200,
                        "data": {"service": "quant-mail", "status": "ok", "version": "0.1.0", "stats": {"accounts": 1}, "timestamp": "2026-12-19T00:00:00Z"},
                        "text": "",
                        "error": None,
                    }
                return {"status": 404, "data": None, "text": "", "error": None}

            with mock.patch.object(tools, "_request", side_effect=fake_request):
                feed = json.loads(tools.quantos_quantzing_feed({"limit": 5}))
                self.assertTrue(feed["ok"])
                self.assertEqual(feed["posts"][0]["text"], "Hello")
                status = json.loads(tools.quantos_quantmail_status({}))
                self.assertTrue(status["ok"])
                self.assertEqual(status["status"], "ok")
                self.assertFalse(status["inbox"]["available"])

    def test_app_status_parallel(self):
        with Sandbox():
            def fake_request(url, headers=None, timeout=8.0, accept="application/json"):
                return {"status": 200, "data": {}, "text": "", "error": None}

            with mock.patch.object(tools, "_request", side_effect=fake_request):
                data = json.loads(tools.quantos_app_status({}))
                self.assertTrue(data["ok"])
                self.assertTrue(data["all_up"])
                self.assertEqual(data["total"], 7)


class ApprovalGateTests(unittest.TestCase):
    def test_send_email_requires_approval_and_executes_once(self):
        with Sandbox() as box:
            os.environ["QUANTMAIL_SESSION_TOKEN"] = "qm_secret_token_123456"
            transport = FakeTransport(lambda call, timeout: (200, {}, json.dumps({"id": "msg_1", "messageId": "msg_1"}).encode()))
            with mock.patch.object(core, "_transport", transport):
                first = json.loads(tools.quantmail_send_email({"to": "alice@example.com", "subject": "Hi", "body": "Hello"}))
                self.assertTrue(first["ok"])
                self.assertEqual(first["status"], "approval_required")
                self.assertIn("approval_id", first)
                self.assertIn("expires_at", first)
                self.assertEqual(len(transport.calls), 0)
                approval_id = first["approval_id"]
                executed = json.loads(tools.quantmail_send_email({"approval_id": approval_id}))
                self.assertTrue(executed["ok"])
                self.assertEqual(executed["status"], "approved")
                self.assertEqual(len(transport.calls), 1)
                call = transport.calls[0]
                self.assertEqual(call["method"], "POST")
                self.assertEqual(call["url"], "https://api.quantmail.in/v1/send")
                self.assertEqual(call["headers"].get("authorization"), "Bearer qm_secret_token_123456")
                body = json.loads(call["body"])
                self.assertEqual(body["to"], "alice@example.com")
                self.assertEqual(body["subject"], "Hi")
                replay = json.loads(tools.quantmail_send_email({"approval_id": approval_id}))
                self.assertFalse(replay["ok"])
                self.assertEqual(replay["status"], "conflict")
                self.assertEqual(len(transport.calls), 1)
                self.assertNotIn("qm_secret_token_123456", json.dumps(executed))

    def test_send_email_not_connected_without_token(self):
        with Sandbox():
            transport = FakeTransport()
            with mock.patch.object(core, "_transport", transport):
                result = json.loads(tools.quantmail_send_email({"to": "alice@example.com", "subject": "Hi"}))
                self.assertFalse(result["ok"])
                self.assertEqual(result["status"], "not_connected")
                self.assertEqual(len(transport.calls), 0)

    def test_expired_and_rejected_tickets(self):
        with Sandbox():
            os.environ["QUANTMAIL_SESSION_TOKEN"] = "qm_secret_token_123456"
            transport = FakeTransport(lambda call, timeout: (200, {}, b'{"id":"x"}'))
            store = core.get_store()
            with mock.patch.object(core, "_transport", transport):
                expired = store.create(
                    kind="quantmail_send",
                    action="quantmail_send_email",
                    title="Send",
                    summary="Send",
                    risk="high",
                    payload={"to": "a@example.com", "subject": "x", "body": ""},
                    ttl_seconds=-5,
                )
                res = store.approve_and_execute(expired["id"], actor="owner@quantrinity.in")
                self.assertFalse(res["ok"])
                self.assertEqual(res["status"], "expired")
                self.assertEqual(res["http_status"], 410)
                self.assertEqual(len(transport.calls), 0)

                pending = store.create(
                    kind="quantmail_send",
                    action="quantmail_send_email",
                    title="Send",
                    summary="Send",
                    risk="high",
                    payload={"to": "a@example.com", "subject": "x", "body": ""},
                )
                rejected = store.reject(pending["id"], actor="owner@quantrinity.in")
                self.assertTrue(rejected["ok"])
                self.assertEqual(rejected["status"], "rejected")
                after = store.approve_and_execute(pending["id"], actor="owner@quantrinity.in")
                self.assertEqual(after["status"], "conflict")
                self.assertEqual(after["http_status"], 409)
                self.assertEqual(len(transport.calls), 0)
                listed = store.list(include_all=True)
                statuses = {item["id"]: item["status"] for item in listed}
                self.assertEqual(statuses[pending["id"]], "rejected")

    def test_create_draft_and_issue_and_zing_gated(self):
        with Sandbox():
            os.environ["QUANTMAIL_SESSION_TOKEN"] = "qm_secret_token_123456"
            os.environ["QUANTGIT_TOKEN"] = "qg_secret_token_123456"
            os.environ["QUANTZING_ACCESS_TOKEN"] = "qz_secret_token_123456"
            transport = FakeTransport(lambda call, timeout: (201, {}, b'{"id":"ok1","number":7,"uri":"at://post/1"}'))
            with mock.patch.object(core, "_transport", transport):
                draft = json.loads(tools.quantmail_create_draft({"to": "a@example.com", "subject": "Draft", "body": "B"}))
                self.assertEqual(draft["status"], "approval_required")
                self.assertEqual(len(transport.calls), 0)
                draft_done = json.loads(tools.quantmail_create_draft({"approval_id": draft["approval_id"]}))
                self.assertTrue(draft_done["ok"])
                self.assertEqual(transport.calls[-1]["url"], "https://api.quantmail.in/v1/drafts")

                issue = json.loads(tools.quantgit_create_issue({"owner": "quantadmin", "repo": "Quant-Ecosystem", "title": "New issue", "body": "Body"}))
                self.assertEqual(issue["status"], "approval_required")
                issue_done = json.loads(tools.quantgit_create_issue({"approval_id": issue["approval_id"]}))
                self.assertTrue(issue_done["ok"])
                self.assertEqual(transport.calls[-1]["method"], "POST")
                self.assertIn("/api/v1/repos/quantadmin/Quant-Ecosystem/issues", transport.calls[-1]["url"])
                self.assertEqual(transport.calls[-1]["headers"].get("authorization"), "token qg_secret_token_123456")

                zing = json.loads(tools.quantzing_create_draft({"text": "Hello QuantZing"}))
                self.assertEqual(zing["status"], "approval_required")
                zing_done = json.loads(tools.quantzing_create_draft({"approval_id": zing["approval_id"]}))
                self.assertTrue(zing_done["ok"])
                self.assertTrue(transport.calls[-1]["url"].endswith("/xrpc/com.atproto.repo.createRecord"))
                zing_body = json.loads(transport.calls[-1]["body"])
                self.assertEqual(zing_body["collection"], "app.bsky.feed.post")
                self.assertEqual(zing_body["record"]["text"], "Hello QuantZing")

    def test_provider_error_redacts_tokens(self):
        with Sandbox():
            secret = "qm_secret_token_123456"
            os.environ["QUANTMAIL_SESSION_TOKEN"] = secret

            def handler(call, timeout):
                return 500, {}, json.dumps({"error": f"upstream echoed Bearer {secret}"}).encode()

            transport = FakeTransport(handler)
            with mock.patch.object(core, "_transport", transport):
                ticket = core.get_store().create(
                    kind="quantmail_send",
                    action="quantmail_send_email",
                    title="Send",
                    summary="Send",
                    risk="high",
                    payload={"to": "a@example.com", "subject": "x", "body": ""},
                )
                result = core.get_store().approve_and_execute(ticket["id"], actor="owner@quantrinity.in")
                serialized = json.dumps(result)
                self.assertFalse(result["ok"])
                self.assertNotIn(secret, serialized)
                audit = json.dumps(core.get_store().audit_log(50))
                self.assertNotIn(secret, audit)

            def raising(call, timeout):
                raise urllib.error.URLError(f"boom for Bearer {secret}")

            with mock.patch.object(core, "_transport", FakeTransport(raising)):
                err = json.loads(tools.quantmail_list_messages({}))
                self.assertFalse(err["ok"])
                self.assertNotIn(secret, json.dumps(err))


class ReadToolsTests(unittest.TestCase):
    def test_quantmail_read_tools(self):
        with Sandbox():
            os.environ["QUANTMAIL_SESSION_TOKEN"] = "qm_secret_token_123456"
            transport = FakeTransport(lambda call, timeout: (200, {}, json.dumps({
                "messages": [{"id": "m1", "threadId": "t1", "from": {"email": "bob@example.com"}, "to": [{"email": "me@example.com"}], "subject": "Yo", "snippet": "hi", "date": "2026-12-19T00:00:00Z", "read": False}],
                "messages_thread": [],
            }).encode()))
            with mock.patch.object(core, "_transport", transport):
                listed = json.loads(tools.quantmail_list_messages({"limit": 5}))
                self.assertTrue(listed["ok"])
                self.assertEqual(listed["messages"][0]["subject"], "Yo")
                self.assertEqual(listed["messages"][0]["from"], "bob@example.com")
                self.assertIn("/v1/messages?", transport.calls[-1]["url"])
                self.assertEqual(transport.calls[-1]["headers"].get("authorization"), "Bearer qm_secret_token_123456")
                thread = json.loads(tools.quantmail_read_thread({"thread_id": "t1"}))
                self.assertTrue(thread["ok"])
                self.assertEqual(thread["thread_id"], "t1")

            calendar_transport = FakeTransport(lambda call, timeout: (200, {}, json.dumps({"events": [{"id": "e1", "title": "Standup", "start": "2026-12-20T09:00:00Z"}]}).encode()))
            with mock.patch.object(core, "_transport", calendar_transport):
                events = json.loads(tools.quantmail_calendar_list({"limit": 3, "start": "2026-12-20T00:00:00Z"}))
                self.assertTrue(events["ok"])
                self.assertEqual(events["events"][0]["title"], "Standup")
                self.assertIn("/v1/calendar/events?", calendar_transport.calls[-1]["url"])

    def test_quantmail_not_connected(self):
        with Sandbox():
            transport = FakeTransport()
            with mock.patch.object(core, "_transport", transport):
                result = json.loads(tools.quantmail_list_messages({}))
                self.assertFalse(result["ok"])
                self.assertEqual(result["status"], "not_connected")
                self.assertEqual(len(transport.calls), 0)

    def test_quantgit_prs_and_cooks(self):
        with Sandbox():
            os.environ["QUANTGIT_TOKEN"] = "qg_secret_token_123456"
            def handler(call, timeout):
                if "/pulls?" in call["url"]:
                    return 200, {}, json.dumps([{"number": 3, "title": "Fix", "state": "open", "user": {"login": "quantadmin"}, "head": {"ref": "feat"}, "base": {"ref": "main"}, "html_url": "https://git.quantrinity.in/quantadmin/Quant-Ecosystem/pulls/3"}]).encode()
                if call["url"].endswith("/api/projects"):
                    return 404, {}, b'{"message":"not found"}'
                if call["url"].endswith("/api/ai/shotlist"):
                    return 200, {}, b'{"ok":true}'
                if call["url"].endswith("/"):
                    return 200, {}, b"<html></html>"
                return 404, {}, b"{}"

            transport = FakeTransport(handler)
            with mock.patch.object(core, "_transport", transport):
                prs = json.loads(tools.quantgit_list_prs({"owner": "quantadmin", "repo": "Quant-Ecosystem"}))
                self.assertTrue(prs["ok"])
                self.assertEqual(prs["pull_requests"][0]["number"], 3)
                projects = json.loads(tools.quantcooks_list_projects({}))
                self.assertFalse(projects["ok"])
                self.assertEqual(projects["status"], "not_connected")
                health = json.loads(tools.quantcooks_studio_health({}))
                self.assertTrue(health["ok"])
                self.assertTrue(health["up"])


class DashboardRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = load_plugin_api(PLUGIN_ROOT, "quantos_ecosystem_test_plugin_api")
        cls.api_core = cls.api.core

    def _route(self, path):
        for route in self.api.router.routes:
            if route.path == path:
                return route.endpoint
        raise AssertionError(f"route not found: {path}")

    def test_unauthenticated_and_spoofed_headers_are_rejected(self):
        spy_headers = {"x-quant-user": "admin", "x-quant-actor-sub": "root", "x-quant-tenant": "quantrinity"}
        self.assertEqual(self._route("/connections")(FakeRequest(headers=spy_headers)).status_code, 401)
        self.assertEqual(response_json(self._route("/connections")(FakeRequest(headers=spy_headers)))["error"], "unauthorized")
        self.assertEqual(self._route("/approvals")(FakeRequest(headers=spy_headers)).status_code, 401)
        approve_resp = asyncio.run(self._route("/approvals/{approval_id}/approve")(approval_id="apr_x.y", request=FakeRequest(headers=spy_headers)))
        self.assertEqual(approve_resp.status_code, 401)
        reject_resp = asyncio.run(self._route("/approvals/{approval_id}/reject")(approval_id="apr_x.y", request=FakeRequest(headers=spy_headers)))
        self.assertEqual(reject_resp.status_code, 401)

    def test_connections_live_shape(self):
        with Sandbox():
            os.environ["QUANTOS_QUANTMAIL_API_BASE"] = "https://mail.test"
            os.environ["QUANTOS_QUANTGIT_URL"] = "https://git.test"
            os.environ["QUANTOS_QUANTCOOKS_URL"] = "https://cooks.test"
            os.environ["QUANTOS_QUANTZING_URL"] = "https://zing.test"
            os.environ["QUANTOS_QUANTY_URL"] = "https://quanty.test"
            os.environ["QUANTGIT_TOKEN"] = "qg_secret_token_123456"
            transport = FakeTransport(lambda call, timeout: (200, {}, b'{"status":"ok","version":"1.0"}'))
            with mock.patch.object(core, "_transport", transport), mock.patch.object(self.api_core, "_transport", transport):
                resp = self._route("/connections")(FakeRequest(state=verified_state()))
                self.assertEqual(resp.status_code, 200)
                data = response_json(resp)
                self.assertTrue(data["ok"])
                taglines = {app["id"]: app["tagline"] for app in data["apps"]}
                self.assertEqual(taglines, {
                    "quantmail": "Mail & Calendar",
                    "quantgit": "Repositories & QuantCode",
                    "quantcooks": "AI Video & Creative Studio",
                    "quantzing": "Social & Short Video Feed",
                    "quanty": "Your AI workspace",
                })
                self.assertTrue(all(app["health"]["up"] for app in data["apps"]))
                self.assertEqual(data["connections"]["quantgit"]["sso"]["client_id"], "quantgit")
                self.assertTrue(data["connections"]["quantgit"]["sso"]["connected"])
                self.assertTrue(data["connections"]["quanty"]["sso"]["connected"])
                self.assertNotIn("qg_secret_token_123456", json.dumps(data))

    def test_approve_and_reject_routes(self):
        with Sandbox():
            os.environ["QUANTMAIL_SESSION_TOKEN"] = "qm_secret_token_123456"
            transport = FakeTransport(lambda call, timeout: (200, {}, b'{"id":"msg_9"}'))
            with mock.patch.object(core, "_transport", transport), mock.patch.object(self.api_core, "_transport", transport):
                pending = json.loads(tools.quantmail_send_email({"to": "a@example.com", "subject": "Route", "body": "x"}))
                listed = self._route("/approvals")(FakeRequest(state=verified_state()))
                self.assertEqual(listed.status_code, 200)
                self.assertEqual(response_json(listed)["count"], 1)
                approve = self._route("/approvals/{approval_id}/approve")
                resp = asyncio.run(approve(approval_id=pending["approval_id"], request=FakeRequest(state=verified_state(), body={})))
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(response_json(resp)["ok"])
                replay = asyncio.run(approve(approval_id=pending["approval_id"], request=FakeRequest(state=verified_state(), body={})))
                self.assertEqual(replay.status_code, 409)
                all_list = self._route("/approvals")(FakeRequest(state=verified_state(), query={"all": "1"}))
                self.assertEqual(response_json(all_list)["count"], 1)
                self.assertEqual(len(transport.calls), 1)

                second = json.loads(tools.quantmail_send_email({"to": "b@example.com", "subject": "Reject me", "body": "x"}))
                reject = self._route("/approvals/{approval_id}/reject")
                rejected = asyncio.run(reject(approval_id=second["approval_id"], request=FakeRequest(state=verified_state(), body={})))
                self.assertEqual(rejected.status_code, 200)
                self.assertEqual(response_json(rejected)["status"], "rejected")
                replay_reject = asyncio.run(reject(approval_id=second["approval_id"], request=FakeRequest(state=verified_state(), body={})))
                self.assertEqual(replay_reject.status_code, 409)


if __name__ == "__main__":
    unittest.main()
