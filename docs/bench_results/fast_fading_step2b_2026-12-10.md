# B1 in slot 9 (Step 2b, fresh seeds): T1 fires by its letter on MPP 15, traced to `main`'s OLLA pinned at its cap (2026-12-10, `stack-sim`)

Dated record; not edited after the fact. Step 2b of the fast-fading PRD
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §7.1), registered before any run (`b2e46118`, 17:30; owner
2026-12-10, "proceed with the recs"). It follows Step 2a ([record](fast_fading_step2a_slot9_2026-12-10.md)), whose T2
fired by its letter on two single-seed cells.

## What ran

Lockstep stack-sim on the Mac mini, 17:29:57–18:05:32, four lanes, the research tree `3139c972` in `~/Dev/fm-g9`, one
`.env`. Arm G9″ (B1 in slot 9, gated: B1 where the Doppler is unknown or above 0.15 Hz, rung 12 where it is known and
at or below) against `main` (the same tree, switches off), on every Step 1b cell from 5 dB up (WGN 5–30, MPG `good` and
MPP `poor` 5–20, MPP 15 and 20 at 3 kB) at seeds 5–8, plus `main`'s MPP 5 seed 1 again (2ae's start race). 105 new
runs; the 16 WGN 20 and MPP 10 runs at seeds 5–8 were reused as registered. Driver and scorer:
`~/fractor-bench-data/2026-12-10_g9/step2b.zsh`, `score2b.py`; output `score2b.txt`.

## The clauses

| clause | reading | verdict |
|---|---|---|
| T1, MPP 15, seeds 1–8 summed (bar 1.15) | 1.102× | **fires** |
| T1, MPP 20, seeds 1–8 summed | 1.182× | holds |
| T2, every cell, seeds 1–8 summed (bar 0.95) | lowest 0.975× (MPP 10) | holds |
| T2, seeds 5–8 alone (reported) | lowest 0.882× (MPP 20 at 3 kB), MPP 15 0.956× | below the bar on two cells |
| T3, every run of either arm | 242 of 242 valid, delivered bit-exact, uncapped | holds |

Per cell, seeds 1–8 summed (WGN: seeds 1 and 5–8): WGN 30 1.007×, 20 0.986×, 15 1.140×, 10 and 5 1.000×; MPG 20
1.049×, 15 1.122×, 10 0.996×, 5 1.000×; MPP 20 1.182×, 15 1.102×, 10 0.975×, 5 1.001×; MPP 20 at 3 kB 0.982×, MPP 15 at
3 kB 1.067×. `main`'s MPP 5 seed 1 delivered on the re-run (G9″ 1.020× it).

Single seeds swing both ways on fading: G9″ reads 1.636× on MPP 15 seed 1 and 1.381× on MPP 20 seed 8, and 0.473× on
MPP 15 seed 8 and 0.462× on MPP 20 at 3 kB seed 7. The first two of those were already in Step 2a's T1.

## The trace (registered: a firing cell is traced before anything else)

**MPP 15 seed 8 (0.473×).** Replayed on the same tree with one instrument field (the OLLA offset in each receive
record); it reproduced the Step 2b run to the byte (1345.4 bps; `main`'s replay 2845.6 bps, identical too). A second
replay that also logged the command's layers reproduced the shape but not the byte (21 bursts against 23); the chain
below reads its layers, the offsets the first replay's. Outputs: `~/fractor-bench-data/2026-12-10_g9/trace/`.

1. At 29 s B1's first burst, reported +11.8 dB with the Doppler not yet read, delivered 8 of 11 frames. The OLLA
   offset went to −1.35 dB, so the next command priced +10.5 dB, below B1's entry (+11.0 dB at unknown Doppler): the
   map named rung 2. On the same seed `main`'s first rung-12 burst at +11.0 dB delivered 9 of 9 and nothing moved.
2. The reply carrying the following command (B1 at +12.5 dB, 0.8 Hz) was lost in a fade (the sender's window at
   63.8 s heard nothing), so the sender repeated rung 2 into the same fade at 79 s: 2 of 13 frames.
3. That one window drove the offset from −1.2 dB to the −10 dB cap (`olla_max_offset_db`). The window bills `lost`
   as the burst's announced length less the frames decoded (`feed_outer_loop`), so a 27-frame announcement would bill
   25 losses at up to 0.5 dB each; consistent with the logs, not confirmed.
4. Every later burst delivered all its frames (9 of 9, 5 of 5) on rungs 3 and 13, above their waterfalls, where a
   delivered frame leaves the offset at rest and only the leak (0.004 a frame) moves it: −10.0 → −7.3 dB over the
   next 200 s. The receiver commanded from reports of +2 to +6.5 dB while it measured +11 to +16 dB.

`main`'s offset on the same seed never went below −0.45 dB (one lost frame).

**MPP 20 at 3 kB seed 7 (0.462×).** A 3 kB payload fits one burst. G9″'s first B1 burst left frames to resend
and took a second turn (71 s span against `main`'s 46 s); `main`'s single rung-12 burst delivered. One lost frame
decides the cell.

## What this says, and what it does not

- The loss on the firing cell is `main`'s OLLA pinned at its cap by one faded window: a station mechanism both arms
  carry. B1 supplied the trigger on this seed: its entry point sits 0.25 dB above rung 12's at unknown Doppler, so
  a 1.35 dB offset after its first burst stepped the command down to rung 2, which met the fade.
- Whether `main` is pinned as often on other seeds is not measured here. The summaries' `median_headroom_db` cannot
  answer it for G9″: the harness reads slot 9 with the old crawl rung's floor (−7.2 dB), a reporting field only;
  goodput is scored without it.
- An offset at its −10 dB cap that recovers only by the leak (about 170 frames a halving) is a hypothesis for a
  `main` defect on fading (BACKLOG 41's step logic and the OLLA's rest rule), not a measured one.

## Owner calls

1. T1 fired by its letter; the landing (§7.2–7.5) does not proceed on this evidence.
2. Whether the OLLA pin is traced and fixed on `main` first (a defect fix restores the rest rule's intent; its
   falsifier written before any run), after which Step 2b re-runs on both arms at the same seeds.
