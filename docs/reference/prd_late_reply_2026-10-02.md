# PRD — the receiver waits out its ceiling when a burst's last frame is lost (2026-10-02)

**Status (2026-10-06): the reply half of (a) — answer at the announced end — is GATED GO by the owner, prior art over the outlier, default-on once its checks pass (section at the end).** Earlier: owner gate TAKEN 2026-10-02 ("go ahead with the proposal") for (a), behind a default-off switch; built on `ws-h/late-reply` (`e16c7f1`); bench A/B below. The default flip stays a separate owner decision, together with `--whiten`.** Evidence class of the
problem: `RF-bench` (`docs/bench_results/bench_robustness_2026-10-02.md`). Owner direction
2026-10-02: QRM whitening becomes a default only together with this fix.

## Problem, measured

Near rung 8's floor (FTX-1F → IC-7300 at −0.7…−0.2 dB@4k, no interference, 20 kB) the sender
heard ~50% of its listening windows and paid 113 retransmissions in 34 key-downs. Classified per
sender burst from both stations' logs (`qrm_control_rep1`):

| what the receiver's window did with the burst | bursts |
|---|---|
| decoded, stopped promptly (`end_of_turn`) | 21 |
| **decoded 6–8/8 frames, stopped 4–21 s late** (`ceiling` 8, `end_of_turn` from the NEXT burst 5) | **13** |

Every reply that landed inside a sender window was decoded, on rungs 5/6/7/8, in all four runs
measured — the reverse leg is not the problem, and the reply rung is not either (both hypotheses
were tested and falsified). The deep-fade run (−4 dB) adds a second, rarer cause: 2 of 37 windows
where the energy tracker never latched (`span_anchor = cfar`, no burst end) — §Part (b).

**Mechanism (part a).** Burst end is resolved by `arq/streaming_rx.py::_poll_for_burst_end`: an
energy-tracker drop triggers a speculative decode, and only a decoded `end_of_turn` (or *every*
announced frame in hand) confirms the end. `end_of_turn` rides the **last frame only**. At ~0 dB a
frame fails 10–25% of the time, and when the lost one is the last, the speculative decode finds no
handoff, the drop is treated as a mid-burst fade (`rearm`), and the window runs to the listen
ceiling (24.7 s) or until the sender's next burst ends. The sender's reply window (~3–6 s) has long
closed; it retransmits; the late reply then lands outside its window or on top of its next burst
(under CW with `--whiten`: 160.3 s inside 151.8–164.4 s), and the session can exhaust its give-up
budget with the data arriving.

## Research — prior art

