# B1's static price on four seeds, and G with S3: the seeds hold, the combination holds and is worse than S3 alone (2026-12-09, `stack-sim`)

Dated record; not edited after the fact. Step 1d of the fast-fading top rung
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §6; owner 2026-12-09, "keep going through the night").
The falsifiers SD1–SD4 were committed on `main` before the runs (`fdaa02b2`); SD1b was added to the PRD at 22:35 and
committed in `e0d7bde0` at 22:36, before its runs. Research, not for `main`: `research/fast-fading-top` `29e9a534`
(S3, and G with `FRACTOR_FFT_GATED=1`). Step 1c ([record](fast_fading_step1c_2026-12-09.md)) left two questions:
the WGN gains rested on seed 1 alone, and the form worth landing might join G (B1 only above 0.15 Hz) with S3 (the
AWGN price behind an ANOVA F test of per-snapshot channel power).

## The runs, and their checks

Lockstep on the Mac mini against the same `main` runs, one machine and one station configuration, on-air bytes as G1's
grid. Summed means the sum of goodput to delivery over seeds 1–4, which is the ratio of total delivery time because
every seed carries the same payload. 87 runs: 24 for SD1 (`main` and S3 on `main`'s ladder at WGN 0, 5, 10 and 15,
seeds 2–4), 12 for SD1b (S3 with B1 at the same cells and seeds), 51 for GS3. All 87 are bit-exact and valid; no
`rigctld` start fault this time.

One driver incident: I edited `step1d.zsh` while its seeds phase was running. zsh read the changed file mid-run,
wrote a false `done` into the GS3 log at 22:41:18, then stopped on a parse error, so the SD1b seeds started alongside
GS3 instead of after it. Lockstep runs are deterministic per machine and configuration, and both phases shared the
driver's four-run gate, so no result changed. Completion was judged by counting exits (51 of 51) and summaries (12 of
12), not by the marker.

## SD1 and SD1b, the seeds: hold

| cell (dB@3k) | S3 on `main`'s ladder, summed | per seed 1 / 2 / 3 / 4 | S3 with B1, summed | per seed 1 / 2 / 3 / 4 |
|---|---|---|---|---|
| WGN 15 | 1.251× | 1.057 / 1.318 / 1.316 / 1.315 | 1.315× | 1.314 / 1.319 / 1.315 / 1.314 |
| WGN 10 | 1.775× | 1.769 / 1.784 / 2.027 / 1.550 | 1.775× | 1.769 / 1.784 / 2.027 / 1.550 |
| WGN 5 | 1.085× | 1.101 / 1.033 / 1.101 / 1.103 | 1.085× | 1.101 / 1.033 / 1.101 / 1.103 |
| WGN 0 | 1.122× | 1.314 / 1.542 / **0.640** / 1.011 | 1.122× | 1.314 / 1.542 / **0.640** / 1.011 |

Every cell holds its bar (≥ 1.00× `main`, summed). Below WGN 15 the two arms are identical: B1 does not fly there.

**The one losing seed, traced (WGN 0 seed 3, 0.640×).** The two arms run identically until 53 s. After the window
closing at 53 s (−2.21 dB@4k) S3 moves to rung 3 on its AWGN row, and four rung-3 bursts deliver 9 of 9 frames each; `main` stays on rung
10 until 156 s. At 117.9 s the data receiver reads −0.67 dB@4k and commands rung 11. The true SNR is −1.25 dB@4k.
Rung 11's AWGN chain row reads FER 1.0 at −2 dB and 0.0195 at 0 dB, and the selector interpolates linearly across that
cliff, so its price swings sharply with the reading: at −0.67 dB rung 11 prices 432 bps against rung 3's 581, at
−0.5 dB 620 bps. Both rung-11 bursts were lost (3 frames each, nothing decoded), and the two ceilings that followed
cost about 70 s before rung 10 resumed at 207 s. Delivery took 301.8 s against `main`'s 193.2 s (34 key-downs against
28). `main` never prices rung 11 here: on the `good` row it reads 0.57 at 0 dB.

This is a near-floor price on a steep row sampled every 2 dB, fed by a report about 0.6 dB high. It over-values the
rung, the opposite direction to C-turn (2026-10-12), which found the price under-values a rung near its floor. It is
reported, not counted as a firing, because SD1 is judged on the seed sum. On a static path the AWGN row makes every coherent rung's floor a cliff, so S3 makes
this bet wherever a report lands just above one.

## GS3, G and S3 together: SD2, SD3 and SD4 hold

**SD2 (T1–T3 against `main`).** T1 holds: MPP 15 1.259×, MPP 20 1.173× (the 60 kB cells, seeds 1–4 summed). T2
holds: the lowest cell is 1.000×. T3 holds: 51 of 51 bit-exact and valid. My first scoring read T1 on the 3 kB
short-payload cells (MPP 15 and 20, `_3k`), at 1.068× and 1.069×. T1 names the 60 kB cells, and the 3 kB cells
read the same in every arm, B1 alone included.

**SD3 (each WGN cell ≥ 0.97× the better of G and S3 on `main`'s ladder, seed 1).** Holds: 1.000× on six cells and
1.188× at WGN 15, where B1 adds to S3's price.

**SD4 (each fading cell, seeds summed, ≥ 0.98× G).** Holds: 1.000× on all 14 MPG and MPP cells. GS3 is G on fading.

## What the combination costs: G gives back B1's MPG gain

GS3 equals S3 with B1 on WGN and MPP and falls behind it on MPG, where D2 reads a slow fade as 0–0.02 Hz and G hands
the slot back to rung 12:

| cell (dB@3k), seeds 1–4 summed | S3 with B1 / `main` | GS3 / `main` | GS3 / S3 with B1 |
|---|---|---|---|
| MPG 10 | 1.140× | 1.001× | 0.878× |
| MPG 15 | 1.228× | 1.085× | 0.884× |
| MPG 20 | 1.104× | 1.030× | 0.933× |
| MPP 10 / 15 / 20 | 1.006 / 1.259 / 1.173× | the same | 1.000× |

G was built to fix T2 on WGN 20 (B1 priced on the `good` row at 0 Hz). S3 fixes it there, and keeps B1 where G gives
it up. On this grid S3 with B1, ungated, is the better form.

## Caveats

* `stack-sim`'s WGN is ideal white noise on a static path, which the F test certifies on 97.7% of window pairs. The
  test is unmeasured against real HF noise, rig drift or a transmitter's key-down wander (2p read a static bench path
  at 0.15–0.5 Hz). That needs the bench and the `real-HF` corpus before any landing claim.
* WGN 20, 30 and −5 have seed 1 only. MPG and MPP 0 and −5 have seed 1 only.
* T4 (real time) and T5 (the CM5) are unrun for S3 with B1; B1 alone held T4 at 1.012×.

## Where the evidence lives

`~/fractor-bench-data/2026-12-09_fft/` on the Mac mini: `c1_gs3/`, `c1_s3/wgn*_s{2,3,4}`,
`c1_s3main/wgn*_s{2,3,4}`, `main/wgn*_s{2,3,4}`; scores `step1d_scores.txt` from `tools/score1d.py`; the trace with
`tools/rxev.py` and `tools/aev.py`.
