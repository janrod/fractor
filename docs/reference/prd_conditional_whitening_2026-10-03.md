# PRD — conditional QRM whitening (2026-10-03)

**Status: Research → Solution → Review done, with the falsifiers run. The design as first written
was falsified and is replaced below by a CRC-gated whitening fallback. Owner gate OPEN; no
production code.** Prompted by `prd_late_reply_2026-10-02.md` ("Defaults"): `--whiten` cannot be
a default.

## Problem, measured

* **With a co-channel carrier, whitening is necessary** (`RF-bench`, 2026-10-02/03). A CW carrier
  at 1500 Hz takes the shipped receiver from 4–8/8 frames per burst to 0/8. `--whiten` restores
  6–8/8, and with the scheduled burst end the session then delivers (3/3 runs at a ~0…+3 dB leg).
* **Without one, whitening is harmful on rung 0** (`passband-sim`, `results/whiten_chain_2026-10-02`).
  Rung 0 is significantly worse in 8/8 fading cells from +10 dB up (McNemar p 0.008 … 3×10⁻¹¹).
  Rungs 4 and 8 show no difference.

## Research

* **This repo:**
  * `whiten_qrm` (`modem/otalink.py`) and `--excise` exist, both opt-in.
  * `qrm_whiten/README.md` found no fading regression, but on the retired `TurboLink` BPSK
    geometry.
  * `StreamingReceiver._narrowband_line` (late-reply v4) is a single-window line detector.
  * `tap_lead_fallback` (`arq/phy.py`) and the rung-20 timing retry
    (`robust_payload_timing_2026-10-01.md`) are the in-repo precedent for a receiver-only
    second decode gated on the first one failing.
* **Incumbents:** MIL-STD-188-110 receivers commonly excise or notch a detected interferer.
  Mercury has a busy detector and no excision (`prior_art_arq.md`).
* **Baseline copied:** excise on detection. **Improvement:** the excision is a second decode
  attempt, not a replacement for the first, so it cannot cost a decode.

## The first design and its falsifiers (written before the runs)

**Design v1:** whiten when a persistent in-band line is present (the same line in consecutive 1 s
windows), never on a robust rung.

* **F1 — no false engagements.** On clean coherent audio the conditional arm must equal the
  shipped receiver (C).
* **F2 — engages on a real carrier.** With a carrier present, the conditional arm must match W.
* **F3 — own-signal immunity.** Fractor's own FSK tones must not trip it.

Harness: `scripts/run_conditional_whiten_probe.py --detector`, station-chain audio from
`run_surface_through_chain.chain_audio`, 1 s Hann periodograms over 300–2700 Hz, peak/median
≥ 20 dB. Data in `results/conditional_whiten_2026-10-03/`.

