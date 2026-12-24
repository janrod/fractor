# PRD — the burst-mode half-duplex turn protocol

**Status:** In progress (build track) — **M1–M5 done, plus M7 and M8**; M3b measured and
deliberately not shipped, M6 partially met on air (first v0.03 contact 2026-08-28, hardening
series outstanding). See §7. Owner: TBD. Created after the
first real-radio OTA contact (`bench_results/ota_6m_field.md`, evidence class
`real-radio-OTA`), where a delivered message failed to close cleanly.

**One-line:** Replace frame-at-a-time ping-pong with the turn structure PACTOR, VARA and
ARDOP all converged on — one burst of frames per key-down, one cheap acknowledgement,
negotiated timing, explicit handoff — and improve on it in the four places where Fractor
already owns an asset the incumbents lack.

**Stance:** proven, but better (see `CLAUDE.md`). Every element below names the baseline it
copies and the improvement it makes; nothing here is invented where a settled answer exists.

---

## 1. Problem statement

The 6 m field test put a complete Fractor exchange over two real transceivers. The 5 km
path closed cleanly 3/3. The 400 m run 2 did not: the responder **received the message**
(`received: 'FRACTOR RUN 2 CONFIRM'`) and sent its final ACK, but that ACK landed outside
the initiator's fixed listen window, so the initiator retransmitted into a channel nobody
was listening to and the session never closed.

That single observation is four separate defects in the link layer, all of which the
current stop-and-wait `ArqSession` shares:

**F1 — the listen window is blind.** The v0.01 initiator records for a fixed
`--listen` seconds after every transmission. The peer's turnaround — decode, modulate, key
PTT — is not bounded and nothing on the wire announces when its reply will start or how
long it will run. The window is a guess, and a guess that is wrong loses a frame that was
successfully transmitted.

**F2 — turn ownership is implicit.** Both live loops send exactly one frame, then listen.
Who owns the channel is inferred from strict alternation, so one dropped frame
desynchronizes it: either both stations listen (the link deadlocks) or both transmit (they
collide, and half-duplex radios cannot detect that they did).

**F3 — stop-and-wait pays a turnaround per frame.** One frame is in flight at a time, so
every ~1.5 s of payload costs a full PTT reversal plus the peer's processing plus a fresh
acquisition preamble. On a link where turnaround is comparable to frame time, most of the
airtime buys nothing.

**F4 — teardown retransmits without a budget.** `ArqSession._initiator` resends whenever an
expected ACK does not arrive, with no bound. A lost final ACK therefore escalates into the
retransmit storm the field log recorded, rather than a bounded, quiet close.

Why it matters now: this is the first defect the project has found that only a *real
two-radio path* could surface, and it sits directly under every future on-air result.
Adaptive rate control, the goodput numbers, and any multi-frame transfer all ride on the
link layer closing reliably. It is also cheap to fix relative to its blast radius — the
PHY, the framing, and the rate ladder all stay as they are.

## 2. Background — what is already settled

- **The PHY is not implicated.** The coherent BPSK r1/2 waveform delivered the payload
  bit-exact over the air at both distances, with a measured oscillator offset well inside
  acquisition's range. This is a link-layer problem exclusively; no waveform, FEC, or
  acquisition change is in scope.
- **`arq/session.py` is stop-and-wait by design** — CONNECT / CONNECT_ACK, then
  `DATA(seq)` → `ACK(seq)`, one frame in flight, sequence numbers mod 256, with duplicate
  re-ACK and NAK-on-gap already correct. The state machine is event-driven and PHY-free,
  which is the right shape to copy; it is the *media access* around it that is missing.
- **`arq/frame.py` has room.** The 3-bit type field has one unused value and the 4-bit
  flags field has two unused bits — enough for a turn handoff, a queue indication, and a
  poll frame without restructuring the header.
- **Closed-loop rate control already works and must keep working.** Every frame carries
  `rate_idx`, `snr_q`, and `doppler_q`; control frames deliberately run a more robust rung
  than data. A turn protocol changes *when* frames are sent, not what they report, so the
  rate loop should survive unchanged — but it now gets its feedback once per burst rather
  than once per frame, which is a real change in loop rate.
- **The goodput cost model was optimistic — corrected in M1.** `arq/two_station_sim.py` billed
  an ACK at header size and charged zero turnaround, so it could not measure either F3 or its
  fix. `CostModel` now charges a full padded block plus the measured acquisition preamble per
  transmission and a turnaround per direction change, and reproduces the PHY's measured on-air
  time to 0.0 ms. The stop-and-wait baseline this PRD must beat is **203–450 bps**, with
  27–59% of airtime spent turning the link around ([`RESULTS.md`](../RESULTS.md)).
- **The prior art is settled, and mostly not what this PRD first assumed.** A survey of
  PACTOR, VARA, ARDOP, STANAG 5066 and Mercury ([`docs/reference/prior_art_arq.md`](prior_art_arq.md))
  found that the amateur protocols do *not* window at all — they are stop-and-wait with a
  long data burst and a very short acknowledgement, while the military standard windows
  heavily (128 elements, selective repeat). It also found that **every one of them makes
  acknowledgement cheap and Fractor does not**, that none of them guesses at turnaround
  timing, and that Fractor is missing a session identifier entirely. §5 and §7 are revised
  accordingly.
- **This is not gated on the SSH/IP stretch goal.** The turn protocol was originally scoped
  inside `docs/archive/ssh_over_radio.md` as "piece #2" because a TUN tunnel needs a bidirectional
  stream. That dependency runs one way only: the tunnel needs this, this needs nothing from
  the tunnel. The field test made it a present-tense link-layer fix with its own
  justification, which is why it now has its own PRD.

## 3. Goals & success metrics

**Primary metric — clean-close rate.** The fraction of sessions that both deliver all data
*and* close cleanly at both ends, measured over a soak with injected frame loss, asymmetric
loss, and lost handoffs. The 400 m run failed exactly here, and a delivered-but-unclosed
session is a failure.

**Secondary metric — delivered goodput**, in payload bits per second of *airtime including
turnaround*, measured against the stop-and-wait baseline on the same channel and the same
corrected cost model. Both numbers come from a committed script and land in `RESULTS.md`
with evidence class `sim` until a radio confirms them.

