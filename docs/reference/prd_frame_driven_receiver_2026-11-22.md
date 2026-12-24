# PRD — a frame-driven receiver (BACKLOG 2q, H-rx)

**Status: Approved 2026-11-22 as written (owner GO, after two reviews: §3.6 and §3.7; [DECISIONS](../DECISIONS.md)); building on branch `rx/frame-driven`, step 0 first. Main and the bench stay on today's receiver until falsifiers 1–8 hold.** Verification so far: the bench, step 4 ([record](../bench_results/frame_driven_bench_2026-11-22.md)) and step 5 with leg B's lost replies and their fix ([record](../bench_results/frame_driven_bench_step5_2026-11-22.md)); coherent presence, falsifier 7 ([record](../bench_results/frame_driven_presence_2026-11-22.md)); stack-sim, step 4 ([record](../bench_results/frame_driven_stacksim_2026-11-22.md)); the night's follow-ups: the span fix on two seeds, falsifier 3 on step 5, the bench's turnaround on stack-sim, the Pi 5 in the loop ([record](../bench_results/frame_driven_followups_2026-11-23.md)); those stack-sim records re-read for validity, most verdicts resting on void runs ([record](../bench_results/frame_driven_validity_2026-11-23.md)); step 6's leg B re-flown, 4 of 4 delivered but the step-5 control delivered too, so no evidence either way ([record](../bench_results/frame_driven_bench_step6_2026-11-23.md)). Steps 7–9 on stack-sim: step 9 holds falsifier 6 and falsifier 3's mean, fires falsifier 3's per-cell clause on five cells and falsifier 5 on 17 of 22; not proposed for merge ([record](../bench_results/frame_driven_steps7_9_2026-11-23.md)). The afternoon: a differential harness, steps 10 and 10b (the decode budget), and one-seed per-cell comparisons shown to measure fade luck (paired multi-seed: 10b 1.19 / 1.03 median on mpg10 / mpg15) ([record](../bench_results/frame_driven_harness_step10_2026-11-23.md)). **The scorecard and the completion plan: [plan](frame_driven_completion_plan_2026-11-23.md)** (adopted 2026-11-23).
(after the incumbent research, [DECISIONS](../DECISIONS.md)): the target architecture below, built in one change on a
branch ("big-bang rewrite now"), not in stages. Supersedes [prd_opening_gapless_2026-11-22.md](prd_opening_gapless_2026-11-22.md)
(branch `fix/2q-deferred-lookback`, never merged). Reverses one choice of [prd_streaming_receive.md](prd_streaming_receive.md)
§2.5 (the carrier-drop hint and the whole-buffer fallback, R5(b)).

## 1. The problem, measured

- **Every bench session loses its first CONNECT** (30 of 30, 2026-11-21/22, `RF-bench`,
  [record](../bench_results/opening_gapless_2026-11-22.md)); the opening costs 104–222 s, or 616–900 s when it falls to
  rung 6, and s236 lost its session.
- **The coherent idle decode is about ten times slower than any incumbent's.** A rung-3 CONNECT resolved 4.9–20.0 s
  after it ended (median 9.5 s, 28 sessions); a robust rung-7 CONNECT 0.6–0.9 s (4 sessions). The initiator listens
  5.13 s after its 1.99 s CONNECT. PACTOR, VARA, ARDOP and Mercury decode inside 0.17–1.0 s of a frame's end and size
  the caller's wait from that ([prior art](prior_art_arq.md), "How fast the incumbents answer").
- **Why, traced 2026-11-22** (the idle windows of s244, s248, s250 replayed through the station's own
  `RxTurn.receive_streaming`, every `_decode_span` timed with `process_time`, laptop, BLAS pinned;
  `~/fractor-bench-data/2026-11-22_bench/f2q/trace_idle.py`): before the CONNECT arrives the idle window runs 18–23
  decodes, each over the whole buffer so far (31 → 72 s of audio), at 1.0–5.7 s CPU each; 40.6–67.0 s of decode CPU
  for one 66–72 s window. Each is triggered by an energy event (`_poll_for_burst_end`'s carrier-drop speculative
  decode and `_second_look`), here the peer's drive-calibration ramp and CW ID, none of which is a Fractor frame. The
  poll loop falls behind real time by the decodes it runs, so the CONNECT's end is reached seconds late, and then
  decoded twice more (5.8 s). On a Pi at about 4× this CPU the window would not keep up at all.
