# Step 0 of the frame-driven receiver: what today's receive loop carries, and where each lesson goes

Working document of the [PRD](prd_frame_driven_receiver_2026-11-22.md) §6 step 0, written 2026-11-22 on branch
`rx/frame-driven` before any code. Falsifier 8 reads this table: a row with neither a covering test nor a stated
reason its case cannot occur blocks the merge. Source: `arq/streaming_rx.py` at `2f6fc66`
(`StreamingReceiver._poll_for_burst_end` and its helpers), `scripts/stations/station_v0_03.py` (`RxTurn`), the station's
flags. "Measured case" quotes the code's own comment where it names the evidence.

Verdicts: **kept** (the same rule, now per frame or per stream), **covered** (the new design's structure handles the
case; the test named must show it), **moot** (the case needs a window or a whole-buffer decode, which no longer exist),
**retired** (deleted with its tests).

## 1. The capture and its bounds

| # | mechanism | measured case | verdict | carried by |
|---|---|---|---|---|
| 1.1 | The capture arena, one allocation per window (2.8(a)) | per-poll `concatenate` was O(n²): 28.7 s of memcpy at the poll budget's ceiling | moot | the engine reads the capture's history ring; spans are bounded by `MAX_FRAME_AIRTIME_S` / `MAX_ROBUST_FRAME_AIRTIME_S` |
| 1.2 | Overflow resolution past the ceiling (S-span, owner 2026-10-21) and inside rule 5's look | session 179 left the air on the arena guard ([record](../bench_results/s_span_capture_2026-10-20.md)); stack-sim 2026-11-11 both stations raised in a look | moot | no window span to overflow; test: a stalled read of 30 s is processed as a backlog with every frame in it decoded |
| 1.3 | The poll budget's raise (unresolved-window contract, must-fix 4) | a frozen sim clock once produced a fabricated `ceiling` at 0.0 s | kept | the engine raises on a capture clock that does not advance; test on the mock backend |
| 1.4 | The overflow dump (S-span forensics) | the S-span crash | retired | the slow-decode and CONNECT dumps stay |
| 1.5 | Dead input and dead runs (`_check_dead_input`, `_has_dead_run`, `_note_dead_burst`) | the FTX-1F muted codec (session 109), screen lock zeroing an open input | kept | in the capture layer, unchanged |

## 2. Detection

| # | mechanism | measured case | verdict | carried by |
|---|---|---|---|---|
| 2.1 | Per-poll CFAR detect on the trailing sub-window, on the detect CPU budget (owner 2026-09-14) | the onset for localization (R5); a Pi-class poll that cannot afford it skips | kept, streaming | the coherent detector runs on every block; its CPU is falsifier 5 |
| 2.2 | The crawl burst detector, fed every read (O2, gate 12) | the energy tracker saw no crawl carrier in the operating range (0 of 432 windows, [record](../bench_results/crawl_receive_fidelity_2026-09-28.md)) | kept | the engine's robust detector, unchanged |
| 2.3 | One decode per detection at its computed end + tail guard | the incumbents' arithmetic | kept | the engine's core (§3.1 item 3) |
| 2.4 | Per-window decode budget, 2 (`CRAWL_DETECT_WINDOW_DECODES`, gate 12 damage bound 2026-10-05) | half the detections were mis-timed real bursts whose decodes missed and held the window | covered | a miss costs one frame-span decode; the budget becomes a rate bound per second of audio; test: the 2l case (noise spends the budget, the real burst then decoded) |
| 2.5 | Schedule cap, 6 decodes (`CRAWL_DETECT_MAX_DECODES`) | a foreign signal crossing the threshold repeatedly | kept as the rate bound of 2.4 | same test |
| 2.6 | Re-crossing suppression inside a scheduled burst, any pattern length (2026-10-06) | rungs 7-9's M-ary payload re-crosses the preamble threshold (0.62-0.65 against 0.6219) | kept | test: a rung-7 frame yields one decode |
| 2.7 | A later detection never supersedes a scheduled one | LESSONS dead end: walked the decode 20-37 s late through an 84 s frame | kept | the same test, an 84 s rung-6 frame |
| 2.8 | Suppression inside a burst whose decode missed (`_crawl_seen`), except the refinement of an early provisional start (`_crawl_missed_start`) | stack-sim 2026-11-09: a noise crossing at 13.8 s decoded before the true preamble at 21.4 s, then suppressed it | kept | test: early provisional, then the true preamble decodes |
| 2.9 | H-idle: an idle detection schedules only the CONNECT geometry; the best-scoring length replaces at the same start; a clearly stronger one is its own burst (`OUTSCORE_MARGIN`) | the v5_b4 record (a 96-bit geometry decoded early and dropped the detection); stack-sim 2026-11-11 (a rung-6 span suppressed the real rung-7 CONNECT 15 s later) | kept | candidate selection in the idle state; test: both cases |
| 2.10 | H-ceil: in session, only the commanded rung's geometry (`_expected_end_candidates`) | −20 dB coded sessions 0.36× (`crawl_expected_end_2026-10-18.md`) | covered, generalized | §3.1 item 2, the expected-frame decode |
| 2.11 | A detection decodes only the robust candidates (owner 2026-11-11) | a robust preamble's decode running the coherent plan | kept | — |
| 2.12 | The stale-hit check (`_robust_hit_of`): a whole-buffer decode found an older frame and replied into the detected burst | bench 2026-10-24: 7.6 s with both rigs keyed | moot | decodes cover the frame's own span; falsifier 4 |
| 2.13 | The idle window-level acquisition gate (`--acq-gate`, idle only) | CFAR k = 30, ROC at the −8 dB design point ([PRD](prd_acquisition_gate.md)); fading drops decodable bursts below it | covered | the idle coherent detection; falsifier 7 |
| 2.14 | Detected ACK detection (`DackPhy.detect`, with the last coherent CFO since 2026-11-21) | the 20 Hz carrier-offset cliff ([record](../bench_results/refly_dack_cfo_2026-11-21.md)) | kept | an expected frame (§3.1 item 2): the reply shape the turn layer names |

