# C-poor Step 1a: `poor` rows and the 1 Hz map in sessions, 2026-12-12 (`stack-sim`, lockstep)

Falsifiers PR1–PR5 registered in [the PRD](../reference/prd_poor_row_2026-12-10.md) §6 on 2026-12-10; Step 1a's run
plan registered there 2026-12-12 00:44 (`5cb057d4`) and amended 00:46 (`00fb4cab`), before any run. bench-b, one
campaign, both arms in it, 00:47:23–01:49:07, 126 runs (63 an arm), tree `research/cpoor-step1` `b81f092e`: `main`
`7b4fb232` (rung 1 deleted, no B1), plus arm P behind `FRACTOR_CPOOR=1` (Step 0's `sym` `poor` rows for rungs 2, 3,
10, 11, 12 and 13, and `_channel_for` mapping (0.5, 1.0] Hz to them; rungs 0 and 15 keep their gate) and an instrument
(the medium takes `watterson_4ms_1hz`). Arm `main` is the same tree with the switch off. Cells: Step 1b's 51, plus
`watterson_4ms_1hz` at 3.75 / 8.75 / 13.75 dB, seeds 1–4. Driver and scorer `~/fractor-bench-data/2026-12-12_cpoor/`
(`cpoor.zsh`, `score_cpoor.py`). On-air bytes as Step 1's.

## Verdicts

| | reading | bar | verdict |
|---|---|---|---|
| PR1 | MPP 5 1.909× (seeds 1.60, 2.61, 1.96, 1.60), MPP 10 1.002× (0.90, 0.77, 1.27, 1.09) | either under 1.05× | **fires** on MPP 10 |
| PR2 | 4 ms 8.75 dB 0.916×, 4 ms 3.75 dB 0.958×; every other cell ≥ 1.000× | any cell under 0.97× | **fires** |
| PR3 | 126 of 126 runs valid, delivered bit-exact | any run not | holds |
| PR4 | 4 ms cells 1.013× / 0.916× / 0.958× (13.75 / 8.75 / 3.75 dB); rung 11 there lost 57 of 211 frames (27%) | a cell under 0.97×, or rung 11 losing > 10% | **fires** on both clauses |
| PR5 | WGN identical; MPG identical but MPG 15 seed 1 (1.061×), whose station read 0.568 Hz | a difference without a reading above 0.5 Hz | holds |

The other seed-summed cells: MPP 15 1.087× (one seed 1.475×, three 1.000×), MPG 15 1.017×, MPP 20, MPG 5–20 and both
3 kB cells 1.000×.

## Where the frames went

Frames lost of frames keyed, by rung, pooled over the fading cells (both stations):

| rung | MPP, `main` | MPP, P | 4 ms, `main` | 4 ms, P |
|---|---|---|---|---|
| 2 | 24 / 159 | 12 / 62 | 119 / 441 | 33 / 128 |
| 3 | 48 / 466 | 75 / 259 | 42 / 407 | 29 / 318 |
| 10 | 0 / 55 | 0 / 23 | 35 / 118 | 14 / 65 |
| 11 | 0 / 3 | 16 / 277 (5.8%) | 3 / 18 | 57 / 211 (27%) |
| 12 | 3 / 724 | 29 / 801 | 23 / 351 | 36 / 392 |
| 13 | 0 / 361 | 0 / 139 | 5 / 341 | 9 / 237 |

* **The 1 Hz gain is real at 2 ms.** At MPP 5 P flies rung 11 where `main` holds rungs 3, 8, 10 and 13 (seed 2: 1732 bps
  in 92 s against 664 in 241 s), and rung 11 lost 5.8% of its frames on MPP.
* **Dispersion is the loss.** On the 4 ms path rung 11 lost 27% of its frames. Step 0's 4 ms crossing sat only 1.95 dB
  above its `poor` one (P0 held), but in sessions the 2 ms row overprices it. The losing runs fall to the robust
  rungs after rung 11's losses: 4 ms 3.75 dB seed 1 flew rung 8 for 78 frames and took 936 s against `main`'s 298.
* **MPP 10 is a wash with a wide spread**: P flies rung 11 and loses there and on rung 3 on two seeds (0.90×, 0.77×),
  and gains on two (1.27×, 1.09×).
* **Rung 3 loses more frames at 1 Hz than its row predicts, in both arms** (`main` 48 of 466 on MPP, 13 of 27 on MPP
  10 seed 2, where the `poor` row reads about 1% at that SNR). In P it lost 29% (75 of 259), against `main`'s 10%.
  Untraced; the same class of gap as the [sky replay's](fast_fading_sr_sky_2026-12-10.md) (frames failing above the
  row's rate).

## What it means

As registered, Step 1a fires PR1, PR2 and PR4, so the `poor` rows with the (0.5, 1.0] Hz map are not proposed for
`main` as built. The measurement it leaves: at 2 ms the map nearly doubles MPP 5 (1.91×, every seed above 1.59×), and
at 4 ms it loses, through rung 11. The selector prices on Doppler alone, not delay spread, so at 1 Hz a 2 ms path cannot be told
from a 4 ms one before a rung is chosen. A form that keeps the MPP 5 gain needs a dispersion
reading, because the gain is rung 11's. Rung 11 left gated at 1 Hz, with the other rows kept, is a separate and
unmeasured form. Either is the owner's call and a new registration.
