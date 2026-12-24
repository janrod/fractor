# Rust port: the robust family's preamble acquirer, timing exact (2026-10-21)

Dated record; not edited after the fact. Evidence class `sim` (laptop). Owner 2026-10-20: port parts already
determined stable ([`DECISIONS.md`](../DECISIONS.md)). `modem.fsk_acquisition.FSKAcquirer.acquire` is unchanged since
2026-09-28 and acquires every robust rung's preamble; all seven share one configuration (BFSK, sps 168, hop 42,
±60 Hz in 2.5 Hz steps, fine-CFO baseline 0.75 s, energy-spread guard 0.25), the preamble length differing (48 / 192
/ 384 symbols).

**Built.** `rust/crates/fractor_modem/src/fskacq.rs`: the coarse energy-fraction correlation over the tone × CFO grid,
the energy-spread guard, the exact-spacing timing refine over ±hop, the parabolic CFO refine and the segmented
coherent fine-CFO stage. The tables the Python side builds with library routines (the matched-filter grid from
`np.exp`, the modulator's symbol waveforms, the fine FFT length from `scipy.fft.next_fast_len`) are inputs, so the
comparison is about the algorithm. Vectors (`rust/tools/dump_fskacq_vectors.py`, `rust/vectors/fskacq/`, 2.1 MB):
acquisitions recorded in noisy decodes of rungs 16 (−6, −11 dB), 19 (−6, −11) and 18 (−14), each cut to a window
around its preamble and re-acquired on exactly that input (the first set stored whole recordings, 9 MB).

**The gate.** `cargo test --release`: all five give the reference's exact timing index, the CFO within 1.2e-16 Hz and
the metric within 3.7e-16 relative, on the first run.

With this, the robust family's receive kernels that are stable are ported (acquisition and the Viterbi payload
decoder); its split-baud framing (`modem/split_baud.py`, changed 7 times this month) and the FSK demodulator are not.
