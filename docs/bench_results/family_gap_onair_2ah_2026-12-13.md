# 2ah's premise on air: family crossings in 135 bench sessions (2026-12-13 night, `RF-bench` logs)

**Question** (BACKLOG 2ah, research step; ungated, nothing built). 2ag's campaign left two claims for a measured
per-peer gap ([record](fg_family_gap_campaign_2026-12-13.md)). First, a calibrated peer whose coherent drive is
capped reads high on its robust frames: K's 5 dB crossing price gained 1.16–2.18× on the FTX-1F class, `stack-sim`.
Second, rung 3's price row is ≥ 1.6 dB conservative (FG3). This reads both against what the two bench rigs did on air.

**Instrument.** `~/fractor-bench-data/2026-12-13_2ah/crossings.py`, output `summary.txt`. It joins every coherent
DATA key-down (sender S) to the receiver R's last decoded window before it, the reading S's command was priced on. A
robust-family basis is a crossing; a coherent one is a stay. The outcome is the frames R decoded from that key-down.
Clocks: S's key-down from its next window's `last_key_down_mono`, R's windows from `window_close_mono`, both mapped
to wall time through each log's `window_open_wall − window_open_mono`. A first version used `listen_s` as a window
length; it is the listen budget, and that version read stay FER 0.45–0.62 on sessions scored bit-exact. It was
rejected and fixed before any number here was read. The fixed join reproduces s507, s509 and s510 (2026-12-13) key-down
by key-down. Corpus: every bench session from 2026-11-21 to 2026-12-13 with both logs. 135 of them hold a coherent
DATA key-down (429 key-downs). s484 and s488 (2026-12-12, 2t's capture-ring sessions where C4 fired,
[record](capture_ring_c4_2026-12-12.md)) are excluded as a capture fault.

## Results

| sender | crossing, one-frame probe | crossing, full burst | stay | robust minus coherent at a crossing |
|---|---|---|---|---|
| FTX-1F, calibrated (0.15–0.22) | 0 of 33 lost | 29 of 257 lost (0.113) | 93 of 2305 (0.040) | median +1.33 dB, IQR −5.79…+5.61 (n 73) |
| IC-7300, natural | 0 of 16 | 3 of 5 (one burst) | 2 of 336 (0.006) | median −1.28 dB, IQR −3.72…+1.23 (n 17) |
| FTX-1F, limp | 0 of 2 | none | 0 of 39 | +11.07, +11.75 dB |
| IC-7300, limp | 0 of 3 | none | 0 of 68 | +5.24, +1.19, +4.12 dB |

- **The probe works on air:** every one-frame probe at a crossing decoded, 54 of 54 across both rigs and both modes.
- **The FTX-1F's pooled excess is rung mix, not the gap.** Per rung, crossing full bursts lose as stays do: rung 12
  3 of 99 against 17 of 906, rung 13 3 of 110 against 4 of 54. 18 of the 29 lost frames are one rung-2 burst (s246,
  2026-11-22, 7 of 25) whose robust basis and coherent reading agree (+9.7 / +9.71 dB). Rung 2 loses 65 of 505 staying.
- **Since 2026-11-23** the FTX-1F's 38 crossings (5 full bursts) lost 0 of 66 frames. The IC-7300's one lossy burst
  (s483, 2026-12-12, rung 10, 2 of 5) read its robust basis 1.3 dB *below* the coherent frames, so it was not an
  over-read; rung 10 at −1.9 dB@4k is near its floor.
- **The gap a calibrated or natural peer shows on air is small and noisy:** a median of +1.3 dB (FTX-1F) and −1.3 dB
  (IC-7300), with quartiles about ±5 dB from one turn to the next. A limp FTX-1F reads +11 dB, which L's limp rule
  already prices (5 dB down, robust control, a probe).

## What it means

- **The capped-coherent over-read that 2ah names does not show on air.** On the calibrated FTX-1F, `main`'s crossings
  lose no more frames per rung than its stays, and the probe never failed. So a measured per-peer gap has at most the
  rung-mix residue to recover, under 1% of the FTX-1F's frames (19 excess of 2595).
- **K's 1.16–2.18× is the harness's FTX-1F class.** The class keys coherent at a 0.066 cap with FSK at natural drive
  through stack-sim's linear medium, a 20 dB gap ([PRD §1](../reference/prd_family_gap_teardown_2026-12-12.md)). The
  bench FTX-1F calibrates to 0.15–0.22, and its ALC compresses the FSK, so the gap reads +1 to +4 dB. This is a
  hypothesis about which part of the class carries the gain; no stack-sim run tested it here.
- **Rung 3's "conservative row" is the static-price question.** On AWGN rung 3's chain row is FER 0 across the grid
  (−2 dB up). Its `good` row, the one `main` prices on, crosses FER 0.10 near +1.8 dB. FG3's WGN −2 cell is a static
  path, and pricing a static path on its AWGN row is a recorded dead end off the simulator (LESSONS, S3/S4: sky frames
  failed at the `good` row's rate). So re-pricing rung 3 for it would re-enter that dead end.
- **Recommendation (the owner's):** close 2ah without a build. If wanted, align stack-sim's FTX-1F class with the bench:
  a 0.15–0.22 coherent cap, and FSK compressed as the bench rigs' ALC does. That is a harness change (4e), not a
  station change.

## Validity

A replay of logged sessions on many trees (2026-11-21 to 2026-12-13, frame v8 then v9, C-ref and D2 landing in the
span), so it describes what flew, not one tree. The basis is the receiver's last decoded reading; the command it priced
is inferred from the next key-down's rung, which the receiver-commanded rate makes the same thing. Few crossings are
full bursts (40 FTX-1F, 1 IC-7300): 2ah's premise could still hold on a path or rig the bench lacks. One sound card
pair, dummy loads, 28.580 and 50.535 MHz.
