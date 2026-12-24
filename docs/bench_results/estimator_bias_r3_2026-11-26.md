# Rung 3's SNR estimate measured on the chain (BACKLOG 2m, v9 plan step 5) (2026-11-26)

Dated record; not edited after the fact. Step 5 of the v9 build ([plan](../reference/plan_v9_build_2026-11-26.md)): the
bias measured before any correction is proposed (PRD §7 item 3). No falsifier: a measurement.

**Instrument.** `scripts/run_estimator_bias.py` on `main` at `4cce2ac5` (the bench-b, 2026-11-26 22:48): one frame
from the shipped `RungLink` with noise either side, the channel, the link's own receive (no genie), and the value the
link puts on the wire (`AdaptiveLink._window_snr`) against both the label (true SNR@4k) and the frame's realised SNR (the
fade's power gain over its keyed span). Known-good first: `--validate` passed (rung 3 at +20 dB AWGN decodes 1.00).
Rungs 3 and 13, AWGN and `moderate`, 40 frames a point (rung 13 from its floor), 8 Hz CFO. Evidence class: `sim`.

| rung | channel | reported − realised, dB, by true SNR dB@4k (−2, 0, +3, +6, +10) | decoded |
|---|---|---|---|
| 3 | AWGN | −0.31, −0.25, −0.22, −0.27, −0.27 | 1.00 at every point |
| 3 | `moderate` | −0.26, −0.26, −0.25, −0.25, −0.26 | 0.65 at −2, 1.00 from +6 |
| 13 | AWGN | (from +3) +0.04, −0.03, −0.01 | 1.00 |
| 13 | `moderate` | (from +3) +0.01, −0.02, −0.00 | 0.90 at +3, 1.00 at +10 |

- **Rung 3's estimator reads a constant 0.25 dB low** against the realised SNR, on both channels and across the band
  (IQR 0.07-0.47 dB on AWGN); rung 13's reads within 0.04 dB. That is stack-sim's finding (rung 3 at 5.73 against
  rung 13's 6.03 at a scheduled +6.0 dB, `crawl_budget_and_estimator_2026-11-14.md`) reproduced on the chain, and it is
  the estimator's own error, not the fade's.
- On `moderate`, reported − true swings −0.2 to −1.2 dB with an IQR near 3 dB: that is the fade's realised SNR, which
  the estimator follows (reported − realised stays at −0.25).

**For the owner** (a correction is a default change, so gated): add 0.25 dB to rung 3's reported SNR, a per-rung
calibration constant, which is Mercury's practice of fitting each mode to its estimator's own readings
(`prior_art_rate_control_2026-11-25.md` A.4); or trace the estimator's rung-3 path for the cause first. The 2m symptom
(a session that recovers to +6 dB on rung 3 stays there) is what either is measured against.
