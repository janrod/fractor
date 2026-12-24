# Rust port, Stage 3 (second piece): the preamble detector, timing exact and CFO exact (2026-10-20)

Dated record; not edited after the fact. Evidence class `sim` (laptop, Apple M2 Max). Owner 2026-10-20: port parts
already determined stable ([`DECISIONS.md`](../DECISIONS.md)). Follows
[`rust_stage3_fir_2026-10-20.md`](rust_stage3_fir_2026-10-20.md).

**The part.** `modem.acquisition.estimate_cfo_timing` (unchanged since 2026-09-28): Schmidl–Cox timing and CFO on the
repeated preamble, the energy gate (`peak`, the shipped rule; `legacy` and `cs` kept selectable), the OS-CFAR
reference over surviving cells. The PRD's Stage 3 rule: "the integer timing index must match exactly". The fine
timing and CFO search around it (`modem/otalink.py`) changed three times this month and is not ported.

**Built.** `rust/crates/fractor_modem/src/acq.rs`, keeping NumPy's construction where it fixes the bits: sliding sums as
a sequential cumulative sum then differences, the first maximum on a tie, `|P|²` as `hypot²`. Vectors
(`rust/tools/dump_acq_vectors.py`, `rust/vectors/acq/`, 1.1 MB): real calls on the deployable path (the audio-rate
matched filter, `ls` 384, `m` 16), each cut to a 24 000-sample window around the full call's peak: rung 8 clean
(+20 dB) and at its floor (0 dB), rung 24 (+12), rung 27 (+26), a burst in digital silence, and a 40× impulse
co-windowed with a preamble. The first cut (the first 20 000 samples) held no preamble at all, which the
recorded metrics (0.006–0.014 against a ≈1 plateau) showed; re-cut before the gate ran.

**The gate.** `cargo test --release`: all six cases give the reference's exact timing index and exact CFO, with the
peak metric and CFAR median within 1e-15 relative (the gate is 1e-12). A unit test also places a synthetic PN preamble
within one sub-sequence of its true start; its first two versions failed on my own test signals (an arithmetic noise
sequence and a period-5 chip pattern each correlate with themselves at the preamble lag), not on the port.

Not done: fine timing, the CFO wrap scan, a speed ratio, any binding.
