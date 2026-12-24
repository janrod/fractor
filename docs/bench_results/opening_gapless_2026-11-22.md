# 2q: the window after a deferred reply opens where the last stopped — falsifiers 1 and 2 (2026-11-22)

Dated record; not edited after the fact. The change, its falsifiers and its gate are in the
[PRD](../reference/prd_opening_gapless_2026-11-22.md) (approved as written, owner GO 2026-11-22; falsifiers written
before the build). Branch `fix/2q-deferred-lookback`: `8bd6dd7` as built, `30d13d3` after a defect found on the bench
(below). Drivers, logs, scorers and dumps: `~/fractor-bench-data/2026-11-22_bench/` (`f2q/campaign_f1*.zsh`,
`f2q/f1_score.py`, `f2_run.zsh`, `f2b_run.zsh`, `f2q/f2_score.py`, `f2_score.txt`).

## Falsifier 1, `stack-sim`: fired as written, on a path the change never ran

Arms M (main `21046cd`) and Q (the branch at `30d13d3`), 10 kB, one local lane, the PRD's cells in dB@3k.

| cell | seed | M bps | Q bps | Q/M | deferred lookbacks in Q |
|---|---|---|---|---|---|
| WGN 20 | 1 | 3112.1 | 3125.5 | 1.004 | 0 |
| WGN 20 | 2 | 3137.0 | 3135.5 | 1.000 | 0 |
| MPG 10 | 1 | 1757.2 | 1967.6 | 1.120 | 0 |
| MPG 10 | 2 | 1792.9 | 1784.7 | 0.995 | 0 |
| WGN −2 | 1 | 227.9 | 215.1 | **0.944** | 0 |
| WGN −2 | 2 | 225.7 | 214.2 | **0.949** | 0 |

All twelve cells delivered bit-exact, and no window decoded its own station's key-down. The bar is 0.95× of main, so
falsifier 1 fires on both WGN −2 cells. No Q session deferred a reply, so the new path never ran. With no deferral
the branch differs from main by one logged field.

Reported, not scored: main against itself on the same cells read 0.875× (199.4 against 227.9 bps, seed 1) and 0.918×
(207.3 against 225.7, seed 2). The first Q cells, on `8bd6dd7`, read 0.870× and 0.998× at WGN −2 (moved to
`results/stacksim/f2q_2026-11-22/void_8bd6dd7/` with two that aborted at start-up: the worktree had no `.env`, so the
antenna interlock refused to key). This cell's spread from run to run is wider than the bar's 5%.

## Falsifier 2, `RF-bench`: no verdict, one late opening caught and one missed

50.535 MHz PKTUSB into the dummy loads, IC-7300 at 35 W (Mac mini), FTX-1F at 5 W (bench-b, on battery), 20 kB
text, shipped defaults (the power Doppler estimator included), alternating from FTX → IC. Two-way tone check first,
both directions heard. PTT read back 0 at both ends after every session; the rigs were then parked at 28.580 MHz and
powered off over CAT.

- **s241–s243 flew on `8bd6dd7` and are not counted.** In s242 the deferred lookback reached back 4.0 s of a 12.2 s
  gap and missed the rung-7 retry. The window resolves on the burst it decodes but keeps capturing while it decodes,
  so the build measured from the capture stop. The audio between the burst's end and that stop was recorded and never
  searched. `30d13d3` reaches back to the decoded burst's end, with a test that reproduces it (11.0 against 11.7 s on
  the old code). All three sessions delivered bit-exact.
- **s244–s251 on `30d13d3`**, eight of the ten, all bit-exact with 0 retransmits. The run stopped before s252 when
  the FTX-1F's battery read 10.98 V (the driver's floor was 11.0 V, read between sessions only).

