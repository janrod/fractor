# Open work streams — a sweep for anything abandoned

Made 2026-09-21 while scoping the alpha. Every plan, PRD, gate and owed
measurement in the repo, with an honest state. The point is that nothing should
be *abandoned* — deferred with a reason is fine, forgotten is not.

Sources are the documents themselves; where a state is asserted here it was read
out of the file, not remembered.

## A. Field campaigns — plans written, stages never run

| stage | doc | state |
|---|---|---|
| Stage 1 — TX-500 → dummy load → SDR | `field_campaign_v03.md` §Stage 1 | **done 2026-08-28, GO** |
| **Stage 2 — 300 m IC-7300 ↔ TX-500 power sweep** | §Stage 2 | **never run.** Fully specified: calibration, 4 W key-up, run list, per-run artefacts, gates |
| **Stage 3 — 400 m hardening series ("the road to alpha")** | §Stage 3 | **never run** |
| Stage 4a — ionosphere via the KiwiSDR fan-out | §Stage 4a | **done 2026-09-21** ([decode write-up](../bench_results/first_ionospheric_decode_2026-09-21.md)) |
| R1–R3 — solo conducted (dummy load, attenuators, injected channel) | `field_testing.md` | **never run.** R2/R3 need an attenuator kit |
| R5 — NVIS over the air with a partner | `field_testing.md` | **never run.** The actual Monkey #2; needs a second operator |
| Kiwi campaign Sessions A/B/C | `kiwi_campaign_plan_2026-09-22.md` | written 2026-09-21; A revised to 20 m coherent after the antenna was named |
| **6 m two-station field day (IC-7300 ↔ FTX-1F)** | *no document* | **requested 2026-09-21, unplanned.** See §G |

Stage 2 and Stage 3 are the largest genuinely-unexecuted plans in the repo. They
were superseded in practice by the bench and KiwiSDR work, but nothing retired
them, and Stage 3 calls itself "the road to alpha".

## B. Owner decisions awaiting an answer

From `par_scorecard.md` §"Needs an owner amendment / decision":

1. **Ratify the amended −17/−20 crawl target as met.** WS4.5 confirmed
   −17 establish / −20 hold at ≥100 seeds (option A shipped). What is owed is the
   owner's ratification of the amended target, not more measurement.
1b. **The QRM frame-excision port** — a *new* gated proposal. The measurement is
   done (`qrm_ws5.md`: the coherent stack breaks at 0 dB SIR); the build decision
   is open. Needs a clean-channel no-regression leg first.
2. **The anchor ≤3 s cadence target.** The anchor is 4.46 s and cannot reach 3 s
   without WS4's cheap control reply. Accept as fast-rung-only, or hold PENDING.
3. **The delivered-goodput par claim.** Accept 2.18× as a *vs-our-own-legacy*
   number rather than a par number.

Elsewhere:

4. **Three WS4.5 flags** still open (STATUS.md): 95 s deep CONNECT; min→max
   Doppler operand; the station-side `engage_robust` trigger.
5. **The ladder's own `n_taps` default** remains ungated (the station flies 12 by
   its 2026-09-13 gate; `DEFAULT_LADDER` still ships 6).
6. **`prd_channel_sounding.md` §9.3** (which bands) — answered in practice by the
   waveform fitting every HF segment, but never formally closed.
7. **NEW (2026-09-21): the occupied-bandwidth margin.** 2798 Hz fits the FCC's
   2800 Hz by **2 Hz** and exceeds IARU R1's 2700 Hz guidance by 98. PACTOR-4 sits
   at 2400 Hz and VARA standard at 2300. Narrowing means a lower symbol rate,
   which is a ladder-wide change. Decide whether to spend throughput on margin.

## C. Designed, not built

