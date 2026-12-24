# The split-baud CFO estimate is 11–18× tighter — and it was never costing decodes

**Evidence class:** `passband-sim` (generated audio, `channel_sim` Watterson
`ccir_moderate`, **own acquisition — never genie**, deployed robust `fs = 4000`).
**Date:** 2026-09-22. **Harness:** `scripts/run_splitbaud_fine_cfo.py`
(tests: `scripts/tests/test_run_splitbaud_fine_cfo.py`); raw rows in
`results/splitbaud_fine_cfo_*.json` (gitignored, as this repo does for results).
**Class:** defect fix, receiver-only. The transmitted burst is byte-for-byte unchanged.
**Scale:** 33 664 trials, 128 seeds a point (64 on the artefact control), paired across
arms. Every rung is measured **at its own declared floor**, where a CFO error has the
least margin to hide in: 16 and 19 at −11.0 dB@4k, 17 at −17.0, 18 at −20.0.
**Geometry:** rung 19 is the shipped `payload_m=32` rung (`df163f6`), read back from
`ROBUST_CRAWL_RUNGS`, not the retired `payload_m=8` one.

## Verdict, first line

Two findings, and they point opposite ways.

1. **The estimator defect is real and is now fixed.** `FSKAcquirer`'s coarse metric
   integrates *one preamble symbol*, so its frequency resolution is that symbol's
   ~24 Hz matched-filter lobe while its grid step was 2.5 Hz — an estimate an order of
   magnitude less accurate than its grid implied. Measured: **median |CFO error|
   0.59–0.91 Hz, p90 1.40–2.42 Hz, worst case 54.9 Hz** across rungs 16/17/18/19 at
   every dial offset. With the coherence-bounded coherent stage: **0.045–0.060 Hz
   median, 0.13–0.17 Hz p90** — **11× tighter at rung 19 and 18× at rung 18** — at
   **≤1.05× receive CPU**, with
   detection and timing bit-identical and the preamble untouched.

2. **It was not costing decodes, and the table that said it was is a harness
   artefact.** Reproduced and isolated below with a paired control: applying the offset
   by multiplying the *real* audio by a cosine puts an **equal-power image at −f**, and
   that — not the estimator — is what collapses rung 19 from 58/64 to 27/64 at 1 Hz.
   Against a single-sideband offset the same rung decodes **58/58/57/59 at 0/1/3/7 Hz**
   with the fix off. This independently confirms the coordinator's overnight finding
   and the same class of defect found in `to_receiver_iq` (`7d8dc81`).

So the flight is not at risk from CFO at shipped parameters, and this fix stands on
estimator accuracy rather than on rescuing decodes.

## Finding 2, with its control

`ccir_moderate`, own acquisition, each rung at its declared floor, 64 seeds a point,
paired — the same seed is the same message and the same fade in every cell. `ssb` is
the offset applied through the analytic signal (a real dial offset); `dsb` is the
cosine multiply.

| rung | arm | offset applied by | 0 Hz | 1 Hz | 3 Hz | 7 Hz |
|---|---|---|---|---|---|---|
| 19 | pre-fix | **dsb** (image at −f) | 58/64 | **27/64** | **26/64** | **14/64** |
| 19 | pre-fix | ssb | 58/64 | 58/64 | 57/64 | 59/64 |
| 19 | fine | dsb | 58/64 | 25/64 | 25/64 | 8/64 |
| 19 | fine | ssb | 58/64 | 58/64 | 58/64 | 58/64 |
| 16 | pre-fix | dsb | 62/64 | 60/64 | 59/64 | 59/64 |
| 16 | pre-fix | ssb | 62/64 | 63/64 | 63/64 | 62/64 |

And the estimate itself, median, pre-fix arm:

| offset applied by | +0 | +1 | +3 | +7 |
|---|---|---|---|---|
| **dsb** | +0.50 | **+0.53** | **+0.61** | **+0.32** |
| ssb | +0.50 | +1.49 | +3.49 | +7.50 |

The `dsb` row is the withdrawn diagnosis, reproduced: an estimate pinned near +0.5 Hz
whatever is applied, and a rung-19 collapse at 1 Hz. It is arithmetic, not a receiver
property — a cosine multiply leaves the spectrum symmetric about the original, so there
is no offset for any estimator to find, and the −f image is a 0 dB co-channel
interferer. **A dial offset translates a spectrum; it does not mirror it.**

