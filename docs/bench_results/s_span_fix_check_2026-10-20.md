# S-span fix on the radios: the deep-turn flags deliver 1500 B at depth in 21.8 min (2026-10-20)

Dated record; not edited after the fact. Evidence class `RF-bench`. Follows
[`s_span_capture_2026-10-20.md`](s_span_capture_2026-10-20.md) and the depth pair
([`depth_pair_2026-10-20.md`](depth_pair_2026-10-20.md)). The fix (4e96dc1, a defect fix): `DackPhy.detect` runs once per
window's audio instead of once per `receive` call; on the captured window five calls went from 30.4 to 12.5 s of CPU
(`sim`, M2 Max).

**Session 181** repeated sessions 179 and 180, which both crashed: IC-7300 on the Mac Mini → FTX-1F,
`--expected-end-decode --reply-sized-search` on both ends, 1500 B, the same operating point (forward about −15 dB@4k
coherent, reverse about +2 dB robust), main at 4e96dc1 on both stations. Logs `~/fractor-bench-data/2026-10-20_bench/s181`.

| session | build | arm | ended | delivered |
|---|---|---|---|---|
| 178 | c679cdb / a394c01 | shipped | 45-minute cap | not shown (≤ 16 DATA frames decoded) |
| 179 | same | flags | crash at 25.4 min (S-span) | not shown (≤ 9 frames) |
| 180 | 10d5c4a (instrument only) | flags | crash at 15.9 min (S-span, captured) | not shown |
| **181** | **4e96dc1 (the fix)** | **flags** | **done at 21.8 min, both ends** | **1500 / 1500 B bit-exact**, 19 initiator key-downs, 3 retransmits |

**By the depth pair's rule** (as amended before 179 ran): with the fix, the flags arm passes the no-harm leg — it
completes. Against the shipped session at the same point it delivered in less than half the time shipped had already
spent without finishing. One session per arm, so an observation, not a statistic.

**What it does not show.** The IC-7300's post-resolution decode time per window was no lower than in 179 / 180
(181: max 23.8 s, median 7.9 s); that figure is the decode after a window closes, not the in-loop stall that
overflowed the arena, so it does not measure the fix. One clean session shows the crash did not recur, not that its
risk is gone: the robust decoders still cost about 1.9 s per call, a Pi-class station several times that, and an
overflow still raises by design (whether to resolve instead is the owner's).
