# Where the coherent receive spends its CPU (2026-10-12)

Dated record; not edited after the fact. `scripts/run_rx_cpu_profile.py`: cProfile over 24
receptions per rung through the G1 chain cell (own acquisition, the station's T/2 receiver with
today's defaults, 8 Hz dial), one process, BLAS threads pinned, a warm-up cell first so code
construction stays out; laptop (M-class), so read the shares, not the seconds. Prompted by
[`layered_decoder_2026-10-12.md`](layered_decoder_2026-10-12.md): halving the LDPC iterations moved
receive CPU only 0.88–1.10×.

| share of profiled time | rung 8 (`moderate` +1 dB) | rung 23 (`good` +5 dB) | rung 24 (`moderate` +10 dB) |
|---|---|---|---|
| equalizer (`equalize_time_varying_fs`, incl. its `solve`) + decision-directed channel fit (`_dd_channel_fs`, incl. its `lstsq`) | 53% | 60% | 47% |
| LDPC decoding (`BPDecoder.decode`) | 16% | 16% | 20% |
| acquisition (correlation, FFT, `_detect`, `_search`) | ≈ 14% | ≈ 7% | ≈ 8% |
| total profiled | 7.0 s | 14.4 s | 9.8 s |

The decision-directed fit — the long-delay fit, default since 2026-10-10 — calls `numpy.linalg.lstsq`
≈ 370 times per reception; on rung 8 that one function is 23% of the time, the largest single entry.
The rest of the transmit-side harness (`fec.ldpc.encode`, ≈ 4% on the long-code rungs) is not
receive work.

**For WS-R (Stage 0).** A port that speeds up the LDPC decoder alone moves receive CPU by at most
~1.2×; the equalizer and the channel fit are half of it. The many small `solve` / `lstsq` calls are
the shape a compiled implementation batches well. A hypothesis for the Pi, with these shares
behind it; the Pi's own profile is Stage 0's job.