Two details worth keeping. Rung 19 collapses under `dsb` and rung 16 barely moves,
because rung 19's payload is a 32-tone comb on a 34.19 Hz grid and the image lands
inside it, while rung 16's binary 120 Hz comb mostly tolerates it — which is why the
original table showed rung 19 as the worse rung. And the fine stage does **not** rescue
the `dsb` arm (25/64): it locks onto one of the two equal images and the other half of
the power is still in the wrong place. A better estimator cannot repair a corrupted
channel, and it should not be able to.

This table is a **leg of the harness**, not a footnote: `--leg artefact` runs both ways
of applying an offset through the same `_trial`, the control arm encoded as a negative
seed so it shares the message, the fade and the receiver with its twin. Two tests pin
the mechanism against the spectrum rather than against the receiver —
`test_the_dial_offset_is_single_sideband_and_has_no_image` (image ≥ 40 dB down) and
`test_the_control_offset_really_does_leave_an_equal_power_image` (the two sidebands
within 1 dB).

## Finding 1: what the estimator does, before and after

128 seeds a point. Ranges are across the swept dial offsets (0, ±1, ±3, ±7, ±15, ±30;
see below for why ±60 is excluded from the range).

| rung | SNR@4k | arm | median &#124;err&#124; | p90 | worst case |
|---|---|---|---|---|---|
| 16 | −11 | pre-fix | 0.716–0.742 Hz | 1.397–1.464 | 2.51 Hz |
| 16 | −11 | **fine, 0.75 s** | **0.058–0.060 Hz** | 0.134–0.136 | 0.25 Hz |
| 17 | −17 | pre-fix | 0.769–0.857 Hz | 1.774–1.903 | 5.45 Hz |
| 17 | −17 | **fine, 0.75 s** | **0.053–0.060 Hz** | 0.153–0.155 | 9.40 Hz |
| 18 | −20 | pre-fix | 0.854–0.907 Hz | 2.158–2.415 | **54.9 Hz** |
| 18 | −20 | **fine, 0.75 s** | **0.045–0.049 Hz** | 0.163–0.169 | 9.44 Hz |
| 19 | −11 | pre-fix | 0.591–0.613 Hz | 1.447–1.528 | 2.52 Hz |
| 19 | −11 | **fine, 0.75 s** | **0.056–0.057 Hz** | 0.132–0.142 | 0.20 Hz |

The **pre-fix estimator does track** an offset — the error is a standing bias, not a
failure to follow, once the offset is applied as a real one. What moves is the tail:
at rung 18's −20 dB floor, where a fraction of preambles are buried, the pre-fix worst
case is **54.9 Hz — the entire capture range** — against the fine stage's 9.4 Hz.

The ±60 Hz column is degenerate and excluded from the ranges: 60.0 is exactly the last
coarse grid bin *and* exactly a fine-stage DFT bin, so both arms read a median error of
0.000 there for arithmetic reasons rather than accuracy ones. Non-degenerate large
offsets (±45.3, ±57.7 Hz, rungs 16 and 19) behave like the rest of the table: pre-fix
0.588–0.739 Hz median with p90 to 2.300, fine 0.057–0.061 Hz median with p90
0.133–0.137.

## What it is worth in decodes: nothing measurable

128 seeds a point, paired. Bit-exact decodes out of 128, each rung at its floor:

| rung @ SNR@4k | arm | −60 | −30 | −15 | −7 | −3 | −1 | 0 | +1 | +3 | +7 | +15 | +30 | +60 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 16 @ −11 | pre-fix | 126 | 125 | 126 | 126 | 125 | 126 | 125 | 126 | 126 | 125 | 125 | 125 | 126 |
| 16 @ −11 | fine | 126 | 126 | 125 | 126 | 125 | 126 | 125 | 126 | 126 | 125 | 125 | 125 | 126 |
| 17 @ −17 | pre-fix | 119 | 119 | 119 | 118 | 119 | 121 | 120 | 118 | 120 | 119 | 120 | 119 | 118 |
| 17 @ −17 | fine | 119 | 117 | 118 | 119 | 119 | 119 | 119 | 118 | 119 | 119 | 119 | 119 | 118 |
| 18 @ −20 | pre-fix | 121 | 123 | 124 | 121 | 119 | 122 | 121 | 123 | 122 | 121 | 121 | 121 | 120 |
| 18 @ −20 | fine | 121 | 122 | 122 | 122 | 121 | 121 | 121 | 121 | 121 | 121 | 121 | 121 | 120 |
| 19 @ −11 | pre-fix | 115 | 115 | 115 | 116 | 114 | 114 | 116 | 115 | 114 | 116 | 116 | 115 | 117 |
| 19 @ −11 | fine | 115 | 113 | 116 | 116 | 116 | 116 | 116 | 116 | 116 | 116 | 116 | 116 | 117 |

