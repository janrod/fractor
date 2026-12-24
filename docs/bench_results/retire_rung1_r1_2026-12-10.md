# Retiring rung 1: R1 and R2, 2026-12-10 night (`stack-sim`, lockstep)

Falsifiers registered in [the PRD](../reference/prd_retire_rung1_2026-12-10.md) §4 (`1c9a0ef0`), before any run.
bench-b, one campaign, one `.env`, 21:41:24–23:16:40, 104 runs, tree `6b637dbf` (`research/retire-r1`): `main`
with the OLLA pin fix, and the same tree with `FRACTOR_RETIRE_R1=1` at both stations, which takes rung 1 out of
selection. Cells are every Step 1b cell where rung 1 is eligible: WGN 30, 20, 15, 10, 5, 0 and −5, and MPG `good`
20, 15, 10, 5, 0 and −5 dB@3k, seeds 1–4.

The bench-b ran on the unpinned lockstep clock (the [binade record](lockstep_binade_2026-12-10.md)). Both arms ran
in one campaign on one machine, in one binade, so the pairs are valid. Every WGN pair reads exactly 1.000×.

## R1 and R2 hold

| cell | retired / `main` | per seed | rung-1 bursts `main` keyed |
|---|---|---|---|
| MPG 10 | 0.998× | 1.000, 0.895, 1.110, 1.023 | 3 |
| the other 12 cells | 1.000× | 1.000 on every seed | 0 |

- R1 (any cell below 0.97×) holds: the lowest cell is MPG 10 at 0.998×.
- R2 (any run invalid, not bit-exact or capped) holds: all 104 runs exited clean, delivered bit-exact and uncapped.

Reported beside the verdicts, as the PRD asks:

- **Rung-1 bursts.** `main` keyed rung 1 three times on the whole grid, all on MPG 10.
- **Rung switches per session.** `main` averaged 2.23 (116 over 52 station logs) and the retired arm 2.25 (117).

The MPG 10 seeds swing both ways (0.895× and 1.110×) once rung 1 is gone and the fade draws diverge. Summed over the
four seeds the cell is level.

## Consequence

The deletion (`build/retire-r1`, `e9cf0d81`) lands as the PRD §3 describes, once the blast radius is green on the
exact tree. Index 1 becomes a reserved `rate_idx`. The merge is the owner's.
