# D4 (b): slot arithmetic for a silent turn, built and measured (2026-12-02, `stack-sim`)

**Gate:** owner GO 2026-12-02 ("go ahead", `DECISIONS.md`), form 3 of
[`prd_deep_rungs_2026-11-29.md`](../reference/prd_deep_rungs_2026-11-29.md) "D4 (b)". **Branch:** `build/2u-d4b`
(`88eb2805` the build, `b910a347` its reachability row, `ba95b057` the two fixes below) on `main` `8145e56a`. **The case:**
[`deep_refly_2026-12-01_evening.md`](deep_refly_2026-12-01_evening.md), s359.

## The mechanism, from s359's logs

The responder's ceiling was 1.75 x (one commanded rung-14 frame + turnaround + guard) = 81.0 s, plus 8.5 s of preamble
lookahead, counted from its own key-up (wall 1460.24 to 1549.8). The initiator's window was one rung-14 reply +
turnaround + guard + lookahead = 54.7 s, counted from the end of its own burst (1491.04 to 1545.8). Had the initiator
keyed the commanded rung 14 (42.8 s), the answer would have landed 41.7 s into its window. It keyed the leaked rung 7
(25.6 s, 2y), which moved the answer to 58.7 s, 4 s past the window; each later round started both timers from
near-identical instants and repeated. Any key-down shorter than the responder priced (a fallback, a closing turn) moves
the answer the same way; the 1.75 factor only separates the two ceilings when both count from the same instant.

## The build

- **The answer, both ends' arithmetic** (`TurnSession.slot_answer_s`): on the robust path, in session, a responder that
  heard nothing answers 8 s (`SLOT_REPLY_LATENCY_S`, a shared latency allowance; the bench's in-session reply latencies
  reached 7.1 s) + the CW ID allowance (`peer_id_allowance_s`, symmetric) + 60 s (`turn_layer.MESSAGE_CAP_S`, the slot
  every in-session robust key-down fits) + the guard after its own key-up. Each end's `turnaround_s` measures the other
  end, so it does not enter.
- **The responder** listens exactly that (`_recovery_listen`; the receiver drops the commanded-frame floor there).
- **The caller** listens from its key-up to the answer + two IDs + the longest reply the responder may key (rule 3's
  control shape, else 60 s), less its measured key-down (`slot_window_s`, anchored at its key-down start, which is no
  earlier than the responder's key-up whenever it keyed in reply). Widening only.
- **Rule R** prices the responder's ceiling at the answer, so a caller later than the allowance defers to it.
- **The robust path** (`AdaptiveLink.slot_path_robust`): the caller's data rung is robust, each end reading the fact
  both share (the caller the rung it keys, the responder the rung its newest report commands); off while a CONNECT_ACK
  is unconfirmed (a deep CONNECT outlasts any slot).
- Mirrored in the wall-clock sim and the window model; tests against closed form and the s359 numbers
  (`arq/tests/test_turn_slot_arithmetic.py`, 22).

## Falsifiers (registered before any run: R10 on 2026-11-29, R10b on 2026-12-02 in the PRD)

| id | measurement | revision | verdict |
|---|---|---|---|
| R10 phase C | lockstep, 33 pairs against `main` (Mac mini) | `b910a347` | **fired as written**: 29 of 33 identical, WGN -2 dB s1-s3 182.4 to 115.4 bps and MPG 5 dB s3 237.4 to 84.7 (geomean ~0.93 against 0.98) |
| R10 phase C | the same | `ba95b057` | **holds**: 33 of 33 decision-identical to `main` (geomean 1.000), none void |
| R10b | real time (bench-b), `--erase-after A:4:0`, 3000 B, cap 2400 s, all runs valid (0 late blocks) | `ba95b057` | **holds** on its one reading cell (below) |
| R10 | real time (bench-b), `--erase-after A:4:12`, both arms each cell, 3000 B, cap 2400 s | `ba95b057` | **holds** (below) |

**Phase C on `b910a347`, traced (both fixed in `ba95b057`, with tests).** (1) Rule R priced our burst at frames x
per-frame airtime, a preamble a frame, which overstates a robust train past the 60 s slot; against the slot answer the
deadline went negative and every first train after a CONNECT_ACK was deferred (WGN -2 dB: keyed at 50.6 s against 13.2
s on `main`). The slot clause now prices our burst at most one slot. (2) "Any rung in flight is robust" put a responder
on the slot while its caller keyed coherent bursts (MPG 5 dB s3: the caller re-keyed every 36 s into a responder
waiting 79 s); the flag now reads the caller's data rung at each end. The real-time branch runs then in flight on
`b910a347` were stopped and set aside unread (`d4b_rt/void_b910a347/`).

**R10b** (`d4b_rt/`, scorer `d4b_score.py`). A cell reads (b) only if `main`'s responder resolved the window after the
erased key-down at its ceiling:

| cell | `main` `8145e56a` | branch `ba95b057` | `main`'s responder after the erasure |
|---|---|---|---|
| -13 dB s1 | 20.3 bps, bit-exact, no overlap | **20.4 bps**, bit-exact, no overlap; the answer at 83.7 s, heard, the caller keyed on it | ceiling at 86.8 s: **reads** |
| -12.5 dB s1 | 39.7 bps (rung 7) | 20.4 bps (rung 14: B read the CONNECT at -12.48 dB against -12.10, the command differs before any changed code runs) | heard the caller's blind re-key: reported, not scored |
| -12.5 dB s2 | 39.7 bps | 44.0 bps; the answer at 83.7 s, heard, the caller keyed at 283 s where `main`'s re-keyed blind at 312 s | the same |

On its reading cell R10b holds on every clause: no overlap past 1 s, delivered, the branch's goodput 20.4 against
20.3. Where `main`'s caller re-keyed blind and its responder heard it, the branch's responder answers first and the
caller keys on its answer, 29 s sooner on -12.5 dB s2. The collision itself did not occur on `main` in these cells:
with 2y fixed, `main`'s 1.75x ceiling collides only when a caller's key-down is short enough that its blind re-key lands
within one preamble of the responder's ceiling (s359's leaked 25.6 s frame against a priced 42.8 s one). So this
evidence shows the build costs nothing where the case does not arise and answers first where it does; the arithmetic
that removes the collision is pinned in closed form against s359's numbers (`test_s359_today_and_with_the_slot`).

