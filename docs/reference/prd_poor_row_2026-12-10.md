# PRD — a `poor` price row for the coherent rungs, so the gated rungs fly where 1 Hz is measured (BACKLOG 38a C-poor, G1)

**Status:** Step 1a ran 2026-12-12 (`stack-sim`, [record](../bench_results/poor_rows_step1a_2026-12-12.md)): PR1, PR2 and PR4 fire (MPP 5 1.91×, MPP 10 1.002×, the 4 ms cells 0.916× / 0.958×, rung 11 27% of its frames lost at 4 ms against 5.8% at 2 ms), PR3 and PR5 hold; not proposed as built, the next form (a dispersion reading, or rung 11 kept gated) the owner's. Before: GO on Steps 0 and 1 (owner 2026-12-10, "proceed with the recs"); Step 1a (`main`'s ladder, before B1's call) registered 2026-12-12 00:44 in section 6: Step 0 running from 17:30 on the bench-b; Step 1 after B1's landing call, on the ladder that will ship. Proposed 2026-12-10 14:50. Owner 2026-12-10, Step 0 ran 2026-12-10 ([record](../bench_results/poor_rows_step0_2026-12-10.md), `passband-sim`): known-good holds (rungs 1/11/13 within 0.19 dB; every shared rung equal to Step 0c's `sym` decodes); P0 fires on rung 1 (4 ms +5.90 dB above `poor`) and holds on rung 11 (+1.95); rung 0's T/2 receiver crosses `poor` 2.98 dB above its `sym` row, and rung 15 has no `poor` row (a floor near 0.06–0.10).
"proceed with all" on the rung-11 gate PRD, after Step 0c found rungs 1 and 11 cross `poor` at or below their `good`
crossing ([record](../bench_results/fast_fading_step0c_2026-12-09.md)). The falsifiers below are written before any
run.

## 1. The problem, measured

**What the gate is today.** Rungs 0, 1, 11 and 15 carry `max_doppler_hz = GOOD_DOPPLER_HZ` (0.15 Hz,
`arq/rate_control.py`). Under the goodput criterion a gated rung is already eligible wherever a measured row prices it
at the receiver's Doppler (`RateController._regime_doppler_ok`). Each of the four has `awgn`, `good` and `moderate` chain rows,
and `_channel_for` maps a known Doppler up to 0.5 Hz onto `good` or `moderate`. So the gate binds in two places
only: when the Doppler is unknown, and above 0.5 Hz. Above 0.5 Hz `_channel_for` returns `None` because no coherent
rung has a `poor` row. There every coherent rung is priced on its floor rule and the four gated rungs are barred.

**What 1 Hz costs `main`.** On Step 1's `main` runs (`stack-sim` lockstep, the Mac mini, seeds 1–4 each), the share of
A>B data time by rung:

| cell | rung shares of data time |
|---|---|
| MPP 5 | rung 3 38%, rung 10 36%, rung 8 14%, rung 13 12% |
| MPP 10 | rung 13 90%, rung 2 7% |
| MPP 15 | rung 12 91%, rung 13 7% |
| MPP 20 | rung 12 96% |

MPP 10 is one of the cells where G1 is behind PACTOR-4 ([record](../bench_results/g1_d2_2026-12-08.md)).

**What the gated rungs do at 1 Hz** (Step 0c, `passband-sim`, the station's T/2 receiver, 256 blocks a point, FER ≤
0.10 crossings in dB@4k):

| rung | info bps | `poor` (1 Hz, 2 ms) | `moderate` | `good` |
|---|---|---|---|---|
| 11 | 1747 | +2.81 | +3.82 | +5.02 |
| 13 (ungated, the control) | 1377 | +2.40 | +3.60 | — |
| 1 | 2418 | +8.62 | +8.78 | +9.01 |
| 2 (ungated) | 1820 | +8.19 | +8.58 | — |
| 0 | 4629 | +19.40, an error floor of FER 0.03–0.05 above +24 | +16.53 | +16.26 |
| 15 | 6750 | no crossing (FER near 0.3) | +22.05 | +22.72 |

Rung 11 carries 1.27× rung 13's rate for 0.41 dB more; rung 1 1.33× rung 2's for 0.43 dB. Neither gated rung is
worse at 1 Hz than at 0.1 Hz on this chain. The gate's 0.15 Hz is not a Watterson limit on today's receiver.

**What the station reads on a 1 Hz path.** On the same `main` runs, `doppler_meas_hz` on MPP 5, 10 and 15 has a
median of 0.95–0.97 Hz (p10 0.75–0.84, p90 1.15–1.37). 54–56% of readings fall in (0.5, 1.0] and 44–46% above 1.0 Hz.
On MPG 10 the p90 is 0.25 Hz and on WGN 10 every reading is 0.00. A `poor` row applies only to readings it covers.

## 2. Research

* **The incumbents select without a Doppler gate.** Mercury selects on SNR, OLLA and backlog alone, and PACTOR-4 and
  VARA on link feedback; no surveyed amateur protocol gates rate on a measured Doppler
  ([prior art](prior_art_arq.md) "Doppler-gated rate selection"). Fractor's gate is its own deviation, kept on
  evidence (C-disp, below).
* **This repo's rule already says how to lift it.** "Under the goodput criterion the gate is redundant where we
  measured the rung on this path" (`_regime_doppler_ok`): a measured row replaces the gate. `_channel_for` maps a Doppler to the
  harder measured channel it falls between; `_crawl_channel_for` already maps (0.5, 1.0] to `poor` for the robust
  family. Copying that rule onto the coherent family is the whole change.
* **C-disp, why the gate stayed** (BACKLOG 25, owner 2026-10-12). Dropping the gate lost goodput on 2.8–4.2 ms
  dispersive cells at 0.5 Hz, and the loss was rung 0's ([A re-run](../bench_results/cdisp_rerun_2026-10-11.md)). A
  delivery-feedback latch in its place recovered none of it ([B2](../bench_results/cdisp_b2_2026-10-10.md); LESSONS
  "Dead ends"). Those cells sat at 0.5 Hz, which today's `moderate` row already prices: this PRD changes nothing
  there. The open question C-disp left is dispersion on real sky paths, which only the air answers.
* **The rows' harness exists.** `scripts/run_surface_through_chain.py --channels poor` (`ccir_poor`, the same chain,
  seeds and receiver that made every shipped row).

