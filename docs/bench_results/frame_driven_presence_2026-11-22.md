# The frame-driven receiver's coherent presence: falsifier 7 fired, was traced, and holds (2026-11-22)

Dated record; not edited after the fact. Evidence class `passband-sim` (Mac mini, M2 Pro). PRD
[`prd_frame_driven_receiver_2026-11-22.md`](../reference/prd_frame_driven_receiver_2026-11-22.md) §5 item 7, written
before the build. Instrument `scripts/run_fd_presence.py` (built for this, on `rx/frame-driven-step4`).

## The falsifier as written

Coherent presence: rung 3, T/2, `good` and `moderate`, −2…+12 dB@4k, 256 blocks a cell. Wrong if the engine
(expected-span decodes and detections together) misses more than 1% of the frames the ungated receiver decodes in any
cell at or above the floor, fires more than once an hour on 40 h of AWGN, or fires on the s244/s248/s250 idle
recordings anywhere but their CONNECT.

The instrument puts each block of the R-anchor leg-2 audio (`run_surface_through_chain.chain_audio`) behind 3 s of the
same AWGN (the detector's noise reference primed as a stream primes it), runs the deployable's idle window over it, and
counts the frame caught when a confirmed start lies within 0.1 s of the true one. An idle window has no expected span,
so detection is the engine's whole reach here. The floor is read from the ungated decode itself: FER ≤ 0.10 is reached
at +2 dB@4k on both channels (ungated 232/256 `good`, 234/256 `moderate`); −2 and 0 dB are below it.

## Run 1 (`4f8aa30`): fired

| | −2 | 0 | +2 | +4 | +6 | +8 | +10 | +12 dB@4k |
|---|---|---|---|---|---|---|---|---|
| `good`, decodable missed | 1.7% | 0.0% | 0.4% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| `moderate`, decodable missed | 11.0% | 3.8% | **3.0%** | **1.2%** | 0.8% | 0.0% | 0.8% | 0.0% |

Fired on `moderate` +2 and +4 dB@4k (above the floor). The noise leg held: 0 confirmed starts on 40.0 h of AWGN. No
off-frame fires in any cell. The bench clause fires as written: the peer's drive-calibration ramp keys real rung-3
bursts, which the detector confirms (5–9 confirmations a window, s241–s251); whether a real frame counts is the
owner's.

## Where the misses were lost

On `moderate` −2 and 0 dB@4k, every decodable frame the engine missed (25 of 25) had fired the Schmidl-Cox trigger;
the PN confirmation rejected it at rho 0.27–0.45, where caught frames read 0.62–0.68 (median) and noise about 0.24
(`fd/f7_why.py`). So the preamble alone was the weak decision, not the trigger.

A second defect surfaced on the way (`pn_rungs.py`): rungs 0, 1, 11 and 15 open with a 60-symbol PN preamble, the
anchor's 120-symbol one's first half. Against the full template a clean frame of theirs reads 0.46–0.54, under the bar
at any noise; on rung 11 under `moderate` at +4 dB@4k the full template confirmed 30 of 118 decodable frames.

## The remedy (PRD §3.6 item 1, built because falsifier 7 fired, as §3.7 provides)

- **The grey zone** (`KNOWN_GRAY_RHO` 0.25 ≤ rho < 0.45): the trigger schedules a check at the anchor frame's end
  (holding nothing, buying no decode) that scores the frame's known symbols, preamble and pilot runs, normalized
  within each run and averaged across runs, after an acquisition with the frame's layout (the decoder's timing rule).
  It confirms at `KNOWN_CONFIRM` 0.40. Calibrated before use: 4 h of AWGN (11 453 grey checks) peaked at 0.282 (p99.9
  0.275); every decodable grey-zone frame on `moderate` −2 and +2 dB@4k scored ≥ 0.52 (37 frames). A first build ran
  the check at the trigger, when only the preamble was in, and read 0 everywhere; the check moved to the frame's end.
- **The half preamble:** the confirmation also scores the PN's first 60 symbols at `PN_SHORT_RHO` 0.60, mapped onto
  the full template's scale. 1 h of AWGN (9 295 triggers): the half template peaked at 0.518 (the full at 0.362, its
  bar 0.45). Rung 11: 113 of 118 decodable frames confirmed on `moderate` +4 dB@4k (30 before), 128 of 128 on AWGN
  +2 dB@4k (59).

## Run 2 (`780cd4c`, the instrument counting both confirmation paths): holds

A first run on `780cd4c` read identically to run 1: the instrument counted only `_pn_confirm`'s confirmations and was
blind to the scheduled check. Fixed (`e70a0d0`), re-run:

| | −2 | 0 | +2 | +4 | +6 | +8 | +10 | +12 dB@4k |
|---|---|---|---|---|---|---|---|---|
| `good`, decodable missed | 1.2% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| `moderate`, decodable missed | 0.6% | 1.4% | **0.4%** | **0.0%** | 0.0% | 0.0% | 0.0% | 0.0% |

- **Presence holds:** at or above the floor the worst cell misses 0.4% (bar 1%). Below the floor two cells are over 1%
  (`good` −2 1.2%, `moderate` 0 1.4%), outside the falsifier's scope, reported.
- **Noise holds:** 0 confirmed starts on 40.0 h of AWGN, both paths counted (bar 1 an hour).
- **The bench windows:** all eleven idle CONNECTs heard at the same instants as before; two windows confirm one more
  ramp burst (real frames). The bench clause stands as before, the owner's.

## Cost

Grey-zone checks run about 0.8 a second on AWGN (11 453 in 4 h), one acquisition over the anchor frame's span each.
The bench idle windows on the Mac mini cost 6.5–11.7 s of CPU a window with both checks on, measured while the
presence leg's workers loaded the machine; a quiet-machine figure is owed before it is quoted against the 3.1–6.0 s
of the step-4 build on the laptop.
