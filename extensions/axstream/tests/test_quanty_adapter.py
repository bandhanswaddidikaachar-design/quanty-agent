import asyncio
import base64
import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import quanty_adapter as qa
from axstream import gate, macrofile, ocr, patch as patchmod
from axstream.driver import WindowSnapshot
from axstream.macrofile import MacroFileError
from axstream.ocr import TextHit
from axstream.patch import PatchHit
from axstream.replay import run_actions


class FakeLadderComputer:
    def __init__(self, elements=None, bounds=None, screenshot_size=(1600, 1200), fresh_shot=False, shot_path=None):
        self.elements = elements or []
        self.bounds = bounds or {"x": 100, "y": 50, "width": 800, "height": 600}
        self.screenshot_size = screenshot_size
        self.fresh_shot = fresh_shot
        self.shot_path = shot_path
        self.calls = []

    async def connect(self):
        pass

    async def close(self):
        pass

    async def fast_cursor(self):
        pass

    async def window_snapshot(self, with_screenshot=False):
        return WindowSnapshot(pid=7, window_id=8, title="Fake", elements=self.elements,
                              bounds=self.bounds, screenshot_size=None)

    async def window_geometry(self, fresh_shot=False):
        return WindowSnapshot(pid=7, window_id=8, title="Fake", elements=[],
                              bounds=self.bounds, screenshot_size=self.screenshot_size,
                              shot_path=self.shot_path, fresh_shot=self.fresh_shot)

    async def click_element(self, pid, window_id, element_index):
        self.calls.append(("click_element", pid, window_id, element_index))
        return {"path": "ax", "effect": "unverifiable"}

    async def click_window_pixel(self, pid, window_id, x, y):
        self.calls.append(("click_window_pixel", pid, window_id, x, y))
        return {"path": "cgevent", "effect": "unverifiable"}

    async def double_click_window_pixel(self, pid, window_id, x, y):
        self.calls.append(("double_click_window_pixel", pid, window_id, x, y))
        return {"path": "cgevent", "effect": "unverifiable"}

    async def right_click_window_pixel(self, pid, window_id, x, y):
        self.calls.append(("right_click_window_pixel", pid, window_id, x, y))
        return {"path": "cgevent", "effect": "unverifiable"}

    async def type_text(self, text):
        self.calls.append(("type_text", text))

    async def key(self, keys):
        self.calls.append(("key", tuple(keys)))

    async def scroll(self, direction, clicks=3):
        self.calls.append(("scroll", direction, clicks))

    async def open(self, target):
        self.calls.append(("open", target))

    async def move(self, x, y):
        self.calls.append(("move", x, y))

    async def drag(self, source, dest):
        self.calls.append(("drag", source, dest))
        return {}


class FakePhoneServer:
    """Local HTTP stand-in for Agent 6's quanty-phone-control plugin routes."""

    def __init__(self):
        self.pending = []
        self.results = {}
        self.saw_type = False
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _read(self):
                n = int(self.headers.get("content-length") or 0)
                return json.loads(self.rfile.read(n).decode() or "{}") if n else {}

            def do_PUT(self):
                if self.path.startswith("/api/plugins/quanty-phone-control/devices/"):
                    self._send(200, {"ok": True})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):
                prefix = "/api/plugins/quanty-phone-control"
                if self.path == prefix + "/devices/dev-1/pending":
                    payload = self._read()
                    server.pending.append(payload)
                    action = payload.get("action")
                    args = payload.get("args") or {}
                    if action == "phone_type_text":
                        server.saw_type = True
                        result = {"ok": True, "typed": True}
                    elif action == "phone_read_screen":
                        elements = [{"node_id": "n1", "element_index": 0, "role": "AXButton",
                                     "label": "Send report", "frame": {"x": 10, "y": 20, "w": 100, "h": 40}}]
                        if server.saw_type:
                            elements.append({"node_id": "n2", "element_index": 1, "role": "AXStaticText",
                                             "label": "Sent", "frame": {"x": 10, "y": 80, "w": 100, "h": 30}})
                        result = {"elements": elements}
                    else:
                        result = {"ok": True, "action": action, "args": args}
                    rid = payload["request_id"]
                    server.results[rid] = result
                    self._send(202, {"request_id": rid, "status": "queued"})
                elif "/results/" in self.path:
                    payload = self._read()
                    self._send(200, {"ok": True, "payload": payload})
                else:
                    self._send(404, {"error": "not found"})

            def do_GET(self):
                prefix = "/api/plugins/quanty-phone-control/requests/"
                if self.path.startswith(prefix):
                    rid = self.path[len(prefix):]
                    if rid in server.results:
                        self._send(200, {"request_id": rid, "status": "done", "result": server.results[rid]})
                    else:
                        self._send(200, {"request_id": rid, "status": "pending"})
                else:
                    self._send(404, {"error": "not found"})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}/api/plugins/quanty-phone-control"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class StreamingParserTests(unittest.TestCase):
    def test_commits_at_newlines_and_ignores_narration(self):
        events = []
        parser = qa.StreamingActionParser(events.append)
        self.assertEqual(parser.feed("I will open Notes.\n```spec\n"), [])
        emitted = parser.feed('{"op":"act","do":"open","target":"Notes"}\n{"op":"act","do":"type","text":"hi"')
        self.assertEqual([e.op["do"] for e in emitted], ["open"])
        self.assertEqual([e.op["do"] for e in events], ["open"])
        more = parser.feed('}\n{"op":"done","status":"success"}\n```\n')
        self.assertEqual([e.op.get("do") or e.op.get("op") for e in more], ["type", "done"])
        self.assertFalse(parser.in_fence)

    def test_drops_invalid_lines_and_accepts_shorthand(self):
        parser = qa.StreamingActionParser()
        parser.feed("```\nnot json\n" + '{"op":"click","target":{"x":1,"y":2}}\n' + '{"op":"bogus"}\n')
        parser.feed("```\n")
        parser.close()
        self.assertEqual(len(parser.actions), 1)
        self.assertEqual(parser.actions[0].op["op"], "act")
        self.assertEqual(parser.actions[0].op["do"], "click")
        self.assertEqual(len(parser.dropped), 2)

    def test_identical_lines_are_not_deduplicated(self):
        parser = qa.StreamingActionParser()
        line = '{"op":"act","do":"click","target":{"x":5,"y":6}}\n'
        parser.feed("```\n" + line + line + "```\n")
        self.assertEqual(len(parser.actions), 2)


