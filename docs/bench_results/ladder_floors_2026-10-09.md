# Every coherent floor under one criterion on today's receiver, moderate and poor; 12 taps vs 6 (2026-10-09)

Dated record; not edited after the fact. Evidence class `passband-sim`: the station chain of
`scripts/run_surface_through_chain.py` (RungLink transmit, Watterson on the analytic passband,
+8 Hz dial, own acquisition in a 3x window, the shipped receiver incl. opt3 and the 2026-10-08
CFO-wrap ranking), 128 blocks per cell, every coherent rung, `ccir_moderate` (1 ms / 0.5 Hz) and
`ccir_poor` (2 ms / 1 Hz, the class Mercury's "MPP" and MIL-STD's "Poor" quote), arms C (shipped,
6 taps) and X (12 taps) on identical audio. Cells: `results/ladder_floors_2026-10-09/chain.jsonl`
(git-ignored). Floor rule: G1's (`run_g1_scoring.crossing_db`) — FER ≤ 0.10 sustained at every
higher grid point, log-interpolated. Plan: [`prd_engineered_ladder_2026-10-09.md`](../reference/prd_engineered_ladder_2026-10-09.md)
Steps 0 and 1. Nothing here is emitted into `arq/fer_surface_chain.py`, which prices rungs 8 and
22 in the selector; regenerating it is a behaviour change for the owner.

## Floors (dB@4k)

| rung | info bps | 2026-10-05 surface, moderate | **moderate, 6 taps** | 12 taps | **poor, 6 taps** | 12 taps |
|---|---|---|---|---|---|---|
| 0 | 4629 | +16.5 | +16.8 | +18.5 | +16.7 | never |
| 1 (retired) | 3620 | +14.7 | +14.7 | +15.8 | +15.4 | never |
| 2 | 3086 | +12.0 | +12.1 | +12.3 | **+10.6** | never |
| 3 | 2418 | +8.6 | +8.6 | +9.1 | +8.4 | never |
| 5 | 2298 | +11.6 | +11.1 | +11.4 | +10.9 | +14.9 |
| 6 | 1820 | +8.5 | +8.3 | +8.5 | +8.2 | +8.7 |
| 4 | 1653 | +4.9 | +4.7 | +5.8 | +4.6 | +18.9 |
| 7 | 1269 | +4.7 | +4.5 | +4.7 | +4.0 | +4.8 |
| 8 | 669 | +1.0 | +1.6 | +2.2 | **+0.3** | +2.8 |
| 22 | 344 | ≤ −2.0 | ≤ −2.0 | −1.3 | **≤ −2.0** | ≤ −2.0 |

FER at the top three grid points, 6 / 12 taps, on `ccir_poor`: rung 0 0.016 / 0.227, rung 1
0.003 / 0.159, rung 2 0.003 / 0.112, rung 3 0.000 / 0.125, rung 4 0.000 / 0.078, rung 8 0.005 / 0.044.

## Step 0 — the floors hold, and now sit on the incumbents' channel

* The harness reproduces the 2026-10-05 `moderate` surface within about 0.5 dB (rung 8 +0.6, the
  largest), so the scorecard's floors stand on today's receiver.
* On `ccir_poor` the floors are within ±1.5 dB of `moderate` (2 ms of delay sits inside the 6-tap
  span; the extra Doppler is harmless, as the dispersion sweep found). Against the same channel
  class: rung 2 (3086 bps) +10.6 vs Mercury QAM16C2 (3100 bps) +14.45 dB@4k at 94% delivery, and
  rung 22 (344 bps) ≤ −2.0 vs MIL-STD 110C WF2 (300 bps) +3.75 dB@4k at BER 1e-5
  (`prior_art_phy.md` §15; the criteria differ, so the margins are indicative).

## Step 1 — 12 taps is worse everywhere and floors the calm family on poor

* The station runs the ladder's 6 taps (the 2026-09-13 gate to 12 was reversed on 2026-09-27
  after 12 lost 12/0 frames on real captures). This measures the `--taps 12` opt-in.
* 12 taps moves every floor up (0.2–1.7 dB on `moderate`) and on `ccir_poor` the calm family
  (rungs 0–3) never reaches FER 0.10; rung 4's floor goes from +4.6 to +18.9.
* Mechanism (code, `modem/turbo_qam.py` `_min_run_for`): least squares needs pilot runs of
  2L − 1 = 23 symbols; the dense and lean runs are 20 and 12, so a 12-tap receiver skips every
  pilot run and tracks the fading channel from the preamble alone. That is consistent with the
  2026-09-27 on-air loss and with the opt-in's remaining use being a static bench path.