- **The window's edges keep producing defects.** Since 2026-10-06 the station has carried an idle lookback, the crawl
  detector's per-window decode budget (and its deafness when noise spends it, 2l), H-idle's narrowing, S-span's
  overflow resolution, reply probes and the stuck-carrier bound, rule 5's deferred silent ceiling (overrun median
  15 s), the held resolution, the ID ceiling extension, and today's deferred lookback. Each was a measured fix to a
  window edge; none of the incumbents has the edges.

## 2. Research — the baseline

From [prior_art_arq.md](prior_art_arq.md): "Receive planes — what Mercury decodes in every window" (2026-10-17),
"Receive while waiting or decoding — ARDOP never stops listening except to transmit" and "How fast the incumbents
answer, and what their timers assume" (both 2026-11-22).

- **ARDOP:** one demodulator fed every capture block in any protocol state; capture stops only to transmit and
  restarts at key-up with the demodulator searching for a leader.
- **Mercury:** every audio chunk is teed to always-on decoders; a decoder demodulates only after its preamble
  correlator syncs, so silence costs the correlator, not the LDPC decoder; each mode has a decode allowance written
  into the timers (`D_OFDM_MS 1000`, `D_MFSK_MS 4500`); a CALL is held while a decoder holds sync on an arriving frame.
- **PACTOR / VARA:** decode inside a fixed cycle (0.17 s idle of 1.25 s; an ACK every ~6 s after a 5.225 s frame).

The baseline copied is Mercury's shape on ARDOP's capture rule: detection always on, decoding per detected frame, a
stated decode budget, capture blind only while we key.

## 3. Solution

### 3.1 The receive engine

One `RxEngine` per station, fed every capture block between our own key-downs (ARDOP's rule; our key-down and its PTT
tail are never searched, so we never decode ourselves).

1. **Detection, every block.** The coherent family's shared preamble detector and the robust family's split-baud
   preamble correlators (the crawl burst detector, already incremental) run on the stream. The detected-ACK
   correlator runs where the session expects one. A detection carries its start, metric and candidate geometries.
   Energy is no longer a decode trigger; the channel-busy energy detector stays as listen-before-talk's input.
   **The preamble alone cannot be the coherent presence decision:** the Schmidl-Cox CFAR gate, measured as one, skips
   2.9–6.4% of the rung-3 frames the ungated receiver decodes on `moderate` at −2…+2 dB@4k (`passband-sim`,
   [record](../bench_results/r_anchor_gate_2026-10-17.md); LESSONS "Gating the anchor on the CFAR gate"), because a
   0.128 s preamble in a fade hides a frame its interleaved payload survives, and no threshold separates them: under
   fading, decodable bursts read CFAR 23.5–25.4 against a noise maximum of 27.7 ([gate PRD](prd_acquisition_gate.md)
   §v3). So detection is not the only route to a decode (§3.7):
