# B1 in slot 9 (Step 2a): fired twice on the arm, then T1 holds and T2 fires by its letter on two single-seed cells (2026-12-10, `stack-sim` / `passband-sim` / `sim`)

Dated record; not edited after the fact. Step 2 of the fast-fading PRD
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §7.1; owner 2026-12-10, "keep going on the PRD7", "Place
the new rung there"). The slot is the one the price table named
([record](b1_slot_price_table_2026-12-10.md)); the owner's formal pick of it is still open. Each run below was
registered in the PRD and committed before it started.

## What ran

Lockstep stack-sim on the Mac mini, Step 1b's 51 cells (WGN, MPG `good`, MPP `poor`; seeds 1–4 on the fading cells
from 5 dB up), four lanes, the research tree `research/fast-fading-top` in `~/Dev/fm-g9`, one `.env`. `main` is the
same tree with the research switches off (`1610f401`; the later research commits change nothing with them off,
checked). Drivers and scorers: `~/fractor-bench-data/2026-12-10_g9/` (`step2a.zsh`, `step2ap.zsh`, `score2ap.py`,
`ext.zsh`, `ext_score.py`; outputs `score2a.txt`, `score2ap.txt`, `score2app.txt`, `ext.txt`).

| arm | tree | what differs | ran |
|---|---|---|---|
| G9 | `1610f401` | B1 replaces rung 9; B1 eligible where the Doppler is unknown or above 0.15 Hz, rung 12 where it is known and at or below | 15:01–15:24 |
| `main` | `1610f401`, switches off | — | 15:24–16:00 |
| G9′ | `79a2f2c4` | G9 without six entries keyed by rung 9's index | 16:13–16:31 |
| G9″ | `3139c972` | G9′ with lockstep's compute model pricing slot 9 on rung 12's cost row | 16:37–16:55 |

## Step 2a: fired as built, on the arm

T1 fired (MPP 15 0.455×, MPP 20 0.422×), and so did T2 (lowest WGN 20 and WGN 30, 0.327×). B1 keyed 67 one-frame
bursts on MPP 15 where `main` keyed 12 multi-frame ones. The turn layer caps rung 9's trains at one block
(`arq/turn_layer.py` `TRAIN_N_LIMIT = {9: 1}`, the old rung's F1 result). Five more entries key on rung 9's index:
the crawl report smoothing (`ROBUST_CRAWL_RUNGS` membership in `AdaptiveLink`), `ROBUST_DD_RUNGS`, and the window
model's `CAL_FRAME_S`, `TAIL_TOL_S` and `PREAMBLE_LEN_OF_RUNG`. The window model (with its `CARRIER_CAL` and
`CARRIER_OFFSET_S`) is read only by protosim and the wall-clock sim. A landing deletes all of them with the rung.

T3 by its letter: `main`'s MPP 5 seed 1 capped with nothing delivered. Station B's `rigctld` exited on start
(rc 1) and A waited 1800 s for a peer that never came up. That is 2ae's start race; the research tree forked from
`main` before 2ae merged (`b3762e88`). That cell is reported, not scored, in everything below.

## Step 2a′: fired again, on the instrument

With the six entries dropped, B1 keyed 11-frame trains, and T1 and T2 still fired (WGN 20 0.633×, MPP 20 0.704×).
On WGN 20 every B1 burst cycle took about 31 s against arm G's 16 s. B answered each burst 2.26 s after resolving
it (arm G: 0.12 s), so its detected ACK arrived about 0.9 s later. By then A's crawl detector had located a rung-5
preamble at 1.72 s, and the late code fell inside it; A dropped it as false (`_dack_on_a_located_frame`) and
re-sent the burst. B was late because lockstep charges each decode from the cost table's row for its rung index
(`rung_cost_table_2026-11-25_m2pro.json`). Row 9 is the old crawl rung at 0.2048 s a slot heard, against rung 12's
0.0103, so 11 slots cost 2.25 s. B1's measured pass on the same burst was 0.20 s against rung 12's 0.18 s. A
landing needs a cost-table row for B1.

## Step 2a″: T1 holds; T2 fires by its letter on two cells

| cell | seeds | G9″ / `main` | G9″ / arm G (slot 15) |
|---|---|---|---|
| WGN 30 / 20 / 15 / 10 | 1 | 1.003 / **0.935** / 1.107 / 1.000 | 1.000 / 0.934 / 1.001 / 1.000 |
| MPG 20 / 15 / 10 | 1–4 | 1.034 / 1.081 / 0.995 | 1.004 / 0.996 / 0.993 |
| MPP 20 / 15 / 10 | 1–4 | **1.190** / **1.260** / **0.930** | 1.015 / 1.001 / 0.924 |
| MPP 20 / 15, 3 kB | 1–4 | 1.069 / 1.068 | 1.000 / 1.000 |
| MPP 5 | 1–4 | `main` undelivered on seed 1 | — |
| every cell at 5 dB and below | — | 1.000, but MPG 0 0.963 (one seed) | 1.000, but MPG 0 0.963 |

