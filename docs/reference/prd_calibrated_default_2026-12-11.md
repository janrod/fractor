# Fractor at its best by default: a calibrated drive with the top rung, and limp mode without one

Status: L4 holds 2026-12-12 evening (`RF-bench`, [record](../bench_results/bench_evening_2026-12-12.md)): an uncalibrated 10 m logs `limp_mode` (source safe, withheld [0, 15]), the console names it as the call begins, the session keys rung 7 only; every falsifier read. Before: L1 holds on the IC-7300 2026-12-12 (`RF-bench`, [record](../bench_results/ic7300_width_a13_b1_2026-12-12.md)): rungs 0, 2, 3, 10–13 and 15 at the natural drive, 2520–2540 Hz at −26 dB at 5 and 10 W, so L1 holds on both rigs; L4's console check remains. Before: Step 2 merged 2026-12-12 (owner; L1 on the IC-7300 and L4's console check follow). L5, L5b and L5c read 2026-12-12 (`stack-sim` lockstep, [record](../bench_results/a13_l5_2026-12-12.md)): with bits 6 and 3 equal in both arms the merge candidate `0b5ceeee` decides as `main` on 36 of 36 runs (L5c holds); L5's MPG 10 0.894x is a fade draw the cap bits' frame content selects, not a decision. Before: L2 done 2026-12-12 (`stack-sim`, [record](../bench_results/a13_l2_2026-12-11.md)): both clauses hold on the readable pairs (IC-7300 class 1.000x on every cell; FTX-1F class lowest 0.995x, rung 15 only at WGN 45/50 on reports 26.4-33.1 dB), the validity clause fails by its letter on 13 FTX-1F floor runs that did not deliver (D 5, T 8), and the FTX-1F class's ratios are timeline divergence near its floors: T's CONNECT carries bit 6, so its first frame differs from D's (corrected 2026-12-12; first blamed on the harness), not the price. Step 2 flown 2026-12-11 evening (`RF-bench`, [record](../bench_results/a13_bench_2026-12-11.md)): L3 holds on all four pairs (strong 1.001x / 0.986x, deep 2.0x / 1.10x on frames decoded by the cap, every session bit-exact or capped alike, rung 15 never flown); L1 holds on the FTX-1F (16 of 16 blocks 2620-2640 Hz at -26 dB, rung 15 at its own drive 2630 / 2640 Hz at 5 / 10 W), no verdict on the IC-7300 (out of the AirSpy's reach, margin 30.9 dB); the IC-7300's power meter cannot carry d (0.238 W steps, non-monotonic), and a clamped negative ratio granted bit 6 once: fixed on the branch (`ad72221d`, d unknown where the meter contradicts the drive). Step 2's merge is the owner's, after the IC-7300's L1 and L4's console check. Before: Step 1 built 2026-12-11 behind a switch, off (§3 item 2), its merge after L2 and the bench; Step 0 done 2026-12-11: L0 fixed and on `main` (`a2f27e5e`; the station's drive records its source and the safe peak never counts as calibrated, blast radius 2633 passed), and the drive-setup prior art written (`prior_art_phy.md` §17: every incumbent read sets the drive once against the ALC, none ramps at runtime, none withholds a mode; SCS sets FSK and PSK output separately, the precedent for a per-rung drive). Limp mode's withholding is therefore a deviation: rung 15's evidence is the compressed-drive failure of 64-QAM (§2), rung 0's is not yet measured. Step 1 next. Before: GO, all of it before the alpha's tag (owner 2026-12-11, through questions); limp mode withholds rung 15 and the coherent top (rungs 0 and 15); L0's defect being fixed. Before: proposed 2026-12-11. The falsifiers in §5 are registered before any
build or run. The owner's direction (2026-12-11): a calibrated station with the top rung enabled is the default and
the setup the app guides every operator to. A station without a calibration is "limp mode".

## 1. Where it stands today

* **The command line calibrates by default.** `--calibrate-drive` has been on since 2026-10-22 (owner A1). It keys a
  CW ID and a short ramp, reads the rig's ALC over CAT and picks the drive by rule R3: the natural drive where the
  ALC rises gradually (the IC-7300), capped where a limiter switches in (the FTX-1F).
