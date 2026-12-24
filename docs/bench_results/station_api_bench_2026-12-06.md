# The station daemon's API on the bench (2026-12-06, `RF-bench`)

**Owner, 2026-12-06 ~09:40:** "GO, native daemon API". The design is
[§2.10a of the UI design PRD](../reference/prd_ui_design_system_2026-12-06.md).

**Setup:**
- Tree `feat/station-api` `1f0095cf` (steps 1, 2a and 2b) on the mini.
- The IC-7300's station as N1CALL, run as the TNC (`fractor_tnc.py --radio`, API on `127.0.0.1:8310`). It brought
  itself up at start.
- The FTX-1F on the bench-b as JA1CALL, a `--serve` listener.
- 28.580 MHz into dummy loads.
- A client on the mini (`api_client.py`) connected, watched, sent `check`, `ptt_test` and `call`, and stamped each
  message's receipt against its `wall`.

| item | result |
|---|---|
| API1: station write to client receipt | **0.1-0.7 ms** for every event of the run (36 events), bar 50 ms |
| `hello` and `watch` | answered at once |
| `check` (read-only) | `ok`, dial 28.580 MHz read back, no problems, nothing keyed |
| `ptt_test` (0.5 s) | keyed only after a passing check; `ptt_release` `confirmed` |
| `call` JA1CALL, 38 bytes | the CONNECT keyed **0.53 s** after the command, on the held bring-up (`bring_up_kept`); DATA, DISCONNECT, ACK; `done: true`; the bench-b received the text exactly |
| H, X2 | PTT 0 on both rigs after, 0 tracebacks |

Not yet flown:
- `listen` and `stop` through the API (unit-tested);
- API2, Pat over the VARA-style ports with the API running;
- API3, a reconnect mid-contact;
- the spectrum stream (step 4).
