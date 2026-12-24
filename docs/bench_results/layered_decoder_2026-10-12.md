# Layered LDPC decoding: −0.25 dB on AWGN, nothing through the chain, no CPU lever (2026-10-12)

Dated record; not edited after the fact (runs of 2026-10-11 23:00 – 2026-10-12 00:20). Harness
`scripts/run_layered_decoder_ab.py` (the decoder lives there as an instrument, not in `fec/`); chain
rows `results/layered_chain_2026-10-11/`. Prompted by L-cons step 2's open hypothesis
([`nr_family_chain_2026-10-11.md`](nr_family_chain_2026-10-11.md)): NR codes are designed for a
layered schedule and lost on the repo's flooding decoder.

**What was built.** Normalized min-sum (α 0.8, as shipped), layered: rows grouped greedily into
layers that share no variable (it finds the QC structure: 12 layers of 81 checks on the k=972 r1/2
code), posteriors updated in place between layers. A dense per-layer implementation runs at CPU
parity with `fec.bp_decoder` in NumPy (0.94–1.05×); a first segment-based one was 1.3–1.4×.

## Falsifiers, each written before its run, and results

| question | falsifier | result |
|---|---|---|
| Q1 code level (`sim`, AWGN, k=972 r1/2, 400 frames/point): does layered at half the iterations match flooding? | > 0.1 dB worse at FER 0.1 | **held**: layered-12 ≈ flooding-25 (FER 0.122 vs 0.105 at Eb/N0 1.5 dB) |
| …and at the same 25 iterations? | (measured) | flooding is iteration-limited near threshold: FER 0.345 → 0.092 at 1.25 dB, 0.092 → 0.007 at 1.5 dB (≈ 0.25 dB); flooding needs ~50 iterations to match |
| Q3 NR (`sim`, BG2 k=972 → 1944): does the schedule explain NR's loss? | NR ≥ shipped under layered | **no**: both improve, shipped stays ahead (0.092 vs 0.122 at 1.25 dB) |
| Chain, same 25 iterations (`passband-sim`, T/2, 256 blocks, `moderate`): ≥ 0.15 dB on ≥ 2 rungs, none worse | fired | rungs 8 / 7 / 6: −0.01 / −0.07 / −0.01 dB. Rung 24's −0.67 dB was a plateau artifact (flooding 0.098 at +10.0 and 0.102 at +10.5 dB, one block in 256) |
| Long-code twins on their own regimes (G1 harness): ≥ 0.15 dB on both | fired | rung 23 (`good`) −0.10 dB, rung 24 (`moderate`) −0.04 dB, CPU 0.94–0.97× |
| CPU lever: layered-12 vs flooding-25, block failures within 2% on rungs 8/7/6/23/24 at CPU ≤ 0.8× | fired | failures −2.3 … +3.1%; whole-receiver CPU **0.88–1.10×** |

## Reading

The code-level gain does not survive the channel: on fading, frames are lost to deep fades that no
schedule reaches, and the turbo loop already gives the decoder several passes. Not adopted; the
shipped flooding decoder stays.

The CPU result says where the receiver's time goes: halving the LDPC iterations moves the whole
station-chain receive by 0.88–1.10×, so the decoder is a small share of receive CPU in the Python
receiver; the equalizer, channel estimation and acquisition are the bigger shares (a hypothesis
with this ratio behind it, for WS-R's Stage 0 profiling). In a compiled port, layered decoding's
half-the-iterations is still the standard decoder speedup; that is the port's question, not this one.