* **The console calibrates once per band, on demand.** The operator presses Calibrate, and the station keeps a
  drive table (`drive.json`). A band with no entry keys at `DRIVE_SAFE_PEAK` = 0.066, which is today's cold start.
* **The top rung is opt-in.** Rung 15 (64-QAM, 6750 bps from +23.7 dB@4k) flies only with `--top-rung`, and the
  console labels it "experimental". It was made opt-in on 2026-10-21 (B2) because `--top-rung` keys *every*
  coherent rung at the linear drive (SP-4). On the IC-7300 that cost about 17–20 dB of drive on rungs 0–13; the
  power cost was never measured ([record](../bench_results/p_emit_ic7300_2026-10-18.md)). A per-rung drive, so
  that rung 15 alone takes the linear cap, was granted a PRD on 2026-11-15 and is not written; this PRD is it.
* **A latent defect, unrelated to the gate.** `_flies_top_rung` counts any drive as calibrated, including the cold
  start's `DRIVE_SAFE_PEAK`. A console station with "Allow the fastest mode" ticked, on a band with no stored
  calibration, advertises CONNECT bit 6 (`CAP_CALIBRATED_DRIVE`) and keys 64-QAM at the safe peak. The bit then
  claims a calibration that never ran. This is a defect against B2's own intent, fixed apart from this gate.
* **Rung 15 has never been selected through the bench rigs on its merits.** Their receive chains cap the link near
  +22 dB@4k, below its +23.7 dB floor ([record](../bench_results/rig_receive_ceiling_2026-10-18.md)). It flew
  20 kB bit-exact only when pinned (`RF-bench`, [record](../bench_results/bench_2026-10-20_sp4_addressing.md)).
  The top rung's value on air is unproven.

## 2. Research

* **The prior-art files do not cover drive setup.** Writing that section of `prior_art_phy.md` is this PRD's first
  step. It asks what VARA, ARDOP, PACTOR (SCS) and Mercury ask of an operator before their fastest modes: a tune or
  calibration step, a drive or ALC rule, whether a fast mode is withheld without it, and what an uncalibrated
  station is called. A hypothesis, unchecked: each asks the operator to set the drive once in setup, and none keys
  a runtime ramp.
* **This repo already knows:**
  * 64-QAM fails on every lead at a compressed drive even where the bandwidth is legal
    ([record](../bench_results/lead_memory_2026-10-19.md)), so rung 15 needs the linear drive.
  * The other coherent rungs are clean at R3's drive on both rigs (G2, met at the default).
  * The ramp's readings already contain both picks: R1 (linear) and R3 (natural or capped) come from one ramp
    (`_coherent_drive`).

## 3. The solution

1. **A per-rung drive.** One ramp, two stored drives per band: R3's for rungs 0–13 and R1's (linear) for rung 15.
   Each key-down takes its rung's drive. The IC-7300's coherent rungs keep their natural drive, and rung 15 alone
   pays the cap.
2. **The selector learns the drop.** The station knows rung 15's drive sits *d* dB below R3's (about 17–20 dB on the
   IC-7300, near 0 on the FTX-1F, whose R3 is already capped). It prices rung 15 at the reported SNR minus *d*, so it
   never selects a rung its own drive cannot carry. This is the open design question; §5's L2 tests it.
   *Added 2026-12-11, Step 1's scoping:* the 17–20 dB is a drop in audio drive, not in radiated power. R3's natural
   drive sits in the ALC's compression, so the power R1 gives up may be far smaller. *d* must therefore be the
   measured output-power drop: the ramp reads the rig's `RFPOWER_METER` beside its ALC at every step (the rig layer
   already reads it) and stores *d* per band. If *d* is near 17 dB on the IC-7300, rung 15 would need about
   +41 dB@4k at R3's drive and would never be priced in; near 0 on the FTX-1F it costs nothing. The price then
   reduces to a rule (advertise bit 6 only where *d* is small), which L2 tests. Measuring *d* needs the bench.
   *Built 2026-12-11 (Step 1, `build/a13-per-rung-drive`, behind `FRACTOR_PER_RUNG_DRIVE=1`, off), the rule
   registered before any run:* the ramp reads `RFPOWER_METER_WATTS` at each step; on a gradual-ALC rig it keys the
   family's natural drive once more and reads it; *d* = 10·log10(Po natural / Po at R1's pick), 0 on a capped rig.
   Each band stores rung 15's drive (R1's pick) and *d*. Rung 15 keys its own drive; the family keeps R3's. Bit 6 is
   sent only where *d* ≤ 1.0 dB (`TOP_RUNG_MAX_DROP_DB`, rung 15's own step-up margin), so the receiver, which
   prices on the SNR it measured at the family's drive, is wrong by no more than that margin. A missing reading
   leaves *d* unknown and rung 15 off. `--tx-peak` (one drive for every rung) still qualifies.
3. **The top rung on by default in a calibrated station.** "Calibrated" means one of:
   * a stored calibration for this band;
   * a ramp this session;
   * an operator's `--tx-peak` (the operator's own drive).

   `--top-rung` becomes `--no-top-rung`, an opt-out. The console drops "experimental" from "Allow the fastest mode"
   and ticks it by default.