**Success tiers:**
- *Minimum:* clean close on every session in a loss soak (including forced handoff loss),
  retransmits bounded by construction, and goodput at least ~1.5× stop-and-wait at a
  representative turnaround.
- *Target:* ~2.5× stop-and-wait goodput at a 4-frame window, with both directions able to
  carry payload in the same session.
- *Stretch:* ~3.5×, and a repeat of the 400 m field run closing cleanly on air.

**Guardrails:**
- **No deadlock is reachable.** Every state has a timer that eventually reclaims the turn.
  This is a property to test adversarially, not a behaviour to observe once.
- **Never worse than stop-and-wait** on a bad path: the window must collapse to one frame
  and the protocol degrade into today's behaviour, not into churn.
- **Bounded retransmits everywhere**, teardown included. F4 must be impossible to
  reproduce, not merely unlikely.
- No PHY, FEC, or acquisition changes; the existing frame block size stays.
- Compute stays trivially within the Raspberry Pi 4 budget (this is bookkeeping, not DSP).
- The existing `ArqSession` and its tests keep passing untouched (see §6).

## 4. Non-goals

- **SSH / IP over the radio link.** Downstream, and explicitly not the motivation — see
  `docs/archive/ssh_over_radio.md`, which now depends on this document rather than containing it. The
  TUN tunnel, mosh, and routing glue are all out of scope here.
- **A general transport.** This is a two-station, half-duplex, connected-mode link, not a
  multi-station channel-access protocol. No hidden-terminal handling, no collision
  avoidance beyond the two-party turn discipline, no addressing beyond the session.
- **Changing the rate ladder or its feedback contents.** The loop rate changes; the
  quantities do not.
- **Real HF validation.** Monkey #2 remains separate. The on-air confirmation this PRD
  wants is a repeat of the same 6 m ground-wave run that produced the bug.
- **Interoperating with PACTOR / VARA / AX.25 connected mode.** Clean-sheet, per charter,
  though AX.25 connected mode and PACTOR's turn discipline are worth reading for prior art.

## 5. Design — what we copy, and where we beat it

### 5a. Copied as-is (no improvement claimed)

These are settled. Implementing them well is the whole job; deviating from them would be
inventing alternatives to solved problems.