## 3. The solution

1. **A `poor` row for every coherent rung** (0–3, 10–13, 15) in `arq/fer_surface_chain.py`, measured with the shipped
   harness on the shipped SNR grid. Every coherent rung, not only the gated ones, so all are priced the same way at
   1 Hz. One gated rung on a row against dense rungs on floor rules would rank on two different scales.
2. **`_channel_for` maps (0.5, 1.0] to `poor`**, as `_crawl_channel_for` does. Unknown, and anything above 1.0 Hz,
   stays `None`: the floor rule and the gate, as today.

The baseline copied is the selector's own rule (a measured row in place of a gate) and the crawl family's channel map.
The improvement is a price at 1 Hz where today there is none. Rung 15 gets a row that prices it out (FER near 0.3),
and rung 0's row carries its 1 Hz error floor, so neither needs a special case.

## 4. Costs

* **No wire change.** Since frame v9 the receiver commands the rung from its own Doppler reading.
* **Every MPP decision can change**, not only the gated rungs': the dense rungs move from their floor rules to rows at
  readings in (0.5, 1.0]. That is the intent, and Step 1 measures every MPP cell for it.
* **About half the 1 Hz windows stay as today**: 44–46% of the station's readings on MPP sit above 1.0 Hz. Widening
  the map past 1.0 Hz would price an unmeasured channel on the `poor` row (an extrapolation `_channel_for` refuses).
  Not proposed; a `flutter`-class coherent row would be its own PRD.
* **Dispersion at 1 Hz is unpriced.** `poor` is 2 ms. A real path at 0.5–1.0 Hz with 4 ms of delay would be priced on
  the 2 ms row. Step 0 measures that gap and Step 1 flies it.
