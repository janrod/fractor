# 38c Step 1: the per-rung delivery ledger in the receiver's command (2026-12-11, `stack-sim`)

BACKLOG 38c; [PRD](../reference/prd_per_rung_ledger_2026-12-11.md) §9, falsifiers S1–S4 registered in `f316665e`
before any run. Step 0's record: [ledger_step0_2026-12-11.md](ledger_step0_2026-12-11.md).

**Verdict.** S1 and S2 hold, S3 fires: the fading geometric mean is 1.000× against a bar of 1.02×. By the registered
outcome 38c parks. S4 reads "the change ran" (22 moves on L's fading runs), but every one of the build's 29 moves was
on the data sender's command for the reply path. The data receiver's command, the one the PRD meant to price, never
moved in 105 runs. On this grid the commanded data rungs delivered 0.82–1.00 of their frames, and a demotion pays only
below about 0.6, so the ledger had nothing to correct.

## Setup

- Lockstep `stack-sim` on the Mac mini, 4 lanes, BLAS pinned, `FRACTOR_ANTENNA_BAND=dummy`.
- Tree `build/rung-delivery` `e6a18ca5`: `main` `53e0a9ac` plus the build (`arq/rung_delivery.py`, `_delivery_pick`
  in `arq/link.py`, the `dlv_moves` field). This is a research arm, not mergeable as built: `test_no_ab_switches` fires on
  `FRACTOR_RUNG_DELIVERY` by design.
- Arms: M, the switch off; L, `--station-env FRACTOR_RUNG_DELIVERY=1` (confirmed in every L summary's `station_env`).
- Grid: Step 2b's, as registered. 210 runs, 08:08:46 to 09:29:41 JST.
- Driver, scorer and runs: `~/fractor-bench-data/2026-12-11_dlv/` (`step1.zsh`, `score1.py`, `l/`, `m/`) on the mini
  and the laptop.

## The falsifiers

| id | reading | bar | verdict |
|---|---|---|---|
| S1 | lowest cell 0.996× (MPG 10), geometric mean 1.000× over 15 cells | 0.97× / 0.99× | holds |
| S2 | 210 of 210 valid, bit-exact, uncapped after one re-run (below) | any run | holds |
| S3 | fading geometric mean 1.000× over 10 cells | below 1.02× | **fires** |
| S4 | `dlv_moves` over L's fading runs: 22 | zero | the change ran (see "Where it moved") |

S2's re-run: M's `mpg15_s3` was void at the first pass ("no key-down"). Station A died in `rig.start()` with
`RigError: rigctld closed the connection`, before any audio. This is a harness start fault in the arm without the
change. It was re-run once on the same tree after the campaign (done by 09:32): delivered, bit-exact, 2198 bps, the same goodput to delivery
as L's. The void run is kept as `m/mpg15_s3.void_rigctld`.

Per cell, L against M, seeds summed (every seed 1.000× except MPG 10 seed 3, 0.966×):

| cell | ratio | cell | ratio | cell | ratio |
|---|---|---|---|---|---|
| WGN 30 | 1.000 | MPG 20 | 1.000 | MPP 20 | 1.000 |
| WGN 20 | 1.000 | MPG 15 | 1.000 | MPP 15 | 1.000 |
| WGN 15 | 1.000 | MPG 10 | 0.996 | MPP 10 | 1.000 |
| WGN 10 | 1.000 | MPG 5 | 1.000 | MPP 5 | 1.000 |
| WGN 5 | 1.000 | MPP 20 3 kB | 1.000 | MPP 15 3 kB | 1.000 |

## Where it moved

Four L runs moved a command: WGN 15 seed 6 (7), MPP 10 seed 1 (7), MPP 20 3 kB seed 5 (6), MPG 10 seed 3 (9).
Every move was in station A's record. A is the initiator and the data sender, so its command prices B's replies, which
carry only control. B, the data receiver, logged `dlv_moves` 0 on every run.

The reason is the feed (`_feed_ledger`):
- A decoded DATA burst bills its rung. Only B decodes DATA.
- A due dark window bills the commanded rung one lost frame. At A that is the rung it commands for B's replies.

So A's ledger holds only lost frames, and it demotes the reply path whenever a reply is missed. In three of the four
runs the delivery time and goodput match M's exactly, and the arms differ only after the payload was delivered.

The fourth run, MPG 10 seed 3 (0.966×), traces to such a move. The arms are decision-identical up to 132.6 s. At 132.6 s B keyed its KEEPALIVE on rung 2 in L and on rung 12 in M, because A's ledger
had demoted the reply rung. At 176.0 s L's A heard nothing where M's had heard B's reply at 169.9 s. The lost reply
put delivery 12.2 s later (357.2 s against 345.0 s).

## Why the data path never moved

Data frames heard over frames sent, per rung, over all of L's runs (A's `tx` records against B's `rx` records):

| channel | rung (info bps): delivery |
|---|---|
| WGN | r0 (4629) 1.00, r12 (2678) 1.00, r11 (1747) 1.00, r13 (1377) 1.00, r3 (669) 1.00, r10 (344) 1.00 |
| MPG `good` | r0 0.82, r12 0.91, r2 (1820) 0.95, r11 0.93, r13 0.91, r3 0.98, r10 0.96, r8 1.00, r7 1.00 |
| MPP `poor` | r12 0.97, r2 0.82, r11 1.00, r13 0.99, r3 0.96, r10 1.00, r8 1.00, r7 1.00 |

The ledger acts only where the commanded rung's offset is not identifiable. On WGN and MPG `good` a row prices the
coherent rungs, so it mostly stands aside. Where it may act, a slower eligible candidate without evidence scores its
full rate, so a demotion wins only when the commanded rung's delivery falls below the two rates' ratio. Two examples:
- Rung 0 at 0.82 still prices at 3800 bps against rung 12's 2678.
- On MPP the one rung near the line is rung 2 at 0.82 (1492 bps). Rung 11 (1747) is mostly gated off at `poor`'s Doppler
  (3 frames sent on MPP), and the next eligible rung, rung 13, scores 1377.

So on this grid the selector and OLLA already keep the data path where it delivers.

## What this does and does not show

- On `stack-sim`'s Watterson grid the per-rung ledger has nothing to correct on the data path. It changed goodput only
  through the reply path, which the PRD's feed rule billed by its letter. There it cost one lost reply.
- It does not show that the sky has nothing to correct. Step 0's sky frames failed at 0.288 where the AWGN rows predict
  0.071 ([SR](fast_fading_sr_sky_2026-12-10.md)). Whether the simulator under-represents that regime is open, and it is
  the reason a sky leg was in 38c's plan. That leg is not proposed here.
- If 38c is revived, its feed should bill only the data direction: a dark window at the data sender is a missed reply,
  not a data rung's delivery. This is a hypothesis, not measured.
