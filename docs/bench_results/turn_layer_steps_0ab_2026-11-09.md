# Turn layer steps 0a and 0b: rung 8's trains and rung 4's block pass; rungs 7 / 9's trains and rung 5's block fire (2026-11-09)

Dated record; not edited after the fact. Evidence class `passband-sim`, plus `sim` arithmetic. The falsifiers F1, F2 and
F14 were written before the runs ([PRD](../reference/prd_turn_layer_2026-11-09.md) §6; the review's wording). Owner GO
2026-11-09; the overnight reading of the plan's checkpoint (DECISIONS): what passes as written proceeds, what fires
stops its path. Rows: `results/turn_layer_0ab_2026-11-09/`.

## Step 0a: the train receiver, F1

Built (`modem/split_baud.py` `transmit_train` / `train_soft` / `track_offset` / `retime_train_soft`;
`arq/phy.py` `RungLink.robust_trains`, `_receive_robust_train`). Block 1 decodes exactly as a lone frame; block j is
chained one payload period after block j − 1 and tracked within the clocks' drift bound (150 ppm over one period,
a few samples); a failed CRC is re-timed with the window widened by half a symbol, then the decision-directed retry.
Known-good: clean trains decode 10/10 (rung 8), 5/5 (rung 9), 3/3 (rung 7) at 0, ±100 and ±200 ppm.

The first build anchored the chain only on a failed block. A block decodes up to 0.43 of a symbol late, so the chain
never re-anchored: at +100 ppm rung 8's fifth block was 10.5 samples late of a 20-sample symbol, the timing metric (it
repeats every symbol) found the alias at −9, and 4 of 10 blocks decoded on a clean channel. Tracking every block within
the physical drift bound fixed it (`test_tracking_is_what_holds_the_train_at_100_ppm`).

F1 as written (`scripts/run_turn_train_f1.py`): rungs 7 / 8 / 9 at N = 1 and their 60 s N_max (3 / 10 / 5),
`ccir_moderate` and `ccir_good`, the floor and a dB below, seven receiver-clock arms (common, ±50 and ±100 ppm, CFO
ramps ±1 Hz/min), 1024 paired seeds, the station receiver. Rung 14's N_max at 60 s is 1, so its claim is vacuous.

| rung | cells | result |
|---|---|---|
| 8 | 28 | **holds on every cell**, every clock arm and both ramps |
| 9 | 28 | fires on 3, all on `good` a dB below the floor: the ±1 Hz/min ramps and +50 ppm, last block worse than first (p 0.004–0.033) |
| 7 | 28 | fires on 5, all a dB below the floor: the ramps on `good` and `moderate`, +100 ppm on `moderate` (last 0.091 against first 0.059) |

Six of the eight are the CFO-ramp arms: the build re-estimates no CFO per block, which the PRD's §3.3 named and this
build left out. Diagnosed on rung 7 at `moderate` −1 dB, common clock, 300 paired trains: the tracker is not the
cause (off, the later blocks are as bad), nor the retry window (the shipped one, the same), nor the channel model (a
lone frame 40 s into the record decodes as at its start, 0.040 against 0.045); with every retry off the first pass is
equal on every block (0.38 / 0.32 / 0.37), and the loss is the decision-directed retry's rescue on later blocks.
Block 1 also decodes better than a lone frame (0.027 against 0.045): part of "last against first" is the first block's
advantage. Mechanism not settled.

**Decision, by the PRD's own rule ("chaining revised or N_max shortened for that rung"):** rung 8 flies trains; rungs
7 and 9 key one block until the chaining re-estimates the CFO per block and they pass their own F1 rerun
(`arq.turn_layer.TRAIN_N_LIMIT`).

**Found on the way: today's lone rung-8 frame is fragile to a fast receive clock.** On `moderate` at the floor its
FER is 0.084 at +100 ppm against 0.008 on a common clock (0.127 against 0.013 a dB below; `good` 0.17–0.27 against
0.05–0.08); −100 ppm is unaffected. Over the 8.06 s preamble the payload start slips 0.8 ms late, 16% of a 5 ms
symbol, and the shipped timing retry looks 5 ms early but only 2 samples late. The train's tracked blocks after the
first do not suffer it. A defect of the shipped receiver on real sound cards, not of the turn layer; BACKLOG.

## Step 0b: the new blocks, F2

`scripts/run_turn_blocks_f2.py`: rungs 4 / 5 at 448 / 560 bits (the v7 header, 104 bits) paired with today's 96-bit
frame on the same channel seed, floor + 2 … − 3.5 dB (extended where a crossing lay outside), 256 paired seeds, the
station receiver. A crossing beyond the grid is a bound, not a value.

| channel | rung 4, 448 bits: crossing against today's | rung 5, 560 bits |
|---|---|---|
| `moderate` | −13.69 against −11.88 dB: 1.8 dB deeper | −18.37 against −18.21: 0.16 dB deeper |
| `good` | −10.93 against above −9.9: at least 1.0 dB deeper | below −15.6 against −14.57: at least 1.0 deeper |
| `poor` | −14.85 against −12.73: 2.1 dB deeper | −18.64 against −18.69: 0.05 shallower |
| `flutter` | −13.27 against −13.44: 0.17 shallower | **never crosses (FER 0.15 at floor + 10 dB) against −12.22: fires** |
| `static` | −17.08 against above −15.9: at least 1.2 dB deeper | −20.49 against −20.70: 0.21 shallower |

**Rung 4's 448-bit block holds on every channel; rung 5's 560-bit block fires on `flutter`**: 59.5 s of 8 Bd FSK on a
10 Hz fade. Rung 5 keeps today's 96-bit frame. Rung 4's rows are generated into `arq/fer_surface_turn_layer.py`
(`scripts/emit_turn_layer_rows.py`) for the selector and protosim.

## F14: one block decodes inside the turnaround

`scripts/run_turn_decode_cost_f14.py`, the quiet laptop (M2 Max), threads pinned, `time.process_time`, 64 frames a
cell, `ccir_moderate`, floor and a dB below. p90 per block decode: rung 4 at 448 bits 0.086 s, rung 5 at 560 0.230 s,
rung 6 0.200 s, rung 7 0.176 s, rung 8 0.104 s, rung 9 0.118 s, rung 14 0.216 s. The worst × 4 (the Pi) is 0.92 s,
so rule 2 needs T ≥ 1.22 s on a Pi, inside the wire's 2.55 s: **F14 holds** (`sim` timing ratio, laptop).

## What proceeds

Step 4a on the passing scope: rung 4 on its 448-bit block, rung 8's trains (10 blocks at 60 s, 4 under a host), the
coherent rungs at the table's full turn (up to 31 frames in 15 s); rungs 5 / 6 / 7 / 9 / 14 keep today's single frame.
