# The Rust equalizer on the banded solve: ahead of the faster Python again, 1.8–2.4× (2026-11-06)

Dated record; not edited after the fact. Evidence class `sim` (laptop, Apple M2 Max, one thread, medians of 21 per
recorded call, `cargo run --release --example bench`). It follows
[`rust_vs_python_2026-11-06.md`](rust_vs_python_2026-11-06.md): tonight's banded Python equalizer had caught the
Rust port's dense Woodbury solve on the QAM rungs.

**The change** (`rust/crates/fractor_modem/src/lib.rs`):

- **`solve_hpd_banded`.** The Woodbury system `A = HᴴH + (c/v̄)·I` has bandwidth L − 1. A Cholesky factor of a
  banded matrix has no fill-in outside the band, so restricting the factorisation and both substitutions to the band
  drops only exact zeros. A unit test asserts the banded solve equals the dense one to the bit, on five
  geometries including bandwidth 0 and 1.
- **The application loop on zero-padded streams** instead of a bounds-tested lookup per tap: the same terms, in
  the same order.

The golden gate (every recorded call within 1e-9 of the reference, no decision flips) passes, and all 10 crate
tests pass.

| recorded call | Rust before | Rust banded | Python head (banded, tonight) | Rust banded vs Python head |
|---|---|---|---|---|
| rung 3 (leads 0 / 1 / 2) | 664 / 659 / 639 µs | 390 / 393 / 379 µs | 939 / 916 / 981 µs | 2.3–2.6× |
| rung 10 | 963 µs | 417 µs | 994 µs | 2.4× |
| rung 12 (leads 0 / 1 / 2) | 1678 / 1400 / 1300 µs | 668 / 653 / 640 µs | 1209 / 1242 / 1216 µs | 1.8–1.9× |
| rung 15 (calls 0 / 2) | 1302 / 1289 µs | 631 / 639 µs | 1279 / 1233 µs | 1.9–2.0× |

"Rust banded" is the third of three passes; the second agrees within 2%. Against the Python of 2026-10-20 (base
`88e0211`), the Rust equalizer is now 3.6× on rung 3, 3.5× on rung 12 and 3.9× on rung 15.

Not done:

- the per-block formation of `A` from the tap correlations (O(cols·L) instead of O(nf·L²));
- any binding;
- a Pi figure.
