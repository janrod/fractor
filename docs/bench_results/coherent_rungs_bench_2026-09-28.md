# Coherent rungs 1–6 through real radios — 2026-09-28 (`RF-bench`)

IC-7300 (10 W) ↔ FTX-1F (3 W) into dummy loads, leakage-coupled, 7.065 MHz, antenna interlock
`dummy`. `scripts/bench/two_station_bench/run_direction.py`: readiness → level sweep on rung 8
(peak 0.45 chosen, OOB ≤ 6 dB) → 4 frames per rung per receiver configuration, decoded through
`RungLink` (the shipped receiver: T/2, 6 taps = `T2n6`; symbol-spaced `n6`/`n12` and `T2n12` shown
for reference). Bench SNR@4k at the chosen level: **31.0 dB** into the FTX-1F, **18.4 dB** into the
IC-7300 (uncalibrated estimator).

| rung | IC-7300 → FTX-1F, T2n6 (shipped) | FTX-1F → IC-7300, T2n6 (shipped) |
|---|---|---|
| 8 (control) | 4/4 | 4/4 |
| 6 · 8-PSK safe | 4/4 | 4/4 |
| 5 · 16-QAM safe | 4/4 (symbol-spaced 0/4) | 4/4 |
| 4 · QPSK | 4/4 | 4/4 |
| 3 · 8-PSK | 4/4 | 4/4 |
| 2 · 16-QAM r1/2 | 4/4 (symbol-spaced 0/4) | 4/4 |
| 1 · 16-QAM r3/5 | **0/4 in every configuration** (AMP2 overload — 4/4 on IPO, see 2026-09-29) | 4/4 |

**Reading.** Every coherent rung 1–6 decodes bit-exact through real transmit and receive chains,
so each carries `RF-bench` evidence (RRL 5). Rung 1 fails only into the FTX-1F, at 31 dB — not an
SNR shortfall (it decodes at 18.4 dB into the IC-7300); it matches the known FTX-1F receive
weakness on 16-QAM (memory `ftx1f-16qam-equalizer-span`), here at the highest-rate 16-QAM code
tried, where even 12 taps do not rescue it. Open, not diagnosed. The symbol-spaced losses on rungs
2/5 into the FTX-1F reproduce why T/2 is the station default.

## 2026-09-29 — rung 0 added, and the FTX-1F failure diagnosed: its receive preamp (`RF-bench`)

Same bench, same harness, rungs 8/0 (and 1 on the re-fly), peak 0.45, 4 frames per configuration.

| path | FTX-1F preamp | snr4k | LS41 quality | rung 8 | rung 0 · 16-QAM r3/4 | rung 1 |
|---|---|---|---|---|---|---|
| IC-7300 → FTX-1F | **AMP2** | 30.2–30.5 | 6.8–8.0 dB | 4/4 | **0/4 every config** (190–320 bit errors/frame) | — |
| FTX-1F → IC-7300 | — | 18.0–18.3 | 17.4–22.6 dB | 4/4 | 4/4 every config | — |
| IC-7300 → FTX-1F | **IPO (off)** | 20.8–21.6 | 11.3–13.0 dB | 4/4 | **4/4 every config** | **4/4 every config** |

**Reading.** With AMP2 the FTX-1F read 30 dB of SNR yet only 7–8 dB of equalizer-fit quality — a
distortion-limited receiver, which BPSK survives and 16-QAM does not. Switching the preamp off
cost ~9 dB of SNR and **raised** the fit quality ~4–5 dB, and rungs 0 and 1 then decode 4/4 in
every receiver configuration, symbol-spaced included. So the rung 1 "0/4 into the FTX-1F" above,
and rung 0's 0/4 on AMP2, were **receive-chain overload in the FTX-1F on its high-gain preamp**, not
the waveform. Rung 1's open item is closed; rungs 0 and 1 both carry `RF-bench` evidence. Operating
note: run the FTX-1F on IPO (or AMP1, untested) for 16-QAM on a strong path. The earlier 16-QAM T/2
finding (memory `ftx1f-16qam-equalizer-span`) may share this cause — its preamp setting was not
recorded, so it is a hypothesis, not a conclusion.