## 3. The energy tracker and what hung off it

| # | mechanism | measured case | verdict | carried by |
|---|---|---|---|---|
| 3.1 | Speculative decode on every carrier drop, over the whole buffer | WS2 §2.5's design (reply at burst end) | retired | the trace: 18-23 such decodes per idle window, 40-67 s CPU ([PRD](prd_frame_driven_receiver_2026-11-22.md) §1) |
| 3.2 | The ramp's second look (`_second_look`, H-ramp) | the calibration ramp blinded the peer's first idle window | moot | the ramp is energy, not a frame, and triggers nothing; test: the s244/s248/s250 idle recordings decode only their CONNECT (falsifier 7) |
| 3.3 | Anti-truncation: the ceiling fires only with the carrier down (T1 part 3) | a burst longer than the window was cut | covered | `Busy` holds the timer while a detected or expected frame is on the air |
| 3.4 | The stuck-carrier bound | FTX-1F under continuous in-band noise: a 3.08 s window ran to the arena | moot | `Busy` comes from detections, capped as Mercury caps a false sync (`ARQ_CHANNEL_DEFER_MAX`) |
| 3.5 | The idle span anchored on the carrier's up-edge (b-wide, `IDLE_EDGE_LEAD_S`, gate 2026-09-17) | the tracker latched up to 1.26 s late under fading | moot | the span comes from the detection's start |
| 3.6 | The carrier's in-band filter and backlog tracking (`_tracker_sos`, `_track_backlog`) | the tracker's own accuracy | retired | — |
| 3.7 | Listen-before-talk's energy | the ramp's LBT, the opening's LBT | kept | `modem/channel_busy`, unchanged |

## 4. Burst ends

| # | mechanism | measured case | verdict | carried by |
|---|---|---|---|---|
| 4.1 | `end_of_turn` on a decoded frame is the authority | §3.4 of WS2 | kept | — |
| 4.2 | The announced count confirms a drop (`expected_burst_frames`) | `expected=1` against an 8-frame burst stopped with 1/8 | covered | frames decoded one by one to the announced length |
| 4.3 | The announced partial end (`announced_end_confirms`, `pending_end`) | a lost handoff frame | kept | past the announced end with no handoff: resolve `announced_end` |
| 4.4 | The partial coherent burst at the ceiling (`extend_partial_burst`) | `RF-bench` 2026-09-30: the tracker lost a −1 dB@4k carrier mid-burst, 4/8 frames, 0 B delivered | covered | the announced length keeps the rest of the burst expected |
| 4.5 | The held resolution: a decode from a partial frame waits for the frame's end | a crawl frame decodes from half its airtime | kept as an invariant | resolution never precedes the decoded frame's on-air end + tail guard; test |
| 4.6 | A train held to its announced end and re-decoded (turn layer) | later blocks arrive after the first decodes | covered | expected frames of the train |
| 4.7 | The announced airtime from the carrier-up edge (`reached_announced`) | v4 | retired | 4.2 |

