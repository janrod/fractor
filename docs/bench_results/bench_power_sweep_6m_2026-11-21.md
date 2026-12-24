# The bench at the owner's power limits, the dummy-load coupling profile, and rung 0 on 6 m (2026-11-21)

Dated record; not edited after the fact. Evidence class `RF-bench`. Code `35060db` on both stations, shipped defaults,
no `--doppler`, `--top-rung` on both for every session here. Follows [B1c](b1c_bench_2026-11-21.md) the same morning.
Owner 2026-11-21: IC-7300 up to 35 W (the dummy's continuous limit), FTX-1F up to 10 W (battery); a sweep through
every band both rigs cover, then 6 m, each with the owner's explicit yes after an exact transmit plan. Every key-down
went through `radio.band_plan.check_transmit` on the read-back dial (JA, 2648 Hz). Data and drivers:
`~/fractor-bench-data/2026-11-21_bench` (`leg2.sh`, `sweep.sh`, `sweep.csv`, `sweep.log`). Both rigs restored to
28.580 MHz at bench power (IC-7300 0.0745 / PREAMP 1, FTX-1F 0.5 / AMP1) at the end, PTT 0.

## Power on 28.580 MHz

| session | direction and power | SNR on DATA (dB@4k) | DATA rungs | span | retransmits | delivered |
|---|---|---|---|---|---|---|
| s208 | FTX 10 W → IC, PREAMP 1 | +9.2…+11.3 | 12, 2, 11 | 250 s | 4 | 20 kB bit-exact |
| s209 | FTX 10 W → IC, PREAMP 2 | robust CONNECT −5.4 | 9 | stopped at 106 s | — | stopped (stations SIGTERMed first, PTT 0) |
| s210 | IC 35 W → FTX | +6.4…+7.7 | 13, 11 | 291 s | 0 | 20 kB bit-exact |

The IC-7300's second preamp costs about 20 dB on this path (robust read +15.5 → −5.4), likely front-end overload on
the leaked signal, as the FTX-1F's AMP2 does. Power alone tops out near +11 dB@4k on 28.580: short of rung 0 (17.9).

## The coupling profile

Keyed 2.5 s 1500 Hz tones, IC-7300 9.8 W, FTX-1F 5 W, PKTUSB and preamps set explicitly at each point (a band change
recalls the band-stacking register) and read back; in-band tone SNR (1.4–1.6 kHz peak over the 2.0–2.6 kHz median).
0.9 dB is the metric's floor: the capture holds no keyed energy (checked at 3.798 MHz, −31 dBFS flat). 10.135 MHz
dropped: the 10 MHz segment's 2 kHz limit refuses the waveform's 2648 Hz. All 15 points read back as planned; no key-
down refused; every unkey verified.

| dial (MHz) | IC → FTX (dB) | FTX → IC (dB) |
|---|---|---|
| 1.850 | 2.8 | 0.9 (not heard) |
| 3.555 | 3.5 | 0.9 (not heard) |
| 3.798 | 4.9 | 0.9 (not heard) |
| 7.115 | 15.7 | 4.6 |
| 14.225 | 28.1 | 29.3 |
| 18.124 | 12.2 | 13.3 |
| 21.110 | 18.4 | 28.2 |
| 21.300 | 16.9 | 29.1 |
| 24.960 | 33.1 | 31.6 |
| 28.135 | 26.3 | 28.0 |
| 28.580 | 27.3 | 30.7 |
| 29.150 | 28.3 | 32.8 |
| 50.535 | 41.0 | 40.6 |
| 51.950 | 33.7 | 37.8 |
| 53.450 | 30.7 | 39.6 |

The 28.580 reference repeats the morning's 24.4 / 29.7 dB within about 2 dB (+1.2 dB of it the IC-7300's higher power).
Pickup rises with frequency, as the owner expected (short leakage radiators), with a null at 18 MHz and an asymmetry on
21 MHz; 50.535 MHz couples 10–14 dB better than 28.580.

