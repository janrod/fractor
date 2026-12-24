# Reply probes end the depth collapse; W-slot's data slots add nothing measurable on top (stack-sim, 2026-11-09)

Dated record; not edited after the fact. Evidence class `stack-sim` (three machines, AWGN, one run per arm). Follows
[`stacksim_depth_timing_2026-11-08.md`](stacksim_depth_timing_2026-11-08.md), whose diagnosis it tests: in a robust
session every reply window ran to its ~28–36 s ceiling, and the two ends' ceilings raced into ~4.5 s collisions.

**Reply probes** (`FRACTOR_REPLY_PROBES=1`, off by default): an in-session reply window is probed at the reply's
expected end and then on a doubling back-off, whatever its rung family and carrier state; the probe's decode runs the
detected-ACK detector, whose ACK ends the turn. The first build covered robust receive rungs only, and the reply
windows on the anchor (a detected ACK) still ran to the ceiling (the `static_m2_rp` arm); the second covers both.
**W-slot A, step 1** (`FRACTOR_TURN_SLOTS=1`): robust DATA frames fill their slot (rung 8 and 9 at 15 s), L96 on
rungs 7/8/9; control frames unchanged. Both arms below also carry the night's two timing fixes (on by default).

The station's message mode stops at `--max-keydowns 40` per station (its default; the TNC sets it unbounded since a
live Pat exchange hit it), so at depth, where a robust frame carries 110 B, no 10 kB session could finish: the rate of
DATA frames through is the comparison where delivery fails.

| arm | delivered | time | DATA frames sent → decoded | collisions over 0.5 s | frames/min |
|---|---|---|---|---|---|
| −6 dB, 3 kB: timing fixes only (`static_m6_on_rerun`) | no | 1697 s | 29 → 18 | ≥ 9 (~4.5 s) | 0.6 |
| −6 dB: + reply probes (`static_m6_rp`) | **yes** | 746 s | 18 → 18 | 0 | 1.4 |
| −6 dB: + reply probes + slots (`static_m6_A_rp`) | yes | 846 s | 27 → 17 | 1 (4.5 s) | 1.2 |
| −2 dB, 10 kB: timing fixes only (`static_m2_on`) | no (key-down limit) | 1620 s | 58 → 51 | several | 1.9 |
| −2 dB: + reply probes, robust windows only (`static_m2_rp`) | no (key-down limit) | 1025 s | 39 → 37 | 1 (2.3 s) | 2.2 |
| −2 dB: + reply probes + slots (`static_m2_A_rp`) | **yes, 154 bps** | 519 s | 41 → 41 | 0 | 4.7 |
| −2 dB: + reply probes, full (`static_m2_rp_full`) | **yes, 160 bps** | 500 s | 57 → 57 | 0 | 6.8 |

* **Reply probes are what ends the collapse.** At −6 dB the session that delivered nothing in 30 minutes, with nine
  ~4.5 s collisions, delivered bit-exact in 746 s with none; at −2 dB, 10 kB in 500 s at 160 bps with none. Each end
  now finds the reply at its known time, so the ceilings no longer race: the incumbents' rule (a reception ends at
  start + known length) applied to the reply. Covering the anchor's windows mattered: the robust-only first build
  still hit the key-down limit at −2 dB.
* **W-slot's data slots add nothing measurable on top** (−2 dB: 519 s with slots against 500 s without; −6 dB: 846 s
  against 746 s, and 10 frames lost to check). This step slotted only the DATA frames; the timing determinism W-slot
  argues for (known turn lengths for control and replies) is not built, so this is no verdict on W-slot.
* One run per arm; sessions diverge on timing. These are directions, strong ones where the change is from "never" to
  "always" (−6 dB delivery, the collisions), and to be repeated before any default moves.