## 5. Probes, the ceiling and rule 5

| # | mechanism | measured case | verdict | carried by |
|---|---|---|---|---|
| 5.1 | Reply probes: a decode at each reply shape's end (`_reply_shape_ends`) | stack-sim 2026-11-09: −6…−2 dB@4k sessions collapsed with no carrier timing the window | covered | each reply shape is an expected frame (§3.1 item 2) |
| 5.2 | The first-frame probe reading the announced end | −2 dB@4k: the carrier dropped 2-4 times inside rung-10 bursts | covered | the burst's first frame is expected at the reply time |
| 5.3 | Weak-burst probes on a CFAR onset with no latch; masked-carrier probes (the gap line) | a burst too weak to latch; a co-channel carrier masking it | covered | expected-frame decodes need no latch |
| 5.4 | Stuck-carrier probes, the commanded rung first (`stuck_steps`) | a rung-10 burst's latched carrier held to rung 6's 45.8 s | moot | 3.4 |
| 5.5 | Probe headroom and backoff; one slot per rung (`first_slot_only`) | a ~20 s probe under starvation crashed a station; eight probes put a window 19 s behind real time | covered | one decode per expected frame span |
| 5.6 | The ceiling decode over the whole buffer; R5(b)'s whole-buffer fallback on a blind onset | decode anyway when no onset is confident | retired | the new failure mode of PRD §4, falsifiers 6 and 7 |
| 5.7 | The ID ceiling extension (`ceiling_extension`) | stack-sim 2026-11-13 `moderate`: replied 7 s into an ID-led train, a 3.75 s collision | kept | a peer CW ID heard while our timer runs holds it (a `Busy` source that triggers no decode); test: the 2026-11-13 case |
| 5.8 | Rule 5's look after a silent ceiling, robust and coherent halves | stack-sim 2026-11-09/11: recoveries keyed 1.3-13 s into a re-drive that began during a ~7 s ceiling decode | covered | detection never pauses for a decode; falsifier 4 |
| 5.9 | The Chase snapshot / restore around every speculative decode | one look landing twice in an accumulator | covered | each frame decoded once feeds Chase once; test |

## 6. Spans, onsets and measurement

| # | mechanism | measured case | verdict | carried by |
|---|---|---|---|---|
| 6.1 | `localize_onset`, the onset prior at the turnaround, `_onset_is_blind`, `_detected_span`, `_slot_audio`, `_decode_slots` | localization and slot counts inside a window | covered | the span is the detection's or the expectation's; slots from the frame's geometry |
| 6.2 | The SNR guard and the noise reference before the burst (`_snr_guard_s`, `_energy_latency_s`) | `test_streaming_snr_prior_energy`, `test_streaming_snr_short_gap` | kept | the stream before the frame is the noise reference, always available now |
| 6.3 | Whitening fallback armed by a narrowband line in the reply gap | QRM; the fallback is the only whitening that survives (LESSONS) | kept | the line test on the stream before an expected reply |
| 6.4 | The pass plan (anchor, mirror, lean control, S2 fallback) | M7, C1 S2, the bench mirror miss (2026-09-29) | kept | per frame span, `rx_pass_plan` unchanged |
| 6.5 | `_dispatch_burst` order (`test_streaming_rx_dispatch_order`) | — (to read in step 1) | open | step 1 |
| 6.6 | `PollAccounting` counters in the rx record | the instruments every record since September cites | covered | a new counter set: per-frame `decode_lag_s`, detections, expected-span decodes, failed decodes (§3.7 item 5) |

## 7. The station (`RxTurn`) and its flags

