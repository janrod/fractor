# B(ii) on the robust payloads: the genie-phase ceiling, joint detection, and a decision-directed receiver (2026-10-12)

Dated record; not edited after the fact. Evidence class `sim` (the crawl harness's channel: one
realisation per frame, 8 Hz dial offset, 1.0 s lead / 0.5 s tail noise). Harness
`scripts/run_genie_phase_robust.py`; rows `results/genie_phase_robust/`. Option B(ii) of
[`prd_fst4_robust_rung_2026-10-12.md`](../reference/prd_fst4_robust_rung_2026-10-12.md) (owner gate
2026-10-12).

**Question.** Joint multi-symbol detection (FST4's detector, `prior_art_phy.md` §7.1) approaches
coherent detection from below. How much does coherent detection with the faded channel given buy on
rungs 19 and 21? **Falsifier, written before the run** (PRD §5, from `prd_g1_path_2026-10-07.md`
§4(c)): the genie-phase arm must move the `moderate` floor ≥ 1.0 dB, else B(ii) closes.

**Arms, paired per (SNR, seed).**
* `shipped`: `SplitBaudLink.receive`, with own acquisition and measured noise.
* `nc_genie`: the shipped non-coherent demodulator, given the true timing, CFO and noise variance.
* `coh_genie`: coherent ML over all M bins. Per-tone noise-free templates come from the same seeded fade (the channel is linear). The fade and the noisy reception agree: the residual is white, with correlation −0.007 against the clean output.
* `joint2`: FST4's block sum `|Σ r[n+i, m_i]|²` over 2-symbol blocks, on the shipped acquisition.
* `joint_any`: the first success among {shipped, 2-symbol blocks at offsets 0/1, 3-symbol on 8-FSK}. This is an oracle standing in for a CRC.
* `dd_coh`, the prototype. It decodes with the shipped receiver and re-encodes the decision. It then fits the channel across the tone set as 8 delay taps (−1…+2.5 ms) by ridge least squares over a 0.3 s sliding window. It re-detects coherently with `(2 Re(ĥ* r) − |ĥ|²)/N0` and exact BICM, three iterations. No genie: it uses the shipped acquisition and the measured noise.
* `joint1`: the scale check. It reproduces `shipped`.

**Result on the falsifier (`ccir_moderate`, 128 paired seeds per point): passes.**
FER ≤ 0.10 crossings in dB@4k:

| rung | shipped | nc_genie | coh_genie | joint2 | joint_any | **dd_coh** |
|---|---|---|---|---|---|---|
| 19 (32-FSK, 34 Bd, k 972) | −11.43 | −11.41 | −13.28 (**+1.86**) | > −10.0 (worse) | −11.43 | **−12.21 (+0.78)** |
| 21 (8-FSK, 100 Bd, k 972) | −7.30 | −7.21 | −10.38 (**+3.08**) | > −6.0 (worse) | −7.55 | **−9.55 (+2.25)** |

The shipped arm reproduces the ladder floors (−11.2 / −7.2). Genie sync buys nothing, so the loss
is the detector, not acquisition.

**Robustness legs (64 paired seeds per point; `coh_genie` skipped, its column in the logs is not a
measurement).**

| rung, channel | shipped | joint2 | joint_any | dd_coh | dd lost / won (paired) |
|---|---|---|---|---|---|
| 20 (8-FSK, 200 Bd), moderate | −3.14 | worse | −3.44 | **−5.84 (+2.70)** | 0 / 220 of 704 |
| 16 (2-FSK, 50 Bd, k 96), moderate | −11.57 | −12.23 | −12.85 | **−13.57 (+2.0)** | 1 / 119 of 640 |
| 17 (16-FSK, 8.3 Bd, k 96), moderate | −18.23 | −18.90 | −19.24 | −18.40 (+0.17) | 0 / 10 of 640 |
| 18 (8-FSK, 7.1 Bd, R2, k 96), moderate | −22.70 | −22.93 | −23.24 | −22.78 (+0.08) | 0 / 8 of 640 |
| 21, `ccir_poor` (2 ms / 1 Hz) | −7.28 | −5.23 | −7.40 | **−9.26 (+2.0)** | 0 / 130 of 576 |
| 19, `ccir_poor` | −10.90 | −8.77 | −11.09 | **−11.88 (+1.0)** | 0 / 48 of 512 |

On the 128-seed `moderate` sweep, `dd_coh` lost 0 and won 270 of 1664 (rung 19) and 0 / 578 of
1664 (rung 21).

**CPU** (laptop, one thread, `process_time`, 6 frames): shipped + 3 DD iterations costs 1.78×
the shipped receive on rung 21 and 1.54× on rung 19.

**Reading.**
* **FST4's joint detection does not port to the wide-span payloads.** Our tones restart at phase 0
  each symbol and span 700 Hz (rung 21) to 1.1 kHz (rung 19). On a two-path channel each tone sees
  its own channel phase, so the block sum adds different tones incoherently.
  * The flat-channel control (`awgn4k`, 12 seeds) shows it is that, not the phase restart. There
    `joint2` gains: rung 21 at −11 dB decodes 8/12 against shipped's 3/12.
  * On the narrow slow rungs 17/18, whose tones span 133 Hz / 57 Hz, it gains 0.2–0.7 dB. The
    `joint_any` figures there are oracle-validated.
* **A decision-directed channel fit across tones captures most of the ceiling.**
  * It reaches 73% of the ceiling on rung 21 (2.25 of 3.08 dB) and 42% on rung 19 (0.78 of 1.86).
  * It gains 2.0–2.7 dB on rungs 16/20.
  * It holds on `ccir_poor` at 1 Hz Doppler.
  * It does nothing on the slow rungs, where 2 symbols per 0.3 s window cannot carry an 8-tap fit.
    The window and tap count are untuned prototypes.
* **G1 arithmetic, a hypothesis until measured through the chain.** At low SNR, capacity is about
  linear in SNR, so a floor x dB deeper multiplies % C by about 10^(x/10). On
  `fst4_blind_2026-10-12.md`'s table that takes:
  * rung 21 from 6.8% to about 11.4%;
  * rung 19 from 9.7% to about 11.6%;
  * rung 20 from 4.1% to about 7.7%.

  That is the low end of the strict FST4 bar (11.6–16.3%).

**What this does not show.** It shows nothing beyond `sim`, and it does not test the passband chain. Acquisition at the new depth is inside the measurement, not missing from it: `dd_coh` runs on the shipped acquisition, so its FER counts every acquisition miss. P(acquire) at the new floors was not split out. It does not measure a tuned window or tap set, false decodes (DD re-decodes the same CRC-protected frame, so the frame CRC is unchanged), or Pi CPU.
