# 2ag's falsifiers FG1–FG4 on lockstep stack-sim: arms C, K and L (2026-12-13)

Evidence class: `stack-sim` (lockstep). Machines: the Mac mini (phase C, the IC-7300 and FTX-1F classes) and the
bench-b (the limp class), each class's arms on one machine with one station `.env`. 3000 B a session, cap 1800 s,
seeds 1–3. Falsifiers registered 2026-12-12 night in the PRD (§5) before any build; each new arm registered in the
campaign header (`~/fractor-bench-data/2026-12-13_fg/fg.zsh`) before its first run. Scorer `score_fg.py`, read with
`ARM=C|K|L` against the same `main` runs (M = `main` `04df3a4f`).

## The arms

| arm | tree | the calibrated peer's crossing | the limp peer's crossing |
|---|---|---|---|
| C | `ed44861d` | every crossing priced at the reading − 6.63 dB, rung and control tier | priced at − 6.63 dB, control robust, a one-frame probe |
| K | `cb715c60` (rebased `f1b36303`) | every crossing at − 5 dB (C-ref's `START_MARGIN_DB`) | as C, at − 5 dB |
| L | `5e931772` | as `main`: C-ref's first command only, `main`'s tier | as K |

B1 (a responder's silent window cut at its give-up budget, floored at 3 s) and B2 (a delivered idle responder gives up
`no_progress_s` past the peer's teardown span) are in all three.

## Results

**FG2/FG4, phase C** (33 pairs, normalised drive):
- C fires FG2: geomean 0.9705; WGN 10 0.948, MPG 10 0.952, MPP 10 0.960, MPM 10 0.794. Traced to the first command's
  probe at 6.63 dB where C-ref priced it at 5 (rung 10 for rung 3, 1.4 s), and the fading timelines that moved with it.
- K holds: geomean 1.0027, lowest MPG 5 0.989.
- L holds: geomean 1.0000, every cell 1.000×.
- FG4 0/0 on every arm.

**FG3, the IC-7300 class** (`--drive keyed`, natural drive, bit 3 set; 7 cells × 3 seeds):
- K fires FG3 by its letter: WGN −2 dB 0.797× on all three seeds (static AWGN, so they agree); every other cell 1.000×.
- Traced on `icK/wgnm2_s1` against `icM`: every burst crosses families. The responder reads the robust frames at
  +3.35 dB (true −3.25) and the coherent ones at −3.7. On `main` that robust reading commands rung 3, which delivers
  9 of 9; K prices it at −1.65 dB and commands rung 10. So rung 3's price row is at least 1.6 dB conservative on AWGN,
  and `main`'s 6.6 dB over-read happens to cancel it.
- L holds: every cell 1.000×, 21 of 21 delivered on both arms.

**FG1, the limp class** (`--drive keyed`, an empty drive table, bit 3 clear; read on K's runs for L):
- L matched K exactly on the two registered check runs (`wgn0_s1`, `mpg5_s1`: delivery 1422.2 / 737.13 s, key-downs,
  span and retransmits identical), so FG1 for L is read on K's 21 runs.
- Holds: K delivers 21 of 21 against `main`'s 17 of 21; responders outlive their initiators by 109–118 s (bar 400)
  against `main`'s up to 2948 s; no call ends unopened.
- Goodput to delivery, K over `main`, seeds summed (reported, not barred): WGN −2 0.808, WGN 0 0.927, WGN 10 2.093,
  MPG 5 1.747, MPG 10 0.903, MPM 10 1.517, MPP 10 5.245. The losses are the one-frame probe at static and low cells.

**The FTX-1F class** (bit 3 set, coherent capped at 0.066; reported beside FG1, not barred):
- K: goodput 1.16× (WGN −2), 1.51× (WGN 0), 1.61× (WGN 10), 0.72× (MPG 5), 0.92× (MPG 10), 1.19× (MPM 10), 2.18× (MPP 10);
  16 of 21 delivered on both arms. Its two losing seeds (MPG 5 s3 0.720, MPG 10 s3 0.635) ride robust rungs 8 and 9 in
  both arms; the difference is K's control tier priced 5 dB down, whose robust control flies trains of 6–20 frames
  where `main`'s run 33–108.
- L: 1.000× in every cell, 16 of 21 delivered on both arms; outlive ~540 s against `main`'s ~2938 s.

**Blast radius** on L's exact tree (`b7265e4a..5e931772`, 257 files): 4690 passed, 7 skipped, 4 xfailed.

## What it means

L carries the two harms 2ag was opened for, the limp station's coherent family priced on its robust frames and the
responder's wait after an unheard teardown, and holds every registered falsifier. What L leaves is K's FTX-1F gain: a
calibrated peer whose coherent drive is capped reads high on its robust frames by more than any one offset, and the IC-7300
class shows that removing the over-read exposes rung 3's conservative row. Both belong to a measured per-peer gap and a
re-priced row (BACKLOG 2ah), not to a fixed offset.

## Validity

Lockstep stack-sim: no late block or underrun in any scored run (`invalid: none`). Fourteen in-flight runs were lost
when a campaign loop was stopped (zsh HUPs a loop's jobs); their partial directories were removed and re-run, and the
loop now sets `NO_HUP`. The bench-b's load reached 27 at 08:52 and its ssh stalled for a few minutes; lockstep decides
independently of load.
