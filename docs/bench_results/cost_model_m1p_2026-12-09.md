# The session cost model per cell: M1′ holds on sessions it never saw (2026-12-09, `stack-sim`)

Dated record; not edited after the fact. The cost model's M1 fired on its per-session clause
([record](cost_model_m1_2026-12-09.md)) and stays fired. M1′ is a new, per-cell claim, written into the
[PRD](../reference/prd_session_cost_model_2026-12-09.md) §4 before any new session was read (owner 2026-12-09, "you
tell me"; committed in `e89f36c8`), and judged only on the 51 sessions of the fast-fading Step 1b (B1 in rung 12's
slot, [record](fast_fading_step1b_2026-12-09.md)), which the model had never seen. Research, not for `main`:
`research/fast-fading-top` `24dbb006` (`scripts/stacksim/cost_model.py --m1p b1_s12`), on the airtime breakdown's rows
of those sessions (`airtime_breakdown.py --k 12=3888`, B1's block in slot 12).

## M1′

| clause | bar | result |
|---|---|---|
| 1 | ≥ 80% of B1's four-seed cells within ±10% of measured delivery time, seeds summed | 10 of 10 (0.948–1.050) |
| 2 | the sign of (B1 − `main`) right on MPP 5–20 and on MPG 5–20 | measured −259 / −357 s, predicted −275 / −307 s: both right |

Per cell, predicted over measured: MPG 20 0.978, 15 1.002, 10 1.020, 5 1.050; MPP 20 1.004, 15 1.003, 10 0.948,
5 0.968; the 3 kB cells MPP 20 1.002, MPP 15 1.027. `main`'s own cells, reported (seen in M1): 10 of 10 within ±10%.

**M1′ holds.** By the PRD the model may now rank levers per cell (its §5), never per session. The bar was chosen after
M1's per-cell spread was seen (28 of 30 within ±10%); what makes M1′ a test is that it was judged on new sessions,
of an arm whose rung the model had not priced before.

Data: the mini `~/fractor-bench-data/2026-12-09_fft/b1_s12_ab.jsonl`; `main`'s rows from the Step 1 breakdown.
