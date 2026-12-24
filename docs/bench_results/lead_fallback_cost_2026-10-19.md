# The lead fallback's cost against what it buys: all leads vs two, on static delay (2026-10-19)

Dated record; not edited after the fact. Evidence class `sim` (`RungLink(rung, frac_spaced=True)`, baseband audio at
48 kHz, AWGN plus a static second path at 0.7 amplitude, floor + 2 dB, 10 bursts × 4 frames per cell, CPU by
`time.process_time` on one thread, M2 Max). Follows [`decode_cost_2026-10-19.md`](decode_cost_2026-10-19.md): the
failure path (gate 11's list decoding over every lead, `QAMTurboConfig.tap_lead_fallback_all`) is where a slow burst's
time goes. Arms: `all` (shipped: on a failed first look try leads 1…4 in turn) and `two` (`tap_lead_fallback_all =
False`: the shipped lead, then the one `select_tap_lead` picks).

| rung | delay | all: frames / CPU per frame | two: frames / CPU per frame |
|---|---|---|---|
| 0 | 0.5 / 1.0 / 2.0 / 3.0 ms | 40, 40, 40, 0 of 40 / 38, 19, 41, 595 ms | 40, 40, 40, 0 / 38, 20, 41, 143 ms |
| 8 | 0.5 / 1.0 / 2.0 / 3.0 ms | 40 each / 43, 46, 46, 88 ms | 40 each / 44, 46, 46, 89 ms |
| 24 | 0.5 / 1.0 / 2.0 / 3.0 ms | 40 each / 80, 104, 86, 244 ms | 40 each / 83, 102, 87, 246 ms |
| 27 | 0.5 / 1.0 / 2.0 / 3.0 ms | 40, 40, 40, 0 / 201, 215, 218, 1523 ms | 40, 40, 40, 0 / 189, 207, 220, 572 ms |

**Reading.** On static delay the two arms decode the same 640 frames; where frames fail, `two` costs 2.6–4.2× less
CPU. This test does not contain the case gate 11 bought the full list for, rung 8 near its floor on a fading
(flutter) channel ([`rung8_flutter_floor_2026-09-28.md`](rung8_flutter_floor_2026-09-28.md)), so it does not decide the
default: that needs gate 11's own instrument (`scripts/run_rung8_flutter_floor.py`) run with both arms, and the owner.
