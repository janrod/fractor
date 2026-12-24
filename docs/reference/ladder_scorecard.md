# Ladder scorecard — theory vs sim vs on air (generated)

Regenerate: `python scripts/ladder_scorecard.py > docs/reference/ladder_scorecard.md`. Evidence: rate/floor/bandwidth from the ladder (each floor the measured FER <= 0.10 crossing on the rung's own regime since 2026-10-11, `arq.rate_control.measured_floor`); Shannon minimum computed; the FLOOR column is one criterion for every rung since 2026-10-09 (G1's: FER <= 0.10 sustained above, log-interpolated, `ccir_moderate`, own acquisition): coherent rows from the chain sim `passband-sim` `arq/fer_surface_chain.py`, robust rows from the crawl surface `arq/fer_surface_crawl.py`; chain sim (`ccir_moderate`, own acquisition, 8 Hz dial, 256 blocks/cell): the shipped receiver since the 2026-09-27/28 owner gates (fallback channel-estimate alignment, peak-relative acquisition energy gate, since gate 11 the `opt3` front end: known-symbol frame timing + list-decoding fallback, and since 2026-10-08 known-symbol CFO-wrap ranking; rows for rungs 3 and 10 measured on it, the other coherent rows carried from before it, which W1 showed bit-identical or within 3 blocks in 256 at every knee) and, after the slash, the pre-gate receiver; on-air columns `real-HF`, every KiwiSDR capture in `results/active_sounding/`, scored per frame by ONE receiver since the 2026-10-10 owner gate: the whole corpus was re-decoded with the receiver of that date (neighbour blanking + per-frame union; +27 / -3 frames against the receivers that first wrote it, `sounding_decoder_neighbours_2026-10-09.md`). Deepest = lowest in-burst SNR of a decoded frame (the coherent family reports none). Distances from JA1CALL (PM95tq).

## Readiness levels (RRL, after TRL)

| RRL | meaning | evidence |
|---|---|---|
| 1 | designed | a ladder entry |
| 2 | waveform decodes in simulation | `sim`, AWGN |
| 3 | declared floor on fading | `sim` fading surface |
| 4 | FER <= 0.10 through the station chain (own acquisition) | `passband-sim` chain / crawl surface |
| 5 | keyed through real hardware and measured | `RF-bench`, cited |
| 6 | decoded over a real ionospheric path | `real-HF`, >= 1 frame |
| 7 | repeatable on real HF | >= 10 frames, >= 2 receivers, >= 3 sessions |
| 8 | carries a two-way ARQ session over real HF | none yet (A3) |
| 9 | routine operational use | - |

## The shipped ladder (the 15 rungs `selectable_rungs()` admits)

Rung 1 (8-PSK lean, RRL 6) was deleted 2026-12-10 ([PRD](prd_retire_rung1_2026-12-10.md)); its row was removed by hand, and the generator, which reads `selectable_rungs()`, drops it too.

Rows are grouped by channel class, then sorted by info rate, fastest first: **calm** = the lean-pilot coherent rungs, scored on `ccir_good` (their own regime) and Doppler-gated only where no measured curve prices them (unknown Doppler or faster than 0.5 Hz); **moderate** = the dense-pilot coherent rungs, selectable on any slow-fading path; **robust** = the split-baud FSK rungs. `idx` is the rung number that travels on the wire as `rate_idx`: it records the order rungs were ADDED, not their speed, and renumbering is a wire change.

