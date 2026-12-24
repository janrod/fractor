# N4 lever (b) Step 1: longer codewords through the station chain (2026-10-10)

Dated record; not edited after the fact. Evidence class `passband-sim`: the station chain with the
station's T/2 receiver and today's defaults (`scripts/run_g1_chain_diversity.py`), 128 paired blocks
per cell, cells `results/g1_chain_2026-10-10/` (git-ignored). PRD
[`prd_g1_path_2026-10-07.md`](../reference/prd_g1_path_2026-10-07.md) §4(b)/§6; Step 0 (genie-timed
baseband) is [`g1_long_codeword_2026-10-07.md`](g1_long_codeword_2026-10-07.md). Top goal 1
(owner, 2026-10-10).

## Arms

The shipped code, and the same-construction QC-LDPC at 4× (n = 7776) and 8× (n = 15552), same rate,
pilots, modulation, turbo passes and decoder budget, injected in-process (never on the wire), on
rung 4 (QPSK r1/2), rung 0 (16-QAM r3/4) and the 64-QAM r5/6 candidate
([`qam_top_2026-10-10.md`](qam_top_2026-10-10.md)). Every arm decoded 4/4 at +30 dB AWGN first.

## FER ≤ 0.10 crossings (dB@4k, sustained, log-interpolated)

| rung | channel | shipped | 4× | 8× |
|---|---|---|---|---|
| 4 | `good` (0.5 ms / 0.1 Hz) | +6.42 | +5.50 (−0.92) | **+4.44 (−1.98)** |
| 4 | `moderate` (1 ms / 0.5 Hz) | +4.86 | +3.54 (−1.32) | **+3.24 (−1.62)** |
| 0 | `good` | +16.53 | +16.75 (+0.22) | +16.38 (−0.15) |
| 0 | `moderate` | +16.53 | +15.52 (−1.01) | **+14.97 (−1.56)** |
| 64-QAM r5/6 | `good` / `moderate` | none to +29 | none (floor 0.15 / 0.22) | none (floor 0.11 / 0.20) |

Frame airtime (one frame, preamble excluded): rung 4 0.59 → 2.23 → 4.41 s; rung 0 0.32 → 1.13 →
2.23 s; 64-QAM 0.22 → 0.77 → 1.49 s. Receive CPU per information bit 0.83–1.10× shipped.

## Against the falsifiers (written 2026-10-07)

* **"No span gains ≥ 1.0 dB on `good`"**: does not fire for rung 4 (8× −1.98 dB; Step 0's
  baseband 4× read only +0.16 there); fires for rung 0 (no gain on `good` at either length).
* **"Chain gain < half the baseband gain"** (`moderate`, 4×): does not fire — rung 4 1.32 of 1.40
  (94%), rung 0 1.01 of 1.46 (69%).
* Against the PRD §5 drops needed for 30% of Shannon (`info_bps`, `moderate`): rung 4 needs 1.6 dB
  (8× gives 1.62), rung 0 needs 0.9 (4× gives 1.01).

## The 64-QAM floor is not reachable by one codeword

Even the 8× codeword (1.5 s) leaves 64-QAM r5/6 at FER 0.11–0.16 on `good` and 0.20–0.24 on
`moderate` at +26…+29 dB. At 0.1–0.5 Hz a fade lasts seconds, so a frame of any length the 15 s
cap allows mostly sees one fade: the floor is flat-fade outage below 64-QAM r5/6's threshold, not
too few fades per codeword. Lower code rate (r2/3 read 0.05 on `good`) or diversity across frames
(an interleaver over a burst, untested) are what could reach it. This corrects the reading in
`qam_top_2026-10-10.md`, which named longer codewords as the lever.

## Cost of the lever (unchanged from the PRD)

A longer codeword changes `k`, so it is a ladder and wire change, and a lost frame costs 4–8× the
airtime. Receive latency per frame grows with it, against the reply-window decode.
