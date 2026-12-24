# The T/2 equalizer's MMSE design through Woodbury: 2x the equalizer, −11% window decode, decisions identical (2026-10-20)

Dated record; not edited after the fact. Evidence class `sim` / `passband-sim` (laptop, Apple M2 Max, one thread, BLAS
pinned, `process_time`). A decision-identical speed pass in the line of
[`decode_speed_2026-09-29.md`](decode_speed_2026-09-29.md), found while porting the equalizer to Rust
([`rust_stage2_eq_2026-10-20.md`](rust_stage2_eq_2026-10-20.md)).

**The change.** `modem.turbo_eq_fs.equalize_time_varying_fs`, batched path: each 16-symbol block's design
`M·f0 = s`, `M = c·I + vbar·H·Hᴴ` (`c = σ² + ridge·tr(M)/rows`, the same scale-relative ridge), is solved through
Woodbury's identity, `f0 = (s − H·A⁻¹·Hᴴ·s)/c` with `A = Hᴴ·H + (c/vbar)·I`. H has fewer columns (nf + L − 1, 46 at
half-window 20) than rows (2·nf, 82), so the stacked solve is (nf+L−1)-square instead of 2nf-square. Exact algebra, a
different factorisation. `FRACTOR_EQ_DENSE=1` restores the dense solve (read at import); `FRACTOR_EQ_LOOP=1` still
restores the per-block loop.

| check | result |
|---|---|
| the 9 recorded equalizer calls (`rust/vectors/eq/`) against the stored dense reference | worst relative error 3.0e-13 (rung 27, σ² 0.0013) |
| synthetic calls, σ² 1e-4 … 1, priors 0 … 4, leads 0–2, half-windows 12/14/20 (`modem/tests/test_eq_woodbury.py`) | within 1e-10 relative of the dense solve |
| equalizer time, the 9 recorded calls | 42.1 → 21.4 ms (**1.96×**) |
| **decisions, 180 windows** (`scripts/validate_fast_convolve.py`, `CORPUS=shipped`: rungs 0/3/6/8/22/23/24/25/27, +20 … −3 dB, flat and a 1.1 ms second path at 0.5, T/2, 2 seeds) | **0 differences**; 464 frames decoded in each |
| whole-window decode process time, same 180 windows | 214.1 → 189.7 s (**−11%**) |

The −11% is the equalizer's 2× diluted by everything else in a window decode (acquisition, the channel fit, the
decoder). As the 2026-09-29 record says of its own passes, "decision-identical" holds over the corpus, not
everywhere: an iterative decoder at its threshold can flip on a rounding difference, so a knife-edge test may move.
