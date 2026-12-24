# PRD — WS2: streaming receive (the turn-timing rebuild)

**Status:** **WS2 COMPLETE (2026-08-29)** — all stages 2.3–2.6 landed; §6b is the completion
summary. Reviewed 2026-08-29 — **approve-with-changes applied** (Fable adversarial review;
verdict + change log in §8). Owner: pre-authorized to proceed through the WS2→WS4 cycle
2026-08-29 ("keep going with WS2, 3 and 4"). Gate record: §8. **[gated, XL]**

**One-line:** Replace the blocking record-full-window / decode / reply loop with a
continuous ring-buffer capture whose Schmidl-Cox detector triggers decode as bursts arrive
and replies at burst end — the structure ARDOP and VARA already ship — so the sender's
listen window can contain the peer's reply and the field cadence collapses from ~8.4 s to
the per-rung §6 targets (≤3 s full cycle at burst 1 on rungs 0–1; the anchor is
airtime-bound at 3.23 s pre-WS4, §4). This is the real fix for review finding **T1**; no
window arithmetic can reach it (`todo_from_review_2026-08-29.md` WS2,
`adversarial_review_2026-08-29.md`).

**Stance:** proven, but better (`CLAUDE.md`). The baseline copied is ARDOP's IRS behaviour —
continuous receive, decode on leader detect, reply when the burst ends
(`prior_art_arq.md`). The improvement is that the detector already exists as a measured,
calibrated instrument (`_detect` + the CFAR gate, `prd_acquisition_gate.md`) rather than a
hand-tuned squelch, and the design is proven on a wall-clock-faithful simulator
(`arq/wallclock_sim.py`) before it flies.

**Scope discipline:** WS2 changes **when** things happen (the I/O and timing model), never
**what** the state machine decides. Every `TurnSession` semantic — M7 control-at-anchor, M8
verbatim replay, SACK no-renege, the `_ack_synced` safe point, `TurnAction.built_k`, session
hygiene — is preserved verbatim; §3.6 maps each onto the new timing. `TurnSession` is a pure
state machine with no clock (`arq/turn.py` module docstring); WS2 keeps it that way.

---

## 1. Problem statement — T1, as the wall-clock instrument measures it

The 2026-08-29 review's structural discovery: the turn-timing layer shipped **untested**
because no harness consumed `TurnAction.listen_s`. The old sim (`arq/two_station_sim.py`,
`scripts/run_station_sim.py`) hands bursts across atemporally — it never models wall-clock,
so the sender's listen window, the receiver's blocking full-window record, PTT turnaround
and decode latency are all invisible. The 5/5 sim gate was structurally blind to three
confirmed blockers that are one family (`adversarial_review_2026-08-29.md` T1).

The mechanism, in the field configuration (anchor **rung 8**, **1.3167 s/frame**):

1. **The sender's listen window structurally cannot contain the peer's reply.** The
   receiver records its *full* derived window before decoding (`station_v0_03.live()` line
   468 → `radio/hardware.py:128` — `sd.rec(n); sd.wait()`, fixed length, no early exit),
   *then* decodes, *then* keys. The sender budgets one `turnaround_s + guard`. Measured on
   current code by `wallclock_sim` (WS0.1 acceptance, reproduced honestly): initiator window
   **2.817 s** vs responder reply latency **5.709 s** (window + decode + key-up). The
   initiator times out **every data turn**, retransmits, and keys into the responder's reply
   — the measured collision signature (**6 timeouts, 3 collisions** on the reproduction).
2. **Windows are priced at the anchor rung's airtime forever** (`TurnConfig.frame_airtime_s`
   pinned once at build, `station_v0_03.py:93`). At rung 2 a responder listens ~28 s for a
   ~3.4 s burst — ~24 s of dead air per turn, with the initiator retransmitting into it.
3. **Nothing on the wire announces burst length.** `_peer_burst_frames` updates only from the
   last-heard DATA count (`turn.py:848`). The first burst ≥ ~4.4 s of airtime overruns the
   responder's post-CONNECT_ACK window mid-burst.

Delivery on current code at the M4 CPU ratio limps to a **5.05 s same-station cadence**; at
the Pi-class ratio it is **0/22 delivered** — the timing defect is *fatal on the deployment
target*, not merely slow (WS0.1). Corroboration in the record: the sim gate's rung climb
tops at rung 1 (4344 bps); rung 0's 5554 has never appeared in a session-level result.

Every incumbent avoids this structurally: PACTOR runs a synchronous cycle; ARDOP and VARA
receive continuously, decode on leader detect, and reply when the burst *ends*. WS2 copies
that structure.

---

## 2. Research — what the incumbents do, and what our assets change

### 2.1 The baselines (from `prior_art_arq.md`)

- **ARDOP** names the roles (ISS = information sending station, IRS = receiving) and makes
  the **ISS the master of frame timing**. The IRS runs a continuous **leader/busy detector**
  and only demodulates after it fires; it replies when the burst it is receiving ends, then
  becomes the ISS by sending data. Auto-timing: the connect acknowledgement carries the
  leader length the receiver actually needed (one byte, repeated 3×, tens of ms). Its
  throughput budget is a fixed **160 ms leader + 160 ms ACK + 400 ms total timing guard** —
  small, bounded turnaround, not a per-rung-priced window.
