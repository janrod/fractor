# S4, the static certificate on either test: every falsifier holds on `stack-sim`, and the bench's static path certifies in-sample (2026-12-10, `stack-sim`)

Dated record; not edited after the fact. Step 1e of the fast-fading top rung
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §6; owner 2026-12-09, "keep going through the night").
SF4, SW4 and T1–T3 were committed on `main` before the build (`db026a12`). Research, not for `main`:
`research/fast-fading-top` `d7155153`. Why S4 exists: on the bench's own Doppler dumps
([SB](fast_fading_sb_bench_dumps_2026-12-09.md)), S3's F test certified 38.7% of static burst pairs. A real
transmitter's frame power wanders a few tenths of a dB inside one key-down, and the F test calls that significant.
S2's size bar (frame-power spread ≤ 1.0 dB) passes such bursts, but fired on `stack-sim` on rung 0's short, noisy
frames, where the F test passes. S4 passes a window on either test, with both parameters as registered for S2 and S3.
Two passing windows in a row still certify the path.

## The runs, and their checks

Lockstep on the Mac mini, worktree `~/Dev/fm-fft4`, the same station configuration as S3's worktree. Two arms, each
on Step 1b's 51 cells plus WGN 0, 5, 10 and 15 on seeds 2–4, 63 runs:

* S4 with B1: B1 in rung 12's slot, `FRACTOR_FFT_STATIC_HZ=0.02`, `FRACTOR_FFT_STATIC_F=3.0`,
  `FRACTOR_FFT_STATIC_SPREAD_DB=1.0`, `FRACTOR_FFT_STATIC_EITHER=1`.
* S4 on `main`'s ladder: the same without B1.

All 126 runs exited cleanly, and none hit the `rigctld` start fault. Scored by `tools/score1e.py` into
`step1e_scores.txt`.

## Every falsifier holds

| falsifier | bar | result |
|---|---|---|
| SF4 | every MPG and MPP run identical to S3 on the same ladder | 44 of 44 with B1, 44 of 44 on `main`'s ladder |
| SW4 | every WGN cell, seeds summed, ≥ 0.98× S3 on the same ladder | holds: 1.000× on six cells, 1.033× at WGN 10, on both ladders |
| T1 | MPP 15 and 20, seeds 1–4 summed, ≥ 1.15× `main` | 1.259× and 1.173× |
| T2 | no cell under 0.95× `main` | lowest 1.000× |
| T3 | every run bit-exact and valid | 63 of 63 (S4 with B1) |

S4 with B1 against `main`, on-air bytes (seeds 1–4 summed where run):

| | WGN 30 | 20 | 15 | 10 | 5 | 0 | MPG 20 | 15 | 10 | MPP 20 | 15 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S4 with B1 | 1.003 | 1.002 | 1.315 | 1.833 | 1.085 | 1.122 | 1.104 | 1.228 | 1.140 | 1.173 | 1.259 | 1.006 |
| S3 with B1 | 1.003 | 1.002 | 1.315 | 1.775 | 1.085 | 1.122 | 1.104 | 1.228 | 1.140 | 1.173 | 1.259 | 1.006 |

The one difference is WGN 10 seed 4 (1.146× S3). There both rung-13 windows passed on the size bar and the session
stepped up to rung 0 at 62 s; S3 waited two more windows, until 96 s. S4 carries S3's losing seed unchanged (WGN 0
seed 3, 0.640× `main`, the rung-11 bet traced in [Step 1d](fast_fading_step1d_2026-12-09.md)).

## The bench, in-sample

On the same 183 bench bursts as SB, a window test certifies the following share of bursts and pairs. These numbers
suggested S4, so they are reported and do not count as its evidence.

| test | bursts passing | burst pairs certified |
|---|---|---|
| S3, F ≤ 3.0 | 59.6% | 38.7% (12 of 31) |
| S2, spread ≤ 1.0 dB | 83.6% | 80.6% (25 of 31) |
| S4, either | 84.7% | 80.6% (25 of 31) |

Thirty-one pairs is a small sample.

## What this does not show

* Out-of-sample evidence on a real static path needs new bench sessions with the dump on (`RF-bench`, the owner's
  radios).
* Safety on a real fading path needs sky sessions with the dump. On `stack-sim` neither test certified a Watterson
  fade that changed a session (SF2, SF3 and SF4 hold), but real HF carries the transmitter's wander and fading
  together.
* T4 and T5 are not re-run for S4. T4s held for S3 with B1, and S4 adds one comparison per window.

## Where the evidence lives

`~/fractor-bench-data/2026-12-09_fft/` on the Mac mini: `c1_s4/`, `c1_s4main/`, `step1e.zsh`, `step1e_scores.txt`,
`tools/score1e.py`; the bench replay `~/fractor-bench-data/2026-12-09_fft_sb/s4bench.py` and `s4bench.txt` on the
laptop.
