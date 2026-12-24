# A top rung for fast fading: Step 0 holds, Step 1 fires T1 and T2 (2026-12-09, `passband-sim` / `stack-sim`)

Dated record; not edited after the fact. The [PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) wrote S1 and
T1–T5 before any sweep (owner GO on Steps 0 and 1, 2026-12-09). Research, not for `main`: `research/fast-fading-top`
`98da0b0b` (the Step 0 harness, `scripts/run_fast_fading_top_step0.py`) and `3fee2ffb` (Step 1's injection), both on
`main` `82f20fef`. The arms keep rung 12's frame (16-QAM ×4, dense pilots, the long-delay DD fit) and change only the
code rate: A1 r2/3 (k 5184, 3570 bps), A2 r3/4 (k 5832, 4016 bps). A0 is a diagnostic: rungs 0 and 15 at 1 Hz.

## Step 0: both arms pass S1 (`passband-sim`, Mac mini M2 Pro)

The station's T/2 receiver and the bare `RungLink` on the same audio, 256 blocks a cell, 151 cells in two shards
(2471 s and 2801 s wall). Known-good first: every arm decodes 8 of 8 at +30 dB AWGN on both receivers. Rung 12's bare
decode against its stored chain records (2026-10-12, same seeds): 6895 of 6912 blocks the same over 27 cells. Of the
17 that differ, 16 now decode where the stored run failed (AWGN +4 ×6, +6 ×3; `moderate` +8 ×3, +10, +14; `good` +8,
+16) and one the other way (`good` +12): the receiver has changed since 2026-10-12, the channel has not.

FER ≤ 0.10 crossings (T/2 / bare, dB@4k) and delivered rate against rung 12 in the same cell:

| arm | `poor` (1 Hz) | `moderate` | `good` (0.1 Hz) | AWGN | best on `poor` ≤ +20 | S1 |
|---|---|---|---|---|---|---|
| rung 12 | +9.19 / +8.94 | +9.61 / +9.59 | +11.50 / +12.64 | +5.04 | 1.00× | — |
| A1 r2/3 | +13.58 / +12.50 | +14.26 / +14.11 | +15.00 / +16.87 | +6.50 | 1.33× | proceeds |
| A2 r3/4 | +15.67 / +14.69 | +15.65 / +15.12 | +17.10 / +19.45 | +8.11 | 1.49× | proceeds |
| A0 rung 0 | +19.40 / +16.42 | — | — | — | 1.58× | diagnostic |
| A0 rung 15 | never (FER floor ~0.3) | — | — | — | 1.10× | diagnostic |

* **The survivor is A2.** By §5's rule (the highest delivered rate summed over `poor` +14…+20) it carries 14,200 bps
  against A1's 13,903. A1 ran beside it in Step 1 as a reported arm with no verdict of its own.
* **The Mercury anchor** (3100 bps at FER ≤ 0.10 on `poor` at ≤ +14.45 dB): A1 meets it (3291 bps at +14, FER 0.078);
  A2 does not (2620 at +14, 3703 at +16).
* **Slow fading is the harder channel for both arms.** A2's bare crossing is +19.45 on `good` against +14.69 on
  `poor`: a frame sits inside one 0.1 Hz fade, where at 1 Hz the code averages across it.
* **Rung 15 at 1 Hz** still carries 4825 bps at +28 dB but never reaches FER 0.10, so the 0.15 Hz gate on it stands.

The Step 1 rows file (`rows.json`) is the bare decode's FER on the chain grid; the declared floor is the harder of the
`moderate` and `poor` crossings: A1 +14.11, A2 +15.12. There is no `poor` row, so at 1 Hz the selector prices the
candidate on the floor rule.

## Step 1: T1 and T2 fire, T3 holds (`stack-sim`, lockstep, Mac mini)

Both arms and `main` ran from the same tree and station `.env`, the injection off for `main`: 51 cells each, 153 runs,
all exit 0, 41 min. Known-good: `main` here reproduces the 2026-12-08 D2 runs exactly (WGN 20 4274.2 bps, WGN 30
4270.3, same key-downs and delivery times). The candidate flies in slot 15, which no default station keys. On-air
bytes are the payload over its 1.60–1.64× compression (3 kB cells as ratios only).

| falsifier | A2 (the survivor) | A1 (reported) |
|---|---|---|
| T1: MPP 15 or 20, seeds 1–4 summed, ≥ 1.15× | MPP 20 1.146×, MPP 15 0.996×: **fires** | 1.138×, 1.039× |
| T2: no cell < 0.95× | MPG 20 0.772×, MPG 15 0.930×: **fires** | MPG 20 0.910×, 15 0.947×, 10 0.870× |
| T3: bit-exact and valid | 153 of 153: holds | holds |
| T4: MPP 20 s1 real time ≥ 0.95× lockstep (bench-b) | void (see below) | 3801 vs 3100 bps, 1.226×: holds |
| T5: CM5 burst decode ≤ 1.0× real time | not run: the CM5 did not answer on the tailnet | not run |

Seed 1 grid, on-air bps, `main` → A2: WGN 30 2610 → 2880 (1.103×), WGN 20 2613 → 2867 (1.097×), MPG 20 1952 → 2058
(1.054×), MPP 20 1933 → 1380 (0.714×), MPP 15 1188 → 1600 (1.346×); every cell at or below WGN/MPG 15 and MPP 10 the same
bytes (1.000×, MPG 15 1.001×). The seeded sums, A2 per seed:

| cell | `main` summed | A2 summed | ratio | per seed 1–4 |
|---|---|---|---|---|
| MPP 20 | 7814 | 8955 | 1.146 | 0.714 1.111 1.315 1.438 |
| MPP 15 | 7039 | 7012 | 0.996 | 1.346 1.032 0.741 1.000 |
| MPG 20 | 8202 | 6333 | 0.772 | 1.054 0.812 0.535 0.736 |
| MPG 15 | 6507 | 6050 | 0.930 | 1.001 0.849 1.000 0.858 |
| MPP 20, 3 kB (median) | 1254 | 1396 raw | 1.113 | 0.602 1.151 1.085 1.151 |
| MPP 15, 3 kB (median) | 1296 | 1254 raw | 0.968 | 1.000 1.000 0.280 1.000 |

Against PACTOR-4 (Take Three, the four-seed mean): MPP 20 `main` 1954 (0.67×), A2 2239 (0.76×); MPP 15 `main` 1760
(0.87×), A2 1753 (0.86×); MPG 20 `main` 2051 (0.72×), A2 1583 (0.55×).

### What the traces show

* **The candidate is decodable; it flies too close to its floor.** After each data burst, frames heard against
  frames sent, over every MPP and MPG cell: `main`'s rung 12 1101 of 1147 (96.0%, one whole burst missed in 137),
  A2's slot 15 401 of 433 (92.6%, 2 in 55), A1's 545 of 578 (94.3%, 2 in 72); `main`'s rung 11 loses more (88.1%,
  2 in 85). No defect specific to slot 15 shows. Each loss costs a retransmission turn that the rate does not repay:
  at MPP 20 seed 1 a 9-frame A2 burst at 96.4 s went unheard and the session spent about 60 s recovering
  (delivery 212.6 s against `main`'s 151.8 s).
* **MPG loses on the `good` row.** At a measured Doppler of 0.02–0.10 Hz the selector prices on `good`, where A2 at
  +16…+22 dB outprices rungs 12 and 0. In slow fades those bursts lose frames: MPG 20 seed 3, A2 20 of 168 frames lost
  against `main`'s 1 of 154, delivery 232 s against 124 s.
* **WGN gains for the same reason.** At 0 Hz the `good` row puts A2 above rung 0 at +18.75 dB, and on a static
  channel it delivers (WGN 20 107 s to DISCONNECT against 117 s). That is the static-top companion's pricing (PRD §8),
  not this rung's job.

### T4's void run and T5

A2's real-time run delivered bit-exact but read 430 bps with 129 late blocks, so it is void. The bench-b's power
log shows clamshell sleep at 07:49:14 and dark wakes after it, under a run that started at 07:47:44. Step 0's shard
there ran about 15× slower than the mini's, likely for the same reason (a hypothesis). A1's real-time run ended at
07:47:44, before the sleep. For T5, the 2026-12-07 method on the laptop gives the candidate's worst case at the same
cost as rung 12 (0.111–0.113× against 0.116–0.117× real time; same frame, 15,552 symbol-iterations). From rung 12's
0.549× on the CM5, the candidate would sit near 0.55× there: a hypothesis until measured.

## Not done, and the owner's

The PRD stops at a fired Step 1. Two forms could address what the traces show. Each would be a new arm with its
falsifier written first, behind the owner's gate:

* **Offered only where rung 12 is the ceiling**: above the 0.15 Hz gate, with no `good` or `moderate` row, so MPG and
  WGN return to `main`'s decisions. Hypothesis: T2 then holds by construction and T1 is decided on MPP alone, where A2
  read 1.146× and 0.996×.
* **A step-up margin** on the candidate (the field rung 15 already carries) to keep it off its floor on MPP. It would
  trade some of seeds 2–4's gain for seed 1's loss; unmeasured.

Data: the Mac mini `~/fractor-bench-data/2026-12-09_fft/` (Step 0 `step0*.jsonl`/`.log`, `rows.json`, Step 1 `main/`,
`a1/`, `a2/`, `step1.zsh`, `score_step1.py`); the bench-b `~/fractor-bench-data/2026-12-09_fft/t4/`.
