# v9 step 1: the frame layer (B3) with rate control's baseline decider (4a), falsifiers (2026-11-26)

Dated record; not edited after the fact. Registered before any code of the step
([plan](../reference/plan_v9_build_2026-11-26.md) step 1). The designs are approved:
[rate control](../reference/prd_rate_control_2026-11-25.md) (§2 the baseline, §3 the deletions, §5 the falsifiers),
[the v9 wire](../reference/prd_wire_v9_2026-11-26.md) (§6, B0 frozen). This record fixes each falsifier's instrument,
arms, cells and bar, as those PRDs wrote them; where a PRD clause needed a reading to be measurable, the reading is
named and the reason given. The improvements of rate control §2a are not in this step; they are step 5.

## Registered before it runs (2026-11-26 10:56)

### The arms

- **Control:** `main` at the step-1 branch's fork point (the merged frame-driven receiver; the hash goes in the run's
  header). Frame v8, today's report path, the S2 walk and mirror.
- **Step 1:** the branch's head. Frame v9 (nibbles 10/11, the §6 prefix), the baseline decider at the receiver
  (the delivery ledger, Mercury's carousel rules of rate control §2, the command and frame count on the wire, the
  Doppler gate and the burst count applied at the receiver), and rate control §3's deletions.

### F1, nothing parses the old wire (v9 §4 item 1; `sim`)

- **Instrument:** a fixture of v8 frames frozen from `main`'s emitter before the change: every `FrameType` in the
  full layout, with empty and full payloads at each selectable rung's `k` where the frame fits, the full prefix's
  extremes (rate_idx 0/15, snr_q 0x00/0x7F/0x80/0xFF, doppler_q 0/254/255, burst_len 0/31, every flag), and compact
  DATA frames (nibble 9) in the 96-bit block at session ids 0, 1, 0x5A and 0xFF, payloads 0-5 bytes. A test file
  beside `arq/tests/test_frame.py`.
- **Passes if** the v9 `Frame.from_bits` returns `VersionMismatch(seen=8, crc_ok=True)` for every full frame and
  `VersionMismatch(seen=9, crc_ok=True)` for every compact one (given its session id), and never a `Frame` or
  `None`; and a station that receives three of them in one session logs `peer_version_mismatch` exactly once.
- **Fires on** any v8 frame parsed as a `Frame`, any `None` or `crc_ok=None`, or a log count other than one.

### F2, no regression (rate control §5 item 1; `stack-sim`)

- **Machine:** the bench-b, one lane, real time, the arms alternating per cell and seed; a void run (late blocks,
  underruns, no key-down) re-run up to three tries.
- **Cells:** the phase C grid (`scripts/stacksim/score.py` `PHASE_C_CELLS`, eleven cells, 3000 B, cap 1800 s), and
  the fading campaign of [2026-11-13](stacksim_fading_2026-11-13.md) at its payloads, cap 2100 s: `good` +12 20 kB,
  `good` +20 20 kB, `moderate` +6 20 kB, `moderate` 0 10 kB, `moderate` −6 5 kB, `poor` −10 3 kB, `flutter` +6 10 kB,
  the −13 dB fade on `moderate` (`0:6,10:6,11:-13,610:-13,611:6`) 20 kB, the New Zealand trace on `moderate`
  (`trace:newzealand_9212km@2026-11-07`) 20 kB. Seeds 1-6 every cell. Twenty cells.
- **Metric:** `goodput_to_delivery_bps`; a run that does not deliver scores 0.
- **Passes if** every cell's median on step 1 is at least 0.95 of the control's, the geomean of the twenty cell ratios
  is at least 0.97, and every valid run of step 1 delivers bit-exact.
- **Fires on** any cell below 0.95, a geomean below 0.97, or any valid step-1 run not bit-exact. A cell with fewer
  than six valid runs in either arm after the tries is reported incomplete, and an incomplete cell is not a pass.

### F3, each defect's own cell (rate control §5 item 2)

Read from the F2 runs' `adaptation.jsonl` (per burst: direction, time, rung, DATA or not, slots, heard), seeds 1-6.

- **2j** (the −13 dB fade cell): on every seed, in each direction that keys DATA inside the fade (11-610 s), the
  last rung-7 DATA burst inside the fade is followed, inside the fade, by DATA on a rung whose frames heard over
  frames sent, summed over that rung's DATA bursts inside the fade, is at least 0.90. Reading: the PRD's "leaves
  rung 7 within one fade-hold of the fade's start" is measured inside the fade, because this cell's fade (600 s) is
  shorter than the hold (900 s) and the literal clause could not fail. A direction with no rung-7 DATA in the fade
  passes this half and is reported.
