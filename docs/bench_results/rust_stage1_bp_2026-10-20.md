# Rust port, Stage 1: the min-sum LDPC decoder is bit-exact on every shipped code, 3.6x faster (2026-10-20)

Dated record; not edited after the fact. Evidence class `sim` (laptop, Apple M2 Max, one thread). Owner, 2026-10-20:
start the Rust port on parts already determined to be stable, so they are not redone
([`DECISIONS.md`](../DECISIONS.md)). This is Stage 1 of [`prd_rust_port.md`](../reference/prd_rust_port.md) §6, the
BP decoder: "bit-exact hard bits and iteration counts across the corpus".

**Why this part.** `fec/bp_decoder.py` last changed 2026-09-29 (one commit since 2026-09-20), every coherent rung
runs the same configuration of it (normalized min-sum, alpha 0.8, at most 25 iterations, the scatter-free fast path),
and its contract (a parity-check matrix and LLRs in, bits and posteriors out) is the clearest the PRD names. The v4
frame and the CONNECT payload were not taken: v5 changes them.

**What was built.** `rust/crates/fractor_fec`, a standalone crate (no binding into Python, so the PRD's open seam and
binding questions stay open): `BpDecoder::from_edges` and `decode`, line for line with the reference's fast path. The
only order-sensitive step, the per-variable sum of check messages, keeps NumPy's order (`np.bincount` adds in edge
order from 0.0, the channel LLR after). Vectors: `rust/tools/dump_bp_vectors.py` writes `rust/vectors/bp/` (1.1 MB):
the five distinct codes of the shipped coherent ladder (972×1944 rungs 3/6/8, 3224×4196 rung 22, 3888×7776 rungs
23/24/25, 486×1944 rung 0, 2592×7776 rung 27), six inputs each (a random codeword over BPSK + AWGN at Eb/N0 6, 2.5,
1.5, 0.5, −1 dB, and one with 10% of LLRs zeroed), covering clean decodes, convergence in 7–20 iterations and
failures at the 25-iteration cap.

**The gate.** `cargo test --release`: all 30 cases match the Python reference exactly in iteration count, success
flag, hard bits and the float64 posterior (SHA-256 of its bytes). One defect in the first vector set was the
generator's own: `encode()` returns uint8, so `1 − 2·codeword` wrapped to 255 and every case decoded the all-zero
word; caught by counting bit errors against the transmitted word, fixed before the gate ran.

**The ratio** (median of 21, Python `process_time` with BLAS pinned against Rust wall time on one thread):

| code | Python per decode | Rust per decode | speed-up |
|---|---|---|---|
| 972×1944, 2–25 iterations | 0.96–7.54 ms | 0.11–2.11 ms | 3.5–8.8× |
| 3224×4196 | 1.85–16.97 ms | 0.43–5.23 ms | 3.2–4.3× |
| 3888×7776 | 2.42–22.45 ms | 0.44–6.32 ms | 3.2–5.5× |
| 486×1944 | 0.23–4.85 ms | 0.05–1.15 ms | 4.2–5.1× |
| 2592×7776 | 2.19–21.31 ms | 0.63–6.21 ms | 3.1–3.4× |

Median **3.6×** across the 30 cases, on the laptop. A plain scalar port against NumPy's already-vectorised fast path; no
Pi figure. LDPC was 16–20% of coherent receive CPU in the 2026-10-12 laptop profile, so this alone saves about a
seventh of it; the equalizer and channel fit (47–60%) are the larger share.

Not done: sum-product (libm, the tolerance tier), the legacy path, any binding into the station, a Pi measurement.