* **Every incumbent replies at start + known length, not at silence** (`prior_art_arq.md`, cited
  in `_decoded_burst_end_elapsed`'s own docstring): ARDOP, VARA, PACTOR and Mercury know a frame's
  length from its type.
* **STANAG 5066 carries EOT — time to end of transmission — in every D_PDU**, precisely so a
  receiver that loses the last PDU still knows when the transmission ends (`prior_art_arq.md`,
  Edition 4 notes).
* **This repo already has the arithmetic:** `_announced_partial_end_elapsed` computes the end of a
  coherent burst whose decoded frames stop short of their announced `burst_len`, from slot index,
  `last_reply_at_s` and `RungLink.keydown_airtime_s(B)`. Today it only EXTENDS a ceiling
  (`extend_partial_burst`, 2026-09-30); it never ENDS a window.

## Solution (receiver-only, no wire change)

**(a) Announced end confirms a drop.** In the carrier-drop branch, after a speculative decode that
finds no `end_of_turn`: if the decoded frames announce `burst_len` B and the announced end
(`_announced_partial_end_elapsed`, or the full-burst equivalent when frame B−1 is the missing one)
plus `ANNOUNCED_TAIL_GUARD_S` has passed, resolve now with reason `"announced_end"` instead of
`rearm`. The SACK in the reply tells the sender which frames to resend, as today. If the announced
end has NOT passed, behaviour is unchanged (`rearm`, it was a mid-burst fade). Same at the ceiling
path. Behind a `StreamingReceiver` switch, default **off**, plus a station/harness flag for A/B.

* **Baseline copied:** start + announced length (ARDOP/VARA/PACTOR/Mercury), with the time-to-go
  derived from headers already on the wire (STANAG 5066's EOT, without the field).
* **Improvement:** none claimed beyond the baseline — it restores the incumbents' behaviour where
  Fractor diverged.

**(b) Tracker that never latched (below ~−2 dB, 2/37 windows).** When the CFAR onset fired but no
carrier latched, run one speculative decode at onset + the commanded rung's maximum burst airtime
and apply (a) to it. Smaller, rarer; proposed as a second step after (a) is measured.

**Cost side.** No wire change. One extra resolution path; the risk is resolving while the peer is
still keying (a burst longer than announced cannot exist — `burst_len` is the sender's own count —
but a corrupted header could over/under-state it; the end is bounded by `max_span_s` and by the
guard). CPU: none beyond today's speculative decode.

## Review — falsifiers, written before any measurement

The fix is wrong if any of these fires:

* **F1, clean channel unchanged.** At ≥ +5 dB (200 kB run conditions) and in the existing
  wallclock/protosim matrix, decisions are byte-identical or goodput moves < 1%. (`announced_end`
  can only fire when the last frame is missing.)
* **F2, the gain is real.** At the control's ~0 dB leg, 3 paired bench repeats per arm: late
  stops fall from 13/34 to ≤ 3 per run, sender heard-rate rises from ~50% to ≥ 80%, and wall time
  falls ≥ 25%. Less than that and the mechanism is not the dominant one.
* **F3, no truncation / no keying over the peer.** In `passband-sim` with `ccir_moderate` fades and
  in the bench runs, no reply keys before the sender's key-up (checked from both stations' key
  times, the method used above), and frames delivered per burst do not fall.
* **F4, no new corruption.** End-to-end CRC-32 clean on every run; 0 invariant violations.

## Measurement plan

1. **Sim first (instrument, ungated):** reproduce the late stop in the station sim at ~0 dB with
   per-frame loss; if the sim cannot reproduce it, say so and rely on the bench.
2. **Bench A/B:** flag on/off, 3 repeats each at the control leg, both ends' logs classified as
   above. Then the CW + `--whiten` run, where the fix should turn a give-up into a delivery.
3. Full suite on the exact tree before any merge; the default flip is a separate owner decision,
   together with `--whiten`.

## Results (2026-10-02)

**Sim (`passband-sim`, `arq/tests/test_announced_end.py`, real energy tracker).** The defect
reproduces: last frame destroyed at the source, switch off → the window runs to its 25 s ceiling
with 7/8 frames. Switch on → `announced_end` within 1.5 s of the burst's end. A clean burst and a
lost MIDDLE frame are unchanged (normal `end_of_turn` stop at the burst end, no early stop).
Streaming/partial/wallclock suites: 244 passed switch off, 240 passed forced on, 0 failures (F1, sim).

**Bench A/B (`RF-bench`, FTX-1F → IC-7300, 20 kB, drive 0.027, no interference, off/on alternating,
3 each; scored per burst from both stations' logs, `scratchpad ae_verdict.py`).**

| | switch off (3 runs) | switch on (3 runs) |
|---|---|---|
| windows stopped > 16 s after opening | 7 (25–32 s) | 1 (16.1 s) |
| windows resolved at the listen ceiling | 11 | 0 |
| `announced_end` resolutions | — | 6, stopped 8.1–14.3 s |
| sender replies heard | 21/34, 20/21, 20/20 | 20/21, 20/22, 20/23 |
| reply keyed during the sender's key-down (F3) | 0 | 0 |
| delivered complete, stream CRC (F4) | 3/3 | 3/3 |

* **F2 passes per event**: every lost-last-frame burst with the switch on stopped promptly; the
  same kind with it off waited 25–32 s. ≤ 1 late stop per run on, heard-rate 89–95%.
* **F3, F4 hold.** F1 holds in sim; a clean-channel bench check is still to run.
* **Not attributable: whole-run time and retransmissions.** The leg drifted 0.15 → 3.1 dB median
  across the six runs, and the weakest run (`off1`) holds most of the off arm's late stops, so the
  run totals (wall 515.8/320.9/194.4 s off, 317.7/331.4/326.8 s on) measure the drift as much as the
  fix. The per-burst comparison above is the evidence.

## Part (c), found 2026-10-02 evening: a co-channel carrier blinds burst-end detection

**Measured (`RF-bench`, `ae_cw_whiten_on`: CW at 1500 Hz from the HackRF 60–340 s, `--whiten` and
`--announced-end` both on, 20 kB).** The session gave up after 19 key-downs (96 retransmissions) --
against 16 with `--whiten` alone and 10 with neither, earlier the same day. The IC-7300's windows
split exactly at the carrier's onset:

| IC-7300 windows | burst end (tracker drop) | stop after window open | frames |
|---|---|---|---|
| before the carrier (t 22–39 s) | seen at ~7.2 s | 7.3–7.4 s | 8/8 |
| during the carrier (t 92–264 s) | **never** | **24.7–49.6 s** | 7–8/8, `end_of_turn` decoded |

**Mechanism.** The carrier sits inside the tracker's measurement band (100–2900 Hz) and is far
stronger than the burst, so the in-band floor IS the carrier: the burst adds too little energy to
latch, no drop is ever seen, and every window runs to its ceiling. `--whiten` removes the carrier
from the DECODE path (reception 0/8 → 7–8/8) but not from the tracker, which is why reception
recovered and timing did not. Part (a) cannot fire either: it is triggered by a drop.

**Candidate fixes (design; Research → Gate before code):**
1. Measure the tracker's energy on the whitened signal (or with the carrier notched), so a burst
   on top of a carrier latches and drops as it does in the clear. Baseline: the station already
   whitens for decode; this applies the same front end to presence detection.
2. Decode-scheduled burst end (generalises part b): once a frame header has decoded, schedule a
   decode at the announced end without waiting for a drop — start + announced length, independent
   of energy entirely. The incumbents' rule, and it also covers the never-latched case below −2 dB.

(2) needs no change to the energy path and covers three causes at once (lost last frame, never
latched, carrier-masked); (1) is narrower. Falsifiers for either: the CW + `--whiten` run above
must complete with replies heard ≥ 80% and 0 collisions; the clean-channel runs must not change.

### Part (c)(2) — decode-scheduled burst end: owner gate TAKEN 2026-10-02 ("this is how we should do it")

**Design.** `StreamingReceiver(scheduled_end=True)` / `--scheduled-end` / `SCHEDULED_END=1`,
default off. For a coherent receive rung: probe-decode at the expected end of the first frame
(expected reply start + `keydown_airtime_s(1)` + tail guard), retrying every frame-length until a
frame decodes. The decoded header's `burst_len` and slot fix the burst's announced end; at that end
plus the guard, decode once more and resolve (`end_of_turn` if the handoff arrived, else
`announced_end`). The energy tracker is not consulted, so a carrier cannot mask the end and a weak
burst need not latch. Robust rungs unchanged. The drop path, part (a) and the ceiling remain as
fallbacks. No wire change.

**Falsifiers, written before testing.** (1) `sim`: with the tracker held blind (the carrier
condition), a burst stops at its end, not the ceiling — with and without a lost last frame; a clean
burst still stops at its end. (2) `RF-bench`: the CW + `--whiten` run completes with replies heard
≥ 80% and 0 collisions. (3) `RF-bench`: a clean run is unchanged.

**Results (2026-10-02 evening).** (1) `sim`: 9/9 in `arq/tests/test_announced_end.py` — with the
tracker held blind the window stops at the burst's end (8/8, `end_of_turn`; 7/8 with the last frame
lost, `announced_end`), and clean / middle-frame-loss bursts stop at their end, never early.
(2) `RF-bench`, the same CW carrier at 1500 Hz with `--whiten` + `--scheduled-end` both ends
(`ae_cw_whiten_sched`): **20 000 B delivered, stream CRC verified**, 24 sender key-downs,
replies heard **21/24 (88%)**, **0 collisions**, IC-7300 stops 12.7–19.4 s although the tracker
saw no burst end once the carrier was on. Same carrier, earlier the same day: shipped defaults gave
up at 10 key-downs, `--whiten` at 16, `--whiten` + part (a) at 19 (stops 24.7–49.6 s).
(3) `RF-bench`, clean (`ae_clean_sched`): 20 000 B in 325.9 s, 21 key-downs, 10 retransmissions,
median stop 13.0 s — the same as the clean runs at this level (`on1` 317.7 s, `off2` 320.9 s).
**All three falsifiers pass.** The default flip (with `--whiten`) is the owner's.

## Defaults (2026-10-02 night; owner delegated the default to engineering judgement)

* **`scheduled_end` (implies part a): stays OFF — default-on was tried and withdrawn the same
  night.** The bench A/B passed all three falsifiers, but the full suite with it on by default
  (`a402aed`) went **red, 26 failed / 3963 passed**, and ran **2 h 25 min against 49 min**. Two
  findings the bench could not show: (1) **CPU** — the probe decodes cost ~2.9× receive compute in
  the sim, the budget the Pi (G4) cannot spare; (2) **behaviour** — failures cluster in the
  decode-parity ledger (probe decodes are uncounted), bursts that arrive at a rung other than the
  commanded one (`crossing_burst`), idle windows straddling the blind gap, and the deployable's
  late-reply test. **Refinement before a default (design, gated):** probe only after a burst
  onset (CFAR or energy) has been seen, inside the detect/decode CPU budget, at the rung actually
  heard. Opt-in meanwhile: `--scheduled-end` / `FRACTOR_SCHEDULED_END=1` / harness `SCHEDULED_END=1`.
* **`--whiten`: STAYS OFF — falsified as a default.** Measured through the station chain
  (`scripts/run_surface_through_chain.py --arms C,W`, `passband-sim`, rungs 0/4/8 on `good` and
  `moderate`, +2…+22 dB, 96 blocks per cell, both receivers on the SAME audio; raw cells in
  `results/whiten_chain_2026-10-02`): whitening is **significantly worse on rung 0 in all 8 cells
  from +10 dB up** (paired McNemar p = 0.008 … 3×10⁻¹¹; e.g. `moderate` +22 dB FER 0.021 → 0.333,
  +14 dB 0.229 → 0.604) and never significantly better anywhere; rungs 4 and 8 show no
  significant difference. The earlier "no fading regression" study drove the retired `TurboLink`
  (rung-8-like BPSK) and so could not see it. On a fading channel with no interferer — the common
  case — whitening costs the top rung heavily. **The right shape is CONDITIONAL whitening**,
  engaged only when a narrowband carrier is detected; a new design item for a future gate.

### Part (c2) refinement — owner gate 2026-10-03 ("refine the end-of-burst handling")

**Diagnosis of the 26 default-on failures.** Two classes: (i) IDLE windows (no expected reply
time — waiting for a CONNECT) probe-decoded on a timer across the whole window of silence: extra
decodes, CPU, shifted idle timing and blind gap (idle/CONNECT/Pi-class/wallclock tests);
(ii) clean IN-SESSION bursts were probed mid-burst, adding decodes the parity ledger and the
byte-identical pins catch. Neither is a window where the energy tracker was failing.

**Refined design: probe only where the energy tracker is failing, and only in-session.**
* Idle window (`reply_at_s is None`): never probe.
* In-session, tracker never latched (carrier-masked or too weak to latch): probe at expected reply
  start + one frame's key-down + guard, retry every frame-length (as before).
* In-session, tracker latched but no burst end seen by `up + keydown(min(rung max_burst_frames,
  session max_burst_frames)) + guard` — longer than any burst the peer may send (the stuck-carrier
  case, 49.6 s on the bench): probe then, retry every frame-length.
* In-session, clean: the tracker latches early and drops at the burst end before any probe is due —
  **zero probes, byte-identical to the shipped receiver.**

**Falsifiers, written first.** (R1) With the switch forced on, the 26 previously-failing tests pass
and the full suite is green with its runtime within 10% of the default-off run (no CPU cost where
the tracker works). (R2) `sim`: the blind-tracker tests still stop at the burst end (in-session).
(R3) `RF-bench`: the CW + `--whiten` run still delivers; a clean run is unchanged.

**v2 → v4 (2026-10-03 morning).** v2 (in-session only) still left 3 of the 26 failing and, on the
bench, **crashed the FTX-1F station** (`ae_cw1`): a probe in its 3.08 s reply window took ~20 s
because concurrent pytest jobs on the same laptop starved it, and the capture overran its 22.1 s
arena — the receiver's fail-loud guard (`max_span_s`) raised and the station exited (PTT released
and verified down). Traced in the +12 dB session: v2/v3 probed the SENDER's short reply windows,
where the tracker had not latched because nothing (or only a short control reply) was there yet.
Under the bench carrier neither detector sees the bursts (tracker never latches, CFAR ≈ 2 against
~30), so "masked" and "absent" look the same to both — but a co-channel carrier is itself a
strong in-band LINE. **v4: a never-latched window probes only when `_narrowband_line` finds a
line ≥ 20 dB above the median bin** (1 s Hann periodogram, 300–2700 Hz; noise alone peaks ~9 dB
above the median; tested on 20 seeds against a CW 10 dB BELOW the noise); the stuck-carrier trigger
is unchanged; and **no probe runs with < 5 s of capture arena left**. Forced on, the 26
previously-failing tests pass in **64 s** (v2: 18 min 52 s — the CPU cost is gone where the
tracker works). The never-latched weak case with NO interferer no longer probes (rare; part a and
the ceiling remain). Standing rule from the crash: no heavy jobs on a station machine mid-run.