4. **Limp mode** is a station on a band with no calibration. It keys `DRIVE_SAFE_PEAK`, flies no rung 15 and sends
   no bit 6, as today's cold start does. The difference is that it is named everywhere:
   * the console shows "Limp mode — not calibrated on this band" with the Calibrate button beside it;
   * the station prints and logs one `limp_mode` line at bring-up;
   * the setup flow ends on Calibrate, so a new operator meets limp mode only by skipping it.

   Whether limp mode withholds more than rung 15 is the owner's (§6).
   *Decided 2026-12-11 (owner):* limp mode withholds rungs 0 and 15. The receiver commands the rung, so the peer
   must learn it: CONNECT bit 3 (reserved since v4 for robust control, never set) becomes *calibrated* (a stored
   calibration for this band, a ramp this session, or `--tx-peak`). A direction whose transmitter lacks it maps no
   rung 0, as a direction without bit 6 maps no rung 15. Bit 6 keeps its meaning (rung 15 at a drive within 1 dB),
   so a calibrated IC-7300 sends bit 3 without bit 6. No installed base, so the wire revision stays 0; PROTOCOL.md,
   the vectors and both ends' maps change in Step 2, and the bench re-flies.

Cost: no wire change, since bit 6 already exists. Rung 15's drive and its price change. Each band's drive-table entry
gains a second drive. A table written before the change has no R1 drive, so those bands fly without rung 15 until
re-calibrated, and the console says so. Foreclosed: a station that offers 64-QAM without having measured its own ALC.

## 4. Steps

* **Step 0:** the prior-art section (§2) and the latent defect's fix with its test (a defect, not gated).
* **Step 1:** the per-rung drive and its price (§3 items 1–2) behind a switch, off. Measure it in `sim`, the drive
  model in stack-sim (`research/drive-model`, unmerged), and through the PA.
* **Step 2:** the default and limp mode (§3 items 3–4), after Step 1's falsifiers hold.

## 5. Falsifiers, registered before any run

* **L0 (the defect):** a station with the top rung on and no stored calibration for its band advertises no bit 6
  and keys no rung 15 (`sim`). It fails on `main` today.
* **L1 (legal, G2):** rung 15 at its per-rung drive and rungs 0–13 at R3's are each ≤ 2800 Hz at −26 dB through the
  PA, on both rigs at 5 and 10 W, the FTX-1F at its calibrated cap (`RF-bench`, the US limit, the jurisdiction
  named).
* **L2 (the price):** in the drive-model stack-sim, a calibrated IC-7300-class sender with the top rung on delivers
  at least 0.97× today's default on every lockstep phase C cell. On cells at +25 dB@4k and above it selects rung 15
  only where its priced SNR (reported minus *d*) clears rung 15's floor. The 0.97 is the owner's to set.
