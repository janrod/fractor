# G1 lever (b), Step 0: a 4× longer LDPC codeword buys 1.4 dB on `moderate` and nothing on `good`

**Evidence class:** `sim` (symbol-rate complex baseband, the transmitter's frame timing, the
chain campaign's arm B convention), 256 paired seeds per cell, 2026-10-07.
**Harness:** `scripts/run_g1_long_codeword.py` (falsifiers and prediction in its docstring, written
before the sweep). Raw: `results/g1_long_codeword/runs.jsonl` (gitignored; the harness regenerates
it, ~50 min at 8 jobs). Part of BACKLOG N4; plan in
[`prd_g1_path_2026-10-07.md`](../reference/prd_g1_path_2026-10-07.md).

## Arms

Rungs 8 (BPSK r1/2, safe), 4 (QPSK r1/2, wide) and 0 (16-QAM r3/4, wide), each with its own ladder
`turbo_config`: pilots, taps, 8 turbo iterations, 25 BP iterations, today's list decoding.

| arm | code | frame airtime (rung 8 / 4 / 0) |
|---|---|---|
| ship | the rung's own code (802.11n n = 1944 at r1/2; `make_qc_ldpc('3/4', z=81)` at r3/4) | 1.45 / 0.59 / 0.32 s |
| q1944 | `make_qc_ldpc(rate, z=81, seed=7)`, the long arm's construction at the shipped length (r1/2 only) | same |
| q7776 | `make_qc_ldpc(rate, z=324, seed=7)`, n = 7776, k = 3888 / 5832 | 5.58 / 2.23 / 1.13 s |

Every arm decodes a known-good input (+20 dB AWGN, 2/2) before the sweep.

## Result — FER ≤ 0.10 crossings (sustained, log-interpolated), dB@4k

| rung | channel | ship | q1944 | q7776 | gain over the same construction | gain over ship |
|---|---|---|---|---|---|---|
| 4 | `moderate` | +5.02 | +5.02 | **+3.62** | **+1.40** | **+1.40** |
| 0 | `moderate` | +16.61 | — | **+15.15** | — | **+1.46** |
| 8 | `moderate` | −0.04 | +1.03 | **−0.70** | **+1.73** | +0.66 |
| 4 | AWGN | −1.49 | −0.83 | −0.63 | −0.20 | −0.86 |
| 0 | AWGN | +7.74 | — | +7.63 | — | +0.11 |
| 8 | AWGN | −4.62 | −3.82 | −3.72 | −0.10 | −0.90 |
| 4 | `good` | +4.93 | +4.83 | +4.67 | +0.16 | +0.26 |
| 0 | `good` | +15.96 | — | +16.65 | — | **−0.69** |

Paired at the knee on `moderate` (q7776 wins : losses against the reference arm):

* rung 4: 23:1 at +5 dB (p = 3e-6), 9:0 at +7;
* rung 0: 31:15 at +16 (p = 0.026), 18:5 at +17 (p = 0.011), 19:6 at +18 (p = 0.015);
* rung 8: 30:8 at 0 dB (p = 5e-4), 26:2 at +1 (p = 3e-6).

The long code is significantly **worse** deep in the waterfall: rung 8 7:46 at −5 dB, rung 4 38:69
at −1 dB. That is the steeper curve diversity produces.

**Receive CPU per information bit** (`process_time`, one BLAS thread, Apple M2 Max): q7776 against
its reference is 0.181 / 0.182 s/kbit on rung 4, 0.230 / 0.254 on rung 8, 0.087 / 0.116 on rung 0.
That is **0.75–1.0×**.

## Falsifier verdicts (written before the sweep)

| | verdict | evidence |
|---|---|---|
| F0 gate: arm ship reproduces `FER_SURFACE_BASEBAND` exactly | **failed as written; cause found** | 27 of 31 shared cells differ, every one toward fewer failures. The emitted rows predate gate 11's list decoding (`tap_lead_fallback_all`), now in every ladder `turbo_config`. With it switched off, rung 0 `moderate` +12 reproduces exactly (0.4102); rung 4 +2 reads 0.2969 against 0.3086, a 3/256 residual not explained. Every arm here carries today's config, and the lever reading rests on paired arms within this run |
| F1: rung 4 gains ≥ 1.0 dB on `moderate` | **did not fire** | +1.40 dB, against q1944 and against ship alike |
| F2: AWGN gain within 0.3 dB of the `moderate` gain | **did not fire** | AWGN −0.20 / +0.11 / −0.10 against `moderate` +1.40 / +1.46 / +1.73. The gain is diversity, not coding gain |
| F3: CPU per bit > 1.5× | **did not fire** | 0.75–1.0× |
| F1-good: `good` gain smaller than `moderate` | **held, and stronger than predicted** | +0.16 dB (rung 4), −0.69 dB (rung 0). The prediction was +0.5 to +1.5; the measured gain is none |

**The prediction** (+1.5 to +3 dB on rungs 4 and 0, +1 to +2 on rung 8 against its own
construction) was met at its low end on `moderate`: 1.40 / 1.46 / 1.73.

## What it says

* **Time diversity is real and costs no CPU per bit.** At 0.5 Hz, spreading one codeword over
  ~1–6 s buys 1.4–1.7 dB at FER 0.10, with zero gain on AWGN. The mechanism is the one the
  incumbents' long interleavers buy.
* **It buys nothing at 0.1 Hz, which is the regime rungs 0–4 are gated to.** A 1.1–2.2 s codeword
  is still one fade when the coherence time is several seconds. For rungs 0–4 to gain, a codeword
  or interleaver has to span ~10 s or more: a burst-wide interleaver or a much longer block. That
  is a hypothesis, unmeasured.
* **The QC construction costs 0.7–1.1 dB against 802.11n at n = 1944.** q1944 sits 0.66 dB (rung 4)
  to 0.80 dB (rung 8) behind ship on AWGN, and rung 8's net gain over ship is only 0.66 dB on
  `moderate`. A long code of 802.11n quality (5G NR or DVB-S2 base graphs) might add that back.
  Hypothesis.
* **In G1 terms on `moderate`**, applying these baseband deltas to the chain floors (a hypothesis,
  Step 1's question):
  * rung 0: 28.7% → **31.1%**, which meets 30%;
  * rung 4: 24.9% → 29.3%, 0.2 dB short;
  * rung 8: 15.8% → 17.3%.
  The frame header also falls from 6–9% to 1.5–2.3% of k.

## Limits

* Baseband, genie timing. Acquisition and per-frame tracking over a 4× longer frame are untested.
* One length (4×) and one construction. The depth curve is unmeasured.
* Three rungs; the `safe` 16-QAM / 8-PSK / QPSK rungs 5–7 are inferred from rung 8's behaviour.
