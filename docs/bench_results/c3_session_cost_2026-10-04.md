# C3 in a session: the estimator ceiling traps a recovering link on rung 20

**Evidence class:** `sim` — protosim (`arq/protosim.py`), paired seeds, with
`snr_est_model` `gaussian` (today's model: true SNR) against `isi_ceiling`. `isi_ceiling` is the
measured split-baud ceiling of `estimator_bias_2026-09-23.md`, measured on ONE channel
(`ccir_moderate`, 1 ms two-path) and applied here regardless.
**Harness:** `scripts/run_c3_session_cost.py`, 16 seeds per arm, 60 kB prose payload. Raw data:
`results/c3_session_cost_2026-10-04/` (gitignored; the harness regenerates it).
**Scenario:** `Scenario.fade` — +hi dB, at 10 s down to lo dB for 600 s, then back to +hi.

## Falsifier, written before the run

If completion time differs by under 5% on every arm, the ceiling costs a session nothing
measurable, and C3's calibration is not worth a design. **It fired on one arm.**

## Result

| arm | completed | median delivery time (true SNR vs ceiling) | per-seed ratio, median [range] | ceiling-model run slower / faster | key-downs (median) |
|---|---|---|---|---|---|
| +10 → −13 → +10 | 16/16 vs 16/16 | **815 vs 1885 s** | **2.02 [1.00 … 3.38]** | **12 / 0** | 72 vs 177 |
| +14 → −13 → +14 | 16/16 vs 16/16 | 737 vs 740 s | 1.000 [1.000 … 1.007] | 2 / 0 | 71 vs 71 |
| +14 → −6 → +14 | 16/16 vs 16/16 | 730 vs 739 s | 1.017 [1.000 … 1.034] | 14 / 0 | 56 vs 58 |

### The band, by recovery level (fade to −13 dB for 600 s, 16 paired seeds each)

| recovers to | completed | median delivery time | per-seed ratio, median [range] | ceiling-model run slower / faster |
|---|---|---|---|---|
| +6 | 16/16 vs 16/16 | 2745 vs 3054 s | 1.11 [1.06 … 1.27] | 16 / 0 |
| +8 | 16/16 vs 16/16 | 1499 vs 2801 s | **1.77** [1.07 … 2.64] | 16 / 0 |
| +9 | 16/16 vs 16/16 | 922 vs 2458 s | **2.13** [1.06 … 3.50] | 16 / 0 |
| +10 | 16/16 vs 16/16 | 815 vs 1885 s | **2.02** [1.00 … 3.38] | 12 / 0 |
| +11 | 16/16 vs 16/16 | 764 vs 801 s | 1.03 [1.00 … 3.27] | 8 / 1 |
| +12 | 16/16 vs 16/16 | 744 vs 750 s | 1.00 [1.00 … 2.46] | 8 / 1 |
| +13 | 16/16 vs 16/16 | 737 vs 737 s | 1.00 [1.00 … 1.81] | 4 / 0 |
| +14 | 16/16 vs 16/16 | 737 vs 740 s | 1.00 [1.00 … 1.01] | 2 / 0 |

**The trap band is +8 … +10 dB@4k.** There the median session is 1.8–2.1× slower and no seed is
faster. From +11 to +13 the median is unaffected but single seeds still lose up to 3.3×. Across
all 128 paired runs, the ceiling-model run is never faster except 2 seeds by under 1%.

## Mechanism: a trap, not a delay

Traced on the worst seed (12, +10 arm), the initiator's rungs after the lift at 612 s:

* **True SNR:** 19 → 20 → 8 (×5) → 7 → 8 → 6. On coherent rungs within ~40 s; delivered at 780 s.
* **Ceiling model:** 19 → **20 for 75 key-downs**, one excursion to 21 and one to 8. Delivered
  at 2635 s.

Rung 20's estimator reports signal-to-(noise + ISI), and its ceiling is +6.7 dB. At a true +10 dB
it reports `1/(1/10 + 1/4.68)` ≈ **+5.0 dB**. That is not enough for the controller to price a
coherent rung over it. **The rung whose estimator limits the report is the rung doing the
reporting**, so the evidence the controller needs to leave never arrives.

At +14 dB the trap does not hold. The report rises to ≈ +6 dB and the coherent rungs win. So
the cost depends on where the path settles: severe in a band around +10 dB, negligible above it.
`estimator_bias_2026-09-23.md`'s "a 2–4 dB delayed climb" understated this. In this band a
session does not climb late; it stays put.

## What this does not establish

* **The ceiling is one channel's.** Real paths vary in delay spread, and a flatter path has a
  higher ceiling (flat does not saturate, per `c3_estimator_ceiling_is_isi_2026-09-25.md`).
* **`sim` only.** No on-air session has recovered from a deep fade to a mid-band SNR while being
  logged.
* **No remedy is evaluated.** The C3 design options stand:
  * per-family calibration, which cannot invert a saturating report near its ceiling;
  * an ISI-aware estimator;
  * a ceiling-aware climb rule: when a robust rung's report sits near that rung's own ceiling,
    treat it as a lower bound and try the next coherent rung.

  Mercury's probing is downgrade-only (`prior_art_arq.md`), so no incumbent baseline for an
  upward probe has been identified yet; finding one is the research step. All three are owner
  gates.

## Research step for a remedy (prior art, 2026-10-04)

The incumbents' answer to "the estimate says stay, but every frame decodes" is a **delivery-driven
upshift**, independent of any SNR estimate (`prior_art_arq.md` "Rate adaptation"):

* **VARA** folds it into the acknowledgement: `ACK2` means "received, go faster".
* **PACTOR-II** spends two control signals, CS4 and CS5, on speed changes.

Fractor has the same loop in OLLA (`olla_outer_loop`, driven by `observe_delivery`). That makes
the open question why OLLA does not walk the link out of the trap.

**Confirmed by trace (falsifier written first, it did not fire).** OLLA lets successes rest
where a rung's FER is not identifiable (`arq/rate_control.py` `observe`,
`olla_error_floor_2026-09-20.md`), and even where it is, a success steps by
`olla_step_db × priced FER`, which is ≈ 0 for a rung decoding cleanly. The trace of
`RateController.observe` on seed 12 of the +10 arm:

