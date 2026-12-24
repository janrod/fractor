# Teardown after a fade: the reported defect is misattributed, and a latent one is fixed

2026-09-27. Evidence class **`sim`** throughout (`arq/protosim.py` and unit-level `TurnSession`).

## What was reported

A measurement agent reported that in `TurnSession._on_timeout` the window budget
(`retries > max_burst_retries`) is checked before the `DISCONNECTING` branch, which has its own
bound (`_disconnects > disconnect_retries`, ARDOP's teardown rule). The claim was that sessions
which deliver after a fade enter teardown with `retries` near the budget and die on it,
reporting `gave_up=True` after delivery completed. The reported rate was 5 of 16 seeds on
`fade+6-to--13@10s`, with S2 at the shipped N=3 / extra=4.

## Expectation, written before running

5 of 16 seeds with `delivery_complete and gave_up` on `fade+6-to--13@10s`. If the mechanism is
the teardown ordering, the sender's last state before `DONE` is `DISCONNECTING` on every one.

## Reproduction and trace

The count reproduces exactly. Seeds **0, 10, 11, 12 and 15** complete at the receiver and give up
at the sender (14/16 complete, 7/16 give up). `fade+6-to--18@10s` has 0/16 complete, 16/16 give
up and no such seed.

The mechanism does not reproduce. On all five seeds the sender gives up in **`SENDING`**, with
`pending == 1`, `_disconnects == 0` and `retries` going 6 → 7. It never reached `DISCONNECTING`.

The trace for seed 15 runs as follows. The final chunk (abs index 8) is keyed on rung 19 and the
receiver decodes it at t = 180.9 s, so `delivery_complete` goes True with `_rx_expected = 9`. The
receiver then keys ten KEEPALIVEs carrying `ack_seq = 9`, all on rung 19. Every one is heard
cleanly, with no collision (`collisions = 0`), and every one fails its FER draw at an in-burst
SNR of −11.6 to −14.7 dB@4k. At −13 dB rung 19's FER is 0.69 on the shipped profile, and deeper
it is worse. The sender re-keys chunk 8 seven times, hears no ack and exhausts the window budget.
Seeds 0, 10, 11 and 12 show the same shape: the receiver keys 10 acks after delivery, all on rung
19, and the sender gives up in `SENDING` with one chunk unacknowledged.

## Verdict

**The 5/16 is not a defect.** It is the lost-final-ACK problem at the data layer: the data frame
won its FER draw and the acks lost theirs. The sender cannot know that delivery happened, and
`gave_up` is documented as the sender's view ("reached DONE by retry exhaustion before
delivering", the counterpart to the receiver's `delivery_complete`). So `gave_up=True` beside
`delivery_complete=True` is two honest verdicts from two ends. Whether a sender should hold
longer below rung 19's floor is the bounded-hold design question in `prd_short_payload_frame.md`
step 3 (b), which is an owner gate. It is not something to fix here.

**The ordering the report named is a real defect, but a latent one**, and it did not cause any
of the five seeds. `retries` is reset only by progress, meaning a change in `(len(_rx_buf),
pending)`. So silence that ends in a bare KEEPALIVE (no data, nothing newly acked) carries
`retries` into `DISCONNECTING`. With `retries ≥ max_burst_retries − disconnect_retries + 1 = 4`
on entry, the window budget fires before `disconnect_retries`, which has two effects:

* `gave_up` reads True for a clean close with the initiator's queue fully acked. That contradicts
  the `_gave_up` comment in `__init__`: "NOT set by the post-delivery DISCONNECT timeout, which is
  a clean close".
* The teardown is cut short of `disconnect_retries` DISCONNECT attempts, once `retries ≥ 5` on
  entry.

This shape is reachable in a two-way session: the initiator's queue drains, a fade silences the
peer for ≥ 4 windows, and then the peer's bare KEEPALIVE arrives. It is also reachable through
the CONNECT retries that CONNECT_ACK does not reset (C1 row), when the payload is empty. The
protosim scenarios are one-directional, and in them the ack that drains the queue is also the
turn that enters `DISCONNECTING`, with `retries` reset. So the matrix never reaches the path.

## Fix

This is a defect fix, because it restores the documented intent. `arq/turn.py`
`_on_timeout`: the window-budget give-up no longer fires in `DISCONNECTING`, so teardown is
governed by `disconnect_retries` alone. It is a one-condition change to the existing `if`, and
the branch order is unchanged, so it composes with the unmerged time-bounded-hold edit to the
same function.

Regression test: `arq/tests/test_turn.py::
test_teardown_is_governed_by_disconnect_retries_not_the_window_budget`. It builds the two-way
shape at unit level, with 4 silent windows and then a bare KEEPALIVE, so the initiator enters
`DISCONNECTING` with `retries = 4`. All DISCONNECT ACKs are then lost. Before the fix it fails
with `gave_up == True` and pending 0. After the fix it passes, with `gave_up == False` and
exactly `disconnect_retries` DISCONNECTs keyed.

## Before / after

Standard matrix plus the deep-fade arms, via `scripts/run_short_control_protosim.py --arms A
--seeds 16` (S2 N=3 / extra=4). The before and after outputs are **byte-identical**:

| scenario | complete | during fade | key-downs | air s | virt s | invariants |
|---|---|---|---|---|---|---|
| static+12 | 16/16 | 16 | 8.5 | 17 | 37 | clean |
| static+4 | 16/16 | 16 | 8.8 | 22 | 44 | clean |
| static+12-loss0.2 | 16/16 | 16 | 12.7 | 30 | 67 | clean |
| drift+10-at--6dB/h | 16/16 | 16 | 8.5 | 18 | 38 | clean |
| fade+6-to--6@10s | 16/16 | 16 | 17.6 | 168 | 292 | clean |
| static-15-robust | 16/16 | 0 | 95.6 | 2632 | 3121 | clean |
| fade+6-to-0@8s | 16/16 | 16 | 15.5 | 96 | 209 | clean |
| h6-static0 | 16/16 | 16 | 11.2 | 102 | 215 | clean |
| fade+6-to--13@10s | 14/16 | 14 | 35.8 | 347 | 801 | clean |
| fade+6-to--18@10s | 0/16 | 0 | 52.0 | 389 | 520 | clean |

The sender verdicts on the deep arms are also identical before and after. On
`fade+6-to--13@10s`, 7/16 give up, and 5 of those are complete at the receiver (seeds 0, 10, 11,
12 and 15). On `fade+6-to--18@10s`, 16/16 give up. Nothing got worse and nothing moved, which is
what a fix to a path the one-directional matrix never reaches should show.

Tests after the fix, run single-process with BLAS pinned: `arq/tests/test_turn.py`,
`test_protosim.py` and `test_wallclock_sim.py` give **327 passed, 3 xfailed, 1 failed**. The one
failure is the deliberately red
`test_robust_only_session_is_byte_identical_after_the_fs_change`, at 44 key-downs against a
pinned 34. That is S2's known cost on a [16, 17, 18] ladder, it is unrelated to this change, and
it is left for the owner.
