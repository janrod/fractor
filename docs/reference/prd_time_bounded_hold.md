# PRD: a time-bounded hold for the S2 fade fallback — 2026-09-27

**Status: SHIPPED at T = 900 s, owner gate taken 2026-09-27** (`docs/devlog.md` "Owner gates
taken 2026-09-27" item 3), **with hold key-downs passing through A8's listen-before-talk gate.**
`TurnConfig.fade_hold_s` defaults to `DEFAULT_FADE_HOLD_S = 900.0`; `--fade-hold-s 0` (or
`fade_hold_s=0.0`) restores the pre-gate window budget. Accepted cost, named at the gate: a peer
that dies mid-fade is keyed at for up to T. The rest of this document is the prototype's evidence
as written for the gate; where it says "default off" or "shipped = 0", read "the pre-gate tree".
Backlog P1 "controller model of time"; `prd_short_payload_frame.md` step 3 (b) and everything
after it; `s2_termination_2026-09-27.md`.

## Gate taken 2026-09-27: what landed, and the falsifiers re-run at the new default

- **The A8 gate on hold key-downs** (`TurnSession._on_timeout`). While the hold governs, a
  silent window that would key asks `_channel_is_busy()` first, the same callback CALL and its
  retries use. Busy DEFERS: nothing is keyed, nothing is consumed (`_sent` keeps the unacked
  chunks), `lbt_deferrals` and `hold_lbt_deferrals` count it, and the next silent window asks
  again. The hold's clock keeps running, so a channel that never clears still ends the session at
  the first window end ≥ T. A window the WINDOW budget governs (no fallback armed) is live
  in-session recovery and is never gated — ARDOP's scope stands. Fails open. The station now feeds
  the busy sensor while `hold_active` as well as before the session opens, so the verdict is not
  a pre-session floor. `arq/tests/test_time_bounded_hold.py` pins all four behaviours. Measured
  reach is A8's, unchanged: an energy detector, ≈ −1 dB@4k at 50%.
- **Falsifiers at T = 900** (`sim`, protosim, 16 paired seeds,
  `scripts/run_time_bounded_hold.py --family sweep --family deep13 --family vanish --family
  matrix --arms nohold,hold --holds 900`), reproducing the 900 row of the curve below exactly:
  all eight default-matrix arms **128/128 tx timelines hash-identical** to `fade_hold_s = 0`
  (F-b3); `fade+6-to--13@10s` **14 → 16/16 delivered during the fade**, window-budget give-ups
  7 → 0 (F-b1b); −18 dB fades 300/600/1200 s at **16/16/0** against 16/0/0 (F-b1); `vanish@10s`
  ends at 909/992 s median (initiator/responder), **every hold-ended station inside T + W_own
  (32/32, and 25/25 on `−13 → gone`)** (F-b2); lift → first delivery 49 s (300 s fade) and 118 s
  (600 s) (F-b4). **Zero invariant violations** (integrity, liveness, no_exception) in every cell.
  `scripts/run_short_control_protosim.py --arms A --seeds 16`, the shipped arm, at T = 900 against
  T = 0: identical on the eight matrix arms; `fade+6-to--13@10s` 14 → 16/16 (all during);
  `fade+6-to--18@10s` **0 → 16/16** (all after the 612 s lift, 774 s keyed against 389); clean.
  The busy gate is inert in both harnesses (neither wires a `channel_busy`), so these are the
  hold's numbers, not the gate's.

Evidence class on every number below: **`sim`** (protosim on the measured FER surfaces,
`ccir_moderate`) unless marked **`sim`, real PHY** (the two-station wall-clock sim through the
real modem, `arq.par_bench.run_one_session`, legacy full-window path). Nothing on a radio.

## Research

**The two failures this answers, both measured.**

1. *Below rung 19's floor a survivable fade becomes a give-up* (`prd_short_payload_frame.md`
   step 3 (b)). The session's give-up counts listen **windows** (`TurnConfig.max_burst_retries =
   6`, `_on_timeout`), and a window is as long as whatever was keyed: 4 s to 46 s across rungs.
   Making control cheap (A7 (a), 1.99 → 4.16 s frames) shortened the session's wall-clock life
   by the same factor. Shipped gives up at 366 s inside a 602 s fade; full-frame control survives
   it only because its windows last 25–46 s, and then gives up at a median 1053 s inside a 1202 s
   fade (`below_band_hold_instruments_2026-09-26.md`).
2. *A lone survivor outlives a dead peer by ~10×* (`s2_termination_2026-09-27.md`, real PHY).
   S2's two rescue terms — the give-up credit (`fade_fallback_extra_windows = 4` per rung change)
   and the listen ceiling widened to rung 18's frame (82.8 s per silent window at the responder)
   — multiply on a station whose peer has gone: 3 + 5 × 3 + 7 = **25 windows × ~93 s ≈ 2092 s**
   against 7 × ~22 s ≈ 160 s, keying 104 s of airtime in 25 PTT cycles at nobody. Removing the
   two terms restores closure (12/12) and loses the rescue (5620 → 4320 B over 12 seeds).

Both are the same fact: **the unit is wrong**. A budget denominated in windows is elastic in
exactly the two ways that hurt — short when the frames are cheap, long when the walk credits it.

**What the incumbents count** (`prior_art_arq.md`, "What the give-up budget counts"). Mercury:
two levels — a per-frame retry count of 10 slots at the mode's retry interval that drives
*rate* decisions and resets on exhaustion, never disconnecting, under a wall-clock
`ARQ_NO_PROGRESS_TIMEOUT_S = 180` since the last ACK that advanced the send window, seeded at
CONNECTED, which alone ends the session. ARDOP: `ARQTimeout = 120` s from the last new data
frame or ACK sent; no retry count at all in a connected session. PACTOR: `MAXErr = 70` cycles,
which is time because the cycle is fixed (~88 s). Every one keeps keying at its normal cadence
while waiting; none backs off or goes quiet. And **every one of those defaults would give up
inside the 602 s protosim fade** — the incumbents settle the unit and the shape, not the value.

**What this repo already has.** `TurnSession.advance` already defines forward progress: it
resets `retries` when `(len(_rx_buf), pending)` changes — data arrived, or our queue drained on
an ack. That is Mercury's "ACK that advanced the send window" for a sender and ARDOP's "new data
frame" for a receiver, one event, already counted. The FSM is deliberately clock-free ("no PHY,
no I/O, no clock", `arq/turn.py`), and the one precedent for injecting an environment fact is
`TurnConfig.channel_busy`: a zero-argument callable, `None` = inert. The instruments the design
needs exist since 2026-09-26: `fade_duration_scenarios()` (−18 dB at 300/600/1200 s),
`peer_vanishes_scenarios()`, `fade_lift_s()`, and the real-PHY probe
(`scratchpad/s2term/trace.py`'s shape, `run_one_session` at +8 dB, 600 B, 12 seeds).

**What is NOT in the record.** No measured HF fade-duration distribution. The 602 s fade is a
construction (`protosim.deep_fade_scenarios`); 300/600/1200 bracket it so a fit shows.

## Solution, on paper

**Baseline copied: Mercury's two-level shape.**

- *Level 1, unchanged:* the window-counted retry loop. `retries` still counts silent windows,
  S2's walk still steps a rung every N = 3 of them, the credit still applies. These drive
  **what is keyed**. Mercury's level 1 "resets on exhaustion and keeps transmitting"; ours is
  bounded by the robust family being six rungs and then continues at the deepest.
- *Level 2, new:* `TurnConfig.fade_hold_s` — seconds without forward progress after which the
  session gives up, **and the only thing that ends it while a fallback is armed.** Seeded when
  the session enters `in_session` (Mercury: "seeded at CONNECTED so it always has a baseline"),
  reset on the existing progress event in `advance`, read at the end of every silent window in
  `_on_timeout`. When it fires the exit is the existing give-up (`gave_up = True`, `DONE`), so
  every caller that reads `gave_up` sees the same thing it saw before.

**Scope, and why every clean session is byte-identical.** Level 2 governs only while
`fade_fallback_airtime_s is not None` — the session's own view that S2 has armed
(`absorb_window` sets it from `fade_listen_rungs`, which arms at the second consecutive silent
in-session window). Everywhere else the window budget stands unchanged: CONNECT and its retries
(the A8-gated path), the first two silent windows of any run, a session with S2 off, a ladder
with no robust rung, and teardown, where `disconnect_retries` bounds DISCONNECT on its own. So a
session in which S2 never arms cannot observe the change, and one in which it arms observes it
only if a give-up would have fired under one criterion and not the other.

**Time source.** `TurnSession.clock: Callable[[], float] | None`, an attribute the environment
sets after construction (the config is frozen, and the clock is the environment's fact, not the
protocol's): `WallClockSim` wires its virtual `_now`, `station_v0_03.build` wires
`time.monotonic`. With no clock the hold is inert whatever `fade_hold_s` says, and the session
says so (`hold_active`). No wire change, no new frame, no new field.

**Cadence unchanged.** The station keeps keying at its normal recovery cadence — on a silent
window it resends or keys a KEEPALIVE and listens to its ceiling, exactly as today. All four
incumbents do this and none goes quiet. The hold changes the give-up criterion and nothing about
what is keyed, which is also what makes level 1 and level 2 separable.

**The bound, with its window named (F-b2's demand).** The check runs at the end of a silent
window, so a station gives up at the first silent-window end at or after
`t_last_progress + fade_hold_s`: within `fade_hold_s + W_own`, where `W_own` is **that
station's own armed recovery cycle** — its own key-down plus its own listen ceiling. For a
responder armed for rung 18 that ceiling is 1.75 × (45.8 + 1.5) = 82.8 s and the key-down is
4.16 s (short KEEPALIVE) or up to 45.8 s (a rung-18 data resend): `W_own ≤ 128.6 s`. For an
initiator, 47.3 s + key-down. Measured per station from the timeline below, not asserted.

**Improvement on the baseline, backed by an asset the incumbents lack.** Mercury's 180 s is a
constant chosen without a channel evaluator; here `fade_hold_s` is read off a measured curve —
completion against fade duration on one axis, dead-peer cost on the other — from the
fade-duration and peer-vanishes instruments, which is exactly what CLAUDE.md's "design lens"
licence permits and its overfitting trap forbids doing at one point. The second improvement is
structural: because level 2 is in seconds, S2's credit and ceiling widening can no longer
multiply a survivor's life, so both rescue terms can stay at their gated values.

**Cost side.**
- *Courtesy.* A dead peer now costs `fade_hold_s + W_own` of keying into a channel that may be
  gone, at one recovery key-down per 47–83 s: at 600 s that is ~7–13 PTT cycles and ~30–55 s of
  keyed airtime on a shared frequency, against today's 25 cycles / 104 s over 2092 s. Whether
  hold key-downs go through A8's `channel_busy` gate is the owner's question, not this PRD's:
  a hold is closer to a retry than to in-session data, and the A8 gate was taken as "never
  in-session data".
- *A rung change no longer buys life.* Under the hold, the credit affects `retries` only, which
  no longer decides give-up while armed. A walk that takes longer than `fade_hold_s` without
  progress dies mid-walk — the floor on `fade_hold_s` is therefore the walk's own duration in
  seconds, which is window-denominated (N = 3 windows per step, 47–83 s per window) and so
  channel-dependent. Measured below; the prediction is in the falsifiers.
- *What it forecloses.* Nothing on the wire. It does make `fade_hold_s` and the S2 step count
  a coupled pair (the walk must fit inside the hold), which is one more term in the C1 row's
  "N, the step and the give-up budget are one coupled parameter".
- *New failure modes.* A hang, if the hold could stand without a clock advancing (guarded:
  no clock ⇒ inert, and the window budget resumes the moment the fallback disarms); a
  false give-up on a working deep link whose progress events are naturally far apart
  (rung 18 progresses one wire byte per ~93 s round trip; F-b3 is the tripwire).

**Code:** `TurnConfig.fade_hold_s` (0.0), `TurnSession.clock`, `_t_last_progress`,
`hold_windows`, `gave_up_by_hold`; `build_stations(fade_hold_s=)` in `wallclock_sim` and
`run_one_session(fade_hold_s=)` in `par_bench`; `protosim.run_one(fade_hold_s=)`;
`station_v0_03 --fade-hold-s`; `WallClockSim.__init__` wires the virtual clock. Tests:
`arq/tests/test_time_bounded_hold.py`. Sweep: `scripts/run_time_bounded_hold.py`.

## Review — falsifiers, written before the sweep ran

Operating point for every protosim cell: S2 at the gated N = 3 / extra = 4, A7 (a) short control
as merged, the burst-priced ceiling of `9a04fce`, 3000 B of prose, `max_burst` 8, 16 paired seeds
(0–15). Arms: **shipped** (`fade_hold_s = 0`), **B** (full-frame control capped at rung 19, the
"best alternative arm" the instruments named, via `run_short_control_protosim._arm`), and
**hold@T** for T ∈ {120, 180, 300, 450, 600, 750, 900, 1200, 1500, 1800} s. 120 and 180 are
ARDOP's and Mercury's constants. Three worker processes, BLAS pinned.

- **F-b1, not fitted.** On `fade+6-to--18@10s-for{300,600,1200}s`, one T for all three:
  completions ≥ shipped and ≥ B at every duration, keyed airtime < B's wherever B completes.
  *Prediction:* the last progress on this arm is at the fade's start (~10–30 s) and nothing
  progresses at −18 dB, so completion at duration D needs T ≳ D + (lift → first progress,
  50–160 s). No single T ≤ 1200 completes all three; a T ≥ 1500 completes all three at the
  dead-peer cost of ≥ 1500 s. **The curve is the result.** A T that completes 600 s and not
  1200 s is not a fit *if* the curve shows the same step at every duration — the fit F-b1
  forbids is a constant chosen because 602 s is the scenario.
- **F-b1b, the in-band rescue survives.** `fade+6-to--13@10s` keeps ≥ 14/16 delivered
  **during** the fade at the recommended T. *Prediction:* the first in-fade progress lands
  ~435–486 s after the fade starts (C1 row), so T < ~500 loses it; T ≥ 600 keeps it.
- **F-b2, it ends.** On `vanish@10s` and `fade+6-to--13@10s-vanish@300s`, at every T: each
  station's `session-done` ≤ its `t_last_progress + T + W_own`, with `W_own` read off its own
  timeline (max listen ceiling + max key-down), zero liveness violations, zero exceptions.
  *Prediction:* holds at every T; the responder ends within one of its own windows of the
  initiator when both ends' last progress coincide, and up to `T + W_own` after it otherwise.
- **F-b3, clean arms byte-identical.** Every arm of `default_scenarios()` at every T: the tx
  timeline (t, station, rung, frames, airtime) hashes equal to shipped's. *Prediction:*
  identical on the seven arms where the longest silence run is ≤ 5 windows; **`static-15-robust`
  breaks at small T**, because a working −15 dB link on rungs 17/18 has no-progress stretches
  of several hundred seconds and the credit is what keeps its window budget from firing today.
  The measured longest no-progress stretch on shipped `static-15-robust` sets the floor on T,
  and the recommended T must sit above it.
- **F-b4, recovery.** Lift → first delivery at the recommended T ≤ shipped's (57 s at 300 s)
  and ≤ B's (72 s at 300, 160 s at 600). *Prediction:* equal to shipped's where shipped
  recovers, because the hold changes nothing about what is keyed after the lift.
- **F-b5, the real-PHY rescue is kept and every session closes** (`sim`, real PHY, 12 seeds,
  `ccir_moderate` +8 dB@4k, 600 B, legacy path, 900 s horizon, the exact arm of
  `s2_termination_2026-09-27.md`): total bytes ≥ 5620 and `both_done` 12/12 at the recommended
  T. *Prediction:* the survivor's last progress is at ~54 s, so it closes at ~54 + T + 83 s and
  12/12 needs T ≲ 750; the seed-4/9 rescues need the walk to reach rung 20/19 without progress
  for ~3 × 3 windows × 50–90 s ≈ 450–800 s, so they need T ≳ 600–800. **These two may not
  overlap.** If they do not, the result is reported as a conflict for the owner, not resolved
  by picking the horizon-friendly value.

A falsifier that fires stops the recommendation, not the measurement: the curve is reported
either way.

## Results

All `sim` unless marked. Sweep: `scripts/run_time_bounded_hold.py`; raw JSON in the session
scratchpad (`tbh_main.json` first run, `tbh2_main.json` / `tbh2_matrix.json` final).

### Two things the first sweep found before any falsifier could be read

**Arm B no longer exists on this tree.** With A7 (a) merged, `AdaptiveLink.transmit` routes an
armed control burst through `_short_control_for` *before* `transmit_rung` is consulted, so B's
`transmit_rung` patch is never reached: B's tx timeline hashed equal to shipped's on **16 of 16
seeds in every one of the six cells** it was run in. The "best alternative arm" the (b)
instruments named was a property of the pre-(a) tree; the reference for F-b1 is therefore
shipped alone, and the instruments doc's B column is a historical number.

**The prototype as first written killed the session it had just saved.** Scoped to "while a
fallback is armed", the hold carried the session through the 600 s −18 dB fade and then, on
13 of 16 seeds, the responder gave up **50 s after the lift** (hold 750–1800 s: 3/16 complete,
and at 1800 s six seeds ran to the horizon with the initiator keying rung-18 DATA at nobody).
The trace (seed 1): at 616 s the responder hears the initiator's short KEEPALIVE on rung 19 — a
decode with no forward progress — which resets its silence run, disarms `fade_listen_rungs`
(its plan drops rungs 16/17/18, `fade_fallback_airtime_s` goes `None`), and hands the give-up
back to the window budget; the initiator's 45.8 s rung-18 DATA in the next window is then
undecodable, and `retries`, which level 1 had run to 21 under the hold, fires on that one
silent window. Mercury's no-progress budget governs until progress, not until a listen plan
changes. **Design correction, forced by the measurement:** once the hold has judged a window
it stays the governing budget until forward progress (`TurnSession._hold_latched`, cleared
only by `_stamp_progress`). A session in which S2 never arms still never enters it, so F-b3's
scope is unchanged. With the latch, the same seed completes at 777.5 s: the responder rides out
the non-progress decode, the mirror settles on rung 19 (both ends' last frames are rung-19
control), the initiator re-cuts back to k = 972 and delivers the remaining 66 B in one frame.
This is the same post-lift path the instruments doc measured for its arm B; the rung-18 crawl
(diagnosis (i)) is downstream of the hold and not touched by it.

**F-b2's window has a third term.** The bound as written was `T + W_own`. Measured at
T = 120/180 on the −13 dB arms, the initiator ended 20–58 s outside it — because the hold
cannot exist before the fallback does: `fade_listen_rungs` arms at the (N−1)th consecutive
silent window after the last **decode of any kind** (a KEEPALIVE resets the run as surely as
data), and `fade_fallback_airtime_s` is set after that window's `advance`, so the first window
the hold judges is the Nth silent one. Before that the window budget governs, exactly as
shipped. The bound is therefore
`done ≤ max(t_last_progress + T, t_last_decode + N·W_own) + W_own`, with `W_own` the
station's own longest recovery cycle, decode to decode (key-up + key-down + listen ceiling +
decode latency; 47–77 s for an initiator, 83–128 s for a responder armed for rung 18). The
arming term only binds when T is shorter than three of the station's own windows, which is
where ARDOP's and Mercury's constants sit on this ladder. One further miss of 0.35 s at T = 300
(seed 12, every −18/vanish cell) is decode-latency jitter: the check reads the clock at the
window's close and `session-done` is logged at the decode's end.

### The T_hold curve (`sim`, 16 paired seeds per cell, the latched prototype)

Completions out of 16. "dead peer" is `vanish@10s`: median `session-done` of the initiator /
responder, and protosim key-downs (over-counted, see below). "−13 → gone" is
`fade+6-to--13@10s-vanish@300s`. "matrix" is `default_scenarios()`, all eight arms: seeds whose
tx timeline hashes equal shipped's.

| T (s) | −13 dB, during | −18 dB 300 s | −18 dB 600 s | −18 dB 1200 s | dead peer ends (s) | dead-peer kd | −13 → gone | matrix identical |
|---|---|---|---|---|---|---|---|---|
| shipped | 14 | 16 | 0 | 0 | 437 / 520 | 52 | 10 | — |
| 120 (ARDOP) | **4** | **0** | 0 | 0 | 191 / 142 | 17 | **4** | not run |
| 180 (Mercury) | **7** | **0** | 0 | 0 | 249 / 200 | 21 | **7** | 128/128 |
| 300 | 12 | **0** | 0 | 0 | 377 / 328 | 29 | 10 | 128/128 |
| 450 | **16** | 16 | 0 | 0 | 461 / 544 | 57 | 10 | not run |
| 600 | 16 | 16 | 0 | 0 | 611 / 694 | 89 | 10 | 128/128 |
| 750 | 16 | 16 | 11 | 0 | 761 / 844 | 120 | 10 | not run |
| 900 | 16 | 16 | **16** | 0 | 909 / 992 | 152 | 10 | 128/128 |
| 1200 | 16 | 16 | 16 | 0 | 1208 / 1291 | 215 | 10 | 128/128 |
| 1500 | 16 | 16 | 16 | **16** | 1511 / 1593 | 279 | 10 | not run |
| 1800 | 16 | 16 | 16 | 16 | 1811 / 1894 | 342 | 10 | 128/128 |

Zero invariant violations in any cell of the final sweep (integrity, liveness, no_exception),
against the first sweep's twelve liveness failures at 1800 s, all of them the un-latched death
path above.

**What the curve says.**

- **One rule, not a fit: a fade of duration D completes when T ≳ D + 125 s.** 300 s needs
  450 (300 fails), 600 s needs 900 (750 is marginal, 11/16, five initiators giving up by hold at
  1538–1553 s with the lift at 612), 1200 s needs 1500. The 125 s is the last progress sitting
  ~5–12 s before the fade plus 50–230 s from the lift to the first delivery (median 118 s at
  600 s, 54 s at 1200 s). The same step at every duration is what F-b1 asked for; a constant
  chosen because the scenario is 602 s would have been 750, and 750 is the marginal row.
- **The incumbents' constants are wrong for this ladder.** At 120 and 180 s the hold gives up
  *inside* a 300 s fade that shipped survives (0/16 against 16/16) and loses most of the in-band
  −13 dB rescue (4 and 7 of 16 against 14). Mercury's 180 s contains ~1.2 of its 120–150 s retry
  exhaustions; here an S2 step is three windows of 47–93 s, so 180 s does not contain one step.
  The unit transfers, the value does not — the caution `prior_art_arq.md` ends on, measured.
- **Above its knee the hold is free on every arm that completes.** At T ≥ 450 the 300 s fade is
  byte-identical to shipped (16/16 hashes), at T ≥ 900 the 600 s and −13 dB arms carry the same
  numbers at every larger T: the hold never fires on a session that is going to deliver.
- **In band it is better than shipped, not merely equal.** `fade+6-to--13@10s` goes 14 → 16
  delivered during the fade at T ≥ 450: shipped's initiators on seeds 9 and 13 gave up mid-fade
  on the window budget (395 and 410 s), and its other five "give-ups" were *after* delivery —
  `_on_timeout` checks `retries` before its DISCONNECTING branch, so a teardown that starts with
  `retries` near 6 from the fade dies on the budget instead of closing. Under the hold those
  seven end by ACK (`gave_up` 7 → 0 at T ≥ 600). Cost: 347 → 385–401 s of keyed airtime, +11–16%.
- **The dead peer is bounded at T + one own window, at every T.** Initiator: T + 0.2…9.5 s at
  T = 900 (its protosim cycle is 33 s); responder: T + 76…85 s (its longest cycle is 87.7 s,
  the rung-18 ceiling). The one 0.35 s excess at T = 300 is the decode-latency jitter above.
  Shipped's survivor ends at 25 windows: 520 s in protosim, 2092 s on the real PHY.
- **A peer that dies mid-fade costs the initiator the full T.** On `−13 → gone` the initiator
  that had not completed by 300 s ends at 962–1110 s under T = 900 against 302–711 s shipped;
  completions are unchanged (10/16, all before the vanish). That is the courtesy price of the
  fades it rescues, and it is the number the owner's `channel_busy` question is about.

**Protosim over-counts what a mutually deaf pair keys.** On `vanish@10s` both stations are
alive and inaudible, and `reschedule_peer_close` pulls each one's window shut at the *other's*
burst-end, so the cycle collapses to ~5–10 s (342 key-downs in 1811 s at hold 1800 s). A real
survivor whose peer is silent runs its full ceiling — 47–83 s — which the initiator's last
cycle in the same trace shows the moment the responder dies (329 → 377 s). So the vanish arm's
key-down and airtime columns are an upper bound on the courtesy cost; the real-PHY probe is the
honest figure for a survivor (below).

### Falsifier outcomes

| | verdict | what was measured |
|---|---|---|
| F-b1 | **holds, with one clause vacuous** | At T ≥ 1500 completions are ≥ shipped at all three durations (16/16 against 16/0/0); at T = 900, ≥ shipped at 300 and 600 s. The "less keyed airtime than B" clause cannot be judged: B is shipped on this tree, and where shipped completes (300 s) the hold is byte-identical, where it does not (600/1200 s) shipped's 389 s bought nothing. The prediction — no single T ≤ 1200 completes all three — was right; so was the rule's shape. |
| F-b1b | **holds** | −13 dB during the fade: 16/16 at T ≥ 450, against the ≥ 14 asked. Prediction "T < ~500 loses it" was right (300 → 12/16); "T ≥ 600 keeps it" was conservative — 450 does. |
| F-b2 | **holds, with the bound corrected** | Both vanish arms, every T from 300 up: every station the hold ended lies within T + W_own (32/32; 25/25), one 0.35 s jitter excess. At 120/180 the initiator ends outside T + W_own because S2 has not armed: the bound is `max(t_last_progress + T, t_last_decode + N·W_own) + W_own`. Zero liveness violations. |
| F-b3 | **holds; the prediction was wrong** | All eight default arms, 16 seeds, six values of T: 128/128 timelines hash-identical to shipped, `static-15-robust` included. The predicted false give-up there does not happen: progress on rungs 17/18 at −15 dB arrives every window or two (FER 0.000/0.005), so no-progress stretches never reach 180 s; the 960 s "gap" in the table is the LINGER/DISCONNECT tail after delivery, during which `_on_timeout` is not the path. |
| F-b4 | **holds** | Lift → first delivery: 49 s at 300 s at every completing T (identical to shipped's 49); 118 s median at 600 s (T ≥ 900), 54 s at 1200 s (T ≥ 1500) — both under the instruments doc's B figures (72 / 160 s), and B never recovered 1200 s. |
| F-b5 | *see the real-PHY section* | |

### Real PHY — F-b5, the 12 seeds of `s2_termination_2026-09-27.md`

**Evidence class: `sim`, real PHY** — `arq.par_bench.run_one_session`, legacy full-window path,
`ccir_moderate`, +8 dB@4k, 600 B, `max_burst` 16, cfo 8 Hz, `cpu_factor` 1.0, `max_keydowns`
60, 900 s horizon, seeds 1–12, four paired arms, 2 worker processes, BLAS pinned
(`scratchpad/hold_probe.py`, `hold_sweep.py`, `hold_table.py`).

**One correction to the bar before the numbers.** F-b5 asked for "≥ 5620 B, the +1410". That
figure is not reproducible against: the termination doc's harness fell back to
`os.urandom(600)` (its `pb._payload` does not exist), so its payload was a fresh random draw per
session and incompressible. This probe uses `prose_payload(600)` — deterministic, and 2.1×
compressible, so ~285 wire bytes — which is why its shipped arm reads 6/12 closed and 4960 B
against the doc's 7/12 and 5620 B. The paired comparison inside this run is the evidence; the
doc's absolute bytes are not.

| arm | closed at 900 s | full 600 B | bytes | median session | mean air | survivors' end − last progress (responder) |
|---|---|---|---|---|---|---|
| shipped | 6/12 | 8 | 4960 | 753 s | 118 s | — (open at the horizon; 2092 s per the doc) |
| hold 300 | **11/12** | 9 | **5560** | 365 s | 129 s | 314…331 s, n = 4 (T + ≤ 31) |
| hold 600 | **11/12** | 9 | **5560** | 634 s | 134 s | 612…699 s, n = 4 (T + ≤ 99) |
| hold 900 | 7/12 | 9 | 5560 | 715 s | 138 s | none inside the horizon (T + 54 + W > 900) |

Per seed, against shipped:
- **Seeds 2, 6, 10 — the lone survivor.** Initiator dead at 38–54 s in every arm (0/0/160 B, as
  the doc). Shipped's responder is still keying at the 900 s horizon (23–24 key-downs, 64–70 s
  of air). Under the hold it closes at 331/336/369 s (T = 300, 14–18 key-downs, 34–43 s of
  air) or 618/650/694 s (T = 600), each within T + its own longest cycle (W_own ≤ 115 s here,
  the responder's rung-18-priced ceiling on the legacy path). The survivor's 2092 s becomes
  T + one window; the doc's 25 windows / 104 s of airtime becomes 14–18 / 34–43 s at T = 300.
- **Seed 7 — a rescue the doc did not have.** Shipped: 0 B, open. The initiator's window
  budget is exhausted at its third in-session silent window by four CONNECT retries (the
  documented "`sess.retries` is not reset by CONNECT_ACK"); the hold has just armed on that
  window, so under it the initiator lives, hears the responder's reply that shipped missed by
  0.1 s, and **delivers 600 B, closing at 755 s** — identical at T = 300, 600 and 900. That is
  the CONNECT-retry defect being masked rather than fixed, and it is +600 B on the real PHY.
- **Seed 3** — 600 B delivered in every arm; shipped's teardown is open at 830 s, the hold's
  closes at 361 s (300) / 736 s (600). The DISCONNECTING-under-the-window-budget shape noted above.
- **Seeds 1, 4, 5, 9, 11, 12** — byte-identical across all four arms (same key-downs, air,
  session time): the hold never fired. Seed 8 is open in all four arms at the horizon with
  600 B delivered and 39 key-downs, unchanged by the hold.
- **T = 900 closes 7/12 only because the horizon is 900 s**: the survivors' give-up lands at
  ~54 + 900 + W ≈ 1050 s. This cannot be shown on this harness by lengthening the horizon:
  `_channel_for` seeds the fade realisation over `span_s = max_virtual_s`, so a 1500 s run of
  seed 2 is a different channel draw (it delivered 600 B and closed at 301 s, the hold never
  firing) — the same caveat the termination doc records for its own horizon-lifted run. The
  evidence that a T = 900 survivor ends is the T = 300/600 rows (bound held with 31–99 s to
  spare on the same seeds) and protosim's 32/32 at every T on `vanish@10s`.

**F-b5 verdict: holds at T = 300 and 600 on this harness** — every session that shipped closes
still closes, five more close, bytes go 4960 → 5560, and no survivor outlives T + W_own. At
T = 900 the bytes hold and closure is outside the probe's horizon by construction. The prediction that
"12/12 needs T ≲ 750" was right for the reason given (54 + T + 83 against the 900 s horizon);
the predicted *conflict* with the rescues did not materialise — the real-PHY rescues (seeds 4,
9, 12: 600 B on rungs 20/19) reset the hold with progress every 30–60 s during their walk, and
seed 7's rescue needs only that the initiator not die at 54 s.

*Airtime is the courtesy column to read*: mean 118 → 129–138 s, all of it seed 7's 304 s of
keying to deliver where shipped keyed 69 s to deliver nothing. On the survivor seeds the hold
keys **less** (34–43 s against 64–70 s at T = 300).

## Recommendation for the gate

**Take the hold, and take it at T = 900 s as the operating point — the curve, not the constant,
is the evidence.** *(Taken 2026-09-27; see the top of this document.)*

Why 900 and not the incumbents' 120–180: those constants lose a 300 s fade that shipped survives
and most of the in-band −13 dB rescue, because on this ladder one S2 step is three windows of
47–93 s and Mercury's 180 s contains ~1.2 of *its* 120–150 s exhaustions. Why 900 and not 1500:
900 is the smallest swept value that dominates shipped on every arm measured — dead peer bounded
at T + one own window (against 25 elastic windows), 600 s fade 0 → 16/16, −13 dB 14 → 16/16,
300 s fade and the whole clean matrix byte-identical — while 1500 buys the 1200 s fade at 1.7× the
dead-peer cost. With no measured fade-duration distribution the point on the curve is the
owner's; the rule `T ≳ D + 125 s` says what each choice buys.

**What the owner also decides** *(decided 2026-09-27: yes)*: whether hold key-downs go through
A8's `channel_busy` gate. A
station in a hold keys one recovery frame per 47–93 s into a channel that may be gone for up to
T + W_own; the A8 gate was taken as "never in-session data", and a hold is in-session by state
and retry-like by nature.

**What it forecloses, and what it couples.**
- T and N are one decision with `max_burst_retries`: the walk (N windows per rung, six rungs)
  must fit inside T or the hold kills it mid-walk. Any later change to N, the step order or the
  window ceilings re-opens this sweep.
- While the hold governs, the give-up credit (`fade_fallback_extra_windows`) affects only
  `retries`, which no longer decides anything: it becomes rate-side bookkeeping. Retiring it is a
  separate decision; nothing here needs it.
- The survivor's courtesy cost becomes a constant T instead of a product of what was keyed. On a
  peer that dies mid-fade that is *more* than shipped keys today (`−13 → gone`: the initiator
  ends 962–1110 s against 302–711 s), and on a peer that dies after the fade far less (2092 s →
  ~T + 90). The trade is the fades rescued against seconds spent at nobody, and it is a courtesy
  question before it is a throughput one.
- No wire change; no new frame; `TurnSession.clock` is an environment attribute, so the FSM
  stays clock-free and every existing test that builds a bare session is untouched.

**Found on the way, not fixed, each its own row:**
- `_on_timeout` checks `retries > max_burst_retries` *before* its DISCONNECTING branch, so a
  teardown that begins with `retries` near 6 from a fade dies on the window budget with
  `gave_up = True` after everything was delivered (5 of 16 shipped seeds on `fade+6-to--13@10s`).
  A defect-fix candidate: `disconnect_retries` is the teardown's own bound.
- After a −18 dB fade the mirror can still latch both ends on rung 18 (instruments doc,
  diagnosis (i)); the hold keeps the session alive to meet it. In this sweep the mirror settled
  on 19 often enough for 16/16, but the 1 B per ~93 s crawl is reachable and the hold would then
  bound a session that is technically progressing only through `progress_window_s`.
- Protosim's `reschedule_peer_close` closes a deaf station's window at its deaf peer's burst-end,
  so a mutually deaf pair cycles at 5–10 s. Every protosim key-down count on a vanish arm is an
  upper bound; the real-PHY probe is the survivor's honest cadence.

**Not established.** Nothing on a radio. One channel, one SNR, one payload size on the real PHY.
The streaming deployable was not run (the probe is the legacy full-window path, where the
initiator's window cannot contain a reply; on the streaming path a *silent* window still runs to
its ceiling, so the survivor arithmetic is the same and the give-up time the same T).
