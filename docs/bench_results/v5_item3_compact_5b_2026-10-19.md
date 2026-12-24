# W-v5 item 3 re-scoped: 5 payload bytes and the report fix the fade cell, −16 dB still misses (2026-10-19)

Dated record; not edited after the fact. Owner 2026-10-19, from options: re-scope item 3 to a 5-byte compact layout
that keeps the 8-bit SNR report, then re-test it against the falsifier of 2026-10-17
([first run](v5_item3_compact_2026-10-17.md), [PRD](../reference/prd_wire_v5_2026-10-13.md)). Evidence class `sim`
(protosim, 16 paired seeds, `moderate`, robust control, up to 3 h). Harness `scripts/run_v5_item3_compact.py`, rows
`results/v5_item3/compact_5b_2026-10-19.json`.

**The layout.** Version 6, type DATA, seq (8), four flags, length (3, 0–5; 6 and 7 reserved), the 8-bit report, up
to 5 payload bytes, the session-seeded CRC-16, then at least 10 zero tail bits: 22 + 8 + 40 + 16 = 86 of 96. The
session now reads the report from a compact frame; Doppler still rides only v4 frames. The candidate fix came from the
2026-10-17 trace of `fade+6-to--13@10s`: a stale report from an older v4 frame keyed lean control on rung 17.

**False accepts on noise** (2 000 000 uniform 96-bit blocks, the bar 2× v4): v4 1.235e-4, compact 5.0e-7,
together **1.00×**, holds.

**Protosim, paired by seed** (the shipped arm is today's main, so its deep cells differ from 2026-10-17's):

| cell | shipped: done, median | compact 5 B: done, median | × |
|---|---|---|---|
| 600 B, −15 dB | 16/16, 11.6 min | 16/16, 11.6 min | 1.000 |
| **600 B, −16 dB** | 15/16, 89.2 min | 16/16, **37.5 min** | 2.55 |
| **600 B, −17 dB** | 1/16, 118.6 min | **16/16, 47.7 min** | — |
| 600 B, −18 dB | 0/16 | 15/16, 57.7 min | — |
| 600 B, −20 dB | 0/16 | 16/16, 84.3 min | — |
| 60 B, −16 / −17 / −18 / −20 dB | 27.5 / 40.9 / 47.4 / 68.0 min | 16.8 / 15.8 / 18.1 / 22.5 min | 1.41 / 2.58 / 2.74 / 3.02 |
| **`fade+6-to--13@10s`** | 16/16, 17.3 min | 16/16, 17.3 min | **1.000** (0.968 on 2026-10-17) |
| the other standing-matrix and deep-fade cells | 16/16 each | 16/16 each | 1.000 each |

**By the rule.** −17 dB holds (16/16 within 3 h, bar 12). The −16 dB median misses: 37.5 min against 33 (the 6-byte
layout read 36.3). No cell below 0.98×, no fewer completions where shipped completes, zero invariant failures. One of
the two narrow misses is gone. The other is 4.5 min against a bar the owner set before either run, so the flag stays
off and the call goes back to the owner. Not shown: why one −18 dB seed does not complete within 3 h.
