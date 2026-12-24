# The S2 mirror lock inside the robust family, and its release (2026-10-12)

Dated record; not edited after the fact. Evidence class `sim` (protosim). A defect fix (restores the
intent of the owner-gated release of 2026-09-30), found while running
[`dd_retry_f2_2026-10-12.md`](dd_retry_f2_2026-10-12.md). Harness
`scripts/run_mirror_release_robust.py`; rows `results/mirror_release/`.

**The defect.** At a static −8 dB (robust control, 3 kB, `moderate`), one traced seed went like this:
* Both ends started on rung 19, met silence, and the initiator's own fade walk deepened
  19 → 16 → 17.
* The responder mirrored rung 17. Each end then mirrored the other for the remaining 6600 s, sending
  181 data frames that carry one payload byte each (k = 96 less the 88-bit header and CRC).
* Both measured −8.5 dB, which selects rung 19.
* The release, `mirror_release_on_rx_snr` (owner gate 2026-09-30), drops the mirror only when our
  fresh rx SNR selects a coherent rung. Inside the robust family it cannot fire.

The mirror's own premise is reciprocity, with our fresh measurement as the arbiter. The same premise
says to release when that measurement selects a shallower robust rung.

**The fix.** `AdaptiveLink.mirror_release_within_robust`, default on, also drops the mirror when our
measurement of the peer's last decoded frame selects a rung whose floor is above the mirrored one.
* The measurement must also clear that rung's floor by the controller's `up_hysteresis_db` (1.0 dB),
  the rule the controller already applies to any upward move.
* The coherent-only release is the special case it already contains, since every coherent floor is
  above every robust floor.

**Falsifier, written before the run.** No scenario ≥ 5% worse (median goodput), no invariant
violated, and the −8 dB 3 kB cell delivers in ≥ 8 of 16 seeds. Run on the standing matrix, the deep
fades and deep robust cells, 16 paired seeds.

*Without the hysteresis it passed the matrix*, with −12/−10/−8 dB 3 kB going 0 → 16 of 16 delivered.
An informative deep leg (32 seeds, 60 B) then caught −20 dB at 0.920×. At −20 dB only rung 18
holds, and one noisy report (σ = 1 dB in protosim) released its mirror into rung 17. Adding the
hysteresis fixed it, and everything below was re-run on the final code.

*Final code: passes.*

| scenario | goodput off → on (bps, median) | delivered off / on |
|---|---|---|
| static +12 / +4 / +12 loss 0.2, drift, fade +6→−6 / 0 / −13 / −18, h6 | 1.000× each | 16 / 16 each |
| static −15 robust (60 B), both copies | 0.22 → 0.22 (1.000×) | 16 / 16 |
| static −12 robust 3 kB | 0 → 5.7 | **0 / 12** |
| static −10 robust 3 kB | 0 → 24.3 | **0 / 16** |
| static −8 robust 3 kB | 0 → 26.1 | **0 / 16** |
| static −5 robust 3 kB | 0 → 30.9 | **5 / 16** |

Invariant violations: 0.

**Informative legs, final code.**
* Deep fades at 20 kB (since rung 25 a 3 kB transfer finishes before they begin): 1.000× and 1.000×,
  16/16 delivered, 0 violations.
* Deep robust, 32 seeds, 60 B: −20 dB 1.000×, **−18 dB 1.464×, −17 dB 1.285×**, −15 dB 1.000×,
  0 violations.
* 600 B at −15…−20 dB never completed in 3 h of virtual time in either arm. Rungs 16–18 carry one
  payload byte per 96-bit frame (88 bits of header and CRC), so 600 B is about 600 frames of
  8.6–45.8 s each. That is the robust crawl family's structure, not this defect.

**Reading.**
* Before this fix a robust-established session that had to carry data was crawling, not
  delivering: 0 of 64 deep 3 kB sessions finished in 2 h of virtual time. Now 60 of 64 do.
* The data rungs 19–21, measured to RRL 7 on air, were reached only briefly before the lock set in.
* Not shown: `RF-bench` or `real-HF` behaviour of the release, and channels other than `moderate`.
