# Rust port, Stage 2: the T/2 equalizer matches the reference to 4e-13, 3.5x faster via Woodbury (2026-10-20)

Dated record; not edited after the fact. Evidence class `sim` (laptop, Apple M2 Max, one thread). Owner 2026-10-20:
port parts already determined stable ([`DECISIONS.md`](../DECISIONS.md)); follows
[`rust_stage1_bp_2026-10-20.md`](rust_stage1_bp_2026-10-20.md). Stage 2 of
[`prd_rust_port.md`](../reference/prd_rust_port.md) §6, the equalizer, on the T/2 path the station runs by default.

**Why this part.** `modem/turbo_eq_fs.py` last changed 2026-09-29 (the batched-solve speed pass); the R-eq work since
changed its arguments (`half_window`, `tap_lead`), not its algorithm. Equalizer plus channel fit were 47–60% of
coherent receive CPU in the 2026-10-12 laptop profile. Ported: `equalize_time_varying_fs` on the path every
coherent rung runs (`modem.turbo_qam_fs`: soft-symbol priors, `return_estimate=True`). Not ported: the BPSK `tanh`
prior path of `modem.turbo_link`, the LLR output, the channel fit.

**Vectors.** `rust/tools/dump_eq_vectors.py` records the equalizer's real arguments during noisy two-path decodes of
rungs 8, 22, 24 and 27 (`RungLink(r, frac_spaced=True)`; 1.1 ms second path at 0.5), slices each call to 600
symbols, stores inputs as complex64, and recomputes the reference on exactly those inputs: 9 cases, half-windows 14
and 20, tap leads 0 / 1 / 2 (leads 1 and 2 applied to the recorded rung-8 and rung-24 inputs), one later-iteration
call with non-zero priors (rung 27). 796 kB in `rust/vectors/eq/`.

**The gate** (PRD §5.2 Tier 2: LAPACK and BLAS reassociate sums, so tolerance, not bit equality). `cargo test --release`
in `rust/crates/fractor_modem`: x̂ and μ within 1e-9 relative of the reference and zero hard-decision flips on every
case.

| implementation of the per-block MMSE design | worst relative error, x̂ / μ | decision flips | speed vs Python (median, 9 calls) |
|---|---|---|---|
| dense H·Hᴴ, rows×rows Cholesky | 6.1e-14 / 6.7e-16 | 0 | **0.31× (slower)** |
| block-Toeplitz H·Hᴴ from four tap correlations | 6.1e-14 / 6.7e-16 | 0 | 1.25× |
| **Woodbury: a cols×cols system, `A = HᴴH + (c/vbar)·I`** | **2.6e-13 / 3.7e-13** (rung 27, σ² 0.0013) | **0** | **3.46× (3.1–4.0×)** |

The first port lost to NumPy: the reference's one stacked LAPACK solve and BLAS products beat a naive scalar dense
product. Two exact reformulations recovered it. Each row of the stacked channel holds only L taps, so H·Hᴴ is
block-Toeplitz. And since H has fewer columns (nf + L − 1 = 46 at half-window 20) than rows (82), Woodbury's identity
solves the design through the smaller system: (c·I + vbar·H·Hᴴ)⁻¹·s = (s − H·A⁻¹·Hᴴ·s)/c. Its cancellation cost is the
error growth at high SNR (2.6e-13 on rung 27), four orders inside the gate.

**A note for the Python reference.** Woodbury is algebra, not Rust: the same reformulation would cut the reference's
per-block solve from rows×rows to cols×cols. Not done here; if applied it changes the reference these vectors pin
(within ~1e-13), so it needs the vectors regenerated and a decision check over the validation corpus, as the
2026-09-29 batched-solve pass had.

Not shown: a Pi figure, the whole turbo iteration (equalizer + demap + decoder) in Rust, any binding.
