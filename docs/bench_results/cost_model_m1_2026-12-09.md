# The session cost model's structural form: M1 fires on its per-session clause (2026-12-09, `stack-sim`)

Dated record; not edited after the fact. Step 0 of the session cost model
([PRD](../reference/prd_session_cost_model_2026-12-09.md) §4; owner 2026-12-09, "Go on all four"; M1 written into the
PRD before the model was built). Research, not for `main`: `research/fast-fading-top` `a9bb4116`
(`scripts/stacksim/cost_model.py`), reading the airtime breakdown's rows of the fast-fading Step 1 sessions
([record](airtime_breakdown_2026-12-09.md)).

## The model as built

Each session is predicted from its own policy: the rung and frame count of each burst it flew, and each burst's own
airtime. Every loss rate and cost comes from the same arm and cell's other three seeds: per rung, the frame loss `p`,
the whole-burst loss `u` and the lost-answer rate `q`. Pooled are the answer and turnarounds per answered burst, the
silence per lost answer or unheard burst `W`, and setup. A rung the other seeds never flew falls back to the same arm
and channel at any SNR. The sums run over the session's own bursts:

    time  = Σ [ n·t + (1 − u)·(t_c + g) + (q·(1 − u) + u)·W ]
    bytes = Σ n·b·(1 − p)·(1 − q)·(1 − u)
    T     = setup + (stream bytes / bytes) · time

The first run divided by the burst count twice and predicted a median 0.15× the measured time. It was fixed before
any clause was read; the numbers below are after the fix.

## M1, clause by clause (120 sessions: MPP and MPG 5–20 seeds 1–4, and the 3 kB cells, × `main`, A1, A2)

| clause | bar | result | |
|---|---|---|---|
| 1 | ≥ 80% of sessions within ±15%, median ratio 0.95–1.05 | 65 of 120 (54%), median 1.013 | fires |
| 2 | the sign of (arm − `main`) right on all four groups | 4 of 4 | holds |
| 3 | every bucket share within 3 points on MPP 5–20 and MPG 5–20 | largest miss 2.1 points (MPP new data 73.5 / 75.6%) | holds |

Clause 2, measured against predicted, seconds: A1 MPP −107 / −146, A1 MPG +317 / +431, A2 MPP −51 / −112, A2 MPG
+254 / +217. Clause 3, measured / predicted shares on MPG 5–20: setup 4.9 / 4.8, data new 59.4 / 60.7, data
re-sent 6.2 / 5.2, data lost 5.4 / 5.9, answer and turnarounds 15.6 / 15.5, silence 8.6 / 7.9.

**M1 fires.** By the PRD the model is not used to rank levers (Step 1 is not run), and the falsifier stays as written.

## Why clause 1 fires

A session's own fades decide most of its time. Predicting each session with nothing but the mean of its cell's other
three seeds gets 54 of 120 within ±15% (45%), against the model's 65; on the 3 kB cells, where two bursts make a
session and one lost answer can double it, 16 of 24. The bar sits above what any predictor that does not see the
session's own channel can reach on four seeds. Summed over the four seeds of each cell, the model lands 28 of 30 cells
within ±10%; the two outside are A2's 3 kB cells (1.20× and 8.96×, one seed's 66 s session in the other seeds'
parameters).

So the model holds where it was meant to be used: per cell and per channel, the level at which a lever is decided.
Restating clause 1 at that level after seeing these numbers would be moving the bar, and is the owner's call. The PRD
allowed one revision of the model; none was made, because the failing quantity is the seed-to-seed spread, which no
change to the model's terms reaches.