class CompilerTests(unittest.TestCase):
    def test_compile_requires_terminal_assert(self):
        with self.assertRaises(MacroFileError):
            qa.compile_flow("no-assert", [{"op": "act", "do": "wait", "ms": 10}])
        mf = qa.compile_flow(
            "titled",
            [{"op": "act", "do": "wait", "ms": 10}],
            assert_target={"ax": {"title": "Done"}},
            description="wait then verify",
        )
        self.assertEqual(mf.actions[-1]["op"], "assert")
        self.assertTrue(gate.terminal_assert(mf))
        self.assertEqual(gate.verification(mf)["state"], "unverified")

    def test_compile_from_jsonl_roundtrip(self):
        text = (
            "```spec\n"
            '{"op":"act","do":"open","target":"Settings"}\n'
            '{"op":"act","do":"type","text":"{q}"}\n'
            '{"op":"assert","target":{"ax":{"title":"Done"}}}\n'
            "```\n"
        )
        mf = qa.compile_from_jsonl(text, "search", slots={"q": {"example": "wifi"}})
        filled = mf.fill({"q": "bluetooth"})
        self.assertEqual(filled[1]["text"], "bluetooth")
        with tempfile.TemporaryDirectory() as td:
            path = macrofile.save(mf, Path(td) / "search.axstream")
            loaded = macrofile.load(path)
            self.assertEqual(len(loaded.actions), 3)
            self.assertEqual(gate.verification(loaded)["state"], "unverified")

    def test_verify_gate_rejects_macro_without_assert(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "unsafe.axstream"
            p.write_text('{"name":"unsafe"}\n{"op":"act","do":"wait","ms":5}\n', encoding="utf-8")
            result = gate.verify(str(p))
            self.assertFalse(result["ok"])
            self.assertIn("no terminal assert", result["reason"])


class PhoneQueueTests(unittest.TestCase):
    def setUp(self):
        self.server = FakePhoneServer().start()
        self.client = qa.PhoneQueueClient(base_url=self.server.base_url)
        self.computer = qa.PhoneQueueComputer(
            "dev-1",
            self.client,
            screen_size=(1080, 2400),
            ticket_provider=lambda action, args: "TKT-" + action,
            timeout_s=5.0,
            poll_ms=5,
        )

    def tearDown(self):
        self.server.stop()

    def test_http_client_payload_shape(self):
        reg = self.client.register_device("dev-1")
        self.assertTrue(reg["ok"])
        resp = self.client.enqueue("phone_press_back", {"reason": "test"}, device_id="dev-1")
        self.assertIn("request_id", resp)
        state = self.client.get_request(resp["request_id"])
        self.assertEqual(state["status"], "done")
        pending = self.server.pending[-1]
        for key in ("id", "request_id", "device_id", "action", "args", "created_at"):
            self.assertIn(key, pending)
        self.assertEqual(pending["action"], "phone_press_back")
        self.assertEqual(self.client.report_result("dev-1", resp["request_id"], {"ok": True})["ok"], True)

    def test_compile_and_replay_macro_over_phone_queue(self):
        mf = qa.compile_flow(
            "send-report",
            [
                {"op": "act", "do": "open", "target": "com.quanty.demo"},
                {"op": "act", "do": "click", "target": {"ax": {"role": "AXButton", "title": "Send report"}}},
                {"op": "act", "do": "type", "text": "quarterly summary"},
            ],
            assert_target={"ax": {"title": "Sent"}},
            device="phone",
        )
        events = []
        started = time.perf_counter()
        code = asyncio.run(run_actions(mf.actions, self.computer, emit=events.append))
        elapsed_ms = (time.perf_counter() - started) * 1000
        self.assertEqual(code, 0, events)
        self.assertEqual(events[-1]["ok"], True)
        actions = [p["action"] for p in self.server.pending]
        self.assertEqual(actions[0], "phone_open_app")
        self.assertIn("phone_click_node", actions)
        self.assertIn("phone_type_text", actions)
        type_payload = next(p for p in self.server.pending if p["action"] == "phone_type_text")
        self.assertEqual(type_payload["approval_ticket"], "TKT-phone_type_text")
        self.assertEqual(type_payload["args"]["text"], "quarterly summary")
        click_payload = next(p for p in self.server.pending if p["action"] == "phone_click_node")
        self.assertEqual(click_payload["args"]["node_id"], "n1")
        self.assertLess(elapsed_ms, 3000)

    def test_destructive_action_without_ticket_fails_closed(self):
        computer = qa.PhoneQueueComputer("dev-1", self.client, timeout_s=2.0, poll_ms=5)
        events = []
        code = asyncio.run(run_actions([{"op": "act", "do": "type", "text": "secret"}], computer, emit=events.append))
        self.assertEqual(code, 1)
        self.assertIn("requires a single-use HMAC approval ticket", events[-1]["reason"])
        self.assertNotIn("phone_type_text", [p["action"] for p in self.server.pending])

    def test_failed_assert_aborts_macro_and_skips_later_ops(self):
        ops = [
            {"op": "act", "do": "tap_placeholder"} if False else {"op": "act", "do": "type", "text": "hello"},
            {"op": "assert", "target": {"ax": {"title": "Missing State"}}, "timeout_ms": 60, "poll_ms": 20},
            {"op": "act", "do": "click", "target": {"x": 10, "y": 10}},
        ]
        events = []
        code = asyncio.run(run_actions(ops, self.computer, emit=events.append))
        self.assertEqual(code, 1)
        failure = events[-1]
        self.assertEqual(failure["failed_at"], 1)
        self.assertIn("assert failed", failure["reason"])
        self.assertEqual(failure["completed"], 1)
        self.assertNotIn("phone_tap", [p["action"] for p in self.server.pending])

    def test_drag_and_scroll_map_to_phone_swipe(self):
        asyncio.run(self.computer.drag({"win": {"fx": 0.1, "fy": 0.2, "w": 1000, "h": 2000}},
                                       {"win": {"fx": 0.9, "fy": 0.8, "w": 1000, "h": 2000}}))
        asyncio.run(self.computer.scroll("down", 2))
        swipes = [p for p in self.server.pending if p["action"] == "phone_swipe"]
        self.assertEqual(len(swipes), 2)
        self.assertEqual((swipes[0]["args"]["x1"], swipes[0]["args"]["y1"]), (100, 400))
        self.assertEqual((swipes[0]["args"]["x2"], swipes[0]["args"]["y2"]), (900, 1600))


class ResolutionLadderTests(unittest.TestCase):
    def test_rung1_accessibility_element(self):
        comp = FakeLadderComputer(elements=[{"element_index": 3, "role": "AXButton", "label": "Save",
                                             "frame": {"x": 1, "y": 2, "w": 10, "h": 10}}])
        events = []
        code = asyncio.run(run_actions(
            [{"op": "act", "do": "click", "target": {"ax": {"role": "AXButton", "title": "Save"}}}],
            comp, emit=events.append))
        self.assertEqual(code, 0)
        self.assertEqual(events[0]["via"], "ax_element")
        self.assertEqual(comp.calls, [("click_element", 7, 8, 3)])

    def test_rung2_ocr_text_anchor(self):
        comp = FakeLadderComputer(elements=[], fresh_shot=True, shot_path="shot.png")
        with mock.patch.object(ocr, "available", return_value=True), \
             mock.patch.object(ocr, "find_text", return_value=TextHit(70, 30, "New Note", 0.98, "fast")):
            events = []
            code = asyncio.run(run_actions(
                [{"op": "act", "do": "click", "target": {"ax": {"title": "New Note"}}}],
                comp, emit=events.append))
        self.assertEqual(code, 0)
        self.assertEqual(events[0]["via"], "ocr_anchor")
        self.assertEqual(comp.calls[-1], ("click_window_pixel", 7, 8, 70, 30))

    def test_rung3_visual_patch_anchor(self):
        frag = {"png": base64.b64encode(b"x").decode(), "fx": 0.1, "fy": 0.1, "sw": 100, "sh": 50}
        comp = FakeLadderComputer(elements=[], fresh_shot=True, shot_path="shot.png")
        with mock.patch.object(ocr, "available", return_value=False), \
             mock.patch.object(patchmod, "available", return_value=True), \
             mock.patch.object(patchmod, "find_patch", return_value=PatchHit(55, 25, 0.95, "raw")):
            events = []
            code = asyncio.run(run_actions(
                [{"op": "act", "do": "click", "target": {"x": 10, "y": 10, "patch": frag}}],
                comp, emit=events.append))
        self.assertEqual(code, 0)
        self.assertEqual(events[0]["via"], "patch_anchor")
        self.assertEqual(comp.calls[-1], ("click_window_pixel", 7, 8, 55, 25))

    def test_rung4_window_relative_pixels(self):
        comp = FakeLadderComputer(elements=[], screenshot_size=(1600, 1200))
        events = []
        with mock.patch.object(ocr, "available", return_value=False):
            code = asyncio.run(run_actions(
                [{"op": "act", "do": "click", "target": {"x": 500, "y": 250}}],
                comp, emit=events.append))
        self.assertEqual(code, 0)
        self.assertEqual(events[0]["via"], "window_pixel")
        self.assertEqual(comp.calls[-1], ("click_window_pixel", 7, 8, 800, 400))
        self.assertEqual(events[-1]["unverified_steps"], [0])

    def test_wild_resize_refuses_to_click_blind(self):
        comp = FakeLadderComputer(elements=[], bounds={"x": 0, "y": 0, "width": 2000, "height": 600},
                                  screenshot_size=(2000, 600))
        events = []
        code = asyncio.run(run_actions(
            [{"op": "act", "do": "click",
              "target": {"win": {"fx": 0.5, "fy": 0.5, "w": 800, "h": 600}}}],
            comp, emit=events.append))
        self.assertEqual(code, 1)
        self.assertIn("refusing to click blind", events[-1]["reason"])
        self.assertEqual(comp.calls, [])


class FreeFallDesktopTests(unittest.TestCase):
    OPS = [
        {"op": "act", "do": "open", "target": "Notes"},
        {"op": "act", "do": "click", "target": {"ax": {"title": "Compose"}}},
        {"op": "act", "do": "type", "text": "hello", "risk": "risky"},
    ]

    def test_dry_run_plans_without_side_effects(self):
        sink_calls = []
        ex = qa.FreeFallDesktopExecutor(mode="dry-run", sink=sink_calls.append)
        out = ex.execute(self.OPS, task="note")
        self.assertFalse(out["executed"])
        self.assertEqual(sink_calls, [])
        self.assertEqual([c["line"] for c in out["commands"]][0], 'open "Notes"')
        self.assertEqual(out["envelopes"][0]["type"], "computer.commands")
        self.assertEqual(out["envelopes"][0]["data"]["cmds"][0]["mode"], "dry-run")
        self.assertEqual(len(out["commands"]), 3)

    def test_guide_never_acts(self):
        ex = qa.FreeFallDesktopExecutor(mode="guide")
        with self.assertRaises(qa.ModeViolation):
            ex.build_commands([{"op": "act", "do": "click", "target": {"x": 1, "y": 1}}])
        out = ex.execute([{"op": "act", "do": "wait", "ms": 5}, {"op": "observe"}])
        self.assertFalse(out["executed"])

    def test_background_and_drive_require_ticket_for_risky(self):
        sink_calls = []
        ex = qa.FreeFallDesktopExecutor(mode="background", sink=sink_calls.append)
        with self.assertRaises(qa.ModeViolation):
            ex.execute(self.OPS)
        self.assertEqual(sink_calls, [])
        ops = [dict(self.OPS[0]), dict(self.OPS[1]), {**self.OPS[2], "approval_ticket": "tkt-1"}]
        out = ex.execute(ops)
        self.assertTrue(out["executed"])
        self.assertEqual(len(sink_calls), 1)
        self.assertEqual(len(sink_calls[0]), 3)
        drive = qa.FreeFallDesktopExecutor(mode="drive", sink=lambda cmds: None)
        self.assertTrue(drive.execute(ops)["executed"])

    def test_unknown_mode_rejected(self):
        with self.assertRaises(ValueError):
            qa.FreeFallDesktopExecutor(mode="yolo")


if __name__ == "__main__":
    unittest.main(verbosity=2)
