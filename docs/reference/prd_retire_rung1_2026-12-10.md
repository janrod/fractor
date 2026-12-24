# Retire rung 1 (8-PSK, 2901 bps): a 0.5 dB sliver between rung 12 and rung 0

Status: rung 1 deleted, merged to `main` 2026-12-11 (owner, "merge both"). Before: R1–R2 hold (2026-12-10 night, [record](../bench_results/retire_rung1_r1_2026-12-10.md)); the deletion staged on `merge/night-1210`, the merge the owner's. Before: falsifiers registered 2026-12-10 night, before any run (owner 2026-12-10, from options: "Retire it, PRD first";
the night's calls delegated, "Make decisions according to engineering excellence"). The deletion follows only if R1–R2
hold; then the landing (§4) on the exact tree.

## 1. What rung 1 is worth, measured

- **Its band.** The shipped selector (`RateController._select_corrected`, goodput criterion) picks rung 1 only at a
  measured Doppler ≤ 0.2 Hz and +11.75 to +12.00 dB@4k, where it beats its neighbours by 0.4–0.6% (`sim`, the selector's
  own map; devlog 2026-12-10). Above 0.15 Hz it is gated (`max_doppler_hz`).
- **Its use.** It carried 5 of 971 data bursts across `main`'s Step 1b sessions (`stack-sim`).
- **Its fragility.** C-poor Step 0 fired P0 on it: at 4 ms delay spread and 1 Hz its row crosses +5.90 dB above `poor`
  and flattens into an FER floor of 0.03–0.11 from +12 to +26 dB (`passband-sim`,
  [record](../bench_results/poor_rows_step0_2026-12-10.md)); on 40 m it was dispersion-limited after 07:40 JST (`real-HF`).
- **Its neighbours.** Rung 12 (16-QAM r1/2 ×4, 2678 bps raw) below and rung 0 (16-QAM r3/4, 4629 bps) above: rung 1 is
  1.08× rung 12's rate.

## 2. What the incumbents do

Their adjacent data levels are 1.4× apart or more: Mercury DATAC1 980 → DATAC17 1410 → QAM16C2 3100 bps, 3 to 8 dB apart
(`prior_art_phy.md` §1 table); PACTOR-4's speed levels roughly double from SL1 to SL4 (46.9 → 85.3 → 147.2 → 300.8 bps,
same table). None keeps a level 1.08× its neighbour. The ladder's own consistency programme retired rungs that win no
band (2026-10-09/11, v4 rungs 1 and 2, `RETIRED_FROM_SELECTION`).

## 3. The change

Rung 1 leaves selection, then the ladder. Index 1 becomes a reserved `rate_idx` (wire revision 0 if before the alpha's
tag, the same rule as B1's slot), its chain rows, golden vector, scorecard line and index-keyed entries deleted with it
(Retire legacy by deletion). Baseline copied: the incumbents' level spacing and the 2026-10-11 consistency programme.
Improvement: none claimed; the ladder gets simpler (one fewer gated rung, one fewer switch target in a 0.5 dB band).

Cost side: up to 0.6% of goodput inside +11.75–12.00 dB at ≤ 0.2 Hz; an on-air decode history (rung 1 to RRL 6 on 20 m,
2026-11-07) retired with the rung.

## 4. Falsifiers (registered before any run)

Lockstep `stack-sim` on the bench-b, one tree and one `.env`: `main` with the OLLA fix (or without it, if it does not
merge) and the same tree with `RETIRED_FROM_SELECTION = {1}` behind a research switch (`FRACTOR_RETIRE_R1=1`, both
stations). Cells: every Step 1b cell where rung 1 is eligible (Doppler ≤ 0.15 Hz): WGN 30, 20, 15, 10, 5, 0, −5 and MPG
`good` 20, 15, 10, 5, 0, −5 dB@3k, seeds 1–4.

| id | the measurement | fires when |
|---|---|---|
| R1 | the retired arm against `main`, each cell summed over seeds 1–4 | any cell below 0.97× |
| R2 | every run of either arm | any run invalid, not bit-exact, or capped |

Reported beside it, not a verdict: the number of rung-1 bursts `main` keys on the grid, and the rung switches per
session in each arm. Holding: the deletion lands (§3) with the blast radius green on the exact tree. Firing: the cell
is traced first.
