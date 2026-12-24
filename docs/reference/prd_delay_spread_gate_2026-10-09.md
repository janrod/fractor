# PRD — what gates the coherent rungs (BACKLOG C-disp)

**Status: Option A falsified 2026-10-10 (protosim, `cdisp_protosim_2026-10-10.md`); option B2 (a fade-cliff latch, no estimator) falsified the same day (`cdisp_b2_2026-10-10.md`); A re-run on today's receiver 2026-10-11 still fires (rung 0 alone; a trade for the owner); B (a measured delay spread, station-feasible preamble estimator) falsified 2026-10-12 on the 2026-10-09 captures. Next: an on-air strong dispersive path (BACKLOG R-eq).
No selector, gate or default has changed.** Part of the engineered-ladder direction
([`prd_engineered_ladder_2026-10-09.md`](prd_engineered_ladder_2026-10-09.md)); evidence:
[`coherent_dispersion_sweep_2026-10-09.md`](../bench_results/coherent_dispersion_sweep_2026-10-09.md),
[`sky_tests_2026-10-09.md`](../bench_results/sky_tests_2026-10-09.md); prior art:
[`prior_art_phy.md` §15](prior_art_phy.md#15-the-ladder-against-mercury-and-the-incumbents-2026-10-09).

## 1. The problem, measured

* Rungs 0–4 (the calm, lean-pilot family) are eligible only when the measured Doppler is known
  and ≤ 0.15 Hz (`GOOD_DOPPLER_HZ`); the goodput selector admits them up to 0.5 Hz where it holds
  a measured curve (`_channel_for`), and rungs 5–8 and 22 have no gate at all.
* Through the station chain, **Doppler is not the wall**: Gaussian spread to 5 Hz and a 4.6 Hz
  shift between paths cost rungs 4, 8 and 22 nothing at +10 dB@4k. **Delay spread is**: paths
  ≥ 2.8 ms apart floor rung 4 at FER 0.17–0.23 even at +30 dB, rung 8 from ~4 ms; rung 22 holds
  to 6 ms (`passband-sim`, 64 blocks per cell).
* On air (`real-HF`, 2026-10-09), the 40 m path kept its power after 08:30 while rung 4 went
  0/576 with 1.4–2.1 ms rms delay spread measured.

So the gate keeps rungs 0–4 off channels they handle (Doppler) and lets every coherent rung onto
channels that floor it (delay spread).

## 2. What the incumbents do (the baseline to copy)

* **No incumbent gates mode choice on Doppler or delay spread.** Mercury selects on the peer's
  reported SNR, an OLLA offset and the backlog, and drops to its floor mode after 8 failed retries
  (`datalink_arq/arq_fsm.c:598-671`; no "doppler" anywhere in its ARQ). VARA, PACTOR-4 and ARDOP
  publish no gate either.
* **They size the waveform to the channel instead.** PACTOR-4 trains 16 taps (~9 ms) on 32 known
  symbols per ~207; MIL-STD's 31-symbol probes do the same; Mercury and VARA carry a cyclic prefix
  (6 / 2.6 ms). A mode that survives the channel needs no gate.

## 3. Options

| | option | baseline copied | wire | cost / risk |
|---|---|---|---|---|
| A | **Drop the Doppler gate; let delivery feedback decide** (OLLA + the S2 fade fallback), as Mercury does | Mercury | none (the rate is receiver-commanded through the shared rule) | on a dispersive path rungs 0–4 get tried and fail until OLLA backs off: a few lost frames per fade |
| B | **Gate on a measured delay spread** at the receiver (energy outside the equalizer's span in the channel estimate it already makes) | none (no incumbent gates) | none (receiver-side) | a new estimator to validate on real captures; a second threshold to tune |
| C | **Fix the waveform** so the gate is unnecessary: training sized to the channel memory (PRD Step 3) | PACTOR-4 / MIL-STD | yes (pilot geometry; gated) | airtime ~+2%; re-measure every coherent rung |

## 4. Recommendation

**Recommend A, copy Mercury: drop the Doppler gate and let delivery feedback decide**, then
measure it against its falsifier (§5) before asking for the gate. Reasons, each measured
(`passband-sim`, 2026-10-09, §6):

1. The gate's quantity is wrong: Doppler to 5 Hz costs rungs 4, 8 and 22 nothing.
2. The wall it should catch (delay spread) is not caught today by anything, and option C did
   not remove it: PACTOR-4-like training (32 known symbols per 200, 16 taps) left rung 4 at FER
   0.12–0.21 at +30 dB on 2.8–6 ms paths (C's falsifier fired), and a longer look-back
   (`tap_lead_max` 8 / 12) changed nothing there and broke `ccir_moderate` (FER 0.36 at +6).
3. Stepping down works: rung 22 (same waveform as rung 8, NR r1/4) holds to 6 ms, so delivery
   feedback that walks down the moderate ladder reaches a rung that survives the channel.

Option B (a delay-spread gate) is the fallback if A's protosim falsifier fires. Option C is not
recommended as specified. Why rungs 4 and 8 floor on long delays is open receiver research
(BACKLOG R-eq): with genie timing (no acquisition) the floor is worse, FER 0.47–0.56 at +30 dB,
so it sits in the equalizer / channel-estimate structure, not in acquisition.

## 5. Falsifiers, written before any run

* **A:** in protosim, sessions on a dispersive scenario (two-path 2.8–6 ms, 0.5 Hz) with the gate
  removed deliver ≥ 10% less than with it, or any scenario gets worse by ≥ 10% (n.s. not counted).
* **B:** on the 2026-10-09 sky captures the estimator does not separate the 07:30 flights (rung 4
  decoded) from the 08:30+ flights (0/576) — i.e. the gap between their median estimates is
  smaller than the estimator's own spread within a flight.
* **B2** (Mercury's fade-cliff rule instead of an estimator: a window of coherent frames failing at
  a healthy reported SNR caps the coherent ladder below that rung for a doubling hold), set
  2026-10-10 before its first protosim run: with the gate off, B2 does not recover at least half of
  the gate-off loss on `disp4-static+8/+14/+20`, or it leaves any scenario ≥ 10% worse than today.
* **C:** as the engineered-ladder PRD Step 3 (floor > 0.10 at +30 dB on 4.2 / 6 ms, or ≥ 1 dB
  lost on `ccir_moderate`).

## 6. Evidence log

* 2026-10-09: chain sweep (above; `run_coherent_dispersion_sweep.py`).
* 2026-10-09: pilot prototype (`run_pilot_geometry_prototype.py`, 96 blocks per cell, paired
  draws), FER at +6 / +30 dB@4k:

  | rung 4 geometry | moderate | 2.8 ms | 4.2 ms | 6 ms |
  |---|---|---|---|---|
  | shipped (12-symbol runs per 96, 6 taps) | 0.05 / 0.00 | 0.35 / 0.17 | 0.39 / 0.21 | 0.45 / 0.26 |
  | 24 per 150, 12 taps | 0.07 / 0.00 | 0.32 / 0.17 | 0.33 / 0.15 | 0.56 / 0.30 |
  | 32 per 200, 16 taps (PACTOR-4-like) | 0.08 / 0.01 | 0.38 / 0.12 | 0.34 / 0.18 | 0.43 / 0.21 |
  | 32 per 200, 16 taps, look-back 8 or 12 | 0.36 / 0.20 | 0.40 / 0.12 | 0.38 / 0.18 | 0.43 / 0.21 |

  The prototype's frame is 1.150 s against 1.126 s (+2% airtime, measured from the audio).
* 2026-10-10: **option A falsified** — every coherent rung above 8 floors 17–81% on 2.8–4.2 ms paths, and
  protosim with that measured loss loses 17–64% on dispersive paths without the gate (gains 6–86%
  elsewhere): [`cdisp_protosim_2026-10-10.md`](../bench_results/cdisp_protosim_2026-10-10.md). Option B next.
* 2026-10-10: **option B2 falsified** — Mercury's fade-cliff latch (failures and silent windows at a
  healthy SNR cap the coherent ladder) recovered none of the dispersive loss with the gate off;
  discovery from losses costs most of a 20-frame session:
  [`cdisp_b2_2026-10-10.md`](../bench_results/cdisp_b2_2026-10-10.md). Next: B1's falsifier on the 2026-10-09 captures.
* 2026-10-11: **option A re-run** on today's receiver (every rung but 0 ≤ 0.03 FER on 2.8/4.2 ms): still fires, its big loss was rung 0 alone; keeping rung 0 gated leaves a trade for the owner ([`cdisp_rerun_2026-10-11.md`](../bench_results/cdisp_rerun_2026-10-11.md)).
* 2026-10-12: **option B falsified** on the 2026-10-09 captures with a station-feasible preamble estimator: no separation of the 07:30 and 08:30+ flights at any SNR cut ([`b1_preamble_spread_2026-10-12.md`](../bench_results/b1_preamble_spread_2026-10-12.md)). Next: an on-air strong dispersive path (BACKLOG R-eq).
* 2026-10-09: genie timing (the chain harness's baseband arm, frame position given): rung 4 /
  rung 8 at +30 dB, FER 0.47 / 0.32 (2.8 ms), 0.54 / 0.46 (4.2 ms), 0.56 / 0.49 (6 ms), 0.00 on
  `ccir_moderate`.
