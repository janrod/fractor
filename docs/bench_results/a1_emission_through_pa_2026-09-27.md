# A1 — the emission measured through the PA: every family, every power, both jurisdictions — 2026-09-27

**Evidence class: `RF-bench`.** IC-7300 into a dummy load (rated 250 W for 5 s, 35 W
continuous), 14.118 MHz PKTUSB, keyed through `run_active_sounding.py`'s interlocked path
(`check_transmit` on the read-back dial, CW ID each session). Receiver: AirSpy HF+ Discovery by
**leakage** pickup (no attenuator or tap exists on this bench, `docs/reference/bench_inventory.md`),
768 kS/s, AGC off, attenuator 0. Power is set by `--drive-as-rf-power` and read back over CAT per
block; audio held at the A4b calibrated `--tx-peak 0.066` (ALC just deflecting). Analysis:
`scripts/analyze_a1_emission.py`, which subtracts the lead-in noise PSD before integrating and
applies the same two width conventions as `modem.spectrum` (RBW 10 Hz, block interior only).

## Result — 18 blocks, all pass

| rung (family) | RF power set/read | ALC | SWR | margin dB | ADC peak | −26 dB width | 99% width |
|---|---|---|---|---|---|---|---|
| 0 (16-QAM, PAPR 9.4 dB) | 4.7 → 100% | 0.03–0.46 | 1.0 | 55–70 | ≤ 0.07 | **2520–2540 Hz** | 2330–2350 Hz |
| 8 (BPSK) | 4.7 → 100% | 0.19–0.58 | 1.0 | 54–73 | ≤ 0.07 | **2530–2550 Hz** | 2330–2400 Hz |
| 16 (crawl) | 9.8 → 34.9% | 0.29–0.55 | 1.0 | 71–80 | ≤ 0.04 | 500 Hz | 920–930 Hz |
| 20 (M-ary) | 9.8 → 34.9% | 0.34–0.61 | 1.0 | 74–83 | ≤ 0.04 | 1640 Hz | 1560 Hz |

Coherent rungs at 5, 10, 25, 50, 75 and 100 W (keys ≤ 4.1 s, the load's pulse rating); crawl and
M-ary at 10, 25 and 35 W (13–15 s frames, the load's continuous rating). Every block had ≥ 54 dB of
margin over the noise floor (the −26 dB edge needs ~40) and the AirSpy never approached clipping.

## What it settles

- **USA (47 CFR §97.3(a)(8), §97.307: −26 dB width ≤ 2800 Hz on 160–10 m): PASS at every power
  up to the rig's 100 W**, worst case 2550 Hz, 250 Hz of margin. **Japan (99% power ≤ 3000 Hz):
  PASS** everywhere, worst case 2400 Hz. IARU R1's 2700 Hz (a band-plan recommendation, measured
  here on the −26 dB convention) also passes at every point.
- **The width does not grow with power.** IMD3 at −25…−35 dBc was the mechanism feared to push the
  −26 dB edge past 2800 Hz (A1's row); across 5 → 100 W the coherent −26 dB width moves by 30 Hz
  and shows no trend. At the calibrated drive the PA is not the limit.
- **Through the PA the coherent emission is ~110 Hz narrower than the generated waveform** (2520–2550
  vs 2648 Hz at −26 dB); the IC-7300's transmit filter is the plausible reason (not isolated).
- The crawl and M-ary families reproduce their generated widths (rung 20: 1640 vs 1634.3 Hz).

**Max-average-power line (this rig, this drive):** compliant at any RF power setting up to 100 W
for the coherent family, and at ≤ 35 W for the long-frame families (the limit there was the dummy
load, not the emission). **The constraint is the AUDIO drive, not the RF power**: every point was
measured at the calibrated ALC-just-deflecting drive.

## What it does not settle

- **Over-driven audio.** A4 measured that the ALC absorbs audio overdrive, which is where
  splatter would come from. Not tested: `--tx-peak` above 0.066. That is the operating-procedure
  line A1's row anticipated. The instruction stands: drive to ALC just deflecting, never beyond.
- **One rig (IC-7300), one band, one dial.** The FTX-1F has not been measured. Other bands are
  expected to match, since the transmit filter is at IF, but they are unmeasured.
- **Leakage, not a calibrated coupler.** Relative widths are sound, with ≥ 54 dB margin and no
  clipping. No absolute emission level is claimed.
- **Rungs 19/21 and the long-frame families above 35 W** are not measured (dummy-load limit).
