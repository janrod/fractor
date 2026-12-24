# Phase C, the formal stack-sim grid on the candidate `b8771b4`: F3 fires on one cell, F5 on three (2026-11-24)

Dated record; not edited after the fact. Evidence class `stack-sim`. Plan phase C,
[`frame_driven_completion_plan_2026-11-23.md`](../reference/frame_driven_completion_plan_2026-11-23.md). Candidate C
`rx/frame-driven-step11` at `b8771b4`, main N `instr/rx-cpu` at `72fde89` (main `2f6fc66` plus the `rx_cpu_s`
instrument only). The 11-cell regression grid, 10 kB, cap 1800 s, dumps off; seeds 1–3 on the bench-b, 4–6 on the
laptop, both on AC with Low Power Mode off (logged in each lane's header). Each pair ran on one machine, the order
alternating by seed. The grid started on `a2976b0` at 22:35 and restarted on `b8771b4` at 23:40, after the overflow and
cleanup fixes ([record](frame_driven_b1_traces_2026-11-23.md)); the 24 `a2976b0` C runs are kept apart
(`C_a2976b0/`), and the main runs already made were reused (main repeats itself on one machine). Driver
`phaseC_grid2.zsh` (laptop `results/stacksim/`, bench-b `~/fractor-bench-data/`), falsifiers in its header before the
first run. Data `results/stacksim/phaseC_2026-11-23/` and `phaseC_bb_2026-11-23/` (untracked).

All 66 pairs valid (zero late blocks, zero underruns, a key-down) and bit-exact.

| cell | F3: C/N goodput to delivery, median (min–max) | F5: receive CPU per second of audio, C/N median |
|---|---|---|
| wgn20 | 1.032 (1.025–1.037) | 0.41 |
| mpg10 | 0.982 (0.657–1.234) | **1.15** |
| wgnm2 | **0.941** (0.895–1.111) | 0.71 |
| wgn10 | 1.006 (0.998–1.011) | 0.90 |
| mpg15 | 1.019 (0.305–2.035) | 0.88 |
| mpg5 | 1.090 (0.645–2.175) | **1.04** |
| mpm15 | 1.011 (0.469–1.040) | 0.65 |
| mpm10 | 0.973 (0.541–1.136) | 0.86 |
| mpp15 | 1.015 (0.957–1.772) | 0.59 |
| mpp10 | 1.001 (0.669–2.336) | 0.71 |
| wgn0 | 1.008 (0.927–1.230) | **1.20** |

- **F3 fires on its per-cell clause:** wgnm2's median 0.941 (bar 0.95). The geometric mean holds (0.992, bar 0.97) and
  every run is bit-exact. On wgnm2 three seeds read 199.6–199.9 bps against main's 222–223.5: delivery one turn
  (~40 s) later, while the candidate's sessions end sooner (span 454–485 s against 518–562 s). Untraced.
- **F5 fires** on mpg10 (1.15), wgn0 (1.20) and mpg5 (1.04); geometric mean 0.815 over 66 pairs.
- **F4 fires once:** mpg5 s5, a 2.35 s overlap (B keying into A at t = 432 s). Untraced.
- **Overflow** still resolves 5 windows in 5 C runs (mpg10 s3, mpg10 s5, mpg15 s3, mpg5 s3, mpg5 s5 ×3); each now
  decodes what it kept instead of raising.