**R3, `RF-bench` on v4 (2026-10-03 morning, `9fd2711`, FTX-1F → IC-7300, CW at 1500 Hz from the HackRF
60–340 s, `--whiten` + `--scheduled-end` both ends, 20 kB):**

| run | leg (IC-7300 in-burst) | result | IC-7300 stop median |
|---|---|---|---|
| `ae_cw1`, drive 0.027 | −2.9…−0.4 dB | gave up (weaker than any earlier carrier test) | — |
| `ae_cw2`, drive 0.038 | ≈0…+3 dB | **20 000 B**, 448.4 s, 20/27 replies heard | 13.4 s |
| `ae_cw3` | ≈0…+3 dB | **20 000 B**, 460.7 s, 21/28 heard | 13.5 s |
| `ae_cw4` | ≈+5.5 dB (sender at rung 7) | **20 000 B**, 194.1 s, 20/20 heard, 0 retransmissions | 7.4 s |
| `ae_clean1`, no interferer | −2.3…+3.7 dB | **20 000 B**, 532.0 s | 14.3 s |

At last night's leg level every carrier run delivered (3/3 on v4; plus v1's pass the night before),
with the tracker blind throughout (`span_anchor` "whole") and the scheduled end resolving each
window. Heard-rate 74–75% in two runs against the 80% bar, 100% in the third. In the clean run one
window ran late (32.7 s, `cfar` anchor, 8/8): a never-latched burst with NO carrier, which v4
deliberately does not probe — the price of keeping clean and silent windows probe-free. No station
crashed; PTT verified down after every run.

