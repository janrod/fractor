# PRD — the command's Doppler operand from the receiver's own reading, safe on fading (G1)

**Status:** proposal (2026-12-08), for the owner's gate. Owner 2026-12-08: the lever falsified as built goes to a
fading-safe PRD, its falsifiers OD1–OD3 written first ([DECISIONS](../DECISIONS.md)). Built and measured 2026-12-08
(owner GO): §4 holds for D2 and D1, 1.086× at WGN 20–30, no cell below 1.000× ([record](../bench_results/g1_d2_2026-12-08.md)). D2 merged 2026-12-08 (owner), its switch and arm D1 deleted.

## 1. The problem, measured

On `main` (lockstep `stack-sim`, [re-run](../bench_results/g1_main_rerun_2026-12-08.md)) a session at WGN 20–30 opens on
rung 12 (2678 bps) for about 50 s, four DATA bursts, before stepping up to rung 0 (4629 bps). WGN 30 delivers no more
than WGN 20 (2403 against 2406 on-air bps), 0.45× PACTOR-4 (Take Three). The answering station measures the path it
commands (0.0 Hz from its third window), but its command is mapped with the Doppler the sender reports
(`AdaptiveLink._command`: the frame's `report_doppler_q`, else `shared_doppler_hz`). The sender measures that from one
short reply a turn and logged none in the session; until it does, rungs 0/1/11/15 stay shut by the Doppler gate.

Mapping the command with the receiver's own reading whenever the report carries none (`research/g1-own-doppler`
`1bed7945`) was falsified as built ([record](../bench_results/g1_own_doppler_2026-12-08.md)): 1.13× at WGN 20–30 (OD1
asked 1.15×), 0.73× at MPG 5, where an early 0 Hz reading opened rung 11 on a fading channel (9 rung-11 bursts against
4, 41 key-downs against 32).

## 2. Research

- **The incumbents** (`prior_art_rate_control_2026-11-25.md` §A.6, the comparison table): every system with a
  published rule steps up on a count or on measured delivery, never on one reading. PACTOR needs 4 clean packets in a
  row; ARDOP a quality over threshold and 2 ACKs; Mercury measured goodput, a probe and a confirming round.
- **None gates on Doppler** (`prior_art_phy.md` §15 item 2); Fractor's gate on rungs 0/1/11/15 is its own, kept on
  evidence (C-disp A, B).
- **This repository's dead end** (`LESSONS.md`, C-disp B2, 2026-10-10): a delivery latch in place of the gate lost,
  because a 3000 B session is about 20 frames and learning the path from losses costs most of it. So the gate stays;
  only its operand's source and timing are in question.

## 3. Solution

**Baseline copied:** PACTOR's step-up count ("4 clean packets in a row"), applied to the gate's own input rather than
to delivery.

**Improvement (D2, recommended):** when the report carries no Doppler and none was negotiated, the receiver's own
reading becomes the command's operand only after it has read the path on **two consecutive windows that each decoded a
multi-frame coherent burst**, every reading at or under the gated rung's cap, and the two within 0.05 Hz of each other.
One reading, or readings from single short frames, never opens a gated rung. Until then the operand stays unknown, as
on `main`.

**Arm D1 (measured beside it, not recommended alone):** D2 plus a fading test on the receiver's own decodes: the
spread of the burst's per-frame SNR at most 2 dB. It keeps the gate shut on a channel that fades within a burst, at the
cost of one more statistic.

**Cost side:** no wire change; receiver-side mapping only (`AdaptiveLink._command`); a station that opens a gated rung
on a slow fade still learns from losses (the S2 path); forecloses nothing (the sender's report, when present, still
wins). Expected gain, a hypothesis: about two of the four rung-12 turns at WGN 20–30, so roughly halfway between `main`
and the falsified lever's 1.13×.

## 4. Review — written before any run

The falsified lever's bars, unchanged, on the same grid (19 cells, seed 1, lockstep, on-air bytes), plus a fading set
and a real-time check:

| id | fires if |
|---|---|
| OD1 | WGN 20 or WGN 30 under 1.08× `main` (the expected half of the lever's 1.13×) |
| OD2 | any cell under 0.95× `main`; on MPG 5, MPG 10, MPP 5 and MPP 10 the sum over seeds 1–4 |
| OD3 | any run not bit-exact or not valid |
| OD4 | real time on WGN 20 and MPG 5 reads under 0.95× its own lockstep run (the harness, `g1_main_rerun` addendum) |

## 5. Gate

The owner's: build D2 (and arm D1) on a research branch and run §4, or not. A merge would follow only on §4 holding
and its own blast radius.