| element | baseline | why exactly this |
|---|---|---|
| **One burst per key-down, one acknowledgement** | PACTOR's 1.25 s cycle, VARA's 5225 ms frame + 842 ms ACK, ARDOP's ~2–4 s frames + ~160 ms ACK | Turnaround is the dominant cost (M1: 27–59% of airtime). Amortising it over a longer transmission is where the gain is — measured ~3.5× |
| **A cheap control format** | PACTOR 40-bit control signal; Mercury 14 B control vs 1180 B data | Fractor's ACK costs a full data block — 100% where everyone else pays 1–16%. The single largest structural anomaly we have |
| **Negotiated turnaround timing** | ARDOP reports the leader length the receiver actually needed; VARA adapts automatically | Directly fixes F1, the defect that broke the 400 m run. Measuring the real keying chain beats modelling it |
| **Explicit turn primitives** | ARDOP `IDLE` + named ISS/IRS roles (`BREAK` reserved on the wire, not emitted — see §M2's live-lock) | Fixes F2. Published state machine, no reason to invent one |
| **Bounded teardown with linger** | ARDOP: re-answer duplicate disconnects on the old session ID; bound the requesting side by a session timeout | Fixes F4. Two Generals is unsolvable; this is the settled engineering answer |
| **Session identity in the header** | ARDOP session-ID byte; VARA varies ACK codes per session | Fractor has none, so a second pair within earshot would have its ACKs accepted by the wrong station |

### 5b. Where we improve on it

Each row names an asset Fractor already has and the incumbents do not. **No new research
risk** — every one of these is built and validated today; the work is wiring, not invention.

| element | proven baseline | our improvement | the asset |
|---|---|---|---|
| **Acknowledgement content** | VARA: 3 states (`ACK1`/`ACK2`/`ACK3` = ok / faster / slower). ARDOP: a 5-bit quality field | Our control frame already carries **8-bit SNR *and* 8-bit Doppler**, both quantised and specified | `arq/frame.py` (`snr_q`, `doppler_q`) |
| **Burst length** | Fixed by the spec — VARA 5225 ms, ARDOP ~2 s / ~4 s, PACTOR a 1.25 s cycle | Size the burst to the **measured coherence time** rather than a constant, so it adapts to the path instead of the standard | `modem/doppler.py` — none of them estimate Doppler |
| **Retransmission unit** | VARA retransmits a whole 5.2 s frame under one CRC; STANAG 5066 always runs selective repeat with a 128 window | **Coherence-gated**: cumulative acknowledgement when the burst fits inside one coherence time, selective only when it does not | measured this session — see below |
| **Error recovery** | PACTOR Memory-ARQ (soft-combine repeats); Mercury Chase combining | **IR-HARQ** — send *new parity* on retransmission rather than repeating, so a marginal frame costs only the increment it needs | `fec/harq.py`, built and validated |
| **Rate adaptation** | Everyone gear-shifts on delivery; Mercury adds outer-loop adaptation | Delivery-based **plus a measured-Doppler gate**, so the good-channel rungs unlock on evidence rather than optimism | `arq/rate_control.py` `max_doppler_hz` |

### 5c. Selective repeat — reversed by measurement

**This section previously argued against selective repeat. That was wrong, and the error is
worth keeping visible.**

The original argument: windowing costs 6–7% against sending the same burst as one frame,
and selective repeat's benefit does not apply because "on the `good` profile an eight-block
burst spans 0.28 coherence times, so it fades as a unit and a selective bitmap would have
nothing to select."

Two things were wrong with it.

**The burst size was assumed, not measured.** M4's sweep put the *optimum* burst at ~5.6
coherence times, not 0.28 — an eight-frame burst was simply the arbitrary default in force
when the argument was written. At the optimum the burst spans several fades, frames fail
independently inside it, and cumulative repeat resends **1.54–1.72×** as many frames as it
needs to.

**The cost was double-counted.** The 6–7% is the price of sending a burst as separate
framed blocks rather than one long one — and the protocol already pays it, by design. The
*incremental* cost of selective repeat on top is the bitmap alone, and the bitmap turned out
to be free: an acknowledgement never uses its ``seq`` field, so it rides there with **zero
extra bits and no format change**.

Measured end to end at the optimum burst size, under correlated fading:

| SNR@4k | Doppler | cumulative | selective | |
|---|---|---|---|---|
| +20 dB | 1.0 Hz | 553 bps | 712 | **1.29×** |
| +16 dB | 2.0 Hz | 277 bps | 434 | **1.57×** — and delivered 9/10 sessions vs 5/10 |
| +14 dB | 1.0 Hz | 150 bps | 262 | **1.74×** — 7/10 vs 3/10 |

The advantage grows as the path worsens, and on marginal paths it is the difference between
delivering and not. Selective repeat is **in**.

What this cost: a decision was taken to conclusion, signed off, and built on, from an
assumed number. The rule it argues for now — measure the thing the argument turns on before
arguing — is the same one M1 and the capability audit each arrived at independently.

## 6. Key risks

**Destabilizing a working link layer.** `ArqSession` is what actually made contact over the
air, and the full test suite and both field scripts ride on it. Decided: build the turn protocol
*alongside* it as a new module, leave the stop-and-wait path untouched, and retire it only once
the new one has its own field result. A disappointing outcome then costs a revert of one file
rather than a regression hunt across the stack.

**The measurement can't see the fix until the cost model is fixed.** Because the simulator
charges no turnaround, it would currently score stop-and-wait and a turn protocol nearly
equally. The corrected cost model has to land and be reviewed first, which also closes an
open adversarial-review item independently of whether this PRD proceeds.

**Half-duplex collisions are invisible.** A station cannot hear the channel while
transmitting, so correctness rests entirely on the timers rather than on any form of carrier
sense. The simulator must model simultaneous transmission as both frames lost; a harness
that quietly delivers one of them would validate a protocol that deadlocks on air.

**Slower rate feedback.** Adaptation currently updates every frame and would update once per
burst. On a fast-fading path a stale reported SNR could hold the rate too high for a whole
burst. The existing unilateral fallback after consecutive non-decodes is the backstop, but
whether burst-rate feedback is fast enough is a genuine open question, and it argues for a
modest default window rather than the largest one that fits.

**Window size is bounded by the channel, not the sequence space.** A long burst spans more
fading and stakes more airtime on one channel estimate. The right default is an empirical
question for the sweep in §7, not a constant to pick up front.

## 7. Milestones

Ordered so the copied baseline lands and is measured before any improvement is layered on it.
That way each improvement in 5b is measured *against a working protocol*, not against a
projection.

1. **M1 — Honest cost model. Done.** `CostModel` charges a full padded block, the measured
   0.1067 s acquisition preamble, and a turnaround per direction change; `StatChannel.deliver`
   grows a `collided` path. *Gate met:* the baseline moved from an assumed ~2–3 kbps to a
   measured **203–450 bps**, and the adversarial-review item is closed. Harness:
   `scripts/run_goodput_cost_model.py`. See §9 for what it surfaced.
2. **M2 — The copied baseline (5a). Done.** `arq/turn.py` — burst-mode state machine with
   cumulative acknowledgement, derived listen windows, negotiated turnaround, ARDOP turn
   primitives, ARDOP teardown, session identifier; frame format v3 carries the session id and
   the two turn flags. *Gate met:* the adversarial suite (`arq/tests/test_turn.py`) passes —
   lost handoff, lost final ACK, asymmetric loss, total blackout, sequence wraparound, foreign
   session isolation, and delivery under 30% and 50% random loss across seeds.

   It caught a **live-lock** that a weaker test would have shipped: answering every timeout
   with `BREAK` meant a station with an empty queue kept demanding a channel it did not want,
   while the peer — which yields to `BREAK` by going quiet — sat silent. Two stations waiting
   for each other, never deadlocked in the state-machine sense, delivering nothing. The first
   version of the loss test asserted only that the session *terminated*, and passed while two
   seeds delivered zero bytes. Terminating is not working; the test now asserts delivery, and
   a mutation check confirms it fails when the bug is reintroduced.
3. **M3 — Measure the baseline. Done.** `scripts/run_turn_sim.py`. *Gate met, Minimum tier
   cleared:* **2.16–3.32× (pre-2026-09-06 convention; retired 2026-09-07, `RESULTS.md` §goodput)** stop-and-wait goodput across the coherent rungs on the same
   channel and cost model, **100% clean-close** on every session that delivered, and
   retransmission bounded. The gain *grows* with turnaround (2.53× at 0.25 s → 4.35× at 3 s),
   which is what burst mode is for. At burst size 1 it measures exactly 1.00× stop-and-wait —
   the degenerate case agrees, so the comparison is fair.
4. **M3b — Cheap control frames. Airtime passed, robustness FAILED — not shipped.**
   Built: `arq/control_frame.ControlFrame` (61 bits against a 972-bit block) and
   `modem/control_link.ControlLink` (K=15 convolutional BPSK — the right code for a short
   block, where an LDPC has no length to work with). Airtime came to **13.5%** of a data
   burst, squarely in the prior-art band (PACTOR-I 13%, VARA 16%, ARDOP 4–8%).

   The robustness half failed, and by a lot: the control burst needs **≈+6 dB** where a full
   data block closes at **−4 dB**. A ~10 dB gap cannot be papered over with the +4 dB
   control-rung margin `arq/session.py` already budgets — and losing an acknowledgement costs
   a whole burst retransmit, so control must be *more* robust than data, not ten decibels
   less. **The code is committed and tested but deliberately not wired into the turn
   protocol.**

   Two measurements say why, and neither is about payload size:
   - **Acquisition dominates the burst.** Coded payload is only 32% of it; the rest is
     preamble and pilots. A short burst pays nearly a long one's synchronisation cost, so
     shrinking the payload buys little. Worse, the shared Schmidl-Cox preamble gives a
     ~240-symbol timing *plateau* — a full frame resolves it with pilots spread throughout,
     but on a 150-symbol burst the true start wandered **+16 to +123 symbols even at 30 dB
     SNR**, and the pilot block had to be quadrupled just to peak-pick reliably.
   - **We copied the airtime and not the information budget.** VARA's acknowledgement spends
     **20.7 symbols per information bit** (62 FSK symbols for 8 ACK types); ours spends
     **2.5**. Their cheap ACK is cheap in *information*, not merely in airtime. And the thing
     that made ours information-rich is our own §5b improvement — the 8-bit SNR and Doppler
     telemetry. The improvement and the cheap ACK pull against each other.

   What would actually work is a waveform designed for short-burst robustness rather than a
   shortened data waveform: VARA answers with a completely different, hugely redundant
   non-coherent modulation for acknowledgements, and PACTOR sidesteps acquisition altogether
   with a synchronous cycle in which the receiver already knows when the control signal
   arrives. Either is a PHY design task in its own right. Until one exists, the turn protocol
   keeps using full frames for control — which M3 measured as good enough to deliver
   2.16–3.32× (pre-2026-09-06 convention; retired 2026-09-07, `RESULTS.md` §goodput), because burst mode had already amortised most of the acknowledgement's cost.
   That is also why this is no longer urgent: at burst 8 a cheap ACK was only worth +7%.
5. **M4 — The improvements (5b).** Each measured separately against the M3 baseline; each
   earns its place with a measured gain or is dropped, and nothing ships on plausibility.
   - **HARQ — enabler done, integration pending.** `fec/harq.ChaseCombiner` plus
     `QAMTurboResult.channel_llr` (the first-iteration channel observation; combining
     *posteriors* would count the same parity checks twice). *Gate cleared:* against the
     honest baseline of best-of-two at equal airtime, plain retransmission delivers **0%**
     at Es/N0 −4 … −2.5 dB and Chase delivers **100%** (`scripts/run_chase_validation.py`).
     Chase is the copied baseline — PACTOR's Memory-ARQ and Mercury both ship it; the
     incremental-redundancy form in `IRScheme` is strictly stronger but needs the increment
     index signalled where the receiver can read it *before* decoding, which a frame header
     cannot do. That is why both incumbents chose Chase.

     The receive-path wiring lands with M5, not here: `TurnSession.on_burst` takes decoded
     frames by design and stays PHY-free, so combining belongs in the station loop below it,
     keyed by burst position plus next-expected sequence — with cumulative acknowledgement a
     retransmitted burst always restarts at that sequence, which names "the same codeword
     again" unambiguously. It is testable only against a real PHY.

     **Update 2026-08-27 — the wiring was there and the enabler was not.** `TurboLinkResult`
     (the *deployed* BPSK link) carried no `channel_llr` — only `QAMTurboResult` did — so
     `ChaseRx._from_result`, which reads it with `getattr(res, "channel_llr", None)`, took the
     `None` branch on every failed reception and never called the combiner. Chase was dead
     code on the waveform that flies, `--no-chase` was a no-op, and the dry-run's
     `Chase combines: 0` was indistinguishable from a clean channel. Fixed:
     `TurboLink.demodulate` and `.demodulate_fs` now capture the first-iteration channel LLRs,
     pinned by `test_channel_llr_is_populated_so_chase_can_combine`. Re-proven end to end on
     the real passband chain, **against a no-combining control**: at SNR@4k −5 and −6 dB **0 of
     24** independent single looks decoded, while combining two delivered bit-exact in 5/6
     trials (3–4 looks in the rest). At −4 dB the control is not clean (5/24 solo successes).

     **Still open, and it is a design question (§9).** Chase requires the repeat to be the
     *same codeword*, and in this protocol it is not: every frame carries live `snr_q` /
     `doppler_q` telemetry and a current `ack_seq`/SACK, all of which change between a frame
     and its retransmission. Measured in the station loop at −5 dB: 15 genuine combines, 0
     bytes delivered — the sum mixes codewords. CRC-guarded, so ineffective rather than
     unsafe. The tension is real and not a bug to patch quickly: a Memory-ARQ repeat must be
     bit-identical, while a piggybacked acknowledgement must be current. PACTOR resolves it by
     separating data from control. **Do not claim Chase as a delivered v0.02 benefit until
     this is settled.**
   - **Coherence-sized bursts — done.** `TurnSession._max_frames` derives the burst from
     the peer's reported Doppler at ~5.6 coherence times (the fit is retired 2026-09-07 — the N=32 re-measurement puts the optimum at 16 frames at every Doppler; `RESULTS.md` §goodput), reproducing the then-measured optimum
     exactly at 0.5/1.0/2.0 Hz (32/16/8 frames). *Honest gate result:* it holds ≥95% of the
     per-path best everywhere, where fixed 32 falls to 65% on a fast path and fixed 8 to 81% (retired 2026-09-07; fixed 32 reads 79% on its worst row in the re-measurement)
     on a slow one — but against the best *compromise* fixed value (16) it gains only ~2% on
     the mean. Its value is having no bad row without knowing the path in advance, not a
     higher peak. The sweep's most useful product was the default itself: `max_burst_frames`
     is now **16**, measured, and it is the fallback whenever Doppler is unknown.
   - **Selective repeat — done, reversing §5c.** 1.29–1.74× over cumulative-only (retired 2026-09-07 — the cited harness has no selective-repeat comparison; `RESULTS.md` §goodput), and the
     difference between delivering and not on marginal paths. Zero wire cost.
   - **Richer acknowledgement telemetry — already in place and now *used*.** Every control
     frame has carried 8-bit SNR and 8-bit Doppler since the frame format was written
     (against VARA's three states and ARDOP's 5-bit quality field); the Doppler report is
     what sizes the burst above, so the telemetry finally drives something.
   - The harness needed fixing first: `StatChannel` drew every frame independently, which
     assumes an infinitely fast path and makes any burst-length question unanswerable by
     construction. It now carries a time-correlated fade (AR-1, exp(-dt/Tc)).
6. **M5 — Station v0.02. Built and dry-run verified.**
   `scripts/stations/station_v0_02_{initiator,responder}.py`, with the v0.01 pair untouched as
   the field fallback. `--dry-run` runs the whole stack — burst-mode turn protocol, real PHY,
   mock sound card and rig — and is covered by `radio/tests/test_live_wiring.py`: a full
   session delivers bit-exact, closes cleanly at both ends, and leaves PTT down.

   This is also where **Chase combining landed**, as M4 said it would: it belongs below the
   PHY-free `TurnSession`, so `ChaseRx` keys the LLR buffer by burst position plus the
   receiver's next-expected sequence — which names "the same codeword again" unambiguously,
   because a retransmitted burst always restarts at that sequence under cumulative
   acknowledgement. `--no-chase` disables it for an A/B on air.

   **Crawl exemption (owner gate 2026-09-18).** The bit-identical repeat M4 asks for is kept on
   the coherent and floor rungs and dropped on the crawl rungs 16–18, which are rebuilt instead.
   The crawl receive path returns no channel LLR (`arq.phy.RungLink._receive_floor`;
   Chase-on-crawl is gated, `prd_robust_mode.md` §6.2), so a verbatim crawl repeat combines
   nothing — and it carries the `snr_q` measured before the rung moved, which leaves the peer
   answering on a rung the sender can no longer decode. That deadlock was every one of the 5
   sessions the surface-priced crawl ladder lost where the head delivered (`sim`,
   `../bench_results/ws2_on_air_2026-09-14.md`). `arq.turn.NO_VERBATIM_REPEAT_RUNGS` names the
   exempt rungs and is cross-asserted against the ladder in the tests.

   *Gate outstanding:* the sound-card loopback needs hardware and has not been run here.

   **Added 2026-08-27; default reversed 2026-09-13.** `--t2` selects the fractionally-spaced
   receiver (receiver-only, so one end may run it alone), and `--dry-run-snr` lets the pre-flight
   run at an SNR that actually drops frames — without it the mock loopback delivers everything and
   no failure path is exercised. T/2 shipped **off** by default because it does not pay at BPSK
   r1/2 ([`bench_results/frac_spaced_station.md`](../bench_results/frac_spaced_station.md)), and
   that measurement still stands on this waveform. Real-radio evidence reversed the default: two
   of three bench radios need T/2 somewhere and a station cannot choose what the far end
   transmits, so `--t2` is now `BooleanOptionalAction, default=True` with `--no-t2` to disable.
   `AdaptiveLink`'s constructor default stays `False`, so every measurement in this PRD is
   unaffected ([`../RESULTS.md`](../RESULTS.md) §Two-transceiver SSB bench).
7. **M6 — On-air confirmation. Needs the radios — not doable from here.** Repeat the 400 m run
   that failed, both ends on v0.02. *Gate: clean close, logged, promoted to evidence class
   `real-radio-OTA`.* Run `--dry-run` on each machine first, then a sound-card loopback; both
   ends must be the same generation, since v0.01 and v0.02 do not interoperate.

M1–M5 are bench work needing no hardware beyond a sound card. M6 needs the radios.

Not in this PRD's scope: feeding delivery outcomes into rate control (Mercury's outer-loop
adaptation), and the rate-selection criterion change in §9 — both are rate-control changes
with their own risk and their own measurement campaigns.

