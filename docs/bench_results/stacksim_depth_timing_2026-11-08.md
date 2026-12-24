# stack-sim at depth: why sessions between −6 and −2 dB@4k collapse, and two receive-timing fixes (night 2026-11-08)

Dated record; not edited after the fact. Evidence class `stack-sim` (medium on the bench-b, A on the laptop, B on
the Mac Mini, AWGN; [protocol](../reference/stacksim_test_protocol.md)). Follows the first campaign
([record](stacksim_campaign_2026-11-08.md)). One run per arm: sessions diverge on timing (two runs of identical code
on the asymmetric path took 842 and 1546 s), so single A/B pairs show direction, not effect size.

## Instrument findings first

* **The stand-in's 10 ms PTT poll stole the station's interpreter lock**: a slow window measured 1.6 s wall for 0.6 s
  of decode CPU. With the poll at 0.2 s (a backstop; the PTT call itself is reported synchronously), wall equals CPU
  on every pass. Decode costs below are CPU.
* **Per-pass decode cost** is now in every `turn_timing` (`pass_costs`: stage, rung, slots, CPU, wall).

## The depth failure

| run (fixes as shipped unless noted) | delivered | DATA frames sent → decoded | collisions (≥ 2 s) |
|---|---|---|---|
| static −6, 3 kB, both fixes off | no (30 min) | 23 → 18 | 7 (~4.5 s each) |
| static −6, 3 kB, both fixes on | no (30 min) | 29 → 18 | ≥ 9 (~4.5 s each) |
| static −2, 10 kB, both fixes off | no (30 min) | 39 → 30 | many (~4.5 s each) |
| static −2, 10 kB, both fixes on | no (30 min) | 58 → 51 | several (4.4, 6.2 s) |

At −2 and −6 dB both stations run robust rungs (8 or 9), one ~13–18 s frame a turn, answered by a 2.5 s detected ACK
or a 4.2 s short control frame. **Every reply window runs to its ~28–36 s ceiling**: the energy tracker cannot see a
short reply end at these SNRs, and the scheduled-end probes are only built for a *coherent* receive rung
(`StreamingReceiver._poll_for_burst_end`, `if not rl0.is_robust`), so a robust session's reply window is never probed.
A turn costs ~50 s for one 110 B frame. Worse, the two ends' ceilings race: A waits out its ceiling (~28 s), decodes
(3–5 s), and keys an 18 s frame ~33 s into B's window; B's window is limited near 51 s, cuts the frame, decodes nothing,
and B's recovery keys into the frame's tail (B's log: 18 of 38 windows ended at the ceiling having heard nothing).
This is the collision class of the ramp and the fade, and the one fixed turn slots remove by construction.

## Fixes (behind switches, on by default since `bdda8b6`)

1. **Weak-burst probes** (`FRACTOR_WEAK_BURST_PROBES`): a coherent burst too weak to latch the energy tracker gets
   probes once its preamble's CFAR onset fires, so it ends at its announced end, not its ceiling. Unit-tested
   (`test_a_burst_too_weak_to_latch_ends_at_its_end_once_its_onset_fires`, failing first).
2. **Detected ACK before the lead-list sweep** (`FRACTOR_DACK_BEFORE_SWEEP`): gate 11's sweep re-decoded 18–19 empty
   anchor slots (2.1–2.8 s CPU) in reply windows holding only the ACK; the detector (~1 s over a 27 s window) now
   answers first. It exposed a latent crash (`_robust_hit_of` read `rate_idx` off a detected ACK), fixed with a test.

With both on, the −2 dB session moved 51 frames against 30, but neither fix touches the robust reply window, and no
depth session completed. A third switch, **reply probes** (`FRACTOR_REPLY_PROBES=1`, off by default), probes a
robust session's expected reply at its expected end; its A/B is the next record.

## Other findings, for the owner

* **The anchor carries a control frame to −4 dB@4k** on AWGN (48/48 at every point to −4, 1/48 at −5, the station's
  T/2 receiver): the −5 dB robust-routing threshold is right. Replies missed at −1.4 and −3.7 dB were decodable
  (offline 1/1); they were lost to the late-resolving window, not to the channel.
* **A sender's fallback strands the receiver on the commanded rung** on an asymmetric path (+10 / −3): A fell back to
  robust rung 9 after missing replies while B kept planning rung 2 windows (41–91 slots) and decoded nothing in 9.
* **A 406 s listen ceiling** appeared on B in one session (one window ran 488 s): unexplained.