2. **Expected frames are decoded where they are expected, detected or not.** In a session the station knows when the
   peer's reply should start (the turn's reply time), on which rung (the commanded one, the plan's passes), and, once
   its first frame decodes, how long the burst is (the frames announce it). The engine decodes each expected frame's
   span at its end whatever the detectors say: the repository's rule that the receiver is the gate, not the
   correlator, and the in-session expected-end decode H-ceil already ships for the robust family. Detectors serve the
   frames nobody expects: an idle CONNECT, where a miss costs one bounded CONNECT retry, and a recovery.
3. **One decode per detected frame, over that frame's span.** At the candidate's computed end (preamble + payload +
   tail, the emitter's own counts) the frame's span alone is decoded on the receive plan's passes (the commanded
   rungs, the mirror, the anchor, the lean control rung: `AdaptiveLink.rx_pass_plan`, unchanged). A coherent burst is
   decoded frame by frame as each completes; its frames' announced length gives the burst end after the first. A
   miss costs that span's decode, so a false detection costs one frame's decode, not a window's.
4. **Events out:** `FrameHeard` (frames, measurement, rung, start, end, `end_of_turn`), `Busy` (a detection whose
   frame has not ended: the peer is keyed), `Idle`.

### 3.2 The station loop

The `RxTurn` window becomes a timer over the stream. After our key-up the loop waits for events until a frame with
`end_of_turn` (or the announced end) resolves the turn, or the turn's timer (`TurnAction.listen_s`, from our key-up as
today) expires with no `Busy` outstanding; a `Busy` holds the timer until its frame resolves (Mercury's sync hold; the
anti-truncation rule of WS2 without a capture scope). An idle station waits on the same events with no timer.
`TurnSession` (ingest, advance, the late-reply rule, rule 5's look) keeps its contract: it is fed the same decoded
frames and the same resolution instants, measured from the frames rather than from a window.

### 3.3 Decode budget

Stated per family, measured and logged per frame (`decode_lag_s`: resolution minus frame end): coherent and robust
frames ≤ 1.0 s on the bench machines (Mercury's OFDM allowance). The Pi's budget is set once one is measured (8b).

### 3.4 Unchanged

The wire (no frame, field or timing change), the decode kernels (`AdaptiveLink.receive` on a span, the robust
receive, Chase, whitening), `TurnSession` and its timers, rate control, the turn layer's rules,
the capture backend's history ring and dead-input checks. One variable: the initiator's 5.13 s wait is not touched
here; whether it should be is a later question once F1 holds.

### 3.5 Retired by deletion

`StreamingReceiver`'s poll loop and everything that exists for a window's edges: the carrier tracker as a decode
trigger, speculative decodes, the second look, the whole-buffer ceiling decode and R5(b)'s fallback, reply probes and
the stuck-carrier bound, the crawl schedule's per-window budget, held resolutions, the idle and deferred lookbacks,
the capture arena and its overflow resolution, the ID ceiling extension; the tests and research harnesses written
for them (about 23 test files and 20 scripts reference the receiver today). Step 0 below lists each with its lesson.

### 3.6 A notch better than the baseline (review 2026-11-22; verdicts in §3.7)

An independent review (Fable, read-only, citations checked against the repository the same day) asked what would
make the frame-driven receiver better than the incumbents', within the frozen wire. Five candidates, ranked; every gain
is a hypothesis until its falsifier runs.

| # | the incumbent baseline | the improvement | why better | cost | fit |
|---|---|---|---|---|---|
| 1 | ARDOP and Mercury sync on the leader or preamble only | **Detect on the whole frame's known symbols:** a streaming detector on the statistic `OTALink._fine_timing_known` / `_timing_score` already compute (coherent within each pilot run, non-coherent across runs), one template per pilot geometry (`rate_control._turbo` 120/20/48, `_turbo_good` 60/12/96), firing at the frame's end; Schmidl-Cox stays the early `Busy` source | 48 looks at the channel instead of one, so detection misses fall with the decoder's; the same statistic already fixed two preamble-in-a-fade defects (gate 11's timing; the CFO-wrap scan, 13 won / 0 lost over 97 knee cells, `passband-sim`) | standing CPU (estimated, not measured); an idle CFO grid over ±150 Hz, kept coarse and detection-only (LESSONS: a full frequency search in acquisition is a dead end) | inside: the engine's core |
| 2 | one sync decision starts a decode and holds a CALL (Mercury) | **Two thresholds, priced on today's costs:** a low one schedules one frame-span decode, a high or confirmed one raises `Busy`; `FALSE_ALARM_PER_S` (1/6000, set when a crossing bought six whole-buffer decodes) and the coherent k re-derived from the new costs; a lower decode threshold where the turn layer expects a reply | a false alarm now costs one frame's decode, not a window's, while a false `Busy` holds our key-down; at the measured coherent rate (0.75% per 0.5 s sub-window on noise, `passband-sim`, [record](../bench_results/sp3_turbo_budget_2026-11-13.md)) one threshold would stall turns | two calibrated constants per detector; more false decodes on a Pi | the split inside, the re-priced constants after |
| 3 | a fixed decode allowance per mode (Mercury `D_OFDM_MS 1000`); one decode | **Spend the budget:** the 1.0 s is a deadline the engine schedules against; plan passes in parallel, then rescues in order of measured yield per CPU-second (lead-list sweep, robust DD retry, whitening fallback, more turbo passes), SP-3's CPU-seconds pricing as the ledger | a frame-span rescue costs tens of milliseconds on the laptop where a whole-window one cost seconds of reply latency; the kernels run 22–97× real time coherent, 88–235× robust (`passband-sim`, `RESULTS.md` "The real-time envelope") | bimodal decode lag; a scheduler; on a Pi the ladder may not pass its first rung | the deadline interface inside, the rescues after |
| 4 | ARDOP's one pipeline leader-to-symbols; PACTOR tracks the peer across the session | **One front end shared by detector and decoder, with the session as a prior:** the detection carries the streaming matched filter, timing and CFO into the decode; the peer's CFO and clock from earlier frames seed it; the full search only on a CRC failure | the front end was 4.7 of 8.5 s CPU on a 190 s window, two of its four calls repeats (`stack-sim`, `OTALink._gate_and_acquire`); the Pi's lever (G4) | a stale prior (2p's key-down drift, a retune) needs the fallback; `OTALink`'s acquisition API refactored | the `Detection` interface inside, the prior after |
| 5 | rate control closes on delivery; "heard, not decoded" unused as far as is known | **`FrameMissed`:** a verified detection whose CRC failed, so the turn layer can tell "the peer keyed and I lost it" from "the peer never answered" | the stop-and-wait ambiguity and the fade cliff (a failed frame carries no reading today, `arq/turn.py`) | changes behaviour once consumed (its own gate); no level estimate at first (S-agc dead end) | the event inside, its consumers after |

