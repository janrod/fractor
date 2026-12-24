# PRD — a Doppler estimate that does not read a transmitter's drift as fading

**Status: Approved 2026-11-21 (owner GO on v4, [DECISIONS](../DECISIONS.md)); built behind `FRACTOR_DOPPLER_POWER=1` (`9b063ad`), falsifiers 1–3 hold ([record](../bench_results/doppler_power_f3_2026-11-21.md)); **falsifier 4 fired 2026-11-21** (`RF-bench`, [record](../bench_results/doppler_power_f4_2026-11-21.md): one unexplained 1.07 Hz reading of two, and its rung-0 clause unmeetable on that path's session shape); **falsifier 4b (re-registered, §4) fired 2026-11-21 night** on its delivery clause ([record](../bench_results/doppler_power_f4b_2026-11-21.md): 10 of 10 readings 0.000 Hz, one session lost in its opening, not the estimator); **default-on 2026-11-22** (owner, [DECISIONS](../DECISIONS.md)): the tracker's only estimator, the switch deleted; item 5, the sky check, registered the same day before any flight.**
BACKLOG 2p (D-drift). Evidence: [B1c](../bench_results/b1c_bench_2026-11-21.md),
[the power sweep and 6 m](../bench_results/bench_power_sweep_6m_2026-11-21.md). Research scripts and raw tables:
`~/fractor-bench-data/2026-11-21_bench/dop_2p/`.

## 1. The problem, measured

The T/2 Doppler feed (`bfcea75`) fills the tracker on real rigs, but on a static dummy-load path it reads
0.15–0.51 Hz on 28.580 MHz and 0.16–1.10 Hz on 50.535 MHz (`RF-bench`, 2026-11-21). The selector's consequences:
- **Below 0.5 Hz:** gated rungs price on their `moderate` curve, so rung 1 is never picked at +11 dB@4k.
- **Above 0.5 Hz:** `_SURFACE_MAX_DOPPLER_HZ = 0.5` (`arq/rate_control.py`); no coherent curve exists, so rungs 0, 1, 11
  and 15 fall back to the 0.15 Hz gate and are locked. On 6 m rung 0 flew only in the gaps (124/124 frames delivered).

The mechanism (`RF-bench` audio, `sim` reproduction):
- One decoded rung-11 burst: each frame alone reads 0.000–0.035 Hz, but the residual carrier offset moves
  +0.04 → +0.41 Hz frame to frame, about 0.05 Hz/s during a key-down.
- On a static `sim` channel, a key-down drift of 0.05 Hz/s reads 0.38–0.41 Hz and 0.085 Hz/s reads 0.67–0.71 Hz.
  Low SNR (≤ 0.009 Hz at +2 dB), a 15–40 ppm sound-card clock (≤ 0.048 Hz) and slow phase noise (≤ 0.01 Hz Wiener
  linewidth on the tones) are ruled out.
- Why: `estimate_doppler_spread_hz` takes `|mean(conj(h[t])·h[t+m])|` over the joined buffer. That is immune to one
  rotation common to the record, not to a rotation that differs frame to frame.
- Drift in hertz scales with the carrier, so 6 m reads about twice 10 m. Real HF paths add this to the true spread.

## 2. Research — the incumbents and this repository

- **No incumbent gates mode choice on Doppler** (`prior_art_phy.md`: Mercury selects on reported SNR + OLLA + backlog,
  no Doppler in its ARQ). Copying Mercury here was tried: the owner took "drop the Doppler gate on rungs 0–4"
  on 2026-10-10 and it fell to its protosim falsifier (dispersive paths −17…−64% without it); the gate stayed again
  on 2026-10-12 (`DECISIONS.md`, C-disp).
- The estimator's own K-sweep (`modem/doppler.py`) is the reference for leak rates: at K = 300 a 0.30 Hz path passes
  the 0.15 Hz gate 27% of the time; a strict xfail pins it.
- Ruled out before (not re-proposed): a Rice bias subtraction and a span rule (`modem/doppler.py`).

## 3. Solution — four estimators measured, one proposed

All `sim`, the K-sweep's generator (continuous Watterson, one flat tap, 45 ms pilot spacing), 49-snapshot frames,
six frames a burst, 6 s between bursts, one CFO removed per burst and the key-down drift left in each frame.
Columns are P(unlock) at a threshold matched so that a 0.10 Hz path **without drift** unlocks 85% (60 seeds a cell).

| estimator | snapshots | channel estimate | 0.10 no drift | 0.20 leak | 0.30 leak | 0.10, drift 0.05 Hz/s |
|---|---|---|---|---|---|---|
| today: joined `|R|` | 300 | clean | 0.85 | 0.45 | 0.18 | 0.12 |
| v2: per-frame derotation, complex mean pooled | 300 | clean | 0.85 | 0.18 | 0.05 | 0.83 |
| today | 1200 | clean | 0.85 | 0.05 | 0.03 | 0.00 |
| v2 | 1200 | clean | 0.85 | 0.00 | 0.00 | 0.82 |
| today | 300 | 10 dB | 0.85 | 0.53 | 0.15 | 0.08 |
| v2 | 300 | 10 dB | 0.85 | 0.50 | 0.13 | 0.87 |
| today | 1200 | 10 dB | 0.85 | 0.07 | 0.00 | 0.00 |
| v2 | 1200 | 10 dB | 0.85 | 0.17 | 0.00 | 0.85 |

- **v1, a magnitude per frame, falsified:** drift-immune, but `|mean|` of a 49-snapshot window plateaus near 1/√n,
  so 1.0 Hz fading read 0.03 Hz (unlock 0.75–0.97 on fast paths).
- **v3, one frequency ramp per burst, falsified:** drift-immune, worse separation than v2 (1200 clean: 0.13 / 0.05
  leak; 300 noisy: 0.72 / 0.35).
- **v2 proposed.** Each frame derotated by its own lag-1 phase rate (power-weighted over taps), the complex lag
  products summed per frame and pooled across frames with pair-count weights; the same fit as today. Baseline copied:
  today's estimator and gate. Improvement: drift immunity (a good path with 0.05 Hz/s drift unlocks 0.82–0.87
  against 0.00–0.12), with better or equal separation in seven of the eight no-drift leak cells.