- **2k** (`moderate` −6 dB, 5 kB): on every seed, no direction keys more than 3 consecutive DATA turns of one block
  (slots 1) on a robust rung (`RungLink(r).is_robust`); and the cell's median on step 1 is above the control's
  (ratio > 1.00).
- **2m** (the −13 dB fade cell, after the lift, t ≥ 611 s): on every seed, a direction whose first DATA burst after
  the lift is on rung 3 keys DATA on a rung faster than rung 3 within its next 10 DATA turns. A seed with no rung-3
  DATA after the lift passes and is reported.
- **C-ref** (`RF-bench`): the first coherent DATA burst after a robust CONNECT has every frame heard on 10 of 10
  bench sessions. A radio clause: its bar is fixed here and it is flown at plan step 4 (B8), with the owner.
- **Fires on** any seed failing its clause, the 2k ratio at or below 1.00, or C-ref below 10 of 10.

### F4, the mirror's deletion (rate control §5 item 4; `stack-sim`)

- **Cells:** the −13 dB fade cell of F2 (its runs reused); and the 1200 s blackout as the 2026-11-12 stack-sim ran it
  ([record](deep_fade_design_d_2026-11-12.md)): AWGN, `0:6,60:6,62:-18,1262:-18,1264:6`, 20 kB, cap 2400 s, seeds 1-6,
  both arms alternating on the bench-b.
- **Metric:** delivery, the PRD's "delivers less". On the −13 dB cell the count of seeds delivered bit-exact (its
  goodput is F2's); on the blackout the responder's `delivered_bytes` at the session's end, bit-exact as a prefix.
- **Fires if** step 1 delivers the −13 dB cell on fewer seeds than the control, or the blackout's median
  `delivered_bytes` on step 1 is below the control's.

### What is not a falsifier here

- **Lockstep** proves nothing about goodput (its falsifier 2 fired twice, [record](lockstep_2026-11-26.md)). The
  deletions' refactor-only commits use `scripts/stacksim/lockstep_diff.py` to show they decide as `main` does; that is
  a check on a commit's claim, not a verdict on the step.
- **The run's cost:** 252 runs (132 phase C, 108 fading, 12 blackout), roughly 26 hours on one lane (phase C ~1.5 min a run, the fading cells and the
  blackout 8-35 min). The scorer is written and committed before the first run.

## F1 holds (2026-11-26 11:22, `sim`)

On `build/v9-step1` (`2416b7a`): `arq/tests/test_frame_v9_rejects_v8.py`, 746 passed. Every one of the 720 frozen v8
frames is `VersionMismatch(seen=8 or 9, crc_ok=True)`, none a `Frame` or `None`, and three of them in one session log
`peer_version_mismatch` once. One reading taken while building: a v8 compact frame with no session seed to check its
CRC returns `None`, the noise verdict, as v8 gave its own; F1's clause names compact frames given their seed, so the bar
is untouched, and noise now reports one nibble in 16 (6) where v8 reported three (6, 10, 11).

## An observation, not a verdict (2026-11-26 13:10, `sim`)

Protosim's `fade+6-to--13@10s` on the step-1 build, seeds 0 and 1: both deliver bit-exact at about 712 s, but move 10 B
during the 600 s at -13 dB, where the S2 walk moved 110-440 B (its unit test's pin). The decider walks the coherent
rungs down on dark rounds, the 90 s floor fallback takes it to rung 6 (the deepest, 3.3 bps), and from there Mercury's
rules climb slowly: the start rung at -13 dB with a 5 dB margin is rung 5, each probe up waits 8 rounds of multi-minute
crawl frames, and rung 14 sits within 3 dB of its floor, so its prior is zero until probed. The cell's judges are F2-F4
above on stack-sim; the 5 dB margin against the robust family's spacing is where step 5's improvements (rate control
§2a items 2 and 3) are measured.

## A finding while porting the suite (2026-11-26 13:39, `sim`)

`arq/tests/test_shape_decode.py::test_a_burst_is_heard_whole` passes on `main` and fails on the branch (alone, both
trees). Traced: on the branch the detected-ACK despreader fires inside that window (`detected_ack_rxs` 1, no coherent
pass), the window resolves on it and one entry is heard; on `main` it does not fire there and the coherent passes decode
all 8 frames. `streaming_rx.py` differs from `main` only by the deleted feed and the despreader is unchanged, so the
input differs: v9's header bits change the burst's waveform. Varying the burst on the branch (seven other seeds and
headers) decodes all 8 each time.

The instrument behind it (scratch `dack_fa.py`): the despreader run on each burst's leading window, offline, 300 random
8-frame rung-3 DATA bursts at +12 dB@4k, returns a code on 225 of 300 on `main` (v8) and 230 of 300 on the branch (v9);
on pure noise 0 of 20. So the armed despreader answers most coherent data bursts on both wires, and the receiver's
own path normally keeps it from winning. What the receiver path's rate is, and what it costs a session, is not measured.
Not re-seeded: the test's case stands failing until that rate is measured on the receiver's path, both trees.

**On the receiver's path (2026-11-26 14:30, `sim`).** The window of `test_shape_decode` (the streaming receiver armed
for a detected ACK, an 8-frame rung-3 DATA burst at +12 dB@4k, the anchor uncapped), 40 random bursts per tree on the
same channel seeds (`~/fractor-bench-data/dack_rx_probe.py`, run as a test inside each tree):

