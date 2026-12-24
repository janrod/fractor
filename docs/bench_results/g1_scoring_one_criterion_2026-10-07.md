# G1 scored under one criterion: every rung at FER ≤ 0.10 on a named fading profile

**Evidence class:** coherent rungs `passband-sim` (the station-chain surface, own acquisition);
robust rungs `sim` (the crawl surface, own acquisition). No new measurement: this re-reads two
emitted surfaces under one rule.
**Instrument:** `scripts/run_g1_scoring.py` (new), guarded by `scripts/tests/test_g1_instruments.py`.
**Inputs:** `arq/fer_surface_chain.py` (regenerated 2026-10-05, 256 blocks/cell, shipped receiver
incl. opt3), `arq/fer_surface_crawl.py` (400 blocks on waterfalls), `-26 dB` widths from
`scripts/run_ladder_profile.py`. Part of BACKLOG N4; the plan is
[`prd_g1_path_2026-10-07.md`](../reference/prd_g1_path_2026-10-07.md).

## Why the scoring had to be fixed first

The G1 table in BACKLOG ("The G1 gap") read each rung at its **declared** floor. The coherent
rungs declare a goodput crossover, where FER can be 0.38; the robust rungs declare FER ≤ 0.10. Two
criteria in one column flatter the coherent rungs by up to 9 points (rung 0: 37.7% declared,
28.6% here). Two existing tools came close and were not this instrument:

* `run_ladder_profile.py` scores on an SNR grid, not at a floor, and on the genie surface.
* `ladder_scorecard.py`'s chain column reports the **first** 2 dB grid point under 0.10. One lucky
  cell can set it, and it predates the 2026-10-05 chain regeneration: it reads rung 8 at +4 dB
  where the current surface crosses at +1.3. Regenerating the scorecard is a separate chore.

**The rule here:** the floor is the lowest SNR from which FER stays ≤ 0.10 at every higher grid
point, log-interpolated between the bracketing cells.

## Self-test — a known-good input before any number is read

| check | result |
|---|---|
| the 2026-09-23 decomposition's consistent column, re-derived from the genie surface | rung 0 +17.1 / 27.7% (published +17.5 / 27.2%), rung 2 +12.2 / 24.8% (+12.5 / 24.3%), rung 3 +8.7 / 25.3% (+9.0 / 24.7%), rung 4 +4.55 / 25.9% (+5.0 / 24.7%). The published reads were to 0.5 dB; all within it |
| the scorecard's Shannon-minimum column, from rate and bandwidth | 15 / 15 rungs to 0.05 dB |
| rung 19's crawl crossing | −11.16 dB@4k (RESULTS.md: −11.0) |

## The table — `ccir_moderate` (1 ms / 0.5 Hz), FER ≤ 0.10, own −26 dB bandwidth

`% C (info)` is on the ladder's `info_bps`, the basis G1 has been scored on to date. `payload`
also charges the 88-bit v4 header and CRC that sit inside `k`. `key-down` also charges the
acquisition preamble and keying bracket: N = 8 frames per burst on the coherent rungs, and one
self-acquiring frame on the robust rungs. `genie-timed` is the chain campaign's arm B: same seeds,
the ladder's own config, symbol-rate baseband, the transmitter's frame timing (`sim`).

