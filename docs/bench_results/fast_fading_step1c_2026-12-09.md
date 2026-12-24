# B1's T2, two fixes and a static test: G holds, and B1 with the ANOVA static test holds everything (2026-12-09, `stack-sim`)

Dated record; not edited after the fact. Step 1c, 1c′ and 1c″ of the fast-fading top rung
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §6; owner 2026-12-09: "Test both first?", "Build the
power-spread static test", "Go on S3, write the falsifiers first"). Each step's falsifiers were committed on `main`
before its run (`e89f36c8`, `6284b94c`, `3ca5f83c`). Research, not for `main`: `research/fast-fading-top` `3dccdb89`
(S, G), `86d2fa11` (S2), `29e9a534` (S3). Step 1b ([record](fast_fading_step1b_2026-12-09.md)) put B1 (PACTOR-4's
pilot geometry on rung 12's frame, 3218 bps) in rung 12's slot and fired T2 on WGN 20 (0.916×): at a measured 0 Hz
every coherent rung is priced on its `good` row, where B1 outranks rung 0.

## The runs, and their checks

Step 1b's 51 cells, lockstep, on the Mac mini against the same `main` runs, one machine and one station
configuration. Each arm from its own worktree. On-air bytes, as G1's grid. Two runs of about 330 never started:
the Hamlib Dummy `rigctld` exited on start (rc=1, no message) under four parallel lockstep runs; both were set aside
as void and re-run. It reproduces off the harness: 1 of 480 `HamlibRig.start` calls, 16 at a time, on the laptop.
The free-port race it first suggested is refuted: `rigctld` 4.7.2 runs on a port another socket holds, and two of
them share one port. The cause is untraced. Differences of under
0.1 s in a span or a timestamp, and a CPU-triggered forensic dump, appear between arms that cannot differ (B1 against
`main` at MPP 5 seed 3, G against `main` at MPG −5), and are counted as harness jitter.

## The arms

| arm | change | T1 MPP 15 / 20 | T2 | T3 | its own falsifier |
|---|---|---|---|---|---|
| G | B1 only where the Doppler is unknown or above 0.15 Hz; rung 12 below | 1.259 / 1.173× | holds | holds | GF holds: 26 of 26 MPP cells identical to B1 |
| S | B1, and the AWGN price at a measured Doppler ≤ 0.02 Hz | 1.259 / 1.173× | fires: MPG 10 0.896×, MPG 5 0.948× | holds | SF fires: 10 of 43 fading cells differ |
| S2 on `main`'s ladder | S's price behind a power-spread test (≤ 1.0 dB, two windows) | — | — | holds | SF2 holds (44 of 44 identical); SW fires: WGN 10 0.844×, WGN 5 0.929× of S |
| S2 | the same with B1 | 1.259 / 1.173× | holds | holds | SF2 holds (MPP 10 seed 2 re-run after a void start) |
| S3 on `main`'s ladder | S's price behind an ANOVA F test (F ≤ 3.0, two windows) | — | holds | holds | SW3 holds (every WGN cell ≥ 0.982× S); SF3 holds (43 of 44 identical, one span jitter) |
| S3 | the same with B1 | 1.259 / 1.173× | holds | holds | SF3 holds (43 of 44 identical to B1, one span jitter) |

S3 with B1, on-air bytes against `main` (seed 1; MPG and MPP 5–20 seeds 1–4 summed):

| | WGN 30 | 20 | 15 | 10 | 5 | 0 | MPG 20 | 15 | 10 | MPP 20 | 15 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S3 with B1 | 1.003 | 1.002 | 1.314 | 1.769 | 1.101 | 1.314 | 1.104 | 1.228 | 1.140 | 1.173 | 1.259 | 1.006 |
| G | 1.003 | 1.002 | 1.106 | 1.000 | 1.000 | 1.000 | 1.030 | 1.085 | 1.001 | 1.173 | 1.259 | 1.006 |
| B1 alone (Step 1b) | 1.003 | 0.916 | 1.203 | 1.000 | 1.000 | 1.000 | 1.104 | 1.228 | 1.140 | 1.173 | 1.259 | 1.006 |

Every other cell 1.000×; the 3 kB MPP cells 1.068–1.069× in all three.

## What each step found

* **B1 with S3 dominates.** It keeps all of B1's gain on fading, where the test never certified a path, and on a
  certified static path it prices rung 0 on its AWGN row, so WGN 20 steps up to rung 0 as `main` does (1.002×). G
  fixes WGN 20 too, by keeping B1 off slow fading, and gives up MPG's gain to do it.

* **G is the fix that holds.** WGN 20 returns to 1.002×, MPP keeps B1's gain (1.259× and 1.173×), and WGN 15 gains
  1.106× because B1 flies there before D2 has a reading. It gives up most of B1's slow-fading gain: MPG 20, 15 and 10
  read 1.030, 1.085 and 1.001× summed (B1 alone 1.104, 1.228, 1.140×), because MPG reads below 0.15 Hz and flies
  rung 12. On seed 1 alone MPG 10 reads 0.905× and MPG 15 0.979×.
* **A Doppler threshold is not a static test.** D2 reads 0.0–0.02 Hz inside slow fades on MPG (MPG 10 seed 3: 0.0 Hz
  twice and 0.02 Hz 14 times), so S priced fading bursts on the AWGN row and lost them (MPG 10 seed 3 delivered in
  921 s against 289 s). The premise that MPG reads 0.08–0.10 Hz came from one cell.
* **The static price is the larger WGN lever.** S on `main`'s ladder, where the path really is static: WGN 10
  1.801×, WGN 0 1.314×, WGN 5 1.101×, WGN 15 1.057×; WGN 20 and 30 unchanged (they reach rung 0 already, after
  about 38 s on rung 12 waiting for D2). That is the upper bound for a perfect static test, on seed 1.
* **A fixed power-spread bar does not transfer across rungs.** The 1.0 dB bar was read off `main`'s dumps (WGN at
  most 0.72 dB per burst, fading at most 1 dB in 1.1–1.7% of bursts). It never certified a fading path (44 of 44
  fading cells identical to `main`). But once the static price moved a WGN session onto rung 0, rung 0's frames,
  with 7–8 channel snapshots each against rung 12's 42, read 1.7–2.9 dB of spread from estimation noise alone, the
  certificate dropped, and the session swung between rung 0 and rung 12.
