# Where a session's time goes: the airtime breakdown of the fast-fading Step 1 sessions (2026-12-09, `stack-sim`)

Dated record; not edited after the fact. An instrument toward the loss-aware cost model (owner 2026-12-09, "go for
it"; [PRD](../reference/prd_session_cost_model_2026-12-09.md)). No new session was run for the breakdown: it reads the
153 lockstep sessions of the fast-fading top rung's Step 1 ([record](fast_fading_top_2026-12-09.md)), `main`
`82f20fef` (D2 merged) and the arms A1 (16-QAM r2/3 on rung 12's frame) and A2 (r3/4) in slot 15, Mac mini, one station
`.env`. The tool is `scripts/stacksim/airtime_breakdown.py` (`research/fast-fading-top`). The section "T4 re-run" adds
one real-time session.

## The method, and its check

Every key-down on the medium is matched to the station event that keyed it: the station's `tx` events and its keyed
IDs, in order, each checked on duration (±0.6 s). A periodic ID is inside its `tx`'s `airtime_s`, a closing ID keys
alone. A receive window is placed on the medium clock through that station's own key-downs and matched to the
sender's key-down it overlaps most. Delivery time (0 to `delivery_s`, the medium clock) is then split into buckets:

| bucket | what it holds |
|---|---|
| setup | 0 to the first key-down carrying DATA (8.5 s on every grid cell at 60 kB) |
| data new | DATA airtime the receiver decoded, less the next row |
| data dup | airtime spent on bytes the receiver already held: payload flown (each frame its rung's compact chunk, `max_data_payload_bytes`) less payload lost less the stream, pro rata of the heard DATA airtime; includes the last frame's padding |
| data lost | DATA airtime the receiver did not decode |
| reply | the data receiver's key-downs (its command KEEPALIVE, ACK, detected ACK) |
| turn | silence up to 4 s between key-downs |
| silent | silence over 4 s; the part after a reply the sender did not hear is counted beside it |

On all 153 sessions the buckets sum to the delivery time within 0.005 s, once the one collision (A2 MPP 20 seed 1,
2.21 s) is counted once. Every session matched; none was skipped.

A correction made on the way. The first cut estimated duplicates from the station's `retransmits` counter less the
frames lost; it read 9.1% on `main`'s MPG cells. Counted in bytes it is 4.7%: after a re-cut the counter counts
every undelivered chunk (`arq/turn.py`, `_consume_ack`), including chunks the SACK then suppresses and never flies.
The counter is reported beside the buckets and not used. A re-cut attribution drawn from the counter was dropped
with it: in bytes the duplicates fit whole bursts re-sent after a lost answer (below).

## Where `main`'s time goes

Share of delivery time, summed over seeds 1–4 (MPG and MPP 5, 10, 15 and 20 dB@3k; WGN 5–30 seed 1):

| cells | delivery s | setup | data new | data dup | data lost | reply | turn | silent |
|---|---|---|---|---|---|---|---|---|
| WGN 5–30 | 719 | 6.6% | 77.8% | 0.5% | 0 | 9.1% | 6.0% | 0 |
| MPP 5–20 | 3537 | 4.6% | 75.3% | 1.5% | 1.9% | 9.0% | 4.7% | 2.7% |
| MPG 5–20 | 3285 | 5.1% | 63.6% | 4.7% | 5.6% | 10.9% | 4.5% | 5.3% |

A cycle (one DATA burst and its answer) runs a mean 13.4 s (WGN) to 16.2 s (MPG), of which the reply and the
turnarounds are 2.2–2.6 s. That floor is paid on every cell: 14–15% of a clean session's time. On MPG a further
15.6% goes three ways:

* **Lost frames (5.6%; 8.6% of frames).**
* **Silence (5.3%).** 3.1 points of it follow a reply the sender did not hear (9 replies): it waits out its window,
  13.7 s on average, then re-sends. The rest follows whole bursts the receiver did not hear.
* **Re-sent bytes the receiver held (4.7%, 28.6 kB).** 21.3 kB of it are heard frames in bursts whose answer was
  lost: the sender re-sends the whole burst. The last frame's padding is about 0.5% (WGN).

So one event, a lost answer, costs a mean 13.7 s of silence plus the whole burst again.

## Why the candidates gain so little: the lost answer gives the rung's gain back

Seconds against `main` in the same cells (A − `main`; negative is faster):

| cells | delivery | data new | data dup | data lost | silent (after a lost reply) | reply + turn |
|---|---|---|---|---|---|---|
| A2, MPP 5–20 | −51 | −163 | +50 | −6 | +58 (+44) | +7 |
| A2, MPP 20 | −36 | −143 | +30 | +20 | +62 (+15) | −3 |
| A2, MPG 5–20 | +254 | −49 | +118 | −6 | +160 (+160) | +31 |
| A2, MPG 20 | +190 | −48 | +111 | −10 | +117 (+117) | +19 |
| A1, MPP 5–20 | −107 | −139 | +30 | −24 | +28 (+44) | −9 |
| A1, MPG 5–20 | +317 | −28 | +61 | +23 | +208 (+181) | +49 |

On MPP 5–20, A2's rung saves 163 s of new-data airtime and the session keeps 51 s of it. At MPP 20 the other 47 s
of silence is the one unheard 9-frame burst traced in the Step 1 record. On MPG, A2's lost frames are no worse than
`main`'s; its deficit is the silence after lost replies (+160 s) and the bursts re-sent after them (+118 s;
72.9 of its 78.0 kB of duplicates sit in bursts whose answer was lost).

This revises the Step 1 record's trace of T2 ("priced on its good row the candidate flies near its floor in slow
fades"). The candidate does fly there, but its frames are not where the time goes. Its replies are. In the coherent
tier the receiver's command flies on the rung it is receiving, as one frame (`arq/link.py`, the mirror). In slot 15
that is one 16-QAM r3/4 frame. Replies heard by the sender, MPG 5–20, all seeds:

| reply on | `main` | A1 | A2 | key-down (median, all cells) |
|---|---|---|---|---|
| detected ACK | 56 of 56 | 59 of 59 | 57 of 57 | 0.76 s |
| rung 3 | 12 of 13 | 13 of 15 | 12 of 13 | 2.21 s |
| rung 12 | 44 of 48 | 20 of 26 | 20 of 23 | 2.21 s |
| rung 13 | 23 of 27 | 22 of 26 | 23 of 27 | 3.59 s |
| slot 15 (the candidate) | — | 18 of 23 | 20 of 32 | 2.21 s |

A reply on rung 12, on slot 15 and on rung 3 keys for the same 2.21 s, so the fast rung buys the reply no airtime.
On MPP (every cell) the slot-15 replies were heard 12 of 15 (A1) and 15 of 17 (A2).

## T4 re-run: A2 in real time (`stack-sim`, bench-b, held awake)

The morning's A2 real-time run was void (the bench-b slept under it). Re-run at 10:35 JST under `caffeinate -s` on
the same tree and `.env`: MPP 20 seed 1, 60 kB, delivered bit-exact in 114.7 s, 4184 bps to delivery, 0 late blocks,
0 underruns, two collisions (0.02 and 0.01 s). That is 1.33× its own lockstep run (3146 bps), so T4 holds for A2 as it
did for A1 (1.23×). Real time and lockstep decide differently on this cell. The void run is kept beside it as
`a2_realtime_void_sleep`.

## What it says, as hypotheses for the cost-model PRD

* On fading the rung is no longer the limit; a lost answer is. Each costs a mean 13.7 s of silence and the burst
  again. On MPG 5–20 the two cost `main` 3.1% and about 3.5% of its time. On MPP 5–20 the session gave back
  112 of the 163 s A2's rung saved, 94 of them as silence after lost replies (44) and re-sent bytes (50).
* Each part has an incumbent baseline: PACTOR and VARA acknowledge on a fixed short signal whatever the data level,
  VARA polls (REQ) after a lost acknowledgement, and Fractor's own detected ACK was heard 172 of 172 times on MPG.
  None is built or measured here.

Data: the mini `~/fractor-bench-data/2026-12-09_fft/` (the sessions), the bench-b
`~/fractor-bench-data/2026-12-09_fft/t4/` (T4).
