"""Unit tests for the quanty-phone-control Host 1 plugin (stdlib unittest; runs without pytest/fastapi).

Run:  python -m unittest discover -s plugins/quanty-phone-control/tests -v
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))


def _ensure_fastapi_shim() -> None:
    """plugin_api imports fastapi's APIRouter/HTTPException/Header/Request. Local CI for this test
    may not have fastapi installed; install a minimal shim so the route functions are still tested
    directly (no ASGI server needed)."""
    try:
        import fastapi  # noqa: F401
        return
    except Exception:
        pass

    class HTTPException(Exception):
        def __init__(self, status_code: int = 500, detail=None, **kwargs):
            if "status" in kwargs:
                status_code = kwargs["status"]
            self.status_code = int(status_code)
            self.detail = detail
            super().__init__(detail)

    class APIRouter:
        def __init__(self):
            self.routes = []

        def _decorator(self, method: str, path: str):
            def deco(fn):
                self.routes.append((method, path, fn))
                return fn

            return deco

        def get(self, path: str, **kwargs):
            return self._decorator("GET", path)

        def post(self, path: str, **kwargs):
            return self._decorator("POST", path)

        def put(self, path: str, **kwargs):
            return self._decorator("PUT", path)

        def delete(self, path: str, **kwargs):
            return self._decorator("DELETE", path)

    def Header(default=None, **kwargs):
        if default is None:
            return ""
        return default

    class Request:  # pragma: no cover - only used for isinstance annotations
        pass

    shim = types.ModuleType("fastapi")
    shim.APIRouter = APIRouter
    shim.HTTPException = HTTPException
    shim.Header = Header
    shim.Request = Request
    sys.modules["fastapi"] = shim


def _load_plugin_api():
    _ensure_fastapi_shim()
    name = "quanty_phone_control_plugin_api_test"
    path = PLUGIN_ROOT / "dashboard" / "plugin_api.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


import phone_store as store_mod  # noqa: E402
import phone_tools as tools_mod  # noqa: E402
import phone_schemas as schemas_mod  # noqa: E402

TEST_SECRET = "unit-test-ticket-secret-0123456789abcdef"
ALLOWED_PKG = "com.example.browser"


class FakeRequest:
    def __init__(self, payload, state=None):
        self._payload = payload
        self.state = state if state is not None else types.SimpleNamespace()

    async def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def verified_state(email="owner@quantrinity.in"):
    session = types.SimpleNamespace(
        user_id="usr_1",
        email=email,
        provider="self-hosted",
        access_token="sess_access_token_value",
    )
    return types.SimpleNamespace(session=session)


class PluginTestBase(unittest.TestCase):
    def setUp(self):
        self._old_data_dir = os.environ.get("QUANTY_PHONE_DATA_DIR")
        self._old_secret = os.environ.get("QUANTY_PHONE_TICKET_SECRET")
        self._tmp = tempfile.TemporaryDirectory(prefix="quanty-phone-test-")
        os.environ["QUANTY_PHONE_DATA_DIR"] = self._tmp.name
        os.environ["QUANTY_PHONE_TICKET_SECRET"] = TEST_SECRET
        tools_mod.reset_store_cache()
        self.store = tools_mod.get_store()
        self.assertEqual(self.store.ticket_secret, TEST_SECRET)

    def tearDown(self):
        tools_mod.reset_store_cache()
        self._tmp.cleanup()
        if self._old_data_dir is None:
            os.environ.pop("QUANTY_PHONE_DATA_DIR", None)
        else:
            os.environ["QUANTY_PHONE_DATA_DIR"] = self._old_data_dir
        if self._old_secret is None:
            os.environ.pop("QUANTY_PHONE_TICKET_SECRET", None)
        else:
            os.environ["QUANTY_PHONE_TICKET_SECRET"] = self._old_secret

    def pair(self, name="Test Pixel"):
        minted = self.store.mint_pairing_code()
        result = self.store.complete_pairing(
            minted["code"],
            device_info={"name": name, "platform": "android", "model": "Pixel 9"},
        )
        return minted, result

    def policy_allow(self, device_id, packages=(ALLOWED_PKG,)):
        return self.store.set_policy(device_id, allowed_packages=list(packages))


class StoreAndTicketTests(PluginTestBase):
    def test_pairing_code_one_time_and_token_hashOnly(self):
        minted = self.store.mint_pairing_code()
        self.assertTrue(minted["uri"].startswith("quanty://pair?code="))
        self.assertIn(minted["code"], minted["uri"])
        self.assertGreater(minted["expires_in"], 0)
        code = minted["code"]

        con = sqlite3.connect(self.store.db_path)
        try:
            rows = con.execute("SELECT code_hash FROM pairing_codes").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertNotEqual(rows[0][0], code)
            self.assertEqual(rows[0][0], hashlib.sha256(("quanty-pair:" + code).encode()).hexdigest())
        finally:
            con.close()

        paired = self.store.complete_pairing(
            code,
            device_info={"name": "Pixel 9", "platform": "android", "capabilities": ["accessibility"]},
        )
        token = paired["device_token"]
        device_id = paired["device_id"]
        self.assertTrue(paired["paired"])
        self.assertGreaterEqual(len(token), 32)
        self.assertEqual(paired["hmac_secret"], TEST_SECRET)
        self.assertEqual(paired["policy"]["allowed_packages"], [])  # fail-closed default
        self.assertNotIn(token, json.dumps(paired["device"]))
        self.assertNotIn("token_hash", paired["device"])

        con = sqlite3.connect(self.store.db_path)
        try:
            stored_hash = con.execute(
                "SELECT token_hash FROM devices WHERE device_id=?", (device_id,)
            ).fetchone()[0]
            self.assertNotEqual(stored_hash, token)
            self.assertEqual(stored_hash, hashlib.sha256(token.encode()).hexdigest())
            # One-time code: marked used and cannot be replayed.
            used = con.execute("SELECT used_at FROM pairing_codes WHERE code_hash=?",
                               (hashlib.sha256(("quanty-pair:" + code).encode()).hexdigest(),)).fetchone()[0]
            self.assertIsNotNone(used)
        finally:
            con.close()

        with self.assertRaises(store_mod.ConflictError) as ctx:
            self.store.complete_pairing(code)
        self.assertEqual(ctx.exception.code, "PAIRING_CODE_USED")

        with self.assertRaises(store_mod.NotFoundError) as ctx:
            self.store.complete_pairing("not-a-real-code")
        self.assertEqual(ctx.exception.code, "PAIRING_CODE_INVALID")

        # Expired code is rejected.
        minted2 = self.store.mint_pairing_code()
        con = sqlite3.connect(self.store.db_path)
        try:
            con.execute("UPDATE pairing_codes SET expires_at=? WHERE code_hash=?",
                        (time.time() - 5, hashlib.sha256(("quanty-pair:" + minted2["code"]).encode()).hexdigest()))
            con.commit()
        finally:
            con.close()
        with self.assertRaises(store_mod.ConflictError) as ctx:
            self.store.complete_pairing(minted2["code"])
        self.assertEqual(ctx.exception.code, "PAIRING_CODE_EXPIRED")

    def test_device_token_required_and_verified(self):
        _, paired = self.pair()
        device_id = paired["device_id"]
        token = paired["device_token"]

        with self.assertRaises(store_mod.UnauthorizedError) as ctx:
            self.store.claim_pending(device_id, None)
        self.assertEqual(ctx.exception.status, 401)
        with self.assertRaises(store_mod.UnauthorizedError):
            self.store.claim_pending(device_id, "")
        with self.assertRaises(store_mod.UnauthorizedError):
            self.store.claim_pending(device_id, "short")
        with self.assertRaises(store_mod.ForbiddenError) as ctx:
            self.store.claim_pending(device_id, "x" * 43)
        self.assertEqual(ctx.exception.status, 403)

        claimed = self.store.claim_pending(device_id, token)
        self.assertEqual(claimed["requests"], [])

        # Route-level 401 without token, 403 with wrong token, 200 with right token.
        api = _load_plugin_api()
        with self.assertRaises(Exception) as ctx:
            api.claim_pending(device_id, x_quanty_device_token="")
        self.assertEqual(getattr(ctx.exception, "status_code", None), 401)
        with self.assertRaises(Exception) as ctx:
            api.claim_pending(device_id, x_quanty_device_token="y" * 43)
        self.assertEqual(getattr(ctx.exception, "status_code", None), 403)
        response = api.claim_pending(device_id, x_quanty_device_token=token)
        self.assertEqual(response["requests"], [])

    def test_queue_claim_lease_result_flow(self):
        _, paired = self.pair()
        device_id = paired["device_id"]
        token = paired["device_token"]
        self.policy_allow(device_id)

        requests = []
        for index in range(5):
            req = self.store.enqueue_command(
                device_id, "phone_tap", {"x": 10 + index, "y": 20 + index}, request_id=f"req_test_{index:02d}"
            )
            requests.append(req)
        self.assertEqual(len(self.store.list_requests(device_id)), 5)

        claimed = self.store.claim_pending(device_id, token)
        self.assertEqual(len(claimed["requests"]), 4)  # max 4 under lease
        self.assertEqual(claimed["lease_seconds"], 35)
        for item in claimed["requests"]:
            self.assertEqual(item["status"], "claimed")
            self.assertTrue(item["lease_id"])
            self.assertGreater(item["lease_until"], time.time())
            self.assertIn("payload", item)

        # Active leases are not reclaimed while another request remains queued.
        second = self.store.claim_pending(device_id, token)
        self.assertEqual(len(second["requests"]), 1)
        self.assertEqual(second["requests"][0]["request_id"], "req_test_04")
        third = self.store.claim_pending(device_id, token)
        self.assertEqual(third["requests"], [])

        first = claimed["requests"][0]
        with self.assertRaises(store_mod.ConflictError) as ctx:
            self.store.complete_request(
                device_id, token, first["request_id"], {"ok": True}, lease="wrong-lease"
            )
        self.assertEqual(ctx.exception.code, "LEASE_MISMATCH")

        completed = self.store.complete_request(
            device_id,
            token,
            first["request_id"],
            {"ok": True, "tapped": True},
            lease=first["lease_id"],
        )
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["result"], {"ok": True, "tapped": True})
        self.assertIsNotNone(completed["completed_at"])
        self.assertEqual(self.store.get_request(first["request_id"])["status"], "completed")

        # Failed result is recorded as failed with error text.
        second_item = claimed["requests"][1]
        failed = self.store.complete_request(
            device_id,
            token,
            second_item["request_id"],
            {"ok": False, "error": "PACKAGE_NOT_ALLOWED"},
        )
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error"], "PACKAGE_NOT_ALLOWED")

        # Expired lease is reclaimed back to queued and claimable again.
        con = sqlite3.connect(self.store.db_path)
        try:
            con.execute(
                "UPDATE requests SET lease_until=? WHERE request_id=?",
                (time.time() - 1, claimed["requests"][2]["request_id"]),
            )
            con.commit()
        finally:
            con.close()
        reclaimed = self.store.claim_pending(device_id, token)
        self.assertEqual([r["request_id"] for r in reclaimed["requests"]], [claimed["requests"][2]["request_id"]])

        audit = self.store.list_audit(limit=100)
        events = [entry["event"] for entry in audit["entries"]]
        self.assertIn("command_enqueued", events)
        self.assertIn("command_result", events)
        self.assertIn("device_polled", events)

    def test_allowlist_enforcement_server_side(self):
        _, paired = self.pair()
        device_id = paired["device_id"]
        token = paired["device_token"]

        # Default policy has an empty allowlist (fail-closed).
        result = tools_mod.call_tool(
            "phone_open_app",
            {"device_id": device_id, "package_name": ALLOWED_PKG, "wait_seconds": 0},
        )
        self.assertFalse(result["ok"])
        self.assertIn(result["error"], ("NO_ALLOWLIST", "PACKAGE_NOT_ALLOWED"))
        self.assertEqual(self.store.list_requests(device_id), [])

        result = tools_mod.call_tool(
            "phone_read_screen", {"device_id": device_id, "wait_seconds": 0}
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "NO_ALLOWLIST")
        self.assertEqual(self.store.list_requests(device_id), [])

        # phone_list_apps is allowlist-exempt so the UI can discover packages, but still queued.
        listed = tools_mod.call_tool(
            "phone_list_apps", {"device_id": device_id, "wait_seconds": 0}
        )
        self.assertTrue(listed["ok"])
        self.assertEqual(listed["status"], "pending")
        self.assertEqual(len(self.store.list_requests(device_id)), 1)

        # Setting the allowlist enables only listed packages.
        self.policy_allow(device_id, [ALLOWED_PKG])
        denied = tools_mod.call_tool(
            "phone_open_app",
            {"device_id": device_id, "package_name": "com.evil.app", "wait_seconds": 0},
        )
        self.assertFalse(denied["ok"])
        self.assertEqual(denied["error"], "PACKAGE_NOT_ALLOWED")
        self.assertEqual(len(self.store.list_requests(device_id)), 1)

        allowed = tools_mod.call_tool(
            "phone_open_app",
            {"device_id": device_id, "package_name": ALLOWED_PKG, "wait_seconds": 0},
        )
        self.assertTrue(allowed["ok"])
        self.assertEqual(allowed["status"], "pending")
        pending = self.store.claim_pending(device_id, token)["requests"]
        self.assertEqual(len(pending), 2)
        open_req = [r for r in pending if r["tool"] == "phone_open_app"][0]
        self.assertEqual(open_req["payload"]["packageName"], ALLOWED_PKG)

        # Clearing the allowlist fails closed again.
        self.store.set_policy(device_id, allowed_packages=[])
        with self.assertRaises(store_mod.PolicyError) as ctx:
            self.store.check_tool_policy(device_id, "phone_tap", {})
        self.assertEqual(ctx.exception.code, "NO_ALLOWLIST")

    def test_ticket_issue_verify_replay_expired_invalid(self):
        target = store_mod.compute_target("phone_type_text", node_id="n7", text="hello @ world")
        self.assertTrue(target.startswith("type:n7:"))
        self.assertEqual(
            store_mod.compute_target("phone_open_url", url="https://example.com/a?b=1"),
            "url:https://example.com/a?b=1",
        )
        self.assertEqual(
            store_mod.compute_target("phone_share", text="hi"),
            "share:sha256:" + hashlib.sha256("hi".encode()).hexdigest(),
        )

        ticket = self.store.issue_ticket("phone_type_text", target)
        self.assertTrue(ticket.ticket.startswith("qt1."))
        parts = ticket.ticket.split(".")
        self.assertEqual(len(parts), 3)
        payload_bytes = base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4))
        payload = json.loads(payload_bytes.decode())
        self.assertEqual(payload["ticketId"], ticket.ticket_id)
        self.assertEqual(payload["action"], "phone_type_text")
        self.assertEqual(payload["target"], target)
        self.assertEqual(payload["expiresAt"], ticket.expires_at)
        self.assertEqual(payload["nonce"], ticket.nonce)

        canonical = (
            f"{payload['ticketId']}|{payload['action']}|{payload['target']}|"
            f"{payload['expiresAt']}|{payload['nonce']}"
        )
        expected_sig = hmac.new(
            TEST_SECRET.encode(), canonical.encode(), hashlib.sha256
        ).hexdigest()
        self.assertEqual(parts[2], expected_sig)

        verified = self.store.verify_ticket(
            ticket.ticket, action="phone_type_text", target=target
        )
        self.assertEqual(verified["nonce"], ticket.nonce)

        # Replay rejected with TICKET_REPLAYED (HTTP 409).
        with self.assertRaises(store_mod.TicketReplayedError) as ctx:
            self.store.verify_ticket(ticket.ticket, action="phone_type_text", target=target)
        self.assertEqual(ctx.exception.code, "TICKET_REPLAYED")
        self.assertEqual(ctx.exception.status, 409)

        # Tampered signature -> TICKET_INVALID.
        bad_sig = parts[0] + "." + parts[1] + "." + ("0" * len(parts[2]))
        with self.assertRaises(store_mod.TicketInvalidError) as ctx:
            self.store.verify_ticket(bad_sig, action="phone_type_text", target=target)
        self.assertEqual(ctx.exception.code, "TICKET_INVALID")

        # Wrong action / target -> TICKET_INVALID.
        other = self.store.issue_ticket("phone_type_text", target)
        with self.assertRaises(store_mod.TicketInvalidError):
            self.store.verify_ticket(other.ticket, action="phone_share", target=target)
        with self.assertRaises(store_mod.TicketInvalidError):
            self.store.verify_ticket(other.ticket, action="phone_type_text", target=target + "x")

        # Malformed and missing tickets.
        with self.assertRaises(store_mod.TicketInvalidError):
            self.store.verify_ticket("not-a-ticket", action="phone_type_text", target=target)
        with self.assertRaises(store_mod.ApprovalRequiredError) as ctx:
            self.store.verify_ticket("", action="phone_type_text", target=target)
        self.assertEqual(ctx.exception.code, "APPROVAL_REQUIRED")

        # Expired ticket -> TICKET_EXPIRED (and nonce is not burned).
        expired = self.store.issue_ticket("phone_type_text", target, ttl_seconds=-10)
        with self.assertRaises(store_mod.TicketExpiredError) as ctx:
            self.store.verify_ticket(expired.ticket, action="phone_type_text", target=target)
        self.assertEqual(ctx.exception.code, "TICKET_EXPIRED")

        # One-time nonce from an unconsumed fresh ticket still works after expiry checks.
        fresh = self.store.issue_ticket("phone_type_text", target)
        self.assertEqual(
            self.store.verify_ticket(fresh.ticket, action="phone_type_text", target=target)["nonce"],
            fresh.nonce,
        )

    def test_approval_gated_destructive_tool_no_pending_until_approved(self):
        _, paired = self.pair()
        device_id = paired["device_id"]
        token = paired["device_token"]
        self.policy_allow(device_id)

        result = tools_mod.call_tool(
            "phone_type_text",
            {"device_id": device_id, "node_id": "n3", "text": "secret typing value", "wait_seconds": 0},
        )
        self.assertFalse(result["ok"])
        self.assertTrue(result["approval_required"])
        self.assertEqual(result["status"], "approval_pending")
        approval_id = result["approval_id"]
        self.assertTrue(approval_id.startswith("apr_"))
        # Nothing enqueued before approval.
        self.assertEqual(self.store.list_requests(device_id), [])
        approvals = self.store.list_approvals()["approvals"]
        self.assertEqual(len(approvals), 1)
        self.assertEqual(approvals[0]["status"], "pending")
        self.assertNotIn("secret typing value", json.dumps(approvals))

        decided = self.store.decide_approval(approval_id, approve=True, actor="unit-test")
        self.assertEqual(decided["approval"]["status"], "approved")
        request = decided["request"]
        self.assertIsNotNone(request)
        self.assertEqual(request["tool"], "phone_type_text")
        self.assertEqual(request["payload"]["nodeId"], "n3")
        self.assertEqual(request["payload"]["text"], "secret typing value")
        ticket_str = request["payload"]["approvalTicket"]
        self.assertTrue(ticket_str.startswith("qt1."))
        self.assertEqual(decided["approval"]["request_id"], request["request_id"])
        self.assertEqual(len(self.store.list_requests(device_id)), 1)

        # Server consumed the nonce when dispatching; replaying the ticket is rejected.
        target = store_mod.compute_target("phone_type_text", node_id="n3", text="secret typing value")
        with self.assertRaises(store_mod.TicketReplayedError):
            self.store.verify_ticket(ticket_str, action="phone_type_text", target=target)

        # Device claims the command and sees the signed ticket in payload.
        claimed = self.store.claim_pending(device_id, token)["requests"]
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0]["payload"]["approvalTicket"], ticket_str)

        # Verify the same ticket is signed correctly for the device's canonical payload.
        data = store_mod.verify_ticket_signature(
            TEST_SECRET,
            ticket_str,
            action="phone_type_text",
            target=target,
            now=ticket_str and time.time() - 1,
        )
        self.assertEqual(data["action"], "phone_type_text")

        # Deny flow creates no request.
        result2 = tools_mod.call_tool(
            "phone_type_text",
            {"device_id": device_id, "node_id": "n4", "text": "denied text", "wait_seconds": 0},
        )
        denied = self.store.decide_approval(result2["approval_id"], approve=False, actor="unit-test")
        self.assertEqual(denied["approval"]["status"], "denied")
        self.assertIsNone(denied["request"])
        self.assertEqual(len(self.store.list_requests(device_id)), 1)

        # Explicit ticket path enqueues directly; replay is rejected by the tool.
        target3 = store_mod.compute_target("phone_type_text", node_id="n5", text="direct ticketed")
        ticket3 = self.store.issue_ticket("phone_type_text", target3)
        direct = tools_mod.call_tool(
            "phone_type_text",
            {
                "device_id": device_id,
                "node_id": "n5",
                "text": "direct ticketed",
                "approval_ticket": ticket3.ticket,
                "wait_seconds": 0,
            },
        )
        self.assertTrue(direct["ok"])
        self.assertEqual(direct["status"], "pending")
        replay = tools_mod.call_tool(
            "phone_type_text",
            {
                "device_id": device_id,
                "node_id": "n5",
                "text": "direct ticketed",
                "approval_ticket": ticket3.ticket,
                "wait_seconds": 0,
            },
        )
        self.assertFalse(replay["ok"])
        self.assertEqual(replay["error"], "TICKET_REPLAYED")

        expired = self.store.issue_ticket("phone_type_text", target3, ttl_seconds=-5)
        expired_result = tools_mod.call_tool(
            "phone_type_text",
            {
                "device_id": device_id,
                "node_id": "n5",
                "text": "direct ticketed",
                "approval_ticket": expired.ticket,
                "wait_seconds": 0,
            },
        )
        self.assertEqual(expired_result["error"], "TICKET_EXPIRED")

        bad = expired.ticket[:-4] + "0000"
        invalid_result = tools_mod.call_tool(
            "phone_type_text",
            {
                "device_id": device_id,
                "node_id": "n5",
                "text": "direct ticketed",
                "approval_ticket": bad,
                "wait_seconds": 0,
            },
        )
        self.assertEqual(invalid_result["error"], "TICKET_INVALID")

    def test_open_url_and_share_approval_targets(self):
        _, paired = self.pair()
        device_id = paired["device_id"]
        self.policy_allow(device_id)

        url = "https://example.com/account?secret=supersecretquery"
        result = tools_mod.call_tool(
            "phone_open_url", {"device_id": device_id, "url": url, "wait_seconds": 0}
        )
        self.assertTrue(result["approval_required"])
        approval_id = result["approval_id"]
        self.assertEqual(store_mod.compute_target("phone_open_url", url=url),
                         "url:" + url)
        # Approval target is redacted for display while stored target stays exact.
        self.assertNotIn("supersecretquery", json.dumps(self.store.get_approval(approval_id)))
        decided = self.store.decide_approval(approval_id, approve=True, actor="unit-test")
        request = decided["request"]
        self.assertEqual(request["tool"], "phone_open_url")
        self.assertEqual(request["payload"]["url"], url)
        ticket_str = request["payload"]["approvalTicket"]
        verified = store_mod.verify_ticket_signature(
            TEST_SECRET,
            ticket_str,
            action="phone_open_url",
            target="url:" + url,
            now=time.time() - 1,
        )
        self.assertEqual(verified["target"], "url:" + url)

        share = tools_mod.call_tool(
            "phone_share",
            {"device_id": device_id, "text": "confidential share body", "title": "T", "wait_seconds": 0},
        )
        self.assertTrue(share["approval_required"])
        approval_share = self.store.get_approval(share["approval_id"])
        expected_target = "share:sha256:" + hashlib.sha256(b"confidential share body").hexdigest()
        self.assertEqual(approval_share["target"], expected_target)
        self.assertNotIn("confidential share body", json.dumps(approval_share))
        decided_share = self.store.decide_approval(share["approval_id"], approve=True, actor="unit-test")
        share_ticket = decided_share["request"]["payload"]["approvalTicket"]
        store_mod.verify_ticket_signature(
            TEST_SECRET,
            share_ticket,
            action="phone_share",
            target=expected_target,
            now=time.time() - 1,
        )

    def test_secret_redaction_in_audit_and_devices(self):
        minted, paired = self.pair()
        device_id = paired["device_id"]
        token = paired["device_token"]
        self.policy_allow(device_id)
        result = tools_mod.call_tool(
            "phone_share",
            {"device_id": device_id, "text": "TOPSECRET-SHARE-TEXT", "wait_seconds": 0},
        )
        decided = self.store.decide_approval(result["approval_id"], approve=True, actor="unit-test")
        req = decided["request"]
        claimed = self.store.claim_pending(device_id, token)["requests"]
        self.assertEqual(len(claimed), 1)
        self.store.complete_request(
            device_id,
            token,
            req["request_id"],
            {"ok": True, "base64": "BASE64SHOULDNOTBEINAUDIT", "token": "raw-token-value"},
            lease=claimed[0]["lease_id"],
        )

        audit_json = json.dumps(self.store.list_audit(limit=500))
        devices_json = json.dumps(self.store.list_devices())
        approvals_json = json.dumps(self.store.list_approvals())
        for needle in (
            token,
            TEST_SECRET,
            minted["code"],
            "TOPSECRET-SHARE-TEXT",
            "BASE64SHOULDNOTBEINAUDIT",
        ):
            self.assertNotIn(needle, audit_json)
            self.assertNotIn(needle, devices_json)
            self.assertNotIn(needle, approvals_json)
        self.assertNotIn("token_hash", devices_json)
        self.assertNotIn("approvalTicket", audit_json.replace('"ticket_id"', ""))

        redacted = store_mod.redact_detail(
            {
                "token": "abc123",
                "password": "hunter2",
                "approvalTicket": "qt1.abc.def",
                "note": "Bearer abcdefghijklmnop",
            }
        )
        sanitized = json.dumps(redacted)
        for needle in ("abc123", "hunter2", "qt1.abc.def", "abcdefghijklmnop"):
            self.assertNotIn(needle, sanitized)


class RouteTests(PluginTestBase):
    def setUp(self):
        super().setUp()
        self.api = _load_plugin_api()

    def test_pairing_queue_policy_routes(self):
        api = self.api
        minted = asyncio.run(api.create_pairing_code(FakeRequest({})))
        self.assertTrue(minted["uri"].startswith("quanty://pair?code="))

        paired = asyncio.run(
            api.pair_device(
                FakeRequest(
                    {
                        "code": minted["code"],
                        "name": "Route Pixel",
                        "platform": "android",
                        "model": "Pixel 9",
                    }
                )
            )
        )
        device_id = paired["device_id"]
        token = paired["device_token"]
        self.assertEqual(len(token) >= 32, True)

        devices = api.list_devices()
        self.assertEqual(len(devices["devices"]), 1)
        self.assertNotIn("token_hash", json.dumps(devices))
        self.assertNotIn(token, json.dumps(devices))

        # Device update route.
        updated = asyncio.run(
            api.register_device(
                device_id,
                FakeRequest({"name": "Renamed Pixel", "capabilities": ["accessibility", "screenshot"]}),
            )
        )
        self.assertEqual(updated["status"], "registered")
        self.assertEqual(updated["device"]["name"], "Renamed Pixel")

        # Policy route (fail-closed -> allowlist).
        policy = asyncio.run(
            api.set_device_policy(
                device_id, FakeRequest({"allowed_packages": [ALLOWED_PKG]})
            )
        )
        self.assertEqual(policy["device"]["policy"]["allowed_packages"], [ALLOWED_PKG])

        # Pending route requires device token (401 without, 403 wrong).
        with self.assertRaises(Exception) as ctx:
            api.claim_pending(device_id, x_quanty_device_token="")
        self.assertEqual(getattr(ctx.exception, "status_code", None), 401)
        with self.assertRaises(Exception) as ctx:
            api.claim_pending(device_id, x_quanty_device_token="z" * 43)
        self.assertEqual(getattr(ctx.exception, "status_code", None), 403)

        # Enqueue through a tool (tap) and claim via the route.
        tapped = tools_mod.call_tool(
            "phone_tap",
            {"device_id": device_id, "x": 10, "y": 20, "wait_seconds": 0},
        )
        self.assertTrue(tapped["ok"])
        self.assertEqual(tapped["status"], "pending")
        request_id = tapped["request_id"]

        claimed = api.claim_pending(device_id, x_quanty_device_token=token)
        self.assertEqual(len(claimed["requests"]), 1)
        self.assertEqual(claimed["requests"][0]["request_id"], request_id)
        lease_id = claimed["requests"][0]["lease_id"]

        with self.assertRaises(Exception) as ctx:
            asyncio.run(
                api.submit_result(
                    device_id,
                    request_id,
                    FakeRequest({"result": {"ok": True}}),
                    x_quanty_device_token="",
                )
            )
        self.assertEqual(getattr(ctx.exception, "status_code", None), 401)

        recorded = asyncio.run(
            api.submit_result(
                device_id,
                request_id,
                FakeRequest({"result": {"ok": True, "tapped": True}, "lease": lease_id}),
                x_quanty_device_token=token,
            )
        )
        self.assertEqual(recorded["status"], "recorded")
        self.assertEqual(recorded["request"]["status"], "completed")
        self.assertEqual(recorded["request"]["result"]["tapped"], True)

        fetched = api.get_request(request_id)
        self.assertEqual(fetched["request"]["status"], "completed")
        audit = api.get_audit(limit=50)
        self.assertGreaterEqual(audit["count"], 1)

    def test_approval_routes(self):
        api = self.api
        minted = asyncio.run(api.create_pairing_code(FakeRequest({})))
        paired = asyncio.run(api.pair_device(FakeRequest({"code": minted["code"], "name": "Approval Pixel"})))
        device_id = paired["device_id"]
        token = paired["device_token"]
        asyncio.run(api.set_device_policy(device_id, FakeRequest({"allowed_packages": [ALLOWED_PKG]})))

        result = tools_mod.call_tool(
            "phone_type_text",
            {"device_id": device_id, "node_id": "n1", "text": "approved via route", "wait_seconds": 0},
        )
        approval_id = result["approval_id"]
        pending = api.list_approvals(status="pending")
        self.assertEqual(len(pending["approvals"]), 1)

        approved = asyncio.run(
            api.approve_approval(approval_id, FakeRequest({"actor": "route-test"}))
        )
        self.assertEqual(approved["approval"]["status"], "approved")
        self.assertIsNotNone(approved["request"])
        claimed = api.claim_pending(device_id, x_quanty_device_token=token)
        self.assertEqual(len(claimed["requests"]), 1)
        ticket = claimed["requests"][0]["payload"]["approvalTicket"]
        self.assertTrue(ticket.startswith("qt1."))

        # Approving the same approval again conflicts (409).
        with self.assertRaises(Exception) as ctx:
            asyncio.run(api.approve_approval(approval_id, FakeRequest({"actor": "route-test"})))
        self.assertEqual(getattr(ctx.exception, "status_code", None), 409)

        # Unknown approval -> 404.
        with self.assertRaises(Exception) as ctx:
            asyncio.run(api.approve_approval("apr_missing", FakeRequest({})))
        self.assertEqual(getattr(ctx.exception, "status_code", None), 404)

    def test_approval_steer_route_lifecycle(self):
        api = self.api
        minted = asyncio.run(api.create_pairing_code(FakeRequest({})))
        paired = asyncio.run(api.pair_device(FakeRequest({"code": minted["code"], "name": "Steer Pixel"})))
        device_id = paired["device_id"]
        asyncio.run(api.set_device_policy(device_id, FakeRequest({"allowed_packages": [ALLOWED_PKG]})))

        result = tools_mod.call_tool(
            "phone_type_text",
            {"device_id": device_id, "node_id": "n1", "text": "steer me", "wait_seconds": 0},
        )
        approval_id = result["approval_id"]

        # Unauthenticated (even with spoofed headers) -> 401.
        with self.assertRaises(Exception) as ctx:
            asyncio.run(
                api.steer_approval(
                    approval_id,
                    FakeRequest({"instruction": "focus"}, state=types.SimpleNamespace()),
                )
            )
        self.assertEqual(getattr(ctx.exception, "status_code", None), 401)

        # Empty / missing instruction -> 400.
        for payload in ({"instruction": "   "}, {}, {"instruction": 7}):
            with self.assertRaises(Exception) as ctx:
                asyncio.run(api.steer_approval(approval_id, FakeRequest(payload, state=verified_state())))
            self.assertEqual(getattr(ctx.exception, "status_code", None), 400, payload)

        # Unknown approval -> 404.
        with self.assertRaises(Exception) as ctx:
            asyncio.run(api.steer_approval("apr_missing", FakeRequest({"instruction": "focus"}, state=verified_state())))
        self.assertEqual(getattr(ctx.exception, "status_code", None), 404)

        # Pending -> steered (single-use).
        steered = asyncio.run(
            api.steer_approval(
                approval_id,
                FakeRequest({"instruction": "  Do the other thing  "}, state=verified_state()),
            )
        )
        self.assertTrue(steered["ok"])
        self.assertEqual(steered["status"], "steered")
        self.assertEqual(steered["approval_id"], approval_id)
        self.assertEqual(steered["approval"]["status"], "steered")
        self.assertEqual(steered["approval"]["instruction"], "Do the other thing")
        self.assertEqual(steered["approval"]["decided_by"], "owner@quantrinity.in")
        stored = self.store.get_approval(approval_id)
        self.assertEqual(stored["status"], "steered")
        self.assertEqual(stored["instruction"], "Do the other thing")
        audit = self.store.list_audit(100)
        self.assertTrue(any(entry["event"] == "approval_steered" for entry in audit["entries"]))

        # Replay steer and any approve/deny after steer -> 409.
        with self.assertRaises(Exception) as ctx:
            asyncio.run(api.steer_approval(approval_id, FakeRequest({"instruction": "again"}, state=verified_state())))
        self.assertEqual(getattr(ctx.exception, "status_code", None), 409)
        for route_fn in (api.approve_approval, api.deny_approval):
            with self.assertRaises(Exception) as ctx:
                asyncio.run(route_fn(approval_id, FakeRequest({"actor": "route-test"})))
            self.assertEqual(getattr(ctx.exception, "status_code", None), 409)

        # Expired approval cannot be steered.
        self.store.approval_ttl = -5
        expired_result = tools_mod.call_tool(
            "phone_type_text",
            {"device_id": device_id, "node_id": "n2", "text": "expired steer", "wait_seconds": 0},
        )
        with self.assertRaises(Exception) as ctx:
            asyncio.run(
                api.steer_approval(
                    expired_result["approval_id"],
                    FakeRequest({"instruction": "too late"}, state=verified_state()),
                )
            )
        self.assertEqual(getattr(ctx.exception, "status_code", None), 409)
        self.assertIn("APPROVAL_EXPIRED", str(getattr(ctx.exception, "detail", "")))

    def test_plugin_api_manifest_and_tool_schema_contract(self):
        manifest_path = PLUGIN_ROOT / "dashboard" / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "quanty-phone-control")
        self.assertEqual(manifest["api"], "plugin_api.py")
        self.assertTrue((PLUGIN_ROOT / "plugin.yaml").is_file())
        expected = {
            "phone_devices", "phone_list_apps", "phone_open_app", "phone_read_screen",
            "phone_click_node", "phone_type_text", "phone_open_url", "phone_share",
            "phone_tap", "phone_swipe", "phone_screenshot", "phone_draw_guide_ink",
            "phone_clear_guide_ink", "phone_press_back", "phone_press_home", "phone_press_recents",
        }
        self.assertEqual(set(schemas_mod.TOOL_NAMES), expected)
        for name in expected:
            schema = schemas_mod.tool_schema(name)
            self.assertEqual(schema["name"], name)
            self.assertEqual(schema["parameters"]["type"], "object")
            self.assertIsInstance(schema["parameters"]["properties"], dict)

        class FakeCtx:
            def __init__(self):
                self.tools = []

            def register_tool(self, **kwargs):
                self.tools.append(kwargs)

        ctx = FakeCtx()
        tools_mod.register_tools(ctx)
        self.assertEqual({t["name"] for t in ctx.tools}, expected)
        for tool in ctx.tools:
            self.assertEqual(tool["toolset"], "quanty_phone")
            self.assertTrue(callable(tool["handler"]))


class FastApiClientTests(PluginTestBase):
    """End-to-end HTTP contract via FastAPI TestClient when fastapi + httpx are installed."""

    def setUp(self):
        super().setUp()
        try:
            from fastapi import FastAPI
            from fastapi.testclient import TestClient
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"fastapi/httpx not installed: {exc}")
        self.api = _load_plugin_api()
        app = FastAPI()
        app.include_router(self.api.router, prefix="/api/plugins/quanty-phone-control")
        self.client = TestClient(app)
        self.base = "/api/plugins/quanty-phone-control"

    def test_http_pairing_queue_approval_contract(self):
        client = self.client
        base = self.base
        r = client.post(f"{base}/pairing-code", json={})
        self.assertEqual(r.status_code, 200, r.text)
        minted = r.json()
        self.assertTrue(minted["uri"].startswith("quanty://pair?code="))

        r = client.post(f"{base}/pair", json={"code": minted["code"], "name": "HTTP Pixel", "platform": "android"})
        self.assertEqual(r.status_code, 200, r.text)
        paired = r.json()
        device_id = paired["device_id"]
        token = paired["device_token"]
        self.assertEqual(paired["policy"]["allowed_packages"], [])
        self.assertNotIn("token_hash", r.text)

        r = client.post(f"{base}/pair", json={"code": minted["code"]})
        self.assertEqual(r.status_code, 409)

        r = client.get(f"{base}/devices")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["devices"]), 1)
        self.assertNotIn(token, r.text)

        r = client.put(f"{base}/devices/{device_id}", json={"name": "HTTP Pixel 2", "capabilities": ["accessibility"]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["device"]["name"], "HTTP Pixel 2")

        r = client.put(f"{base}/devices/{device_id}/policy", json={"allowed_packages": [ALLOWED_PKG]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["device"]["policy"]["allowed_packages"], [ALLOWED_PKG])

        r = client.put(f"{base}/devices/{device_id}/policy", json={"allowed_packages": ["not a package"]})
        self.assertEqual(r.status_code, 400)

        r = client.post(f"{base}/devices/{device_id}/pending")
        self.assertEqual(r.status_code, 401)
        r = client.post(f"{base}/devices/{device_id}/pending", headers={"X-Quanty-Device-Token": "w" * 43})
        self.assertEqual(r.status_code, 403)

        tapped = tools_mod.call_tool(
            "phone_tap", {"device_id": device_id, "x": 100, "y": 200, "wait_seconds": 0}
        )
        self.assertTrue(tapped["ok"])
        request_id = tapped["request_id"]

        r = client.post(f"{base}/devices/{device_id}/pending", headers={"X-Quanty-Device-Token": token})
        self.assertEqual(r.status_code, 200, r.text)
        requests = r.json()["requests"]
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["request_id"], request_id)
        self.assertEqual(requests[0]["payload"], {"x": 100.0, "y": 200.0})
        lease_id = requests[0]["lease_id"]

        r = client.post(f"{base}/devices/{device_id}/results/{request_id}", json={"result": {"ok": True, "tapped": True}})
        self.assertEqual(r.status_code, 401)
        r = client.post(
            f"{base}/devices/{device_id}/results/{request_id}",
            json={"result": {"ok": True, "tapped": True}, "lease": lease_id},
            headers={"X-Quanty-Device-Token": token},
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["request"]["status"], "completed")
        self.assertEqual(r.json()["request"]["result"]["tapped"], True)

        r = client.get(f"{base}/requests/{request_id}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["request"]["status"], "completed")

        # Approval-gated destructive tool over HTTP.
        result = tools_mod.call_tool(
            "phone_type_text",
            {"device_id": device_id, "node_id": "n9", "text": "http approved text", "wait_seconds": 0},
        )
        self.assertTrue(result["approval_required"])
        approval_id = result["approval_id"]
        r = client.get(f"{base}/approvals", params={"status": "pending"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["count"], 1)
        self.assertNotIn("http approved text", r.text)

        r = client.post(f"{base}/approvals/{approval_id}/approve", json={"actor": "http-test"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["approval"]["status"], "approved")
        r = client.post(f"{base}/approvals/{approval_id}/approve", json={"actor": "http-test"})
        self.assertEqual(r.status_code, 409)

        r = client.post(f"{base}/devices/{device_id}/pending", headers={"X-Quanty-Device-Token": token})
        self.assertEqual(r.status_code, 200, r.text)
        claimed = r.json()["requests"]
        self.assertEqual(len(claimed), 1)
        ticket = claimed[0]["payload"]["approvalTicket"]
        self.assertTrue(ticket.startswith("qt1."))
        self.assertNotIn("approvalTicket", client.get(f"{base}/audit").text)

        r = client.get(f"{base}/audit", params={"limit": 50})
        self.assertEqual(r.status_code, 200)
        audit_text = r.text
        self.assertNotIn(token, audit_text)
        self.assertNotIn(TEST_SECRET, audit_text)
        self.assertNotIn("http approved text", audit_text)

        r = client.get(f"{base}/setup")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["state"], "ready")
        self.assertIn("phone_type_text", r.json()["tools"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
