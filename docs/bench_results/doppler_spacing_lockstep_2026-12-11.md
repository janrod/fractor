# The Doppler feed's spacing fix in lockstep: SP1–SP3 (2026-12-11, `stack-sim`)

**Question.** Does the Doppler feed's spacing fix (`fix/doppler-snapshot-spacing` `9e389f26`, A14) change what
`main` decides or delivers? The falsifiers SP1–SP3 were registered on `main` (`8af82856`) before the run
([PRD §7](../reference/prd_b1_second_try_2026-12-11.md)).

**Setup.** Lockstep `stack-sim` on the Mac mini, one campaign, both trees without a station `.env`, four lanes.
Arm M was `main` (`8af82856`) and arm F was the fix (`9e389f26`). The grid was Step 2b's: WGN 5–30 dB@3k at seeds 1
and 5–8, MPG and MPP 5–20 at seeds 1–8, and MPP 15/20 at 3 kB, 105 runs an arm. The run went from 15:47:57 to 16:47:55.
Scorer: `~/fractor-bench-data/2026-12-11_spc/score_spc.py` (with `lockstep_diff.compare`); output beside it in
`score.txt`.

## Result

| falsifier | bar | read | verdict |
|---|---|---|---|
| SP1 | no cell below 0.97×, geomean ≥ 0.99× | every cell 1.000×, geomean 1.000 over 15 cells | holds |
| SP2 | every run valid, delivered, bit-exact | 210 of 210 | holds |
| SP3 | read | 109 of 110 pairs decide identically; the one difference is timing (MPP 5 seed 3, key-down 31 starts 0.02 s earlier, same rung and length) | no Doppler gate crossed |

The fix is active in the station. Its readings move by the half-percent the ideal-tap measurement gave rungs 2–13.
The tracker read 1.036 → 1.031 Hz on MPP 15 seed 1 and 0.570 → 0.568 Hz on MPG 15 seed 1, and 0.0 on WGN either way.
No reading crossed a gate. Rung 0, where the bias was 7–10%, flies only below its 0.15 Hz gate, where every rung
reads 6–18% low with or without the fix (the low-Doppler calibration lead, untraced). So on this grid the fix
corrects the measurement without moving a decision.

## What it means

The fix is decision-neutral on `main`'s grid. Its value is B1's: B1's frames are the ones whose spacing error was
large enough to matter (Step A), and Step C runs on a tree that carries the fix. The merge is the owner's.
