# B1 in rung 12's slot: T1 and T3 hold, T2 fires on WGN 20 (2026-12-09, `stack-sim`)

Dated record; not edited after the fact. Step 1b of the fast-fading top rung
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §6, owner GO 2026-12-09 "Go on all four"). Step 0b's B1
([record](fast_fading_step0b_2026-12-09.md)) replaces rung 12 itself: 16-QAM r1/2 ×4 on rung 12's frame and receiver
with PACTOR-4's 32 pilots per 207 data symbols, 3218 bps against rung 12's 2678. Its rows are Step 0b's
(`poor` +9.68, `moderate` +9.96, `good` +11.54 dB@4k). Step 1's falsifiers T1–T5 apply unchanged, written before
Step 1 ran. Research, not for `main`: `research/fast-fading-top` `c346895c` (`FRACTOR_FFT_SLOT=12`, the arm
injected in rung 12's slot; no other rung changes).

## The run, and its checks

Step 1's grid: 51 lockstep cells on the Mac mini, both arms from one tree and one station `.env` (the injection off for
`main`): WGN, MPG and MPP at −5…+20 dB on seed 1 (WGN to +30), MPG and MPP +5…+20 on seeds 2–4, and MPP 15/20 at
3 kB on seeds 1–4. `main` re-run from the research tree with the injection off reproduces Step 1's `main` run on
the two cells checked, WGN 20 and MPP 20 seed 1 (`main_chk`). On-air bytes, as G1's grid.

## The falsifiers

| falsifier | B1 in slot 12 | A2 in slot 15 (Step 1) |
|---|---|---|
| T1: MPP 15 or 20, seeds 1–4 summed, ≥ 1.15× | MPP 15 1.259×, MPP 20 1.173×: holds | 0.996×, 1.146×: fired |
| T2: no cell < 0.95× | WGN 20 0.916×: **fires** | MPG 20 0.772×, MPG 15 0.930×: fired |
| T3: every run bit-exact and valid | 51 of 51 B1 runs: holds | holds |
| T4: real time ≥ 0.95× its lockstep run | not run | 1.33× |
| T5: the CM5 | not run | not run |

Seeds 1–4 summed (on-air bytes, `main` / B1, ratio, per seed):

| cell | `main` | B1 | ratio | per seed 1–4 |
|---|---|---|---|---|
| MPP 20 | 7814 | 9163 | 1.173 | 1.110 1.202 1.179 1.198 |
| MPP 15 | 7039 | 8865 | 1.259 | 1.636 1.173 1.179 1.196 |
| MPP 10 | 3972 | 3996 | 1.006 | 1.002 1.020 1.000 1.000 |
| MPG 20 | 8202 | 9058 | 1.104 | 1.232 1.044 1.013 1.149 |
| MPG 15 | 6507 | 7992 | 1.228 | 1.083 1.237 1.224 1.387 |
| MPG 10 | 4196 | 4783 | 1.140 | 1.118 1.149 1.335 1.031 |
| MPP 5, MPG 5 | | | 1.000 | 1.000 on every seed |

Seed 1 only: WGN 30 1.003×, WGN 20 0.916× (2613 against 2393), WGN 15 1.203×; WGN 10 and below, MPG and MPP 0 and
−5 1.000×. The 3 kB MPP cells 1.068–1.069× (median of seeds).

## WGN 20, traced

`main` opens on rung 12 and steps up to rung 0 at 46 s, once D2's own Doppler reading has unlocked the lean rungs.
With B1 in the slot the session stays on B1 from 8 s to 126 s and never keys rung 0. The selector ranks the two on
their `good` rows, the row it applies at a measured Doppler of 0 Hz. At +18.7 dB@4k that prices B1 at 2637 bps and
rung 0 at 2413 (`main`: rung 0 2413, rung 12 2280), so B1 outranks rung 0. On the static path rung 0 is clean and
4629 bps raw, so the ranking is wrong there; on Watterson `good` (MPG 20) the same ranking delivered 1.104×. At
+28.7 dB rung 0 outranks B1 again, and WGN 30 steps up at 78 s against `main`'s 46 s (1.003×). WGN 15 sits below
rung 0's reach in both arms, and B1 carries 1.203×.

The fault sits in the selector's pricing, not B1. A static path is priced on the `good` (0.1 Hz) row because the
surface has no static row for a coherent rung; until now the slack was invisible, because rung 12 never outranked rung 0
on `good` above +18 dB. This is the PRD's companion, the static top (rung 15 off by drive, coherent rungs priced
on `good` rows), measured for the first time as a cost.

## What it says

* B1 is the first top-rung arm to hold T1, and it does on both MPP cells and every seed (1.110–1.636×). It also
  carries 1.10–1.23× on MPG 10–20, where A2 lost up to 0.77×. A2 was a new rung behind the 0.15 Hz gate, priced near
  its floor; B1 is rung 12 at 1.20× the rate for at most 0.49 dB, so it flies where rung 12 flew.
* T2 fires by its letter on one cell, and its cause is the static-path price. Two ways forward, both hypotheses
  until measured, the choice the owner's: (a) price a coherent rung on its AWGN row when the measured Doppler
  is near 0 Hz (the static top's question, and it would also move `main` at WGN 20–30); (b) keep rung 12 below the
  gate and offer B1 only at or above 0.15 Hz, which returns WGN and MPG to `main`'s decisions and keeps MPP's gain.
* None of this is on air, and T4 and T5 have not been run for B1.

Data: the mini `~/fractor-bench-data/2026-12-09_fft/b1_s12/` (51 cells), `main/` and `main_chk/`; scorer
`score_step1.py b1_s12`.