Considered and rejected: a frame-type header (P-hdr dead end, and a wire change); a longer or shorter preamble (P11,
frozen wire); soft bits of failed frames for Chase or IR (A6, IR-HARQ, H3b); a noise-floor or LLR presence test (gate 12,
gate 11); always-on whitening (2026-10-03/04); a synchronous cycle (`design.md` §4b); decoding before a codeword's
last symbols (no measurement, and the lag it would save is already small).

Not verified by the review: item 1's streaming cost; codec2's postamble and MIL-STD-188-110C late entry as further
baselines (from memory); which rungs share each pilot geometry (two config builders read, not the ladder table).

### 3.7 Review of the review: what survives (2026-11-22, owner: "we don't want to over-engineer")

The test applied to each item: does a mechanism this repository already has, or one the incumbents have proven, cover
the measured case, and does the item have a consumer in this build (CLAUDE.md: reachability means "called")?

| # | verdict | why |
|---|---|---|
| 1 | **Not built; held in reserve** | §3.1 item 2 covers the measured case: the 2.9–6.4% were in-session frames, which are now decoded where they are expected, detected or not. The idle case costs one bounded CONNECT retry, as today. A streaming whole-frame detector with a CFO grid is new DSP with an unmeasured standing cost; it is built only if falsifier 7 fires on this design |
| 2 | **Not built** | One threshold per detector, and Mercury's bound on a false `Busy`: it is released as soon as its frame-span decode fails and capped as `ARQ_CHANNEL_DEFER_MAX` caps Mercury's (then key regardless). A false alarm then costs one frame's decode and at most one frame's hold. Re-pricing the constants waits for a measurement that shows a need |
| 3 | **Not built** | The rescues (lead-list sweep, DD retry, whitening fallback) already run inside `AdaptiveLink.receive`, so they run on the frame's span unchanged. A scheduler ordering them by yield has no measured need; `decode_lag_s` (§3.3) is the instrument that would show one |
| 4 | **Not built** | Decoding a frame's span instead of a window shrinks the front end's cost by the same ratio, the CPU case it was proposed for. The session prior changes decode behaviour and belongs to the Pi port, profiled there |
| 5 | **Logged, not an event** | An event with no consumer is unreachable code. Each detection whose decode failed is written to the rx record instead (start, end, rung tried): field evidence for 8a, and the measurement a later `FrameMissed` PRD would start from |

What survives is §3.1 item 2, and it is the notch: ARDOP's continuous detection together with PACTOR's knowledge of
where the next frame sits, without PACTOR's fixed cycle. The prior-art file shows no incumbent doing both; PACTOR
needs no detector and ARDOP and Mercury wait on their sync.

## 4. Cost side

- **CPU:** detection becomes a standing cost on every block (Mercury: the idle search was "~90 % of RX CPU", fixed by a
  thread per decoder), against today's decode cost of ~0.6–0.9 s CPU per second of an idle window with traffic on
  it. Measured, not assumed (F5).
- **Evidence:** the receiver's tests, the window-model sim and the research harnesses are rewritten or deleted;
  `arq.wallclock_sim` / `rx_window_model` model today's window and must be re-modelled or retired (protosim's
  receive model asserts against the implementation; the owner's call in step 0). Stack-sim runs the real station, so
  it carries over unchanged as the evaluator.
- **Risk:** one change touches the station's receive path end to end. It is built on a branch; main and the bench
  stay on today's receiver until every falsifier holds.
