# A6 Step 0: Chase combining in a live session buys almost nothing — A6 stops

**2026-10-06 · `passband-sim`** · `scripts/run_chase_live_ab.py` · raw: `results/chase_live_ab*.jsonl`

A6 (acknowledgement state out of the data codeword, frame v5;
[`prd_a6_ack_state_out_of_data_2026-10-06.md`](../reference/prd_a6_ack_state_out_of_data_2026-10-06.md))
is a wire change justified by Chase combining. Its kill line was written before any run: if
combining improves session progress on fewer than 3 seeds in 24, codeword identity is not what
holds sessions back, and A6 stops.

**Method.** Two complete stations (real `TurnSession` over real `AdaptiveLink`) on the wall-clock
simulator, streaming receive, rung 8 pinned so rate control cannot confound, 400 B random ASCII
(4 chunks), CFO 8 Hz. Arms differ only in `chase=`; same seed, payload and channel draws. Delivery
is all-or-nothing since the integrity gate, so progress is counted as chunks the receiver
committed in order. Sanity: every arm delivers 400/400 at +10 dB (AWGN) and +12 dB (`moderate`).

| channel | SNR@4k | chunks, Chase on / off | seeds on > off / off > on | full deliveries on / off | combines |
|---|---|---|---|---|---|
| AWGN | −5.0 | 3 / 0 | 1 / 0 | 0 / 0 | 99 |
| AWGN | −4.75 | 11 / 8 | 1 / 0 | 2 / 2 | 91 |
| `moderate` | +1.0 | 32 / 36 | 0 / 1 | 8 / 9 | 54 |
| `moderate` | +3.0 | 40 / 40 | 0 / 0 | 10 / 10 | 38 |

An earlier grid (AWGN −5 / −4.5 / −4, whole-message delivery only) showed no paired difference
anywhere; at −6 dB rung 8 rarely connected at all, so that point measured CONNECT, not Chase.

**Verdict.** 2 seeds improved in 48 across both channels, 1 the other way: below the kill line,
so **A6 stops before any wire change.** Combining happens (38–99 combines per 12 sessions) and
changes almost nothing, because at the knee most sessions stall before data flows — at the
connection and acknowledgement level, which data-frame identity cannot reach. This agrees with
D4 (repeats are already bit-identical in the total-loss regime) and H3b (partial-loss combining
adds no bytes).

**Limits.** `sim`-class channels, rung 8 only, 400 B, 12 seeds per point; coherent rungs 0–7 and
long transfers are untested. What would reopen A6: a live-session regime where data frames, not
control, are what fail — for example long transfers on a fast-fading path.

**Noticed, not explained:** on AWGN at −5 dB, Chase-on sessions end after ~205 virtual seconds and
Chase-off sessions run to the 900 s cap, with the same key-down count. Logged in BACKLOG.