* **L2 as run (registered 2026-12-11 before it starts):** lockstep `stack-sim --drive keyed` on the bench-b, tree
  `build/a13-per-rung-drive`. In keyed mode the Dummy rig has no ALC meter and the stations skip the ramp, so each rig
  class comes from a stored drive table for the stations' 20 m dial (the console's own path):
  * FTX-1F class: the family capped at 0.066; arm T adds rung 15 at 0.066 with *d* = 0.
  * IC-7300 class: the family at its natural drive; arm T adds rung 15 at 0.03 with *d* = 17 dB, so it sends no bit 6
    and should decide as D does.

  Arms D (today's default) and T (`--top-rung` with `FRACTOR_PER_RUNG_DRIVE=1`) per class. Cells: phase C's eleven at
  3000 B, and WGN 25, WGN 30 and MPG 30 (dB@3k) at 60 kB, seeds 1–3, 168 runs. The 0.97 bar is read per cell,
  seeds summed, T over D in each class. On the cells at +25 dB@3k and above, each rung-15 key-down is read against
  the SNR the receiver reported when it commanded it (rung 15's floor +23.7 dB@4k).

  *Amended 2026-12-11 after the smoke (one run an arm at WGN 30, all bit-exact), before the campaign:* T decided as
  D in both classes and no rung 15 was keyed. In the IC-7300 class that is the rule (*d* = 17 dB, no bit 6). In the
  FTX-1F class the medium is linear and has no ALC, so it charges the 0.066 cap its whole audio drop: the receivers
  reported 14.5 and 17.0 dB at WGN 30 (the IC-7300 class keys about 13 dB more), and rung 15 at 0.066 arrives about
  17.6 dB below the label (its peak 0.40 and power 0.0144 against the anchor's 0.0221). On the rigs the cap costs
  far less radiated power (§3 item 2), so this class is a weak station, not the FTX-1F's power. The T-over-D
  ratios stay valid, but rung 15 can be priced in only at labels above about +42 dB@3k. Added, FTX-1F class only:
  WGN 40, 45 and 50 dB@3k at 60 kB, seeds 1–3, 18 runs (186 in all). There rung 15 arrives at about +21, +26 and
  +31 dB@4k. The selector prices it on rung 12's report, which reads about 1 dB above rung 15's own arrival at the
  same peak. On these cells the second clause fires if T keys rung 15 at WGN 40, or keys it at a report below
  +23.7 dB@4k. The first clause fires if T falls under 0.97× D on any of the three.
* **L3 (on the rigs):** with the new default on both bench rigs, sessions both ways deliver bit-exact at the
  strong and the deep level, and goodput is at least 0.97× today's default on the same path (`RF-bench`). The
  rigs' receive ceiling means rung 15 should not fly here; if it does, the price is wrong.
* **L5, a read registered 2026-12-12 02:40 before it runs (no bar; owner asleep):** what Step 2's default changes on
  normalised-drive `stack-sim`, where every station keys a manual `--tx-peak` (calibrated by §3 item 3, so not limp)
  and now advertises bit 6 by default. `lockstep_diff.py` `main` `6e9e0d92` against the merge candidate `0b5ceeee`,
  on the Mac mini: phase C's 11 cells plus WGN 30, seeds 1–3 (72 runs). Reported: the cells that differ, the first
  differing decision in each, and the seed-summed goodput ratio. Any run not valid or not bit-exact, or any cell
  under 0.97×, goes to the owner as a finding before the merge.
  L5b, added 2026-12-12 02:58 before it runs (L5 found no run decision-identical, from bit 6 alone): the same grid
  with `--top-rung` passed to every station of both arms, so bit 6 is equal. Read: which runs are decision-identical;
  any that are not name a change of Step 2's beyond the default, a finding for the owner.
  L5c, added 2026-12-12 03:18 before it runs (L5b found 1 of 36 identical; both arms' CONNECTs differ in content at
  equal length, consistent with bit 3, which every A13 station sets and `main` never reads): the same grid and flag,
  arm A `main` with bit 3 forced on (one line, an instrument commit never merged). Holds if at least 33 of 36 runs are
  decision-identical; each run that is not is traced, and an untraced one names a Step 2 decision change.
* **L4 (limp mode is named):** a band with no calibration logs `limp_mode`, the console shows it, and the station
  keys no rung 15 (`sim`, and one console check on the bench).

## 6. Owner decisions asked for

1. **GO on Steps 0–1** (Step 0 ungated in part; Step 1 behind a switch, off). Recommended.
2. **Does limp mode withhold more than rung 15?** Today's cold start already keys at the safe peak. Recommended:
   rung 15 only, and the name, so a limp station still delivers.
3. **Before or after the alpha's tag.** Step 2 changes a default and the console's first-run path, which the alpha's
   testers would meet. Recommended: the limp-mode naming and the setup flow's Calibrate step (§3 item 4, no rung or
   drive change) in the alpha; the per-rung drive and the top-rung default (items 1–3) after L1–L3 hold on the bench.