| item | doc | state |
|---|---|---|
| **v5 — ARQ over byte positions** | `prd_byte_position_arq_v5.md` | "Design, on paper. Not built, not gated." A design-gated change |
| **Scheduled listen** | `prd_scheduled_listen.md` | **PARKED** by adversarial review 2026-08-28; tiers 1–3 not built. The passive residual logger survives as an instrument |
| **WS5.2 dense-pilot frame** | `par_scorecard.md` dim. 5 | gate PENDING. Needed for delay spread >2 ms; 8.8 ms is a PHY-harness capability, never flown |
| **Rust port, Stage 0** | `prd_rust_port.md` | **PAUSED 2026-09-13** pending the turn-protocol diagnosis. Language gate taken (Rust); porting is still a kill gate |
| **Cheap-ACK control waveform** | `prd_turn_protocol.md` M3b | built, tested, **not wired** — needs ~10 dB more SNR than a data block |

## D. Measurements owed

* **Chase 2.x-a transfer measurement** — no Chase benefit may be claimed until it
  runs. Today: 15 genuine combines, 0 bytes delivered at −5 dB.
* **WS7.2 24-hour soak** — never run.
* **Pi real-time anchor is unreconciled**: `M4_PER_SLOT_S = 0.07` s against a
  measured 0.334 s for one `receive_burst` — **4.8× apart**, so the CPU row
  "cannot currently carry a decision". This is Stage 0 work.
* **Delay spread (§7.3)** — the campaign's actual deliverable, still unmeasured.
  Blocked on *tooling*, not radio: `measure_wideband_channel` expects 2400 Bd
  coherent symbols and the rungs that close are split-baud at 4 kHz.
* **Like-for-like delivered goodput vs VARA/PACTOR** — owed by WS7.2/7.3; no
  incumbent publishes a comparable delivered-vs-SNR curve.
* **Live on-air Doppler feed** (`DopplerTracker` → `sess.on_burst`) — deferred
  with the Hamlib station track.

## E. Bench gates that need hardware

* **`prd_hamlib_rig.md` §5 kill-9 test** — "still outstanding (no radio on the
  bench)". Tests that a hard-killed station does not latch PTT. **This one is a
  safety property and should not ship in an alpha untested.**
* **`prd_turn_protocol.md` sound-card loopback gate** — needs hardware, not run.

## F. Reachability register — 31 rows

* **3 `known_dead`**: `announced_count_stop`, `nak_anchor_pinning`,
  `version_mismatch_log`. Alpha blocker 5.
* **9 `parked`**, each with a banner in its own module: carrier/wideband channel
  sounding, Doppler shift estimator, cheap-ACK control link, IR-HARQ, hardware
  class gate, break frame, frequency hopping, turbo robust acquisition.
* 16 `required`, 3 `opt_in`. `band_plan_interlock` joined `required` 2026-09-21.

## G. The 6 m two-station field day — requested, not yet planned

Asked for on 2026-09-21: IC-7300 ↔ FTX-1F on **50 MHz**, to exercise **full
exchanges — harness, orchestration, turn-taking** — rather than the waveform.

Why 6 m is the right band for it: both rigs cover it, the path is short and
stable, propagation is not the variable under test, and the band is quiet enough
that a failure is attributable to the software. It is the natural home for the
things the KiwiSDR fan-out **structurally cannot** answer, because a KiwiSDR is
receive-only:

* two-way ARQ, turn-taking, SACK, selective repeat, clean close
* **the multi-frame burst** (`max_burst_frames=64`), which needs a coherent rung
  and therefore a strong path — 6 m at short range delivers exactly that
* receiver-commanded rate adaptation with a *real* peer report
* the station's new band-plan interlock, on a band it has never keyed

Prerequisite now satisfied: 6 m was added to `radio.band_plan` on 2026-09-21;
before that the newly-guarded station would have refused 50 MHz outright.
Published channel `50.330 MHz`, alternate `50.153 MHz` (the 2026-08 6 m work).

**This should get its own plan document before the day**, in the shape the
2026-09-21 campaign proved: each step gated on the previous, and each failure
named in advance with what it would falsify.