## 6 m: rung 0 from default stations

Both rigs to 50.535 MHz PKTUSB (passes JA at 2648 Hz), FTX-1F 10 W, IC-7300 35 W. Drive calibration ran on 6 m: the
IC-7300 keys its coherent rungs at peak 0.045 (natural, 64-QAM capped at the linear drive), the FTX-1F at 0.220
(R3). The emission on 6 m was not measured.

| session | direction | SNR on DATA (dB@4k) | DATA frames by rung (sent / decoded) | span | retransmits | delivered |
|---|---|---|---|---|---|---|
| s211 | FTX 10 W → IC | +19.5…+20.0 | rung 0: 31 / 31; rung 12: 52 / 45 | 398 s | 21 | 20 kB bit-exact |
| s212 | IC 35 W → FTX | +18.8…+22.4 | rung 0: 93 / 93 (three bursts); rung 12: 35 / 35; rung 13: 5 / 5 | 385 s | 58 | 20 kB bit-exact |

1. **Rung 0 delivers on RF from a default station**, both directions, no `--doppler`: 124 of 124 rung-0 frames
   decoded at +20.0…+20.9 dB@4k. Before the T/2 Doppler feed (`bfcea75`) no default station could key it.
2. **The drift reading locks the top rungs above 0.5 Hz.** On 6 m the tracker read 0.16–1.10 Hz on the static path
   (s211: 0.205, 0.942, 1.078, 0.228, 1.016, 1.096). Above `_SURFACE_MAX_DOPPLER_HZ = 0.5` (`arq/rate_control.py`) a
   coherent rung has no measured curve, so the gated rungs fall back to the 0.15 Hz gate and rungs 0, 1, 11 and 15 are
   locked. Rung 0 flew only after a reading under 0.5 Hz or in a window where a rung switch had just reset the
   tracker. The drift in Hz scales with the carrier, so 6 m reads about twice 10 m. This corrects B1c's "costs pricing,
   not access": below 0.5 Hz it costs pricing, above it access.
3. **Rung 15 not reached**: +22.4 dB@4k at best against its 23.7 dB floor plus 1 dB step-up margin, near the rigs'
   +22 dB receive ceiling (`rig_receive_ceiling_2026-10-18.md`).
4. **Retransmits with nothing lost**: s212 re-sent 58 frames while the responder decoded 133 of 134 DATA frames; three
   reply windows missed on a +20 dB path, one slot overrun of 43 s, the fade fallback to robust rung 8 for one frame.
   At rung 0 a re-sent burst is 31 frames. The declared slot had risen to 2.07 s by then (the latency history absorbs
   the day's late replies). BACKLOG 2q.
5. **The robust SNR read is unreliable both ways**: s212's robust CONNECT read +7.2 dB against +20…+22 coherent
   (s203 read 4 dB high). C-ref's input is noisier than one offset.

## Next

- 2p (owner gate): the estimator change; its falsifier must include a 6 m-scale drift (about 0.1 Hz/s).
- 2q: the stack-sim A/B, then the late-reply re-send trace on these logs.
- A 6 m emission measurement through the PA before any 6 m traffic beyond the bench (G2 was measured on 28 MHz).

## Addendum, the same day: the scorecard

No rung changes level: bench evidence is RRL 5 by definition, and every level above needs `real-HF` frames. Rungs 0
and 15 stay at 5; rungs 1 and 12 at 6; the rest at 7. The ladder scorecard's bench citations now carry this morning:
rung 0's two-way ARQ delivery on 6 m, and the first bench citations for rungs 5, 7, 9, 11, 12 and 13, whose
on-air levels had no bench step under them. What raises a level is a sky flight: rung 0 (0 of 283 frames on air) and
rung 15 (never flown on air) to 6; rungs 1 (4 frames) and 12 (5 frames) to 7. The scorecard was edited by hand and the
generator's table updated to match (BACKLOG 2r: the generator has drifted from the committed rows since the v8 flip).
