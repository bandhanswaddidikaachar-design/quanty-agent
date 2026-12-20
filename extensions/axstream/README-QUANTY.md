# axstream — Quanty verified macro compiler

Upstream MIT package `milind-soni/axstream` (commit
`0fa3e30349be75905c08bf021d1f1d4c334937cb`) vendored under `axstream/` with its
`LICENSE`, `README.md`, `SPEC.md`, and `pyproject.toml`. No upstream Python
logic was rewritten: the real spec validator, macrofile loader, click
resolution ladder (`act.py`: AX element -> OCR text anchor -> visual patch ->
window-relative pixel), replay engine (`replay.py`), and PreAct verify gate
(`gate.py`) are used as-is.

`quanty_adapter.py` adds the Quanty seams:

- **JSONL streaming action engine** (`StreamingActionParser`) implementing
  SPEC.md: newline-commit framing, ` ``` ` fences, narration outside fences,
  invalid lines dropped, no dedupe, shorthand `{"op":"click"}` accepted.
- **Macro compiler** (`compile_flow`, `compile_from_jsonl`) that refuses to
  emit a macro without a terminal `assert` following the last action.
- **Agent 6 `quanty-phone-control` queue adapter** (`PhoneQueueClient`,
  `PhoneQueueComputer`, `InMemoryPhoneQueue`):
  - `POST {base}/devices/{device_id}/pending` payload
    `{id, request_id, device_id, action, args, created_at, approval_ticket?}`
  - `GET {base}/requests/{request_id}` -> `{status, result}`
  - `POST {base}/devices/{device_id}/results/{request_id}`
  - base URL from `QUANTY_PHONE_CONTROL_URL` (default
    `http://127.0.0.1:8790/api/plugins/quanty-phone-control`), optional bearer
    token from `QUANTY_PHONE_CONTROL_TOKEN`.
  - Maps axstream ops to `phone_open_app`, `phone_open_url`, `phone_click_node`,
    `phone_type_text`, `phone_tap`, `phone_swipe`, `phone_read_screen`,
    `phone_screenshot`, `phone_press_back/home/recents`,
    `phone_draw_guide_ink`, `phone_clear_guide_ink`.
  - Destructive actions (`phone_type_text`, `phone_open_url`, `phone_share`)
    require a ticket from `ticket_provider` (wire it to the FreeFall HMAC
    ticket service) and fail closed before enqueueing without one.
- **Desktop FreeFall adapter** (`FreeFallDesktopExecutor`): translates ops to
  FreeFall protocol v1 `computer.commands` envelopes and enforces modes:
  Dry-Run posts nothing (no sink call), Guide refuses acting commands,
  Background/Drive require an approval ticket on risky ops before calling the
  sink.

## Tests

```bash
cd quanty-agent/extensions/axstream
C:\Python313\python.exe -m unittest tests.test_quanty_adapter -v
```

20 tests cover streaming framing, compile+assert requirement, HTTP queue
payload shape, real macro replay over the phone queue, fail-closed missing
ticket, failed-assert abort (later ops skipped), all four resolution ladder
rungs plus wild-resize refusal, and desktop mode gating. The phone tests spin a
local HTTP server implementing the pending/results queue contract, so they run
offline on Windows/Linux without macOS Vision/cua-driver.