## 8. Definition of done

A turn-based session that closes cleanly on every run of a loss soak with bounded
retransmits, delivers a measured goodput improvement over stop-and-wait under the corrected
cost model, reproduces the 400 m field failure as a *passing* test, and closes that run
cleanly on air — with the guardrails in §3 intact and every number reproducible from a
committed script. A negative outcome also closes this PRD: if the corrected cost model shows
turnaround is not in fact the dominant term, then F1/F2/F4 are still real bugs worth fixing
in stop-and-wait, and the windowing half of the design should be dropped rather than built.

## 9. What M1 surfaced

### M7 — control frames at the anchor rung (BUILT 2026-08-28, with review changes)

Adversarial review verdict: BUILD-WITH-CHANGES, all four adopted: (1) **KEEPALIVE stays at
tx_rung** except on recovery paths (anchoring the steady-state ACK carrier measured a
~13–18 % goodput tax at +12 dB, burst 16/8 — review B); recovery traffic is marked
`Frame.robust` by the session. (2) Receiver: `expect_control` (CONNECTING / DISCONNECTING /
LINGER) tries the **anchor first**; a decode success at any rung **drops other rungs'
Chase accumulators** — wrong-waveform LLRs would poison later combines and pin the IDLE
gate's combiner belt open (review A′) — and IDLE windows never feed combiners at all.
(3) `rate_idx` is now stamped with the rung actually keyed (was 0 on every deployed frame,
deadening the receiver's re-chunk guard — prerequisite defect, review F). (4) Mixed
control+data bursts raise (review D). The review also found the field's missing
CONNECT_ACKs: the live loop fed `on_peer_report` its **own** forward measurement instead of
the peer's wire `snr_q` — inverted quantity, now fixed in the station (the session's
decoded report is the source); the genie-wired sims were never wrong, which is why no sim
caught it. A/B gate at 0/+2 dB × 4 seeds: 8/8 clean both ways (no regression; the sim's
correct-quantity wiring cannot exhibit the field defect — the handshake regression test
carries that evidence instead). Cost, measured and accepted: anchor-rate control is a
fixed per-session cost — on the 600 B sim gate (handshake-dominated) wire rate drops
323 → 255 bps at +16…22 dB (−21 %); at 6 KB the same point runs 883 bps wire /
3647 bps goodput — amortized. Close robustness is bought with handshake airtime, not
with steady-state throughput.

