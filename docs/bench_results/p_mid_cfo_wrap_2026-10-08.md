# The coherent receiver loses 5–12% of frames to a wrong CFO alias; ranking the aliases on every known symbol

**Evidence class:** `passband-sim` (the station chain, own acquisition, 8 Hz dial, 256-block
cells paired with `arq/fer_surface_chain.py`). **Found** while closing BACKLOG P-mid
([`prd_p_mid_coherent_low_rate_2026-10-08.md`](../reference/prd_p_mid_coherent_low_rate_2026-10-08.md)),
**harnesses** `scripts/run_surface_through_chain.py` (arm K) and `scripts/run_cfo_wrap_validation.py`.

## How it was found

Steps 1 and 2 of P-mid (a 5G NR code; a 3× codeword) bought 1.8–3.2 dB on AWGN and only 0.2–0.8 dB
on `ccir_moderate`. Every arm also flattened into a 2–7% FER floor at 0…+2 dB@4k. A per-block split
of the failures, 128 blocks per row, `moderate`, true dial 8 Hz:

| arm | SNR | decoded | final CFO > 3 Hz off | failed with the CFO right |
|---|---|---|---|---|
| rung 8 | −3 | 58 | 6 | 64 |
| rung 8 | −1 | 95 | 9 | 24 |
| NR r1/3 | −3 | 93 | 12 | 23 |
| NR r1/3 | −1 | 116 | 6 | 6 |
| NR r1/4 | −3 | 112 | 15 | 1 |
| NR r1/4 | −1 | 117 | 10 | 1 |

None of the wrong-CFO frames decoded. Most were within a few Hz of ±125 Hz, one Schmidl–Cox alias
(`2·cfo_capture_hz`). `OTARxInfo` reports the true 8 Hz inside the ±62.5 Hz capture range, so the
coarse estimate was right and the **wrap scan picked the wrong alias**. The scan ranks the three
aliases by the turbo PN preamble's fine-timing peak over a ~140-symbol segment. That is the
front-loaded sync gate 11 retired for timing (`fine_timing_ref="known"`); the scan was left on it.
A fade over those ~70 ms leaves the aliases scoring noise. On the strongest code (NR r1/4) the
wrong alias was 15 of its 16 failures at −3 dB.

## The change

`OTALinkConfig.cfo_wrap_ref = "known"` ranks the aliases with `_fine_timing_known` over the whole
frame: every pilot run, coherent within a run and non-coherent across runs. A 125 Hz alias turns
1.25 times inside a 20-symbol run and cancels in every run; the true one adds. Receiver-only.
Baseline copied: the known-sequence alias resolution the scan already did (STANAG 4285 /
MIL-STD-188-110), fed the probes those waveforms spread through the frame instead of a preamble.

**Measured and rejected on the way:** a full ±187.5 Hz frequency search at 15 Hz steps, for the
residual misses that are not exact aliases. It decoded the same frames (within one per 128) at
1.5–2.4× receive CPU: those frames sit in fades too deep to decode at any offset.

## Falsifiers, written before the validation sweep ran

* **W1, no regression:** at every coherent rung's knee cells (chain FER between 0.02 and 0.7 on
  `good`, `moderate`, `awgn`), arm K must not lose to arm C at McNemar p < 0.05, per cell or pooled
  per rung.
* **W2, range:** rung 8 at nine dial offsets across ±150 Hz × {+20, 0, −3} dB@4k × 8 seeds (the
  2026-09-21 measurement, AWGN) must decode at least as many frames under K as under C.
* **W3, cost:** median receive CPU under K ≤ 1.25× C (`process_time`, this laptop).

## Result: all three hold; default on since 2026-10-08

**W1 holds.** 97 knee cells across rungs 0–8 × `good` / `moderate` / `awgn`, 256 paired blocks
each: K **won 13 frames and lost 0**. Pooled per rung: rung 8 9/0, rung 7 3/0, rung 4 1/0, every
other rung 0/0 (bit-identical cells). The smallest per-cell p(K worse) is 1. The higher-order
rungs see no change because their waterfalls sit far above the SNR where the PN preamble fails.

| rung | cell | FER shipped → K |
|---|---|---|
| 8 | `moderate` −2 / 0 / +2 | 0.3477 → 0.3438 · 0.1680 → 0.1562 · 0.0742 → 0.0664 |
| 8 | `good` −2 | 0.3242 → 0.3125 |
| 7 | `moderate` +2 / +4 | 0.2656 → 0.2578 · 0.1406 → 0.1367 |
| 4 | `moderate` 0 | 0.5273 → 0.5234 |

Arm C reproduced the committed `FER_SURFACE_CHAIN` in every cell it shares, so it is the shipped
receiver.

**W2 holds.** Rung 8, nine dial offsets across ±150 Hz × {+20, 0, −3} dB@4k × 8 seeds, AWGN:
shipped 214/216, K **216/216** (the two it adds are at −150 and −37.5 Hz, −3 dB).

**W3 holds.** Median receive CPU K/shipped per paired cell: 0.96–1.19× on rung 8 and the two NR
candidates (`process_time`, Apple-silicon laptop, BLAS pinned). The scan now filters the whole
frame three times instead of ~140 symbols three times.

**Where it matters most** is on codes strong enough that the alias is their main failure. Paired
on the same audio, 128 blocks per cell, `moderate`:

| arm | −3 dB | −1 dB | +1 dB |
|---|---|---|---|
| rung 8 | 58 → 59 | 95 → 97 | 113 → 115 |
| NR r1/3 | 93 → 97 | 116 → 118 | 120 → 124 |
| NR r1/4 (rung 22) | 112 → 118 | 117 → 123 | 124 → 126 |

29 won, 0 lost. About half the wrong-CFO frames remain; those are not aliases but coarse estimates
from a preamble deep in a fade, on frames that do not decode at any offset (the rejected full
search above).

**Shipped:** `OTALinkConfig.cfo_wrap_ref = "known"` by default; `"preamble"` rebuilds the scan
before it. Test: `modem/tests/test_otalink.py::test_wrap_scan_survives_a_faded_pn_preamble_on_every_known_symbol`
(blanks the PN preamble; the preamble rule fails its +120 Hz case).