| tree | burst heard whole | window lost to a false detected ACK |
|---|---|---|
| `main` (frame v8) | 36/40 | 4/40 |
| `build/v9-step1` (frame v9) | 38/40 | 2/40 |

In every short window the despreader's code resolved the window at `end_of_turn` with one entry heard. **A defect on
`main`, not v9's:** an armed receiver loses a peer's whole DATA burst to a false detected ACK in 2-4 of 40 such
windows, each a resend. The test's own case is one of v9's 2; re-seeding it only moves which burst is lost.

**Correction, 2026-11-26 14:33: the 2-4 of 40 above is the test's harness, not the station.** The window there runs
with the carrier tracker and the narrowband-line check monkeypatched off and the anchor uncapped (`test_shape_decode`'s
setup, copied). With the deployable's receiver defaults on the same 40 bursts a tree, no window hears the burst whole on
either tree (each ends at `announced_end` with two entries: a fresh responder's window is an idle one, whose anchor pass
decodes at most two slots, R-anchor) and the despreader returns a code in 37/40 (v8) and 36/40 (v9). So "a DATA burst
lost to a false detected ACK" is shown only in that harness; what the despreader's codes on coherent DATA cost a real
two-way (stream) session is not measured, and nothing here says the station loses data to it. The v8/v9 parity stands:
the rates match on both setups.

**It costs a session (2026-11-26 14:59, `sim`).** `test_wallclock_sim::test_A1_streaming_zero_timeouts_zero_collisions_
across_the_ladder[3-8]` on the branch (rung 3, burst 8, +12 dB, seed 1, the wall-clock sim's streaming receiver at its
defaults): the responder keys a full 1.99 s KEEPALIVE at 16.22 s (to 18.21 s); the initiator, armed for a detected ACK
after its 4-frame DATA turn, resolves its window at 17.07 s, 1.3 s into that frame, on a detected-ACK code the
responder never keyed, and keys 3 DATA frames at 17.29 s into it: the cell's one collision and one timeout, then a
13.7 s responder window. The class is `main`'s too (the rates above match); the bits decide which windows it hits.
**A defect, alpha-blocking under the no-known-defects rule.** The tests it fails on the branch stay red, not re-pinned.

## The false detected ACK, its fix registered before it is built (2026-11-26 15:06; owner: fix on `main` now)

The fix restores the existing intent (a detected ACK is heard only when the peer keyed one), so it is a defect fix, not
a gate. **The rule:** when everything a frame-driven decode heard is a detected ACK, the window resolves on it only if
the band falls back after the code's key-down: the RMS from the code's end to the newest audio is compared with the
RMS over the code itself, and a band still at the code's level (the code sat inside a longer key-down, a frame) drops
the detection and the window carries on. Where the code itself is not clearly above the band's floor (a deep, true
detected ACK, indistinguishable by energy) the detection stands, as today. `main` first, then merged into
`build/v9-step1`.

Falsifiers (`sim`), each wrong if it fails:
1. **The session cost is gone:** `test_wallclock_sim::test_A1_streaming_zero_timeouts_zero_collisions_across_the_ladder`
   passes on every cell on both trees (zero timeouts, zero collisions), and on the branch the
   `test_shape_decode::test_a_burst_is_heard_whole` and `test_reply_shapes` latch test pass.
2. **The false wins are gone on the receiver's path:** `dack_rx_probe.py` (the 40-burst probe above, the test
   harness's setup) loses no burst to a false detected ACK on either tree (0/40).
3. **True detected ACKs are still heard:** every detected-ACK test passes unchanged (`arq/tests/test_detected_ack*.py`,
   `test_shape_decode::test_a_detected_ack_is_heard`), and the blast radius on `main` is green.

**The fix: all three falsifiers hold (2026-11-26 15:31, `sim`).** On `fix/false-dack` (main plus the fix) and on
`build/v9-step1` with it merged:
1. A1 passes on every cell on both trees; on the branch the shape-decode burst test and the reply-shapes latch test pass.
2. The receiver-path probe loses no burst on either tree: 40/40 heard whole on `main` (was 36/40) and on v9 (was
   38/40), with the despreader still returning a code in 4/40 and 2/40 windows: the check, not the despreader, ends them.