**2026-10-03 afternoon — two additions.**

* **R1 fired for v4, measured properly.** A first on/off pair (57:17 vs 57:15) ran under
  unequal load and is void. On a quiet laptop default-off took **49:10** and default-on
  **56:30, +15%**. Per-test `--durations=0` puts all of it (+447 s) in five session tests that
  cross from a coherent to a robust rung. Every other test moved by less than a second.
  Traced on the 0 dB drop session, **41 probes fired with no carrier anywhere**:
  * **25 were the never-latched branch.** The 1 s line test trips on Fractor's own tones,
    measured in `prd_conditional_whitening_2026-10-03.md`: every robust rung, and strong coherent
    bursts 4–54% of the time.
  * **16 were latched-stuck.** The tracker latches at 0 dB and never sees a drop. The threshold
    was sized from the expected coherent rung only, so a 25.6 s rung-19 burst read as stuck.
* **v5 (`832628c`, default still off) — three changes:**
  * **The never-latched probe is gated on a line in the window's reply gap**: the first
    `reply_at_s − 0.25 s`, clamped to 0.25–1.0 s, before the peer can key. Fractor's tones can't
    be there; a co-channel carrier is. In the bench recordings the first 0.3 s reads ≤ 14.9 dB
    clean against 32–38 dB with CW at the IC-7300.
  * **Probes back off** at 1/2/4/8 frame-lengths.
  * **The stuck threshold covers every rung the window can decode**, as this PRD defines it.

  Same session: 41 probes → **4**. Full suite with v5 forced on: **51:55, against 48:45 for v5 default-off run back to back on
  the same tree: +6.5%** (3994 passed each). The Pi-class tests' overhead is gone, and the three crossing tests went from
  +122 s to +65 s each. **R1 passes for v5.**