| session | opening | rung-7 retry decoded | lookback | opening time |
|---|---|---|---|---|
| s244 | early | yes | 7.9 s | 26.7 s |
| s245 | early | no (the responder answered it; the initiator missed the CONNECT_ACK) | 6.0 s | 98.1 s |
| s246 | **late** by 6.05 s | **yes** | 15.9 s | 26.7 s |
| s247 | early | yes | 4.4 s | 26.4 s |
| s248 | early | yes | 2.3 s | 24.0 s |
| s249 | early | yes | 3.6 s | 26.3 s |
| s250 | **late** by 6.82 s | **no** | 14.2 s | 99.0 s |
| s251 | early | yes | 8.3 s | 26.2 s |

"Late" means the responder resolved the first CONNECT after the initiator keyed the rung-7 retry (both wall clocks;
the offset between the machines is not measured). (a) needs at least 4 late openings for a verdict and there were 2,
so it is reported and carries to the next flight. (b) and (c) hold: every session delivered, and no responder
key-down overlapped an initiator key-down during an opening.

The scorer was checked on 2026-11-21's sessions first. On the PRD's definition it gives 10 late openings, 0 of them
connected on the rung-7 retry, 7 of 7 early ones connected, and 2 sessions whose responder never decoded the first
CONNECT (s226, s230). That record's addendum counted s226 as late, so its "1 of 12" is 0 of 10 on this definition.
The same scorer finds a responder KEEPALIVE overlapping an initiator CONNECT by 2.3–2.5 s in 4 of last night's
openings (s227, s232, s236, s239), the recovery ceiling the PRD leaves out of scope.

## s250: the retry was in the window and was not decoded

The deferred window reached back 14.2 s. Its audio (dumped as a slow decode, `s250/resp/resp_slow_2.npy`) holds the
rung-7 retry at +20 dB above the floor from 7.5 to 14.0 s, wholly inside the lookback. The window let it pass and
resolved 22 s later on the rung-5 retry. In s246 the retry ended 0.5 s after the window opened; in s250 it ended
about 0.3 s before. Hypothesis, not established: the streaming receiver decodes on a carrier drop it sees live
(`_poll_for_burst_end`: a drop is the hint for a speculative decode), so a burst wholly in the seeded history
leaves nothing to trigger on. Both margins are inside the unmeasured clock offset. A replay of the dump through the
receiver on a fresh responder decoded nothing at either opening point, the 13.0 s control included, so that replay
is not an instrument and shows nothing either way.

## What it shows

The change caught a late opening's retry on the bench for the first time (s246), where 2026-11-21 caught none of 10.
It missed one (s250) with the retry wholly in its lookback, through a mechanism not yet traced. Falsifier 1 fired as
written on the cell where main misses the same bar against itself, and the change never ran there. Falsifier 2 has
no verdict. The branch is not merged; what comes next is the owner's.

## Addendum, 2026-11-22 afternoon: s250 replayed with a control that decodes

A replay through the station's own `RxTurn.receive_streaming` (`f2q/replay_s250.py`, `splice_s250.py`,
`exact_s250.py`), built with the bench's session id 250 (the morning's replay builder used the harnesses' 42). Window 1
is the idle window's recorded audio; the station's deferral runs; window 2 is the deferred window's recorded audio at a
chosen open point and lookback.

- Window 1 decodes the first CONNECT. The flown window (open 14.2 s, lookback 14.2 s) reproduces the bench's counters
  (4 crawl decodes, 0 hits, 33 refused) and resolves at 65.7 s on the rung-5 CONNECT, as on the bench.
- The control: the station's own rung-7 CONNECT spliced into the same window's noise (20 s) at the recorded retry's
  level decodes when the window opens 2 s before it, and when it lies wholly inside a 28 s lookback; the exact
  re-encode of the decoded CONNECT on rung 7, shifted by the measured 22.8 Hz, decodes too.
- The recorded rung-7 retry decodes from no open point, including 1.5 s before it starts with no lookback.

So the record's hypothesis (a burst wholly in the seeded history leaves nothing to trigger on) is falsified, and s250's
miss is not the lookback's: that one frame was not decodable where the station's own frame at its level was. Why is
not traced; the carrier offset does not separate it (retries at ±24.5 Hz decoded on 2026-11-21, s248's at 22.7 Hz today).