Original design record:

**Problem, with the field's causal chain:** the first v0.03 contact died dirty because all
three DISCONNECTs flew at rung 0 (16-QAM, breakpoint ≈ +14 dB) over a path the responder
measured at **+12.7 dB — below the rung's own waterfall** — while rung-4 DATA delivered
fine. The rate controller follows `peer_snr` for *every* frame, so the most close-critical
frames ride the most fragile waveform precisely when the link is marginal.

**Baseline copied:** Mercury states it directly — control always rides the most robust mode
"so signalling survives when payload cannot"; VARA and PACTOR do the same
([`prior_art_arq.md`](prior_art_arq.md)). And Fractor *had* it: the stop-and-wait session
pinned `control_idx` to a robust rung (`arq/session.py`); the consolidation dropped it —
same regression class as the IDLE-responder loop.

**Design:** `AdaptiveLink.transmit` sends any burst consisting **entirely of control frames**
(CONNECT / CONNECT_ACK / ACK / DISCONNECT / KEEPALIVE) at the **anchor**; mixed bursts
(DATA + piggyback) keep `tx_rung`. Unilaterally safe: the receiver's anchor rescue already
retries the anchor whenever the expected rung fails, so an un-upgraded peer decodes
anchor-rate control today. Cost: control airtime up (0.8 → 1.7 s per frame at the extremes)
— on frames that are rare and small; the close sequence gains the anchor's ~10 dB of margin.