| RRL | idx | class | rung | family | info bps | payload bps | −26 dB bw Hz | floor dB@4k: FER≤0.10, own regime (= `snr_floor_db`) | Shannon min dB@4k | gap to Shannon dB | same criterion on ccir_moderate for every rung (shipped rx / pre-2026-09-27 rx) | on air: blocks ok/att | on air: frames ok/att | deepest decode dB@4k | furthest decode km (receiver) | readiness basis |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **5** | 15 | calm | turbo-good-64qam-r23-lift4x-6750bps | turbo | 6750.0 | 6614.6 | 2648 | +23.7 | +5.1 | 18.6 | +21.5 / — | — | — | — | — | chain FER<=0.10 (shipped receiver; added after the pre-gate column, so none); bench: decoded bit-exact IC-7300 to FTX-1F on dummy loads at the SP-4 linear drive, 24 frames at +24.8...+25.1 dB, 20 kB delivered |
| **5** | 0 | calm | turbo-good-16qam-r34-5554bps | turbo | 4628.6 | 4292.1 | 2648 | +17.9 | +1.9 | 16.0 | +16.5 / never | 0/82 | 0/283 | — | — | chain FER<=0.10 with the 2026-09-28 receiver (fallback alignment + peak energy gate + opt3 front end); never with the pre-gate one; bench: decoded bit-exact through IC-7300/FTX-1F on dummy loads, both directions; 2026-11-21 delivered in default two-way ARQ sessions on 6 m both ways, 124/124 frames at +20 dB |
| **7** | 11 | calm | turbo-good-qpsk-lift4x-1747bps | turbo | 1746.6 | 1699.9 | 2648 | +5.2 | -4.2 | 9.4 | +3.5 / — | 8/26 | 20/114 | +0.2 (gap est.) | 9213 (newzealand_9212km) | chain FER<=0.10 (shipped receiver; added after the pre-gate column, so none); bench: 2026-11-21 DATA in default two-way ARQ sessions on dummy loads, both directions; 20 frames on air, 4 receivers, 3 sessions |
| **6** | 12 | moderate | turbo-16qam-lift4x-2678bps | turbo | 2677.7 | 2606.1 | 2648 | +9.7 | -1.7 | 11.4 | +9.7 / — | 2/72 | 5/344 | +3.3 (gap est.) | 9213 (newzealand_9212km) | chain FER<=0.10 (shipped receiver; added after the pre-gate column, so none); bench: 2026-11-21 DATA in default two-way ARQ sessions on dummy loads at +6...+22 dB, both directions; 5 frames on air |
| **7** | 2 | moderate | turbo-8psk-2184bps | turbo | 1820.2 | 1618.0 | 2648 | +8.5 | -3.9 | 12.4 | +8.5 / never | 8/330 | 10/535 | -1.7 (gap est.) | 9213 (newzealand_9212km) | chain FER<=0.10 with the 2026-09-28 receiver (fallback alignment + peak energy gate + opt3 front end); never with the pre-gate one; bench: decoded bit-exact through IC-7300/FTX-1F on dummy loads; 2026-11-21 in a default two-way ARQ session; 10 frames on air, 3 receivers, 4 sessions |
| **7** | 13 | moderate | turbo-qpsk-lift4x-1377bps | turbo | 1376.8 | 1340.0 | 2648 | +3.4 | -5.4 | 8.8 | +3.4 / — | 9/20 | 23/84 | +3.1 (gap est.) | 9213 (newzealand_9212km) | chain FER<=0.10 (shipped receiver; added after the pre-gate column, so none); bench: 2026-11-21 DATA in default two-way ARQ sessions on dummy loads, both directions; 23 frames on air, 3 receivers, 3 sessions |
| **7** | 3 | moderate | turbo-bpsk-803bps | turbo | 669.4 | 595.0 | 2648 | +1.0 | -9.0 | 10.0 | +1.0 / never | 19/502 | 75/1584 | -11.5 (gap est.) | 3244 (philippines) | chain FER<=0.10 with the 2026-09-28 receiver (fallback alignment + peak energy gate + opt3 front end); never with the pre-gate one; bench: A1 emission through the PA, 5-100 W; 2026-11-21 DATA in default two-way ARQ sessions, both directions; 75 frames on air, 6 receivers, 13 sessions |
| **7** | 10 | moderate | turbo-bpsk-nr14-344bps | turbo | 344.2 | 306.0 | 2648 | -3.0 | -12.0 | 9.0 | <=-2.0 / — | 88/910 | 88/910 | -6.1 (gap est.) | 536 (okayama_22052) | chain FER<=0.10 (shipped receiver; added after the pre-gate column, so none); bench: decoded bit-exact through the IC-7300 at 5 W, received on the bench AirSpy; 2026-11-21 DATA in default two-way ARQ sessions; 88 frames on air, 5 receivers, 23 sessions |
| **7** | 8 | robust | robust-mid-198bps | robust | 198.4 | 176.3 | 1634 | -3.3 | -14.5 | 11.2 | -3.3 (crawl) / — | 15/245 | 22/516 | -7.0 | 7735 (nsw_vk2atz) | crawl surface (own acquisition); bench: A1 emission through the PA, 10-35 W; 2026-11-21 DATA at -2...-4 dB in default two-way ARQ sessions; 22 frames on air, 7 receivers, 8 sessions |
| **7** | 9 | robust | robust-mid-99bps | robust | 99.2 | 88.2 | 880 | -7.2 | -17.5 | 10.3 | -7.2 (crawl) / — | 18/36 | 35/91 | -9.7 | 9213 (newzealand_9212km) | crawl surface (own acquisition); bench: 2026-11-21 DATA at -2...-4 dB in default two-way ARQ sessions on dummy loads; 35 frames on air, 9 receivers, 8 sessions |
| **7** | 7 | robust | robust-mid-57bps | robust | 56.5 | 50.2 | 1219 | -11.2 | -20.0 | 8.8 | -11.2 (crawl) / — | 51/203 | 112/533 | -13.0 | 9213 (newzealand_9212km) | crawl surface (own acquisition); bench: 2026-11-21 control frames decoded in default two-way ARQ sessions on dummy loads, both directions; 112 frames on air, 17 receivers, 19 sessions |
| **7** | 14 | robust | robust-deep-28bps | robust | 28.3 | 25.1 | 689 | -14.4 | -23.0 | 8.6 | -14.4 (crawl) / — | 15/23 | 43/69 | -16.4 | 9278 (wellington_zl2j) | crawl surface (own acquisition); 43 frames on air, 8 receivers, 3 sessions |
| **7** | 4 | robust | robust-crawl-establish (v8: the 448-bit DATA block; the on-air columns are the 96-bit frame's) | robust | 16.4 | 12.6 | 600 | -12.2 | -25.4 | 13.2 | -12.2 (crawl) / — | 518/971 | 1028/2030 | -18.1 | 9278 (wellington_zl2j) | crawl surface (own acquisition); bench: A1 emission through the PA, 10-35 W; 1028 frames on air, 32 receivers, 113 sessions |
| **7** | 5 | robust | robust-crawl-deep | robust | 10.3 | 4.3 | 619 | -18.1 | -27.5 | 9.4 | -18.1 (crawl) / — | 19/23 | 54/69 | -19.0 | 9278 (wellington_zl2j) | crawl surface (own acquisition); bench: 2026-11-21 CONNECT decoded in default two-way ARQ sessions on dummy loads; 54 frames on air, 8 receivers, 3 sessions |
| **7** | 6 | robust | robust-crawl-hold | robust | 3.3 | 1.4 | 643 | -22.7 | -32.5 | 9.8 | -22.7 (crawl) / — | 28/48 | 33/64 | -18.5 | 7844 (chelan_wa) | crawl surface (own acquisition); bench: decoded through IC-7300/FTX-1F on dummy loads, 9/12 frames at -21.8 dB@4k as the p9-L384 arm it was re-pointed at; 33 frames on air, 7 receivers, 5 sessions |

**Deleted at v5** (the W-v5 renumbering, owner 2026-10-21): the retired coherent rungs (v4 indices 1, 2, 4, 5, 7, retired from selection 2026-10-09..12, each replaced by its 4x twin or rung 0) and the reserved floor-family indices (v4 9-15). Records dated before 2026-10-21 number rungs the v4 way; the map is `docs/reference/v5_rung_map.md`, and the corpus tools translate on load.

**Flown variants (not ladder rungs):**

| key | what | on air: blocks | on air: frames | deepest dB@4k | furthest km |
|---|---|---|---|---|---|
| 17-b50 | rung 5 BEFORE its 2026-10-11 re-point onto the comb (binary 50-baud R3 payload): every rung-17 frame flown up to then | 22/54 | 24/63 | — | 9213 (newzealand_9212km) |
| 18-m2 | rung 6 BEFORE its 2026-10-02 P9 re-point (binary 25-baud R3 payload): every rung-18 frame flown up to then | 50/93 | 66/136 | — | 9213 (newzealand_9212km) |
| 4-L48 | rung 4 with an L48 preamble (P11's A/B arm; rung 4's shipped preamble since gate 9, 2026-09-28 -- the rung-4 row above is the L192 corpus) | 10/20 | 28/62 | -12.3 | 7780 (adelaide) |
| 6-L192 | bench arm | 8/15 | 12/23 | — | 7844 (chelan_wa) |
| 7-L48 | bench arm | 0/8 | 0/8 | — | 0 () |
| 7-L48-k96 | A7 (a) short control frame (4.16 s) | 4/6 | 8/12 | -13.6 | 7780 (adelaide) |
| 7-L96 | bench arm | 4/16 | 14/40 | -7.8 | 9213 (newzealand_9212km) |
| 8-L48 | bench arm | 2/34 | 2/73 | -4.9 | 7844 (chelan_wa) |
| 9-L48 | bench arm | 5/8 | 15/32 | -9.5 | 9213 (newzealand_9212km) |
| mid-100-m8 | bench arm | 1/4 | 3/12 | — | 2068 (taiwan) |
| mid-200-m8 | bench arm | 1/4 | 3/12 | — | 2068 (taiwan) |
| v4-1 | bench arm | 0/38 | 0/107 | — | 0 () |
| v4-2 | bench arm | 0/52 | 0/145 | — | 0 () |
| v4-4 | bench arm | 15/2025 | 19/2609 | -3.9 | 3244 (philippines) |
| v4-5 | bench arm | 0/38 | 0/107 | — | 0 () |
| v4-7 | bench arm | 13/70 | 114/472 | -0.6 | 3244 (philippines) |
| v4-9 | bench arm | 0/9 | 0/9 | — | 0 () |

## Declared preamble + evidence (robust rungs)

Rule (owner gate 9, 2026-09-28): the shortest preamble with P(acquire) ≥ 0.98 at the rung's own declared floor, T7's acquire-vs-decode split on the shipped receiver (`passband-sim`, `ccir_moderate` + 8 Hz dial, own acquisition, per-arm noise-calibrated threshold at 5% false acquire). Cells are P(acquire) by threshold / by timing truth, then FER, at the floor, with n (pooled over independent seed sets). `docs/bench_results/per_rung_preamble_2026-09-28.md`; regenerate with `scripts/run_per_rung_preamble.py`.

| rung | floor dB@4k | declared | key-down s | rule pick (threshold / timing) | L48: P(acq) / FER (n) | L96: P(acq) / FER (n) | L192: P(acq) / FER (n) | L384: P(acq) / FER (n) | status |
|---|---|---|---|---|---|---|---|---|---|
| 4 | -11.0 | L48 | 29.68 | L48 / L48 | 0.991/0.984 / 0.048 (640) | 1.000/1.000 / 0.030 (640) | 1.000/1.000 / 0.017 (640) | 1.000/1.000 / 0.016 (128) | SHIPPED L48 (gate 9); `16-L192` flies as the control arm. On air 2026-09-27: L48 6/16 frames vs L192 4/16 (tie) |
| 5 | -17.5 | L192 | 17.72 | L192 / L192 | 0.727/0.734 / 0.344 (128) | 0.953/0.961 / 0.125 (128) | 1.000/1.000 / 0.086 (128) | 1.000/1.000 / 0.062 (128) | L192, the rule's pick |
| 6 | -22.5 | L384 | 45.76 | L384 / L384 | 0.336/0.281 / 0.734 (128) | 0.773/0.742 / 0.273 (128) | 0.951/0.961 / 0.055 (384) | 1.000/1.000 / 0.013 (384) | SHIPPED L384 (owner gate 2026-09-28: its own L192 fails the rule at its floor). Cells are the PRE-re-point geometry at its -20.0 floor; at the re-pointed -22.5 floor L384 is an OPEN HOLD (0.977 at -22.0, unmeasured at -22.5; `run_per_rung_preamble.SWEPT_FLOOR_DB`) |
| 7 | -11.0 | L192 | 25.56 | L48 / L96 | 0.998/0.967 / 0.108 (640) | 1.000/1.000 / 0.059 (640) | 1.000/1.000 / 0.066 (640) | 1.000/1.000 / 0.023 (128) | STAGED: fly `19-L96` (and `19-L48`) vs L192. L48 passes the rule on the threshold only, and costs payload FER at the floor |
| 8 | -2.0 | L192 | 13.26 | L48 / L48 | 1.000/1.000 / 0.066 (512) | 1.000/1.000 / 0.045 (512) | 1.000/1.000 / 0.041 (512) | 1.000/1.000 / 0.039 (128) | STAGED: fly `20-L48` vs L192 (payload FER not significantly worse at the floor, 33:20 p = 0.10) |
| 9 | -7.0 | L192 | 18.16 | L48 / L48 | 1.000/0.994 / 0.117 (512) | 1.000/1.000 / 0.094 (512) | 1.000/1.000 / 0.098 (512) | 1.000/1.000 / 0.086 (128) | STAGED: fly `21-L48` vs L192 (52:42 p = 0.35 at the floor; both arms sit on the FER 0.10 line) |
| 14 | -14.4 | L192 | 42.76 | LNone / LNone | — | — | — | — |  |
| p9-L384 (arm) | −22.5 (P9) | L384 | 45.76 | by construction (P9, gate 7) | — | — | — | 0.98 / 0.062 at −22.5 (128, P9's harness) | flyable arm for the A/B against rung 6; not a rung |