**v4, the power autocovariance, proposed (supersedes v2).** The textbook phase-free estimator: for a Rayleigh tap with
Gaussian Doppler, `cov(|h(t)|², |h(t+τ)|²) = P²·exp(−4π²σ²τ²)`, so the same Gaussian fit on the power series gives
`fd = 2σ`, and no carrier rotation (offset, drift, phase noise) can reach it. Computed within each burst, pooled across
bursts, lag 0 excluded, a channel whose power barely fluctuates read as static. Same harness, 60 seeds a cell:

| snapshots | channel estimate | 0.20 leak: today / v2 / v4 | 0.30 leak: today / v2 / v4 | 0.10 with 0.05 Hz/s drift: today / v2 / v4 | matched threshold v4 |
|---|---|---|---|---|---|
| 300 | clean | 0.45 / 0.18 / 0.30 | 0.18 / 0.05 / 0.02 | 0.12 / 0.83 / 0.85 | 0.243 |
| 1200 | clean | 0.05 / 0.00 / 0.03 | 0.03 / 0.00 / 0.00 | 0.00 / 0.82 / 0.85 | 0.178 |
| 300 | 10 dB | 0.53 / 0.50 / 0.23 | 0.15 / 0.13 / 0.02 | 0.08 / 0.87 / 0.83 | 0.219 |
| 1200 | 10 dB | 0.07 / 0.17 / 0.03 | 0.00 / 0.00 / 0.00 | 0.00 / 0.85 / 0.87 | 0.181 |

- Better than or equal to today in all 8 no-drift leak cells; better than v2 wherever the estimate is noisy; its
  threshold nearly SNR-independent (0.178 / 0.181 at 1200), where v2's moved 0.086–0.151.
- Static reads 0.000 clean, at 10 dB and with 0.10 Hz/s drift (40 seeds, K = 1200). At 3 dB a few static runs read
  unknown or high, both the conservative way (the gated rungs stay locked).
- Scale (median, K = 1200): 0.10 → 0.143, 0.20 → 0.26, 0.30 → 0.34, 0.50 → 0.55–0.56, 1.00 → 1.02–1.06 Hz, the same
  at every SNR and drift: a finite-window bias, corrected by one calibration table from the K-sweep so the gate
  constants (0.15 Hz, `_SURFACE_MAX_DOPPLER_HZ = 0.5`) keep their physical meaning.
- Cost: the burst structure must reach the tracker (today it receives frames; v4 groups the frames of one decoded
  burst), the calibration table is a measured artifact to keep in step with the K-sweep, no wire change.

