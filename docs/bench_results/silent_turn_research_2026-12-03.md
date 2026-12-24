# Who keys after silence: the silent turn researched overnight (2026-12-02/03, `sim` / `stack-sim`)

**Owner, 2026-12-02 evening:** revert D4 (b); "go back to the s359 collision, take a step back, look at it
architecturally and come up with solutions"; "test multiple directions and multiple solutions throughout the night".
CPU only, radios off. **PRD:** [`prd_silent_turn_2026-12-02.md`](../reference/prd_silent_turn_2026-12-02.md) (the
research, the candidates, the falsifiers P1-P6 written before each ran, and every trace in order). **Branch:**
`research/silent-turn` (switches off by default); arm commits (defaults flipped, never merged) on
`research/silent-turn-*-arm`. **Machines:** the Mac mini and the bench-b; the laptop only for protosim seconds-long
runs and unit tests.

## The architecture finding

On `main` both stations key after a silent window, each on its own ceiling, anchored at an instant the other end
cannot see. A responder cannot know whether its last reply was heard, so it cannot know which of the caller's
key-downs anchors the caller's timer: any pair of ceilings is wrong for one of the two loss patterns. The bench has now
shown both (s359 a lost frame on `main`; s361/s362 a lost reply on D4 (b)), and lockstep stack-sim reproduces s359's lock
on `main` (P1 A:5:0, from the medium's log: B's 87 s ceiling KEEPALIVE at 282.59 s under A's blind re-key at 292.52 s,
13.85 s, repeating for 17.95 s). The incumbents avoid it by construction: ARDOP and VARA let only the ISS repeat (the
IRS answers what it hears), PACTOR shares a fixed cycle.

## Directions

Each candidate against base (`main`'s code, `f558beb5`); the falsifiers as registered in the PRD before each ran.

| direction | what it is | P1/P1b (lockstep erasures) | P3 (protosim fade guards) | P4 (phase C, 33 pairs) | P5 (real time) | P6 (stream fuzzer, 416) | verdict |
|---|---|---|---|---|---|---|---|
| base | both seize (1.0x / 1.75x ceilings) | 8 of 40 cells overlap (s359's lock) | reference | reference | (bench: s359) | 0 failing, 0 overlap | collides by construction |
| D4 (b), merged then reverted | both seize, slot arithmetic | (stack-sim R10/R10b held) | - | 33/33 | **fired on the bench** (s361/s362) | - | reverted 2026-12-02 |
| Y1 / Y2 | one seizer (ARDOP's IRS / ISS) | - | **fired** (0/8 data in the -13 dB fade) | - | - | - | traced: four mechanisms |
| Y1e | Y1 + answer-start window (cap) + poll + 4 fixes | holds (5/5, 1.060) | holds but the mirror test's strict comparison | holds (32/33 identical, 1.001) | holds (4/4) | 0 failing, **1 overlap** (teardown 1.44 s), 1.005 | close; coherent cost (`static+12-loss0.2` 1.138x) |
| Y2e | the data holder seizes | - | as Y1e | - | - | **16 overlaps** (two holders) | out |
| S1c (PACTOR cycle), random backoff, better arithmetic | - | analysed only | | | | | not competitive / not collision-free (PRD) |
| **Yr v10** | Y on the robust path only: the responder silent while the peer may key robust (its DATA rung, its silence-armed listen); the initiator's Y rules once it keys robust or its fallback is armed; answer-start window (cap, floor after a robust key-down); poll; full robust listen; robust control answers; the caller expects control after a robust or control-only key-down | 40/40 delivered, **1 overlap** (the false detected ACK below; base 8), 1.053, min 0.980 | holds but the mirror test's strict comparison | **holds** (33/33, 29 identical, 1.007, min 1.000) | **holds** (4/4 valid, bit-exact, no overlap, 19.8-20.4 bps) | **holds** (416/416, 0 overlap, 1.002) | the candidate |

Yr reached v10 through nine traced failures, each a mechanism of "one seizer" rather than a tuning (the PRD lists each
with its evidence): the answering end's give-up, a partly heard burst, rule R's withdrawal, the re-cut's need for an
ack (the poll), the window's price on the robust path, the path test at the responder (twice: the command, then the
CONNECT's rung), the answering end's listen, its answers' waveform and the caller's decode plan, and the initiator's
rules on a healthy coherent path.

## Open items found on the way

- **A false detected ACK read inside the peer's frame** (a `main` defect, found on P2 and P1b): fixed on
  `fix/dack-late-code` (a crawl decode no longer searches for detected ACKs; a code beginning more than 3 s after the
  expected reply start is dropped); DF1-DF3 hold ([record](false_dack_late_code_2026-12-03.md)); merge the owner's.
- **`timeline.py` misaligns lockstep stack-sim** by seconds (station wall clocks); three of the night's traces were read
  with it and retracted in the PRD. `mtimeline.py` (the medium's key-down log) is the authority.
- **The window snapshot fails to pickle** (a lambda on the link), so `fd_replay.py` cannot replay those windows.
- **Correction (2026-12-03 morning, `sim`):** Y does not remove the mutual mirror lock. Swept over seeds 1-12
  (`fade+6-to--18`, 6 kB), the lock forms on 5 seeds under Yr v10 (seed 5 1056.8 -> 775.7 s with the release) and 6 on
  `main`; seed 4, the test's, is one where it no longer forms under Yr. The test is re-seeded to 5 on `build/yr-v10`
  (holds on both trees); the two lines below that say Y removes the lock are wrong.
- **P3's `test_mirror_release`** compares a release switched on and off on a mutual mirror lock that Y removes; under Y
  both arms finish together or the off arm first, so its strict "on is faster" fires by its letter on every Y variant.

## The candidate with the false-detected-ACK fix

The one P1b overlap left on v9/v10 (-13.5 dB s2 A:3:0) is not the silent turn: it is a false detected ACK read at the
reply start inside the peer's full robust KEEPALIVE, at a depth where band energy cannot discriminate (the `main` defect
traced in [`false_dack_late_code_2026-12-03.md`](false_dack_late_code_2026-12-03.md), which gained a fourth part for
it: a code that begins inside a robust preamble the window located is the frame's start). Yr v10 with that fix
(`016184ec`, lockstep): -13.5 dB s2 A:3:0 no overlap, 20.6 bps (base 15.0 with a 17.9 s overlap); `mpmm11` s3 no overlap,
49.8 bps (base 26.9 with 24.1 s).

## Verdict

**Yr v10 is the candidate**: the incumbents' answer (one end keys after silence) applied on the robust path, where the
two-seizer collision lives, with the improvements each traced failure forced. Against `main`'s code it holds P4
(coherent phase C, 33 of 33, 29 identical, geomean 1.007), P5 (real time, 4 of 4) and P6 (stream sessions, 416 of 416,
no overlap, geomean 1.002); on P1b (40 lockstep erasure cells at -12.5/-13.5 dB) it removes 7 of `main`'s 8 overlapping
cells and is 1.053x faster, the eighth being the false detected ACK, which the separate defect fix removes (both
together: that cell clean, 20.6 bps). P3 fires by its letter on `test_mirror_release` only, whose premise (a mutual
mirror lock) Y removes. It has not been on air; a bench re-fly of the deep pair at 28.580 MHz is the measurement that
would settle it, after the owner's gate on the design.
