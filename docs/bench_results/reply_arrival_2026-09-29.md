# When does the reply arrive? — 2026-09-29 (`RF-bench`, no new keying)

**Question (H2, and the detected-ACK window in `prd_ack_ir_2026-09-29.md`).** H2 narrows the
acquisition search to the predicted reply time and was measured at +67.9% delivered in `sim`; its
gate is GO and it waited only on the real reply-arrival distribution. The station already logs it:
every `rx` event carries `reply_at_s` (energy onset after our key-up) beside `reply_pred_s`.

**Data.** The retained 2026-09-28 two-station sessions in `~/fractor-bench-data/two_station_exchange`
(IC-7300 ↔ FTX-1F on dummy loads, 7.065 MHz, rung 8, both directions; the harness overwrites per
direction, so only the last runs survive). 690 replies received in `active` session state.

| reply sent by | n | median | sd (core) | p1–p99 (core, < 1.5 s) | late > 1.5 s | in ±0.25 s of median | in ±0.25 s of 0.5 s |
|---|---|---|---|---|---|---|---|
| IC-7300 | 342 | 0.659 s | 100 ms | 0.584–1.171 s | 5.3% | 92.4% | 85.7% |
| FTX-1F | 348 | 0.698 s | 132 ms | 0.602–1.350 s | 10.6% | 84.5% | 78.2% |

**Reading.**
- `reply_pred_s = 0.5` is **0.16–0.20 s early** on both radios; the median is the better centre.
- The core distribution is tight (~0.1 s sd) with a **one-sided late tail**, so a window should be
  asymmetric (≈ −0.1/+0.7 s about the median), not ±W.
- **5–11% of replies are > 1.5 s late (max 36 s).** Unverified, most likely replies to a retry after
  a missed turn rather than keying latency. Any narrowed search (H2, the detected ACK) needs a
  fall-back to the full search when the narrow one misses.
- Radio-specific: the FTX-1F replies ~40 ms later and with more spread, consistent with its CAT
  keying latency (memory `turnaround-measured-2026-09-14`: 0.30 s vs 0.53 s).

**Limits.** Two radios, one bench, rung 8 only, dummy loads (no propagation delay, which on HF
adds ≤ ~40 ms). Idle-state and `listening` receptions (n = 146) are excluded; they include
CONNECT waits and are not reply timing.
