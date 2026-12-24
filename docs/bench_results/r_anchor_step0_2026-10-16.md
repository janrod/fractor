# R-anchor Step 0: where the anchor pass spends a session's receive CPU, and what a cap buys (2026-10-16)

Dated record; not edited after the fact (results are appended once, after each run). BACKLOG R-anchor.
No shipped code changes: every arm is a harness wrapper (`scripts/run_r_anchor_step0.py`). The finding
that opened it is in [`wire_v5_step0s_2026-10-16.md`](wire_v5_step0s_2026-10-16.md): in a robust session
at −15 dB the rung-8 anchor pass took 81 of 94 s of window-decode CPU.

## The mechanism

Each decode pass is sized to its own rung's geometry over the window (`AdaptiveLink.slots_for_span`; the
streaming receiver since 2026-09-15). Over a 40 s window the anchor pass decodes 27 rung-8 slots:
3.82 s of CPU on an M2 Max, against 0.46 s for one slot (`passband-sim`, one thread). The anchor is in
every plan so a station still hears the peer's DISCONNECT, and a peer that returned to coherent; both
are single control frames.

## Where the anchor's CPU goes (one shipped session, −15 dB, seed 1, `passband-sim`)

Window-decode CPU 91.6 s, of which the anchor pass took 80.0 s (87%):

| window | windows | window CPU | anchor CPU |
|---|---|---|---|
| control, commanded rung coherent, robust not engaged (establishment) | 3 | 34.7 s | 33.7 s |
| control, commanded rung robust, robust engaged | 6 | 31.8 s | 27.6 s |
| idle (the responder before establishment), commanded rung coherent | 1 | 18.5 s | 15.6 s |
| data, commanded rung robust | 5 | 4.1 s | 2.9 s |
| control or idle, coherent, engaged | 3 | 2.6 s | 0.2 s |

About 62% of the anchor's CPU is establishment, 35% robust-engaged control windows, and 4% data windows.
In coherent sessions the anchor takes a smaller share: 28% of window-decode CPU at +10 dB (0.69 s a
window) and 36% at +20 dB (1.37 s a window), on one 60 B session each.

## First form: cap the anchor where the commanded rung is robust (parked)

Falsifier, written before its run: window-decode CPU cut by ≥ 50% in every robust session, outcomes
unchanged, and protosim's matrix within 0.98×.

| session | window CPU, shipped → capped | outcome |
|---|---|---|
| −15 dB, seed 1 | 117.6 → 94.9 s (19% less) | unchanged (bit-exact, both done, 9 key-downs) |
| −15 dB, seed 2 | 123.5 → 102.9 s (17%) | unchanged |
| −13 dB, seed 1 | 108.3 → 101.8 s (6%) | unchanged |
| −13 dB, seed 2 | 117.1 → 97.9 s (16%) | unchanged |

**Parked**: 6–19% against ≥ 50%. The breakdown above says why: it reaches only the robust-engaged control
and data windows, not establishment.

## Second form: cap the anchor at 2 slots in every control and idle window

Those windows carry single-frame control bursts. Data windows, and every pass but the anchor's, are
untouched. Falsifier, written 2026-10-16 before its run. The cap goes to the owner only if:
* on the passband leg (robust sessions at −15 / −13 dB and coherent sessions at +10 / +20 dB, two seeds
  each) window-decode CPU falls by ≥ 50% in every robust session, and every session's outcome
  (bit-exact, both done, key-downs) is unchanged;
* on protosim (the standing matrix, the deep fades, robust 3 kB at −12 / −8 dB, 16 seeds) no scenario's
  median goodput falls below 0.98×, none completes fewer, and there are zero invariant failures.

Otherwise it is parked with its numbers.

## Results, second form

| session | window CPU, shipped → capped | outcome |
|---|---|---|
| −15 dB, seed 1 | 99.8 → 53.0 s (**47%** less) | unchanged; the session ends 655.5 s against 672.2 s |
| −15 dB, seed 2 | 105.1 → 46.9 s (55%) | unchanged |
| −13 dB, seed 1 | 88.6 → 40.0 s (55%) | unchanged; 611.2 s against 626.6 s |
| −13 dB, seed 2 | 89.3 → 49.4 s (**45%**) | unchanged |
| +10 dB, seeds 1 / 2 | 5.7 → 5.7 s, 5.7 → 5.7 s | unchanged |
| +20 dB, seeds 1 / 2 | 11.3 → 11.4 s, 4.4 → 4.3 s | unchanged |

Protosim (`sim`, 12 scenarios × 16 seeds): every scenario 1.000×, completions unchanged, zero
invariant failures.

**Parked by its falsifier as written.** Two robust sessions fell below the ≥ 50% bar (47%, 45%).
Everything else held: no outcome changed, the deep sessions finished about 15 s sooner, coherent
sessions were untouched, and protosim was identical. The 50% bar was set by this Step 0's author, so
this goes to the owner as a near miss with its numbers: a 45–55% cut in a deep session's receive CPU,
at no measured cost, in exchange for a receive-plan change.

### Informative, after the verdict: twelve more robust sessions (fresh seeds 3–6)

The verdict above stands as written. This only widens the distribution the owner decides on
(`results/r_anchor/e2e_control_more.json`):

| SNR@4k | window CPU cut, seeds 3 / 4 / 5 / 6 | outcomes |
|---|---|---|
| −15 dB | 53% / 52% / 46% / 52% | unchanged; sessions end about 15 s sooner |
| −13 dB | 49% / 54% / 60% / 55% | unchanged; 13–22 s sooner |
| −11 dB | 58% / 50% / 56% / 48% | unchanged; 13–24 s sooner |

Over all sixteen robust sessions the cut is 45–60%, median about 52%; five fall below 50%, and no outcome
changed in any of them.
