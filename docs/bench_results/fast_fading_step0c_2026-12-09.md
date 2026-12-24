# PACTOR-4's training geometry on the other rungs: rungs 2 and 3 proceed, rungs 1 and 11 already fly at 1 Hz (2026-12-09, `passband-sim`)

Dated record; not edited after the fact. Step 0c of the fast-fading top rung
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §5, owner GO 2026-12-09 "Go on all four"; S1c and S1d
written into the PRD before the run). Research, not for `main`: `research/fast-fading-top` `8bf52924`
(`scripts/run_fast_fading_top_step0.py`, `ARMSET=0c`). Each rung keeps its frame, receiver and code and takes PACTOR-4's
32 pilots per 207 data symbols (Step 0b: [record](fast_fading_step0b_2026-12-09.md)). Its control (`x<r>`) is the rung
as it is, on the same chain seeds. A closing section adds B1's T4 from Step 1b ([record](fast_fading_step1b_2026-12-09.md)).

## The run, and its checks

400 cells, 256 blocks each, the station's T/2 receiver, from each rung's floor −4 to +14 dB in 2 dB steps:
`poor` and `moderate` for the dense family (rungs 2, 3, 10, 13), `poor`, `moderate` and `good` for the gated lean
family (rungs 0, 1, 11, 15). The bench-b held awake (`caffeinate -s`) ran shard 0 of 2 (killed at 34 cells by a
mistaken kill of its driver loop, restarted, resumed from its file); the Mac mini ran shard 1 of 2. Known-good
first on each machine: every arm and control 8 of 8 at +30 dB AWGN on both receivers. Crossings are FER ≤ 0.10, T/2.

## S1c, the dense family: rungs 2 and 3 proceed

| rung | rate, rung → arm | `poor` arm / rung | `moderate` arm / rung | best delivered ratio at ≤ rung `poor` + 4 dB | S1c |
|---|---|---|---|---|---|
| 2 | 1820 → 2095 bps | +8.45 / +8.19 (+0.26) | +8.82 / +8.58 (+0.24) | 1.19× (+4 dB); 1.13–1.15× from +6 | proceeds |
| 3 | 669 → 805 | +0.70 / +0.29 (+0.41) | +1.22 / +1.09 (+0.13) | 1.19× from −2 dB (1.45× at −4, in the waterfall) | proceeds |
| 10 | 344 → 418 | −2.60 / −3.65 (+1.05) | −2.89 / −3.26 (+0.37) | 1.17× | fails, by 0.05 dB on `poor` |
| 13 | 1377 → 1673 | +4.29 / +2.40 (+1.89) | +3.55 / +3.60 (−0.05) | 1.33× (0 dB) | fails on `poor` |

Rung 13 (QPSK, 4× codewords) loses 1.89 dB on `poor` and nothing on `moderate`: at 1 Hz its pilot spacing matters
where rung 3's and rung 2's do not.

## S1d, the gated lean family: the controls answer first

| rung | rate, rung → arm | arm `poor` / `moderate` / `good` | rung `poor` / `moderate` / `good` | S1d |
|---|---|---|---|---|
| 0 | 4629 → 4326 bps | +17.39 / +16.82 / +16.43 | +19.40 / +16.53 / +16.26 | candidate |
| 1 | 2418 → 2240 | +8.40 / +7.79 / +9.45 | +8.62 / +8.78 / +9.01 | candidate |
| 11 | 1747 → 1695 | +4.64 / +3.62 / +4.67 | +2.81 / +3.82 / +5.02 | candidate |
| 15 | 6750 → 6432 | never / +20.89 / +21.59 | never / +22.05 / +22.72 | fails (no `poor` crossing) |

S1d holds by its letter on rungs 0, 1 and 11. But rungs 1 and 11 as they are already meet its conditions: on this
chain each crosses `poor` (1 Hz, 2 ms) at or below its `good` crossing, rung 11 2.2 dB below. The geometry changes
nothing for them, and costs 0.93–0.97× the rate. Only rung 0 is moved by it: its `poor` penalty falls from 3.14 dB
to 0.96 dB. Its error floor at 1 Hz falls too, from FER 0.03–0.05 to 0.02–0.04 above +24 dB. Rung 15 keeps a floor
near 0.3 at 1 Hz either way (Step 0's A0 the same).

## What it says

* **Rungs 2 and 3 gain 1.15–1.20× raw for at most 0.41 dB**, on both fading channels: the same over-provisioning
  Step 0b found on rung 12. Rung 13 does not hold it on `poor`; rung 10 misses its bar by 0.05 dB.
* **Rung 0 with the geometry is not the MPP top.** At 1 Hz it carries 4326 bps from +17.39 dB, where Step 0b's B2
  carries 4291 from +14.02. The fast-fading top is the B family's.
* **The 0.15 Hz gate on rungs 1 and 11 is not a Watterson limit on this receiver.** The price surface has no `poor`
  row for any rung. Rung 11 at 1 Hz crosses +2.81 dB at 1747 bps, where the
  ungated rung 13 carries 1377 bps from +2.40. Whether the gate can lift is still the on-air question C-disp left
  open (LESSONS "Dead ends": the gate-off loss it measured was dispersive). This adds Watterson evidence; nothing flies on it.
* None of this is a session result; each surviving arm goes to sessions only by a further gate.

## B1's T4 (Step 1b)

On the bench-b, held awake, after Step 0c's shard: MPP 20 seed 1, B1 in rung 12's slot (`FRACTOR_FFT_SLOT=12`), its
lockstep run then real time. Both delivered 60 kB bit-exact and valid, no late blocks or underruns: lockstep
3273.9 bps to delivery (146.6 s), real time 3313.6 (144.9 s). Real time 1.012× its lockstep run: **T4 holds.** T5
(the CM5) not run.

Data: the bench-b `~/fractor-bench-data/2026-12-09_fft/step0c_0.jsonl` and `t4b/`; the mini
`~/fractor-bench-data/2026-12-09_fft/step0c_1m.jsonl`.
