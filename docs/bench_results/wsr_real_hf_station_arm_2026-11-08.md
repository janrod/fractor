# The 2026-11-06 receive speedups on real HF, re-checked on the station's own receiver (2026-11-08)

Dated record; not edited after the fact. Evidence class `real-HF` (the whole KiwiSDR coherent corpus re-decoded on
the laptop). It corrects [`wsr_real_hf_check_2026-11-06.md`](wsr_real_hf_check_2026-11-06.md), whose "station's
receiver" arm was `t2_12_current` (T/2, 12 taps): the station has run T/2 at the rung's shipped taps since the
2026-09-27 owner gate ([`redecode_coherent_2026-11-08.md`](redecode_coherent_2026-11-08.md)), the arm `t2_current`.

**Method.** `scripts/redecode_coherent_captures.py`, arms `shipped,current,t2_current`, every session under
`results/active_sounding/` (393 receiver captures with coherent blocks, 2058 attempted blocks, 4303 frames), on two
trees that differ only in the receiver: base `88e0211` (before the speedups) with today's decoding tools copied in
(the payload-seed fix, the four-window union, the crediting rule), and head `841c9da`. 5 workers each, about 2 h 0 min
(head) and 2 h 28 min (base).

| arm | base frames | head frames | head only | base only | exact sign test |
|---|---|---|---|---|---|
| `current` (the bare rung; the scorecard's receiver) | 390 | 390 | 1 | 1 | p = 1.0 |
| **`t2_current` (the station's receiver)** | **417** | **415** | **1** | **3** | **p = 0.63** |

The four station-arm flips are marginal frames: three rung-10 frames of the 2026-10-09/10 40 m mornings (two lost,
one gained) and one rung-2 frame of the 2026-11-07 20 m night (lost, New Zealand, S2).

**What the claim now reads.** On the station's own receiver the speedups change 4 of 4303 real-HF frame outcomes,
net −2, not significant; on the bare rung 2 of 4303, net 0. The 2026-11-06 wording "net 0 on the station's receiver"
held for the 12-tap arm only.

**The gate on both trees.** 2042/2058 (base) and 2044/2058 (head) blocks agree with `decodes.json`. The disagreements
are the same on both trees, so they are not from the speedups: rung-10 frames of the 2026-10-09/10 sessions that the
bare receiver of either tree decodes and the decode files, written by the receiver of 2026-10-12, do not record (14 at
head), plus one 40-repeat Chase-session rung-3 frame. Those decode files are stale against today's receiver;
re-scoring the corpus would add these frames to the scorecard.