* **T1 holds:** MPP 15 1.260×, MPP 20 1.190×, the bar 1.15×.
* **T2 fires by its letter:** WGN 20 0.935× (its one seed) and MPP 10 0.930× (seeds 1–4 summed), the bar 0.95×.
* **T3 holds on G9″:** all 51 runs valid and bit-exact; `main`'s MPP 5 as above.

Against arm G, the same B1 in slot 15 from Step 1c, G9″ sits within 0.993–1.015 on every cell but these two and MPG 0
(0.963, one seed, above the bar). The two that fire trace to one seed's timeline, not to B1:

* **WGN 20 seed 1** runs burst for burst with arm G until 103 s. A reply 0.06 s earlier in window 6 changes the
  noise the next rung-0 burst meets, and that burst lost 3 of 26 frames (arm G 1 of 31) at +18.75 dB, 1 dB above
  rung 0's crossing. Rung 0 is the same in both arms.
* **MPP 10 seed 2** parts from arm G at the one B1 burst (31.2 s), whose report reads 8.85 dB against 8.72. The
  sessions diverge from there, and G9″ later spends 27 frames on rung 2 where arm G stays on rung 13. Seeds 1, 3
  and 4 match `main` and arm G within 0.2%.

The timelines differ because deleting rung 9 removes its speculative crawl decodes and their lockstep charges. In
arm G the rung-12 copy in slot 15 was also charged on row 15 (0.038 s a slot heard against 0.0103), about 0.3 s
later per 11-frame reply. That is a small bias against arm G at WGN, where the copy flies.

## Beside it, not a verdict: seeds 5–8

Registered at 17:01 after 2a″ scored. WGN 20 and MPP 10 at seeds 5–8, G9″ against `main`, all 16 runs bit-exact:

| cell | seeds 5 / 6 / 7 / 8 | seeds 5–8 summed | seeds 1–8 summed |
|---|---|---|---|
| WGN 20 | 1.003 / 0.999 / 1.002 / 0.994 | 0.999 | 0.986 (5 seeds; Step 1b's grid has WGN seed 1 only) |
| MPP 10 | 1.000 / 1.002 / 1.000 / 1.178 | 1.028 | 0.975 |

## B1's chain rows (`passband-sim`)

B1's FER through the station chain on the shipped T/2 receiver (`scripts/run_surface_through_chain.py --arms C`,
256 blocks a cell, the shipped 2 dB grid) on the bench-b, research tree `1610f401` with the arm's switches.
Known-good first: rung 12 on AWGN and `good`, 4–14 dB, reproduced its shipped chain row (`good` +6 0.6211 exactly,
the rest within 1–6 blocks of 256). FER 0.1 crossings, linear in SNR between grid points:

| row | B1 (3218 bps) | rung 12 (2678 bps), shipped chain row | B1 on Step 0b's bare receiver |
|---|---|---|---|
| AWGN | +5.81 dB | +5.83 dB | +5.23 dB |
| `good` | +12.49 dB | +12.75 dB | +11.54 dB |
| `moderate` | +9.90 dB | +9.81 dB | +9.96 dB |
| `poor` | +9.62 dB | no row | +9.68 dB |

On the station's own receiver, B1 carries 1.20× rung 12's rate at rung 12's SNR on every row. It leaves a floor of
1–3.5% on `poor` from +18 dB; rung 12 floors at 0.4–1.2% on `moderate` from +16 dB. Output:
`~/fractor-bench-data/2026-12-10_g9/chain/` on the bench-b.

## G2, the simulated half (`sim`)

`run_ladder_profile.py`'s measure on each rung's own waveform, the station's emitter at 48 kHz (`bw.py`, `bw.txt`):

| rung | −26 dB width | 99% width | PAPR |
|---|---|---|---|
| B1 | 2630.9 Hz | 2336.2 Hz | 9.21 dB |
| 12 | 2630.9 Hz | 2343.9 Hz | 9.21 dB |
| 0 / 3 | 2613.3 / 2636.7 Hz | 2339.6 / 2342.3 Hz | 9.00 / 6.86 dB |

B1 is within 0 Hz of rung 12 at −26 dB, inside §7.3's 20 Hz bar. Through the PA on both rigs is still owed; the
rigs' USB was absent this afternoon.

## The selector, re-checked

The page's selector data (`ladder_data.py`) first used a bare `RateController()`, whose default criterion is
`error_free`, and showed rung 9 chosen at −6 to −2.25 dB. Under the station's `criterion="goodput"` rungs 4 and 9
win no band at any Doppler or drive, which matches the price table.

## What it says

* **T1 holds and T2 fires by its letter**, on two cells, each one seed's timeline. More seeds bring both above the
  bar (seeds 1–8: 0.986× and 0.975×). Whether that is enough to proceed is the owner's.
* **Landing in slot 9 deletes more than the rung:** six index-keyed entries in the station, the cost table's row,
  and the window model's tables for protosim. Every one silently gave B1 the old rung's behaviour on this arm.
* **B1's chain rows hold:** the station's receiver crosses B1 where it crosses rung 12.
