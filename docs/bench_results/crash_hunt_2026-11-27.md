# Crash hunt on `main` (2026-11-27 night)

Dated record; not edited after the fact. Defect discovery, not a falsifier: the owner's rule is that no known defect
ships in the alpha, and one stack-sim run of the night had found a station crash on `main`
([step 2's record](v9_r3_step2_2026-11-26.md)). What every run is checked for: a traceback in either station's
output, a run not delivered bit-exact, late blocks.

## The crash found first, fixed and merged

`main` at `4cce2ac5`, the −13 dB fade on `moderate` (`--snr 0:6,60:6,62:-13,662:-13,664:6`, 20 kB), seed 2, real time
on the bench-b: the initiator's station died at ~826 s in `DackPhy.detect`, `scipy.signal.hilbert` on zero samples
(a span `pre_receive` trimmed to nothing, all the peer's CW ID). Fixed (no audio holds no code, three regression tests)
and merged as `83f697cb` (blast radius 3031 passed, the Mac mini; the cell re-run on the fix delivered 20 kB
bit-exact, 992.2 s, `stack-sim`).

## Lockstep on `main` with the fix (`b6aa0c8d`), seeds 4-8 (2026-11-27 01:18-01:54)

The Mac mini, lockstep stack-sim: the eleven phase C cells (3000 B) and seven fading-campaign cells (good +12,
moderate +6 / 0 / −6, poor −10, flutter +6, the −13 dB fade) at seeds 4-8, 90 runs. **89 delivered bit-exact, no
traceback, no late block** (`~/fractor-bench-data/hunt_mini/` on the Mac mini).

**The one that did not: moderate 0 dB@4k, 10 kB, seed 7**, undelivered at ~1040 s with data still flowing (B decoded
A's DATA on nearly every turn to 869 s). Both stations stopped at **40 key-downs**, the station's default
`--max-keydowns` (`scripts/stations/station_v0_03.py`). This seed fell to rung 9's one-block turns (BACKLOG 2k), so
10 kB needed more than 40. The cap was recorded on 2026-11-09 (`stacksim_reply_probes_2026-11-09.md`: no deep 10 kB
session could finish; the TNC already runs unbounded since a live Pat exchange hit it) but never entered the backlog.
A known defect by the owner's rule: a message session making progress ends undelivered on a key-down count. Changing
the default is the owner's call (BACKLOG 4h).

The bench-b's real-time hunt on the same tree (the −13 dB fade seeds 3-4, moderate −6 and poor −10 seed 3) is
recorded below when it ends.

## Past the cap, with a carrier offset (2026-11-27 01:57-02:15)

The same tree, lockstep on the Mac mini, the stations run with `--max-keydowns 1000` and a 12 Hz carrier offset
(`--drift-cfo-hz 12`, exercising the detected ACK's de-rotation): moderate 0 dB 20 kB, moderate −6 dB 10 kB, poor
−10 dB 10 kB and the −13 dB fade 20 kB, seeds 1-3. **All 12 delivered bit-exact, no traceback, both stations exit 0.**
The deep 10 kB sessions took 1572-1833 s (47-56 bps), the 20 kB ones 902-1294 s, except moderate 0 dB seed 3 at
2396 s (70 bps against 181-201 on the other seeds; not traced, the shape of 2k's one-block turns). With the key-down
cap lifted, the session's own clocks ended nothing early: the evidence BACKLOG 4h's recommendation rests on.

## Real time on the bench-b, the same tree (2026-11-27 01:18-02:30)

The −13 dB fade on `moderate` (20 kB) seeds 3 and 4: delivered bit-exact (1102.1 s, 150.6 bps; 929.9 s, 178.9 bps).
Poor −10 dB (3000 B) seed 3: delivered (636.1 s, 49.5 bps). Moderate −6 dB (5000 B) seed 3: **undelivered, both stations
stopped at 40 key-downs** (BACKLOG 4h again; one late block, so the scorer voids it as a goodput reading). No
traceback in any of the four.

## The long-lived station and the TNC (2026-11-27 02:30-02:48)

Real time on the bench-b, the same tree. `serve_run.py`: one `--serve` responder answering 8 initiators in turn on
`moderate` +4.75 dB@4k with 3000 B: **8 of 8 delivered bit-exact**, one `rigctld` start, the bring-up kept across all 8,
9 PTT-release verdicts, no medium late block. `tnc_dial.py`: 3 dials of 3000 B at +4.75 dB@4k: **3 of 3 bit-exact**,
dial to connected 15.8 s cold, then 5.6 and 5.7 s. No traceback.

**The night's tally on `main` with the fix:** 118 sessions (90 + 12 lockstep, 4 + 8 + 3 + 1 real time); every one delivered bit-exact except two, both the 40
key-down cap (BACKLOG 4h); no station crash after `83f697cb`.

## Asymmetric paths and drift, past the cap (2026-11-27 02:50-02:59)

Lockstep on the Mac mini, `--max-keydowns 1000`, `moderate`, seeds 1-3: a −13 dB fade on the ACK path only (20 kB),
on the data path only (20 kB), a weak return (+6 dB out, −6 dB back, 10 kB), and carrier drift (A at +20 Hz, B at −20
Hz, 0.05 Hz/s while keyed, 20 kB at +6 dB). **All 12 delivered bit-exact, no traceback, both stations exit 0**
(ACK-path fade 760.6-829.4 s; data-path fade 861.4-930.5 s; weak return 230.5-276.0 s). The drift runs read exactly
the goodput of the same seeds without drift, which looked like an option not applied; checked: the stations measured
carrier offsets of ±20 Hz against ±0.3 without, so the receiver removes the offset and decides identically.
- **Real time on the bench-b, seed 1 (02:50-03:09):** the ACK-path fade 20 kB delivered bit-exact (791.4 s; 8 late
  blocks, so void as a goodput reading), the weak return 10 kB bit-exact (274.6 s). No traceback.

**The tally at 03:09:** 132 sessions on `main` with the fix (114 lockstep, 18 real time), all delivered bit-exact
but the two the 40 key-down cap ended (BACKLOG 4h); no station crash after `83f697cb`.

## Phase C in real time, seed 4 (2026-11-27 03:10-03:30)

The bench-b, the eleven cells, 3000 B: **all 11 delivered bit-exact, no late block, no traceback.** One reading to
note, not traced: `wgnm2` at 76.1 bps against lockstep's 193.1 on the same seed (real time's one draw spreads that
wide on this cell; step (b)'s record saw 0.54x there).

**The hunt's tally (03:30):** 143 sessions on `main` with the fix (114 lockstep, 29 real time), all delivered
bit-exact but the two the 40 key-down cap ended (BACKLOG 4h). No station crash after `83f697cb`.

## BACKLOG 4h, the fix registered before its code (2026-11-27 04:41)

**The change** (owner 2026-11-27, DECISIONS): the station's message session is bounded by its own clocks (the
time-bounded hold, no progress for 900 s), as protosim's and the TNC's already are (`10**6`, `10**9`); `--max-keydowns`
stays as an explicit cap and defaults to none.

**Falsifiers:**
1. **The two sessions the cap ended now deliver:** lockstep moderate 0 dB@4k, 10 kB, seed 7, bit-exact (deterministic,
   so this re-runs the exact session); real-time moderate −6 dB, 5 kB, seed 3, delivered (one draw).
2. **Nothing else moves:** lockstep phase C seeds 1-3 against `main`, 33 of 33 identical (3000 B sessions never reach
   40 key-downs).
3. **A session still ends:** the station's vanished-peer case ends on its clocks (protosim's `vanish@10s` and
   `fade+6-to--13@10s-vanish@300s` end cleanly as they do today; the station test suite's give-up tests green).
4. **The blast radius** on the exact merge tree, green.

The root cause of the long sessions (2k's one-block robust turns) is not this change; it stays the train price's.

## The fix as built: falsifier 2 fired, a defect in the fix (2026-11-27 06:20-06:43)

`f0165d47` against `main` (`534557428f`), lockstep phase C on the bench-b: `main` 12 of 12 delivered bit-exact; the
fix 9 of 9 finished cells undelivered, 0 key-downs each, every one capped at 1840 s. Falsifier 2 **fired**. F1's
lockstep session on the Mac mini stalled the same way (0 key-downs in 2400 s), and the blast radius hung at 96% with
its eight workers idle for over an hour, so both are void.

- **The trace** (`sim`, a thread dump of both stations, reproduced on the laptop): the initiator waited in its PTT
  charge on the virtual clock, the responder in `record` for audio that never came. The fix's local was named `cap`,
  which already names the capture device (`cap, cap_fs = st.cap, st.cap_fs`, 23 lines above). With no explicit
  `--max-keydowns` the station recorded from `None` and waited forever.
- **The fix:** the local renamed `keydown_cap` (`df1cb64b`); one lockstep cell (WGN 20, 3000 B, seed 1) delivers
  bit-exact in 8 key-downs.
- **The re-run:** all four falsifiers as registered, on the exact merge tree `e15b8732` (`main` `0c55c17b` + the fix):
  F2 and F1's real-time session then F3's protosim cells on the bench-b, F1's lockstep session then the blast radius
  on the Mac mini. Recorded below when they end.

## The re-run moves to the laptop (2026-11-27 18:18, before any result)

The home machines went off the network before their chains were read, and the owner asked to run the falsifiers on
the laptop. The bars are as registered; the tree is `e15b8732` (no code differs from `main` `d0c4d594`).
- **F2:** `lockstep_diff.py 0c55c17b e15b8732`, phase C seeds 1-3, three at once, after one decider's falsifier 4.
- **F1:** the lockstep session (moderate 0 dB@4k, 10 kB, seed 7), cap 3600 s of wall time. The real-time session waits
  for an idle laptop, where one draw is not voided by its own load.
- **F3:** `run_time_bounded_hold.py --family vanish --arms hold --holds 900 --seeds 2`. The fix touches only the
  station script, which protosim does not import, so this clause holds by construction. It runs as registered anyway.
  The station's give-up tests run in the blast radius, after the laptop is idle.

The bench-b's and the Mac mini's chains, when read, are a second reading, not a replacement for this one.

**Falsifier 2 on the laptop (2026-11-27 18:50, then 18:58):** every rung, count and control key-down identical on 33 of
33, every run bit-exact, geomean 1.0000; by `lockstep_diff`'s letter 20 of 33 identical, 13 shifted 0.02-0.08 s.
`main` against itself shifted the same way, a lockstep harness defect, fixed and re-run
([step 1 record](v9_r3_step1_2026-11-26.md), 18:58). F1's lockstep session delivered bit-exact (10000 B at 1049 s,
A's 50 key-downs). F3's protosim cells equal `main`'s row for row.

## 4h on the home machines, on the fixed lockstep harness (2026-11-28 00:15)

The lockstep harness's two defects were fixed and merged (`1b2bf55e`, [step 1 record](v9_r3_step1_2026-11-26.md)
22:24-23:05); `main` against itself reads 33 of 33 identical on the laptop and the Mac mini. On that harness:
- **F2 holds:** `lockstep_diff.py 0c55c17b e15b8732`, the Mac mini, three at once, 22:47-22:58: **33 of 33 identical**,
  live samples included (`f1127/kcap_f2/`).
- **F1, the real-time session (moderate −6 dB@4k, 5 kB, seed 3), holds:** delivered bit-exact in 1591.7 s,
  **66 key-downs** (the old default stopped at 40), 0 late blocks, valid (the bench-b, 23:47-00:14). One collision,
  4.48 s at 240 s. A first draw on the Mac mini (22:58-23:30) also delivered (92 key-downs) but is void: 15 late blocks,
  with the machine's photo analysis at 95% of a core. It is not counted.
- **F4:** green on the combined tree (`main` + 4h + 4i + one decider, 4686 passed, the laptop). 4h's own exact tree
  (`main` + 4h) runs now.

F1's lockstep session and F3 were read at 18:50 and stand.

**4h's own exact tree** (`merge/4h-1128`: `main` `b3bc559f` + 4h, the laptop, 00:16): blast radius **green**, 1560 passed,
2 skipped, 8 xfailed. All four falsifiers hold; the merge (a default) is the owner's.