**Gate:** multi-seed low-SNR station sim, clean-close rate with/without; turn tests green;
no wire change.

### M8 — bit-identical retransmits (BUILT 2026-08-28, cache redesigned per review)

Adversarial review verdict: REDESIGN the cache spec, keep the goal — the drafted
`(type, seq)` key had three silent-corruption paths (mod-256 seq collision past 256 chunks;
KEEPALIVE frozen ack via SACK-in-seq; re-chunk index reuse). As built: **DATA frames cache
by absolute chunk index**; entries die on ack retirement and wholesale on `rechunk`; the
**final frame of a multi-frame burst is always fresh** (it carries the ack/telemetry the
peer reads — combining for that slot honestly forfeited), while single-frame bursts replay
verbatim — exactly the deep-SNR regime the −5/−6 dB bench measured (0/24 solo, 5/6
combined). Control frames replay only on their own consecutive retry paths (CONNECT /
DISCONNECT / linger-ACK caches; KEEPALIVE never cached). Gates added and passing: a
300-chunk transfer with periodic loss across the seq wrap, a re-chunk between send and
retransmit, and bit-identity asserts on both burst shapes. Known boundary from review G′,
accepted and recorded: partial-loss multi-frame retransmits shift surviving chunks to new
slots, so slot-keyed combining does not engage there — combining's claim is the
single-frame/total-loss regime.

Original design record:

**Problem (documented in `RESULTS`/CLAUDE.md):** a retransmitted frame re-encodes with live
`snr_q`/`doppler_q`/`ack_seq`/SACK, so it is a *different codeword* — Chase combining sums
LLRs of different codewords and delivers CRC-garbage: 15 genuine combines, 0 bytes at −5 dB.
Memory-ARQ requires identical repeats; the piggybacked ACK wants currency.

**Design — transmit-side frame cache, no wire change:** the session caches the exact encoded
bits per `(type, seq)` at first transmission; a retransmit replays the cached bits verbatim.
Staleness audit, field by field: `ack_seq`/SACK — `_consume_ack` retires only in-flight
frames and the mod-256 cumulative test cannot regress, so a stale ACK is bounded re-send
waste, never corruption; `snr_q`/`doppler_q` — stale telemetry is diluted by every
KEEPALIVE/ACK carrying fresh values each turn, and the OLLA/smoothing already absorbs
report jitter; CONNECT's timing payload — `turnaround_s` is a session constant, so CONNECT
repeats were near-identical already. Receiver needs **zero change**: the combiner starts
working because the repeats become what it always assumed they were.

**Gate:** deep-SNR sim with forced losses — delivered bytes at −5/−6 dB with combining,
cache on vs off (the −5/−6 dB bench result showed 0/24 solo vs 5/6 combined on *identical*
codewords, so the effect size is known); turn tests green.

### Parked, worth a PRD when the field campaign settles: scheduled-listen (2026-08-28)

PACTOR's deepest trick is the synchronous cycle — the control signal needs no acquisition
because its arrival time is known. We deliberately did not copy it (commodity-OS audio
cannot promise slot-level determinism; the ladder spans 0.35 s–5184 s frames; a fixed cycle
forfeits burst adaptivity, our measured 2.16–3.32× (pre-2026-09-06 convention; retired 2026-09-07, `RESULTS.md` §goodput) edge). The middle path per the prior-art
lesson ("fix the cycle, or measure the turnaround and tell the peer"): **keep acquisition
but narrow its search window to the predicted reply time ± tracked drift.** The assets now
exist — listen windows are already derived from frame airtime, `OTARxInfo.clock_ppm` tracks
sample-clock offset, and the acquisition gate's CFAR detector is ROC-calibrated
([`prd_acquisition_gate.md`](prd_acquisition_gate.md)). Payoff: tighter guard, cheaper
acquisition, and possibly a revived M3b compact ACK (its blocker is exactly acquisition on
a short frame). Degrades gracefully where a hard cycle degrades catastrophically. Design-
touching → full Research → Gate cycle; do not build mid-campaign.

### Considered, deliberately not built: a WAIT / "receive not ready" frame (2026-08-28)

