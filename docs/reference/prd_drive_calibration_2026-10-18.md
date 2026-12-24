# PRD — drive calibration at bring-up (BACKLOG P-drive, owner gate 2026-10-18)

**Status: gated 2026-10-18 (owner, from options: "calibrate at bring-up"); Step 0 run 2026-10-18 and its
falsifier fired (the ALC reading does not predict the width; [record](../bench_results/drive_step0_2026-10-18.md));
owner chose R1. **Built 2026-10-18 as the opt-in `--calibrate-drive`; on the FTX-1F its picks keep every coherent rung
at 2630–2680 Hz at both powers** ([record](../bench_results/drive_calibration_landing_2026-10-18.md)); the IC-7300 leg and
a listen-before-talk for the ramp come before any default change.** Evidence: [`p_emit_ftx1f_2026-10-18.md`](../bench_results/p_emit_ftx1f_2026-10-18.md).

## 1. The problem, measured

With no `--tx-peak` the station keys the coherent rungs at the waveform's natural peak (0.32–0.42). On the
FTX-1F the ALC holds the RF output flat from an audio peak of 0.066 up and compresses the peaks harder the more
audio it gets: rungs 0/8/22/27 measure 2910–3580 Hz at −26 dB at RFPOWER 0.6 and 4690–4780 Hz at 1.0, over the
US 2800 Hz (`RF-bench`, 2026-10-18). Rung 8 is 2660 Hz at 0.066 and 2640 Hz at 0.03. The FSK rungs are clean at
their natural drive. The IC-7300's G2 pass was measured at a calibrated 0.066, its default unmeasured.

## 2. Research — the baseline copied and the improvement

* **Baseline (every incumbent on a sound-card radio):** WSJT-X, fldigi, VARA and Winlink's guidance is to set
  the audio drive so the rig's ALC does not deflect, by the operator, from the front-panel meter. Nothing
  enforces it, and a hot drive is the common cause of wide digital signals on the bands.
* **Improvement:** do it in the station, from the rig's own ALC meter over CAT (`l ALC`, readable on the
  IC-7300 and the FTX-1F, 2026-10-18), once at bring-up, and keep the result per rig.

## 3. The solution and its cost

* At bring-up (and on `--calibrate-drive`), on the rig's dial and through the band-plan interlock and the
  antenna interlock like every key-down: key a coherent test burst (rung 0's waveform, the highest PAPR of
  the coherent family) at an ascending ladder of audio peaks from 0.02 (×1.25 a step), read ALC through the
  station's rigctld during each step, and stop at the first step whose ALC exceeds the threshold `A`. The
  calibrated coherent drive is the step below it. Stored per rig (`.env` `FRACTOR_TX_PEAK`) with the date,
  the RF power and the ALC readings; `--tx-peak` still overrides.
* Costs: a few seconds of keyed test signal at bring-up (CW ID first, as any key-down); a lower coherent
  drive costs SNR at the far end where the default was over the ALC knee anyway (the RF output did not rise
  above 0.066 on the FTX-1F); a rig whose ALC cannot be read falls back to requiring `--tx-peak`.

## 4. Step 0 — the threshold, falsifier written 2026-10-18 before the run

Step 0 measures the joint curve on the FTX-1F (AirSpy beside it): rung 8 and rung 0 bursts at the audio
ladder 0.02…0.42, RFPOWER 0.6 and 1.0, the ALC reading during each burst and the −26 dB width on the AirSpy.
* It finds `A`: the largest ALC reading at which every block is ≤ 2750 Hz (50 Hz under the US limit).
* **It fails** if no single `A` separates clean from wide blocks at both powers (the ALC reading would then
  not predict the width, and the rule has to be the width itself).

## 5. Landing falsifier, written 2026-10-18 before the build

The station's calibration, run on each rig at RFPOWER 0.6 and 1.0, picks a drive at which rungs 0, 8, 22 and
the rung-27 candidate all measure ≤ 2800 Hz at −26 dB through the PA, and which is no more than 3 dB under
the highest drive that does. It fails on any coherent block over 2800 Hz at the calibrated drive. The
IC-7300 leg needs the AirSpy beside the IC-7300.

## 6. Option 2: rule R3, a cap only where the ALC compresses abruptly (owner 2026-10-18; written before evaluation)

**Why.** On the IC-7300 the ALC rises steadily with drive (0.19 → 1.00 over the ladder) and the emission stays at
2520–2550 Hz at every drive to the natural peak and 0.8–9.4 W; R1 picks 0.03 there, about 23 dB of drive for no
emission gain (`p_emit_ic7300_2026-10-18.md`, `p_emit_ic7300_power_2026-10-18.md`). On the FTX-1F the ALC is
nearly a switch (0.078 → 0.75–0.92 in one step) and the splatter follows one or two steps later
(`drive_step0_2026-10-18.md`). The owner chose a rule that tells the two apart.

**Rule R3.** On the ascending ladder readings: if any one step raises the ALC by at least `JUMP = 0.40` (of the
meter's full scale), cap as R1 does, at the step before the first such jump. If the ALC leaves its floor
(R1's `FLOOR_MARGIN`) but never jumps, do not cap: the coherent rungs key at the station's natural drive. If it
never leaves its floor, refuse, as R1 does. `JUMP` sits between the smallest abrupt step measured (0.75) and the
largest gradual one (0.16).

**Falsifiers, on the five recorded series** (FTX-1F rung 8 and rung 0 at RFPOWER 0.6 and 1.0; IC-7300 rung 8 at 0.8 W):
* F1: every R3 decision is a measured-clean drive (−26 dB ≤ 2750 Hz), the natural drive included where R3 does not cap;
* F2: on the IC-7300 R3 does not cap (it keys within 3 dB of the highest measured-clean drive);
* F3: on the FTX-1F R3 picks exactly what R1 picks (the landed behaviour is unchanged);
* F4: the measured separation holds a margin: the smallest abrupt step ≥ 2 × `JUMP` ≥ 4 × the largest gradual one.

**Honest limit.** `JUMP` is chosen on these same five series, so F1–F4 check consistency, not prediction. What can
prove R3 wrong is a third rig, or a gradual-ALC rig that splatters at its natural drive. Before default-on: the
station's `--calibrate-drive` with R3 landed on both rigs (§5's landing check), and a third rig's ramp if one is at hand.

**Amendment, 2026-10-18 (before any evaluation run, flagged for the owner).** F4 as written fails by arithmetic at
`JUMP = 0.40`: the smallest abrupt step, 0.75, is under 2 × 0.40. The data were in hand when §6 was drafted, so this
is a drafting error, not new evidence. At `JUMP = 0.35` both margins hold (0.75 / 0.35 = 2.1, 0.35 / 0.16 = 2.2). R3
is built with `JUMP` a parameter, default 0.35; the evaluation reports F1–F3 at both values. Which value ships is
the owner's call.