* **R3 is NOT yet re-run for v5.** The gap gate decides which carrier windows probe. In the
  bench recordings the FTX-1F side read only 15–24 dB in its gap (the carrier is weaker there),
  so some FTX-side windows that probed under v4 would not under v5. **The default stays off
  until a v5 bench run** covers carrier, clean and noise QRM.
* **The latched-stuck trigger has a second target: broadband noise QRM.** In
  `exp1_fade_deep_rep1` (2026-10-02, noise QRM on, pre-v4 code), the FTX-1F missed a rung-8
  KEEPALIVE that decodes offline from the window's own audio (`rxfail_3`). The energy tracker
  latched at 1.28 s, never saw the burst end under the noise, and the window ran to its
  `ceiling` with acquisition peak 0.03. That is v4's "latched, no end past the longest
  permissible burst" case. It has only been bench-tested with a carrier, so a noise-QRM bench
  run is the open R3 item.
* **v5 R3 plan (`RF-bench`), for the next bench session.** Same rig and leg as 2026-10-03
  morning: FTX-1F → IC-7300, drive 0.038, 20 kB, `--scheduled-end` + `--whiten` on both ends.
  The Mac Mini is synced to the v5 commit, held awake, and must pass the two-way tone gate.
  * **(1) CW:** same QRM spec as `ae_cw2` (CW 1500 Hz, 280 s, gain 20). Passes if it delivers
    20 kB.
  * **(2) Clean, no QRM:** passes if delivered and its wall time is within the leg's drift of
    `ae_clean1`'s 532 s.
  * **(3) Noise QRM:** same spec as `exp1_fade_deep_rep1` (noise, 280 s, gain 20), the case
    v4's latched-stuck trigger was built for. Passes on no `ceiling` stop in a window where a
    burst decodes offline.

  **Written before the run: if (1) gives up where v4 delivered, the reply-gap gate misses a
  carrier that matters, and the gate goes back to the whole-window line test with backoff only.**
