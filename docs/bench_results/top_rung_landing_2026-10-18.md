# T-qam step 7: rung 27's fresh landing falsifier (2026-10-18)

Dated record; not edited after the fact. Evidence class `sim` (protosim, `fer_source = "chain"`). The falsifier is
[`prd_top_rung_2026-10-14.md`](../reference/prd_top_rung_2026-10-14.md) §7, "Step 7", written before any step 7 run;
step 4's margin (M = 1 dB, [`top_rung_margin_2026-10-18.md`](top_rung_margin_2026-10-18.md)) is the selection rule.

**What was run.** `scripts/run_top_rung_protosim.py 2/3@z324 <its 2026-10-14 chain rows>`, `VARIANT=margin MARGIN_DB=1
SEEDS=32`, both arms (today's ladder, and the ladder with the rung-27 candidate appended: 64-QAM r2/3 at 4×, k = 5184,
6750 bps), 42 scenarios (the standing matrix, the deep fades, `good` / `moderate` +16…+30 dB at 3 kB and 20 kB), run
once with `ACK=frame` and once with `ACK=protocol` (the detected ACK). Rows `results/step7_2026-10-18/`.

**The falsifier, in both runs:** ≥ 1.2× median goodput in at least two `good` 20 kB cells at +20…+30 dB@4k; no scenario
below 0.95×; zero invariant violations.

## `ACK=frame`: passes

* `good` 20 kB: +20 / +22 / +24 dB 1.000×, **+26 1.356×, +28 1.892×, +30 1.892×** (three cells ≥ 1.2×).
* `moderate` 20 kB: **2.140×** at +24…+30 dB; +16…+22 dB 1.000×.
* 3 kB: 1.045× from +26 dB (`good`) and +24 dB (`moderate`), 1.000× below.
* Every other scenario 1.000×; the lowest anywhere is 1.000×. 42 × 32 sessions delivered in both arms; 0 violations.
* Rung 27 flew in 0/32 sessions below +22 dB (`moderate`) / +24 dB (`good`), and in 32/32 from +26 / +24 dB.

## `ACK=protocol`

**Passes.**

* `good` 20 kB: +20 / +22 / +24 dB 1.000×, **+26 1.331×, +28 1.857×, +30 1.857×** (three cells ≥ 1.2×).
* `moderate` 20 kB: **2.082×** at +24…+30 dB; +16…+22 dB 1.000×.
* 3 kB: 1.045× from +26 dB (`good`) and +24 dB (`moderate`), 1.000× below.
* The lowest anywhere is 1.000×; 42 × 32 sessions delivered in both arms; 0 violations.

## Verdict, by the falsifier as written

**Rung 27 passes its landing falsifier under both ACK models.** With the 1 dB step-up margin it costs nothing on any
scenario of this matrix, and from +26 dB on `good` (+24 dB on `moderate`) it moves a 20 kB transfer 1.33–2.14× faster.
This makes it a landing proposal for the owner. Two things stand outside this `sim` result:
* the bench's receive half of step 6: whether a rig's receive codec carries 64-QAM (the transmit half passed 96/96);
* drive: 64-QAM at the default drive splattered on the FTX-1F (2910 Hz, `p_emit_ftx1f_2026-10-18.md`); at the calibrated
  drive it measured 2630–2640 Hz (`drive_calibration_landing_2026-10-18.md`), so it should fly only with `--calibrate-drive`
  or a calibrated `--tx-peak`.
