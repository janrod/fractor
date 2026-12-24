# P-drive option 2: rule R3 on the measured ramps of both rigs (2026-10-18)

Dated record; not edited after the fact. An evaluation of rule R3 (`radio.drive_calibration.pick_r3`;
[`prd_drive_calibration_2026-10-18.md`](../reference/prd_drive_calibration_2026-10-18.md) §6, falsifiers and amendment
written before this run) on the five `RF-bench` ramps already measured: the FTX-1F's
([`drive_step0_2026-10-18.md`](drive_step0_2026-10-18.md)) and the IC-7300's ([`p_emit_ic7300_2026-10-18.md`](p_emit_ic7300_2026-10-18.md)).

| series | R1 picks | R3 decides (JUMP 0.40 and 0.35 alike) | width there | same as R1 |
|---|---|---|---|---|
| FTX-1F rung 8, RFPOWER 0.6 | 0.045 | 0.045 | 2640 Hz | yes |
| FTX-1F rung 0, 0.6 | 0.045 | 0.045 | 2640 Hz | yes |
| FTX-1F rung 8, 1.0 | 0.066 | 0.066 | 2640 Hz | yes |
| FTX-1F rung 0, 1.0 | 0.066 | 0.066 | 2640 Hz | yes |
| IC-7300 rung 8, 0.8 W | 0.03 | **natural drive, uncapped** | 2520 Hz | no (the point) |

* F1 passes: every decision is a measured-clean drive. F2 passes: the IC-7300 keys its natural drive. F3 passes:
  the FTX-1F picks are R1's.
* F4 fails at `JUMP = 0.40` (smallest abrupt step 0.75 < 0.80) and passes at 0.35 (2.1× and 2.2×); the shipped default
  is 0.35, the owner's call.
* As the PRD states, `JUMP` is chosen on these same five series: this checks consistency, not prediction.

Built as the station's opt-in `--drive-rule r3` (R1 stays the `--calibrate-drive` default). Before default-on: the
landing check on both rigs on the bench, and a third rig's ramp if one is at hand.
