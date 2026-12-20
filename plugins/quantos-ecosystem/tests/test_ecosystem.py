"""Tests for the quantos-ecosystem plugin (stdlib unittest, no network)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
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

TEST_ENGINE_SECRET = "wave48-test-engine-session-secret-0123456789"


def verify_engine_token(test, token, secret=TEST_ENGINE_SECRET, expected_owner="owner@quantrinity.in", expected_tenant="quanty"):
    test.assertIsInstance(token, str)
    payload_b64, sep, signature = token.partition(".")
    test.assertEqual(sep, ".")
    test.assertNotIn("=", token)
    test.assertNotIn("+", token)
    test.assertNotIn("/", token)
    expected = base64.urlsafe_b64encode(
        hmac.new(secret.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).digest()
    ).decode("ascii").rstrip("=")
    test.assertTrue(hmac.compare_digest(expected, signature))
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    claims = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    test.assertEqual(claims["tenantId"], expected_tenant)
    test.assertEqual(claims["ownerId"], expected_owner)
    test.assertIsInstance(claims["iat"], int)
    test.assertIsInstance(claims["exp"], int)
    test.assertEqual(claims["exp"] - claims["iat"], 12 * 60 * 60)
    return claims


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

    def put(self, path):
        return self._add("PUT", path)

    def delete(self, path):
        return self._add("DELETE", path)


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

        class StreamingResponse:
            def __init__(self, content=None, status_code=200, media_type=None, headers=None, **kwargs):
                self.content = content
                self.status_code = status_code
                self.media_type = media_type
                self.headers = dict(headers or {})
                if media_type:
                    self.headers.setdefault("content-type", f"{media_type}; charset=utf-8")

        fake_responses.JSONResponse = JSONResponse
        fake_responses.StreamingResponse = StreamingResponse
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

    def _route(self, path, method=None):
        for route in self.api.router.routes:
            if route.path == path and (method is None or method in route.methods):
                return route.endpoint
        raise AssertionError(f"route not found: {method or ''} {path}")

    def test_unauthenticated_and_spoofed_headers_are_rejected(self):
        spy_headers = {"x-quant-user": "admin", "x-quant-actor-sub": "root", "x-quant-tenant": "quantrinity", "x-quant-owner": "root", "authorization": "Bearer forged"}
        self.assertEqual(self._route("/connections")(FakeRequest(headers=spy_headers)).status_code, 401)
        self.assertEqual(response_json(self._route("/connections")(FakeRequest(headers=spy_headers)))["error"], "unauthorized")
        self.assertEqual(self._route("/approvals")(FakeRequest(headers=spy_headers)).status_code, 401)
        approve_resp = asyncio.run(self._route("/approvals/{approval_id}/approve")(approval_id="apr_x.y", request=FakeRequest(headers=spy_headers)))
        self.assertEqual(approve_resp.status_code, 401)
        reject_resp = asyncio.run(self._route("/approvals/{approval_id}/reject")(approval_id="apr_x.y", request=FakeRequest(headers=spy_headers)))
        self.assertEqual(reject_resp.status_code, 401)
        steer_resp = asyncio.run(self._route("/approvals/{approval_id}/steer")(approval_id="apr_x.y", request=FakeRequest(headers=spy_headers, body={"instruction": "focus"})))
        self.assertEqual(steer_resp.status_code, 401)
        for path, method, endpoint_kwargs, request_kwargs in (
            ("/notebooks", "GET", {}, {}),
            ("/notebooks", "POST", {}, {"body": {"notebookId": "nb"}}),
            ("/notebooks/{path:path}", "GET", {"path": "nb1"}, {}),
            ("/notebooks/{path:path}", "POST", {"path": "nb1/documents"}, {"body": {"doc": {}}}),
            ("/notebooks/{path:path}", "PUT", {"path": "nb1"}, {"body": {}}),
            ("/notebooks/{path:path}", "DELETE", {"path": "nb1"}, {}),
            ("/freefall/runs", "GET", {}, {}),
            ("/freefall/runs", "POST", {}, {"body": {"goal": "x"}}),
            ("/freefall/runs/{run_id}", "GET", {"run_id": "ffr_1"}, {}),
            ("/freefall/runs/{run_id}/events", "GET", {"run_id": "ffr_1"}, {}),
            ("/freefall/runs/{run_id}/pause", "POST", {"run_id": "ffr_1"}, {"body": {}}),
            ("/freefall/runs/{run_id}/resume", "POST", {"run_id": "ffr_1"}, {"body": {}}),
            ("/freefall/runs/{run_id}/steer", "POST", {"run_id": "ffr_1"}, {"body": {"instruction": "x"}}),
            ("/freefall/runs/{run_id}/ripcord", "POST", {"run_id": "ffr_1"}, {"body": {}}),
            ("/freefall/runs/{run_id}/blackbox", "GET", {"run_id": "ffr_1"}, {}),
            ("/freefall/tickets/issue", "POST", {}, {"body": {}}),
            ("/freefall/tickets/consume", "POST", {}, {"body": {}}),
            ("/freefall/health", "GET", {}, {}),
            ("/council/deliberate", "POST", {}, {"body": {"question": "x"}}),
        ):
            fn = self._route(path, method)
            resp = asyncio.run(fn(request=FakeRequest(headers=spy_headers, **request_kwargs), **endpoint_kwargs))
            self.assertEqual(resp.status_code, 401, f"{method} {path}")
            self.assertEqual(response_json(resp)["error"], "unauthorized", f"{method} {path}")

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

    def test_steer_approval_route_lifecycle(self):
        with Sandbox():
            store = core.get_store()
            approval = store.create(
                kind="quantmail_send",
                action="quantmail_send_email",
                title="Send",
                summary="Send",
                risk="high",
                payload={"to": "a@example.com", "subject": "x", "body": ""},
            )
            steer = self._route("/approvals/{approval_id}/steer")
            empty = asyncio.run(steer(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={"instruction": "  "})))
            self.assertEqual(empty.status_code, 400)
            missing = asyncio.run(steer(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={})))
            self.assertEqual(missing.status_code, 400)
            bad_id = asyncio.run(steer(approval_id="apr_missing.deadbeef", request=FakeRequest(state=verified_state(), body={"instruction": "Do X"})))
            self.assertEqual(bad_id.status_code, 404)

            ok = asyncio.run(steer(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={"instruction": "  Keep it short  "})))
            self.assertEqual(ok.status_code, 200)
            data = response_json(ok)
            self.assertTrue(data["ok"])
            self.assertEqual(data["status"], "steered")
            self.assertEqual(data["approval_id"], approval["id"])
            self.assertEqual(data["approval"]["id"], approval["id"])
            self.assertEqual(data["approval"]["status"], "steered")
            self.assertEqual(data["approval"]["instruction"], "Keep it short")
            self.assertEqual(data["instruction"], "Keep it short")
            self.assertEqual(data["approval"]["steered_by"], "owner@quantrinity.in")
            stored = store.get(approval["id"])
            self.assertEqual(stored["status"], "steered")
            self.assertEqual(stored["instruction"], "Keep it short")
            audit = store.audit_log(50)
            self.assertTrue(any(entry["event"] == "approval_steered" for entry in audit))

            replay = asyncio.run(steer(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={"instruction": "Again"})))
            self.assertEqual(replay.status_code, 409)
            approve = self._route("/approvals/{approval_id}/approve")
            reject = self._route("/approvals/{approval_id}/reject")
            self.assertEqual(asyncio.run(approve(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={}))).status_code, 409)
            self.assertEqual(asyncio.run(reject(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={}))).status_code, 409)

            expired = store.create(
                kind="quantmail_send",
                action="quantmail_send_email",
                title="Expired",
                summary="Expired",
                risk="high",
                payload={"to": "a@example.com", "subject": "x", "body": ""},
                ttl_seconds=-5,
            )
            expired_resp = asyncio.run(steer(approval_id=expired["id"], request=FakeRequest(state=verified_state(), body={"instruction": "Too late"})))
            self.assertEqual(expired_resp.status_code, 410)
            self.assertEqual(response_json(expired_resp)["status"], "expired")

    def test_mint_engine_token_claims_and_signature(self):
        with Sandbox():
            token = core.mint_engine_token("alice@quantrinity.in", secret=TEST_ENGINE_SECRET, now=1700000000)
            self.assertIsNotNone(token)
            claims = verify_engine_token(self, token, expected_owner="alice@quantrinity.in")
            self.assertEqual(claims["iat"], 1700000000)
            self.assertEqual(claims["exp"], 1700000000 + 43200)
            self.assertIsNone(core.mint_engine_token("alice@quantrinity.in", secret=""))
            self.assertIsNone(core.mint_engine_token("", secret=TEST_ENGINE_SECRET))
            os.environ["QUANT_MUSE_SESSION_SECRET"] = TEST_ENGINE_SECRET
            env_token = core.mint_engine_token("alice@quantrinity.in", now=1700000000)
            self.assertEqual(env_token, token)

    def test_engine_proxy_503_when_secret_missing(self):
        with Sandbox():
            os.environ["QUANT_AI_ENGINE_URL"] = "http://127.0.0.1:9130"
            transport = FakeTransport()
            with mock.patch.object(core, "_transport", transport), mock.patch.object(self.api_core, "_transport", transport):
                resp = asyncio.run(self._route("/notebooks", "GET")(request=FakeRequest(state=verified_state())))
                self.assertEqual(resp.status_code, 503)
                self.assertEqual(response_json(resp)["error"], "engine not configured")
                resp2 = asyncio.run(self._route("/freefall/runs", "GET")(request=FakeRequest(state=verified_state())))
                self.assertEqual(resp2.status_code, 503)
                resp3 = asyncio.run(self._route("/council/deliberate", "POST")(request=FakeRequest(state=verified_state(), body={"question": "x"})))
                self.assertEqual(resp3.status_code, 503)
                self.assertEqual(len(transport.calls), 0)

    def test_notebooks_proxy_routes_forward_with_minted_token(self):
        with Sandbox():
            os.environ["QUANT_MUSE_SESSION_SECRET"] = TEST_ENGINE_SECRET
            os.environ["QUANT_AI_ENGINE_URL"] = "http://127.0.0.1:9130"
            responses_seen = []

            def handler(call, timeout):
                url = call["url"]
                method = call["method"]
                if "forbidden" in url:
                    return 403, {}, json.dumps({"error": {"code": "FORBIDDEN", "message": "nope"}}).encode()
                if method == "GET" and "/v1/knowledge/notebooks?" in url:
                    return 200, {}, json.dumps({"caller": {"tenantId": "quanty"}, "notebooks": [{"notebookId": "nb1"}], "count": 1}).encode()
                if method == "POST" and url.startswith("http://127.0.0.1:9130/v1/knowledge/notebooks?"):
                    return 201, {}, json.dumps({"notebookId": {"id": "nb1"}}).encode()
                if method == "GET" and "/v1/knowledge/notebooks/nb1/documents" in url:
                    return 200, {}, json.dumps({"notebookId": "nb1", "documents": [], "count": 0}).encode()
                if method == "POST" and url.endswith("/v1/knowledge/notebooks/nb1/documents"):
                    return 201, {}, json.dumps({"ok": True, "notebookId": "nb1"}).encode()
                if method == "PUT" and url.endswith("/v1/knowledge/notebooks/nb1"):
                    return 200, {}, json.dumps({"ok": True, "updated": True}).encode()
                if method == "DELETE" and url.endswith("/v1/knowledge/notebooks/nb1"):
                    return 200, {}, json.dumps({"ok": True, "deleted": True}).encode()
                return 404, {}, json.dumps({"error": {"code": "NOT_FOUND"}}).encode()

            transport = FakeTransport(handler)
            with mock.patch.object(core, "_transport", transport), mock.patch.object(self.api_core, "_transport", transport):
                listed = asyncio.run(self._route("/notebooks", "GET")(request=FakeRequest(state=verified_state(), query={"workspaceId": "ws1", "token": "client-token"})))
                self.assertEqual(listed.status_code, 200)
                self.assertEqual(response_json(listed)["count"], 1)
                call = transport.calls[-1]
                self.assertEqual(call["method"], "GET")
                self.assertEqual(call["url"], "http://127.0.0.1:9130/v1/knowledge/notebooks?workspaceId=ws1")
                auth = call["headers"].get("authorization", "")
                self.assertTrue(auth.startswith("Bearer "))
                token = auth.split(" ", 1)[1]
                verify_engine_token(self, token)
                responses_seen.append(json.dumps(response_json(listed)))

                payload = {"notebookId": "nb1", "scope": {"workspaceId": "ws1", "visibility": "personal"}}
                created = asyncio.run(self._route("/notebooks", "POST")(request=FakeRequest(state=verified_state(), query={"workspaceId": "ws1"}, body=payload)))
                self.assertEqual(created.status_code, 201)
                call = transport.calls[-1]
                self.assertEqual(call["method"], "POST")
                self.assertEqual(call["url"], "http://127.0.0.1:9130/v1/knowledge/notebooks?workspaceId=ws1")
                self.assertEqual(json.loads(call["body"]), payload)
                self.assertTrue(call["headers"].get("authorization", "").startswith("Bearer "))
                responses_seen.append(json.dumps(response_json(created)))

                docs = asyncio.run(self._route("/notebooks/{path:path}", "GET")(path="nb1/documents", request=FakeRequest(state=verified_state(), query={"limit": "5"})))
                self.assertEqual(docs.status_code, 200)
                self.assertEqual(transport.calls[-1]["url"], "http://127.0.0.1:9130/v1/knowledge/notebooks/nb1/documents?limit=5")
                self.assertEqual(response_json(docs)["notebookId"], "nb1")

                doc_payload = {"doc": {"id": "d1", "title": "Doc", "content": "hello"}}
                added = asyncio.run(self._route("/notebooks/{path:path}", "POST")(path="nb1/documents", request=FakeRequest(state=verified_state(), body=doc_payload)))
                self.assertEqual(added.status_code, 201)
                self.assertEqual(transport.calls[-1]["method"], "POST")
                self.assertEqual(json.loads(transport.calls[-1]["body"]), doc_payload)

                updated = asyncio.run(self._route("/notebooks/{path:path}", "PUT")(path="nb1", request=FakeRequest(state=verified_state(), body={"freshnessTtlMs": 1000})))
                self.assertEqual(updated.status_code, 200)
                self.assertEqual(transport.calls[-1]["method"], "PUT")
                self.assertTrue(transport.calls[-1]["url"].endswith("/v1/knowledge/notebooks/nb1"))
                self.assertEqual(json.loads(transport.calls[-1]["body"]), {"freshnessTtlMs": 1000})

                deleted = asyncio.run(self._route("/notebooks/{path:path}", "DELETE")(path="nb1", request=FakeRequest(state=verified_state())))
                self.assertEqual(deleted.status_code, 200)
                self.assertEqual(transport.calls[-1]["method"], "DELETE")
                self.assertEqual(transport.calls[-1]["body"], "")
                responses_seen.append(json.dumps(response_json(deleted)))

                before = len(transport.calls)
                bad_path = asyncio.run(self._route("/notebooks/{path:path}", "GET")(path="nb1/../secret", request=FakeRequest(state=verified_state())))
                self.assertEqual(bad_path.status_code, 400)
                self.assertEqual(response_json(bad_path)["error"], "invalid_notebook_path")
                self.assertEqual(len(transport.calls), before)

                forbidden = asyncio.run(self._route("/notebooks/{path:path}", "GET")(path="forbidden", request=FakeRequest(state=verified_state())))
                self.assertEqual(forbidden.status_code, 403)
                self.assertEqual(response_json(forbidden)["error"]["code"], "FORBIDDEN")
                responses_seen.append(json.dumps(response_json(forbidden)))

                for body_text in responses_seen:
                    self.assertNotIn(token, body_text)

    def test_freefall_and_council_proxy_routes(self):
        with Sandbox():
            os.environ["QUANT_MUSE_SESSION_SECRET"] = TEST_ENGINE_SECRET
            os.environ["QUANT_AI_ENGINE_URL"] = "http://127.0.0.1:9130"
            responses_seen = []

            def handler(call, timeout):
                url = call["url"]
                method = call["method"]
                if method == "GET" and url.startswith("http://127.0.0.1:9130/v1/freefall/runs?"):
                    return 200, {}, json.dumps({"runs": [], "count": 0}).encode()
                if method == "POST" and url == "http://127.0.0.1:9130/v1/freefall/runs":
                    return 201, {}, json.dumps({"run": {"runId": "ffr_1"}}).encode()
                if method == "GET" and url.endswith("/v1/freefall/runs/ffr_1/blackbox"):
                    return 200, {}, json.dumps({"runId": "ffr_1", "count": 0, "verification": {"ok": True}}).encode()
                if method == "POST" and any(url.endswith(f"/v1/freefall/runs/ffr_1/{action}") for action in ("pause", "resume", "steer", "ripcord")):
                    return 200, {}, json.dumps({"ok": True, "run": {"runId": "ffr_1"}}).encode()
                if method == "POST" and url.endswith("/v1/freefall/tickets/issue"):
                    return 201, {}, json.dumps({"ticket": {"id": "tkt_1"}}).encode()
                if method == "POST" and url.endswith("/v1/freefall/tickets/consume"):
                    return 409, {}, json.dumps({"error": {"code": "TICKET_REPLAYED", "message": "replayed"}}).encode()
                if method == "GET" and url == "http://127.0.0.1:9130/health":
                    return 200, {}, json.dumps({"status": "ok", "service": "quant-ai"}).encode()
                if method == "POST" and url.endswith("/v1/council/deliberate"):
                    return 200, {}, json.dumps({"ok": True, "verdict": "ship"}).encode()
                if method == "GET" and url.endswith("/v1/freefall/runs/ffr_1"):
                    return 200, {}, json.dumps({"run": {"runId": "ffr_1", "status": "running"}}).encode()
                return 404, {}, json.dumps({"error": {"code": "NOT_FOUND"}}).encode()

            transport = FakeTransport(handler)
            with mock.patch.object(core, "_transport", transport), mock.patch.object(self.api_core, "_transport", transport):
                listed = asyncio.run(self._route("/freefall/runs", "GET")(request=FakeRequest(state=verified_state(), query={"status": "paused"})))
                self.assertEqual(listed.status_code, 200)
                self.assertEqual(transport.calls[-1]["url"], "http://127.0.0.1:9130/v1/freefall/runs?status=paused")
                responses_seen.append(json.dumps(response_json(listed)))

                created = asyncio.run(self._route("/freefall/runs", "POST")(request=FakeRequest(state=verified_state(), body={"goal": "Do it"})))
                self.assertEqual(created.status_code, 201)
                self.assertEqual(transport.calls[-1]["method"], "POST")
                self.assertEqual(json.loads(transport.calls[-1]["body"]), {"goal": "Do it"})
                self.assertTrue(transport.calls[-1]["headers"].get("authorization", "").startswith("Bearer "))
                responses_seen.append(json.dumps(response_json(created)))

                run_get = asyncio.run(self._route("/freefall/runs/{run_id}", "GET")(run_id="ffr_1", request=FakeRequest(state=verified_state())))
                self.assertEqual(run_get.status_code, 200)
                self.assertEqual(transport.calls[-1]["url"], "http://127.0.0.1:9130/v1/freefall/runs/ffr_1")

                for action in ("pause", "resume", "steer", "ripcord"):
                    resp = asyncio.run(self._route(f"/freefall/runs/{{run_id}}/{action}", "POST")(run_id="ffr_1", request=FakeRequest(state=verified_state(), body={"instruction": "tighten"})))
                    self.assertEqual(resp.status_code, 200, action)
                    self.assertEqual(transport.calls[-1]["method"], "POST")
                    self.assertEqual(transport.calls[-1]["url"], f"http://127.0.0.1:9130/v1/freefall/runs/ffr_1/{action}")
                    self.assertEqual(json.loads(transport.calls[-1]["body"]), {"instruction": "tighten"})
                    responses_seen.append(json.dumps(response_json(resp)))

                issued = asyncio.run(self._route("/freefall/tickets/issue", "POST")(request=FakeRequest(state=verified_state(), body={"runId": "ffr_1"})))
                self.assertEqual(issued.status_code, 201)
                self.assertEqual(transport.calls[-1]["url"], "http://127.0.0.1:9130/v1/freefall/tickets/issue")
                responses_seen.append(json.dumps(response_json(issued)))

                consumed = asyncio.run(self._route("/freefall/tickets/consume", "POST")(request=FakeRequest(state=verified_state(), body={"ticket": {"id": "tkt_1"}})))
                self.assertEqual(consumed.status_code, 409)
                self.assertEqual(response_json(consumed)["error"]["code"], "TICKET_REPLAYED")
                responses_seen.append(json.dumps(response_json(consumed)))

                blackbox = asyncio.run(self._route("/freefall/runs/{run_id}/blackbox", "GET")(run_id="ffr_1", request=FakeRequest(state=verified_state())))
                self.assertEqual(blackbox.status_code, 200)
                self.assertEqual(transport.calls[-1]["url"], "http://127.0.0.1:9130/v1/freefall/runs/ffr_1/blackbox")
                responses_seen.append(json.dumps(response_json(blackbox)))

                health = asyncio.run(self._route("/freefall/health", "GET")(request=FakeRequest(state=verified_state())))
                self.assertEqual(health.status_code, 200)
                self.assertEqual(transport.calls[-1]["url"], "http://127.0.0.1:9130/health")
                self.assertEqual(response_json(health)["status"], "ok")

                council = asyncio.run(self._route("/council/deliberate", "POST")(request=FakeRequest(state=verified_state(), body={"question": "Ship?", "budgetUsd": 1})))
                self.assertEqual(council.status_code, 200)
                self.assertEqual(transport.calls[-1]["url"], "http://127.0.0.1:9130/v1/council/deliberate")
                self.assertEqual(response_json(council)["verdict"], "ship")
                responses_seen.append(json.dumps(response_json(council)))

                token = [c["headers"]["authorization"].split(" ", 1)[1] for c in transport.calls if c["headers"].get("authorization")][0]
                verify_engine_token(self, token)
                for body_text in responses_seen:
                    self.assertNotIn(token, body_text)

            failing = FakeTransport(lambda call, timeout: urllib.error.URLError(f"boom Bearer {token}"))
            with mock.patch.object(core, "_transport", failing), mock.patch.object(self.api_core, "_transport", failing):
                down = asyncio.run(self._route("/freefall/runs", "GET")(request=FakeRequest(state=verified_state())))
                self.assertEqual(down.status_code, 502)
                self.assertEqual(response_json(down)["error"], "engine_unavailable")
                self.assertNotIn(token, json.dumps(response_json(down)))

    def test_freefall_events_sse_passthrough_and_token_query(self):
        class FakeStream:
            def __init__(self, chunks):
                self.chunks = list(chunks)
                self.closed = False
                self.headers = {}
                self.status = 200

            def read(self, size=-1):
                return self.chunks.pop(0) if self.chunks else b""

            def close(self):
                self.closed = True

        with Sandbox():
            os.environ["QUANT_MUSE_SESSION_SECRET"] = TEST_ENGINE_SECRET
            os.environ["QUANT_AI_ENGINE_URL"] = "http://127.0.0.1:9130"
            capture = {}

            def fake_open_stream(path, token, *, query_pairs=None, timeout=300.0):
                stream = FakeStream([b"event: run.started\ndata: {}\n\n", b"event: run.completed\ndata: {}\n\n"])
                capture.update({"path": path, "token": token, "query_pairs": list(query_pairs or []), "timeout": timeout, "stream": stream})
                return {"status": 200, "headers": {"Content-Type": "text/event-stream"}, "response": stream, "raw": b"", "error": None}

            with mock.patch.object(self.api_core, "engine_open_stream", side_effect=fake_open_stream):
                async def collect():
                    response = await self._route("/freefall/runs/{run_id}/events", "GET")(
                        run_id="ffr_1",
                        request=FakeRequest(state=verified_state(), query={"since": "5", "token": "client-token"}),
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.media_type, "text/event-stream")
                    self.assertTrue(response.headers.get("content-type", "").startswith("text/event-stream"))
                    chunks = []
                    if hasattr(response, "body_iterator"):
                        async for chunk in response.body_iterator:
                            chunks.append(chunk)
                    else:
                        for chunk in response.content:
                            chunks.append(chunk)
                    return response, b"".join(chunks)

                response, body = asyncio.run(collect())
            self.assertEqual(body, b"event: run.started\ndata: {}\n\nevent: run.completed\ndata: {}\n\n")
            self.assertTrue(capture["stream"].closed)
            self.assertEqual(capture["path"], "/v1/freefall/runs/ffr_1/events")
            self.assertEqual(capture["query_pairs"], [("since", "5")])
            verify_engine_token(self, capture["token"])
            self.assertNotIn(capture["token"], body.decode("utf-8"))
            self.capture_token = capture["token"]

            rejected = {"status": 403, "headers": {}, "response": None, "raw": json.dumps({"error": {"code": "FORBIDDEN", "message": "nope"}}).encode(), "error": None}
            with mock.patch.object(self.api_core, "engine_open_stream", return_value=rejected):
                denied = asyncio.run(self._route("/freefall/runs/{run_id}/events", "GET")(run_id="ffr_1", request=FakeRequest(state=verified_state())))
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(response_json(denied)["error"]["code"], "FORBIDDEN")
            self.assertNotIn(capture["token"], json.dumps(response_json(denied)))

            # Direct core test: upstream URL carries ?token= (EventSource) and errors never leak it.
            token = "payloadb64.signaturevalue1234567890"
            recorded = []

            class FakeOpener:
                def __init__(self, fail=False):
                    self.fail = fail

                def open(self, request, timeout=None):
                    recorded.append((request.get_method(), request.full_url, request.get_header("Authorization"), timeout))
                    if self.fail:
                        raise urllib.error.URLError(f"boom Bearer {token}")
                    return FakeStream([b"data: ok\n\n"])

            with mock.patch.object(core.urllib.request, "build_opener", return_value=FakeOpener()):
                opened = core.engine_open_stream(
                    "/v1/freefall/runs/ffr_1/events",
                    token,
                    query_pairs=[("since", "5"), ("token", "evil")],
                )
            self.assertEqual(opened["status"], 200)
            method, url, auth, timeout = recorded[0]
            self.assertEqual(method, "GET")
            self.assertEqual(url, f"http://127.0.0.1:9130/v1/freefall/runs/ffr_1/events?since=5&token={token}")
            self.assertEqual(auth, f"Bearer {token}")
            self.assertEqual(timeout, core.ENGINE_SSE_TIMEOUT)

            with mock.patch.object(core.urllib.request, "build_opener", return_value=FakeOpener(fail=True)):
                failed = core.engine_open_stream("/v1/freefall/runs/ffr_1/events", token)
            self.assertIsNone(failed["status"])
            self.assertNotIn(token, json.dumps(failed, default=str))
            self.assertIn("[REDACTED]", failed["error"])


if __name__ == "__main__":
    unittest.main()