| # | mechanism | verdict | carried by |
|---|---|---|---|
| 7.1 | `--continuous-rx` and the idle lookback (2026-10-06); `_idle_empty_prev` | moot, deleted | the engine is continuous |
| 7.2 | `--crawl-detector`, `--crawl-detector-scope` | deleted (always on) | — |
| 7.3 | `--idle-edge-span` | deleted | 3.5 |
| 7.4 | `--scheduled-end` / `FRACTOR_SCHEDULED_END`, `FRACTOR_WEAK_BURST_PROBES`, `FRACTOR_NO_PARTIAL_EXTEND` | deleted | 5.1-5.3, 4.4 |
| 7.5 | `--expected-end-decode`, `--reply-sized-search` | becomes structural; flags deleted | 2.10, §3.1 item 2 |
| 7.6 | `--acq-gate`, `--acq-gate-audit` | open: step 1 decides whether the idle coherent detection replaces it | 2.13 |
| 7.7 | `--whiten-fallback`, `--whiten-fallback-trigger`, `--whiten`, `--t2`, `--known-bits` | kept (decode kernels) | — |
| 7.8 | `FRACTOR_MIRROR_CEILING` | open: step 1 | — |
| 7.9 | The late-reply rule R (H-overlap), measured from the decoded frame's end | kept | `TurnSession`, unchanged |
| 7.10 | Window stamps in the rx record (`_window_stamps`, `key_t0`) | covered | the rx record re-specified per turn: frames with their own on-air instants |

## 8. The simulators

`arq.wallclock_sim`'s robust scheduler, which `arq.protosim` runs every scenario through, already models a receiver
that "closes a listen window at the end of the peer burst it will hear" (`arq/rx_window_model.py`'s own docstring):
the receiver this build makes the deployable. `arq.rx_window_model.TrackerWindowModel` exists to model today's
tracker's shortfalls. Proposed: retire `TrackerWindowModel` by deletion; keep protosim's ideal scheduler as the model
of the new receiver; re-tie it to the station through `scripts/tests/test_deployable_defaults.py`. Stack-sim runs the
real station and needs no change. The owner's call, with the build.

## 9. Open after step 0

6.5 (dispatch order), 7.6 (the acquisition gate flag) and 7.8 (the mirror ceiling switch) are read in step 1. The
research harnesses that drive `StreamingReceiver` (about 20 under `scripts/`) are deleted in step 4 with the receiver;
the few whose instruments the falsifiers need (`run_r_anchor_step0.py` for falsifier 7, the crawl detector calibration)
are ported first.

## 10. Step 1's first risk check: the detector and the span decode on the bench recordings (2026-11-22)

The idle windows of s244, s246, s248, s250 and s251 (`RF-bench` recordings, 50.535 MHz, replayed on the laptop, BLAS
pinned; `~/fractor-bench-data/2026-11-22_bench/f2q/span_probe.py`, `span_probe2.py`), through the station's own build
and `StreamingReceiver.detect_cfar` on half-overlapping 0.5 s sub-windows (k = 30, the shipped localization threshold).

| | result |
|---|---|
| A decode of the CONNECT's own span (3-4.5 s of audio), from the detection or the logged reply time | 5 of 5 decode the CONNECT, 0.13-0.15 s CPU each (today: 5.8 s for the final two whole-buffer decodes, 40-67 s for the window) |
| The detector on the CONNECT | fires on 4 of 5 (CFAR 38-206 within 3 s of it); **s250's +15 dB@4k CONNECT reads 20.5, a miss** |
| The detector elsewhere in the window | 20 or more crossings a window from the peer's drive-calibration ramp and CW ID (CFAR up to 1060), a few on noise (40-50); its cost 0.003 s CPU per second of audio |

The span decode meets the 1.0 s budget with room for a Pi. The Schmidl-Cox detector alone does not serve as the idle
trigger: a tone repeats as a Schmidl-Cox preamble does, so it fires on every ramp step and the ID, and it missed one
strong CONNECT in five. This is falsifier 7's case on the recordings it names, measured before the build: the PRD's
§3.7 reserve (a selective detector) is needed. The incumbents' sync is matched to a known sequence (Mercury's FreeDV
preamble correlator, ARDOP's leader and sync), which a tone does not match. Next: compare two confirmations behind a
low Schmidl-Cox trigger on these recordings, the PN-preamble correlation (`OTALink._fine_timing_pn`) and the
whole-frame known-symbol statistic (`_fine_timing_known`, §3.6 item 1), for misses on the CONNECTs and fires on the
ramp, ID and noise.

## 11. Steps 1-4 as built (2026-11-22, branch `rx/frame-driven`)

**Built** (`arq/streaming_rx.py` `StreamingReceiver._frame_driven_poll`, behind the unchanged `capture_burst` contract):
the coherent detector is Schmidl-Cox at k = 10 on 0.5 s sub-windows hopped by a quarter, each crossing confirmed by the
normalized PN-preamble correlation (ρ ≥ 0.45); the robust detector is the crawl detector, its per-window budget gone;
in session the commanded rung's first frame, its robust frame and each reply shape are decoded where expected; a
detected coherent frame is decoded at each candidate frame end of the plan, shortest first; a first frame that does not
carry the handoff schedules one decode of its burst at the announced end (unannounced: grown a frame at a time while
the decode grows, the caller's count a lower bound); a robust train is re-decoded at its announced end; only detected
frames hold the timer; a silent in-session ceiling looks one longest preamble past itself before the recovery keys.
Frame ends are timed from the acquired start less the acquisition preamble (0.128 s at rung 3) and the lead silence
(0.3 s). `RxTurn` and `arq.wallclock_sim` open every window that follows no key-down of their station where the last
window's search stopped (`gapless_lookback_s`, never before the station's own last key-up). Deleted:
`idle_lookback_s`, `scripts/run_idle_straddle.py`.

**The step-1 replay** (§10's five recordings through the station's `RxTurn`, `f2q/replay_fd.py`): every CONNECT heard
and resolved at its key-down end (−0.04…+0.01 s on the mock clock), 2.9-4.9 s of CPU a window against 40-67 s.

**Tests, step 4 part 1.** Retired (deleted) where the test asserts a mechanism that no longer exists or an A/B arm
reproducing a defect the new loop cannot have: the "today" baselines and the hookless A/B of `test_announced_end*`
(3.3, 5.7); rule 5's ceiling-decode looks (5.8: two in `test_crawl_burst_detector_rx`, one in `test_reply_shapes`);
the ceiling decode of every slot (5.6) and the idle coherent look (5.8) in `test_reply_shapes`; the whole-buffer
fallback A/Bs (5.6: two in `test_crawl_receive_defects`, one in `test_crawl_window_receive`); the partial-burst
extension's A/B (4.4); in `test_streaming_rx`, the energy-edge trap (3.5), the idle back-to-back gap and block-grid
tests (window-scoped receive; the station's gapless rule replaces them, `scripts/tests/test_continuous_rx.py`), the
idle carrier-edge span and Pi-class edge tests (3.5), the whole-buffer fallback (5.6), and the 16-frame undecodable
burst stopped by the caller's count (a hook the station never passes, reachability `announced_count_stop`
`known_dead`); the two dead-burst A/Bs of `scripts/tests/test_idle_dead_burst.py` (3.1); `arq/tests/test_stuck_carrier_bound.py`
(3.4). Adapted where the lesson holds and the assertion named a retired field: the tracker's drop time → the decoded
burst end; `span_anchor == "whole"` → `"frame"`; the empty-air test now asserts no decode at all; per-window ledger
counts → per decode (a detected frame may cost a decode per candidate length); the counters `scheduled_probes`,
`announced_end_resolutions` and `keydown_defers` kept for expected-frame decodes, announced ends and the silent-ceiling
look; the test burst builders announce `burst_len` as the session does; the over-stated count resolves at the
frames' own announced end. New: `arq/tests/test_frame_driven_rx.py` (a tone fires the trigger and buys no decode, the
CONNECT after it is heard at its key-down end; a frame wholly in the lookback is heard).

