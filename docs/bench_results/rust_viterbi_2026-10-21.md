# Rust port: the robust family's Viterbi decoder, bit-exact with known-bit claims (2026-10-21)

Dated record; not edited after the fact. Evidence class `sim` (laptop). Owner 2026-10-20: port parts already determined
stable ([`DECISIONS.md`](../DECISIONS.md)). `fec.convolutional.ConvCode.decode_soft` is unchanged since 2026-09-26 and
decodes every robust rung's payload (K = 9, rate 1/3, generators 367 / 435 / 457 octal on rungs 16–26).

**Built.** `rust/crates/fractor_fec/src/conv.rs`: the trellis tables, the zero-terminated soft Viterbi with the
a-priori claims the deployable passes (hard claims prune by assignment, soft claims add `(1 − 2u)·L_a`), the reference's
tie rule (input 0 kept unless `c1 > c0`), and the encoder. Vectors (`rust/tools/dump_conv_vectors.py`,
`rust/vectors/conv/`): six decodes recorded on the shipped ladder (rung 16 at −9 / −12 dB with the station's 22 hard
`crawl` claims; rungs 19 and 26 at two SNRs each, 972-bit blocks) and one derived case with mixed claims (10% soft at
confidence 3, 5% hard) for the soft path no shipped claim takes.

**The gate.** `cargo test --release`: all seven decodes yield exactly the reference's message bits (0 of 96 or 972
differ). Bit-exact as expected: the branch metrics are ±1 times the LLRs (products exact) summed left to right.

**Why it matters little for speed.** A robust receive costs about 0.17 s on the laptop, the Viterbi decode about 0.06 s
of it (`sim`, rung 19 at −11 dB, profiled 2026-10-21); in deep windows the CPU is the coherent anchor pass (BACKLOG
R-anchor), not the robust family. This completes the payload side of the robust family for a port; its preamble
acquisition (`modem/fsk_acquisition.py`, stable since 2026-09-28) and the split-baud framing (changed 7 times this
month) are not ported.