- **New failure modes:** an unexpected frame whose preamble no detector fires on (an idle CONNECT in a fade, a
  recovery the turn did not predict) is never decoded, where today R5(b)'s whole-buffer decode can still find it; an
  expected frame arriving well off its expected time is found only by detection. Measured by falsifiers 6 and 7 on the
  weak and fading cells, where that fallback earned its place.
- **Forecloses:** nothing on the wire. The Pi port gets a per-frame cost to budget instead of a per-window one.

## 5. Review — falsifiers, written before any build

Main is the station at the branch point. Stack-sim cells in dB@3k; `RF-bench` on the dummy loads at 50.535 MHz
PKTUSB (IC-7300 35 W, FTX-1F 5 W), both stations on the branch.

1. **Decode lag (`RF-bench`):** wrong if over ten 20 kB sessions (five each way) the median `decode_lag_s` of any
   frame family (coherent, robust) exceeds 1.0 s, or its 95th percentile exceeds 2.0 s.
2. **The opening (`RF-bench`, the same sessions):** wrong if fewer than 9 of 10 connect on the first CONNECT, or the
   median opening exceeds 30 s (2026-11-21/22: 0 of 30, 104–222 s).
3. **Regression (`stack-sim`):** ~~the regression set and the parity grid's cells, two seeds, with main run twice on the
   same day for its own spread. Wrong if any cell is not bit-exact, the geometric-mean goodput is below 0.97× main,
   or any cell falls below main's own lower run on that cell by more than 5%.~~ **Re-registered 2026-11-23 (owner),
   before the next grid is read:** the regression set's cells, six seeds each, the candidate and main run back to back
   per seed on one machine at matched power. Wrong if any run is not bit-exact, the geometric mean of the paired
   candidate/main goodput ratios over every pair is below 0.97, or any cell's median paired ratio is below 0.95. (A
   single seed moves 20–41% on a timing shift alone, main included, so a one-seed per-cell reading measured fade luck:
   [record](../bench_results/frame_driven_harness_step10_2026-11-23.md).)
4. **Ourselves (`stack-sim`, `RF-bench`):** wrong if any frame is decoded from the station's own key-down, or any
   key-down overlaps the peer's by more than 1 s outside a recovery the turn layer names.
5. **CPU (`stack-sim`, `process_time`, pinned):** wrong if receive CPU per second of audio exceeds main's on the same
   cells, idle or in session.
6. **The weak and the faded (`stack-sim`):** the deep cells (−15 and −20 dB, 3 kB) and the 16-cell fading campaign.
   Wrong if any cell fails to deliver, or a deep cell's time exceeds 1.1× main.
7. **Coherent presence (`passband-sim`, the R-anchor leg-2 instrument `scripts/run_r_anchor_step0.py`):** rung 3,
   T/2, `good` and `moderate`, −2…+12 dB@4k, 256 blocks a cell. Wrong if the engine (expected-span decodes and detections
   together) misses more than 1% of the frames the ungated receiver decodes in any cell at or above the floor (the bar the CFAR gate failed), fires more
   than once an hour on 40 h of AWGN, or fires on the s244/s248/s250 idle recordings anywhere but their CONNECT.
8. **The lessons:** wrong (not mergeable) if any mechanism in step 0's table has neither a test in the new design that
   covers its measured case nor a stated reason it cannot occur.

## 6. Plan, on branch `rx/frame-driven`

0. **Audit:** every branch of `_poll_for_burst_end` and its helpers, with the measured case it was added for (record
   or commit) and where §3 covers it; the wall-clock sim's fate. Returned to the owner with the build.
   **Done 2026-11-22:** [the audit](rx_frame_driven_audit_2026-11-22.md), 58 rows; three items left for step 1, and
   the simulators' proposal (retire `TrackerWindowModel`, keep protosim's ideal scheduler) for the owner.
1. **Engine:** detectors on a capture, frame-span decode, events; numerical tests on known-good inputs, the bench
   recordings first (s250's idle window must yield its CONNECT within the budget, and nothing from the ramp or ID).
2. **Station loop on events;** the turn layer fed from frames; `--dry-run` and the mock loopback pass.
3. **Stack-sim** falsifiers 3–6.
4. **Delete** the old receiver, its tests and harnesses; reachability and the blast radius green.
5. **Bench** falsifiers 1, 2 and 4.
6. **Merge** on the owner's GO with the record.

## 7. Gate

The owner's go/no-go on §3–§6 as written. No default-on switch: the merge replaces the receiver.