Totals over the 13 offsets, out of 1664 each: rung 16 **1632 fine against 1632
pre-fix** — identical — rung 17 1542 against 1549, rung 18 1575 against 1579, rung 19
1505 against 1498. Every difference is inside the seed-to-seed spread, and they do not
share a sign.

**And no rung loses a decode to the offset itself, in either arm.** Rung 16 sits at
125–126 from −60 to +60 Hz, rung 19 at 113–117: the row is flat in offset, which is the
result that matters for the flight. At ±1, ±3 and ±7 Hz specifically — where the
withdrawn table predicted a collapse — there is no trend at all.

## The bound, swept rather than picked

{0.25, 0.5, 0.75, 1.0, 2.0 s, the whole preamble, off}, all four rungs, 128 seeds a
point, 14 336 trials. One segment is exactly the whole-preamble coherent periodogram,
the control at the long end; `off` is the pre-fix receiver. Median |CFO error| in Hz:

| bound | r16 @ −11 | r19 @ −11 | r17 @ −17 | r18 @ −20 |
|---|---|---|---|---|
| off (pre-fix) | 0.728–0.738 | 0.595–0.599 | 0.769–0.845 | 0.867–0.907 |
| 0.25 s | 0.064 | **0.048–0.049** | 0.072–0.073 | 0.089–0.091 |
| 0.50 s | **0.050–0.051** | **0.048–0.049** | 0.055 | 0.063–0.065 |
| **0.75 s** | 0.058–0.060 | 0.056 | **0.053–0.054** | **0.049** |
| 1.00 s | 0.055–0.058 | 0.056 | 0.054–0.056 | 0.053–0.054 |
| 2.00 s | 0.089–0.092 | 0.110 | 0.080 | 0.095–0.099 |
| whole (8.06 s) | 0.124–0.149 | 0.124–0.149 | 0.114–0.136 | 0.109–0.125 |

**Both ends lose, for different reasons**, which is what makes this a bound rather than
a monotone knob.

* Past ~1 s the coherent premise expires — the known symbols carry the channel's wander
  instead of a carrier offset — and the whole-preamble periodogram runs **2.1–2.7×
  worse than the optimum**. That is the same failure `a49e119` measured in
  `OTALink._refine_cfo`, reproduced on a different waveform.
* Below ~0.5 s a segment holds too little energy, and the cost lands where SNR is
  scarcest: 0.25 s is the **worst non-degenerate bound at rung 18 (−20 dB), 1.9× the
  optimum**, and at rung 17 (−17 dB), while being the joint best at rung 19 (−11 dB).
  The optimum is a different bound at a different SNR, which is exactly why a single
  operating point would have picked wrong.

**0.75 s ships**: the best bound at both deep rungs, where the margin is thinnest, and
within 0.01 Hz of the best at the two shallow ones. It is also the CCIR-moderate
coherence time rounded down — the value `a49e119` arrived at independently on the
coherent family. Nothing here separates 0.5/0.75/1.0 at a level that matters, and
decodes do not move across the whole bound sweep.

## Detection did not regress, and cannot

Detection and timing belong to the coarse stage; the fine stage reads the timing the
coarse stage chose and writes only `cfo_hz`. That is asserted as **exact equality on
the same audio**, not as a count
(`test_fine_cfo_moves_no_timing_and_no_detection_statistic`,
`test_fine_cfo_does_not_move_timing_or_the_detection_metric`). The swept counts agree
to three decimals in both arms at every rung and every offset out to ±60 Hz — detection
1.000 (rungs 16, 19), 0.992–1.000 (rung 17), 0.961–0.977 (rung 18), median timing error
**1 sample** throughout, mean acquisition metric identical to four decimals.

## The ±60 Hz capture range is intact — and so is its edge

The fine stage searches the same ±`cfo_range_hz` as the coarse one. Swept to ±60 Hz on
all four rungs (table above), plus ±45.3 and ±57.7 Hz on rungs 16 and 19 so the claim
does not rest on an offset that lands on a grid point: 125–126/128 (rung 16) and
113–116/128 (rung 19), detection 1.000, in both arms.

Past the range, **both arms fail together**, which is the control that makes the range
claim meaningful: at +90 Hz detection falls to 0.695 (rung 16) / 0.547 (rung 19) and
decodes go to **0/128**; at +120 Hz detection is 0.008 / 0.000 and decodes are 0/128.
The collapse is in **acquisition**, not the payload, and it sits between 58 and 90 Hz —
the ±60 Hz unambiguous range the 120 Hz preamble tone spacing sets. This reproduces the
coordinator's 8/8 → 0/8 control at 128 seeds and locates the edge.