* **Forecloses nothing**: the gate stays for unknown Doppler and above 1.0 Hz.

## 5. Step 0 — the rows (`passband-sim`, the mini or the bench-b)

`run_surface_through_chain.py --rungs coherent --channels poor`, 256 blocks a point, the shipped grid. Beside it, rungs
1, 11 and 13 on `watterson_4ms_1hz` (a harness mapping, an instrument), the same points.

* **Known-good first:** rungs 1, 11 and 13 reproduce Step 0c's `poor` crossings within 0.3 dB (+8.62, +2.81, +2.40),
  and every rung decodes 8 of 8 at +30 dB AWGN. Else the harness is not trusted and nothing below is read.
* **P0** (the 2 ms row misprices dispersion): rung 11's or rung 1's 4 ms crossing more than 2.0 dB above its `poor`
  crossing. Fired, Step 1's 4 ms cells decide whether the outer loop carries the gap; the owner sees P0 first.

## 6. Step 1 — sessions (`stack-sim` lockstep, the Mac mini, one tree and one station `.env`)

Two arms on one research tree: `main`, and P (the rows and the map). Step 1b's 51 cells, plus a 4 ms / 1 Hz cell at
5, 10 and 15 dB on seeds 1–4 (stack-sim's medium taking `watterson_4ms_1hz`, an instrument). Scored on on-air bytes as
Step 1 is.

* **PR1** (the gain): MPP 5 and MPP 10, seeds 1–4 summed, under 1.05× `main`.
* **PR2:** any cell, seeds summed, under 0.97× `main`.
* **PR3:** any run not bit-exact or not valid (late blocks, underruns).
* **PR4** (C-disp's guard at 1 Hz): any 4 ms cell, seeds summed, under 0.97× `main`, or rungs 1 and 11 losing more
  than 10% of their frames there.
* **PR5:** any WGN or MPG run that differs from `main` beyond harness jitter (spans or timestamps under 0.1 s), unless
  its Doppler readings crossed 0.5 Hz (a change that should fire only above 0.5 Hz).

**Step 1a, registered 2026-12-12 00:44 before any run** (owner asleep; the falsifiers above unchanged). B1's landing
call is not made, so this runs on `main`'s ladder (`7b4fb232`: rung 1 deleted, no B1) as Step 1a; Step 1 on the
ladder that ships still follows that call, and a landed B1 needs its own `poor` row first. Tree `research/cpoor-step1`
`b81f092e` on the Mac mini (one tree, one station `.env`, lockstep): arm `main` with the switch off, arm P with
`FRACTOR_CPOOR=1` (rows for rungs 2, 3, 10, 11, 12 and 13 from Step 0's `sym` arm on the shipped grid; rungs 0 and 15
get none, so their gate stays). Cells: Step 1b's 51 (`step1b.zsh`'s list and payloads) plus `watterson_4ms_1hz` at
3.75 / 8.75 / 13.75 dB (20 / 60 / 60 kB, caps 1800 / 1500 / 1200 s), seeds 1–4; 126 runs. PR4's rung clause reads
rung 11 alone (rung 1 is deleted). PR5's exemption is read from each station log's Doppler readings. Runs after B1
Step C's second pass, on the same machine.
Amended 00:46 (commit `00fb4cab`; the first run started 00:47:23): Step 1a runs on the bench-b (same tree, same arms and cells, no station `.env` in
either tree), so the mini is free for the bench after Step C.

## 7. Owner decisions asked for

1. **GO on Steps 0 and 1** (CPU only, off the laptop; no wire, default or behaviour change on `main`). Recommended.
2. **The landing**, after Step 1: the rows, the map, a reachability row, the scorecard, the owning documents, the blast
   radius on the exact tree. The bench cannot test it (the dummy-load path reads 0 Hz). Its first air is the alpha's
   on-air sessions or a sky session, as C-disp's open question already is. Recommended: decide on Step 1's numbers.
