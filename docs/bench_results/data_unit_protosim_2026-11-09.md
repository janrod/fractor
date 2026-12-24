# The byte data unit on protosim: deep fades 1.17–1.87×, and both falsifiers fire as written (2026-11-09)

Dated record; not edited after the fact. Evidence class `sim` (protosim, 16 seeds, `--ack-model detected`, the 13 cells
of the turn-slots Step 1b runs), the turn fuzzer (`scripts/run_turn_fuzz.py`) and a protosim message-size sweep. The
PRD's §6.4 falsifiers were written before any run ([PRD](../reference/prd_data_unit_2026-10-11.md) §6). Arms: `off`
(the shipped build), `bytes` (`FRACTOR_DATA_UNIT=bytes`), `bytes_derived` (and `FRACTOR_TURN_GEOMETRY=derived`). Tree
`8db99e9` plus the change; rows in `results/data_unit_protosim/`.

## Known-good

* The traced seed (`static-15-robust`, seed 1, derived geometry) delivers its 60 B by 157 s; before, 0 B in 1055 s.
* The fuzzer's new `recut_churn` scenario (a re-cut to 972 / 1458 / 3888 / 96 bits every initiator turn): 868 re-cuts
  in 60 seeds, 830 with data in flight, offsets to byte 2986, 60 of 60 delivered whole. Every scenario at 100 seeds has
  the same violations on both builds, all of them the retry-exhaustion prefixes `heavy_loss` / `torture` / `adaptive`
  exist to expose; no corruption anywhere.

## One defect found on the way and fixed

The first build re-cut with a detected ACK's provisional suppression live, and `_recut_queue` released it, so the
sender resent delivered data on the next rung (static +4, 20 kB: 28.9 DATA frames a session against the shipped 16.4;
0.77×). Suppression, SACK holds and the in-flight span now cross a re-cut as byte spans, and the detected ACK's
pointer is the in-flight end byte. After: 16.5 frames, 0.999×. Its rows are kept in `first_build/`.

## Result

| cell | off bps | bytes | ratio | bytes + derived | ratio | bar (F2) |
|---|---|---|---|---|---|---|
| static +12, 3 kB | 2483 | 2110 | **0.850** | 2110 | **0.850** | 0.98 |
| static +12, 20 % loss | 1717 | 1432 | **0.834** | 1432 | **0.834** | 0.98 |
| static +4 | 1406 | 1262 | **0.897** | 1262 | **0.897** | 0.98 |
| drift +10 at −6 dB/h | 1565 | 1461 | **0.933** | 1461 | **0.933** | 0.98 |
| h6 static 0 | 272 | 272 | 1.000 | 272 | 1.000 | 0.98 |
| fade to 0 | 226 | 288 | 1.272 | 261 | 1.155 | 0.98 |
| fade to −6 | 226 | 240 | 1.063 | 251 | 1.111 | 0.98 |
| fade to −13 | 173 | 202 | 1.166 | 214 | 1.232 | 1.10 |
| fade to −18, 10 s | 147 | 177 | 1.204 | 184 | 1.249 | 1.10 |
| fade to −18, 300 s | 207 | 388 | 1.874 | 388 | 1.873 | 1.10 |
| fade to −18, 600 s | 147 | 177 | 1.204 | 184 | 1.249 | 1.10 |
| fade to −18, 1200 s | 0 (0/16 done) | 18.4 (3/16) | — | 0 (0/16) | — | 1.10 |
| static −15 (robust) | 3.08 | 2.58 | **0.838** | 3.01 | **0.976** | 1.10 |

No invariant broke in any arm; every cell completed as many sessions as `off` or more.

**F1 fires** (the unit alone, bar 0.98 everywhere) on five cells, **F2 fires** (with the derived geometry) on the same
five. Two mechanisms, separated by follow-up runs:

1. **The coherent cells are one message on a frame boundary.** All four run the same 3 kB message, which compresses to
   950 B: two of rung 12/13's 475 B frames, three of the byte unit's 473 B. A size sweep (static +12 and +4, 1–20 kB,
   16 seeds) puts the unit's coherent cost at 0.989–1.000× everywhere but 3 kB (0.850× / 0.885×), within the 16 header
   bits' 0.4–1.6 %. Rows: `size_sweep/`.
2. **static −15 is the selector's known weakness, exposed.** The byte unit cuts the first burst for the rung the
   selector chose (rung 5, 5 B a frame). The shipped build cannot: its chunk is cut at 972, so `transmit_rung` retargets
   it to the last commanded rung carrying 972, rung 14, below its floor, where it delivers often enough to win (the
   W-slot record's "price under-values a rung near its floor"). With the shipped retarget kept (a scratch patch), the
   unit gives 2.95 against 3.08 bps (0.958×), 16 of 16 complete. Row: `bytes_keep_retarget_static-15.json`.

What holds: the byte unit alone gains 1.17–1.87× on every fade cell at −13 dB and below, completes 3 of 16 sessions
in the 1200 s fade where the shipped build completes none, and does so on today's ladder. The derived geometry on top
adds little (1.23–1.25× against 1.17–1.20× on the −13 / −18 cells) and loses the 1200 s cell's three completions.

## Open, for the owner

1. **The verdict.** Both falsifiers fire as written. Read with their mechanisms, the unit's own cost is the header
   (≤ 1.6 %, one 3 kB boundary case at 0.85×) and its gain is the deep fades. The static −15 loss belongs to the
   selector's pricing near a floor, which the shipped build hides by retargeting.
2. **The derived geometry is not what the unit pays for.** Its increment over the unit alone is ≤ 0.07× on the deep
   cells, and it has a teardown blind spot: rung 5's DATA block (565) is no longer its lean control block (96), so a
   DISCONNECT keyed where the peer expects data is never decoded (the traced seed: 11 DISCONNECTs, no ACK).
3. **Not reachable today:** stack-sim (three machines) and the bench; protosim prices data FER by rung, not k.
