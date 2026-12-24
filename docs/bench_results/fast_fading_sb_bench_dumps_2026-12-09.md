# S3's static test on the bench's own Doppler dumps: SB fires, the transmitter's key-down wander reads as fading (2026-12-09 night, `RF-bench` replay)

Dated record; not edited after the fact. The first check of the fast-fading PRD's static test off the simulator
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §6, Step 1d; owner 2026-12-09, "keep going through the
night"). SB was committed on `main` before the analysis (`852d1226`). S3 with B1 held every falsifier on `stack-sim`
([Step 1d](fast_fading_step1d_2026-12-09.md), [T4s](fast_fading_t4s_r11cliff_2026-12-09.md)). Its static certificate
was calibrated on `stack-sim`'s white noise, where 97.7% of WGN window pairs pass.

## The data, and its checks

Every 2p tracker-input dump (`*_dopsnaps_*.npz`, `scripts/stations/station_v0_03.py` `_dump_doppler_record`) under
the laptop's dated bench directories from 2026-11-21 to 2026-12-07. That is 561 dumps from 165 station directories:
two real rigs (IC-7300 and FTX-1F) into dummy loads, a static RF path with a real transmitter, AGC and sound card.
The analysis (`~/fractor-bench-data/2026-12-09_fft_sb/sb.py`) mirrors the research code (`research/fast-fading-top`
`29e9a534`, `own_doppler_close_window`):

* per-snapshot power is the sum of |h|² over taps;
* frames of fewer than 2 snapshots are dropped, and a burst needs at least 2 frames;
* F = MSB / MSW.

Dumps are cumulative, so each burst is scored once, identified by a hash of its snapshots. Consecutive scored bursts
of one station directory are paired. 581 bursts held a single coherent frame and were skipped. The 183 scored bursts
are all from the responder side, from seven bench days.

## SB fires

| | bench (`RF-bench` replay) | bar |
|---|---|---|
| bursts with F ≤ 3.0 | 59.6% (109 of 183) | — |
| burst pairs both ≤ 3.0 | 38.7% (12 of 31) | ≥ 80% |
| median F | 1.72 | ≤ 2.0 |

On the pairs clause, **SB fires.** The median clause holds. Fired, this means S3's price would reach a static bench
path in about two windows of five. It is a lost gain: an uncertified window is priced on the `good` row, as on `main`.

## The trace: the transmitter wanders inside one key-down

The high-F bursts carry real power movement between frames. Their within-frame snapshot scatter is small (coefficient
of variation 0.09–0.34), so the test calls the movement significant. Some examples, as frame-mean power relative to
the burst mean:

| F | frames × snapshots | frame-mean power in frame order, dB | session |
|---|---|---|---|
| 86.5 | 7 × 42 | +0.83 +0.74 +0.12 −0.40 −0.48 −0.48 −0.58 | 2026-11-22 s250 |
| 56.7 | 9 × 42 | +2.74 +0.23 −0.49 −0.59 −1.59 −1.17 −1.32 −1.10 +1.24 | 2026-11-28 s312 |
| 28.8 | 25 × 15 | −0.66 −0.59 −0.46 −0.70 … (spread 1.41 dB) | 2026-11-21 s239 |
| 26.1 | 6 × 42 | +0.28 +0.26 +0.31 −0.46 −0.50 +0.03 | 2026-11-22 s264 |
| 8.5 | 9 × 42 | −0.14 −0.48 +0.17 +0.07 −0.13 −0.21 +0.14 +0.28 +0.23 | 2026-11-29 s345 |
| 1.6 | 6 × 42 | +0.00 +0.05 +0.10 −0.00 +0.00 −0.16 | 2026-11-22 s248 |

Three patterns: a smooth sag over the key-down (s250), a step (s264), and a sag with a recovery (s312). These are the
transmitter's key-down power and the receive chain, not the path. 2p measured the same thing on the complex Doppler
estimator: a static bench path read 0.15–0.5 Hz ([record](b1c_bench_2026-11-21.md)). Across the 183 bursts the
max-to-min spread of frame-mean power has a median of 0.47 dB, p75 0.83 dB and p95 1.54 dB. 83.6% are within 1.0 dB.

`stack-sim`'s WGN path has a constant transmit level, so its frames differ only by estimation noise and F sits near 1.
The F test asks whether frames differ at all, beyond noise. At the bench's SNR a real transmitter always differs, by a
few tenths of a dB.

## What follows, and what does not

* S3's measured WGN gains (WGN 10 1.775×, `stack-sim`) are an upper bound for a real static path. On this evidence
  the certificate would form on well under half the bench's windows. How much goodput that leaves is unmeasured.
* SB says nothing about safety on a fading path: no sky session has flown with the dump since it landed.
* A test on the size of the movement would pass 83.6% of these bursts at a 1 dB bar, against 59.6% for the F test.
  S2 used that bar and fired on `stack-sim` (SW): rung 0's 7–8-snapshot frames read 1.7–2.9 dB from estimation noise
  alone, where F stays small. Certifying when either test passes may serve both. That is a hypothesis, and these
  bench numbers are in-sample for it: they would not count as its evidence.

## Where the evidence lives

`~/fractor-bench-data/2026-12-09_fft_sb/` on the laptop: `sb.py`, `sb.txt`, `trace.py`; the dumps under
`~/fractor-bench-data/2026-11-2*_bench/` and `2026-12-0*_*/`.
