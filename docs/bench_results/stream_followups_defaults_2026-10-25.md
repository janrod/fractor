# Stream follow-ups landed: R default-on, Y held off, 128-byte records, a talking watchdog (2026-10-25)

Dated record; not edited after the fact. Evidence class `sim` unless marked (protosim's replay channel with the real
`TurnSession` and `AdaptiveLink`; the lock-step and wall-clock harnesses where named). Owner decisions 2026-10-25
([PRD](../reference/prd_stream_followups_2026-10-24.md)): (1) R + Y default-on, then a deep re-fly; (2) records
capped at 128 bytes; (3) a talking-without-progress watchdog at 15 min; (4) BUFFER unchanged; (5) Pat's close measured
on the re-fly. Code on `8a456f5` (bench branch `bench/r-default-2026-10-25`, identical to the commit on `main`).

## What landed

- **R, `TurnConfig.defer_late_reply`, on.** Its deadline is now also at least one frame of the rung the peer keyed.
- **Y, `TurnConfig.responder_answers_only`, off** (below); kept behind its switch with two refinements.
- **`STREAM_RECORD_MAX = 128`.**
- **`TurnConfig.talk_no_progress_s = 900`**: with data queued, no forward progress for 15 min while the peer keeps
  answering, the session ends through a DISCONNECT (`talk_watchdog_ends`).

## Three defects the validation found in the rules as built 2026-10-24

1. **R's deadline mispriced a robust burst.** It priced the peer's listen ceiling from our coherent burst alone (about
   1.5 s of slack). A robust burst decodes 2-9 s after it ends, and on its S2 fallback the peer prices our reply at its
   own robust frame (it listened 47.3 s in the traced seed). R withdrew every such reply until the session ended. The
   liveness matrix failed 158 of 416 runs (against 32, the blackout, before); six gate tests failed, all fade and
   S2 tests. Fixed: the deadline covers one frame of the peer's rung (`reply_deadline_s`); the traced seed completes.
2. **Y silenced the answer to a partly heard burst.** DATA heard without its `end_of_turn` frame was answered by the
   responder's next timeout; under Y it never was. Fixed: that silence is answered once (`_unanswered_data`), as
   ARDOP's IRS answers a frame it detected.
3. **Y removed the only way down where the initiator has no S2 rung.** On a coherent-only ladder the responder's
   recovery report was what moved a dead commanded rung; under Y the initiator re-flew rung 12 seven times and gave up
   (`test_g4_a_failing_rung_once_left_is_never_re_commanded`, lock-step). Fixed: Y applies only where
   `AdaptiveLink.has_fade_fallback`.

A fourth candidate, an initiator-side "R + Y deadlock", was built and deleted the same day: an initiator that
withdraws a reply still re-keys on its own timeout, and the liveness matrix was identical to the digit with it.

## Why Y stays off

With the three fixes, Y still breaks the deep-fade guards: on `fade+6-to--13@10s` 1 of 8 sessions moved data while
the fade was down (8 of 8 required; `test_the_fade_descent_stops_at_the_block_boundary.py`), and
`test_mirror_release.py`'s traced fade seed strands. In a deep fade the responder's repeated recovery
acknowledgements on the short lean frame are what move data, and Y suppresses exactly those. Suspending Y while the
responder's own S2 fallback is armed still failed two of the guards. The 2026-10-24 gate said default-on only if the
rules pass, so Y is off; a redesign is the owner's.

## Results on the landed tree

The overlap falsifier (`scripts/run_overlap_falsifier.py`, static -3 / -6 dB@4k, 2 kB, 8 seeds per arm):

| rules | complete / bit-exact | both keyed > 0.5 s | median, no injected delay, -3 / -6 dB |
|---|---|---|---|
| off | 64/64 / 64/64 | 27 intervals, 141.9 s | 1125 / 1344 s |
| R | 64/64 / 64/64 | 8 intervals, 42.7 s | 1125 / 1344 s (1.00x) |

All eight remaining intervals are in the late-responder arms. For reference, R + Y with the repaired deadline gave 6
intervals (32.5 s), 1.10x / 1.01x.

The stream liveness matrix (`scripts/run_stream_liveness.py`, 13 scenarios, 370 and 3000 B, 16 seeds): 383 of 384
complete outside the 1200 s blackout, 0 stalls, 0 integrity failures, 0 exceptions; the 32 blackout runs give up by
design. The one miss, `static-15-robust` seed 12 at 3000 B, is the record cap: it completes in 5885 s without the cap
and is still running at the run's 7269 s budget with it (R and the watchdog off change nothing). A 7-byte record header
and CRC every 128 bytes, where a coalesced write carried one, is about 5% more wire bytes at depth.

The blast-radius gate on the exact tree: 2888 passed, 0 failed.

Pinned tests moved, each for a stated reason: the legacy full-window T1 baseline runs with R and Y off (with them on it
still delivers bit-exact, in 236 s against 88 s); the blind-crawl window test counts D3's `held` windows as the ceiling
path (2 of 35 since R).

## On the bench (`RF-bench`)

Deep re-fly 4 on `8a456f5`, JA1CALL (FTX-1F) to N1CALL (IC-7300) through Pat and two TNCs, the re-fly 3 recipe (IC-7300
RFPOWER 0 / PREAMP 0, FTX-1F 0.05, 28.580 MHz, `FRACTOR_JURISDICTION=JA`), after a keyed two-way tone check (15.1 /
18.2 dB over the floor).

- **Delivered**: the 2503 B message bit-exact (apart from Pat's `X-` headers), connect 05:47:32 to BUFFER 2 at about
  06:06; 0 dead-input windows; PTT read back 0 at both ends after stopping; rigs restored.
- **Pat's close at depth (decision 5)**: FQ sent at about 06:08; Pat aborted at 06:09:28, "disconnect timeout". The
  close at depth still exceeds Pat's 60 s; the remaining option (answer DISCONNECTED with bytes outstanding) departs
  from VARA's contract and is the owner's.
- **Both keyed > 0.5 s: 3 intervals, 10.96 s.** (1) 05:59:31, 1.38 s: the IC-7300 resolved the FTX-1F's DATA burst
  11.6 s after it ended and replied; R was blind, because the station measures lateness from the carrier tracker's
  drop (`burst_end_mono`), None at this depth. The simulator measures it from the peer's emission, which is why the
  falsifier shows the benefit and the bench did not. A defect, next: stamp lateness from the decoded burst's end
  (`StreamingReceiver._decoded_burst_end_elapsed`). (2) 06:02:55, 2.41 s: both ends hit their ceilings and keyed
  recoveries into each other, Y's class (off). (3) 06:07:44, 7.17 s: the IC-7300 answered about 23 s after the
  FTX-1F's KEEPALIVE with a stamp present and R kept the reply; whether the repriced deadline is too lenient at depth
  (it adds the peer rung's worst frame) is open.