* **On rung 20 (`robust-mid-198bps`): 75 observations, 75 delivered, 0 failed.** The offset
  stayed at **+0.11 … +0.15 dB** throughout, decaying only through the leak.
* **Earlier, 2 failures on `turbo-qpsk-1523bps`** (of 8) took it to −0.90 dB.

So the trap is the **interaction**:

* **The estimator ceiling** hides the headroom.
* **OLLA's success rule** cannot reveal it, because clean decodes on a flat FER curve carry no
  evidence under that rule.

VARA's `ACK2` and PACTOR's CS4/CS5 upshift on delivery alone, which is the piece Fractor's loop
deliberately does not have (it was removed as optimistic over-reach, adversarial review
2026-09-07). A remedy therefore re-opens that decision, but narrowly: a delivery-driven upshift
only where the reporting rung's estimator is within a few dB of its own measured ceiling. **Owner
gate.**

## Remedy candidate U1c, measured (2026-10-04, `sim`) — ready for the owner gate

**The design.** Branch `ws-c/c3-ceiling-upshift`, commit `d9396d2`, adds
`RateController.ceiling_upshift_db`, default `0.0`, which leaves the shipped behaviour
byte-identical. In OLLA's non-identifiable branch, a **delivered** frame steps the offset up by
`olla_step_db`, but only when all three hold:

* the operating point is a **robust** rung;
* its **reported** SNR is within D dB of that rung's measured estimator ceiling;
* D > 0.

`ESTIMATOR_CEILING_DB` moves from protosim into `arq/rate_control.py`, so the table has one home.

* **Baseline copied:** VARA `ACK2` and PACTOR CS4/CS5, which upshift on delivery.
* **The improvement:** confined to the one regime where the estimate is known to saturate.
  Deep links cannot trigger it; at −15 dB, rung 16's report sits 25 dB below its ceiling. A
  failure still backs off exactly as before.

**Falsifiers, written before the run:**

* **F-a:** the +8 … +10 dB recovery arms improve by ≥ 20% in median delivery time under
  `isi_ceiling`.
* **F-b:** no standing-matrix arm loses a completion or worsens by more than 5% in median.
* **F-c:** zero invariant violations.

**Run:** `scripts/run_c3_upshift_ab.py` on the branch, D = 3 dB, 16 seeds × 16 scenarios
(6 recovery arms plus the 10-scenario standing and deep-fade matrix) × 2 estimator models ×
off/on = 1024 runs.

