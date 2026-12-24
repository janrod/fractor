# The coherent in-burst SNR as the fallback: S6 fires on its tails at both fit orders (2026-11-23 night)

Dated record; not edited after the fact. Evidence class `sim` (the built receiver, step 11, both receive paths; Mac mini,
10 workers, BLAS pinned). PRD [`prd_coherent_inburst_snr_2026-11-23.md`](../reference/prd_coherent_inburst_snr_2026-11-23.md)
§4.2–§4.3; the estimator's earlier record [`inburst_snr_proto_2026-11-23.md`](inburst_snr_proto_2026-11-23.md).
Data `results/inburst_snr_2026-11-23/` (untracked): `truth_t2_s9-16`, `s6_t{1,2}_s17-24`, `q_s{1,6}_t{1,2}_s25-32`.

## Which estimate is right where both exist (per-frame truth, seeds 9–16, T/2)

The frame's true SNR comes from the same channel realization rerun with no noise (`--truth`; on AWGN it matches the
gap estimate within 0.01 dB). The gap estimate reads −0.03…+0.08 dB of truth at the median, p90 ≤ 0.26 dB, on every
coherent rung and channel; the first-order in-burst estimate −0.17…+0.41, p90 ≤ 0.92; the gap is closer on 25 of 27
fading cells. Hence the design of §4.2: the gap estimate wherever its gap exists, the in-burst value only where the
gap rule withholds one (owner 2026-11-23).

## S6, the fallback's falsifier (frames with 10 ms before the preamble; in-burst − truth, median ±0.5 dB, p90 ≤ 1.0 dB)

| fit | seeds | path | frames | gap reported | medians | worst p90 | cells failing |
|---|---|---|---|---|---|---|---|
| first order (value + slope) | 17–24 | T/2 | 1581 | 0 | −0.46…+0.27 | 1.31 | rung 0 `moderate` 1.09, rung 0 `poor` 1.31, rung 3 `poor` 1.14 |
| first order | 17–24 | symbol-spaced | 1602 | 0 | −0.38…+0.23 | 1.14 | rung 0 `moderate` 1.09, rung 3 `poor` 1.14 |
| second order (+ curvature, §4.3) | 25–32 | T/2 | 1555 | 0 | −0.10…+0.45 | 1.24 | rung 0 `moderate` 1.04, rung 0 `poor` 1.24 |
| second order | 25–32 | symbol-spaced | 1557 | 0 | −0.10…+0.45 | 1.04 | rung 0 `moderate` 1.04 |

S1 holds for the second order on seeds 25–32 (AWGN, full gap: medians +0.00…+0.13 dB, p90 ≤ 0.39 dB, both paths).
**S6 fires at both orders**, on the tails only (every median within ±0.5 dB): the residual model error on `poor` and
`moderate` at rung 0. The second order narrows it (rung 3 `poor` passes; rung 0 1.04–1.24 against 1.09–1.31), but the
seeds differ, so the comparison is not paired.

## What follows

Per §4.3 as registered, the fallback stays the first-order fit (`INBURST_FIT_ORDER = 1` on the candidate) with S6
recorded as fired. The choices for the owner: accept the first-order fallback with S6 fired (one frame in ten off by
1.1–1.3 dB on fast fading at rung 0, where today's receiver reports nothing); take the second order (narrower tails,
S1 holds, a paired re-run first); or a conservative fallback (a margin so its errors fall low).