### Preamp sweep, same session — is the 2026-09-15 T/2 finding the preamp? (`RF-bench`)

IC-7300 → FTX-1F, rungs 8/5/2/1/0, peak 0.45, 4 frames per receiver configuration, the three
FTX-1F preamp settings flown back to back (IPO → AMP2 → AMP1). `n6` is symbol-spaced 6 taps;
`T2n6` is the shipped station default (T/2, 6 taps).

| preamp | snr4k | LS41 quality | rung 8 | rung 5 | rung 2 | rung 1 | rung 0 |
|---|---|---|---|---|---|---|---|
| IPO  | 20.8–23.0 | 11.2–13.2 | all 4/4 | all 4/4 | all 4/4 | all 4/4 | all 4/4 |
| AMP1 | 30.5–30.8 | 13.1–13.5 | all 4/4 | all 4/4 | all 4/4 | all 4/4 | all 4/4 |
| AMP2 | 30.2–30.5 | 7.4–8.4 | all 4/4 | all 4/4 | n6 3/4 · T2n6 4/4 | n6 0/4 · T2n6 2/4 · T2n12 3/4 | **0/4 every config** |

**Reading.** AMP2 reads the same SNR as AMP1 but ~5 dB worse equalizer-fit quality, so AMP2 adds
distortion, not noise — a front end in compression on a strong bench signal. On IPO and AMP1 every
16-QAM rung decodes **symbol-spaced**, so the 2026-09-15 finding that the FTX-1F needs T/2 spacing
for 16-QAM is best explained as AMP2 overload (its preamp setting was never recorded; this is the
paired control it lacked). T/2 still buys real margin on a degraded receiver (AMP2: rung 1 0/4 →
2/4, rung 2 3/4 → 4/4) and costs nothing on a clean one, so it stays the default — but it is a
robustness margin, not a requirement of this radio. Operating rule: **FTX-1F on AMP1 (best
quality) or IPO for strong signals; never AMP2 on a strong path.** Evidence class `RF-bench`, one
session, 4 frames per cell.

### IC-7300 receive front end, same session (`RF-bench`)

FTX-1F → IC-7300, rungs 8/5/2/1/0, peak 0.45, 4 frames per configuration; each setting applied
over CAT and verified by readback before keying (PREAMP index 0/1/2, ATT 0/20).

| IC-7300 setting | snr4k | LS41 quality | all rungs, every equalizer |
|---|---|---|---|
| OFF | 18.2 | 20.3 | 4/4 |
| P.AMP1 | 16.7 | 20.7 | 4/4 |
| P.AMP2 | 12.9 | 21.0 | 4/4 |
| ATT 20 dB | 9.2 | 9.0 | 4/4 |
| panel "ATT" 20 dB (audio-scope display ATT; CAT read 0) | 18.1 | 20.0 | 4/4 — no effect, as expected |

**Reading.** Unlike the FTX-1F, the IC-7300 does not compress at any preamp setting: equalizer-fit
quality holds at 20–21 dB. The preamps *lower* the reported snr4k (18.2 → 16.7 → 12.9) while the
fit quality stays put, so the in-band signal is unchanged and the SNR estimator is picking up
noise the preamp raises outside the signal — the bench's noise is not receiver-limited, and the
preamp buys nothing here. The 20 dB receiver ATT costs ~9 dB and every 16-QAM rung still decodes at
9 dB@4k. Operating rule for the IC-7300: **OFF on strong paths**; the preamp is harmless but
pointless on this bench. See `docs/reference/bench_inventory.md` for the two IC-7300 "ATT" controls.
