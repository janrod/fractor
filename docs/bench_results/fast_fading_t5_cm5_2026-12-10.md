# B1 on the CM5 (T5): its worst decode 0.499× real time, rung 12 0.538× on the same tree (2026-12-10, `passband-sim` on named hardware)

Dated record; not edited after the fact. T5 of the fast-fading PRD
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §6: "one burst of the rung decoding over 1.0× real time on
the CM5, the 2026-12-07 per-rung method"), written before Step 1 ran and unrun until now because the CM5 was off the
network. The owner made it available at 19:17 (CM5 in the evening only).

**Method.** As [the 2026-12-07 record](cm5_realtime_budget_2026-12-07.md) §A: `scripts/rung_cost_table.py`,
known-good at +20 dB@4k first, process time, median of 3, the worst case over its SNR sweep. The research tree
`research/fast-fading-top` `3139c972` cloned from a bundle into `~/fx/fft` on the Pi, arm G9's environment
(`FRACTOR_FFT_ARM=b1`, `FRACTOR_FFT_SLOT=9`, `FRACTOR_FFT_GATED=1`, the Step 0b rows), so slot 9 is B1; rung 12 on the
same tree is the control. CM5 Lite in the uConsole, Debian 12, Python 3.11.2; BLAS pinned to one thread, `taskset` to
core 2, governor `performance` for the run (19:18:53–19:20:25) and `ondemand` restored after; 30–36 °C,
`get_throttled` 0x0. Raw: [`rung_cost_table_2026-12-10_cm5_b1.json`](rung_cost_table_2026-12-10_cm5_b1.json); driver and log
in `~/fractor-bench-data/pi5/t5_2026-12-10/`.

| slot | airtime s | good CPU s | good × rt | worst at | worst CPU s | worst × rt |
|---|---|---|---|---|---|---|
| 9 (B1) | 1.746 | 0.025 | 0.014 | −6 dB | 0.871 | 0.499 |
| 12 (control) | 1.990 | 0.036 | 0.018 | noise | 1.071 | 0.538 |

**Verdict.** T5 holds: B1's worst burst decodes at 0.499 of its airtime, inside real time by 2×. The control reads
rung 12 at 0.538, within 2% of the 2026-12-07 table's 0.549 on `f4a0cc08`, so the method reproduces on today's tree.
This is the bare decode only; a session's receive on the CM5 (the turn, the detected ACK, the idle windows) is the
2026-12-07 stack-sim's question and was not re-run with B1.