* **The 74–75% heard-rate in `ae_cw2`/`ae_cw3` is the IC-7300 not replying, not the FTX-1F
  missing replies** (checked 2026-10-04, `RF-bench` recordings).
  * **No receiver could have recovered these windows.** Every FTX-side missed window saved
    (6), and the IC-side ones (3), decodes nothing offline on rungs 4–8 or 19, with or without
    whitening.
  * **No reply energy is in them.** With the 1500 Hz carrier notched out, in-band energy is flat
    to ±1 dB across each window, where a reply at ≥ 0 dB@4k would lift it by ≥ 2 dB.
  * **So the loss is upstream.** The carrier is strong at the IC-7300, which misses the data and
    sends nothing. That bounds v5's FTX-side risk above: these windows had nothing for a probe
    to find.

**v5 R3, `RF-bench` (2026-10-04 evening, `1858ad9` both machines, FTX-1F → IC-7300, drive 0.038,
20 kB, `--scheduled-end` both ends, `--whiten` on the QRM runs; HackRF beside the IC-7300).**
Data in `~/fractor-bench-data/bench_robustness_2026-10-04/`.

| run | QRM | result | wall | IC-7300 heard |
|---|---|---|---|---|
| `v5_clean1` | none, whiten off | **20 000 B**, 0 retransmissions | 243.8 s | 21/26 |
| `v5_cw1` | CW 1500 Hz, 60–340 s, gain 20 | **20 000 B**, 0 retransmissions | 196.2 s | 20/25 |
| `v5_noise1` | noise, 60–340 s, gain 20 | **20 000 B**, 0 retransmissions | 208.9 s | 21/26 |

