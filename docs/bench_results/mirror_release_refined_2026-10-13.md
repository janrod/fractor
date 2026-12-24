# The mirror release, refined; the robust floors re-declared, re-priced (2026-10-13)

Dated record; not edited after the fact. Evidence class `sim` (protosim, `moderate`). Rows are in
`results/mirror_release/refined/`.
* **Supersedes** the hysteresis form in [`mirror_lock_2026-10-12.md`](mirror_lock_2026-10-12.md).
* **Supersedes** the verdict of [`dd_floors_2026-10-13.md`](dd_floors_2026-10-13.md); that verdict was
  an artifact of the first form.

**What was wrong.** Traced on `static −5 robust 3 kB`, seed 1, with the robust floors re-declared:
* At 511.8 s the initiator decoded the responder's rung-20 KEEPALIVE, then keyed DATA on rung 18.
  `_rung_for` never returned 18 at any SNR in the session.
* Rung 18 came from the S2 mirror, which held the peer's last rung 18/17. The release did not fire:
  it required the fresh SNR to clear the SELECTED rung's floor by 1 dB, and the rung selected at
  −5 dB (rung 20, re-declared floor −5.9) sits within 1 dB of its floor.
* The session made an excursion of four key-downs through rungs 18/17, about 240 s.
* A floor-clearance test penalises exactly the operating point the selector aims for.

**The refinement** (`AdaptiveLink._rx_says_shallower_than`). Release when the controller, given the
measurement made `up_hysteresis_db` (1 dB) worse, would still select a rung shallower than the
mirrored one. The margin moves from the floor to the measurement. At −20 dB a noisy −18 report,
taken 1 dB worse, still selects rung 18, so the protection the hysteresis was added for remains.

**Re-run on the refined rule, every falsifier as before** (written before the first run;
`run_mirror_release_robust.py`, `run_dd_floors_protosim.py`):

*Standing matrix + deep robust (16 seeds), release off → on:*
* every standing scenario 1.000×;
* −12 / −10 / −8 / −5 dB robust 3 kB: 0 / 0 / 0 / 5 → **16 / 16 / 16 / 16** delivered (19.9 / 26.6 /
  26.6 / 30.9 bps); the first form delivered 12/16 at −12 dB;
* 0 violations. Passes.

*Deep leg, 60 B, 32 seeds:* −20 dB 0.958×, −18 dB **1.734×**, −17 dB **1.332×**, −15 dB 1.000×. The
first form read 1.000 / 1.464 / 1.285 / 1.000. The −20 dB cost of 4.2% is inside the 5% bound, and is
the price of the larger gains at −18/−17.

*20 kB deep fades:* 1.018× and 1.000×, 0 violations.

**The robust floors re-declared, re-priced** (the owner's call #1; the falsifier as written before the
first run: `dd_full` ≥ 5% faster than `dd_fate` in ≥ 2 deep cells, none < 0.95×). **Passes.**

| scenario (3 kB robust unless noted) | ship_m | dd_fate | dd_full | full / fate |
|---|---|---|---|---|
| standing matrix | — | 1.000× | 1.000×; fade+6→0 1.044×; −15 robust 60 B 1.092× | — |
| −12 dB | 21.85 | 26.62 | 26.10 | 0.980 |
| −10 dB | 26.62 | 26.62 | 28.38 | **1.066** |
| −8 dB | 26.74 | 30.80 | 30.94 | 1.004 |
| −5 dB | 30.94 | 30.94 | 34.66 | **1.120** |
| −3 dB | 32.10 | 34.64 | 34.66 | 1.001 |

Every cell delivered 16/16 except −15 dB 3 kB, which delivered 0 in every arm (rungs 16–18 carry one
byte per frame). 0 violations.

**Reading.**
* The flag alone (`dd_fate` against `ship_m`): 1.22× at −12 dB, 1.15× at −8, 1.08× at −3, never
  worse.
* Re-declaring the floors on top of it adds 6.6% at −10 dB and 12% at −5, and costs ≤ 2% nowhere
  else.
* Both are now worth proposing to the owner.
* Not shown: channels other than `moderate`, the bench or the sky.