**Cost side (v2, kept for the record).**
- v2 reads low on real fading: 0.30 Hz → 0.19, 0.50 → 0.33–0.38, 1.00 → 0.84 (it also removes some of the fading's
  own frequency wander within a frame). The gate constant must be re-derived for v2: the matched threshold is
  0.086–0.096 Hz clean and 0.129–0.151 Hz at 10 dB, so it depends on channel-estimate SNR. A fixed constant would
  under-unlock at high SNR or leak at low.
- One cell worse: 1200 snapshots at 10 dB, 0.20 Hz leaks 0.17 against 0.07.
- The `moderate` / `good` curve choice and `_SURFACE_MAX_DOPPLER_HZ = 0.5` read the same number, so they move with it.
- No wire change (`doppler_q` carries the receiver's number either way).

**Alternative B, follow the incumbents:** drop the Doppler gate and let OLLA find the rung. Measured and
falsified 2026-10-10 (§2); not re-proposed without new evidence.

## 4. Review — falsifiers, written before any build

1. **Separation:** on the K-sweep generator, the calibrated estimator must leak no more than today's at 0.20 and
   0.30 Hz, K = 300 / 1200, clean and at 10 dB (v4 as measured: met in all 8; v2 failed one, 0.17 against 0.07).
2. **Drift:** a static path with 0.05 and 0.10 Hz/s key-down drift must read ≤ 0.05 Hz (v4 as measured: 0.000).
3. **Stack-sim:** a key-down drift added to the medium (`stacksim/`); on WGN 20 with 0.05 Hz/s the shipped station
   must reach rungs 0 / 11 as it does with no drift; on MPG 10 no more gated-rung frames lost than today's arm.
4. **Bench:** on the dummy loads at 50.535 MHz the tracker must read ≤ 0.15 Hz on ≥ 80% of readings and rung 0 must
   carry the strong direction for most of a 20 kB session.
4b. **Bench, re-registered 2026-11-21 night after item 4 fired (owner: take the recommendation), written before the
   run:** ten 20 kB sessions on the dummy loads at 50.535 MHz PKTUSB (IC-7300 35 W, FTX-1F 5 W), five each direction,
   alternating from FTX → IC, the power arm (`FRACTOR_DOPPLER_POWER=1`) on both stations, bench branch `59bb33f`
   (the station dumps the tracker's input). The unit is one independent reading per session: the responder's first
   logged `doppler_meas_hz` (the log repeats it each window; repeats are not readings). s222–s230 informed this design
   and are not counted. It fires if (a) fewer than 8 of the 10 readings are ≤ 0.15 Hz, or (b) any session fails
   bit-exact delivery. A reading above 0.15 Hz with no dump voids its session, which is re-flown once; a second void
   counts as a fire. Reported, not scored: today's estimator on the same dumped snapshots, and rung-0 use on bursts
   after a reading. Item 4's rung-0 clause is dropped, because on this path the first data burst is chosen with
   Doppler unknown and carries nearly all of a 20 kB session, so it scores the first-burst rule, not the estimator.
5. **Real HF, registered 2026-11-22 before any flight (owner: default-on with a sky check).** The bench proves a
   static path only; the open risk is the ionosphere, and a rig's AGC flattening a fade, which would read a fading
   path as static and unlock a gated rung it cannot hold. On the first sky flight after the default (any band the
   owner clears for it), on main with the dump instrument (at most 8 dumps a session). Unit: the DATA frames keyed on
   the Doppler-gated rungs (0, 1, 11, 15) after the receiver's tracker produced a reading, pooled over the flight. It
   fires if (a) more than 10% of those frames are lost (the ladder's FER bar), with at least 50 such frames for a
   verdict (fewer: reported, and the check carries to the next flight), or (b) any session fails bit-exact delivery
   with a gated-rung loss in its last 60 s before the cap. Reported, not scored: the complex estimator on every dumped
   input, and the readings above 0.5 Hz where it reads ≤ 0.15 Hz (the rate the power estimator's higher readings cost,
   which the real-HF corpus suggests: it locks on 9 of 38 units where the complex one unlocks). A fire returns the
   default to the owner.

## 5. Gate

The owner's go/no-go on **v4 with its calibration table**, built behind a switch; falsifiers 1–2 offline first (v4 as
measured meets both), then 3 on stack-sim, then 4 on the bench at 50.535 MHz; default-on is a later gate. v2 is
withdrawn. Alternative B is out of scope.
