# R-anchor's 2-slot cap re-run on today's code: 41–53% in robust sessions, outcomes unchanged (2026-10-21)

Dated record; not edited after the fact. Evidence class `passband-sim` (M2 Max). Re-runs the `e2e` leg of
[`r_anchor_step0_2026-10-16.md`](r_anchor_step0_2026-10-16.md) (`scripts/run_r_anchor_step0.py`, `LEG=e2e
CAP_MODE=control`, unchanged) on main at 10dda35, after the 2026-10-20 speed passes (the detected-ACK search once per
window, the Woodbury equalizer), so the owner's pending call on the cap rests on current numbers. Rows
`results/r_anchor/e2e_control_2026-10-21.json`.

| session | window-decode CPU, shipped → capped | outcome (bit-exact, both done, key-downs) |
|---|---|---|
| −15 dB, seed 1 / 2 | 99.8 → 53.6 s (46%) / 104.0 → 48.4 s (53%) | unchanged |
| −13 dB, seed 1 / 2 | 89.9 → 44.6 s (50%) / 96.2 → 56.4 s (41%) | unchanged |
| +10 dB, seed 1 / 2 | 5.9 → 6.0 s / 6.9 → 6.8 s | unchanged |
| +20 dB, seed 1 / 2 | 13.0 → 12.9 s / 5.2 → 5.2 s | unchanged |

**By the rule written 2026-10-16** (≥ 50% in every robust session, every outcome unchanged): still short, 41% and 46% in
two of the four robust sessions, as on 2026-10-16 (45–60%). Outcomes are unchanged in all eight; the capped robust
sessions also ended 15–17 s sooner of 610–670 s. The 2026-10-20 speed passes did not move the anchor's share
materially: a deep session's window decode is still ~90–104 s, most of it the anchor pass. The cap stays the owner's call.
