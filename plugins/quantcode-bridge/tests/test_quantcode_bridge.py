"""Tests for the quantcode-bridge plugin (stdlib unittest, no network)."""

from __future__ import annotations

import asyncio
import importlib.util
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

import bridge_core as core  # noqa: E402
import quantcode_tools as tools  # noqa: E402


class FakeTransport:
    def __init__(self, handler=None):
        self.calls = []
        self.handler = handler or (lambda call, timeout: (200, {}, b"{}"))

    def __call__(self, request, timeout):
        headers = {str(k).lower(): str(v) for k, v in request.header_items()}
        body = request.data.decode("utf-8", "replace") if request.data else ""
        call = {"method": request.get_method(), "url": request.full_url, "headers": headers, "body": body}
        self.calls.append(call)
        result = self.handler(call, timeout)
        if isinstance(result, Exception):
            raise result
        return result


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
    return resp if isinstance(resp, dict) else resp.content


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
        os.environ["QUANTCODE_BRIDGE_DATA_DIR"] = str(Path(self._tmp.name) / "data")
        os.environ["QUANTCODE_BASE_URL"] = "http://127.0.0.1:3110"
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


DISPATCH_JOB = {
    "jobId": "qc-abc123",
    "repoFullName": "qg-smoketest/qg-smoke-fixture",
    "issueNumber": 1,
    "issueTitle": "Fix login",
    "status": "QUEUED",
    "branchName": "quantcode/issue-1-fix-login",
    "baseBranch": "main",
    "createdAt": "2026-12-20T00:00:00Z",
    "updatedAt": "2026-12-20T00:00:00Z",
}


class BridgeRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = load_plugin_api(PLUGIN_ROOT, "quantcode_bridge_test_plugin_api")
        cls.api_core = cls.api.core

    def _route(self, path, method=None):
        for route in self.api.router.routes:
            if route.path == path and (method is None or method in route.methods):
                return route.endpoint
        raise AssertionError(f"route not found: {method or ''} {path}")

    def _patch(self, transport):
        return mock.patch.multiple(core, _transport=transport), mock.patch.object(self.api_core, "_transport", transport)

    def test_health_and_all_routes_fail_closed_without_dashboard_auth(self):
        with Sandbox():
            spy = {"x-quant-user": "admin", "x-quant-actor-sub": "root", "x-quant-tenant": "quantrinity", "authorization": "Bearer fake"}
            async def call_endpoint(path, **kwargs):
                fn = self._route(path)
                if asyncio.iscoroutinefunction(fn):
                    return await fn(request=FakeRequest(headers=spy, **kwargs))
                return fn(FakeRequest(headers=spy, **kwargs))

            for path in ("/health", "/repos", "/runs", "/approvals"):
                resp = asyncio.run(call_endpoint(path))
                self.assertEqual(resp.status_code, 401, path)
                self.assertEqual(response_json(resp)["error"], "unauthorized")
            resp = asyncio.run(call_endpoint("/runs", body={"repo": "a/b", "task": "x"}))
            self.assertEqual(resp.status_code, 401)
            get_run = self._route("/runs/{run_id}")
            self.assertEqual(get_run(run_id="qc-1", request=FakeRequest(headers=spy)).status_code, 401)
            pr_review = self._route("/runs/{run_id}/pr-review")
            self.assertEqual(asyncio.run(pr_review(run_id="qc-1", request=FakeRequest(headers=spy, body={}))).status_code, 401)
            approve = self._route("/approvals/{approval_id}/approve")
            self.assertEqual(asyncio.run(approve(approval_id="apr_a.b", request=FakeRequest(headers=spy, body={}))).status_code, 401)
            reject = self._route("/approvals/{approval_id}/reject")
            self.assertEqual(asyncio.run(reject(approval_id="apr_a.b", request=FakeRequest(headers=spy, body={}))).status_code, 401)
            steer = self._route("/approvals/{approval_id}/steer")
            self.assertEqual(asyncio.run(steer(approval_id="apr_a.b", request=FakeRequest(headers=spy, body={"instruction": "focus"}))).status_code, 401)

    def test_health_reports_configured_without_secrets(self):
        with Sandbox():
            os.environ["QUANTCODE_TOKEN"] = "qc_secret_token_123456"
            resp = self._route("/health")(FakeRequest(state=verified_state()))
            self.assertEqual(resp.status_code, 200)
            data = response_json(resp)
            self.assertTrue(data["ok"])
            self.assertTrue(data["configured"])
            self.assertEqual(data["upstream"], "http://127.0.0.1:3110")
            self.assertNotIn("qc_secret_token_123456", json.dumps(data))

    def test_repos_proxy_and_unauthorized(self):
        with Sandbox():
            os.environ["QUANTCODE_TOKEN"] = "qc_secret_token_123456"
            os.environ["QUANTGIT_URL"] = "https://git.test"
            transport = FakeTransport(lambda call, timeout: (200, {}, json.dumps([
                {"full_name": "qg-smoketest/qg-smoke-fixture", "name": "qg-smoke-fixture", "owner": {"login": "qg-smoketest"}, "description": "Fixture", "private": True, "default_branch": "main", "html_url": "https://git.test/qg-smoketest/qg-smoke-fixture", "updated_at": "2026-12-19T00:00:00Z"},
                {"full_name": "quantadmin/Quant-Ecosystem", "name": "Quant-Ecosystem", "owner": {"login": "quantadmin"}, "private": True},
            ]).encode()))
            patch1, patch2 = self._patch(transport)
            with patch1, patch2:
                resp = self._route("/repos")(FakeRequest(state=verified_state()))
                self.assertEqual(resp.status_code, 200)
                data = response_json(resp)
                self.assertTrue(data["ok"])
                self.assertEqual(data["count"], 2)
                self.assertEqual(data["repos"][0]["full_name"], "qg-smoketest/qg-smoke-fixture")
                self.assertEqual(transport.calls[0]["headers"].get("authorization"), "token qc_secret_token_123456")
                filtered = self._route("/repos")(FakeRequest(state=verified_state(), query={"q": "smoke"}))
                self.assertEqual(response_json(filtered)["count"], 1)

            denied = FakeTransport(lambda call, timeout: (401, {}, b'{"message":"bad token"}'))
            patch1, patch2 = self._patch(denied)
            with patch1, patch2:
                resp = self._route("/repos")(FakeRequest(state=verified_state()))
                self.assertEqual(resp.status_code, 401)
                self.assertEqual(response_json(resp)["error"], "unauthorized")

    def test_dispatch_status_and_runs_routes(self):
        with Sandbox():
            os.environ["QUANTCODE_TOKEN"] = "qc_secret_token_123456"
            state = {"job_status": "QUEUED"}

            def handler(call, timeout):
                if call["url"].endswith("/quantcode/api/dispatch"):
                    body = json.loads(call["body"])
                    job = dict(DISPATCH_JOB)
                    job["status"] = state["job_status"]
                    return 202, {}, json.dumps({"ok": True, "job": job}).encode()
                if call["url"].endswith("/quantcode/api/status"):
                    return 200, {}, json.dumps({
                        "ok": True,
                        "redacted": True,
                        "recentJobs": [{
                            "jobId": "qc-abc123",
                            "repoFullName": "qg-smoketest/qg-smoke-fixture",
                            "issueNumber": 1,
                            "issueTitle": "Fix login",
                            "status": state["job_status"],
                            "dispatchError": None,
                            "plan": "Goal: fix login\n1. Inspect auth",
                            "createdAt": "2026-12-20T00:00:00Z",
                            "updatedAt": "2026-12-20T00:01:00Z",
                        }],
                    }).encode()
                return 404, {}, b"{}"

            transport = FakeTransport(handler)
            patch1, patch2 = self._patch(transport)
            with patch1, patch2:
                create = self._route("/runs", "POST")
                resp = asyncio.run(create(FakeRequest(state=verified_state(), body={"repo": "qg-smoketest/qg-smoke-fixture", "task": "Fix login bug"})))
                self.assertEqual(resp.status_code, 202)
                data = response_json(resp)
                self.assertTrue(data["ok"])
                run = data["run"]
                self.assertEqual(run["id"], "qc-abc123")
                self.assertEqual(run["status"], "queued")
                self.assertEqual(run["repo"], "qg-smoketest/qg-smoke-fixture")
                self.assertEqual(run["task"], "Fix login bug")
                self.assertEqual(run["branch"], "quantcode/issue-1-fix-login")
                self.assertIn("decision", run)
                self.assertEqual(run["decision"]["changed_files"], [])
                self.assertEqual(run["decision"]["test_summary"]["status"], "not_run")
                self.assertFalse(run["decision"]["auto_merge"])
                dispatch_call = transport.calls[0]
                self.assertEqual(dispatch_call["method"], "POST")
                self.assertEqual(dispatch_call["url"], "http://127.0.0.1:3110/quantcode/api/dispatch")
                self.assertEqual(dispatch_call["headers"].get("x-quantcode-request"), "analyze")
                self.assertEqual(dispatch_call["headers"].get("authorization"), "token qc_secret_token_123456")
                sent = json.loads(dispatch_call["body"])
                self.assertEqual(sent, {"repo": "qg-smoketest/qg-smoke-fixture", "issueNumber": 1, "instruction": "Fix login bug"})

                listed = response_json(self._route("/runs")(FakeRequest(state=verified_state())))
                self.assertEqual(listed["count"], 1)

                state["job_status"] = "COMPLETED"
                get_run = self._route("/runs/{run_id}")
                status_resp = get_run(run_id="qc-abc123", request=FakeRequest(state=verified_state()))
                self.assertEqual(status_resp.status_code, 200)
                status_data = response_json(status_resp)
                run2 = status_data["run"]
                self.assertEqual(run2["status"], "completed")
                self.assertIn("Inspect auth", run2["plan"])
                self.assertEqual(run2["decision"]["status"], "completed")
                self.assertTrue(run2["decision"]["evidence"]["diff_url"])

                bad = asyncio.run(create(FakeRequest(state=verified_state(), body={"repo": "not a repo", "task": "x"})))
                self.assertEqual(bad.status_code, 400)

    def test_engine_run_snapshot_decision_card(self):
        with Sandbox():
            os.environ["QUANTCODE_TOKEN"] = "qc_secret_token_123456"
            store = core.get_store()
            store.save_run(core._base_run(
                run_id="qcr_0123456789abcdef",
                upstream_id="qcr_0123456789abcdef",
                kind="engine_run",
                repo="quantadmin/Quant-Ecosystem",
                task="Fix the bug",
                issue_number=None,
                status="planning",
                requested_by="owner@quantrinity.in",
            ))
            snapshot = {
                "run": {
                    "runId": "qcr_0123456789abcdef",
                    "repoFullName": "quantadmin/Quant-Ecosystem",
                    "goal": "Fix the bug",
                    "requestedBy": "owner@quantrinity.in",
                    "phase": "AWAITING_HUMAN_APPROVAL",
                    "branch": "quantcode/fix-bug",
                    "baseBranch": "main",
                    "changedFiles": ["src/a.ts", "src/b.ts"],
                    "plan": {"goal": "Fix the bug", "steps": [{"title": "Inspect", "status": "done"}], "targetFiles": ["src/a.ts"]},
                    "verificationReceipts": [{"command": "pytest -q", "exitCode": 0, "diffHash": "deadbeef", "verified": True}],
                    "lastReview": {"blocked": False, "comments": [{"file": "src/a.ts", "severity": "P2"}], "summary": {"total": 1, "blocking": 0, "advisory": 1}},
                    "events": [{"type": "event", "phase": "PLANNING", "detail": "planned", "timestamp": "2026-12-20T00:00:00Z"}],
                    "createdAt": "2026-12-20T00:00:00Z",
                    "updatedAt": "2026-12-20T00:02:00Z",
                }
            }
            transport = FakeTransport(lambda call, timeout: (200, {}, json.dumps(snapshot).encode()))
            patch1, patch2 = self._patch(transport)
            with patch1, patch2:
                get_run = self._route("/runs/{run_id}")
                resp = get_run(run_id="qcr_0123456789abcdef", request=FakeRequest(state=verified_state()))
                self.assertEqual(resp.status_code, 200)
                run = response_json(resp)["run"]
                self.assertEqual(run["status"], "awaiting_human_approval")
                self.assertEqual(run["branch"], "quantcode/fix-bug")
                self.assertEqual(run["changed_files"], ["src/a.ts", "src/b.ts"])
                self.assertEqual(run["test_summary"]["status"], "passed")
                self.assertTrue(run["test_summary"]["verified"])
                self.assertEqual(run["risk"], "medium")
                card = run["decision"]
                self.assertEqual(card["branch"], "quantcode/fix-bug")
                self.assertEqual(len(card["changed_files"]), 2)
                self.assertIn("compare/main...quantcode", card["diff_url"])
                self.assertTrue(card["test_summary"]["passed"])
                self.assertFalse(card["auto_merge"])

    def test_pr_review_approval_never_auto_merges(self):
        with Sandbox():
            os.environ["QUANTCODE_TOKEN"] = "qc_secret_token_123456"
            store = core.get_store()
            store.save_run(core._base_run(
                run_id="qcr_reviewrun",
                upstream_id="qcr_reviewrun",
                kind="engine_run",
                repo="quantadmin/Quant-Ecosystem",
                task="Review me",
                issue_number=None,
                status="awaiting_human_approval",
                branch="quantcode/review-me",
                changed_files=["src/a.ts"],
                requested_by="owner@quantrinity.in",
            ))
            review_payload = {"review": {"blocked": False, "comments": [], "summary": {"total": 0, "blocking": 0, "advisory": 0}}}

            def handler(call, timeout):
                if call["url"].endswith("/v1/review/pr"):
                    return 200, {}, json.dumps(review_payload).encode()
                return 404, {}, b"{}"

            transport = FakeTransport(handler)
            patch1, patch2 = self._patch(transport)
            with patch1, patch2:
                pr_route = self._route("/runs/{run_id}/pr-review")
                req = FakeRequest(
                    state=verified_state(),
                    body={"files": [{"file": "src/a.ts", "addedLines": [{"line": 1, "content": "x"}]}], "pr_url": "https://git.quantrinity.in/quantadmin/Quant-Ecosystem/pulls/9"},
                )
                resp = asyncio.run(pr_route(run_id="qcr_reviewrun", request=req))
                self.assertEqual(resp.status_code, 202)
                data = response_json(resp)
                self.assertEqual(data["status"], "approval_required")
                self.assertFalse(data["auto_merge"])
                self.assertFalse(data["merged"])
                approval_id = data["approval_id"]
                self.assertEqual(data["approval"]["kind"], "quantcode_pr")
                self.assertEqual(len(transport.calls), 0)

                pending = response_json(self._route("/approvals")(FakeRequest(state=verified_state())))
                self.assertEqual(pending["count"], 1)
                self.assertEqual(pending["approvals"][0]["status"], "pending")

                approve = self._route("/approvals/{approval_id}/approve")
                approved = asyncio.run(approve(approval_id=approval_id, request=FakeRequest(state=verified_state(), body={})))
                self.assertEqual(approved.status_code, 200)
                result = response_json(approved)
                self.assertTrue(result["ok"])
                self.assertFalse(result["auto_merge"])
                self.assertFalse(result["merged"])
                self.assertFalse(result["result"]["merged"])
                self.assertFalse(result["result"]["auto_merge"])
                self.assertIn("review", result["result"])
                self.assertEqual(len(transport.calls), 1)
                self.assertEqual(transport.calls[0]["url"], "http://127.0.0.1:3110/v1/review/pr")
                self.assertNotIn("/merge", transport.calls[0]["url"])

                replay = asyncio.run(approve(approval_id=approval_id, request=FakeRequest(state=verified_state(), body={})))
                self.assertEqual(replay.status_code, 409)
                self.assertEqual(len(transport.calls), 1)
                all_list = response_json(self._route("/approvals")(FakeRequest(state=verified_state(), query={"all": "1"})))
                self.assertEqual(all_list["approvals"][0]["status"], "approved")

    def test_merge_request_approval_records_only_and_expired_returns_410(self):
        with Sandbox():
            os.environ["QUANTCODE_TOKEN"] = "qc_secret_token_123456"
            store = core.get_store()
            store.save_run(core._base_run(
                run_id="qcr_mergerun",
                upstream_id="qcr_mergerun",
                kind="engine_run",
                repo="quantadmin/Quant-Ecosystem",
                task="Merge me",
                issue_number=None,
                status="awaiting_human_approval",
                branch="quantcode/merge-me",
                requested_by="owner@quantrinity.in",
            ))
            transport = FakeTransport(lambda call, timeout: (500, {}, b"{}"))
            patch1, patch2 = self._patch(transport)
            with patch1, patch2:
                pr_route = self._route("/runs/{run_id}/pr-review")
                resp = asyncio.run(pr_route(run_id="qcr_mergerun", request=FakeRequest(state=verified_state(), body={"merge_requested": True})))
                self.assertEqual(resp.status_code, 202)
                data = response_json(resp)
                self.assertEqual(data["approval"]["action"], "quantcode_pr_merge")
                approval_id = data["approval_id"]

                approve = self._route("/approvals/{approval_id}/approve")
                approved = asyncio.run(approve(approval_id=approval_id, request=FakeRequest(state=verified_state(), body={})))
                self.assertEqual(approved.status_code, 200)
                result = response_json(approved)
                self.assertTrue(result["ok"])
                self.assertFalse(result["auto_merge"])
                self.assertFalse(result["merged"])
                self.assertFalse(result["result"]["executed"])
                self.assertTrue(result["result"]["prepared"])
                self.assertEqual(len(transport.calls), 0)
                self.assertFalse(any("/merge" in call["url"] for call in transport.calls))

                expired = store.create_approval(
                    kind="quantcode_pr",
                    action="quantcode_pr_review",
                    title="Expired review",
                    summary="Expired",
                    risk="low",
                    payload={"run_id": "qcr_mergerun", "files": []},
                    run_id="qcr_mergerun",
                    actor="owner@quantrinity.in",
                    ttl_seconds=-5,
                )
                expired_resp = asyncio.run(approve(approval_id=expired["id"], request=FakeRequest(state=verified_state(), body={})))
                self.assertEqual(expired_resp.status_code, 410)
                self.assertEqual(response_json(expired_resp)["status"], "expired")

    def test_reject_route_and_error_redaction(self):
        with Sandbox():
            secret = "qc_secret_token_123456"
            os.environ["QUANTCODE_TOKEN"] = secret

            def handler(call, timeout):
                return 403, {}, json.dumps({"ok": False, "error": {"code": "FORBIDDEN", "message": f"denied token {secret}"}}).encode()

            transport = FakeTransport(handler)
            create = self._route("/runs", "POST")
            patch1, patch2 = self._patch(transport)
            with patch1, patch2:
                resp = asyncio.run(create(FakeRequest(state=verified_state(), body={"repo": "qg-smoketest/qg-smoke-fixture", "task": "Do it"})))
                self.assertEqual(resp.status_code, 403)
                body = json.dumps(response_json(resp))
                self.assertNotIn(secret, body)

                raised = FakeTransport(lambda call, timeout: urllib.error.URLError(f"network failed Authorization: Bearer {secret}"))
                patch3, patch4 = self._patch(raised)
                with patch3, patch4:
                    resp2 = asyncio.run(create(FakeRequest(state=verified_state(), body={"repo": "qg-smoketest/qg-smoke-fixture", "task": "Do it"})))
                    self.assertEqual(resp2.status_code, 502)
                    self.assertNotIn(secret, json.dumps(response_json(resp2)))

            store = core.get_store()
            approval = store.create_approval(
                kind="quantcode_pr",
                action="quantcode_pr_review",
                title="Review",
                summary="Review",
                risk="low",
                payload={"run_id": "qcr_x", "files": []},
                run_id="qcr_x",
                actor="owner@quantrinity.in",
            )
            reject = self._route("/approvals/{approval_id}/reject")
            rejected = asyncio.run(reject(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={})))
            self.assertEqual(rejected.status_code, 200)
            self.assertEqual(response_json(rejected)["status"], "rejected")
            replay = asyncio.run(reject(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={})))
            self.assertEqual(replay.status_code, 409)

    def test_steer_approval_lifecycle_validation_replay_and_upstream(self):
        with Sandbox():
            secret = "qc_secret_token_123456"
            os.environ["QUANTCODE_TOKEN"] = secret
            store = core.get_store()
            approval = store.create_approval(
                kind="quantcode_pr",
                action="quantcode_pr_review",
                title="Review run",
                summary="Review run",
                risk="low",
                payload={"run_id": None, "files": []},
                run_id=None,
                actor="owner@quantrinity.in",
            )
            steer = self._route("/approvals/{approval_id}/steer")
            spy = {"x-quant-user": "admin", "x-quant-actor-sub": "root", "x-quant-owner": "root"}

            unauth = asyncio.run(steer(approval_id=approval["id"], request=FakeRequest(headers=spy, body={"instruction": "Focus"})))
            self.assertEqual(unauth.status_code, 401)
            self.assertEqual(response_json(unauth)["error"], "unauthorized")

            empty = asyncio.run(steer(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={"instruction": "   "})))
            self.assertEqual(empty.status_code, 400)
            missing = asyncio.run(steer(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={})))
            self.assertEqual(missing.status_code, 400)

            not_found = asyncio.run(steer(approval_id="apr_missing.deadbeef", request=FakeRequest(state=verified_state(), body={"instruction": "Focus"})))
            self.assertEqual(not_found.status_code, 404)

            ok = asyncio.run(steer(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={"instruction": "  Focus on tests  "})))
            self.assertEqual(ok.status_code, 200)
            data = response_json(ok)
            self.assertTrue(data["ok"])
            self.assertEqual(data["status"], "steered")
            self.assertEqual(data["approval_id"], approval["id"])
            self.assertEqual(data["approval"]["id"], approval["id"])
            self.assertEqual(data["approval"]["status"], "steered")
            self.assertEqual(data["approval"]["instruction"], "Focus on tests")
            self.assertEqual(data["instruction"], "Focus on tests")
            self.assertEqual(data["approval"]["steered_by"], "owner@quantrinity.in")
            self.assertFalse(data["upstream"]["attempted"])
            stored = store.get_approval(approval["id"])
            self.assertEqual(stored["status"], "steered")
            self.assertEqual(stored["instruction"], "Focus on tests")
            audit = store.audit_log(50)
            self.assertTrue(any(entry["event"] == "approval_steered" for entry in audit))

            replay = asyncio.run(steer(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={"instruction": "again"})))
            self.assertEqual(replay.status_code, 409)
            approve = self._route("/approvals/{approval_id}/approve")
            reject = self._route("/approvals/{approval_id}/reject")
            self.assertEqual(asyncio.run(approve(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={}))).status_code, 409)
            self.assertEqual(asyncio.run(reject(approval_id=approval["id"], request=FakeRequest(state=verified_state(), body={}))).status_code, 409)

            expired = store.create_approval(
                kind="quantcode_pr",
                action="quantcode_pr_review",
                title="Expired",
                summary="Expired",
                risk="low",
                payload={"run_id": None, "files": []},
                run_id=None,
                actor="owner@quantrinity.in",
                ttl_seconds=-5,
            )
            expired_resp = asyncio.run(steer(approval_id=expired["id"], request=FakeRequest(state=verified_state(), body={"instruction": "Too late"})))
            self.assertEqual(expired_resp.status_code, 410)
            self.assertEqual(response_json(expired_resp)["status"], "expired")

            with_run = store.create_approval(
                kind="quantcode_pr",
                action="quantcode_pr_review",
                title="Steer run",
                summary="Steer run",
                risk="low",
                payload={"run_id": "qcr_steerrun", "files": []},
                run_id="qcr_steerrun",
                actor="owner@quantrinity.in",
            )
            transport = FakeTransport(lambda call, timeout: (200, {}, b'{"ok":true}'))
            patch1, patch2 = self._patch(transport)
            with patch1, patch2:
                forwarded = asyncio.run(steer(approval_id=with_run["id"], request=FakeRequest(state=verified_state(), body={"instruction": "Narrow the scope"})))
            self.assertEqual(forwarded.status_code, 200)
            forwarded_data = response_json(forwarded)
            self.assertTrue(forwarded_data["upstream"]["attempted"])
            self.assertTrue(forwarded_data["upstream"]["ok"])
            self.assertEqual(forwarded_data["approval"]["steer"]["instruction"], "Narrow the scope")
            self.assertEqual(len(transport.calls), 1)
            call = transport.calls[0]
            self.assertEqual(call["method"], "POST")
            self.assertEqual(call["url"], "http://127.0.0.1:3110/v1/quantcode/runs/qcr_steerrun/steer")
            self.assertEqual(call["headers"].get("authorization"), f"token {secret}")
            self.assertEqual(json.loads(call["body"]), {"instruction": "Narrow the scope"})
            self.assertNotIn(secret, json.dumps(forwarded_data))