3. Every detected-ACK test passes unchanged; `main`'s blast radius with the fix 2302 passed, 3 skipped, 12 xfailed.

Built in three readings, each forced by the probe: the matched code's own length (the longest armed shape overshot the
code), a wait for 0.1 s of audio past the code, and power above the floor rather than RMS (in the 48 kHz window
+12 dB@4k is about +4 dB, where an RMS ratio would have rejected a true detected ACK). 9 unit tests pin the rule
(`arq/tests/test_false_detected_ack.py`).

## F2 fired: phase C, stopped at 59 pairs (2026-11-26 20:59, `stack-sim`; owner: stop the grid, revise the design)

Staged (owner 2026-11-26: phase C first, all three machines): control `main` `cfcd0e8` (the false-detected-ACK fix
included), step 1 `0516ba4`; the bench-b, the Mac mini and the laptop, one lane each, 3000 B, cap 1800 s. Stopped by
the owner after 59 valid control/step-1 pairs (4-6 seeds a cell; the mini's voids were late blocks under its other
account's load). Every valid run bit-exact; no step-1 run engaged robust establishment (so the short-frame arming
defect fixed after `0516ba4` did not act).

| cell | pairs | control median bps | step 1 median bps | step 1 / control |
|---|---|---|---|---|
| wgn20 | 5 | 1866 | 1475 | 0.79 |
| mpg10 | 5 | 1212 | 587 | 0.48 |
| wgnm2 | 5 | 155 | 34 | 0.22 |
| wgn10 | 5 | 1214 | 723 | 0.60 |
| mpg15 | 4 | 1726 | 756 | 0.44 |
| mpg5 | 6 | 613 | 346 | 0.56 |
| mpm15 | 6 | 1728 | 877 | 0.51 |
| mpm10 | 6 | 1211 | 617 | 0.51 |
| mpp15 | 6 | 1868 | 927 | 0.50 |
| mpp10 | 6 | 1065 | 634 | 0.59 |
| wgn0 | 5 | 243 | 89 | 0.37 |

**F2 fires** on every cell (bar 0.95) and on the geomean (0.484, bar 0.97). The formal six-seed verdict was not run;
no cell could reach its bar on the seeds left. F3 and F4 (the fading cells and the blackout) were not run.

**Where it comes from, traced:**
- **The design copied Mercury's distrust of its own channel model.** Each rung earns its burst from one frame (1, 2, 4, 8:
  mpg10 seed 1 took five bursts and 18 key-downs where the control flew one 5-frame burst and 8), the start keeps a 5 dB
  margin over floors that are already FER 0.10 crossings (deep cells open on the floor rung), and an unmeasured rung is
  taken on its prior alone (rung 2 lost half its frames). Mercury has no measured model, so its rules make every rung
  prove itself; Fractor's FER surfaces, which v8's selector trusted, were kept only as a tiebreak.
- **Wiring defects of step 1, smaller and at depth:** the short-frame arming (fixed, `a76147a`), the control tier from the
  command (changed to the report, owner), and a compact-frame report the sender records but never sends (found by the
  suite's port: the -17 dB robust session loses 2 rounds to a tier mismatch; open).
- **Sound and kept:** the receiver's command on the wire, the delivery ledger and its dead-rung rules, one owner a quantity.

## Revision 2's falsifier 3, the sim checks: two of three fired (2026-11-26 21:13, `sim`)

Revision 2 (PRD §6, owner GO) built on `build/v9-step1` with the compact-frame report fix:

| check | bar | result | verdict |
|---|---|---|---|
| wall-clock field config span | ≤ 28.0 s (1.05 × `main`'s 26.7) | 26.7 s (rung 12, as `main`) | holds |
| robust-only -17 dB session | ≤ 428.0 s (1.05 × 407.7) | 435.7 s (1.069×) | **fired** |
| protosim `fade+6-to--13@10s`, bytes moved in the fade | ≥ 100 B on 8/8 seeds | 5-15 B, 0/8 | **fired** |

- **The -17 dB session:** every key-down as `main`'s but the last ACK, on rung 6 (+28 s, rung 6's frame less rung 5's):
  the cell sits on H-ctl's -17 dB tier boundary and the honest report reads -17.2, where `main`'s OLLA offset held it
  just above. It stands as fired; the owner kept the tiers exact.
- **The fade:** revision 2's item 3 tried an unmeasured rung only where the surface predicted delivery of at least
  0.90, so rung 14 (1.4 dB above its floor at -13 dB) was never tried although its expected goodput beats rung 5's.
  Owner: item 3 becomes the expected-value probe proper (an unmeasured rung whose surface goodput beats the measured
  best is commanded, a full turn if confident, one frame if not); the three checks re-run at the same bars.
