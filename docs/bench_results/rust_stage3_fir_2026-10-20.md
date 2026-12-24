# Rust port, Stage 3 (first piece): the receive matched filter within 1e-15, 1.5x (2026-10-20)

Dated record; not edited after the fact. Evidence class `sim` (laptop, Apple M2 Max, one thread). Owner 2026-10-20:
port parts already determined stable ([`DECISIONS.md`](../DECISIONS.md)). The front end is the PRD's Stage 3
([`prd_rust_port.md`](../reference/prd_rust_port.md) §6); this is its matched filter only, `modem.passband.rx_convolve`
(complex baseband against the 481-tap RRC, overlap-add FFT above 4096 samples, unchanged since 2026-09-30).

**Built.** `rust/crates/fractor_modem/src/fir.rs`, `rx_convolve`: the same switch (direct below 4096 samples or 32 taps),
overlap-add with `rustfft` above it. Vectors (`rust/tools/dump_fir_vectors.py`, `rust/vectors/fir/`, 808 kB): the three
matched-filter calls of a noisy rung-8 decode on the deployable path, each sliced to 8192 samples.

**The gate** (Tier 2: an FFT reorders the sum): `cargo test --release`, every call within 1e-12 relative; measured
8.6e-16 … 9.5e-16. A unit test also pins the FFT path against the direct sum on a 5000-sample input.

**The ratio** (median of 51): Rust 150–153 µs against Python's 212–245 µs on two calls (about 1.5×); the third call ran
389 µs in Rust, the FFT plans being rebuilt on every call (`FftPlanner` per call), which caching would remove. Both
sides already run an FFT, so a large gain was not expected; the Stage 0 profile's matched-filter share predates the
2026-09-29 FFT pass.

Not done: downconversion, Schmidl–Cox, fine timing, CFO search (the rest of Stage 3); plan caching; any binding.