* **All three pass their written criteria, and the falsifier did not fire.** Every `ceiling` stop
  sits in a window with nothing to find. The IC-7300's five per run are the idle listen before
  CONNECT and four windows after the sender finished. The FTX-1F's one (clean and noise) is a
  3.24 s reply window. None of the dumped windows holds a CRC-valid frame on rungs 4–8, whitened
  or not. (A raw-bits check said "decoded"; `Frame.from_bits` says otherwise.)
* **But the carrier never blinded the tracker, so the gate was not exercised.** Under CW the
  IC-7300's windows anchored on `energy` 19 of 25 times. In v4's carrier runs they read `whole`
  throughout. Tonight's carrier at the IC-7300 was too weak to mask the bursts. Probes had
  nothing to do, and the leg was stronger too: in-burst +2…+7 dB, against v4's ≈0…+3. **This run
  shows v5 costs nothing on clean, CW and noise legs where the tracker works. It does not show
  the reply-gap gate catching a carrier that matters.** That needs the v4 masking condition
  back: more carrier at the IC-7300 (the HackRF gain cap is 20, so more coupling) or a weaker
  data leg.
* **Bench setup found on the way, all fixed before the runs:**
  * After the reconnect, the FTX-1F's macOS codec output sat at −18 dB. It is now 0 dB, and
    every data run's drive would have been 18 dB low.
  * The dummy loads had to come back to the 10-03 spacing (tone check +22…+27 dB each way).
  * The FTX-1F runs on external power, so `FTX1F_SCALE_W=10`. Earlier logs reading "3.0 W" were
    5 W.
  * An Anker PowerConf C300 on the Mac Mini once matched the IC-7300's audio name. The harness
    refused to key (correct); the next launch resolved cleanly.

## Part (a), its missing half: reply at the announced end (owner gate TAKEN 2026-10-06)

**The gap.** Part (a) as built ends the window at a lost-handoff burst's announced end, and then the
turn layer keys nothing: `TurnSession.ingest`'s `if not peer_done:` branch stays silent until the
sender's own timeout re-drives the whole burst. This document's Solution section assumed the
opposite ("the SACK in the reply tells the sender which frames to resend"); `burst_end_reason`
reaches only the station log. Measured on `RF-bench` (`bench_gate11_2026-10-05.md`): 9 of 17 data
windows in A1b, 17 of 35 in A2 and 8 of 31 in A5 (the run that delivered) ended this way with no
reply, each costing a full resend cycle.

**Decision (owner, 2026-10-06): copy the incumbents, do not be the outlier.** ARDOP, VARA, PACTOR
and Mercury reply at start + known length; STANAG 5066 carries time-to-end in every D_PDU so a
receiver that loses the last PDU still knows when to answer, which is the closest analogue to
Fractor's variable-length bursts and its announced `burst_len`. The owner's principle, recorded
for later rows too: where Fractor diverges from the incumbents without built-and-measured
evidence, the incumbents' answer wins.

**Solution.** When the streaming receiver resolves a window as `announced_end` (decoded frames of
this session announce `burst_len`, and the announced end plus `ANNOUNCED_TAIL_GUARD_S` has
passed), the turn layer takes the turn and answers with its normal acknowledgement (pointer +
SACK). A window that decoded nothing of this session, or whose announced end has not passed,
behaves exactly as today. No wire change.

**Checks — they test our implementation, not the decision (the prior art made it):**

* **C1, clean channel unchanged.** Where no window resolves as `announced_end`, decisions are
  byte-identical (protosim standing matrix, existing late-reply tests).
* **C2, no collisions on the bench.** No reply is keyed while the peer is keyed, checked from both
  stations' key-down/key-up times.
* **C3, integrity.** 0 integrity failures and 0 invariant violations across the protosim matrix;
  the stale-ack guard (`_ack_synced`) is not loosened.
* **C4, bench.** One 20 kB run at the 2026-10-06 level delivers with the stream CRC verified.

There is deliberately no "must beat the shipped rule" check. When C1–C4 pass it becomes the
**default**, with a flag to turn it off, and part (a) is complete.
