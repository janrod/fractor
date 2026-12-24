# PACTOR-4's training geometry on rung 12's frame: S1b holds on every arm (2026-12-09, `passband-sim`)

Dated record; not edited after the fact. Step 0b of the fast-fading top rung
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §5, owner GO 2026-12-09 "go for it"; S1b written into the
PRD before the run). Research, not for `main`: `research/fast-fading-top` `6bec37e1`
(`scripts/run_fast_fading_top_step0.py`, `ARMSET=0b`). The arms keep rung 12's frame and receiver (16-QAM ×4, 6 taps,
the long-delay DD fit) and change the pilot geometry from rung 12's 20 known symbols per 48 data (29.4%) to
PACTOR-4's 32 per 207 (13.4%): B1 at r1/2 (k 3888, 3218 bps), B2 at r2/3 (k 5184, 4291 bps), B3 at r3/4 (k 5832,
4828 bps). The pilots stay PN; the geometry is what is tested. Each is paired with its Step 0 twin on rung 12's
geometry (rung 12, A1, A2: [record](fast_fading_top_2026-12-09.md)) on the same chain seeds.

## The run, and its checks

256 blocks a cell, the station's T/2 receiver and the bare `RungLink` on the same audio, `poor` +4…+30, `moderate`
and `good` +8…+26, AWGN +4…+16 dB@4k. 137 cells in three files: the Mac mini (shard 0 of 2, 2325 s), the bench-b
held awake (shard 1 of 2) and the mini again (shard 3 of 4, a subset of the bench-b's, merged; overlapping cells
are the same deterministic cells). Known-good first on every machine: every arm 8 of 8 at +30 dB AWGN on both
receivers. The control, rung 12 on `poor`, reproduces Step 0's rows block for block on all 14 cells.

## S1b holds on all three arms

FER ≤ 0.10 crossings (T/2 / bare, dB@4k), each against its twin:

| arm | rate | `poor` (1 Hz) | `moderate` | `good` (0.1 Hz) | AWGN | `poor` delivered vs twin, +10…+20 dB |
|---|---|---|---|---|---|---|
| rung 12 | 2678 bps | +9.19 / +8.94 | +9.61 / +9.59 | +11.50 / +12.64 | +5.04 / +4.94 | — |
| **B1** r1/2 | **3218 bps** | +9.68 / +9.37 (+0.49) | +9.96 / +9.82 (+0.35) | +11.54 / +12.35 (+0.04) | +5.23 / +5.02 (+0.19) | 1.16–1.21× |
| A1 r2/3 | 3570 | +13.58 / +12.50 | +14.26 / +14.11 | +15.00 / +16.87 | +6.50 / +6.50 | — |
| **B2** r2/3 | **4291** | +14.02 / +13.09 (+0.44) | +14.39 / +14.16 (+0.13) | +15.07 / +16.59 (+0.07) | +6.83 / +6.83 (+0.33) | 1.16–1.28× |
| A2 r3/4 | 4016 | +15.67 / +14.69 | +15.65 / +15.12 | +17.10 / +19.45 | +8.11 / +6.95 | — |
| **B3** r3/4 | **4828** | +16.38 / +15.00 (+0.71) | +15.43 / +15.04 (−0.22) | +17.59 / +18.58 (+0.49) | +8.09 / +6.95 (−0.02) | 1.16–1.38× |

S1b asked for a `poor` crossing within +1.0 dB of the twin's and at least 1.15× its delivered rate at some SNR at
or below +20 dB: B1 +0.49 dB, B2 +0.44, B3 +0.71, each 1.16× or more at every SNR from +10 dB up. All three proceed.
Above the crossings each B arm carries 1.16–1.22× its twin on every channel; the raw ratio is 1.20 (3218 against
2678 bps: the geometry's 207/239 against 48/68, 1.227, less the frame's preamble).

## What it says

* **Rung 12's pilots are over-provisioned.** On its own frame and receiver, PACTOR-4's geometry is 1.20× the rate
  for at most 0.49 dB, on the 1 Hz channel where rung 12 is the ladder's top. B1 is a drop-in candidate for rung 12
  itself: 3218 bps raw on MPP, against PACTOR-4's delivered 2933 at MPP 20 (Take Three).
* **B2 dominates A2.** 4291 bps with its `poor` crossing at +14.02 dB, against A2's 4016 bps at +15.67: faster, and
  1.65 dB lower.
* The fading-safe rungs 2, 3, 10 and 13 share rung 12's 20-per-48 geometry; the Doppler-gated rungs 0, 1, 11 and 15
  run 12 per 96, whose 12-symbol runs barely exceed the 11 a 6-tap estimate needs. Whether 32-per-207 lifts the
  first family's rate or the second family's gate is untested: each is a further arm.
* None of this is a session result. The airtime breakdown of the same day
  ([record](airtime_breakdown_2026-12-09.md)) found that on fading a lost answer, not a lost frame, is where a
  session's time goes, and A2's PHY gain was mostly given back there. A B arm in sessions is Step 1's T1–T5, the
  owner's gate.

Data: the mini `~/fractor-bench-data/2026-12-09_fft/step0b_s0.jsonl`, `step0b_s34m.jsonl`; the bench-b
`~/fractor-bench-data/2026-12-09_fft/step0b_s1.jsonl`.