class BridgeToolTests(unittest.TestCase):
    def test_tools_fail_closed_without_auth(self):
        with Sandbox():
            transport = FakeTransport()
            with mock.patch.object(core, "_transport", transport):
                self.assertEqual(json.loads(tools.quantcode_list_repos({}))["error"], "unauthorized")
                self.assertEqual(json.loads(tools.quantcode_dispatch_task({"repo": "a/b", "task": "x"}))["error"], "unauthorized")
                self.assertEqual(json.loads(tools.quantcode_run_status({"run_id": "qc-1"}))["error"], "unauthorized")
                self.assertEqual(json.loads(tools.quantcode_request_pr_review({"run_id": "qc-1"}))["error"], "unauthorized")
                self.assertEqual(len(transport.calls), 0)

    def test_tools_use_verified_session_and_env(self):
        with Sandbox():
            os.environ["QUANTCODE_TOKEN"] = "qc_secret_token_123456"

            def handler(call, timeout):
                if call["url"].endswith("/quantcode/api/dispatch"):
                    return 202, {}, json.dumps({"ok": True, "job": DISPATCH_JOB}).encode()
                if call["url"].endswith("/quantcode/api/status"):
                    return 200, {}, json.dumps({"ok": True, "recentJobs": [{"jobId": "qc-abc123", "status": "RUNNING", "repoFullName": "qg-smoketest/qg-smoke-fixture", "issueNumber": 1, "issueTitle": "Fix login", "plan": "Partial plan", "dispatchError": None}]}).encode()
                if call["url"].endswith("/v1/review/pr"):
                    return 200, {}, json.dumps({"review": {"blocked": False, "comments": [], "summary": {"total": 0, "blocking": 0, "advisory": 0}}}).encode()
                if "/api/v1/user/repos" in call["url"]:
                    return 200, {}, json.dumps([{"full_name": "qg-smoketest/qg-smoke-fixture", "name": "qg-smoke-fixture", "owner": {"login": "qg-smoketest"}}]).encode()
                return 404, {}, b"{}"

            transport = FakeTransport(handler)
            with mock.patch.object(core, "_transport", transport):
                repos = json.loads(tools.quantcode_list_repos({"limit": 5}))
                self.assertTrue(repos["ok"])
                self.assertEqual(repos["count"], 1)

                dispatched = json.loads(tools.quantcode_dispatch_task({"repo": "qg-smoketest/qg-smoke-fixture", "task": "Fix it"}))
                self.assertTrue(dispatched["ok"])
                self.assertEqual(dispatched["run"]["id"], "qc-abc123")
                self.assertEqual(dispatched["run"]["status"], "queued")
                self.assertEqual(json.loads(transport.calls[-1]["body"])["issueNumber"], 1)

                status = json.loads(tools.quantcode_run_status({"run_id": "qc-abc123"}))
                self.assertTrue(status["ok"])
                self.assertEqual(status["run"]["status"], "running")
                self.assertEqual(status["run"]["decision"]["branch"], "quantcode/issue-1-fix-login")

                review_card = json.loads(tools.quantcode_request_pr_review({"run_id": "qc-abc123"}))
                self.assertEqual(review_card["status"], "approval_required")
                self.assertFalse(review_card["auto_merge"])
                approval_id = review_card["approval_id"]
                before = len(transport.calls)
                executed = json.loads(tools.quantcode_request_pr_review({"run_id": "qc-abc123", "approval_id": approval_id}))
                self.assertTrue(executed["ok"])
                self.assertFalse(executed["auto_merge"])
                self.assertEqual(len(transport.calls), before + 1)
                self.assertTrue(transport.calls[-1]["url"].endswith("/v1/review/pr"))
                replay = json.loads(tools.quantcode_request_pr_review({"run_id": "qc-abc123", "approval_id": approval_id}))
                self.assertEqual(replay["status"], "conflict")
                self.assertEqual(len(transport.calls), before + 1)

    def test_tool_session_identity_without_env_token(self):
        with Sandbox():
            def handler(call, timeout):
                if call["url"].endswith("/quantcode/api/dispatch"):
                    return 202, {}, json.dumps({"ok": True, "job": DISPATCH_JOB}).encode()
                return 404, {}, b"{}"

            transport = FakeTransport(handler)
            session = SimpleNamespace(user_id="alice", access_token="alice_gitea_pat_123456")
            with mock.patch.object(core, "_transport", transport):
                result = json.loads(tools.quantcode_dispatch_task({"repo": "qg-smoketest/qg-smoke-fixture", "task": "Fix"}, verified_session=session))
                self.assertTrue(result["ok"])
                call = transport.calls[0]
                self.assertEqual(call["headers"].get("authorization"), "token alice_gitea_pat_123456")
                self.assertEqual(result["run"]["requested_by"], "alice")


if __name__ == "__main__":
    unittest.main()
