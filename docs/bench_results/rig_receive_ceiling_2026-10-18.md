# T-qam-6's receive half: the rig receive chain caps the bench link near +22 dB@4k (2026-10-18)

> **Superseded in part (2026-10-19):** the ceiling held from 1 to 5 W only; at 9 W the FTX-1F read the IC-7300 at +26.5…+27.0 dB ([`r3_ic7300_power_2026-10-19.md`](r3_ic7300_power_2026-10-19.md)).

Dated record; not edited after the fact. Evidence class `RF-bench`. Why rung 27 (step-up at a +24.7 dB report)
never flew in the bench sessions of [`cap_bit6_sessions_2026-10-18.md`](cap_bit6_sessions_2026-10-18.md).

**Setup.** IC-7300 (laptop) and FTX-1F (bench-b) into close dummy loads, 28.580 MHz PKTUSB; AirSpy HF+ on the
bench-b. Sessions 114–118: 3–20 kB, FTX-1F initiator at `--tx-peak 0.066`, both `--doppler 0.05` (a dummy-load
path does not fade; the declared operand unlocks the calm rungs, and DATA rode rung 0 at 4629 bps, 0
retransmits). The SNR is the coherent per-burst estimate (`modem/snr.py`: burst power over the keyed lead-in gap).
Logs: `~/fractor-bench-data/2026-10-18b_bench/` (`s114`…`s118`, `cap22/`).

## What did not move the reading

| change | FTX-1F → IC-7300 in-burst SNR@4k |
|---|---|
| ~1 W both (sessions 111/113) | +18.4…+22.0 dB |
| ~5 W both (114, 115) | +21.5…+22.3 dB; IC-7300 → FTX-1F +21.3…+22.8 |
| IC-7300 RF gain 0.98 → 0.50 (116) | +16.2…+18.4 (lower, so not overload) |
| IC-7300 USB AF output 0.50 → 0.80 (117) | +21.5…+22.1 |
| IC-7300 equalizer 6 → 12 taps (118) | +21.9…+22.3 |

Three FTX-1F rung-0 bursts recorded raw on the IC-7300 codec decode 36/36 bit-exact offline at +21.9 dB.

## The discriminating test

The IC-7300 keyed one 12-frame rung-0 burst at each drive, recorded at once by the FTX-1F's codec and by the AirSpy:

| IC-7300 drive | AirSpy | FTX-1F receiver | gap |
|---|---|---|---|
| 0.03 | +40.7 dB | +15.8 dB | 24.9 dB |
| 0.10 | +44.7 dB | +18.9 dB | 25.8 dB |
| 0.32 | +46.7 dB | +21.1 dB | 25.6 dB |

72/72 frames bit-exact on both receivers.

## Reading

* **The transmitters are clean to about +47 dB@4k** (the IC-7300 here; the FTX-1F read +48 dB on the AirSpy the
  same morning, [`qam_tx_analogue_2026-10-18.md`](qam_tx_analogue_2026-10-18.md)).
* **The rig receive chain costs a near-constant 25 dB against the AirSpy**, so the bench link tops out near
  +21…+22 dB@4k in both directions, whatever the power, the RF gain, the USB audio level or the equalizer span.
* **So rung 27 cannot be selected through these two rigs' receivers** on this bench at any power, and the receive
  half of T-qam step 6 has its answer: the wall is the rig receiver, not the path. Rung 27 decodes off the air
  through a receiver without that loss.
* Not shown: which stage costs the 25 dB (IF filter, AGC noise, the codec), and whether a rig on a real antenna
  sees the same ceiling (band noise there usually sits above it). A wired path or a third receiver would split it.
