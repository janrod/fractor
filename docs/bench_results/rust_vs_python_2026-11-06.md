# The Rust kernels against tonight's Python: the equalizer is no longer ahead (2026-11-06)

Dated record; not edited after the fact. Evidence class `sim` (laptop, Apple M2 Max, one thread, BLAS pinned,
process time, medians of 21). The Rust kernels ported on 2026-10-20/21 were each measured against the Python of that
date. Tonight's Python changes ([`wsr_algorithms_first_2026-11-06.md`](wsr_algorithms_first_2026-11-06.md)) moved
two of those references, so the ratios are re-measured on the same recorded calls (`rust/vectors/`). The Python side
is `rust/tools/bench_*_python.py` on base `88e0211` and head `2188931`. The Rust side is
`cargo run --release --example bench` in each crate, unchanged since 2026-10-22.

## The T/2 equalizer, per recorded call (µs)

| call | Python base | Python head | Rust (Woodbury, dense LU) | Rust vs head |
|---|---|---|---|---|
| rung 3 | 1396 | 939 | 664 | 1.41× |
| rung 3, lead 1 / 2 | 1423 / 1537 | 916 / 981 | 659 / 639 | 1.39× / 1.54× |
| rung 10 | 1558 | 994 | 963 | 1.03× |
| rung 12 | 2369 | 1209 | 1678 | **0.72× (slower)** |
| rung 12, lead 1 / 2 | 2414 / 2348 | 1242 / 1216 | 1400 / 1300 | 0.89× / 0.94× |
| rung 15, calls 0 / 2 | 2470 / 2383 | 1279 / 1233 | 1302 / 1289 | 0.98× / 0.96× |

The Python equalizer's banded design (the Woodbury system formed from tap correlations and factored by a banded
Cholesky) now matches or beats the Rust port's dense Woodbury solve on the QAM rungs. The Rust port is ahead only on
the BPSK rungs, by 1.0–1.5×.

The banded form's remaining Python cost is call overhead: a column loop of small vector operations over every block.
That is the case native code removes. A Rust port of the banded form should be well ahead again, but that is a
hypothesis, not measured.

## The min-sum LDPC decoder, summed over the recorded decodes per code (ms)

| code | Python base | Python head | Rust | Rust vs head (vs base) |
|---|---|---|---|---|
| 486×1944 (rate 3/4) | 19.63 | 12.29 | 4.16 | 2.95× (4.71×) |
| 972×1944 (rate 1/2) | 20.33 | 12.99 | 5.51 | 2.36× (3.69×) |
| 2592×7776 (rate 2/3, 4×) | 68.96 | 43.05 | 21.75 | 1.98× (3.17×) |
| 3888×7776 (rate 1/2, 4×) | 70.54 | 47.16 | 21.50 | 2.19× (3.28×) |
| 3224×4196 (NR r1/4) | 36.15 | 24.30 | 10.91 | 2.23× (3.31×) |

The decoder's Python fast path is 1.5–1.6× faster than base (the run form). Rust keeps a 2.0–3.0× lead.

## For the owner's Rust decision

- The equalizer port, as built, no longer pays for itself on the rungs that cost the most.
- If the port continues, the banded design is the form to port. Its arithmetic is pinned by
  `modem/tests/test_eq_banded.py` against the dense solve, and the Rust vectors would be regenerated.
- The decoder port still buys about 2×.
- Nothing is wired: the binding (PRD §10) is still open.
