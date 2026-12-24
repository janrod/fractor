# Real time on a modest x86 machine: the per-rung cost table on x86-box (2026-12-11 night)

Dated record; not edited after the fact. BACKLOG A7 (R-env, "the reply decode on a mid-range Linux laptop,
unmeasured"). Run unattended (owner asleep, the night's calls delegated). Evidence class `passband-sim` on named
hardware. No radio.

**Machine.** x86-box: Intel Core i5-6500T (Skylake 2015, 35 W, 4 cores, no SMT, 3.1 GHz max), 14 GB, Ubuntu 26.04. It
is a small-form-factor desktop, not a laptop. Its CPU class is that of a mid-range laptop of about 2016–2018, below
any current one (a stand-in, not the item's machine). The governor was `powersave` (intel_pstate's dynamic mode;
no sudo to change it). The machine was idle (load 0.07 before the run) and is also the bench's ssh jump host. The run
was pinned to one core (`taskset -c 3`) and one BLAS thread.

**Code.** The frozen app as a user installs it: the 2026-12-07 amd64 tarball (`ad87c395`, Python 3.11.18 inside),
running `scripts/rung_cost_table.py` from the same commit through the app's own interpreter (`fractor <script>.py`).
The script's defaults: known-good at +20 dB@4k first (16 of 16 decoded bit-exact), process time, median of 3, the
worst over noise alone and the frame at each SNR of its grid. Raw: [`rung_cost_table_2026-12-11_x86-box.json`](rung_cost_table_2026-12-11_x86-box.json).
Run 02:12–02:15 JST.

## A. The table (`ad87c395`)

"x rt" is CPU seconds over the frame's own airtime. A figure above 1.0 is a frame this machine cannot decode in the
time it took to send. The CM5 column is [the 2026-12-07 table](cm5_realtime_budget_2026-12-07.md) on `f4a0cc08`, 31
commits earlier. Between the two, `turbo_qam`, `streaming_rx` and several retired modules changed, so the ratio mixes
the machine with the code.

| rung | family | airtime s | good x rt | worst at | worst CPU s | worst x rt | CM5 worst x rt | CM5 / x86-box |
|---|---|---|---|---|---|---|---|---|
| 3 | coherent | 1.990 | 0.012 | -18 | 0.355 | 0.178 | 0.354 | 2.0 |
| 10 | coherent | 3.362 | 0.012 | noise | 0.314 | 0.093 | 0.115 | 1.2 |
| 13 | coherent | 3.362 | 0.013 | -10 | 0.871 | 0.259 | 0.453 | 1.7 |
| 11 | coherent | 2.764 | 0.010 | -6 | 0.786 | 0.284 | 0.539 | 1.9 |
| 2 | coherent | 1.072 | 0.010 | -6 | 0.185 | 0.173 | 0.283 | 1.6 |
| 1 | coherent | 0.940 | 0.010 | -6 | 0.177 | 0.188 | 0.297 | 1.6 |
| 12 | coherent | 1.990 | 0.014 | -14 | 0.565 | 0.284 | 0.549 | 1.9 |
| 0 | coherent | 0.853 | 0.022 | -14 | 0.091 | 0.106 | 0.131 | 1.2 |
| 15 | coherent | 1.306 | 0.073 | -18 | 0.309 | 0.237 | 0.293 | 1.2 |
| 8 | robust | 13.264 | 0.036 | -18 | 0.481 | 0.036 | 0.047 | 1.3 |
| 9 | robust | 18.164 | 0.028 | -14 | 0.517 | 0.028 | 0.038 | 1.4 |
| 7 | robust | 25.563 | 0.025 | +5 | 0.649 | 0.025 | 0.038 | 1.5 |
| 4 | robust | 29.676 | 0.012 | -6 | 0.361 | 0.012 | 0.018 | 1.5 |
| 14 | robust | 42.762 | 0.015 | -18 | 0.858 | 0.020 | 0.033 | 1.7 |
| 5 | robust | 17.724 | 0.010 | -10 | 0.199 | 0.011 | 0.018 | 1.6 |
| 6 | robust | 45.756 | 0.011 | +0 | 0.515 | 0.011 | 0.022 | 2.0 |

Every rung decodes its worst case inside real time on one core. The worst is 0.284× (rungs 11 and 12, 0.786 and
0.565 CPU s), so the margin is 3.5×. The CM5, which already held a `stack-sim` session as the responder, ran its
worst at 0.549×; x86-box is 1.2–2.0× faster per rung on this table.

## B. The staged tree (`26b7ec0b`, `merge/night-1210-all`)

Built in the night as an amd64 tarball (Docker `python:3.11-slim-bookworm`, emulated on the laptop) and run the same
way, 02:19–02:22. Raw: [`rung_cost_table_2026-12-11_x86-box_staged.json`](rung_cost_table_2026-12-11_x86-box_staged.json).
The first build attempt failed (`No module named 'fec'` in PyInstaller's isolated import). My own staging command had
deleted and re-extracted the build's source under it; the retry on an untouched tree passed.

15 rungs (rung 1 deleted on this tree), 15 of 15 known-good. The worst is 0.277× (rungs 11 and 12: 0.766 and 0.551 CPU
s). Every rung's worst x rt is within 3% of section A's (rung 11 0.284 → 0.277, rung 9 0.028 → 0.029), so the code
between `ad87c395` and the staged tree did not change the decode's cost on this machine. Several rungs' worst case
moved to another SNR point (rung 3 −18 → noise, rung 12 −14 → −6): their worst cases are flat across the grid, so the
argmax is noise.

## What this does not answer

R-env's second half, the reply-window decode inside the declared turnaround on the slowest supported machine, is a
session measurement. The CM5's (`stack-sim`, 2026-12-07) is the closest: its replies come 0.4–0.9 s later than the
bench-b's, with no collision. A `stack-sim` session with x86-box as one station was not run: the medium and the
stations would share the jump host the bench reaches the stations through.
