# Crawl receive fidelity in the session simulators (2026-09-28)

`crawl_window_ceiling_2026-09-27.md` fixed two receiver defects that lost crawl bursts in session,
and noted that neither simulator modelled them. It also noted something the fix left alone: with
the carrier tracker blind, a crawl window resolves only at its ceiling. The robust scheduler in
`arq/wallclock_sim.py`, which `arq/protosim.py` runs every scenario through, does something else.
It closes a window at the end of the peer burst it hears, and it hears any burst that starts
before the ceiling. That is a receiver that always knows when a burst ends. This note gives the
simulators the deployable's window, checks it against the real receiver, and re-runs the verdicts
that were measured without it.

Instrument, not design: nothing on the station's import closure changes. `arq/streaming_rx.py`,
`arq/turn.py` and `modem/acquisition.py` are untouched.

## Falsifiers, written before the runs

They were committed in `bdc5a78`, this branch's first commit, before any sweep result was
read. Calibration (`scripts/run_crawl_receive_fidelity.py`):

* **F_blind.** Below about +7 dB@4k (48 kHz capture) the tracker never sees a crawl carrier.
  Dead if any rung resolves on the carrier in more than 2 of 24 seeds at or below floor + 3 dB.
* **F_edge.** A blind window decodes a burst iff it ends inside the ceiling. Dead if a burst
  ending ≥ 0.3 s past the ceiling decodes in more than 1 of 12 seeds.
* **F_whole.** Whole-buffer decoding costs nothing against the genie span. Dead if fixed < genie
  by more than 2 of 24 at any floor ± 1 dB point.
* **F_loc** (written after one probe, before the control sweep). An idle robust-capable responder
  and a CONNECTING initiator run a coherent decode plan, so `_onset_is_blind` is False there, and
  a robust control burst is lost whenever the coherent CFAR's earliest crossing lands inside it.
  Dead if a lost burst's span did not start inside it, or if the idle loss rate does not fall as
  the burst starts later in the window.

Verdicts (`scripts/run_crawl_fidelity_verdicts.py`):

* **V_sign.** If, under the tracker model, the sign of a shipped verdict's comparison flips (S2 on
  vs off, hold on vs off), that verdict is re-opened.
* **V_level.** A shipped completion count that moves by a McNemar-significant margin (p < 0.05)
  between the window models is re-stated, even if its sign holds.
* **V_safety.** An invariant violation present under the tracker model and absent under the ideal
  one is a finding by itself.

## 1. Calibration against the real receiver

Evidence class of this section: `passband-sim`. Harness: the station's own `build` →
`AdaptiveLink.transmit` → 48 kHz card → `ccir_moderate` + 8 Hz → `RxTurn.receive_streaming`, the
fixed receiver on main. It reuses `scripts/run_crawl_window_ceiling.py`'s session state. Known-good
first: its genie control decodes 24/24 at every floor − 1 … + 3 point except the two floor − 1
points where the waveform itself fails (rung 16 at −12: 20/24, rung 18 at −21: 19/24).

### 1a. When the window resolves (the grid)

In-session DATA burst at the turnaround. "Carrier" means the tracker saw it and a carrier-drop
speculative decode resolved the window; otherwise it resolved at the ceiling. 24 seeds at floor
−1/+1/+3, 16 seeds at +2/+5/+8/+11 dB@4k (`results/crawl_receive_fidelity_grid.json`).

| rung | ceiling | floor−1 / +1 / +3: carrier, fixed vs genie | +2 | +5 | +8 | +11 | stop − burst end, blind | stop − burst end, carrier (+8) |
|---|---|---|---|---|---|---|---|---|
| 16 | 28.18 s | 0,0,0 · 21/20, 24/24, 24/24 | 0/16 | 2/16 | 14/16 | 16/16 | +12.9 s | −2.96 s |
| 17 | 50.02 s | 0,0,0 · 24/24 ×3 | 1/16 | 8/16 | 15/16 | 16/16 | +22.3 s | −14.58 s |
| 18 | 82.78 s | 0,0,0 · 20/19, 24/24, 24/24 | 3/16 | 11/16 | 16/16 | 16/16 | +36.3 s | −29.11 s |
| 19 | 47.36 s | 0,0,0 · 16/16, 24/24, 24/24 | 0/16 | 6/16 | 15/16 | 16/16 | +21.2 s | −7.42 s |
| 20 | 25.84 s | 0,0,0 · 23/23, 24/24, 24/24 | 0/16 | 8/16 | 12/16 | 16/16 | +12.0 s | −0.79 s |
| 21 | 34.41 s | 0,0,0 · 22/22, 24/24, 24/24 | 0/16 | 9/16 | 14/16 | 16/16 | +15.7 s | −3.79 s |