| idx | rung | bw Hz | info bps | % C at declared floor | FER ≤ 0.10 at | **% C (info)** | % C (payload) | % C (key-down) | genie-timed floor | AWGN floor | % C AWGN | drop for 30% dB | drop for 25% dB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 16qam r3/4 | 2648 | 4628.6 | 37.7% | +16.5 | **28.6%** | 26.9% | 23.6% | +17.5 | +7.1 | 55.8% | 0.9 | met |
| 1 | 16qam r3/5 | 2648 | 3620.1 | 23.0% | +14.7 | **24.8%** | 22.5% | 19.8% | +15.4 | +5.7 | 50.4% | 3.0 | 0.1 |
| 2 | 16qam r1/2 | 2648 | 3085.7 | 25.1% | +12.0 | **25.1%** | 22.7% | 20.7% | +12.3 | +3.1 | 57.4% | 2.4 | met |
| 3 | 8psk r1/2 | 2648 | 2417.9 | 32.5% | +8.6 | **25.5%** | 23.1% | 21.8% | +8.9 | +0.9 | 59.8% | 1.8 | met |
| 5 | safe 16qam | 2648 | 2297.9 | 18.7% | +11.6 | **19.3%** | 17.4% | 16.6% | — | +3.0 | 43.1% | 5.3 | 3.3 |
| 6 | safe 8psk | 2648 | 1820.2 | 20.2% | +8.5 | **19.4%** | 17.6% | 17.3% | — | +0.5 | 48.1% | 4.3 | 2.7 |
| 4 | qpsk r1/2 | 2648 | 1653.1 | 31.1% | +4.9 | **24.9%** | 22.5% | 22.4% | +4.7 | −1.5 | 59.9% | 1.6 | 0.0 |
| 7 | safe qpsk | 2648 | 1268.9 | 27.2% | +4.7 | **19.6%** | 17.8% | 18.1% | — | −1.6 | 46.4% | 3.4 | 2.0 |
| 8 | safe bpsk (anchor) | 2648 | 669.4 | 19.0% | +1.3 | **15.8%** | 14.3% | 15.1% | +0.1 | ≤ −2.0 | ≤ 26.2% | 4.1 | 3.0 |
| 20 | robust 8-FSK 200 Bd | 1634 | 198.4 | 9.0% | −3.3 | **10.9%** | 9.9% | 4.0% | — | −7.1 | 21.7% | 5.5 | 4.6 |
| 21 | robust 8-FSK 100 Bd | 880 | 99.2 | 12.1% | −7.2 | **12.6%** | 11.4% | 6.8% | — | −10.0 | 20.9% | 4.6 | 3.7 |
| 19 | robust 32-FSK | 1219 | 56.5 | 13.9% | −11.2 | **14.3%** | 13.0% | 9.6% | — | −13.6 | 24.0% | 3.5 | 2.6 |
| 16 | robust crawl-establish | 619 | 15.4 | 4.2% | −11.9 | **4.9%** | 0.4% | 3.6% | — | −15.2 | 9.8% | 8.5 | 7.7 |
| 17 | robust crawl-deep | 612 | 5.1 | 4.7% | −17.5 | **5.3%** | 0.4% | 3.7% | — | −18.7 | 6.9% | 7.7 | 6.9 |
| 18 | robust crawl-hold | 643 | 3.3 | 10.3% | −22.7 | **10.7%** | 0.9% | 6.9% | — | −23.9 | 14.0% | 4.5 | 3.7 |

The AWGN column for the robust rungs is the crawl surface's `static` channel.

**On `ccir_good` (0.5 ms / 0.1 Hz)**, the regime rungs 0–4 are gated to (`max_doppler_hz = 0.15`;
the station never selects them faster), the coherent rungs read **no better**: rung 0 +17.9 dB /
26.7%, rung 1 22.1%, rung 2 25.2%, rung 3 24.1%, rung 4 25.2%, rungs 5–7 17.9–18.2%, rung 8 14.9%.
Drop needed for 30%: 2.2 / 5.1 / 2.4 / 2.5 / 1.5 dB on rungs 0–4. Regenerate with
`--channel good`.

## What it says

* **No rung meets G1.** The best is rung 0 at 28.6% on `moderate`. Under one criterion the
  coherent rungs span **15.8–28.6%**. The old "24–27%" was rungs 0/2/3/4 on the genie surface
  only. The dense-pilot `safe` family (rungs 5–8) sits at **15.8–19.6%**. The robust rungs span
  **4.9–14.3%** on `info_bps`.
* **The coherent rungs lose 6–9 dB to the fade.** AWGN floors give 43–60% of Shannon, and
  `moderate` gives 16–29%. Rung 4 goes −1.5 → +4.9 dB, rung 0 +7.1 → +16.5. The acquisition and
  timing chain is not that loss: at FER 0.10 the chain sits within ±1 dB of genie timing
  (rung 0 −1.0, rung 4 +0.2, rung 8 +1.2). The fade is the coherent family's dominant term.
* **The robust rungs lose only 1.2–3.9 dB to the fade.** Even on a static channel they reach
  only 7–24% of Shannon. Their gap is the waveform and its detector (see the companion bound,
  [`g1_mfsk_detection_bound_2026-10-07.md`](g1_mfsk_detection_bound_2026-10-07.md)).
* **The robust rungs' `info_bps` does not charge their own acquisition preamble.** `info_bps =
  k / payload seconds`; the key-down is 1.4–2.7× longer. FST4's 25%, the robust target in
  BACKLOG, is computed on 77 bits over the whole transmission, sync included
  (`prior_art_phy.md` §1.1). On that basis rung 20 reads **4.0%, not 10.9%**, and rung 19 9.6%.
  A robust bar set from FST4 must be scored on the key-down basis, or it is not FST4's bar.
* **On the coherent rungs `info_bps` is the in-burst asymptote.** One burst of 8 frames charges a
  0.128 s preamble and the 0.41 s bracket and costs 4–18% (×0.824 rung 0, ×0.956 rung 8).

## Limits

* The chain surface is on a 2 dB grid with 256 blocks/cell; a crossing is good to about ±0.5 dB.
  The crawl surface is on 0.5 dB with 400 blocks.
* One profile family (CCIR 2-path). `poor` and `flutter` are not scored here; the crawl surface
  has them, the chain surface does not.
* Rungs 5–7 have no genie-timed row in the chain module.
