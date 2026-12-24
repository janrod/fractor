# S3 with B1 in real time, and rung 11's AWGN cliff measured at 0.25–0.5 dB (2026-12-09 night, `stack-sim` / `passband-sim`)

Dated record; not edited after the fact. Two checks after Step 1d
([record](fast_fading_step1d_2026-12-09.md)) named S3 with B1 the form worth landing
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §6; owner 2026-12-09, "keep going through the night").
T4s was committed on `main` before its runs (`39b4eca0`). The rung-11 measurement is an instrument run on the chain
harness, so it carries no falsifier.

## T4s: S3 with B1 in real time holds

On the bench-b, held awake (`caffeinate -s`), from `research/fast-fading-top` `29e9a534` with the Step 1c″ station
environment (B1 in slot 12, `FRACTOR_FFT_STATIC_HZ=0.02`, `FRACTOR_FFT_STATIC_F=3.0`). 60 kB, seed 1, each cell
lockstep and then real time:

| cell (dB@3k) | lockstep, bps to delivery | real time | real time / lockstep |
|---|---|---|---|
| WGN 10 (the F test certifies the path and the session steps up to rung 0) | 3603.4 (133.2 s) | 3535.5 (135.8 s) | 0.981× |
| MPP 20 (T4 as written) | 3273.9 (146.6 s) | 3538.1 (135.7 s) | 1.081× |

All four runs are bit-exact and valid, with no late blocks and no underruns. **T4s holds.** The bench-b's lockstep
numbers equal the mini's for both cells (3603.4 and 3273.9). T5 (the CM5) is unrun: `cm5-host.local` does not
resolve tonight.

## Rung 11's AWGN row between its grid points

Step 1d's one losing seed (WGN 0 seed 3, 0.640×) commanded rung 11 at a −0.67 dB@4k report on a −1.25 dB@4k path.
The selector prices that on rung 11's AWGN chain row, which is sampled every 2 dB and interpolated linearly
(`expected_fer`). The question was whether the row or the report misled it. Run on the Mac mini with
`scripts/run_surface_through_chain.py --rungs 11 --channels awgn --arms C`, 256 blocks a point, the row's own seeds:

| SNR dB@4k | −2.0 | −1.5 | −1.25 | −1.0 | −0.5 | 0.0 |
|---|---|---|---|---|---|---|
| measured FER (`passband-sim`) | 1.000 | 0.992 | 0.957 | 0.664 | 0.164 | 0.0195 |
| the row, linearly interpolated | 1.000 | 0.755 | 0.632 | 0.510 | 0.265 | 0.0195 |

The two grid points reproduce the shipped row exactly (1.000 and 0.0195), so the harness matches the one that made
the row. Between them the curve is an S: the straight line is optimistic on the upper half (−1.25 dB: 0.632 against
0.957) and pessimistic on the lower (−0.5 dB: 0.265 against 0.164).

At the operand the selector used, the interpolation was close: about 0.33 measured at −0.67 dB (between −1.0 and
−0.5) against 0.348 priced. The bet lost on the report. It read 0.58 dB above the true SNR, where rung 11's FER is
0.957, and both bursts were lost. `main`'s receiver read the same path from −2.79 to −0.83 dB@4k across that
session's windows, so a +0.6 dB reading is in the report's ordinary scatter. On its AWGN row rung 11's floor is a cliff under 1 dB
wide (FER 0.957 to 0.164 over 0.75 dB); the other coherent rungs' AWGN waterfalls are unmeasured at this resolution.
A point-estimate price on such a cliff takes a bet that the report's scatter loses some of the time.

What this does not show: how often that happens across the grid, or what a price over the report's error would cost
elsewhere. Pricing the expectation over the report's scatter, or a margin at a cliff, is a hypothesis until it is
built and measured. On Step 1d's grid it cost one seed of sixteen WGN runs, and every cell's seed sum holds.

## Where the evidence lives

The bench-b `~/fractor-bench-data/2026-12-09_fft/t4s/` (driver `t4s.zsh`); the mini
`~/fractor-bench-data/2026-12-09_fft/r11cliff/r11.jsonl`.