* **F_blind did not fire.** 0 of 432 windows at floor − 1 … + 3 resolved on the carrier. The
  tracker starts to see a crawl carrier between +2 and +5 dB@4k and sees it every time by +11.
  Every crawl rung's operating range sits below that, so every crawl window in range resolves at
  its ceiling, 12–36 s after the burst. That reproduces the 2026-09-27 latencies.
* **F_whole did not fire.** Fixed and genie differ by one seed at two points, both in the
  fixed receiver's favour. The simulators' FER surfaces, measured with each rung's own
  acquisition, need no re-pricing for the whole-buffer decode.
* **Unanticipated: a seen crawl window resolves BEFORE the burst ends.** Under fading the tracker
  declares a drop inside a deep dip, and the speculative decode already holds enough of the frame.
  Every carrier-resolved window in the grid decoded. The station then replies while the peer is
  still keying: rung 18 at +8 dB@4k resolves a median 29.1 s early, rung 17 14.6 s, rung 19 7.4 s.
  It only happens above about +2 dB@4k, where the ladder does not choose crawl rungs, so it bites
  after a fade lifts with the sender still on one. It is deployable behaviour, not a model
  artefact, and the model keeps it (a reply keyed into the peer's burst is lost to the collision).

### 1b. How much of a cut burst still decodes (the edge sweeps)

The burst is placed so that it ends past the ceiling of a blind window.

At floor + 3 dB, 12 seeds per cut, genie 12/12 throughout (`..._edge.json`):

| rung | frame | cut 0.5 s | 1.0 | 2.0 | 3.5 | 5.0 |
|---|---|---|---|---|---|---|
| 16 | 14.60 s | 12 | 12 | 12 | 8 | 0 |
| 17 | 27.08 s | 12 | 12 | 12 | 12 | 12 |
| 19 | 25.56 s | 12 | 12 | 12 | 12 | 12 |
| 20 | 13.26 s | 12 | 12 | 10 | 0 | 0 |
| 21 | 18.16 s | 12 | 12 | 12 | 11 | 4 |

**F_edge fired** on its first probe, before this sweep: a rung-16 burst ending 1.0 s past the stop
decoded. The rule "decodes iff it ends inside the ceiling" is wrong by a tail tolerance, so the
model carries one per rung. A second sweep across margin (floor + 3/6/9 dB, cuts of
10/25/40/55/70% of the key-down, 8 seeds, rungs 16/19/20, `..._edge_margin.json`) found the
tolerance is a fraction of the frame that barely moves with margin under fading. A 10% cut
decoded 8/8 everywhere, 25% decoded 4–8/8, and 40% or more decoded 0/8.

### 1c. Robust control windows with a coherent decode plan (the control sweep)

Rung-18 robust CONNECT (94.8 s) into an idle robust-capable responder's 168.46 s window at a
given offset, and rung-18 CONNECT_ACK into a CONNECTING initiator's 96.26 s window at the
turnaround, both at −15 dB@4k (`..._control.json`):

| window | offset | lost / n | genie | span began inside the burst |
|---|---|---|---|---|
| CONNECTING | turnaround | 0/24 (−15), 0/24 (−12) | 24, 24 | — (no CFAR crossing in any of 48) |
| idle | 1 s | 11/12 | 12 | 11 |
| idle | 5 s | 6/12 | 12 | 6 |
| idle | 10 s | 3/12 | 12 | 3 |
| idle | 20 / 40 / 70 s | 0/12 each | 12 | 0 |

**F_loc did not fire, and it names a residual defect.** Every lost CONNECT's decoded span began
inside it (0.30–23.4 s), and the loss falls with the offset. It fits P(lost) = exp(−λ·offset)
with λ = 0.152 /s (95% interval 0.099–0.23), which gives 0.86 / 0.47 / 0.22 / 0.05. The
2026-09-27 onset fix reads the decode plan, and an idle responder's plan is (8,), coherent, even
while `AdaptiveLink.receive` tries the robust control candidates first. So mechanism 1 of that
note survives in idle windows: a robust CONNECT arriving in the first ~10 s of an idle window is
likely lost. The fix is the same shape as the one on main (treat a window that tries robust
control candidates as onset-blind). It is a receiver defect fix, but it is not made here, because
this task may not change `arq/streaming_rx.py` behaviour.

## 2. The model

`arq/rx_window_model.py` (`TrackerWindowModel`), selected by
`WallClockSim(rx_window_model="tracker")` on the robust path. `protosim.run_one`, `run_matrix`,
`python -m arq.protosim run --rx-window-model` and `run_short_control_protosim.py
--rx-window-model` all take it. The default is `"ideal"`, and with it the scheduler is unchanged,
so every published number reproduces.

It governs "crawl windows": those whose decode plan holds a robust rung, or that try the robust
control candidates. For those it applies four terms, each from section 1:

1. **Ceiling.** `max(action.listen_s, commanded_listen_floor_s)`, the receiver's own function.
2. **Stop.** A peer burst that starts inside the window is seen with the calibrated P(carrier),
   interpolated in SNR and mapped by capture rate (a 4 kHz capture sees the same burst 10.8 dB
   stronger, a model step). A seen burst that decodes resolves the window at its measured offset
   from the burst end, which may be before it; the offset is scaled by length for a shorter
   emission on the same rung. A seen burst that fails holds the window to the ceiling, or to its
   end plus one `gone_s` if later. Everything else resolves at the ceiling.
3. **Cut.** The capture ends at the close. On the replay channel a burst still on the air
   decodes only within its rung's tail tolerance; real audio is simply cut and the real decoder
   decides.
4. **Localization.** In an idle window of the kind in 1c, a crawl burst is lost with probability
   exp(−0.152·t_before)·(1 − exp(−0.152·t_after)); in session the rate is 0.

Draws are seeded per (seed, listener, emission) and do not consume the channel's generator, so
frame outcomes stay paired against the ideal model until the timelines diverge.
`arq/tests/test_rx_window_model.py` pins the calibration and the wiring.

## 3. Validation against the real receiver in a session

Evidence class: `passband-sim`. `scripts/run_crawl_fidelity_e2e.py` runs the same two stations
and channel three ways. `real` is `WallClockSim(streaming=True, robust=False)`, which drives the
real `StreamingReceiver` lock-step with the event queue over real audio. `ideal` and `tracker`
are the robust scheduler with each window model. The scenario is the deployable's own ladder
(anchor rung 8, 48 kHz) with robust control advertised at −15 dB@4k, AWGN — protosim's
`static-15-robust` on real audio.

| arm | seeds | CONNECT_ACK keyed | outcome at the horizon |
|---|---|---|---|
| ideal | 0, 1, 2 | 412.4 s, after the deep CONNECT ended (403.4) | 60/60 B, closed, 3097 s, 95 key-downs |
| tracker | 0, 1, 2 | 352.1 s, while the CONNECT was still on the air | 29/60 B at 7200 s, not closed |
| real | 0, 1 | 364.8 s, while the CONNECT was still on the air | 21/60 B at 3989 s, not closed |

The tracker model reproduces the real receiver's session and the ideal model does not. Both
resolve the responder's idle window at its 168.46 s ceiling, decode the deep CONNECT from the
part of it already captured, and key the CONNECT_ACK into the initiator's still-running CONNECT.
Both then fall into the same pattern: a second deep CONNECT (504.2 / 516.3 s), a KEEPALIVE
(616.1 / 636.9 s), a DATA on rung 8 (699.8 / 712.3 s), and rung-17 exchanges with
overlapping replies (negative reply latencies on both). The first eight events agree within
12.7 s.

Two limits. The real arm ran two seeds and the model arm three; each real session took about
40 CPU-minutes. And the robust-only ladder of `test_robust_only_session_is_byte_identical_after_
the_fs_change` ([16,17,18], 4 kHz) cannot be run through the real receiver at all:
`StreamingReceiver._ota()` takes the anchor's OTA link for its sliding detector, and on that
ladder the anchor is split-baud (`AttributeError: 'SplitBaudLink' object has no attribute
'_detect'`, 4/4 seeds, raised at the first window). The deployable always carries rung 8, so
that scenario is not a configuration the station can run. Under the tracker model it fails too
(4/4 seeds: not bit-exact, median reply latency 74.5 s, against 36–44 key-downs and bit-exact
under the ideal one).

## 4. The verdicts, re-run

Evidence class: `sim` (protosim replay; the window model's constants are `passband-sim`). 16
seeds, paired by seed, every scenario of the standing matrix plus the deep fades and the vanish
arms. `shipped` is main: S2 at N=3/extra=4 and the 900 s hold. `s2_off` and `hold_off` are the
controls the two verdicts were made against. `run_short_control_protosim.py --arms A` reproduces
the `shipped` rows exactly under both models, and is not repeated here.

**V_safety did not fire.** No invariant violation appears under either model, in any
configuration (0 of 1152 runs).

### Completions and time, shipped configuration

| scenario | complete ideal → tracker | McNemar p | during fade | key-downs | session s | t_delivered, tracker ÷ ideal (median) |
|---|---|---|---|---|---|---|
| static+12 | 16 → 16 | 1 | — | 8.5 → 8.7 | 37 → 42 | 1.00 |
| static+4 | 16 → 16 | 1 | — | 8.8 → 9.5 | 44 → 62 | 1.00 |
| static+12-loss0.2 | 16 → 16 | 1 | — | 12.7 → 12.9 | 67 → 84 | 1.00 |
| drift+10-at−6dB/h | 16 → 16 | 1 | — | 8.5 → 8.5 | 38 → 38 | 1.00 |
| fade+6-to−6@10s | 16 → 16 | 1 | 16 → 16 | 17.6 → 20.8 | 292 → 536 | 1.82 |
| **static−15-robust** | **16 → 0** | **3.1e-05** | — | 95.6 → 11.7 | 3121 → 2413 | — |
| fade+6-to-0@8s | 16 → 16 | 1 | 16 → 16 | 15.5 → 18.4 | 209 → 412 | 2.54 |
| h6-static0 | 16 → 16 | 1 | — | 11.2 → 20.2 | 215 → 524 | 3.30 |
| fade+6-to−13@10s | 16 → 15 | 1 | **16 → 6** | 38.5 → 37.6 | 678 → 1122 | 2.19 |
| fade+6-to−18@10s | 16 → 12 | 0.125 | 0 → 0 | 108.2 → 42.9 | 963 → 1350 | 0.87 |
| vanish@10s | 0 → 0 | 1 | — | 151.9 → 31.0 | 993 → 981 | — |
| fade−13, vanish@300s | 10 → 4 | 0.070 | 0 → 0 | 103.4 → 34.0 | 968 → 1140 | 1.82 |

### Verdict signs

| verdict | scenario | ideal | tracker | moved? |
|---|---|---|---|---|
| S2 on vs off | fade+6-to−6 | 16 v 0 | 16 v 0 | no |
| S2 on vs off | fade+6-to-0 | 16 v 14 | 16 v 10 | no (stronger) |
| S2 on vs off | fade−13 / fade−18 | 16 v 0 / 16 v 0 | 15 v 0 / 12 v 0 | no |
| S2 on vs off | h6-static0 | 16 v 16, S2 slower (the −25% premium) | **16 v 8** (p = 0.0078 for s2_off across models) | **flips, in S2's favour** |
| S2 on vs off | static−15-robust | 16 v 14 | 0 v 0 | **moot — nothing completes** |
| hold on vs off | fade−13 | 16 v 14 | 15 v 13 | no |
| hold on vs off | **fade−18** | **16 v 0** | **12 v 13** | **flips** |
| hold on vs off | vanish@10s (end time) | 993 s v 520 s | 981 s v 2035 s | **flips, in the hold's favour** |

## What re-opens

1. **Robust establishment at depth (`static−15-robust`, and every verdict resting on it).** On
   the ideal receiver it completes 16/16; on the modelled deployable 0/16, and the real receiver
   agrees (section 3). The idle responder resolves at its 168.46 s ceiling, the initiator's
   CONNECTING window (96.26 s) is priced for a reply at the CONNECT's end, and the CONNECT_ACK
   lands in the peer's still-running CONNECT or past its ceiling. The 2026-09-27 onset fix does
   not reach this case either (section 1c). Every result that assumed robust establishment works
   at −15 dB is re-opened: the S2 "101 → 95 key-downs, 4/4" note in C1, and the robust-control
   arms of the anchor-pin and short-control work.
2. **The 900 s hold's −18 dB rescue.** Ideal: 16 v 0. Tracker: 12 v 13. With windows lasting to
   their ceilings, the window-counted give-up budget already outlives the 600 s fade, which is the
   A7 step-3 finding ("the control frame's length sets a window") from the other side. The hold's
   case now rests on termination instead: without it a vanished peer takes 2035 s to give up
   under the tracker model against 981 s with it (ideal: 520 s against 993 s, the other way
   round).
3. **The −13 dB fade "delivers during the fade" (A7, C1).** Completion holds (16 → 15), but
   deliveries before the lift fall 16 → 6. The claim that rung 19 carries data through a −13 dB
   fade depends on the receiver replying at burst end.
4. **h6-static0's S2 premium.** On the ideal receiver S2 made a 0 dB session slower (the −25%
   the gate accepted). On the modelled deployable, S2 off completes only 8/16, so S2 is what
   rescues it. The accepted cost was mis-signed; S2's gate is strengthened, not weakened.
5. **Every crawl latency figure.** Where both models complete, the tracker model takes
   1.8–3.3× longer to deliver (medians, shallow fades and h6). Goodput figures on crawl
   scenarios are optimistic by roughly that factor.

What does not move: the four static/drift scenarios above +4 dB (the crawl rungs barely fly),
S2's rescue of every fade arm, and the absence of invariant violations.

## Limits

* Channel: `ccir_moderate` + 8 Hz for every calibration constant; the model applies them whatever
  `surface_channel` says. The real-receiver session check ran on AWGN.
* The tracker threshold was measured at 48 kHz; the 4 kHz mapping is a model step.
* P(carrier) and the early-resolve offsets were measured on full data frames; the short control
  frame on rung 19's geometry is scaled by length, unmeasured.
* The replay channel knows a burst's drawn outcome when it schedules the close; real audio is
  assumed decodable when seen (the grid: every seen window decoded).
* Coherent windows keep the ideal model. The same tracker threshold applies to coherent carriers,
  so coherent windows below about +5 dB@4k are probably optimistic too; there is no coherent
  calibration, so the model refuses to guess (its only scope is `"crawl"`).
* Section 3 is two real-receiver seeds against three model seeds, on one scenario.

## Tests

`arq/tests` plus `scripts/tests/test_reachability.py`, single-process, BLAS pinned, gated on the
exit code: 1150 passed, 1 skipped, 13 xfailed, exit 0 (54:44). The default `"ideal"` model leaves
every pinned protosim and wallclock number unchanged. No reachability row changes:
`arq/rx_window_model.py` is an instrument module like `arq/protosim.py`, and nothing on the
station's import closure imports it.

Reproduce:

    python scripts/run_crawl_receive_fidelity.py grid --jobs 3
    python scripts/run_crawl_receive_fidelity.py edge --jobs 3
    python scripts/run_crawl_receive_fidelity.py edge-margin --jobs 3
    python scripts/run_crawl_receive_fidelity.py control --jobs 3
    python scripts/run_crawl_fidelity_e2e.py --ladder full --snr -15 --seeds 0,1,2 --jobs 3
    python scripts/run_crawl_fidelity_verdicts.py --seeds 16 --jobs 3
    python scripts/run_short_control_protosim.py --seeds 16 --arms A --rx-window-model tracker