* **The F ratio calibrates itself.** Within a window, the per-snapshot channel power grouped by frame: on a static path
  the between-frame and within-frame mean squares both measure estimation noise and F sits near 1 on any rung (WGN at
  most 3.4 on long frames, 1.2 on rung 0's); fading reads a median 5–54. Two windows in a row at F ≤ 3.0 pass 97.7%
  of WGN pairs and 1.5% / 1.1% of MPG / MPP pairs, in-sample on the dumps it was chosen from. In the sessions it
  held: at WGN 10 S3 keeps rung 0 from 50 s to 138 s where S2 kept swinging back to rung 12 (65 s, 113 s), and no fading cell of
  either S3 arm moved.
* **What is not shown.** WGN is seed 1 only (Step 1d runs seeds 2–4). No sky path is static, so on air the static
  price would fire on the bench's dummy loads and rarely elsewhere: its G1 value is the grid's WGN cells. The F test
  has not met real HF noise, impulsive interference or a receiver AGC, any of which could move per-frame power on a
  static path. Nothing here is on air, and B1's T5 (the CM5) is not run.

Data: the mini `~/fractor-bench-data/2026-12-09_fft/` `c1_g`, `c1_s`, `c1_smain`, `c1_s2main`, `c1_s2`, `c1_s3main`,
`c1_s3`, the void runs kept as `void_rigctld_*`; scores `step1c_scores.txt`, `step1c3_scores.txt`; the offline
scripts in `tools/` (`pspread.py`, `fstat.py`, `fpair.py`, `sf.py`).
