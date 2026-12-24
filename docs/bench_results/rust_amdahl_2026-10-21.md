# What the ported kernels buy a whole coherent receive: 1.3–2.6x, short of the Pi's 4x (2026-10-21)

Dated record; not edited after the fact. Evidence class `sim` (laptop, Apple M2 Max, one thread, BLAS pinned). An
Amdahl estimate for the Pi kill gate (BACKLOG R1: ≥ 4× decode speedup needed;
[`prd_rust_port.md`](../reference/prd_rust_port.md) §9), from tonight's Rust ratios
([decoder](rust_stage1_bp_2026-10-20.md), [equalizer](rust_stage2_eq_2026-10-20.md),
[matched filter](rust_stage3_fir_2026-10-20.md); the demapper measured here) and a profile of one `RungLink.receive_burst`
(four frames, T/2, a 1.1 ms second path at 0.5) on today's code.

**Shares of the receive** (cProfile cumulative, three repeats):

| rung | receive | equalizer | channel fit | LDPC | demap + soft symbol | matched filter | detector | not ported |
|---|---|---|---|---|---|---|---|---|
| 8 (BPSK, +2 dB) | 110 ms | 22% | 0% | 2% | 1% | 14% | 5% | 56% |
| 24 (16-QAM, +12) | 141 ms | 29% | 0% | 6% | 7% | 11% | 4% | 43% |
| 27 (64-QAM, +24) | 343 ms | 21% | 4% | 38% | 28% | 3% | 1% | 6% |

"Not ported" is OTALink's acquisition machinery around the detector (`_complete_acquire`, `_refine_cfo`,
`_resolve_cfo_wrap`, `_detect`) and the pilot channel estimation (`_interp_channel_fs` → `estimate_channel_ls`, ~1000
calls a receive); both modules changed this month, so they were not ported.

**The demapper's ratio, and a defect in the port.** The first Rust demapper was 2.7× slower than NumPy on 64-QAM
(6.5 against 2.4 ms for 512 symbols): it evaluated `logaddexp` per (symbol, point, bit), 196 k times, where the reference
evaluates it per (symbol, bit) and selects. Fixed to the reference's form (identical results; the golden test passes):
64-QAM 0.83 ms (2.9×), 16-QAM 0.21 ms (3.9×).

**Projection** (each share divided by its measured ratio: equalizer 3.5×, LDPC 3.6×, demap 2.9–3.9×, matched filter
1.7×; the detector and everything not ported at 1×): rung 8 **1.3×**, rung 24 **1.5×**, rung 27 **2.6×**. Even with
every remaining part ported at the same ~3.5× per kernel, a whole receive lands near 3.5×. A straight port alone does
not reach the Pi's 4×; algorithmic changes of the Woodbury kind (2× on the Python equalizer alone) or using more than
one of the Pi 4's four cores (slots decode independently) would have to make up the rest. A hypothesis for the
owner's Stage 0 call, not a measurement on the Pi.