| arm | model | completed (off/on) | median delivery time, off → on | per-seed ratio, median [range] | worse / better |
|---|---|---|---|---|---|
| recover to +8 | isi_ceiling | 16/16 | 2801 → **1319 s** | **0.485** [0.41 … 1.00] | 0 / 15 |
| recover to +9 | isi_ceiling | 16/16 | 2458 → **1087 s** | **0.473** [0.40 … 1.00] | 0 / 13 |
| recover to +10 | isi_ceiling | 16/16 | 1885 → **933 s** | **0.530** [0.32 … 1.00] | 0 / 10 |
| recover to +12 / +14 | isi_ceiling | 16/16 | 750 → 750 / 740 → 740 | 1.000 | 0 / 1, 0 / 0 |
| recover to +6 | isi_ceiling | 16/16 | 3054 → 2486 s | 0.816 [0.54 … 0.98] | 0 / 16 |
| recover to +6 | gaussian | 16/16 | 2745 → **1221 s** | **0.439** [0.40 … 0.52] | 0 / 16 |
| recover to +8 | gaussian | 16/16 | 1499 → 982 s | 0.658 [0.40 … 1.00] | 0 / 15 |
| recover to +9 | gaussian | 16/16 | 922 → 860 s | 0.966 [0.57 … 1.07] | **1** / 12 |
| all 10 standing + deep-fade scenarios | both | 16/16 each | identical | 1.000 | 0 / 0 |

**All three falsifiers hold:**

* **F-a:** the trap band runs about 2× faster.
* **F-b:** every standing arm is seed-for-seed identical.
* **F-c:** 0 violations in 1024 runs.

The single regression is one `gaussian` seed at +9, 7% slower.

**Unexpected: OLLA's success-rest costs time even with a perfect estimator.** Recovering to +6 dB
under `gaussian` the median is 2.25× faster with U1c. At a true +6 the report sits within 3 dB of
rung 20's 6.7 dB ceiling, so U1c fires and walks the link off a rung where clean decodes taught
OLLA nothing. So the trap is partly OLLA's own, not only the estimator's.

**Not established:** any real path. The ceiling table is from one channel, and D = 3 dB was
chosen, not swept.

**D swept (2/3/5 dB, 2048 runs, 0 invariant violations).** Median per-seed ratio of delivery
time, on against off, under `isi_ceiling`. The standing matrix is seed-for-seed identical at
every D. No completion was lost anywhere.

| D | recover to +6 | recover to +8 | recover to +9 | recover to +10 |
|---|---|---|---|---|
| 2 dB | 0.991 | 0.609 | 0.529 | 0.550 |
| 3 dB | 0.816 | 0.485 | 0.473 | 0.530 |
| **5 dB** | **0.497** | **0.441** | **0.455** | **0.503** |

Under `gaussian` D barely matters: +6 is 0.44 at every D, and +9 has one seed 7% slower at every
D.

**Why a larger D is still safe, by construction.** Every ceiling in the table is ≥ 6.7 dB, so at
D ≤ 5 the rule fires only at a reported SNR ≥ +1.7 dB, territory where rung 8 (floor 0 dB) is
viable. No deep link can trigger it.

**Gate request:** go/no-go on U1c as an opt-in `--ceiling-upshift 5`. An on-air session that
recovers from a deep fade is the evidence a default would need.

## Owner gate — TAKEN 2026-10-04: GO, merge opt-in at D = 5

Merge U1c as an opt-in station flag (`--ceiling-upshift 5`, default off), with a full suite first.
Default-on waits for an on-air session that recovers from a deep fade. Queued after landing gates
11 and 12.

## Landed 2026-10-05: opt-in as `--ceiling-upshift DB`

* **Wiring.** The station flag `--ceiling-upshift DB` (default 0 = off, the shipped controller)
  feeds `AdaptiveLink(ceiling_upshift_db=)`, which sets `RateController.ceiling_upshift_db`.
* **Recommended value: 5**, per the D sweep above.
* **Pinned by tests.** `arq/tests/test_ceiling_upshift.py` checks that it is off by default, steps
  up near the ceiling only when enabled, and does nothing far from the ceiling or on a coherent rung.
* **Registered** as `ceiling_upshift`, `opt_in`.
* **Default-on waits** for an on-air session that recovers from a deep fade.
