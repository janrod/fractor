# B1 second try, Step A: the Doppler under-read is the snapshot spacing (2026-12-11)

Evidence class: `sim` (ideal taps) and `passband-sim` (the chain). PRD: [B1, a second try](../reference/prd_b1_second_try_2026-12-11.md)
§3 Step A, falsifier A1 and the first clause of B1-1. Scripts and outputs: `~/fractor-bench-data/2026-12-11_b1stepA/`
(`selection.py`, `spacing.py`, `spacing_sim.py`, `spacing_main.py`, `burstlen.py`, `chain2.py`). B1 is
`research/fast-fading-top` `3139c972` under arm G9 (slot 9); `main` is `a2f27e5e`.

## Result

B1's ~10% under-read on the chain is a timing error in how the station feeds the Doppler tracker. It is not
estimation noise and not which frames decode.

* **The mechanism.** The station passes the tracker each frame's snapshots at `dt` = the frame's mean pilot-cluster
  gap (`QAMTurboLink.channel_snapshots`). The tracker stacks a burst's frames and fits lags as if every snapshot were
  `dt` apart, including across frame joins. B1's 2416-symbol frame has 11 clusters with gaps of 299, then 239 eight
  times, then 113 (mean 232.4). Its frames sit back to back (each added frame is exactly 2416 × 24 samples; the rest
  is a fixed lead and tail per burst), so the join gap is 92 symbols. A snapshot's true average spacing is
  2416 / 11 = 219.6 symbols, not 232.4. The tracker's time axis is stretched 5.8%, and it reads low by that factor.
  Rung 12's 2904 / 42 = 69.1 against a mean gap of 68.9 is within 0.4%.
* **Ideal taps at the true cluster times** (6 taps, Gaussian Doppler, 40 seeds a cell, the shipped tracker), median
  reading:

| truth | B1, station `dt` | B1, frame length / clusters | rung 12, station `dt` | rung 12, frame `dt` |
|---|---|---|---|---|
| 0.15 Hz, 20 dB | 0.132 | 0.138 | 0.136 | 0.136 |
| 0.50 Hz, 20 dB | 0.459 | 0.486 | 0.518 | 0.516 |
| 1.00 Hz, 20 dB | 0.958 | 1.014 | 0.977 | 0.974 |
| 1.00 Hz, 10 dB | 0.960 | 1.017 | 0.984 | 0.981 |

* **On the chain** (`ccir_poor`, 2σ 1.0 Hz, +15 dB@4k, 4 bursts a seed, B1 11 frames and rung 12 9 frames a burst),
  the final reading with a bootstrap 90% interval of the median:

| | seeds | as shipped | at frame length / clusters |
|---|---|---|---|
| B1 | 23 (seed 11 never reached 300 snapshots) | 0.913 (0.883–0.972) | 0.965 (0.933–1.032) |
| rung 12 | 24 | 0.981 (0.942–1.031) | 0.978 (0.940–1.026) |

  Per seed the correction raises B1's reading by 1.052–1.069×. With it, B1's interval contains the truth, so at 23
  seeds no second cause is shown.
* **Selection is ruled out.** Reading the tracker on every slot, not only the converged ones the station feeds it,
  changed nothing: 8 seeds, median 0.896 Hz both ways for B1 and 1.000 Hz both ways for rung 12. B1 decoded 44 of 44
  slots on most seeds.

## The falsifiers

* **A1 holds at its anchor cell.** Rung 12 through the same harness reads 0.981 Hz at 1.0 Hz (within 0.03 Hz). At
  0.15 and 0.5 Hz it holds on ideal taps (0.136, 0.516–0.518) but was not run on the chain.
* **B1-1, first clause: holds** for the spacing correction at 1.0 Hz `ccir_poor` +15 dB@4k (median 0.965, within 5%).
  The second clause (the first reading within one burst, or B-wait) belongs to Step B.

## The same defect on `main`

Each coherent rung on `main`, the true spacing over the station's `dt` (below 1 reads low by about that factor):
rung 0 0.918 (7 clusters, gaps 18–138 symbols), rung 15 0.960, rung 11 0.985, rungs 2, 3, 10, 12 and 13
1.002–1.009. Rung 0 sits behind the 0.15 Hz Doppler gate, so it unlocks at a true spread near 0.163 Hz. Whether
that changes any decision on `main` is not measured.

## What follows

* **Step B: B-wait**, by the PRD's own rule (§6 item 3: B-wait where the under-read has a separate fix, because it
  touches only B1).
* **The spacing fix** (`dt` = frame length / clusters for the stacked record, or the snapshots' true times) is a
  defect fix on `main` for every coherent rung. It moves rung 0's reading about 9% and rung 12's 0.4%, so a lockstep
  check of `main` against the fix comes before any merge (the falsifier B1-2's grid).
* **Not covered:** `ccir_moderate`, +10 and +20 dB on the chain, 0.15 and 0.5 Hz on the chain (§3's full grid).
