# Rust port, Stage 2b: the soft symbol and max-log demapper match the reference to 3e-15 (2026-10-20)

Dated record; not edited after the fact. Evidence class `sim` (laptop, Apple M2 Max). Owner 2026-10-20: port parts
already determined stable ([`DECISIONS.md`](../DECISIONS.md)). Follows
[`rust_stage2_eq_2026-10-20.md`](rust_stage2_eq_2026-10-20.md); with the decoder (Stage 1) and the equalizer
(Stage 2), the turbo inner loop's per-iteration kernels are now ported, except the channel fit.

**Why this part, and why not the channel fit.** `modem/constellation.py` has not changed since 2026-09-08. The channel
fit (`modem/turbo_qam_fs._dd_channel_fs`, `modem/turbo_qam._dd_channel`) changed 5 and 8 times this month (lead
memory landed 2026-10-19), so it is not yet stable and is left for later.

**Built.** `rust/crates/fractor_modem/src/cst.rs`: `Constellation::soft_symbol` (the prior-weighted mean and the
conditional residual variance) and `::demap` (max-log BICM-ID, extrinsic). `logaddexp` follows NumPy's own
formulation. Vectors (`rust/tools/dump_cst_vectors.py`, `rust/vectors/cst/`): calls recorded in noisy two-path decodes
on the deployable path, one rung per alphabet (BPSK 8, QPSK 25, 8-PSK 6, 16-QAM 24, 64-QAM 27), with each alphabet's
exact points and labels. First-iteration priors are all zero, so each alphabet also has a derived case, the recorded
observation with random N(0, 4²) priors: 11 soft-symbol and 11 demap cases.

**The gate** (Tier 2; libm `exp` / `ln_1p`, BLAS dot products, `|z − s|²` as a hypot in NumPy): `cargo test --release`.
Every soft-symbol case within 3e-15 absolute (x̄ and v), every demap case within 5.2e-16 relative, and zero LLR sign
flips, on all five alphabets with and without priors.

Not done: a speed ratio (the demapper is not a named hot spot in the 2026-10-12 profile), the channel fit, the
interleaver and puncturer between the kernels, any binding.
