# P-drive: the station's `--calibrate-drive` on the FTX-1F, and the landing check (2026-10-18)

Dated record; not edited after the fact. Evidence class `RF-bench`. Built to
[`prd_drive_calibration_2026-10-18.md`](../reference/prd_drive_calibration_2026-10-18.md) with rule R1 (owner
2026-10-18, after [`drive_step0_2026-10-18.md`](drive_step0_2026-10-18.md)); the landing falsifier is the PRD's §5,
written before the build.

**What was built.** `radio/drive_calibration.py` (R1: key a short anchor-rung burst at each step of the ladder
0.02…0.32, read ALC 0.5 s in from a thread, stop at the first step off the floor, keep the step below) and the
station's `--calibrate-drive` (opt-in): after the band-plan, antenna and preflight gates, a CW ID of its own,
then the ramp through `run_transaction` under the watchdog; the pick drives the coherent rungs only (the FSK
rungs measured clean at their natural drive); no qualifying drive refuses to transmit. Unit tests 8/8 on the
Step 0 series; reachability row `drive_calibration` (`opt_in`).

**Two real sessions, FTX-1F initiator → IC-7300 responder, 28.580 MHz, 1 kB.**

| RFPOWER | ramp (peak → ALC) | pick | session |
|---|---|---|---|
| 0.6 | 0.020 → 0.078, 0.030 → 0.078, 0.045 → 0.078, 0.066 → 0.094, 0.100 → 0.703 | **0.066** | delivered, 0 retransmits; data on rung 24 (2678 bps); CONNECT heard at +12.1 dB@4k |
| 1.0 | 0.020…0.100 → 0.078 each, 0.150 → 0.641 | **0.100** | delivered, 0 retransmits; rung 24; CONNECT +15.2 dB@4k |

At the default drive the same direction read +6.2 dB@4k in run 6 of C-turn: the clean drive put more of the
energy in band. The ALC reading near the onset varies run to run (Step 0 read 1.0 at 0.066 on 0.6 and at 0.10 on
1.0; the ramps read the floor there), so R1's pick can land a step higher than Step 0's.

**Landing check: every coherent rung at the pick, through the PA, on the AirSpy** (all blocks valid, margins
56–60 dB).

| rung | RFPOWER 0.6 at 0.066: −26 dB / 99% | RFPOWER 1.0 at 0.100: −26 dB / 99% | default drive, for comparison |
|---|---|---|---|
| 0 (16-QAM) | 2640 / 2340 Hz | 2650 / 2340 Hz | 3310 Hz (0.6) |
| 8 (BPSK) | 2650 / 2350 Hz | 2680 / 2360 Hz | 3380 / 4690 Hz |
| 22 (BPSK, NR) | 2670 / 2350 Hz | 2680 / 2360 Hz | 3580 / 4780 Hz |
| 24 (16-QAM ×4) | 2650 / 2330 Hz | 2650 / 2340 Hz | — |
| 27 (64-QAM ×4, in-process) | 2630 / 2320 Hz | 2640 / 2330 Hz | 2910 Hz (0.6) |

## Verdict, by the landing falsifier as written

* **Clause 1, every coherent block ≤ 2800 Hz at the calibrated drive: holds on the FTX-1F at both powers**
  (worst 2680 Hz; Japan's 99% ≤ 2360 Hz).
* **Clause 2, the pick no more than 3 dB under the highest drive at which all rungs pass:** holds at 1.0 (the
  pick is 0.10, the highest clean drive; 0.15 splatters). At 0.6 it **fires by its letter**: the highest clean
  drive was 0.10 (rung 8 2700 Hz in Step 0) and the pick 0.066 is 3.6 dB under it, the ladder's own step. The RF
  output does not differ (ADC peak 0.13 at 0.066 against 0.115–0.137 at 0.10; the ALC already holds it), so the
  clause's purpose, not to give up signal, is not touched. Owner's call.
* **Not yet measured:** the IC-7300 leg (it needs the AirSpy beside it), and the ramp's own listen-before-talk,
  both preconditions for making it the default.