## The preamble is bit-identical

The crawl preamble is the only part of this waveform with `real-HF` evidence (12 frames
bit-exact to 8294 km, 2026-09-21), so a receiver fix that moved it would invalidate
that. Asserted, not claimed:

* `test_fine_cfo_leaves_the_transmitted_burst_bit_identical` — rungs 16/17/18 at both
  `fs`, armed against unarmed, `np.array_equal` on the emitted audio, on the preamble
  tones and on the preamble sample count.
* `test_transmit_bit_identical_to_throwaway`,
  `test_payload_m_default_leaves_shipped_rungs_bit_identical` and the
  `payload_tone_spacing` / `payload_f0` byte-identity tests are untouched and green.
* `test_the_preamble_is_the_same_waveform_on_every_rung_under_test` — all four rungs,
  including the `m=32` rung 19, fly the identical L192 binary preamble, which is what
  lets one preamble-side measurement speak for all of them.
* `FloorOTALink` — rungs 9–15 — does not arm the stage, so the floor family's published
  depths are not silently re-declared
  (`test_fine_cfo_is_opt_in_and_the_floor_rungs_did_not_take_it`).

One existing test changed: `test_receive_matches_throwaway_through_channel` now builds
the productionized link with `fine_cfo_baseline_s=None`. What it pins is the two-baud
handoff the productionization inherited from the throwaway, and the throwaway predates
this stage; the stage's own evidence is the tests above.

## Cost

Receive-side, `time.process_time`, 12 repeats on identical audio, Apple M2 Max at load
~10, two independent runs: rung 16 **1.030× and 1.051×** (46.3 ms → 47.7/48.7 ms on a
14.60 s key-down), rung 19 **0.999× and 0.995×** (97–98 ms, indistinguishable, on a
25.56 s key-down). The stage is 11 zero-padded 16 000-point FFTs; on this platform it is
1–2 ms. Real-time feasibility is a Pi question this box cannot answer (CLAUDE.md).

## Sanity, before any of the above

Four rungs × seven bounds × 32 seeds at +10 dB@4k, offset 0: **896/896 error-free**, on
the shipped geometry. Reported first, as CLAUDE.md requires.

## Five tests were already red on `df163f6`, before any of this

Isolated by reverting `modem/split_baud.py` and `modem/fsk_acquisition.py` to
`df163f6` and re-running: all five fail identically without the fine-CFO stage, so they
belong to the rung-19 append rather than to this change. Four of them are one defect —
a hand-written crawl-rung set that rung 19 fell outside of:

* `scripts/tests/test_run_acceptance_gate.py::test_the_e_section_payload_is_sized_to_the_crawl_family`
  — asserts `crawl == [16, 17, 18]`, now `[19, 16, 17, 18]`.
* `scripts/tests/test_run_station_sim_mirror.py::test_a_crawl_keydown_is_charged_its_true_airtime`
* `radio/tests/test_station_transition.py::test_downshift_off_rung0_converges_bit_exact`
* `radio/tests/test_station_v0_03_doc.py::test_ladder_shape_matches`

These four are left for the rung-19 author: each needs a decision about the ladder, the
acceptance budget or the station doc, not a test edit.

The fifth, `radio/tests/test_live_wiring.py::test_dry_run_at_a_crawl_snr_reports_true_airtime`,
**is fixed here**, because it was failing in the way CLAUDE.md names: it reported
*"no crawl rung was keyed: [8, 19]"* — about a crawl rung it did not know existed. It
now reads `ROBUST_CRAWL_RUNGS` back instead of restating `(16, 17, 18)`, so it cannot go
stale on the next append. A guard is only as good as what it is pointed at.

## What is not claimed

* **No decode gain**, at any point measured. The fix buys estimator accuracy and a much
  shorter tail; whether anything downstream needs 0.05 Hz rather than 0.7 Hz is not
  shown here. Shipping it is a defect fix, not a performance claim.
* **One channel.** Everything above is `ccir_moderate`. No AWGN column, no faster
  Doppler, no real capture.
* **One offset model** — a constant dial offset over the burst. Sample-clock drift,
  which the split-baud receiver has no per-frame re-anchor for, is a different defect
  and is untouched (`midladder_split_acq_2026-09-22.md`).
* **Nothing on air.** `passband-sim` throughout.