**Blast radius** on `ba95b057` (Mac mini, `select_tests.py --range 8145e56a..HEAD --run`): 4203 passed, 4 skipped, 12
xfailed. On `88eb2805` it had failed 7, all one test stub's signature (`test_continuous_rx`'s receiver stub without the
new `keydown_s`), fixed in `8214055b` with a test that the station hands the receiver its measured key-down.

**R10** (`d4b_rt10/`; -12.5 dB s1 re-run as a pair after both arms first came back void on one late block each, set
aside in `d4b_rt10/void/`). Every run valid, bit-exact, no key-down overlap past 1 s:

| cell | `main` `8145e56a` | branch `ba95b057` |
|---|---|---|
| -12.5 dB s1 | 39.7 bps (rung 7; B read the CONNECT at -12.02 dB) | 21.1 bps (rung 14; B read it at -13.00) |
| -12.5 dB s2 | 21.1 bps | 21.4 bps |
| -13 dB s1 | 21.0 bps | 21.1 bps |

Medians 21.1 against 21.1: R10 holds on every clause as written. The s1 cell's difference is the first command, set
by the responder's read of the CONNECT in its idle window, before a session exists (where the arithmetic is off by
construction, `slot_answer_s` requiring `in_session`): across the twelve real-time runs of R10 and R10b a CONNECT read
above about -12.3 dB commanded rung 7 and one below it rung 14, on both arms (`main` -12.02 to -13.39, the branch
-11.92 to -13.17). Here the erasure from 12 s left the responder a located preamble, D4 (a)'s case, so its next window
resolved on a heard frame in every run on both arms.

## Verdict

R10 (phase C and real time) and R10b hold on `ba95b057`; the blast radius is green. The case itself (`main`'s ceiling
reply keyed into its caller's blind re-key) did not arise in these cells, so the stack-sim evidence is that the build
costs nothing measurable and that the responder now answers inside its caller's window where `main`'s did not (R10b's
reading cell, and -12.5 dB s2's 29 s); the removal of the collision is the arithmetic, pinned against s359's numbers in
closed form. The bench is where the case occurred; a re-fly of the deep pair at 28.580 MHz is the next measurement.