Should a station be able to say *give me more time to process this*? Surveyed: the HF
incumbents have no such mechanism — PACTOR budgets processing as a constant inside its fixed
cycle (dedicated DSP engineered to fit the slot; PACTOR-II shrank its packet to preserve the
cycle), ARDOP times out and eventually gives up. Explicit receiver flow control exists only in
the async windowed family — HDLC/LAPB's **RNR**, inherited by AX.25; TCP's zero-window — where
keying an extra frame is cheap. The prior-art lesson above ("fix the cycle, or measure the
timing") stands — and on 2026-08-28 Fractor switched branches: **fix the cycle. The slot is
the budget.** The turnaround is a fixed protocol constant; processing is engineered to fit it
(burst size now, the Phase 3 port later), and the station *polices* the slot every turn rather than
adapting to violations. The runtime-adaptive alternative was built, committed (`2c2f539`) and
reverted the same day: an elastic window pays for slow software with everyone's goodput
(turnaround dominates it, 792 → 109 bps across 0 → 3 s), and it is the opposite of the branch
every HF incumbent took. Under a fixed slot a WAIT frame is even less coherent — the slot
exists precisely so nobody needs to ask for time.

Declined because: no baseline to copy (it would be an invention under the engineering stance);
the 3-bit FrameType space is full, so it costs a format bump; and the real price is a
**concurrent station loop** — to say "still busy" while busy, the station must key up before
decode finishes. If field logs ever show outliers matter, the wire can already express it
without a new type: a KEEPALIVE with ``end_of_turn=False`` is semantically RNR ("I hold the
turn, more coming"). The deeper fix for slow processing may be the Phase 3 port — Rust by
owner gate 2026-09-13 — which is also PACTOR's actual answer. Conditional, not settled: that
gate chose a language and did not authorise porting, Stage 0 (`prd_rust_port.md` §9) remains a
kill gate, and current evidence favours its criterion 1, the shortfall being dominated by slot
count rather than per-slot cost.

**The turnaround term is bigger than the protocol.** At the deployed 0.5 s turnaround,
27–59% of airtime is spent reversing the link rather than sending; by 3 s it is 86%. That
settles the question §8 left open — turnaround *is* the dominant term, so the windowing half
of the design is worth building rather than dropping.

**The handshake opens on the deepest rung in the ladder.** Rate control bootstraps at the most
robust operating point, which is the floor mode at 0.19 bps. A whole 972-bit block there keys
the transmitter for **5184 s — over an hour** — before a byte of payload moves, and the
CONNECT_ACK adds another 162 s. The old cost model billed that CONNECT for its 56 header bits
and hid it completely.

**Fixed since** (`arq.phy.selectable_rungs`): session rungs are bounded by mode-scoped frame
airtime — 15 s coherent/floor, 64 s crawl — and `session_rungs` puts the coherent anchor first,
so a session opens on rung 8. The rest of this subsection records the defect as it was measured
and why the workaround existed; it is no longer live.

This is a rate-control defect, not a turn-protocol one, and it was **flagged rather than fixed**
here. The v0.01 field stations never hit it because they pin the rung and disable adaptation —
so the deployed workaround was real and the defect underneath it had never been measured. The
principled fix is to bound rate selection by a maximum acceptable frame airtime, which is its
own change with its own risk; the field log already says the same thing from the other side
("floor mode is unusable for live ARQ" at 655 s/frame).

**A framing gap between the ladder and the deployed waveform.** The ladder's
`turbo-bpsk-803bps` is the QAM-turbo framing; the station that flew runs `TurboLink` at
693.5 bps data-only — ~16% apart, two implementations of nominally the same BPSK r1/2. Sim
goodput on that rung reads ~16% optimistic against the waveform that actually flew. Flagged,
not reconciled; it does not change any conclusion above, since the turnaround comparison is
a ratio.

### Gate proposal, awaiting owner go/no-go: rate-selection authority and a short-transfer criterion (2026-09-19)

Two questions, pulling opposite ways, raised by reading STANAG 5066 Edition 4 against what
this stack already does ([`prior_art_arq.md`](prior_art_arq.md) §STANAG 5066 Edition 4).
Research and solution are below; the review step names the falsifier; **nothing is built.**

**Research.** Edition 4's Annex C replaced Edition 3's receiver-controlled Data Rate Change
with sender-controlled Data Rate *Selection* — the sender picks, the receiver's EOW 8/9 are
advisory and explicitly do not bind it. Edition 4 also splits the recommendation in two: EOW 8
for bulk throughput, EOW 9 for the fastest speed with very low loss on short, latency-sensitive
traffic, the rule Isode's parameter study states as "for short messages, use a speed
significantly slower than the throughput optimum". This repo went the other way on rate
authority three days earlier (WS2.y, `331bab6`) and has one criterion for all traffic
(`RateController(criterion="goodput")`).

#### Q1 — should rate authority move to the sender? Recommendation: **no, and record why.**

The regime argument is real but secondary: Edition 4's drivers are duplex, non-ARQ multicast
(ACP142) and wideband waveforms the receiver autobauds off the preamble, and none of the three
describes a point-to-point half-duplex always-ARQ link. The load-bearing argument is cost.

**Rate authority is authority over the receiver's decode search.** `rate_idx` is on the wire
(5 bits, `arq/frame.py`), but a receiver must already be demodulating at the right rung to read
the header that names it. Today `AdaptiveLink.rx_rungs` runs **two** passes — the newest and
previous rungs *our own reports commanded* — and that bound exists precisely because the
receiver set them: they are the only two values the sender can be flying (the pair covers the
crossing burst where the newest report was lost). Sender-selects unbinds it, and the three ways
out are all worse here:

- try the ladder blind — 19 rungs, against a budget where Pi-class keep-up margin is 0.31–0.57
  at `cpu_factor` 10 and delivery is already phase luck (§8 gate record,
  [`prd_streaming_receive.md`](prd_streaming_receive.md); `last_decode_passes` is charged frame
  by frame in the streaming ledger);
- real autobaud — rate recoverable from the preamble, which is what STANAG 5069's wideband
  waveforms have and this single-carrier preamble does not. A PHY change below the ARQ layer,
  for no gain in a 2.4 kHz channel;
- sender pre-announces a turn ahead — a turn of adaptation lag on a channel measured stationary
  only over minutes ([`bench_results/sounding_campaign_2026-09-18.md`](../bench_results/sounding_campaign_2026-09-18.md)).

So the recommendation is to keep receiver-commanded rate and record the reason, which is not
the one the commit history currently gives: the receiver's authority is what holds the decode
search at two passes, and that bound is load-bearing on the deployment target. **Revisit only
if** a mode with no reverse channel appears (broadcast, multicast, or true duplex), or the PHY
gains a preamble-borne rate field — either of which changes the arithmetic, not the taste.

#### Q2 — should the criterion fork on what the data is for? Recommendation: **build the measurement, then gate.**

The asymmetry Edition 4 encodes is already measured on this stack
([`bench_results/station_over_measured_2026-09-19.md`](../bench_results/station_over_measured_2026-09-19.md),
`sim` against measured fading): a wrong Doppler declaration at 600 B, 16 dB, 1 ms delay
delivered nothing in 26 key-downs, while the same declaration at 3000 B recovered bit-exact in
12 at 1291 bps. Over-reach is fatal on a short transfer and self-correcting on a long one,
because the outer loop needs frames to correct with and a short transfer does not supply them.
That is one operating point, not a curve — see the falsifier.

**The obstacle, and the way round it.** A short-transfer criterion looks like it needs
sender-side authority, because the criterion is a function of bytes remaining and only the
sender knows that. It does not. **Move the information, not the authority:** tell the receiver
how much traffic is coming and let it keep commanding. Authority stays single-valued (one map,
one wire number, rung agreement by construction — WS2.y's fix untouched), the decode search
stays at two passes, and the sender gains nothing it could use to disagree.

Three candidate mechanisms, cheapest first; the review step picks one:

- **(a) Free, crude.** `more_queued` already says "the sender has more data after this turn". A
  first DATA burst with `more_queued` clear *is* a short transfer, to within one burst. Zero
  wire change, available today, and coarse in exactly the region that matters least (it cannot
  distinguish 600 B from 3000 B when both exceed one burst).
- **(b) Per-session, in the CONNECT payload.** The v4 CONNECT payload already carries callsign,
  a capability bitfield and the Doppler operand ([`prd_frame_v4.md`](prd_frame_v4.md) §2.2,
  §2.6); a declared total transfer size rides there for the cost of payload bytes and no header
  break. Right when a session is one message, which is what the stations do today.
- **(c) Per-frame, in v5 — and it is not free.** The 8 reserved bits in
  [`prd_byte_position_arq_v5.md`](prd_byte_position_arq_v5.md) §4.4 sit in the `data_offset`
  field *on an ACK*, i.e. receiver→sender, which is the wrong direction for a transfer size.
  On a DATA frame that field is fully used, so a per-frame bytes-remaining bucket costs real
  header bits on top of v5's +16. Its only cheap moment is while v5 is still being designed;
  after that it is another wire break. Worth naming now precisely because the window closes.

**What the receiver would do with it** is a second, separable question and is *not* proposed
here. The obvious shape — bias the goodput criterion toward a lower FER when the whole transfer
is short, because there is no time to correct a bad seed — is a hypothesis with no measurement
behind it, and the goodput criterion has no single right error rate (`arq/rate_control.py`).
Deciding the mechanism does not commit us to the policy.

#### Review — the measurement that would prove this wrong

The claim under test is: *a transfer short enough that the outer loop cannot converge is better
served by a rung below the goodput pick, and the loss on long transfers is smaller than the gain
on short ones.* It dies if any of these comes back:

- **Sweep, not sample.** Delivered goodput and delivery rate over payload size × SNR × Doppler —
  the sizes bracketing one burst through many (≈200 B … 5 kB), the measured-fading channel of
  `station_over_measured_2026-09-19.md` rather than a static one, several seeds per cell, both
  criteria run on identical noise. A single point is a hypothesis; this file already says so.
- **Falsifier 1.** A short-transfer derate that costs more on the bulk cases than it saves on
  the short ones, integrated over a plausible traffic mix. Then the fork is not worth its
  complexity and the answer is "one criterion, correctly".
- **Falsifier 2.** The 600 B failure reproducing just as badly *with* the derate — i.e. the
  mechanism was never the criterion but the wrong Doppler declaration. The same document already
  shows honest telemetry fixes that case ([0, 8] → [5, 6, 8], 26 → 10 key-downs). If the derate
  adds nothing on top of truthful Doppler, fix the telemetry and stop.
- **Falsifier 3.** Any regression in the sim gate, the Pi-class delivery report, or
  `last_decode_passes` — the whole point of the shape above is that it costs neither.

#### Gate — what the owner is being asked

1. **Q1: record "receiver-commanded stays", with the decode-search reason**, and the two
   revisit conditions. No code. *(Recommended.)*
2. **Q2: authorize the sweep only** — the measurement above, no mechanism and no policy — with
   the mechanism choice (a)/(b)/(c) and the receiver-side policy returning as a second gate on
   its numbers. *(Recommended.)*
3. Or: decline Q2 outright and leave one criterion, in which case the v5 reservation in (c)
   should be spent on something else.

Until 1 and 2 are ticked this is research, not a plan, and nothing here touches code.

## Decisions

Settled, and folded into the sections above:

1. **Additive, not a replacement.** The turn protocol is a new module beside `ArqSession`;
   stop-and-wait is retired later, once the new path has its own field result (§6).
2. **Take the header extension**, frame format version 3, accepting that v0.01 and v0.02
   stations cannot interoperate. **Revised (§5c):** the byte buys a *session identifier*, not
   a selective-ack bitmap. Windowing measured 6–7% worse than the same burst as one frame, and
   the burst fades as a unit on the profiles where the coherent rungs are used, so cumulative
   `ack_seq` — already in the format — is the right default and the bitmap is not worth a byte.
3. **New live scripts, versioned.** v0.02 is a new generation in `scripts/stations/`, not an
   edit of the pair that made the first contact (§7 M4, `docs/reference/station_versions.md`).

P2 (2026-09-07), awaiting the owner's tick — recorded here because this is where the design
lives (`STATUS.md` carries the same list with the deciding numbers):

4. **Recovery-listen grid `seize_grid_s`** — quantise the recovery window so the initiator's and
   responder's ceilings cannot tie (min gap Q/2 = 0.800 s by construction vs 0.000 s today).
   Built, verified, reverted in P2 because it re-pins the frozen wall-clock instrument
   (`initiator_window_s` 2.817 → 3.200 s). 2026-09-13 (WS2 step 3): built as
   `TurnConfig.seize_grid_s` (Q from the negotiated turnaround) but left **default off**.
   Enabling it phase-locked the wall-clock sim's legacy field run into non-delivery
   (22/22 → 0/22 bytes, seed 1) and failed the streaming Pi-class run. Owner: needs a de-phasing
   term or a lock sweep before it can default on.
5. **Duplicate CONNECT mid-session** — the same-id reconnect is pinned as a full receive-state
   reset by two corruption guards; a wire-delayed duplicate therefore discards the delivered
   prefix. Not changed; candidate is to defer the wipe to the next DATA and key it on the sequence.
6. **`TurnSession.session_closed = done or not _established`** (landed) — the teardown
   invariant now tolerates a responder that never established, **paired** with fuzz invariant 5
   (`idle_responder_keyed`: such a responder must never have keyed). Not optional.
7. **`--excise`** (landed, opt-in) — the QRM frame-excision port reaches the station behind a
   flag; the no-regression gate is the sim gate with the flag on.

8. **Rate-selection authority, and whether the criterion forks on transfer size** (2026-09-19)
   — raised by STANAG 5066 Edition 4, written up as a gate proposal in §9. Two ticks are
   being asked for: keep receiver-commanded rate *for the decode-search reason* rather than
   the regime reason, and authorize the payload-size sweep without committing to a mechanism
   or a policy. Not started; nothing in it touches code before the tick.

Still open, deliberately: the **burst length** is an output of measurement, not a constant —
and per §5b it should ultimately be derived from the measured coherence time rather than
chosen at all.

## Appendix — reproduce the failure

The field failure is documented in `bench_results/ota_6m_field.md` (400 m, run 2). It has no
offline reproduction today; building one is M2's first test, and the shape is: deliver the
final DATA, drop the ACK that answers it, and assert that the initiator stops cleanly within
a bounded number of frames instead of retransmitting indefinitely.

```
# the stop-and-wait baseline this PRD must beat (before M1, on the optimistic cost model)
python scripts/run_two_station_sim.py
```