## 12. What the wall-clock simulator's tests found (2026-11-22)

Running `arq/tests/test_wallclock_sim.py` (the streaming station model, now on the frame-driven receiver) found four
things, each fixed or recorded before the stack-sim campaign:

- **The coherent trigger's own-window median is a poor noise reference.** A rung-0 CONNECT, a short frame padded to
  rung 0's large block, reads as periodic to Schmidl-Cox: CFAR 6.7-7.4 against 53 for a rung-0 DATA frame whose first
  0.15 s of audio is identical (`sim`, +26 dB@4k, CFO 8 Hz). The trigger now also measures the peak against a noise
  reference taken from the stream before the sub-window: the median of the last 16 non-triggering sub-windows'
  metric medians, carried on the link across windows, the quietest median until 4 exist (cell-averaging CFAR with
  leading reference cells). The rung-0-only ladder then delivers bit-exact, but its session's FIRST CONNECT is still
  missed when it is the first sound on the medium (no noise history yet, and the padded payload also misleads the
  acquisition's timing, PN confirmation ρ 0.35); its retry is answered (one timeout). The deployable keys every CONNECT
  on the anchor (rung 3, CFAR 38-1060 on the bench, §10); the A1 rung-0 cells and A2 are strict xfails with this
  reason, the bar unchanged.
- **Coherent frames were resolved 0.25-0.6 s late.** The span decode waited for the key-down end plus the tail guard
  and the resolution waited for it again. A coherent frame is decodable at its modulated end (its key-down end less the
  0.1 s tail silence), so it is decoded there plus 0.05 s and resolved at the key-down end plus 0.05 s; robust frames
  keep the 0.25 s guard. The field configuration's median cycle went 4.99 → 4.93 s and its span 29.60 → 28.21 s
  (`sim`, the pins now "never slower").
- **The detect CPU budget had been dropped** (audit 2.1 said kept); restored. A machine that cannot keep up skips
  sub-windows rather than fall behind.
- **The simulator priced a detect pass at a full-window cost.** Measured on one machine in one session (M2 Max,
  process time, BLAS pinned): a 0.5 s sub-window pass 0.820 ms against a 12.1 ms one-slot rung-3 decode, ratio 0.068,
  consistent with the 2026-09-14 sub-window ratio (0.054); the model used 0.2488. `DETECT_PASS_RATIO` now carries the
  measurement; the field configuration's keep-up margin at cpu 1 is 23.3× (was 5.7×), the Pi-class (cpu 10) test keeps
  up, and the overflow test moves to cpu 12 to reach its subject.
- **The idle blind gap is closed.** `test_sim_first_connect_landing_in_the_idle_blind_gap_is_accepted`, a strict xfail
  since the bench diagnosis of 2026-09-14, now passes; its companion that reproduced the repeated misses is retired,
  and the blind gap after a silent ceiling is the station's post-decode work alone (no localization, no decode).

## 13. What the stack-sim campaign found, and step 4 part 2 (2026-11-22)

**The PN confirmation missed a decodable opening near rung 3's floor** (defect, `stack-sim` F_wgn0_s1, WGN
−1.25 dB@4k; falsifier 3 fired on that cell, 0.908× main, and on WGN −3.25 dB@4k, 0.945×). The trigger fired on
the opening CONNECT (CFAR 109), but the bare acquisition locked its start 26.2 ms early, where the PN correlation
read 0.273, what noise reads (0.24–0.26), against 0.734 at the decoded start. The CONNECT went unconfirmed, the
initiator timed out and the session opened on robust rung 7, 11 s late. The span decode survives the same
acquisition by timing on every known symbol (`_fine_timing_known`); the confirmation now searches the PN over
±0.1 s around the acquired start (a quarter-symbol grid, then every sample around its best). Replayed: confirmed at
0.735 and heard at 5.10 s (main 5.20 s); noise triggers top out at 0.28; the eleven bench idle windows (s241–s251)
hear every CONNECT at the same instant as before, at 3.5–7.6 s CPU a window against 3.1–6.0 s (laptop, under the
campaign's load). Commit `2339fb4`, with a test that forces the acquisition 26 ms early (old code 0.239, fails).

**Step 4 part 2: the old loop deleted.** `_poll_for_burst_end` and the 24 methods reachable only from it or from
retired research harnesses, found by a call-graph walk from the deployable's roots (the station, the simulators)
over the module's own code, docstrings excluded: onset localization, the whole-buffer decode and its dead-burst
second look, the carrier-edge spans, the stuck-carrier bound, rule 5's helpers, the overflow dump (1.4). With them
the constructor's dead A/B switches, `FRACTOR_WEAK_BURST_PROBES` and `FRACTOR_NO_PARTIAL_EXTEND` (7.4),
`--idle-edge-span` (7.3) and its reachability row, the per-window crawl budget, and five harnesses whose subject is
retired. `arq/streaming_rx.py` 3438 → about 2140 lines. Kept: `_CarrierTracker`, whose constants
`arq.wallclock_sim`'s tracker window model reads (it goes with that model, an owner call, §8), and
`PollAccounting.cost_s`, the cost model's ledger. Fifteen tests retired with their subject; four ported where the
lesson holds (the detected-ACK crash, the slow ceiling decode, Chase's no-double-feed on the loop's own speculative
span decodes, the dead-burst and decode-stall CONNECTs). Not done, and not mine to do: 7.2, 7.4's `--scheduled-end` and
7.5. The flag audit of 2026-10-21 (`prd_flag_audit_2026-10-21.md`) recorded keeping the `--no-` forms of
`--crawl-detector`, `--scheduled-end`, `--expected-end-decode` and `--reply-sized-search` as kill switches, and each
still switches live behaviour; deleting them is an owner call. `--idle-edge-span` was on that list too and is
deleted here, because the mechanism it switched no longer exists.

## 14. Falsifier 8's close-out against the candidate (2026-11-23 night)

Every row above read against `rx/frame-driven-step11` (at the overflow fix of this section): the test that covers it on
the candidate, or the stated reason its case cannot occur. Tests named by function live in `arq/tests/` unless a path
is given. **One row stays open (5.5)**, so falsifier 8 does not yet pass; the owner calls of §8 and §13 are listed, not
counted as open.

| # | test on the candidate, or the reason |
|---|---|
| 1.1 | `test_streaming_buffer_does_not_grow_by_copy` |
| 1.2 | `test_a_stalled_read_is_decoded_as_a_backlog` (new, both shapes) and `test_an_overflow_past_the_ceiling_resolves_instead_of_raising`. Writing the test found two defects, fixed: a read crossing the ceiling and the arena at once raised (the ceiling judged by the loop's look at the clock before the read), and an overflow past the ceiling resolved without decoding what it kept (the owner's 2026-10-21 GO reads "keep what fits, decode it") |
| 1.3 | `test_frozen_clock_poll_exhaustion_raises_not_truncates`; `test_streaming_buffer_refuses_to_exceed_its_span_cap` (a backend handing back more audio than time passed still raises) |
| 1.4 | retired: its crash class is 1.2's overflow resolution |
| 1.5 | capture layer unchanged: `test_tracker_inband.py`, `test_receiver_commanded_rate.py`, `scripts/tests/test_continuous_rx.py` |
| 2.1 | `test_wallclock_sim.py` (the Pi-class keep-up and the restored detect budget, §12); its CPU is falsifier 5 |
| 2.2 | `test_crawl_burst_detector_rx.py`, the detector unchanged |
| 2.3 | `test_tones_fire_the_trigger_but_buy_no_decode_and_the_connect_after_them_is_heard`, `test_a_late_reply_detected_skips_its_expected_decode_and_is_heard`, `test_a_candidate_decode_tries_only_the_rungs_whose_frame_fits_its_span` |
| 2.4, 2.5 | the per-window budget is gone (§11); the schedule cap bounds pending decodes only (entries leave when decoded), so noise decoded earlier cannot refuse a later burst: `test_the_per_window_decode_cap_holds` |
| 2.6, 2.7 | `test_a_re_crossing_of_any_length_is_suppressed_and_never_walks_the_decode` (the decode stays at the first detection's end) |
| 2.8 | `test_a_refinement_of_a_detection_decoded_too_early_gets_its_own_decode` |
| 2.9 | `test_a_clearly_stronger_detection_inside_a_weak_scheduled_span_is_its_own_burst`, `test_an_idle_window_resolves_a_tiered_connect_at_its_end` |
| 2.10 | `test_crawl_window_receive.py` (`test_the_commanded_floor_holds_one_frame_of_the_commanded_rung_and_is_idle_inert`, `test_a_silent_window_after_commanding_rung_7_waits_for_a_rung_7_frame`) |
| 2.11 | `test_a_robust_only_decode_runs_no_coherent_pass` |
| 2.12 | `test_a_detected_burst_is_not_resolved_on_a_frame_keyed_before_it`; falsifier 4 |
| 2.13 | `test_tones_fire_…`, `test_the_confirmation_finds_the_preamble_when_the_acquisition_lands_early`; falsifier 7 |
| 2.14 | `test_reply_shapes.py` (`test_a_detected_ack_ends_at_its_known_end`, `test_a_detected_ack_ends_the_window_while_a_robust_burst_is_scheduled`), `test_the_measured_reply_start_times_the_detected_ack_decode` |
| 3.1, 3.6, 4.7 | retired with their subject (the trace, §11) |
| 3.2 | the ramp's tones: `test_tones_fire_…`; the recordings themselves replayed at step 1 (§11), every CONNECT heard |
| 3.3 | `test_mid_burst_deep_fade_does_not_truncate_the_burst`, `test_mid_burst_fade_does_not_truncate_at_the_cold_start_ceiling` |
| 3.4, 5.4 | moot: only detections hold the timer, and a false one releases at its computed end: `test_a_false_detection_releases_at_its_computed_end_and_never_shortens_the_ceiling` |
| 3.5 | moot: the span starts at the detection's acquired start (no carrier edge exists) |
| 3.7 | `test_listen_before_talk.py`, `modem/tests/test_channel_occupancy.py` |
| 4.1 | `test_long_rung5_burst_resolves_on_its_handoff_at_carrier_drop`, `test_crossing_burst_at_a_faster_previous_rung_resolves_on_its_handoff` |
| 4.2 | `test_a_collapsed_announced_count_cannot_truncate_a_burst`, `test_announced_count_is_never_slower_than_the_carrier_drop` |
| 4.3 | `test_announced_end.py` |
| 4.4 | `test_failure_mid_burst_frame_loss_decodes_the_frames_that_arrived` |
| 4.5 | `test_an_in_session_crawl_burst_resolves_at_its_end_not_the_ceiling` and `test_an_idle_robust_connect_resolves_at_the_connects_end` (resolution 0 to tail guard + 0.25 s after the frame's end, never before) |
| 4.6 | `test_robust_trains.py` |
| 5.1 | `test_the_reply_shapes_are_the_detected_ack_lengths_of_the_rungs_the_window_decodes`, `test_a_robust_windows_reply_shapes_include_the_anchors_control_frame` |
| 5.2 | `test_a_burst_the_tracker_latches_is_probed_once_and_still_ends_at_its_end`, `test_an_on_time_burst_whose_first_frame_the_detector_missed_keeps_its_expected_decode` |
| 5.3 | `test_announced_end.py` (the weak burst), `test_whiten_fallback.py` (the gap line) |
| **5.5** | **open.** The case it names ("eight probes put a window 19 s behind real time") occurs on the candidate: on stack-sim mpg10 s3 failed reply-shape decodes are 41 of one station's 52 failed span decodes (239 s of its 258 s receive CPU; main 55.7 s on the same seed), and silent windows overran their ceilings by 10-60 s on six fading cells. Part fixed: a confirmed frame is no longer starved behind them (`test_behind_real_time_a_confirmed_frame_is_decoded_before_stale_speculative_spans`, `a2976b0`). The overrun itself is the plan's B3 (a PRD, the owner's gate) |
| 5.6 | retired: falsifiers 6 and 7 |
| 5.7 | `test_announced_end_after_id.py`, `scripts/tests/test_station_cw_id.py` |
| 5.8 | `test_a_lingering_window_does_not_look_past_its_ceiling`; falsifier 4 |
| 5.9 | `test_speculative_decode_does_not_double_feed_chase` |
| 6.1 | `test_receiver_slot_count_covers_every_frame_a_burst_carries`, `test_every_pass_rung_gets_slots_for_every_frame_its_burst_carries` |
| 6.2 | `test_streaming_snr_prior_energy.py`, `test_streaming_snr_short_gap.py`; the in-burst fallback `test_link_inburst_snr.py`, `modem/tests/test_inburst_snr_coherent.py` |
| 6.3 | `test_whiten_fallback.py` |
| 6.4 | `test_receive_sizes_each_pass_at_its_own_rung` |
| 6.5 | was open at step 0: `test_streaming_rx_dispatch_order.py` (`test_streaming_dispatch_matches_the_station_across_the_block_boundary`) |
| 6.6 | `test_parity_ledger_counts_one_detect_per_poll_and_one_decode_per_frame`, `test_poll_accounting_cost_is_detect_polls_times_detect_plus_decode_frames_times_decode`, `test_cpu_model_streaming_cost_matches_the_ledger_composition` |
| 7.1, 7.3 | deleted (§13) |
| 7.2, 7.4, 7.5 | the `--no-` kill switches the 2026-10-21 flag audit kept; deleting them is the owner's (§13) |
| 7.6 | was open: `--acq-gate` is opt-in (default off); it gates idle span decodes only when an operator sets it, and by default the idle detection's PN confirmation gates (falsifier 7). Deletion with the flag audit, the owner's |
| 7.7 | decode kernels, unchanged |
| 7.8 | was open: `FRACTOR_MIRROR_CEILING` is default-on; its mechanism is `test_the_commanded_floor_holds_the_mirror_rungs_frame_too`; the env kill switch with the flag audit, the owner's |
| 7.9 | `TurnSession` unchanged (`test_turn.py`, `test_turn_layer.py`) |
| 7.10 | `scripts/tests/test_continuous_rx.py` |
| §8 | `TrackerWindowModel`'s retirement: the owner's call, unchanged |