| check | rule | result |
|---|---|---|
| F1, rungs 0/4/8 × awgn/good/moderate × +10/+18/+26 dB, 24 windows each | single window (today's `_narrowband_line`) | fires on **1–13 of 24** (4–54%) |
| F1, same | two consecutive windows, same bin ±2 Hz | **0 of 648** |
| F2, CW at SIR −6…+12 dB | both rules | **all fire**, peak 42–60 dB |
| F3, rungs 16–21 at +20 dB, awgn/moderate | both rules | **all fire** (peak 48–55 dB) |

**F3 fired, so v1 is falsified.** The robust rungs hold one tone for long stretches, so no
persistence rule short enough to be useful separates them from a carrier. Measured on a clean
burst, the longest run of 1 s windows with the same line is:

| rung | longest same-line run |
|---|---|
| 16 | 6 s |
| 17 | 15 s |
| 18 | 4 s |
| 19, 20, 21 | 2 s |

The lines sit at the preamble's 300/420 Hz and the payload tones.

## What the measurements say instead

**1. A discriminator that works: the reply gap.** A peer cannot key until a turnaround after our
own transmission ends; the measured turnaround is ≥ 0.30 s (IC-7300). So a line in the first
0.3 s of a reply window cannot be Fractor's. Checked against every recorded window from the
2026-10-02/03 bench campaign (`RF-bench`, `run_conditional_whiten_probe.py --gap ~/fractor-bench-data/bench_robustness_2026-10-0[23]`, output in `gap_rule_bench.txt`):

| windows | gap peak/median at 0.3 s |
|---|---|
| clean, 92 (plus 11 pulse- and noise-QRM windows, max 13.2 dB) | **8.5–14.9 dB** — the ceiling is an IC-7300 artefact line near 1470–1537 Hz |
| CW on, IC-7300 receiver | **32–38 dB** |
| CW on, FTX-1F receiver | 15–24 dB (the carrier is weaker there) |

The IC-7300 is where the carrier hurts, and there a 20 dB threshold separates the two classes by
more than 17 dB.

**2. "Whiten when detected" is still wrong on rung 0** (`passband-sim`, `run_conditional_whiten_probe.py --sir`, chain
audio plus CW at 1500 Hz, 48 paired blocks per cell). C = shipped receiver, W = always whiten,
∪ = decodes by either, which is what a CRC-gated fallback delivers.

| rung · channel · SNR | carrier | C | W | ∪ | W vs C, McNemar p |
|---|---|---|---|---|---|
| 0 · moderate · +26 | none | 48 | **27** | 48 | 9.5e-07 |
| 0 · moderate · +26 | SIR +18 | 30 | 22 | 31 | 0.021 |
| 0 · moderate · +26 | SIR +12 | 12 | 20 | 22 | 0.039 |
| 0 · moderate · +26 | SIR 0 | **0** | 12 | 12 | 4.9e-04 |
| 0 · good · +26 | SIR +12 | 11 | 32 | 33 | 5.7e-06 |
| 4 · moderate · +26 | SIR +12 | 32 | 48 | 48 | 3.1e-05 |
| 4 · moderate · +26 | SIR 0 | **0** | 47 | 47 | 1.4e-14 |
| 8 · good · +6 | SIR 0 | 19 | 47 | 47 | 7.5e-09 |
| 8 · good · +18 | SIR +6 | 9 | 48 | 48 | 3.6e-12 |

Full table: `cw_sir_arms.jsonl`.

* **A carrier hurts long before it is as strong as the signal.** At SIR +12 dB (carrier 12 dB
  *below* the signal) the shipped receiver drops to 11–12/48 on rung 0 and 26–32/48 on rung 4.
  So any rule that waits for a strong carrier engages too late.
* **On rung 0, whether W or C wins depends on SIR, with the crossover near +12…+18 dB.** No
  single detector threshold picks the right arm there.
* **∪ is never below max(C, W) in any cell.**

## Solution v2 (on paper)

**A CRC-gated whitening fallback on the coherent rungs, armed by the reply-gap line.**

1. **Decode as shipped.** If any frame fails to converge, the line gate is armed and the rung is
   coherent, re-decode the same buffer through a lazily built whitening `OTALink`.
2. **Keep whichever attempt yields CRC-valid frames.** These are the same mechanics as
   `tap_lead_fallback`, one level up in `RungLink.receive_burst`.
3. **Arm the gate from the reply gap:** a line ≥ 20 dB over the median in the first 0.3 s of a
   reply window. While armed, it stays armed for the rest of that window and the next one,
   because a carrier persists across turns. The late-reply v5 receiver (`832628c`) already
   computes this verdict once per window (`gap_line` in `StreamingReceiver`, `GAP_*`
   constants), so the fallback reuses it rather than adding a second detector.

What this costs and forecloses:

* **Decodes:** by construction, none lost against shipped.
* **CPU:** a second decode only on a failed frame while a carrier is detected. Measured at 0 of
  103 clean, pulse-QRM and noise-QRM bench windows.
* **False accepts:** a second attempt doubles exposure to the CRC-16 false-accept rate, only on
  armed failures. This is the same exposure `tap_lead_fallback` already accepts.
* **Wire format:** unchanged. The change is receiver-only, so one end may run it alone.
* **Forecloses nothing:** whitening stays available as `--whiten` (always on).

## Review — falsifiers for v2, written before any implementation

* **V1 (`passband-sim`):** implemented as a `RungLink` arm in `run_surface_through_chain.py`,
  the fallback reproduces the ∪ column above cell for cell (±2 blocks of 48). With no carrier
  and the gate unarmed it is byte-identical to C.
* **V2 (`passband-sim`):** the gap gate never arms on the chain's own audio for any rung 0–21
  at any SNR ≤ +26 dB. Our own transmission must not appear in our reply gap.
* **V3 (`RF-bench`):** on a clean two-station run the gate arms in 0 windows. On a CW run it
  arms on the IC-7300 side, and delivery matches the `--whiten --scheduled-end` arm (20 kB, CRC
  ok).
* **V4 (suite):** the full suite stays green with the fallback default-on. Receive CPU on the
  clean-channel tests rises by under 5%, measured per-test with `--durations`.

## Gate request

**Owner: go/no-go on implementing v2** — receiver-only, behind a flag first, with V1–V4 run
before any default change.

## V1 and V2 measured (2026-10-04, `passband-sim`) — both pass

Harness: `scripts/run_conditional_whiten_probe.py --fallback`, station-chain audio. The fallback
(X) is decoded on the same audio as the shipped receiver (C) and always-whiten (W). The gate is
the 20 dB line test on the first 0.3 s of the window, which the chain's 0.5 s guard keeps
pre-frame. Data: `results/conditional_whiten_2026-10-03/fallback.jsonl`.

* **V1 — the gated fallback delivers exactly the union, everywhere.** Rungs 0/4/8 × good/moderate
  × 2 SNRs × no carrier and SIR +18 … −6 dB, 48 blocks per cell:
  * **Decodes:** 72 cells, X = C ∪ W in every cell (2874 = 2874), never below C. For scale,
    C 1581, W 2796.
  * **No carrier:** the gate armed on **0 of 576** windows, and X equals C in every cell.
  * **With a carrier:** it armed on 2784 of 2880 windows. Every unarmed one already decoded
    as shipped or not at all, so the union is still met.
  * **Second decodes:** 1860, each on a failed, armed window only.
* **V2 — the chain's own audio never arms the gate.** Rungs 0–8 and 16–21, awgn and moderate,
  −10/+6/+26 dB@4k: **0 of 720** windows. That includes the robust rungs whose tones falsified
  design v1, because none of their energy can be in the reply gap.

V3 (bench) and V4 (suite and CPU) need an implementation, which is what the gate is for. **The
design is now measured to dominate both receivers on decodes in simulation.**

## Owner gate — TAKEN 2026-10-04: GO, opt-in

Build the CRC-gated whitening fallback (v2) behind a flag, default off, reusing the late-reply v5
reply-gap detector. Then run V4 (full suite and receive CPU) on the laptop, and V3 (a carrier run
and a clean run) on the bench, in one session with the late-reply v5 R3 run. A default-on
decision returns to the owner after V3. Queued after landing gates 11 and 12 and the C3 fix.

## V3 on the bench (`RF-bench`, 2026-10-04/05) — the gate passes, the session result does not

Built on branch `ws-h/conditional-whiten` (opt-in `--whiten-fallback`, plus a
`--whiten-fallback-trigger none` arm). FTX-1F → IC-7300, 20 kB, `--scheduled-end`, CW from a
HackRF beside the IC-7300 (60–340 s, gain 20).

* **The gate itself passes V3.** On a clean run it armed on **0 of 47** in-session windows. Under
  CW it arms only on the IC-7300 side, where the carrier is strong, and the second decode recovers
  frames (up to 21 kept per run).
* **Series B (2026-10-05, 15 runs, arms interleaved; bench-b controller + FTX-1F station).**
  Data in `/Users/Shared/fractor-bench-data/bench_cwhiten_2026-10-04/B*`.

  | drive | always-whiten | fallback `none` | shipped |
  |---|---|---|---|
  | 0.027 + `--announced-end` | 2/3 (589, 879 s) | 0/3 | 0/3 |
  | 0.038 | 2/2 (545, 586 s) | 2/2 (610, 518 s) | 0/2 |
  | **all** | **4/5** | **2/5** | **0/5** |

  Shipped against always-whiten is Fisher p = 0.048 (two-sided).
* **Why the fallback loses at 0.027: reply latency, not decoding.** Traced on B1: the IC-7300's
  key-down slid from 0.2 s to 3.6 s after the FTX-1F's window opened as second decodes accumulated
  (2, 6, 8 … per window), past the FTX-1F's 3.24 s reply window, so the sender gave up with the frames
  recovered. A second decode only after a failed first one is the wrong order when a carrier is
  present: it doubles the decode time on the reply's critical path.
* **Series A (laptop controller, 2026-10-04 evening)** agrees in direction. The carrier was weaker
  then, so every arm delivered at 0.038 and always-whiten was fastest.

**Next design step, a hypothesis for the owner.** When armed, decode **whitened first** and fall back
to shipped, so a carrier-present window pays one decode, as always-whiten does. Unarmed windows are
unchanged. V1's union property survives, rung 0 included. Falsifier: at 0.027 under CW it must match
always-whiten's delivery (≥ 2/3) without the reply-latency growth.

## Owner gate 2026-10-05: whitened-first — BUILT, opt-in, not yet bench-tested

An armed window now decodes **whitened first** and retries with the shipped front end only when
that yields no CRC-valid frame (`--whiten-fallback-trigger none`, now the default; `any` retries on
any slot without one). Unarmed windows are byte-identical to the shipped receiver. The flag stays
`--whiten-fallback`, default off. Unit-pinned in `arq/tests/test_whiten_fallback.py` (order,
selection and the carrier rescue through the real streaming receiver). **The falsifier above is still
open:** at drive 0.027 under CW it must match always-whiten's 2/3 without the reply-latency growth.
That run is the next bench session, before any default decision.