- **VARA** receives continuously with a channel-busy detector, sends one long data frame
  (5225 ms) then a short FSK ACK (842 ms), and guarantees 100 ms for PTT switching. Its
  cycle is **6.2 s carrying 5.2 s of payload** (85% share; WS2's honest target is ≥70% at
  burst ≥8 — the remaining gap is the 100%-cost ACK, which is WS4's cheap-control work).
- **PACTOR** sidesteps the whole problem with a **synchronous 1.25 s cycle** (0.96 s packet
  + 0.12 s control signal + 0.17 s reserved for propagation): both ends know exactly when the
  channel reverses, so there is no listen-window guess to get wrong. We deliberately do **not**
  have this (no shared clock, adaptive burst sizing), which is why 1.25 s is not our target.

The uniform lesson (`prior_art_arq.md`, "Nobody guesses at turnaround timing"): either fix
the cycle so both ends know it, or measure the turnaround and reply when the burst ends.
Never record a blind fixed window. Turn handoff is always explicit (ARDOP IDLE/BREAK), which
`TurnSession` already implements — the defect is purely in *how the caller drives it in
time*, not in the state machine.

### 2.2 What our assets change (the improvement we can name)

- **A calibrated detector already exists.** `OTALink._detect` (`modem/otalink.py:383`) is
  downconvert + one matched filter + `estimate_cfo_timing` → the Schmidl-Cox metric/median
  pair. `prd_acquisition_gate.md` measured its ROC: at the −8 dB design point the k window is
  **[27.7, 33.1]**, shipped **k = 30**, detection floor ≈ −12…−14 dB@4k (below the deepest
  decodable operating point). This is the leader detector ARDOP hand-tunes, but with a
  measured operating point. **It becomes the streaming trigger** — run it on a sliding chunk
  of the ring buffer instead of once per full window.
- **Per-frame acquisition already works.** `receive_burst` (`otalink.py:298`) synchronises
  once on the leading preamble then walks the burst frame by frame, re-tracking timing
  per frame against its own known symbols. Streaming does not need a new demodulator — it
  needs to hand `receive_burst` the audio *from the detected burst onset* as the burst
  completes, rather than a fixed-length blind window.
- **A wall-clock sim proves the design before it flies** (`arq/wallclock_sim.py`). It models
  the virtual clock, PTT (`PttModel`, default 0.3 s field allowance), decode latency
  (`CpuModel`, ratios not wall-clock, Pi factor ~8–10×), and an RF channel that sums
  overlapping key-downs. It reproduces T1 on current code and inverts to green when WS2
  lands (§5, §6). This is the substrate the review said was missing.
- **A measured CPU budget** (`results/cpu_budget.json`): per-rung decode ratios and the
  detect-pass cost (`acq_detect` median **0.2488×** the rung-8 anchor slot), feeding §4.

The `TwoCardLink` class (`radio/hardware.py:303`) is a **prior-art implementation in this
repo** of exactly the callback-driven, persistent-stream, ring-buffer capture the live
sound-card backend needs — built to solve codec output stall and sample slips on the
two-Digirig bench. The hardware-integration task that follows WS2 (§3.2, OQ5) generalises
it to a single-radio half-duplex capture.

---

## 3. Solution

### 3.1 The shape

Replace the live loop's `TX → dev.record(listen_s) → link.receive → on_burst` sequence with:

```
transmit(action.frames)                 # ONE key-down, unchanged
capture continuously into a ring buffer  # starts the instant PTT drops
  ├─ slide _detect over new audio        # the CFAR statistic = the leader detector
  ├─ on detect: mark burst onset, keep filling until the burst's frames complete
  ├─ on burst-end (end_of_turn frame decoded, OR announced count reached [v4],
  │                OR the listen ceiling): stop capturing, hand the burst to receive_burst
  └─ decode incrementally as frames arrive; reply when the burst ends + turnaround
```

The `TurnSession` call sequence after a window is **unchanged**: `receive` →
`on_burst(heard, meas, doppler)` → `on_peer_report` → `rechunk`. What changes is that the
audio handed to `receive` is the *detected burst*, sized by the burst, not a blind
fixed-length record — and the reply keys as soon as the burst ends, not after a full
worst-case window has elapsed.

### 3.2 Chunked / ring-buffer capture (the audio backend contract)

A new `StreamingAudio` contract on top of `radio/hardware.py`'s `AudioDevice`:

```python
class StreamingCapture(Protocol):
    def start(self) -> None: ...               # begin filling the ring buffer (PTT just dropped)
    def read_new(self) -> np.ndarray: ...       # audio captured since the last read (may be empty)
    def elapsed_s(self) -> float: ...            # wall/virtual seconds since start()
    def stop(self) -> np.ndarray: ...           # stop; return the full contiguous capture
```

**WS2 ships the contract plus the sim and mock backends only** (OQ5, adjudicated by the
2026-08-29 adversarial review and adopted — see §8; the sound-card backend's only merge
gate is hardware-measurable, not wallclock-measurable, so it cannot meet this workstream's
own "nothing merges unproven on the sim" bar):

1. **Wall-clock-sim backend (first).** Drives `arq/wallclock_sim.py`. `read_new`/`elapsed_s`
   are computed from the virtual clock and the `RadioChannel` emission timeline — the ring
   buffer is the channel's `capture` sliced at the current virtual time. This is where the
   cycle acceptance is measured (§6), so it must exist and be exercised before the others.
   It consumes the same PTT and CPU models the current sim uses.
2. **Mock backend (second).** For unit/property tests: a deterministic in-memory ring seeded
   with a scripted emission timeline (burst at offset t, silence, second burst), so the
   detect→decode→reply pipeline is testable with no hardware and no channel randomness. The
   `MockAudio` (`radio/hardware.py:203`) grows a streaming variant.
3. **Sound-card backend — moved out of WS2** to a hardware-integration task that must land
   before the field campaign (WS7.3). Its spec, recorded here for that task: callback-driven
   persistent-stream capture generalising `TwoCardLink` (`radio/hardware.py:303`) to a single
   half-duplex radio — one persistent `InputStream` whose callback appends to a lock-free
   ring, `read_new` drains it, PTT gates playback. `TwoCardLink` already proved callback
   capture is drop-free where the blocking `sd.rec` loop silently overran the ring under
   load; the task must keep that property (a slipped sample collapses every symbol after it
   to BER ~0.5, `radio/hardware.py:318`), proven by a drop-free callback-ring hardware smoke
   test — its merge gate, which is exactly why it cannot live inside WS2.

`SoundDeviceAudio.record` (the blocking `sd.rec + sd.wait`) is retired from the live receive
path when the hardware-integration task lands; it may stay for the loopback/tone self-tests
that legitimately want a fixed record.

### 3.3 Incremental acquisition over the stream (the gate as detector)

> **Amended 2026-09-14 (owner gate, §8 decision 2).** The per-poll detect below no longer runs on
> *every* poll. It runs on a CPU budget: only while the window's detect time plus one pass fits
> `StreamingReceiver.DEFAULT_DETECT_BUDGET_FRAC` (0.8) of the capture elapsed, and localization
> shares that budget by reusing per-poll results. Unbudgeted, a Pi-class receiver could not keep up
> with real time (margin 0.31–0.57), and delivery was phase luck. Budgeted, the margin is 1.263 and
> 10/10 seeds deliver (`sim`). At M4 the budget never binds.

The detector is `_detect` run on a sliding sub-window of the ring buffer, not once on a
full record:

- After PTT drops, the receiver polls `read_new` and appends. On each poll it runs `_detect`
  (downconvert + `mf0` + `estimate_cfo_timing`) over a sliding window sized to at least one
  preamble span (`ls*sps` samples plus guard). The CFAR statistic (peak / trimmed median)
  is the leader-detect decision, at the **shipped k = 30** at the −8 dB design point.
- **Before detect fires:** the receiver is in the leader-search regime. This is where the
  IDLE-only window gate's economics apply (`prd_acquisition_gate.md` §4.1) — a miss costs one
  retried CONNECT, bounded. In-session (a session exists), detect still runs to find *where*
  the burst starts, but presence is not gated: fading decorrelates the Schmidl-Cox repeats
  and shrinks the metric below its AWGN value (measured: decodable +6 dB bursts at ratio 23
  vs an AWGN −6 dB minimum of 70, `arq/link.py:333`). So: **window-level gate only before a
  session exists** (unchanged from `AdaptiveLink.receive(idle=...)`); in-session, detect is a
  *timing* tool, and the per-slot extent bound (`_slot_extent_skip`) still trims empty tail
  slots. WS2 does not change the gate policy — it changes *how often* the detector runs
  (every poll over a sliding window vs once over a fixed record).
- **In-session onset localization is prior-constrained, with a decode-anyway fallback**
  (R5, 2026-08-29 review — this closes former OQ2, which the review adjudicated a *new
  failure mode*, not one the ceiling covers). The seam is real and measured: a decodable
  faded in-session burst reads CFAR ≈ 23 while the 4 s AWGN **noise max is 27.7** — the
  distributions *overlap* — and the sliding sub-window (~0.1–0.5 s) is an operating point
  the ROC never measured (k is already flagged window-length-dependent,
  `prd_acquisition_gate.md` §10). Worse, the Chase feed threshold is `feed_k ≈ 30 > 23`
  (`link.py:416`): if the sliding detect additionally decided *which audio reaches*
  `receive_burst` in-session, deep-SNR looks would vanish and the −5/−6 dB combining result
  (0/24 solo, 5/6 with two looks) would be silently forfeited. Two design constraints:
  - **(a) Prior-constrained search.** In-session, the burst onset is not unknown — the reply
    is expected at `turnaround ± guard` after our own key-down, and the `reply_at_s`
    instrument already on the station (`station_v0_03.py`, the parked scheduled-listen PRD's
    passive leg) measures that distribution. The onset search runs over the prior window
    first; a confident detect refines the offset, nothing more.
  - **(b) Decode-anyway fallback.** When no confident onset is found inside the prior window,
    the receiver decodes anyway from the fixed slot offsets (today's implicit behaviour) —
    so a localization miss degrades to today's cost, never to a lost burst or a lost Chase
    look. The sliding detect must never be the in-session admission decision for
    `receive_burst` or the Chase feed.
  The settling experiment is a named 2.4 merge gate (§6): streaming onset localization +
  decode on *faded in-session* bursts — CCIR moderate, 1 Hz Doppler, +6…−6 dB@4k, sliding-
  window length swept — scored on onset error, decode rate, and the −5/−6 dB two-look Chase
  leg, all vs the full-window baseline. Evidence class: sim.
- **The slot walk is retired on the live path** (todo 2.4): the current loop sizes `n_slots`
  from the record length and walks every slot through `receive_burst`. Streaming instead
  decodes each frame slot as its audio arrives past the detected onset, stopping when the
  burst ends. `receive_burst`'s per-frame loop is reused unchanged; it is fed frame-by-frame
  rather than a full record. `receive_burst` already returns `None` for a slot that runs past
  the end of the audio (`otalink.py:337`), so partial captures are already handled.

### 3.4 Reply at burst end (the core timing change)

The receiver stops capturing and replies the moment the burst ends. "Burst end" is decided
by three signals, in priority order, degrading gracefully across the frame v4 boundary:

1. **`end_of_turn` on a decoded frame** (works today, pre-v4). Every burst's last frame
   carries `end_of_turn` — that is the explicit handoff (`turn.py:530`, `_build_burst`). When
   the receiver decodes a frame with `end_of_turn=True`, the burst is over: stop, decode any
   remaining held slots, reply after the measured turnaround. This is the primary path.
2. **Announced burst-length count** (frame v4, WS3 — *design for it, don't require it*). When
   v4 lands, the first frame of a burst carries the frame count, so the receiver knows the
   burst length before it has decoded the last frame — robust to an `end_of_turn` frame that
   fails CRC. WS2 must expose a hook (`expected_burst_frames: int | None`) that WS3 fills;
   pre-v4 it is `None` and path (1)+(3) carry it.
3. **The listen ceiling** (the fallback, never the mechanism). If neither an `end_of_turn`
   frame nor the announced count has resolved by `action.listen_s` of elapsed capture, the
   receiver stops capturing and hands what it decoded to `on_burst` — a *timeout* against
   the ceiling. **What the preserved state machine then does depends on what was decoded**
   (corrected per the 2026-08-29 review, E1 — the first draft claimed the receiver "replies"
   here, which the machine cannot do): data-with-no-`end_of_turn` takes `_on_frames`'
   `not peer_done` branch — state → LISTENING, a **pure-listen action** with a fresh
   `_recovery_listen()` window, deliberately silent (don't transmit over a mid-burst peer).
   Recovery then comes from the *sender's* own ceiling: it times out (`_on_timeout`,
   `_sent` non-empty) and resends the burst; the receiver decodes the repeat's
   `end_of_turn` and replies then. See §3.7 for the honest degraded cadence. An
   *empty* window (nothing decoded) takes `_on_timeout` as today. `_recovery_listen()`
   still sets the ceiling; the role asymmetry (initiator 1.0×, responder 1.75×,
   `turn.py:494`) is preserved — noting (review E5) that it guarantees separation only when
   both ends share the same `_peer_burst_frames` base; the general case is a build-stage
   sweep (§6, stage 2.5).

**Pre-v4 scope (OQ4, answered by the review):** pre-v4 streaming is **sim-only**. Under
correlated tail fades the pre-v4 degraded path (§3.7) repeats until retry exhaustion, which
chains into F1's silent-truncation surface (`fuzz_findings_2026-08-29.md`); the *field*
therefore needs WS3's announced-count. Since the field is gated behind WS7.2, which contains
WS3, WS2 and WS3 need not merge together — WS2 may merge pre-v4 for sim.

**The timing win:** on a clean turn, the receiver replies at `burst_airtime + decode +
turnaround`, and the *sender's* window opens knowing the reply will start after one
turnaround — the reply now lands inside it because the receiver is no longer holding the
channel for a full worst-case record before replying. The T1 arithmetic inverts: the
observed reply latency (actual reply key-up minus burst end, read off the timeline — §7)
falls inside the sender's window, and `initiator_timeouts` drops to zero.

### 3.5 PTT / turnaround handling

- The turnaround stays a **fixed protocol constant** the two ends exchange at connect
  (`turnaround_s`, ARDOP auto-timing, `turn.py:786`) — WS2 does **not** reintroduce the
  elastic window (built, committed 2c2f539, reverted the same day because widening windows to
  fit slow decode optimises the wrong thing: turnaround dominates goodput, `turn.py:259`).
  The slot stays the budget; processing is engineered to fit it.
- PTT allowance (`PTT_ALLOWANCE_S = 0.3`) is charged around every key-down, exactly as the
  live loop and `PttModel` (`wallclock_sim.py`) charge it. The §6 cycle targets are
  **inclusive of modeled PTT** (todo 2.6).
- The receiver keys its reply after the burst ends + the turnaround constant; it does **not**
  wait out the ceiling. The ceiling only fires when the burst-end signal was lost.

### 3.6 Every `TurnSession` semantic, mapped onto the new timing

WS2 preserves the state machine; the burden is showing each semantic still holds when the
*when* changes. None require a state-machine edit:

- **M7 (control at anchor).** `expects_control` still pins the receiver to try the anchor
  first for CONNECTING/DISCONNECTING/LINGER (`turn.py:435`, `link.py:350`). Streaming changes
  nothing: `receive` reads `expect_control` the same way. Control bursts are short (one
  frame), so their burst-end is the `end_of_turn` on that single frame — path (1) resolves
  immediately.
- **M8 (verbatim replay).** A resent chunk replays its cached frame bit-identically so Chase
  can stack it (`turn.py:566`). Streaming does not touch frame construction; the same cached
  frame flies. **What streaming *fixes* for Chase:** the combiner is fed only from detected
  windows (`link.py:404`), and streaming feeds `receive_burst` the *detected burst* not a
  blind record — so noise windows no longer reach the combiner at all. (The M8 piggyback-
  currency open question — a repeat differs because it carries a live ack — is unchanged and
  out of scope; WS4 addresses it via the control/data split.)
- **SACK no-renege (T3).** Purely a `_consume_ack` / `_build_burst` decision on the queue
  (`turn.py:887`); no timing dependency. Preserved verbatim.
- **`_ack_synced` safe point — as built after the F2 fix (2026-08-29).** The re-cut applies
  only when `_sent` clears via a **current, monotone** ack (`_consume_ack`): current — its
  cumulative frontier `cum_abs` reaches one past the highest chunk ever put on air
  (`_max_sent_abs + 1`), proving the peer has everything sent so far; monotone — `cum_abs`
  is not below a frontier an earlier ack already proved (`_ack_frontier_abs`). The first
  draft of this PRD described the pre-fix state and repeated its "future bidirectional
  flow" scoping — that scoping was **disproven by the fuzzer in today's one-directional
  flow** (F2: a wire-delayed KEEPALIVE; `rechunk_delay` seed 0 → 2878/3000 B, diverges at
  byte 666, both DONE; `fuzz_findings_2026-08-29.md`), and the currency-gated fix landed
  2026-08-29. **Review verdict on the WS2 interaction: the fix holds under
  reply-at-burst-end** — the currency gate is frame-content-based, not clock-based, so acks
  arriving earlier / un-window-quantized cannot weaken it (an earlier ack that covers the
  in-flight span is simply current). But the R1 degraded path (§3.7) manufactures exactly
  F2's surface at the *timing* layer — missed burst-end → sender timeout re-key → the
  receiver's eventual reply arrives one turn stale — so a wallclock scenario covering it is
  added (failure mode 11, §5).
- **`TurnAction.built_k`.** The station encodes at the block the burst was cut at
  (`turn.py:601`, `link.transmit(..., built_k=...)`). Streaming does not touch transmit.
  Preserved.
- **Session hygiene.** IDLE admits CONNECT only; CONNECT clears the receive buffers
  (`turn.py:635`, `turn.py:789`). These fire inside `on_burst`; unchanged.

### 3.7 The degraded cases, enumerated (each with its wallclock scenario in §5)

- **Missed burst-end** (the `end_of_turn` frame fails CRC, pre-v4). **The true degraded
  sequence against the preserved state machine** (R1, option (a) — the first draft's "stops
  at `listen_s` and replies, one extra turnaround" was wrong; `_on_frames`' `not peer_done`
  branch cannot reply): the receiver goes **silent** on a fresh recovery window (state →
  LISTENING; at the responder role and burst 15 that ceiling is ~37 s — under streaming a
  ceiling, not dead air, but the receiver transmits nothing). The *sender* times out at its
  own ceiling (~2.8 s at the anchor, burst 1) and resends the **whole burst** (`_on_timeout`,
  `_sent` non-empty); the receiver decodes the repeat's `end_of_turn` and replies then.
  **Degraded cost ≈ one sender timeout + one full burst airtime — not one turnaround** — and
  since tail frames are the fade-vulnerable ones (the extent-bound work), this is the
  *common* degraded path at deep SNR/QSB. Under correlated tail fades the repeats can lose
  `end_of_turn` again, `retries` climbs, and retry exhaustion chains into **F1 silent
  truncation** (`fuzz_findings_2026-08-29.md`) — the reason pre-v4 streaming is sim-only
  (§3.4). It does *not* re-create T1's collision signature: the receiver stays silent, and
  windows now contain replies. The measured degraded cadence at named operating points is a
  2.5 sim output (§6). **Option (b), recorded as a candidate state-machine delta:**
  reply-with-SACK at the ceiling when the air has been quiet ≥ `turnaround + guard` past the
  last decoded frame — this would cut the degraded cost to ~one turnaround but changes
  `TurnSession` semantics, so it needs its own gated review, to be opened only if the 2.5 sim
  runs show the option-(a) degraded cadence unacceptable. With v4's announced count (path 2),
  the whole case is fixed at the source.
- **Mid-burst loss** (a middle frame drops): `receive_burst` returns `None` for that slot;
  SACK reports the hole; the sender resends. Streaming decodes the frames that did arrive and
  still sees a later `end_of_turn` — no change to the loss handling, only that decode happens
  incrementally.
- **Half-heard burst** (detect fires, but the burst is truncated by the ceiling before
  `end_of_turn`): the receiver decodes the prefix, holds it (SACK), and the ceiling triggers
  a reply. The sender learns the delivered prefix from the cumulative ack and resends the
  rest. No silent loss (the 0.5 fuzz invariant, WS0.5).
- **Detect fires on the receiver's own tail / a collision:** the RF channel sums overlapping
  key-downs; a window that captures two overlapping bursts decodes neither (the corrupt mix,
  `wallclock_sim.RadioChannel.capture`). Streaming must not detect-lock onto its own residual
  or a collision and reply as if it were a clean burst — the CFAR statistic on a corrupt mix
  is low, so it reads as no-clean-burst and the ceiling carries it. Tested (§5).

---

## 4. CPU budget analysis — the full cycle, per rung, under a stated placement model

Using `results/cpu_budget.json` (ratios to the rung-8 anchor slot; `M4_PER_SLOT_S ≈ 0.07 s`
is the field-measured M4 anchor, `wallclock_sim.py:100`) and the acquisition-gate costs
(`prd_acquisition_gate.md` §4.2). Revised per the 2026-08-29 review (R2/R3, E2/E3): the
first draft priced a one-way reply latency against serialized-after-capture decode; this
section prices the **full cycle** (`median_cycle_s`, the initiator re-key period — the
metric that matches both the 8.4 s field figure and VARA's 6.2 s) under the **stated
decode-placement model** below.

**The decode-placement model (what the sim must charge, and the implementation must match):**
a **single-threaded poll loop**; the ring buffer fills concurrently (callback / virtual
timeline); detect and decode **serialize on the poll thread** and delay subsequent polls. A
frame's decode can start once its audio is in the ring, so burst decode is **incremental** —
per-frame decode overlaps the *next* frame's airtime — but two decodes never overlap each
other, and a decode in progress delays the next detect poll. `CpuModel` must charge exactly
this (per-frame incremental decode + per-poll detect), with a **model-vs-implementation
parity test** in the tradition of
`test_cost_model_burst_structure_matches_what_the_phy_transmits` — the model and the code
drifted once before and nothing caught it (`CLAUDE.md`).

**What streaming removes.** Today a silent listen window walks 9–14 slots through the full
turbo demodulator, twice when silent (expected rung, then anchor rescue) — the dominant term,
~95% of the receive path's work (`prd_acquisition_gate.md` §1). Streaming decodes only the
slots that carry a detected burst; empty air costs one `_detect` pass per poll, not a decode.

All decode figures use the **deployed operating cost** (`*_success_operating`, the
near-waterfall cost the station actually pays), not the noiseless reference slot. Rung-8
operating decode = 1.258 × 0.07 ≈ **0.088 s** (M4). Detect = `acq_detect` 0.249 × 0.07 ≈
**0.017 s** (M4) — noting `acq_detect` was measured at full-window length; the per-second-
of-audio cost at sliding sub-window lengths is a 2.4-stage measurement (§6, OQ1 sweep).

**Does incremental decode keep up with the air? Per-frame decode/airtime at cpu_factor 10**
(operating cells × 0.07 anchor; per-frame airtime ≈ k/info_bps):

| Rung | decode @10× | frame airtime | ratio | verdict at burst ≥ 8 |
|---|---|---|---|---|
| 8 (anchor) | 0.88 s | 1.32 s | **0.67** | keeps up — cycle stays airtime-bound |
| 1 | 0.415 s | 0.224 s | **1.85** | falls behind ~0.19 s/frame → ~1.3 s backlog by burst 8 |
| 0 | 0.547 s | 0.263 s | **2.08** | falls behind ~0.28 s/frame → ~2.0 s backlog by burst 8 |

So the first draft's "the anchor is the binding case" was **true only for burst-1 latency**
(E3): under the PRD's own incremental pipeline, **the top rungs bind for burst ≥ 8** (decode
cannot keep pace with their short frames at Pi ratios) while the anchor keeps real-time. The
first draft's "mutually exclusive at cpu_factor = 10" claim is likewise withdrawn — it was
computed against serialized decode; incrementally, the anchor's burst-≥8 cycle stays
airtime-bound even at 10×, and the shortfall concentrates in top-rung backlog.

**The full cycle (`median_cycle_s`), burst 1.** Fractor's reply is a **full anchor frame**
(the 100%-cost ACK, `prior_art_arq.md`), so the cycle includes the reply's own airtime and
the sender-side decode of it:

- **Anchor (rung 8), burst 1:** pure airtime floor = 2 × 1.3167 + 0.6 PTT = **3.23 s** —
  **≤3 s at the anchor is unreachable pre-WS4 on airtime alone**, independent of CPU. With
  decodes: ≈ **3.4 s at cpu_factor 1**, ≈ **4.7 s at cpu_factor 10**. The anchor's path to
  ≤3 s is WS4's cheap control reply (a robust control waveform far shorter than a data
  frame), not this workstream — stated as such in the acceptance (§6).
- **Rungs 0–1, burst 1:** ≈ **1.2 s at cpu_factor 1** — comfortably inside 3 s. These are
  the rungs where the ≤3 s target is meaningful pre-WS4.

Note the existing wallclock T1 test pins `median_cycle_s ≥ 3.0` as the *defect* signature at
M4 — at the anchor that assertion cannot simply invert (the airtime floor is 3.23 s); the
2.5 inversion is therefore stated per-rung (§6).

**The detect pass at Pi-class.** 0.017 s × 10 ≈ **0.17 s** per poll — near the old 0.2 s
slot budget by itself (`prd_acquisition_gate.md` §4.2 already flags this). The poll cadence
is the design knob (former OQ1, now the named 2.3/2.4 sweep): streaming does not make this
worse (one detect per poll vs today's two direct convolutions per ungated window), but it
does not make Pi real-time free either.

**Honest outcome (the shortfall quantified as the port requirement):** at cpu_factor = 10
the anchor's burst-1 cycle is ≈4.7 s vs ≈3.4 s at M4 (the +1.3 s is decode), and the top
rungs accrue ~1.3–2.0 s of decode backlog per 8-frame burst. **Real-time feasibility remains
a Pi/port question and cannot be answered on this container** (`CLAUDE.md`; the Pi factor
is a ratio, not a wall-clock reading). The quantified port requirement WS2 emits — and the
review confirmed it survives the re-derivation: bring the anchor operating decode from
~0.88 s (Pi-class Python, cpu_factor 10) to ≤ ~0.2 s, a ≥4× speedup (4.4×) on the decode
inner loop — which also covers the 2.1× top-rung keep-up requirement (rung 0's
decode/airtime 2.08 falls below 1.0 at ≥2.1×). That target is denominated in
`M4_PER_SLOT_S = 0.07` s, while the bench measured 0.334 s for one `receive_burst` — 4.8×
apart and unreconciled, so the figure cannot currently carry a decision; reconciling it is
Stage 0 work (`prd_rust_port.md` §9). Measured on Pi hardware if a port lands: the
2026-09-13 owner gate chose the language (Rust) and did not authorise porting, and Stage 0
remains a kill gate. The wall-clock sim reports `median_cycle_s` at both cpu_factor = 1 and 10 in every
WS2 acceptance run, so this number is a sim output, not a hope (§6).

---

## 5. Failure modes, enumerated adversarially

Each names the wall-clock-sim scenario that tests it. A failure mode with no test that would
expose it is a hypothesis, not a covered case (`CLAUDE.md`).

1. **The reply still misses the sender's window.** *Test (behavioural assertions primary,
   per R4):* the WS0.1 field-config scenario; assert `initiator_timeouts == 0`,
   `collisions == 0`, and `median_cycle_s` meets its per-rung target (§6 tuple table) across
   the ladder × burst size. The containment check itself is re-derived from **observed
   timeline events** — actual reply key-up minus burst end, against the sender's observed
   window — because the current `_responder_reply_latency_s` / `_initiator_window_s`
   derivations (longest window + longest decode; `listen-open` ceilings) stay mechanically
   pessimistic once the ceiling is no longer waited out (§7). This is the T1 assertion
   inverting.
2. **Detect never fires on a real burst (false miss).** *Test:* the attenuated-real-burst leg
   (`prd_acquisition_gate.md` §7) re-run against the *streaming* detector polling a ring, at
   −5/−6/−8 dB@4k; detection rate must match the fixed-window ROC (the sliding window must not
   lose detections the full-window record made).
3. **Detect fires on the ceiling / on its own residual and replies into silence.** *Test:* a
   wallclock scenario with a lone transmitter (no responder emission); assert the initiator
   does not detect-lock onto band noise or its own tail and reply spuriously (`collisions`
   from spurious keys must be 0).
4. **Collision: both stations detect-lock onto the corrupt overlap mix.** *Test:* force a
   simultaneous-seize by symmetric timeouts in a scenario, assert the CFAR statistic on the
   summed emissions gates it (no decode, ceiling carries recovery), and the role-asymmetric
   `_recovery_listen` still de-conflicts — noting (E5) the 1.75× asymmetry guarantees
   separation only when both ends share the same `_peer_burst_frames` base, so the test is
   the (peer-burst-A, peer-burst-B) ∈ [1..16]² × ladder sweep named in §6 stage 2.5.
   `collisions` must trend to 0 across the ladder.
5. **Missed burst-end (end_of_turn CRC-fails), pre-v4 — the R1 degraded path.** *Test:* a
   scenario dropping the last frame of a burst; assert the **true degraded sequence** (§3.7):
   the receiver stays silent (LISTENING, no spurious reply), the *sender* times out and
   resends the burst, the receiver replies on the repeat's `end_of_turn`, and delivery
   converges bit-exact via SACK — `both_done` True, no collision from the recovery. Record
   the measured degraded cadence at (rung, burst) so the option-(b) decision (§3.7) is made
   on a number. A second leg with *correlated* tail fades (the same last-frame drop repeated)
   must show bounded `retries` growth and an honest non-delivery verdict — never F1-style
   silent truncation reported as success.
6. **Mid-burst frame loss.** *Test:* drop a middle frame; assert SACK reports the hole, the
   sender resends, no silent loss (delivered ≡ sent prefix; the WS0.5 fuzz invariant).
7. **Over-priced window at a low rung (T1 part 2).** *Test:* pin the session at rung 2 in a
   scenario; assert the responder no longer listens ~28 s for a ~3.4 s burst — it replies at
   burst-end, so the window is burst-sized, not anchor-priced. `median_cycle_s` at rung 2
   must fall to the burst-airtime-driven value, not the 28 s dead-air value.
8. **Pi-class cycle / backlog exceeds target.** *Test:* run every acceptance scenario at
   `cpu_factor = 10`; report `median_cycle_s` per rung and the top-rung decode backlog at
   burst ≥ 8. The shortfall against the per-rung targets is reported as the quantified
   port requirement (§4: ≥4× on the decode inner loop), recorded — not a silent pass.
9. **Ring-buffer overrun on the sound-card backend (sample slip).** *Moved out of WS2 with
   the backend* (§3.2, OQ5 adjudication): the drop-free callback-ring hardware smoke test is
   the hardware-integration task's merge gate, before WS7.3. The property is `TwoCardLink`'s
   (`radio/hardware.py:318`); a slip collapses the decode to BER ~0.5.
10. **Call-shape drift (the sim/live tripwire).** *Test:* WS6.9's call-shape parity test —
    the streaming live loop's `on_burst`/`on_peer_report`/`rechunk` call sequence must diff
    clean against the sim's. The whole review lesson is that sim/live drift is the worst
    defect class; the parity test makes it a permanent tripwire.
11. **Stale-reply surface at the timing layer (R6): last-frame drop at the k-crossing.**
    The R1 degraded path manufactures F2's surface at the timing layer — missed burst-end →
    sender timeout re-key → the receiver's eventual reply arrives one turn stale. *Test:* a
    wallclock scenario with the last frame dropped at the k-crossing rungs (0↔1) **with a
    re-cut pending**; assert bit-exact delivery. This is the audio-level analogue of the
    fuzzer's `rechunk_delay` scenario, which the frame-level one-turn-deep delay adversary
    cannot fully exercise; the landed currency-gated safe point (§3.6) is what must hold.

---

## 6. Staged build plan (todo 2.3 → 2.6), per-stage merge criteria on the wall-clock sim

Nothing merges unproven. Each stage's gate is a `wallclock_sim` (or property/hardware) result.

- **2.3 — Streaming capture backend** (M). Implement `StreamingCapture` for the **sim** and
  **mock** backends (§3.2; the sound-card backend is out of WS2 — OQ5, §8). Includes two
  S-sized instrument items the review found unbudgeted (R3): **(i)** make `acq_detect`
  loadable through `CpuModel.from_budget` (its key scheme only resolves `rung_{n}_decode_*`
  cells, so the sim currently cannot charge the detect pass from the budget file); **(ii)**
  add a **payload-airtime-share field to `WallClockResult`** (the 2.6 acceptance asserts
  ≥70% against a metric that does not yet exist). *Merge:* the wallclock sim runs on the
  streaming backend and reproduces T1 on the *unmodified* state-machine driver (same window /
  latency / timeout numbers as WS0.1) — proving the backend is faithful before it changes
  behaviour — and the **model-vs-implementation parity test** (§4: `CpuModel` charges
  per-frame incremental decode + per-poll detect exactly as the pipeline executes them; the
  `test_cost_model_burst_structure_matches_what_the_phy_transmits` precedent) is green.
- **2.4 — Incremental acquisition / decode pipeline** (L). Slide `_detect` over the ring;
  prior-constrained in-session onset + decode-anyway fallback (§3.3, R5); decode frames as
  they arrive; retire the fixed-record slot walk on the live path. *Merge:* failure mode 2
  (streaming detection rate ≡ fixed-window ROC at −5/−6/−8 dB); the `run_station_sim` gate
  stays 5/5 bit-exact (behaviour-neutral on decode, only the *when* differs); **the R5
  faded-in-session sweep** — CCIR moderate, 1 Hz Doppler, +6…−6 dB@4k, sliding-window length
  swept, scored on onset error, decode rate, and the −5/−6 dB two-look Chase leg, all vs the
  full-window baseline (blocks 2.4; disprover 3, §7); and the **OQ1 poll-cadence sweep**,
  run jointly with it — detect cost *per second of audio vs sub-window length* at the
  sliding operating point (`acq_detect` 0.2488 was measured at full-window length only).
  **Noise-realisation caveat (recorded at 2.3, stage review must-fix 2):** the sim streaming
  backend (`WallClockStreamingCapture`) seeds its band-floor AWGN **once per stream**,
  position-indexed, while the blocking `RadioChannel.capture` seeds per capture — streaming
  vs blocking runs therefore see **statistically identical but not sample-identical** noise.
  The 2.4 detection-rate baselines (this stage's merge bar and disprover 2) must be built
  **on the streaming path itself** — same backend, detection compared across window styles —
  never by comparing a streamed capture byte-wise against a blocking one. Note also the
  streaming path does not yet impair the stream with CFO (the Schmidl-Cox statistic is
  CFO-immune so the ROC leg is unaffected; the *decode* legs must add the impairment or
  account for it — a 2.4 decision, flagged in the backend's docstring).

  **AS-BUILT (2.4, landed; corrected 2026-08-29 after the stage-merge review — 5 must-fixes +
  6 nits applied; the first draft of this block carried three numbers that failed replication
  at their stated operating points, restated below).** The pipeline is `arq/streaming_rx.py`
  (`StreamingReceiver` + `PollAccounting` ledger + `OnsetEstimate`/`BurstOutcome`); tests
  `arq/tests/test_streaming_rx.py` and the hardened parity test in
  `arq/tests/test_streaming_capture.py` (all green); sweep `scripts/run_streaming_rx_sweep.py`
  (legs a/b/b2/c, `--full` for the orchestrator). Additive sim wiring only:
  `arq.wallclock_sim.make_streaming_receiver`; **`WallClockSim.run()` is untouched** — the T1
  pins and the full-window path stay byte-identical (`test_wallclock_sim.py` all green). Deltas:
  - **Decode-neutrality realised as the whole 2.4 scope.** The pipeline hands `AdaptiveLink.receive`
    the *detected span* (a confident onset — refined by the detector's coarse timing to <10 ms
    error, the `_estimate_snr` `timing − 2·fd` convention — trims to `onset − 0.3 s` guard for
    the SNR gap; a non-confident onset hands the WHOLE buffer — decode-anyway, R5(b)) with the
    live loop's `n_slots` rule, so the recovered bits are byte-identical to a full-window record
    on the same span (test proves 3/3 frames bit-equal). The sliding detect is a *timing* tool
    only; admission stays where `AdaptiveLink` owns it (window-gated only when `idle`).
    *Superseded 2026-09-14 for the span:* the live loop's rule divides by a standalone frame's
    airtime and under-slots a long burst (an 11-frame rung-5 burst got 10 slots and lost its
    `end_of_turn` frame). A span is now sized by `RungLink.slots_in_span`,
    `ceil((span − preamble) / in-burst period)`; the legacy full-window record keeps its rule
    (`ws2_on_air_2026-09-14.md`, "Receiver slot count vs burst structure").
  - **Decode-placement caveat (binds 2.5's arithmetic).** The pipeline executes ONE `receive()`
    over the assembled span *after capture ends*: the per-frame cost arithmetic equals §4's
    incremental model, but the decode *placement* is post-capture — no per-frame decode overlaps
    the next frame's airtime. Until true incremental decode lands, **2.5's cycle/latency
    measurement must place the decode cost after capture**, or §4's top-rung keep-up table will
    silently disagree with what the pipeline does.
  - **Sub-window length re-measured with true operating points (the first numbers here — "0.4 s
    → 746 / 0.5 s → 818 at −5…−8 dB" — failed replication; they were another geometry stamped
    with a deep-SNR label, the project's named worst error class).** Sliding max CFAR, 1-frame
    anchor burst, 0.1 s step: *clean audio* 0.3 s → 1.0 (collapse), 0.4 → 43, 0.5 → 88,
    0.6 → 108; *leg-a streaming noise, −5…−8 dB@4k, 6 seeds:* 0.3 s → median 9–13 (collapse),
    0.4 → 31–47, 0.5 → 21–28, 0.6 → 19–28 — detection at k=30 partial (~2–4 of 6). The 0.5 s
    default stands (0.3 collapses; 0.6 loses onset localizations at −6 dB, 1/4 vs 3/4; 0.4's
    higher median is the window-length-dependent-k question, gate PRD §10, unresolved here).
  - **Detection parity (leg a) is measured at MATCHED FALSE-ALARM rate and PASSES.** The sliding
    max-over-positions statistic is multiple-comparison inflated (~26 looks/stream): noise-only
    sliding max reads 12.0/20.6/30.7 (min/med/max, 8 streams; 1/8 ≥ nominal k=30) vs the
    burst-sized fixed window's 6.1/8.4/12.7 (0/8) — so the earlier "out-detects" claim, made at
    nominal k, was un-normalized. At the matched-FA sliding k (= the empirical noise max, 30.7):
    smoke 8 trials, streaming 4/3/2 vs fixed 4/0/0 at −5/−6/−8 dB — the parity bar holds at
    matched FA, and the −6/−8 advantage survives normalization (the burst CFARs sit well above
    the matched k when they fire). The fixed baseline is the burst-sized window the blocking
    decode consumes (it too reads under k at −6/−8, which is the finding: a long window's
    trimmed median buries a deep burst).
  - **CFO decision RESOLVED (the §6 flag).** The ROC/detection legs run on the substrate as-is
    (Schmidl-Cox is CFO-immune). The decode legs drive CFO through the **emission-side**
    `make_hf_channel(cfo_hz=...)` overlay on the faded passband — the substrate is unchanged.
  - **Faded leg (b): decode parity PASSES; the first Chase-seam explanation was REFUTED and is
    corrected here.** Streaming decode rate ≥ full-window at every SNR × sub-window (moderate
    1 ms / 1 Hz + 8 Hz CFO, +6/0/−6 dB); refined onset error 0.0002–0.017 s (was 0.2–0.4 s of
    window quantization pre-refinement). The faded two-look Chase rows are a **parity
    observation, non-gating**: at this leg's own operating point the looks read CFAR
    min 5.5 / med 57 / max 107, the combiner **is fed 6/6 on BOTH paths** at default feed_k=30,
    and delivery is still 0/6 on both — the zero is **the combiner failing to close under
    fading+CFO at −5 dB**, not the feed gate. The previous bullet's "feed_k blocks the faded
    look (CFAR ≈ 23–24)" was a +6 dB number stated as general (the named worst error class,
    owned). The whole fading/deep-SNR Chase question — including whether that regime exists on
    this path at all — is **spun off as its own measured item**, not fixed in 2.4.
  - **AWGN two-look Chase (leg b2, NEW) makes disprover 3 falsifiable and PASSES.** Two looks of
    the same codeword, AWGN −4/−5/−6 dB@4k, both paths at the same operator k=15 (the feed
    tracks it, WS1 task 1.7; at the default 30 look-CFARs hover at threshold and feeding is
    flaky). The full-window baseline **delivers at −4 dB (5/8 two-look vs 1/8 solo)** and
    streaming matches it exactly (5/8); at −5/−6 dB both deliver 0 even when fed 7–8/8 — **the
    RESULTS "0/24 solo, 5/6 two-look at −5/−6" figure was measured on the deployed
    TurboLink/ChaseRx path and does not transfer to the ladder's rung-8 `AdaptiveLink` path**
    (the ~16 % framing difference already flagged); recorded for the spun-off Chase item.
  - **The poll loop fails loud on a non-advancing clock (was: silent truncation).** Exhausting
    the poll budget before the ceiling now raises `RuntimeError` (pacing contract in
    `receive_window`'s docstring: sim/mock backends need an `advance(dt)` driver; a real
    self-clocked backend must pace its polls) — the pre-fix code decoded a truncated span and
    mutated session state under a fabricated `'ceiling'` verdict (reproduced by the review on a
    frozen clock). Failing-then-green test added.
  - **Parity test hardened against the real call pattern, including the anchor-rescue second
    decode.** `PollAccounting` counts actual detect polls and per-frame decodes; the composition
    (`detect_polls × acq_detect + decode_frames × decode`) must equal the ledger's own `cost_s`.
    `decode_frames` now charges `n_slots` per decode pass `receive` internally ran — **two** on
    an anchor rescue (first pass hears nothing, `rx_rung != anchor`; the deep-SNR regime the
    pre-fix ledger undercounted by a whole pass — failing-then-green test with a constructed
    rescue), zero on a gated window. Known opposite-sign conservatism, named: `_slot_extent_skip`
    makes charged empty tail slots cheaper than priced.
  - **OQ1 (leg c) reports ratios, not budgets.** Sliding detect cost per audio-second with a
    same-run full-window `_detect` reference: 2.7×/3.5×/4.2×/4.8×/6.0× the full-window pass at
    sub-window 0.3/0.4/0.5/0.6/0.8 s (0.1 s poll step — overlapping sub-windows re-process
    samples; the poll cadence is the knob).
- **2.5 — TurnSession timing rework** (L). Reply-at-burst-end (§3.4); `listen_s` becomes a
  ceiling; dead docstrings removed (the "peer's announced burst" comments that `turn.py:846`
  falsifies); state machine untouched (R1 option (a)). *Merge:* the T1 assertions **invert**
  — `initiator_timeouts == 0`, `collisions == 0` at the field config, and the containment
  check re-derived from observed timeline events (R4, §7) — with the `wallclock_sim`
  T1-reproduction test (currently asserting the *defect*, including `median_cycle_s ≥ 3.0`
  at M4) rewritten in the same commit to the per-rung targets below (at the anchor the old
  ≥3.0 assertion cannot simply invert: the airtime floor is 3.23 s, §4). Plus: the **OQ3
  seize sweep** — (peer-burst-A, peer-burst-B) ∈ [1..16]² × ladder, zero simultaneous
  seizes, re-derive the 1.75× only if it fails — and the **R6 k-crossing scenario** (failure
  mode 11) and the **R1 degraded-cadence measurement** (failure mode 5) both green.

  **AS-BUILT (2.5, landed 2026-08-29).** The flip is `WallClockSim(streaming=True)` — an
  additive mode; `streaming=False` (default) keeps the full-window path byte-identical, so the
  T1 defect pins stay reproducible (the historical record, `test_wallclock_sim.py` section 1).
  `TurnSession` is **docstring-only** — the `listen_s` values are unchanged (so the degraded
  budget, the seize asymmetry and the closed-form T1 arithmetic all hold); only the prose that
  described windows-as-mechanism was rewritten to ceilings. The `git diff` on `arq/turn.py` is
  entirely comments/docstrings (proven: no logic line changed), which is why the **frame-level
  fuzzer is immune by construction** — 1000-seed sweeps: `rechunk_delay` **0/1000** clean,
  `torture` **19/1000** (all the pre-existing F1 `silent_loss_prefix` at seed 71, xfail-pinned,
  not a new class). Deltas, each an honest correction over the pre-code arithmetic:

  - **Reply-at-burst-end is a NON-DESTRUCTIVE carrier-drop HINT, not an irrevocable stop**
    (corrected 2026-08-29 after the stage-merge review, must-fix #2a — the first cut truncated a
    burst on a mid-burst fade). The 2.4 pipeline captured to the ceiling pre-v4 (`end_of_turn` is
    only knowable post-decode), which would not flip the timing. 2.5 adds a **trailing-RMS
    carrier-drop** signal in `StreamingReceiver.receive_window` (ARDOP's busy-detector-goes-idle),
    energy-based not CFAR-based (the Schmidl-Cox onset reads CFAR ~23 < k=30 on a short rung-1
    frame — measured — so a CFAR-gated stop runs every short burst to the ceiling; the carrier is
    a short 0.12 s trailing-RMS window rising above / falling back toward the band floor; a window that opens
    with a carrier already on air declares it by its falling edge instead, at the same threshold and hold,
    fixed 2026-09-17 after such windows resolved only at the ceiling). **The
    carrier-drop is only a HINT: `end_of_turn` (or the announced count) is the AUTHORITY for
    burst-end.** On a drop the pipeline runs a *speculative decode*; if the span carries
    `end_of_turn` the burst is confirmed over (reply keys at `burst_airtime + decode +
    turnaround` — the fast-path T1 win, clean-channel A2/A3 numbers unchanged). If it does NOT and
    the ceiling has not elapsed, the drop was a **mid-burst deep fade** (6+ dB QSB, the flat-fading
    Fractor is built to survive): the capture RESUMES — a fade can no longer truncate a burst.
    Only a true `end_of_turn` or the ceiling stops it. **The `"carrier"` resolution is retired**
    (a burst now resolves via `end_of_turn`, `announced`, or `ceiling` — never a fade-truncated
    stop). Proven: a −12 dB mid-burst fade over a 3-frame anchor burst decodes **3/3** (was 1/3);
    a genuinely lost handoff still falls to `ceiling` → sender-timeout recovery (no hang).
  - **The scheduler resolves a listen at the peer burst-end, and reschedules when the peer emits
    late.** Faithful reply-at-burst-end needs the *listening* station's resolution to process
    (in the event queue) before the peer's own listen close — else the reply it generates is
    placed too late for the peer to hear (a spurious timeout). `WallClockSim._streaming_close_time`
    schedules the close at the peer emission's end + a small resolve margin (the carrier-drop
    detection latency), and `reschedule_peer_close` pulls a peer's close in when a burst is
    emitted *after* its window opened. A burst that runs **past** the nominal ceiling is **not
    truncated** (the receiver keeps receiving while the carrier is up — the T1-part-3 fix for a
    burst longer than the under-sized `_peer_burst_frames` window); the ceiling bites only on
    silence.
  - **Decode cost is charged post-capture; detect polls are NOT added to reply latency.** Per §4
    the single `receive()` runs after capture, so the reply keys at `burst_end + decode`. The
    per-poll detect passes ran **concurrently** with the ring filling (during the burst airtime),
    so charging them as post-capture latency (the first cut did) re-prices the leader search as
    reply delay and pushes the reply outside the sender's window — withdrawn; the detect cost is
    a Pi-keep-up/throughput figure (A5/A6), logged, never in the cycle.
  - **R4 containment re-derived from observed events.** `window_can_contain_reply` in streaming
    mode returns `observed_reply_contained` — no initiator window timed out while a peer emission
    was on air inside it — not the mechanically-pessimistic `initiator_window_s >=
    responder_reply_latency_s` (which stays False even when behaviour is fixed). Legacy mode keeps
    the closed-form derivation (the defect signature).
  - **The A3 airtime floor is 4.05 s, not the PRD's 3.23 s** (a measurement-discipline
    correction). 3.23 = `2×1.3167 + 0.6 PTT` used the CostModel `frame_airtime_s`; the **real
    emitted anchor frame is 1.725 s** (the 0.3 s lead-silence bracket + preamble + RRC tail the
    CostModel omits), so the honest floor is `2×1.725 + 0.6 = 4.05 s`. The live station
    (`station_v0_03.py:93`) uses the same CostModel value, so this under-sizing is faithful to the
    field station, not a harness artifact — it is why the anchor cycle measures ~4.5 s. A3's ≤3.7
    target is re-derived to **≤4.6 s (= 4.05 floor + ≤0.5 overhead)** and asserted so.
  - **A1 is 0/0 at burst 1–8 across the whole ladder; burst 16 is the known large-burst
    boundary, measured honestly (review nit 2).** At burst 16 (~15-frame actual) the peer's ACK
    is delayed past the sender's `_peer_burst_frames=1` window by the large burst's decode
    latency — measured in both modes (same timeout family). At (rung 3, 22 dB, seed 1): legacy
    1600/1600 (6 to, 2 coll), streaming **1600/1600** (4 to, 1 coll). *Before* the carrier-drop
    rework streaming truncated to 1554/1600 (the nit-2 observation); the non-destructive
    resume-on-fade incidentally lets those bursts complete, so streaming now matches legacy's
    delivery here. Asserted **as-measured** (both bit-exact on this seed), not as a claimed
    non-regression. The boundary is out of WS2 scope (A1 claimed at burst 1–8); WS3's
    announced-count is the structural fix.
  - **OQ3: the same-base 1.75× guarantee holds; the unequal-base finding is REPORTED, not
    retuned.** Same `_peer_burst_frames` base → the two ceilings always separate (the guarantee).
    The unequal-base sweep found **11/2048 (0.5%)** coincidences within 50 ms — the review's own
    adjudication 3 prediction, a pre-existing `turn.py` property, not a WS2 regression. Recorded,
    not fixed (a gated 1.75× re-derivation is not this workstream's).
  - **R1 degraded cadence, measured (rung 8, burst 8, cpu 1, 900 B, seed 5).** A dropped
    last-frame (`end_of_turn` gone) → receiver silent (`not peer_done` branch) → sender-timeout
    resend → bit-exact via SACK, both close, no new collision. **Median cycle 4.46 s clean →
    5.03 s degraded (+0.57 s); the worst cycle is unchanged (13.24 s, the CONNECT handshake, not
    the drop).** The degraded cost is one sender timeout + one burst resend, far inside the PRD's
    ~one-timeout+one-burst estimate — so the gated option-(b) reply-with-SACK is **not**
    triggered.
  - **FM11 honest scope (review nit 1).** The wallclock FM11 test covers the audio-level
    **missed-burst-end** half (lost `end_of_turn` → sender-timeout recovery → bit-exact via SACK,
    both close). It does **not** cover the k-crossing FM11 also names: the goodput controller stays
    on rung 0 (k=1458) for `rungs=[0,1]` at every SNR (instrumented — no SNR clamp moves `tx_rung`
    off the anchor), so a re-cut never lands and the re-cut-PENDING surface cannot be manufactured
    in the sim. That half — the currency-gated safe point under a delayed/stale ack with a re-cut
    pending — is the fuzzer's `rechunk_delay` scenario (**0/1000 clean**), the safe point's real
    regression guard. Test renamed to what it covers; the k-crossing coverage cited there.
  - **Watterson fading leg — the channel class the gate was missing (review must-fix #2b).** The
    CFO+AWGN-only sim never exercised fading; the carrier-drop fragility lived exactly there. A
    `RadioChannel.fade_profile` now applies a per-emission `channel_sim` Watterson fade
    (`ccir_moderate` 2 ms/1 Hz, `flutter_10hz` 0.5 ms/10 Hz). Gate leg, swept SNR×seed on the
    streaming pipeline, two deterministic invariants on **every** run: **(1) no fade-induced
    truncation** — `"carrier"` never resolves a window (the non-destructive-stop guarantee); **(2)
    honest outcome** — always a clean close, delivery bit-exact OR an honest ceiling/SACK
    non-delivery (a deep null can kill a frame at any average SNR), never a corrupt/partial
    delivery reported as success, cycle bounded. Non-vacuity control: ≥1/6 ccir_moderate seeds
    deliver bit-exact at 26 dB (the pipeline *does* decode through fading). Note the leg is
    conservative on low-Doppler (the 1 Hz fade is under-resolved over a single burst at fs, so the
    fade rate is slower-than-nominal — flagged; the fade still varies over the burst, measured
    RMS 0.96/1.24/0.74 across thirds).
- **2.6 — Acceptance** (the gate that lets WS2 merge). Every target is a
  **(rung, burst, cpu_factor, metric) tuple** (R2); metric definitions: `median_cycle_s` =
  initiator re-key period, PTT-inclusive; `payload_airtime_share` = payload airtime /
  total cycle airtime (the new `WallClockResult` field):

  | # | rung | burst | cpu_factor | metric | target | **AS-BUILT MEASURED (2026-08-29)** |
  |---|---|---|---|---|---|---|
  | A1 | all ladder | **1–8** | 1 | `initiator_timeouts`, `collisions` | **0 / 0** (structural) | **0 / 0** across rungs 0–8 × burst {1,4,8}, all bit-exact ✅ |
  | A1′ | rung 3 | 16 | 1 | boundary | reported | 6 timeouts, **same in legacy** — the large-burst / F1 boundary (WS3), not a regression |
  | A2 | 0–1 | 1 | 1 | `median_cycle_s` | **≤ 3.0 s** | rung 0 **2.84 s**, rung 1 **2.84 s** ✅ |
  | A3 | 8 (anchor) | 1 | 1 | `median_cycle_s` | **≤ 4.6 s** (= **4.05 s** real-airtime floor + ≤0.5 s; the 3.23 s CostModel floor was corrected — the emitted anchor frame is 1.725 s, §4) | **4.47 s** ✅ |
  | A4 | 8 (anchor) | ≥ 8 | 1 | `payload_airtime_share_cycle` | **≥ 70%** (VARA 85%; ACK gap is WS4's) | burst 16, 8 kB: **0.73**; 12 kB: **0.79** ✅. *Fast rungs 0–1: ~0.36 (short frames don't amortize the reply; the anchor is where ≥70% is met pre-WS4)* |
  | A5 | 8 | 1 | 10 | `median_cycle_s` | reported; **≥4× port decode requirement** (§4) | M4 **4.47 s** → Pi **6.93 s** (+2.46 s decode); 1 stray timeout at Pi-class. Port: anchor decode ~0.88 s → ≤0.2 s, ≥4× (denominated in `M4_PER_SLOT_S = 0.07` s vs 0.334 s measured for one `receive_burst`, 4.8× apart and unreconciled) |
  | A6 | 0–1 | ≥ 8 | 10 | decode backlog | reported; same ≥4× requirement (§4) | covered by A5's ≥4× (the top-rung backlog is the same decode-inner-loop shortfall) |

  A1 (burst 1–8) and A2–A4 are green outright; A1′ (burst 16) is the recorded large-burst
  boundary (pre-existing, legacy-identical); A5–A6 are honest-reporting gates — the numbers
  appear in the sim's JSON / test output with their tuples, and the port requirement is
  restated from them, or the run fails (a silent pass is the failure).

  **AS-BUILT (2.6, landed 2026-08-29).** Two things landed, both additive: the **paired
  legacy-vs-streaming uplift** in the par benchmark, and the **WS2 acceptance leg** in the
  integrated pipeline. The A-table tuples above were measured and asserted by stage 2.5
  (`arq/tests/test_wallclock_sim.py`); 2.6 does not re-derive them — it (a) verifies they still
  pass, (b) produces the paired ratio the workstream exists for, and (c) makes both a
  one-command gate.

  - **The paired comparison is the WS2 result** (`arq/par_bench.py`: `paired_session`,
    `paired_goodput_vs_snr`, `paired_cycle_vs_burst`, `run_paired`; `--paired` in
    `scripts/run_par_benchmark.py`). Every point runs the SAME operating tuple (profile, SNR,
    payload, burst, cpu, seed) through BOTH `WallClockSim(streaming=False)` (legacy, T1) and
    `WallClockSim(streaming=True)` (uplift), so the improvement is a **direct ratio at each
    point** — not a cross-seed comparison. `WallClockSim.run()` and `TurnSession` are
    untouched; the flag was already the 2.5 switch, so this is pure instrumentation.

  - **The headline uplift, measured** (each carries its operating point, `CLAUDE.md`). The
    cadence half, `cycle_vs_burst` at **awgn4k, +16 dB, full ladder** (NOT rung-pinned — the
    rate controller climbs off the anchor at this SNR), paired, 2 seeds, `median_cycle_s`,
    totals across seeds for timeouts:

    | burst | cpu | legacy cycle | streaming cycle | cycle ratio | legacy to | streaming to |
    |---|---|---|---|---|---|---|
    | 1 | 1 | 4.47 s | **2.88 s** | **0.64× (faster)** | 18 | **0** |
    | 16 | 1 | 5.18 s | **4.07 s** | **0.79× (faster)** | 14 | **0** |
    | 1 | 9 (Pi) | 6.73 s | 6.42 s | 0.95× (barely) | 12 | 4 |
    | 16 | 9 (Pi) | 6.73 s | **13.59 s** | **2.02× (REGRESSES)** | 16 | 12 |

    The delivered-goodput half, one clean point (awgn4k, +16 dB, burst 8, cpu 1, full ladder,
    single paired session): legacy **77 bps** cycle 5.18 s (7 timeouts, 3 collisions) →
    streaming **169 bps** cycle 4.07 s (0 / 0) — **cadence 0.79× (faster), delivered
    goodput 2.18×**, both bit-exact. This is the T1 inversion as a delivered rate. (The
    rung-**pinned** anchor cadence — A2/A3 above, and the acceptance leg — is measured
    separately: fast rungs 2.84 s, anchor 4.46 s.)

  - **Where streaming does NOT beat legacy — reported, not hidden.** At **burst 16 + cpu 9
    (Pi-class)** streaming's cycle is *worse* than legacy's (13.59 s vs 6.73 s, 2.02×). This
    is the pre-WS3 large-burst backlog compounded by the Pi decode ratio: a 15-frame burst's
    post-capture decode (charged at 9× M4) pushes the reply late, and the reply-at-burst-end
    machinery gains nothing when the decode itself is the bottleneck. Delivery does not
    regress (bit-exact, no corrupt-as-success), but the **cadence does** — the exact A5/A6
    "quantified port requirement" surface, at the exact operating point (burst 16, Pi). The
    fix is WS3 (announced count → no 15-frame blind burst) plus, conditionally, the Phase 3
    port (≥4× decode) — conditional because the 2026-09-13 owner gate chose a language, not a
    decision to port, and Stage 0 (`prd_rust_port.md` §9) is a kill gate. The ≥4× target is
    denominated in `M4_PER_SLOT_S = 0.07` s while the bench measured 0.334 s for one
    `receive_burst` — 4.8× apart and unreconciled, so it cannot currently carry a decision. The
    `--paired` JSON flags it with `cycle_ratio ≥ 1` and it rides the honest record.

  - **The acceptance leg** (`scripts/run_acceptance.py` section F, `--only F`, ~40 s). Runs
    the four A-table tuples (A1 T1-inversion, A2 fast-rung ≤3 s, A3 anchor ≤4.6 s, A4 anchor
    share ≥70 %) at the pinned tests' exact operating points **plus** a smoke paired-uplift
    check (T1 inverted AND cadence lifted), so "streaming inverts T1 and lifts cadence to
    VARA-class" is a one-command go/no-go. Measured: A1 legacy 6/3 → streaming 0/0 bit-exact;
    A2 rung 0/1 = 2.84 s; A3 anchor = 4.46 s (≤4.6, the 4.05 s airtime floor + overhead);
    A4 anchor burst-16 = 0.771 share. `--full` runs the full paired sweep instead of the
    smoke check; the smoke leg keeps the gate fast.

Every number carries its operating point (rung, burst, cpu_factor, metric) in prose, commit,
and the sim's JSON output (`CLAUDE.md` measurement discipline).

---

## 6b. WS2 — COMPLETE (2026-08-29)

**The build is closed.** WS2 replaced the blocking record-full-window / decode / reply loop
with continuous-capture reply-at-burst-end (ARDOP/VARA's structure), proven on the wall-clock
sim before it flies. What was proven, and the honest caveats it ships with:

**Proven (evidence class: sim / wall-clock).**

- **T1 is inverted.** At the field config (anchor rung 8, +12 dB) the legacy full-window path
  times out every data turn and collides (6 timeouts / 3 collisions on the reproduction);
  streaming, driving the SAME stations over the SAME causal channel, keys the reply at
  burst-end and lands it inside the sender's window — **0 timeouts, 0 collisions**, bit-exact.
  Asserted across the whole ladder × burst {1,4,8} (A1), and as a paired direct comparison
  (`test_flip_streaming_inverts_the_legacy_defect_on_the_same_stations`,
  `test_run_one_session_streaming_flag_routes_the_receive_model`).
- **Cadence lifted to VARA-class.** The re-key cadence collapses from the legacy several-second
  timeout-inflated cycle to the per-rung §6 targets: fast rungs 0–1 at burst 1 to **2.84 s**
  (≤3 s, A2); the anchor to **4.46 s** at burst 1 (airtime-bound, A3). The payload-airtime
  share at the anchor with 16-frame bursts reaches **0.77** (≥70 %, VARA's structural 85 %
  less the ACK gap; A4). The direct paired ratio: **0.64–0.79× cadence** (faster) and up to
  **2.18× delivered goodput** on the AWGN grid, cpu 1.

**Honest caveats (the pre-WS4 / pre-WS3 boundary the deploy inherits).**

- **The uplift is vs OUR OWN legacy, not vs the incumbents.** Every ratio here is streaming
  vs the T1-defective full-window baseline this workstream was built to remove. It is the
  pre-WS2-vs-post-WS2 number, not a par claim against VARA/PACTOR. The par table (WS7) overlays
  the streaming curve on the incumbents separately; the gap that remains is WS4's (the anchor's
  full-frame ACK) and the deep-SNR robust mode's.
- **The anchor cycle is still > 3 s (airtime-bound), NOT ≤3 s.** The anchor reply is a full
  data frame (1.725 s emitted), so the airtime floor is 2×1.725 + 0.6 PTT = **4.05 s**; the
  ≤3 s target is meaningful only at the fast rungs pre-WS4 (A2). The A3 target is ≤4.6 s and is
  met at 4.46 s — the anchor's path to ≤3 s is WS4's cheap control reply, not this workstream.
- **Burst 16 truncates / regresses pre-WS3.** At burst 16 the peer's ACK is delayed past the
  sender's `_peer_burst_frames=1` window by the large burst's decode latency (measured in BOTH
  modes — same timeout family, not a WS2 regression; A1′). At burst 16 + Pi-class cpu the
  streaming *cadence* is worse than legacy's (2.02×, above) — the large-burst backlog the C
  port + WS3's announced count fix. Reported, delivery non-regressing.
- **The fading leg is conservative.** The wall-clock fade leg under-resolves a 1 Hz Doppler
  over a single burst (the fade rate is slower-than-nominal — flagged, `RadioChannel`
  docstring), so the fading-channel cadence is measured on a conservative fade; the invariants
  (no fade-induced truncation, honest close) hold on every seed.
- **The station deploy inherits the FD1 defect.** WS2 ships the `StreamingCapture` contract +
  the sim and mock backends only; the **sound-card backend is out of WS2** (OQ5, §8) — its
  drop-free callback-ring smoke is hardware-measurable, not sim-measurable, and lands in the
  hardware-integration task before WS7.3. The live station's link-layer telemetry is still
  hardcoded (`sess.on_burst(heard, 10.0, None)`, the FD1 station defect in `CLAUDE.md`'s open
  questions); the sim measures the real values, so the deploy inherits the fabrication until
  the station is rewired. Pre-v4 streaming is **sim-only** (§3.4): the field needs WS3.

**Files.** `arq/par_bench.py` (paired families), `scripts/run_par_benchmark.py` (`--paired` /
`--streaming` / `--legacy`), `arq/tests/test_par_bench.py` (paired + streaming tests),
`scripts/run_acceptance.py` (section F). `arq/turn.py`, `arq/wallclock_sim.py` logic,
`modem/`, `arq/link.py` untouched (consume the 2.5 `streaming` flag only).

---

## 7. Cost side — what this forecloses, wire implications, the disproving measurement

- **Wire implications: none pre-v4 — verified.** WS2 uses only fields already on the wire:
  `end_of_turn` and `more_queued` (bits 12/13 of the frame header, `arq/frame.py:154`) and
  the last-heard DATA count. The frame version field is a 2-bit field saturated at 3
  (`_VERSION = 3`, `frame.py:58`), so there is no room for a new field without v4 — and WS2
  deliberately needs none. The announced-burst-length field is a **v4/WS3 item**; §3.4 designs
  the hook for it and degrades gracefully to `end_of_turn` + ceiling pre-v4. **A gated wire
  change is NOT in WS2's scope.** Confirmed against `frame.py` header layout.
- **What it forecloses.** (1) The elastic-window design is foreclosed by choice (already
  reverted, `turn.py:259`) — WS2 does not reopen it. (2) The blind fixed-record receive is
  retired from the live path; anything that depended on a full-length record (none in the turn
  loop; the loopback self-tests keep `record`) must migrate. (3) A future *fully synchronous*
  PACTOR-style cycle is foreclosed for the deployable — WS2 commits to the asynchronous
  detect-and-reply structure (the right call given adaptive burst sizing and no shared clock;
  PACTOR's 1.25 s is explicitly not our target).
- **The measurements that would prove the design wrong** (revised per review R4 — the
  instrument's current containment derivation is invalidated by the fix itself:
  `_responder_reply_latency_s` sums longest-window + longest-decode + key-up and
  `_initiator_window_s` reads `listen-open` *ceilings* off the timeline, so once the ceiling
  is no longer waited out, `window_can_contain_reply` computed that way stays mechanically
  pessimistic even when behaviour is fixed. Both derivations are re-derived from **observed
  timeline events** — actual reply key-up minus burst end, against the sender's observed
  window — as 2.5 work; the behavioural assertions are primary):
  1. After 2.5, at the field config on the streaming backend: `initiator_timeouts > 0` or
     `collisions > 0`, or `median_cycle_s` (initiator re-key period) fails its per-rung §6
     target at cpu_factor = 1 → reply-at-burst-end refuted, no merge.
  2. Streaming detection rate on the attenuated-real-burst leg < the fixed-window ROC at
     −6 dB@4k → the sliding detector is losing bursts the record caught; streaming trades T1
     for a worse miss rate — no merge.
  3. (R5) The faded in-session leg: streaming decode rate or two-look Chase delivery at
     −5/−6 dB below the full-window baseline → the prior-constrained onset design is
     refuted, no merge of 2.4.
  All three are named `wallclock_sim` / ROC / sweep outputs, not judgment calls.

---

## 8. Gate record

- **Owner pre-authorization (2026-08-29):** "keep going with WS2, 3 and 4." This authorizes
  proceeding through the WS2 cycle (Research → Solution → Review → Gate → Code); it does not
  waive the review step.
- **Adversarial review completed 2026-08-29** (Fable adversarial design review): verdict
  **approve-with-changes** — full verdict appended below. All required changes (R1–R6),
  factual corrections (E1–E5) and open-question adjudications were applied to this PRD's
  body on 2026-08-29, before code: §3.2 (OQ5), §3.3 (R5), §3.4 (E1/R1/E5/OQ4), §3.6
  (E4/R6), §3.7 (R1 option (a); option (b) recorded as a candidate gated delta), §4
  (R2/R3/E2/E3), §5 (R4/R1/R6/E5), §6 (R2 tuple table, R3 instrument items, OQ1/OQ3
  sweeps), §7 (R4), §9 (adjudications recorded).
- **⚑ OWNER VETO POINT — OQ5 adopted under the standing WS2–WS4 authorization:** the
  **sound-card backend moves out of WS2** to a hardware-integration task that must land
  before WS7.3; WS2 ships the `StreamingCapture` contract + sim + mock backends only
  (§3.2). The reviewer marked this "owner call"; it is adopted here under the owner's
  pre-authorization and flagged visibly so the owner can veto before or during the build.
- **Merge bar:** the §6 2.6 acceptance tuple table on `arq/wallclock_sim.py`, with the T1
  defect assertions rewritten to the per-rung targets in the same commit that lands 2.5
  (at the anchor the old `median_cycle_s ≥ 3.0` defect assertion cannot simply invert — the
  airtime floor is 3.23 s, §4). "646 tests green" is explicitly not the bar for a
  design-touching change (todo WS7.2).
- **Owner gates, 2026-09-14** (after the on-air WS2 bench and the Pi-class investigation,
  `docs/bench_results/ws2_on_air_2026-09-14.md`). All three were decided on the evidence and
  recommendations presented that day ("1 & 2 agree with your recommendations, proceed" / "And 3 too").
  1. **Pi-class delivery is reported, and the mechanism is gated.**
     - At `cpu_factor` 10 detect keep-up is below 1 (0.31–0.57), so delivery is phase luck: 8/10
       seeds on the tree, 1/10 after any receive-cost change, a lock-step T1.
     - `test_A5_A6_streaming_pi_class_…` asserts delivery at M4 only and reports it at Pi class.
     - A strict xfail, `test_pi_class_detect_keeps_up_in_real_time` (margin ≥ 1 and bit-exact),
       pins the fault and must flip when it is fixed.
  2. **Streaming detection on a CPU budget.** This amends §3.3, where the per-poll detect runs on every poll.
     - A per-poll detect runs only while cumulative detect time, plus one pass, stays within a
       fraction of elapsed capture time.
     - Localization walks the same grid within the same budget, reusing per-poll results where it
       cannot afford a fresh pass.
     - An onset is confident only if every earlier grid position was evaluated; otherwise it
       takes the decode-anyway fallback, so a skipped gap never becomes a late onset.
     - Burst end stays the energy tracker's job, and at M4 the budget never binds.
     - *Falsifier:* no Pi-class margin ≥ 1 with ≥ 8/10 delivery over 10 seeds, or any cpu_factor 1
       pin, span-sweep cell or on-air timing regressing.
  3. **Anchor-first decode when the burst length says "one anchor frame".**
     - A receiver-only reordering of the two WS2.y decode passes. When the energy-measured burst
       length is unambiguously closer to one anchor frame than to any whole number of frames at the
       commanded rung, the anchor pass goes first (the M7 control order).
     - Ambiguous lengths keep the current order, so a wrong guess costs one pass, as today.
     - It targets the ~0.6 s two-pass final DISCONNECT turn measured on air.
     - *Falsifier:* any decode-rate loss, or no cut in that turn's reply latency.
     - **Outcome, 2026-09-14 night: built exactly as gated, gates green, falsifier tripped in sim — not merged.**
       Anchor-first iff the tracker's estimate (carrier drop − carrier up) is within 0.2 s of one anchor frame
       (1.317 s) and ≥ 0.1 s closer to it than to any `CostModel.burst_s` length of the plan's other rungs.
       Full suite 1840 passed; wall-clock gate and Pi sweep byte-identical; the +12 dB field pin unchanged.
       It does not cut the targeted turn: the energy tracker reads a one-frame anchor burst long — 1.4 s at most
       poll phases (40 random phases, `sim`: 1.3 s ×10, 1.4 s ×29, 1.5 s ×1, mean +0.061 s) — and 1.4 s is always
       within 0.1 s of a data burst (rung 7 × 2 frames 1.383 s, rung 0 × 5 1.419 s, rung 6 × 3 1.442 s, rung 5 × 4
       1.517 s). So it fires on 10/40 anchor windows (0/40 against rungs 1 and 7), never in the gate sessions,
       and the field session's DISCONNECT window still takes two passes. It false-fires on 13/160 data bursts
       (one extra pass each, no frame lost). A fixed −0.075 s offset does not repair it (29–39/40 on rungs 3/5/6,
       still 0/40 on rungs 0/7, rung-6 data false-fires 5/80). Thresholds were not tuned. Parked on local branch
       `decision3-anchor-first-falsified` (`267ae20`); evidence `~/fractor-bench-data/2026-09-14_decision3_gates/`.
       Reopening needs a new owner call on the length estimator (e.g. CFAR-precise burst edges instead of the
       0.1 s-polled energy tracker).
     - **Research for that call, 2026-09-15 night (`sim`/`passband-sim`; not gated, nothing merged).** The anchor
       1-frame burst is 1.3246 s as emitted; its nearest data burst is 66.7 ms away with rung 7 in the plan
       (n=2), 91–230 ms otherwise, so an estimator needs total error under ~33 ms. Candidates measured over 20
       onset phases, CFO 8 Hz, rungs 0–8: today's tracker +15…+85 ms bias, ±22–49 ms (AWGN), ±100–300 ms (fading);
       CFAR onset + refined end has outliers to +1 s; a half-power edge estimator is exact on AWGN but collapses when
       a fade hits an edge. A lean envelope estimator ("L6": in-band power in 1 ms bins, 5 ms smoothing, threshold at
       noise floor + 6 dB, evaluated only in three short regions placed from the tracker's edges; 0.09 of one anchor
       slot of CPU) reads −5.1…+1.0 ms ±0.0–4.3 ms on AWGN +10/+17/+25 dB and −11 ±33 ms on moderate fading +17 dB.
       With bias −2.6 ms, τ 20 ms and a 10 ms margin it fires on 20/20 anchor bursts on AWGN (12–19/20 fading) and
       false-fires 0 on AWGN data, ≤ 3/91 fading. A decoding-based probe is not cheaper: there is no header outside
       the codeword, so any probe is a full slot decode. Prototype (scratch, not merged): the +12 dB field session's
       DISCONNECT turn goes from 2 passes to 1, its reply latency 0.35 → 0.07 s, bit-exact; wall-clock gate 9/9 with
       key-downs, timeouts, collisions and median cycle unchanged; 47 anchor-first windows over 20 AWGN/fading
       sessions re-decoded in today's order with 0 frame differences. Not run on it: full suite, Pi sweep. Main risk:
       bias and τ are sim-calibrated, and a real radio's AGC and SSB filter shape both edges. Evidence
       `~/fractor-bench-data/2026-09-15_d3_estimator_research/`.
     - **Real-capture check of that calibration (`SSB-pair`, same night).** 2026-09-13 single-frame ladder captures
       (rungs 0–8) through the radios' own receive chains, 2026-09-14 station fail-window dumps, and AirSpy session
       recordings as a no-AGC control. L6 error at the resolving drop: IC-7300 RX (~21 dB in-band) −2.8 ±0.5 ms over
       66 captures, anchors −2.8 ±0.4 ms (18); FTX-1F RX (18–28 dB) +3.9 ±3.0 ms over 89, anchors +6.5 ±1.0 ms (18) —
       its longer receive decay tail (fall 7–11 ms against the IC-7300's 3–4 ms) explains the offset. With the sim
       rule: anchors fire 18/18 on each radio plus 6/6 IC-7300 in-session; data false-fires 0/48 and 0/71; worst
       post-bias error 11 ms. One calibration fits both (centre ≈ +1.8 ms → worst 6.6 ms). Limits: at ~3–4 dB in-band
       (TX-500 RX, and band-limited noise injected into real captures) it misses anchors and, with those errors
       applied to near-anchor lengths, false-fires on rung 7 × 2 and 0 × 5; at ≳ 40 dB (AirSpy only) transmitter
       keying artifacts — an IC-7300 key-down transient 377 ms before RF, keyed noise pedestals on the FTX-1F and
       TX-500 — pull the onset 340–690 ms early, so far causing only missed fires. Not measurable from existing data:
       false fires on real near-anchor-length data bursts (rung 7 × 2, 1 × 5, 0 × 5 have never been transmitted).
       Suggested additions before a gate: a low-SNR guard (evaluate only when L6's plateau-over-floor ≥ ~8 dB, a
       hypothesis until swept) and possibly a high-SNR clamp (threshold max(floor + 6 dB, plateau − 30 dB), untested).
       Tables: `real_captures/ladder_analysis.txt`.
     - **On-air evidence, megatest block J, 2026-09-15 morning (`SSB-pair`, recordings only, no protocol code;
       `docs/bench_results/megatest_2026-09-15.md`).** Real near-anchor multi-frame bursts were transmitted for the
       first time (rung 7 × 2, 1 × 5, 0 × 5, 2 × 5, two trials each, both directions). With the rule as researched
       (τ 20 ms, margin 10 ms, calibrations −2.6 / +1.8 ms and the per-chain ladder values) L6 false-fired 0 times on
       16 data bursts and fired 4/4 on anchors; the closest data burst would need 41.6 ms more error. L6 error on
       multi-frame bursts: IC-7300 RX −3.2 ±0.6 ms, FTX-1F RX +4.1 ±1.1 ms, consistent with the single-frame ladder;
       no AGC pumping at frame boundaries. A rung-8 anchor drive sweep gave the SNR axis: L6's plateau-over-floor
       ratio tracks SNR@4k + 1.5 dB; at the IC-7300 receiver anchor firing fails between +4.8 and +1.4 dB@4k, with
       both catastrophic errors (−79, −351 ms) at a ratio of 4.3–4.4 dB; a guard evaluating the rule only at ratio
       ≥ 8 dB (≈ SNR@4k ≥ +6.5 dB) keeps the worst error at 10 ms on these data — a hypothesis until multi-frame
       bursts are recorded at low SNR. Correction to the real-capture check: on the AirSpy (no AGC) 5 of 33 IC-7300
       transmissions also show a trailing +95…+108 ms artifact at high SNR, inside rung 1 × 5's fire window, which
       a no-AGC receiver could false-fire on and the ratio guard would not stop; neither radio receive chain passes
       it on. Evidence `~/fractor-bench-data/2026-09-15_megatest/blockJ/`, `blockJ_sweep/`.
- **Owner gate, 2026-09-14 (option A): a third decode pass at the anchor.** WS2.y's data passes
  are the last two distinct commanded rungs. Once a responder has commanded two non-anchor rungs,
  neither pass is the anchor. An ACTIVE station cannot anticipate the peer's DISCONNECT, which
  flies the anchor (M7), so every DISCONNECT went undecoded and the session never closed. This
  happened on air in sessions 110 and 111 (`docs/bench_results/ws2_on_air_2026-09-14.md`).
  - Rule (`AdaptiveLink.rx_pass_plan`): when neither of the first two passes is the anchor and
    both decode nothing, run a third pass at the anchor. It adds no decode to a window that
    decodes on pass 1 or 2, and one to a window that fails both.
  - Counters: `anchor_rescues` counts a pass-3 success as a rescue, like a pass-2 success.
    `last_decode_passes` (1–3) is the per-window count. The streaming ledger charges exactly that
    many passes of `n_slots`, and the CPU model prices the ledger. `rescue_passes` counts
    passes beyond the first.
  - *Falsifier:* a DISCONNECT keyed after two off-anchor commands going undecoded in the sim
    (`test_g5_…`) or on the session-111 capture (`test_g6_…`), or the ledger charging a pass
    the link did not run (`test_parity_ledger_charges_the_third_anchor_pass`).

### Appended review verdict (verbatim; headings demoted one level to nest here)

#### Adversarial review (Fable, 2026-08-29) — verdict: **approve-with-changes**

The core hypothesis is sound and correctly sourced: reply-at-burst-end is ARDOP/VARA's structure (`prior_art_arq.md`), the T1 numbers match `wallclock_sim` and the WS0.1 record exactly (2.817 vs 5.709 s, 6 timeouts, 3 collisions, 5.05 s / 0-of-22), the wire audit is correct (`frame.py` bits 12/13, `_VERSION=3` saturated — no wire change pre-v4), and stage ordering (sim backend first) is the right lesson. Five findings must land in the PRD before code; none demands a redesign of the shape.

##### Required changes, ranked

**R1 — The missed-burst-end path is mis-specified against the state machine it promises to preserve (blocks 2.5).** §3.4(3)/§3.7 say the receiver "stops at `listen_s` and replies… costs one extra turnaround." It does not. `TurnSession._on_frames`, on data-with-no-`end_of_turn`, takes the `not peer_done` branch: state → LISTENING, returns a **pure-listen action with a fresh full `_recovery_listen()`** — no reply, deliberately (don't transmit over a mid-burst peer). The true degraded sequence is: receiver silent on a new anchor-priced window (~37 s at burst 15, responder role); *sender* times out at its own ceiling (~2.8 s) and resends the **whole burst** (`_on_timeout`, `_sent` non-empty); receiver decodes the repeat and replies then. Cost ≈ one sender timeout + one full burst airtime, not one turnaround — and since the review's own extent-bound work shows tail frames are the fade-vulnerable ones, this is the *common* degraded path at deep SNR/QSB. Under correlated tail fades the repeats can lose `end_of_turn` again, `retries` climbs, and retry exhaustion chains into **F1 silent truncation** (`fuzz_findings_2026-08-29.md`). It does not re-create T1's collision signature (the receiver stays silent; windows now contain replies), but the ceiling arithmetic in §3.7/§4 is not honest about it. Choose explicitly: (a) keep semantics and rewrite §3.7 + failure-mode 5 to this sequence with its measured degraded cadence, or (b) gate a state-machine delta (reply-with-SACK at the ceiling when the air has been quiet ≥ turnaround+guard past the last decoded frame) as its own reviewed design change. Failure-mode 5's assertion as written tests behaviour the preserved machine cannot produce.

**R2 — The §4/§6 cycle arithmetic omits the reply's own airtime and names no metric or rung.** The "cycle ≈ 2.8–3.0 s at Pi, well-inside-3 at M4" figures are a one-way reply latency. The instrument's `median_cycle_s` — the initiator re-key period, the metric that matches both the 8.4 s field figure and VARA's 6.2 s — includes the reply frame, and Fractor's ACK is a **full anchor frame** (1.3167 s; the 100 %-cost-ACK gap, `prior_art_arq.md`). Recomputed at anchor, burst 1: 2 × 1.3167 airtime + 0.6 PTT + decodes ≈ **3.4 s at cpu_factor 1, ≈ 4.7 s at 10**. ≤3 s full-cycle at the *anchor* is unreachable pre-WS4 on pure airtime (2.63 + 0.6 = 3.23 s) — and the existing T1 test pins `median_cycle_s >= 3.0` as the *defect* signature at M4, so 2.6's inverted assertion cannot go green at that operating point. State the metric and the rung: either "≤3 s at burst 1 at rungs ≤ N" (it passes easily at rung 0/1: ~1.2 s) or re-derive the target. Every acceptance number needs its (rung, burst, cpu_factor, metric) tuple.

**R3 — The mutually-exclusive claim is computed against serialized decode, contradicting the PRD's own incremental pipeline; and the decode-placement model is unspecified.** §3.1/§3.3 decode frames as they arrive; §4 charges burst-N as N serial decodes after capture. Per-frame decode/airtime ratio at cpu_factor 10 (budget `_operating` cells × 0.07 anchor): **anchor 0.88/1.32 ≈ 0.67 — keeps up**; rung 1 0.415/0.224 ≈ **1.85**, rung 0 0.547/0.263 ≈ **2.08 — fall behind**. So "the anchor is the binding case" is wrong for burst ≥ 8: the anchor is where incremental decode keeps real-time and the top rungs are where backlog accrues. The **≥4× C-port figure survives** (anchor burst-1 comfort: 0.88 → ≤0.2 s = 4.4×, which also covers the 2.1× top-rung keep-up), but re-derive the table under a stated placement model: single-threaded poll loop, ring filled concurrently, detect+decode serialize on the poll thread and delay subsequent polls. Then make `CpuModel` charge exactly that (per-frame incremental + per-poll detect) with a model-vs-implementation parity test — the `test_cost_model_burst_structure_matches_what_the_phy_transmits` precedent. Unbudgeted instrument work this implies: `acq_detect` is not loadable through `CpuModel.from_budget`'s `rung_{n}_decode_*` key scheme; `WallClockResult` has **no payload-airtime-share field** (2.6 asserts ≥70 % against a metric that does not exist); both are S-sized but must be in the 2.3/2.4 budget.

**R4 — Disprover 1 is measured by a derivation the fix invalidates.** `_responder_reply_latency_s` = longest-window + longest-decode + key-up, and `initiator_window_s` reads `listen-open` ceilings off the timeline. After 2.5 the ceiling is not waited out, so `window_can_contain_reply` computed this way stays mechanically pessimistic (a 28 s rung-2 ceiling still logs as the window) even when behaviour is fixed. Re-derive both from observed timeline events (actual reply key-up − burst end), or the named disproof can neither fire nor pass meaningfully. The behavioural half (`initiator_timeouts == 0`, `collisions == 0`, `median_cycle_s` at named points) is the real disprover; keep it primary.

**R5 — In-session onset localization (OQ2) needs a design constraint, not a reviewer blessing (blocks 2.4).** The PRD's own citations show the seam is real: a decodable faded burst reads CFAR ≈ 23 (`link.py:333`, gate PRD v3) while the 4 s AWGN **noise max is 27.7** — the distributions *overlap*, and the sliding sub-window (~0.1–0.5 s) is an operating point the ROC never measured (k is already flagged window-length-dependent). Worse, the Chase feed threshold is `feed_k ≈ 30 > 23`: if the sliding detect additionally decides which audio reaches `receive_burst` in-session, deep-SNR looks vanish and the −5/−6 dB combining result (0/24 solo, 5/6 with two looks) is silently forfeited. Required design: (a) in-session the onset search is **prior-constrained** — the reply is expected at turnaround ± guard after own key-down, and the `reply_at_s` instrument (`station_v0_03.py`, parked scheduled-listen PRD) already measures that distribution; (b) a **decode-anyway fallback** from fixed slot offsets when no confident onset, so a localization miss degrades to today's cost, never to a lost burst or a lost Chase look. Named settling experiment (2.4 merge gate, alongside failure-mode 2): streaming onset localization + decode on *faded in-session* bursts — CCIR moderate, 1 Hz Doppler, +6…−6 dB@4k, sliding-window length swept — scored on onset error, decode rate, and the −5/−6 dB two-look Chase leg, all vs the full-window baseline. Evidence class: sim.

**R6 — Re-baseline §3.6 on the landed F2 fix, and add its timing-layer scenario.** The `_ack_synced` bullet describes the pre-fix state: the "known limit… future bidirectional flow" scoping was *disproven* by the fuzzer in today's one-directional flow (delayed KEEPALIVE) and the currency-gated safe point landed 2026-08-29 (`_consume_ack`: ack must be current — `cum_abs ≥ _max_sent_abs + 1` — and monotone). Verdict on the interaction the review was asked to check: **the fix holds under reply-at-burst-end** — the currency gate is frame-content-based, not clock-based, so acks arriving earlier/un-window-quantized cannot weaken it (an earlier ack that covers the in-flight span is simply current). But R1's degraded path manufactures exactly F2's surface at the timing layer: missed burst-end → sender timeout re-key → the receiver's eventual reply arrives one turn stale. Add a wallclock scenario: last-frame drop at the k-crossing rungs (0↔1) with a re-cut pending, assert bit-exact delivery — the audio-level analogue of `rechunk_delay`, which the frame-level fuzzer (one-turn-deep delay adversary) cannot fully exercise.

##### Open-question adjudications (§9)

1. **Poll cadence** — agree: measured sweep before the sound-card backend, non-blocking. Add: `acq_detect` = 0.2488 was measured at full-window length; measure detect cost *per second of audio vs sub-window length* at the sliding operating point, jointly with R5's sweep.
2. **In-session detect** — adjudicated in R5: a faded in-session onset-miss is a **new failure mode** (it can eat the Chase regime), not covered by the ceiling; prior-constrained search + decode-anyway fallback required. Blocks 2.4.
3. **Seize asymmetry** — answered from evidence: the 1.75× guarantees separation **only when both ends share the same `_peer_burst_frames` base**; `_listen_for(n)` vs `_listen_for(m)×1.75` can land arbitrarily close (e.g. initiator expecting 4 frames: 6.77 s vs responder expecting 2: 7.23 s — a 0.46 s gap, inside Pi-class detect-poll latency ~0.7 s). This is a pre-existing `turn.py` property, not a WS2 regression — streaming *removes* the decode-latency jitter that eroded the old margin (at Pi ratios a 2.8 s silent-window decode ate the entire 2.11 s margin on current code). Build-stage check: wallclock sweep over (peer-burst-A, peer-burst-B) ∈ [1..16]² × ladder asserting zero simultaneous seizes; re-derive 1.75× only if it fails. Non-blocking.
4. **v4 sequencing** — WS2 may merge pre-v4 for sim. The **field** needs WS3: pre-v4, correlated tail fades repeat the R1 degraded path until retry exhaustion, which is F1's silent-truncation chain. Since the field is gated behind WS7.2, which contains WS3, they need not merge together — record "pre-v4 streaming is sim-only" in §3.4. Answered from evidence (F1 + the `not peer_done` semantics).
5. **Sound-card backend** — recommend **defer out of WS2**: its only merge gate (drop-free callback-ring smoke) is hardware-measurable, not wallclock-measurable, so it cannot meet the workstream's own "nothing merges unproven on the sim" bar. Keep the `StreamingCapture` contract + sim + mock backends in WS2; the sound-card implementation (generalized `TwoCardLink`) moves to a hardware-integration task before 7.3. Owner call.

##### The disproving measurements (revised per R4)

1. After 2.5, at the field config on the streaming backend: `initiator_timeouts > 0` or `collisions > 0`, or `median_cycle_s` (initiator re-key period) fails its restated per-rung target at cpu_factor 1 → reply-at-burst-end refuted, no merge.
2. Streaming detection rate on the attenuated-real-burst leg < fixed-window ROC at −6 dB@4k → no merge (kept from §7).
3. New (R5): the faded in-session leg — streaming decode rate or two-look Chase delivery at −5/−6 dB below the full-window baseline → the onset design is refuted, no merge of 2.4.

##### Factual errors found in the PRD

- **E1** §3.4(3)/§3.7: "the receiver stops at `listen_s` and replies… one extra turnaround" — contradicted by `arq/turn.py` `_on_frames` (`not peer_done` → LISTENING, fresh recovery window, no reply). See R1.
- **E2** §4: Pi burst-1 cycle "≈ 2.8–3.0 s" / M4 "well inside 3 s" — omits the reply frame's airtime (1.3167 s at anchor) and sender-side decode; against `median_cycle_s` the numbers are ≈3.4 s (M4) / ≈4.7 s (10×). See R2.
- **E3** §4: "the anchor is the binding case" — true for burst-1 latency only; under the PRD's own incremental pipeline the top rungs bind for burst ≥ 8 (decode/airtime 1.85–2.08× vs anchor 0.67× at cpu_factor 10). See R3.
- **E4** §3.6: the `_ack_synced` known-limit text is stale — the one-directional reachability was proven (fuzzer F2) and the currency-gated fix landed 2026-08-29; the PRD describes pre-fix code. See R6.
- **E5** §3.4/§2.1 (minor, inherited): "role asymmetry … so two stations never seize simultaneously" — holds only for equal burst-expectation bases; the PRD's own OQ3 half-acknowledges this. See adjudication 3.

All other load-bearing citations verified against source: T1/WS0.1 numbers, `cpu_budget.json` cells (`acq_detect` 0.2488, rung-8 operating 1.2582, rung 0/1 operating 0.781/0.593), frame header bits 12/13 and `_VERSION=3`, `station_v0_03.py:93`/`:468`, `hardware.py:128`/`:203`/`:303`, `otalink.py:298`/`:337`/`:383`, k=30 / [27.7, 33.1] / IDLE-only gate / ratio-23 fading measurement, ARDOP 160+160+400 ms, VARA 6.2 s/85 %, PACTOR 0.96+0.12+0.17.

**Summary for the gate record:** approve-with-changes. The shape (ring-buffer capture, detect-as-trigger, reply-at-burst-end, ceilings) is right and correctly baselined on ARDOP/VARA. Before code: R1 (the missed-burst-end path must be re-specified against the real `not peer_done` semantics or a state-machine delta gated explicitly), R2 (cycle metric + rung named; anchor burst-1 ≤3 s is unreachable pre-WS4 on airtime alone), R3 (decode-placement model stated and charged by the sim; the mutually-exclusive claim re-derived — the ≥4× C-port figure survives), R4 (rewrite the two instrument derivations the fix invalidates), R5 (prior-constrained in-session onset + decode-anyway fallback, with the faded-burst/Chase experiment as a 2.4 gate), R6 (re-baseline on the landed F2 fix; add the timing-layer stale-ack scenario). OQ adjudications: 1 and 3 ride as build-stage sweeps, 2 blocks 2.4 via R5, 4 answered (pre-v4 = sim-only), 5 recommend deferring the sound-card backend out of WS2.

---

## 9. Open questions — adjudicated by the 2026-08-29 adversarial review

All five questions from the draft were adjudicated, and none of those remains open. One question opened since and is open: §9.1. The full
reasoning is in the appended verdict (§8, "Open-question adjudications").

1. **Poll cadence vs Pi detect cost — rides as a build-stage sweep** (non-blocking). Named
   in the stage plan: the 2.4 poll-cadence sweep, run jointly with the R5 faded-burst sweep
   — detect cost *per second of audio vs sub-window length* at the sliding operating point
   (`acq_detect` 0.2488 was measured at full-window length only). §6, stage 2.4.
2. **In-session onset localization — resolved by R5, blocks 2.4.** Adjudicated a **new
   failure mode** (a faded in-session onset-miss can eat the Chase regime), not covered by
   the ceiling. Design: prior-constrained onset search + decode-anyway fallback (§3.3); the
   faded-in-session sweep is a 2.4 merge gate and disprover 3 (§6, §7).
3. **Seize-timeout asymmetry — rides as a build-stage sweep** (non-blocking). Answered from
   evidence: the 1.75× guarantees separation only when both ends share the same
   `_peer_burst_frames` base — a pre-existing `turn.py` property, not a WS2 regression;
   streaming *removes* the decode-latency jitter that eroded the old margin. Named in the
   stage plan: the 2.5 seize sweep, (peer-burst-A, peer-burst-B) ∈ [1..16]² × ladder, zero
   simultaneous seizes; re-derive the 1.75× only if it fails. §6, stage 2.5.
4. **Frame v4 sequencing — answered: pre-v4 streaming is sim-only** (recorded in §3.4). WS2
   may merge pre-v4 for sim; the *field* needs WS3's announced-count (correlated tail fades
   repeat the R1 degraded path into F1's silent-truncation chain). The field is gated behind
   WS7.2, which contains WS3, so WS2 and WS3 need not merge together.
5. **Sound-card backend scope — ADOPTED: deferred out of WS2** to a hardware-integration
   task before WS7.3 (§3.2). Adopted under the owner's standing WS2–WS4 authorization and
   **flagged in the gate record (§8) as an owner veto point** — the reviewer marked it
   "owner call".

### 9.1 The idle blind gap (classified 2026-09-14 night; owner gate taken 2026-09-15: option 2b)

**Owner gate, 2026-09-15 ("Go with 2b"):** build option (2b) — skip the whole-buffer decode of an idle window that saw
no carrier and no CFAR onset — on the evidence below (megatest 2026-09-15 showed the gap on air in every FTX-1F →
IC-7300 session, 1–5 CONNECT attempts). Falsifiers, all required before it counts as done: (i) replaying the
IC-7300's real idle windows through 2b, the skip fires on the large majority of noise-only windows (if band noise
keeps the carrier detector tripping so it rarely fires, 2b does not close the gap on air); (ii) on air, extra CONNECTs
per FTX-1F → IC-7300 session fall from 1–5 to about 0.2; (iii) on a faded low-SNR idle set, the whole-buffer fallback
catches no more than ~1 % of CONNECTs both detectors miss. Plus the usual gates (full suite, wall-clock, Pi, station
sim, field pin with any move explained) and a reachability row.

An idle responder listens in back-to-back streaming windows, and between them it is deaf. A window that
hears nothing resolves at its ceiling poll, then localizes and decodes with the capture closed; a CONNECT
whose preamble passes in that span is heard by neither window. It cost the IC-7300 repeated CONNECTs on
air because its idle cycle and the initiator's retry cycle nearly coincide
(`docs/bench_results/ws2_on_air_2026-09-14.md`, "Idle blind gap"). Swept in sim (`b137067`, 512-sample capture blocks, +10/+17/+25 dB@4k, one idle cycle in 0.05 s phase steps): a first CONNECT goes unheard at 5.7–8.5% of phases at the M4 anchor (0.08–0.13 extra CONNECTs expected, at most 3; 0.13–0.17 before the 2026-09-17 sim causality fix, see the hazard bullet below), and at 35.9–37.8% at Pi-class decode cost, where the 2.8 s idle decode also stops establishment outright over 3.4–7.7 s of the 7.8 s cycle (87/156 phases at +17 and +25 dB@4k). Three options; none is
implemented, and the strict-xfail reproduction tests in `arq/tests/test_streaming_rx.py` and
`arq/tests/test_wallclock_sim.py` turn red the moment one lands:
(1) **continuous idle capture with pre-roll** — keep the ring recording across window boundaries and hand
the next window the audio captured during resolution, the continuous receive ARDOP and VARA run (§2.1);
it closes the gap outright at the cost of a capture that never stops;
(2) **reopen capture before the idle decode, or skip the whole-buffer decode of an idle window that saw
no carrier** — the gap shrinks to the stop/start overhead (localize + decode are what it is made of);
(3) **jitter the CONNECT retry interval** — the gap stays, but a random retry phase breaks the lock-step
that turns one miss into several; it costs expected establishment time and changes no receive code.

**Options prototyped, 2026-09-15 night (research, `sim`, nothing merged; scratch commits pinned under
`refs/bench/2026-09-15-idlegap-options-*`; `~/fractor-bench-data/2026-09-15_idlegap_options/comparison_table.txt`).**
Same operating point as the sweep (rung-8 CONNECT, CFO 8 Hz, AWGN, max 16 key-downs), 0.1 s phase steps over one
idle cycle. First CONNECT unheard at +17 dB@4k, M4 / Pi class: control 7.5 % / 37.2 %; (1) with a 2.0 s overlap
1.9 % / 1.3 %; (2a) reopening capture at the stop 3.8 % / 2.6 %; (2b) skipping the whole-buffer decode of an idle
window that saw no carrier and no CFAR onset 3.8 % / 2.6 %; (3) jitter U(0, 2 s) leaves the first CONNECT unchanged
and stretches Pi-class establishment to a p90 of 22.6–25 s. Pi-class phases never established at +17 dB: control 44,
(1) 39, (2a) 16, (2b) 16, (3) 24 of 78. Idle CPU share of a noise-only responder at Pi class: control 35.8 %, (2a) 53 %,
(1) 68 %, (2b) 4.8 % — (2a) and (1) resolve while capturing, which the sim does not charge as contention, so they read
optimistic. Options (1), (2a) and (2b) pass all five blind-gap strict-xfail tests; (3) passes none. All options leave
the M4 wall-clock gate, the Pi budget sweep and the +12 dB field test identical (those start both stations at t = 0,
so they never exercise a second idle window).
- **Recommended for the gate: (2b).** One branch in `StreamingReceiver`, no wire, capture or `TurnSession` change.
  What it trades away: the decode-anyway fallback for a burst neither detector saw. Over 424 paired trials (−8…+10
  dB@4k, AWGN and moderate fading, M4 and Pi class) the skip fired 48 times and lost 1 CONNECT the fallback would
  have decoded (Pi class, fading, −1 dB, below the carrier detector's ~+7 dB reach).
- **Falsifiers:** replay the IC-7300's real idle windows through (2b) — if band noise keeps the carrier detector
  tripping so the skip fires on well under half of them, it does not close the gap on air; on air, extra CONNECTs per
  session must fall from 1–3 (sessions 141–143) to about 0.2; a faded low-SNR idle capture set in which the
  whole-buffer decode catches more than ~1 % of CONNECTs both detectors miss.
- **A separate Pi-class problem, not the idle gap:** under (2a) and (2b), 16–17 of 78 phases still never establish.
  The first CONNECT is heard, but the responder's CONNECT_ACK is decoded too late for the initiator's 2.817 s window,
  and every retry lands the same way. No idle-receive option addresses it; (3) with U(0, 5 s) jitter reduces it to 14.
- **Sim hazard found while prototyping — fixed 2026-09-17 (instrument defect, `arq/wallclock_sim.py`; `sim`).**
  `_extends_window` ignored a burst keyed before the window opened, so a window could place a reply into audio the
  peer had already read without tripping the causality check, which only fired on an open capture. The note above
  was wrong that today's code was safe: it needs no carried window, only a CONNECT keyed up to 0.3 s (its lead
  silence) before an idle window opens. Mechanism, at M4, +17 dB@4k, 512-sample blocks, RF phase 0.1 s on `eb52fec`:
  the CONNECT is keyed at −0.200 s and its energy arrives at 0.100 s. The responder's close event was predicted at its
  4.929 s ceiling, because the burst was keyed before the open. The initiator's window [1.675 s, ceiling] was then
  read through its 4.555 s ceiling poll by an event at 4.492 s and heard nothing. Only at 4.929 s did the responder's
  receive run: it stopped at 1.707 s and keyed CONNECT_ACK at 1.976 s, 2.58 s inside audio the initiator had consumed.
  **Fix:** the coherent streaming receive runs lock-step from its window's open (no predicted close), so it stops,
  decodes and replies at instants the event loop has not passed. Causality is now enforced: the channel keeps a
  per-listener read-through ledger and raises `CausalityViolation` on any emission keyed under another listener's
  read span, open or stopped; the event loop raises on any event scheduled before the instant it is processing.
  The lock-step exposed a second, dependent sim defect. The streaming band floor followed the last emission's faded
  power and stepped at a peer's key-up inside a capture. It is now one level per run, referenced to the first burst's
  transmit power. The extension model (`_extends_window`) now decides on energy arrival, not keying, and matches
  `StreamingReceiver` at 36/36 points (energy start −0.3…+0.3 s × +10/+17/+25 dB@4k; its near-open floor-seeding term
  was retired the same day, when the receiver defect it modelled was fixed, see §2.5's carrier-drop bullet). Moved numbers: mean extra
  CONNECTs in the sweep above (M4 0.13–0.17 → 0.08–0.13, Pi class 2.26–3.42 → 2.21–3.37) and in the megatest plan's
  options comparison, because phases 0.05–0.25 s are no longer heard-but-retried; first-CONNECT-unheard and
  never-established counts do not move. The M4 gate, Pi-class sweep, station sim and +12 dB field pin are identical. Detail and tables:
  `docs/bench_results/ws2_on_air_2026-09-14.md`, "Wall-clock sim causality";
  `~/fractor-bench-data/2026-09-17_causality_gates/`.

**Owner gate, 2026-09-17: build (b-wide) properly** ("for the connect ACK building it properly makes sense"), on the
research below plus the 2026-09-17 combination sweep (near-open fix `216f3be` + 2b V0 + b-wide: Pi-class never
established 0/0/0 of 78, never worse than the same without the near-open fix on 393/393 points;
`~/fractor-bench-data/2026-09-17_combo/`). Falsifiers as recorded below; the third (a two-slot first reply on real Pi
hardware) stays open until a Pi is on the bench.

**Built 2026-09-17 (b-wide, without 2b; `sim`, cpu_factor a ratio; data `~/fractor-bench-data/2026-09-17_bwide/`).**
`StreamingReceiver._detected_span`: when the session is IDLE, no CFAR onset is confident and the carrier tracker
latched an up-edge, the span starts at that edge minus `IDLE_EDGE_LEAD_S` = 1.4 s (the 0.3 s SNR guard in front), and
the slot count starts at the backed-off edge. Otherwise nothing changes: in session, or with no latched edge, the whole
buffer is decoded as before. The lead covers the worst latch the 2026-09-15 research measured (1.26 s, CCIR moderate,
M4, +7 dB@4k) with 0.14 s to spare. The CPU ledger charges the slots that run. The station exposes
`--no-idle-edge-span` for an on-air A/B (default on). The `rx` record's `span_anchor` reads `carrier_edge` when the
rule fired, and `PollAccounting.carrier_edge_spans` counts it. Reachability row `idle_edge_span`, `required`.
- **Idle-gap phase sweep** (rung-8 CONNECT, CFO 8 Hz, AWGN, seed 1, 512-sample blocks, 0.1 s phase grid, max 16
  key-downs; 78 phases at Pi class, 53 at M4; +10/+17/+25 dB@4k). Pi class, never established: d6e9a52 38/38/39 →
  b-wide 0/0/1; with 2b V0, 16/16/17 → 0/0/0. The one left alone (+25 dB, phase 6.5 s) also fails on d6e9a52: an
  unheard first CONNECT, the idle blind gap that 2b fixes, used up the key-down cap. Mean extra CONNECTs at Pi class
  fall 3.08–3.13 → 0.51–0.56 (alone) and 1.23–1.31 → 0 (with 2b). First-CONNECT-unheard does not move (35.9/35.9/34.6 %
  alone): b-wide does not touch the blind gap. With 2b, time to establish from the initiator's start has a median of
  3.41–3.42 s and a p90 of 3.45–3.46 s (4.12 s with 2b alone). Paired over 393/393 points in both pairings, no point
  goes from established to not, and all 159 M4 points are identical.
- **Falsifier 1, carrier latch lateness** (1800 single idle windows: CCIR moderate / poor / flutter × −3/0/+3/+5/+7/+10
  dB@4k × cpu 1 and 10 × 50 seeds, CONNECT energy start U(0.6, 4.2) s). The tracker latched in 281 windows, never below
  +3 dB@4k. Lateness: median 0.16 s, p99 1.25 s, max 1.29 s (flutter, M4, +10 dB@4k); 0 beyond 1.4 s and 0 beyond 1.7 s
  (95 % upper bound 1.30 %). Not falsified in sim. The real-capture clause stays open: no faded idle CONNECT recording
  exists.
- **Falsifier 2, paired loss against the whole-buffer control** (the same 1800 realisations, each run twice). The
  rule fired 129 times at Pi class and 3 at M4, and lost 0 CONNECTs (95 % upper bound 2.8 % of firings). It gained 2
  (CCIR poor, Pi class, +7 and +10 dB@4k, where the whole-buffer decode ran to the ceiling). Mean decode slots when it
  fired at Pi class: 3.55 against 5.43. Not falsified.
- **Falsifier 3**, a two-slot first reply keyed after 2.88 s on Pi hardware, is not testable until a Pi is on the bench.
- **Gates**, all identical to d6e9a52: M4 wall-clock 9/9 bit-exact (summary JSONs equal), Pi budget sweep 10/10, station
  sim 5/5, +12 dB field pin 26.199 s. New tests fail on d6e9a52 (late CONNECT spans `whole` over 4 and 5 slots; the
  sim session at phase 4.2 s sends 7 CONNECTs); one existing test now runs with the rule off because its idle responder
  pins the energy bound's own no-onset case.

**Research, 2026-09-15: the Pi-class late CONNECT_ACK (research only; owner gate taken 2026-09-17, see above; `sim`, cpu_factor a ratio, not
measured on a Pi; scratch commits pinned under `refs/bench/2026-09-15-lateack*`; data
`~/fractor-bench-data/2026-09-15_lateack_research/`).** Mechanism, with option (2b) on: an idle responder at Pi class
never reaches a confident CFAR onset (the detect budget runs no localization passes), so it decodes the whole buffer and
its slot count grows with how long the window was open, not with the one-frame CONNECT. Against the initiator's
CONNECTING ceiling poll at 2.88 s after key-down (2.817 s = airtime 1.317 + T 0.5 + guard 1.0; pre-session T is the
configured value), replies from 1–3 slots arrive 1.09–2.58 s (all in time), from 4–5 slots 3.19–6.70 s (none in time) —
exactly the CONNECTs arriving 5.0–6.6 s into an idle window, the never-established band. The responder then stays deaf for
~12 s of each ~19 s retry cycle (17-slot whole-buffer decodes in SENDING recovery), so all retries fail alike. Prior art:
ALE (MIL-STD-188-141C App. A Annex B) sizes the caller's reply wait Twr to include the called station's decode/encode time
Tta; ARDOP raised its CONREQ repeat interval 1600 → 2000 ms as "too short" and adds decode time in session. Options at Pi
class, never established at +10/+17/+25 dB@4k (2b alone: 0/16/17 of 78): (a) CONNECTING window +1.0 s → 0/0/0, time to
establish p90 4.83–4.87 s, changes the README §8.7 listen-ceiling contract (own gate); **(b-wide) an idle responder without
a confident onset sizes its decode span from the latched carrier edge with a 1.4 s lead** → 0/0/0, median 3.41–3.42 s,
p90 3.46 s, no wire or timing-contract change, 0 CONNECTs lost in 400 paired faded trials, M4 unchanged, gates identical;
(b-all, the same in session) creates new failures and is rejected; faster decode alone needs ~1.25× per slot (cliff between
cpu 8 and 9). Recommended for the gate: (b-wide). Falsifiers: real faded idle CONNECT captures with carrier latch later
than 1.7 s in > ~1 %; a faded Pi-class sweep losing > ~1 % of CONNECTs; on Pi hardware a two-slot first reply after 2.88 s.
Resolved 2026-09-17: phases 0.1–0.2 and 5.1–5.3 s heard-but-retried at M4 were the sim causality hazard above, not a
receive or protocol effect. With the fix and the (2b) prototype applied (scratch, `sim`, +17 dB@4k), each of those
phases sends one CONNECT, not two; on `eb52fec` + (2b) each keyed its CONNECT_ACK into audio the initiator had
already read. The Pi-class late CONNECT_ACK band (3.4–4.9 s heard-but-retried, 44 of 78 never established without
2b) does not move: that mechanism is real.
