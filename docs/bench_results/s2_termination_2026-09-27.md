# S2 and the sessions that do not end: a survivor outliving a dead peer — 2026-09-27

**Evidence class: `sim`** — real PHY, two-station wall-clock sim on the **legacy full-window
receive path** (`arq.par_bench.run_one_session(..., streaming=False)`, the default and what
`test_par_bench.py`'s smoke runs). `ccir_moderate`, +8 dB@4k, 600 B, `max_burst` 16, cfo 8 Hz,
`cpu_factor` 1.0, `max_keydowns` 60, `max_virtual_s` 900. S2 at the shipped N=3 / extra=4 against
S2 disabled (`fade_fallback_after_silent_windows = 0`). Tree `3bd9a25` (A7 (a) and the
burst-priced ceiling of `9a04fce` included). Harness: `scratchpad/s2term/trace.py` — the probe
of `s2_real_phy_cost_2026-09-26.md` with the `WallClockSim.timeline` dumped per session.
Protosim figures are `arq.protosim.run_one` on the same tree. BLAS pinned, ≤3 processes.

**Verdict in one line.** Not a deadlock and not a teardown defect: when one station has given
up, S2 makes the survivor's own give-up **~10× later** (25 silent windows of ~93 s instead of
7 of ~22 s), and the legacy par-bench path puts most sessions into that state because its
initiator gives up before it ever hears a reply. The two S2 terms responsible — the give-up
credit and the listen ceiling widened to the deepest robust rung — are the same two that deliver
S2's rescue (12 seeds: +1410 B with them, +110 B without). No code does anything other than what
its gate said; the cost was priced on an arm where the peer comes back. **Design, not defect** —
options for the owner at the end.

## Expectations, written before the trace

- **(a) teardown keyed where the peer is not listening**: a DISCONNECT (or final ACK) keyed on
  the short/robust rung while the peer's windows in that span decode nothing and it stays in a
  data state.
- **(b) give-up credit**: `sess.retries` repeatedly credited, the same frame re-keyed many times,
  the give-up never reached.
- **(c) mirror latch**: after the last DATA, one end's `_peer_rate_idx` stays robust so its control
  stays short while the *other* end is not armed and never tries the short candidate — (a) caused
  by (c).
- **(d) ceilings**: `fade_fallback_airtime_s` is the max over all six robust rungs, i.e. rung 18's
  45.8 s frame, so every armed window is ≥ 46 s (×1.75 for the responder) even with nothing to hear.

Counterfactual predictions, written before those runs: with the credit off the seed-7 survivor
gives up near 500 s; with the ceiling widening off near 640 s; with both off, back to ~215–230 s;
with the mirror off or the short frame off, unchanged (no close inside 900 s).

## The trace — seed 7, event by event

The two arms are **byte-identical to 123.5 s** — every key-down, window and decode:

```
   0.1–25.1   CONNECT ×5 / CONNECT_ACK ×2 (init window 3.08 s; retries 1–4 are CONNECT retries)
  27.6        init hears CONNECT_ACK -> 6-frame DATA burst, rung 7, 5.13 s
  33.1        resp decodes 2 of 6 -> LISTENING, next window 19.215 s
  36.3, 45.1  init: silent windows 5, 6 (3.08 s each) -> resend the burst
  53.9        resp decodes 6/6 -> ALL 600 B DELIVERED, next: KEEPALIVE
  53.9        init: silent window 7 > max_burst_retries=6 -> DONE (gave up)
  54.0        resp keys KEEPALIVE (rung 7) -- 0.1 s after its peer quit
  76.8, 100.4 resp: silent windows 1, 2 (19.215 s ceiling), KEEPALIVE on rung 8
 123.5        resp: silent window 3
```

From here the arms diverge. **S2 off**: four more 19.2 s windows, KEEPALIVE on rung 8, give-up at
**215.6 s** (`retries` 7 > 6). **S2 on**, at the third silent window the responder arms:

```
 123.5  resp DEC heard=0  next=KEEPALIVE  next_listen=82.782   <- fade_listen_rungs armed:
                                                                  1.75 × (45.804 + 0.5 + 1.0), on
                                                                  the seize grid; own fallback = 20,
                                                                  retries 3 -> max(0, 3-4) = 0
 123.6  resp TX rung=19 [KEEPALIVE] 4.159 s                    <- A7 (a) short control frame
 217.2, 311.0   silent windows 1, 2 on the widened ceiling
 404.7  resp DEC heard=0  (silent 3 -> fallback 20 -> 21, retries 3 -> 0)
 498.5, 592.2, 686.0 (-> 19, retries -> 0), 779.7, 873.5 ...    still SENDING at the 900 s horizon
```

Final state at the horizon: initiator DONE (gave up at 53.9 s, both arms); responder SENDING,
`retries` 2, `_consecutive_silent` 11, own fallback rung 19, mirror `None`, delivery complete.

**What the trace rules out.** (a): no DISCONNECT is ever built — the initiator never reaches
`_all_sent()` acknowledged; the responder is keying KEEPALIVEs, the handoff, which nobody is
listening for because nobody is there. (c): the mirror is `None` throughout; the responder's
fallback is its own walk. The short frame (a's carrier) only changes the KEEPALIVE's airtime,
1.99 → 4.16 s.

**What it shows.** Two S2 terms multiply on a station whose peer is gone:

- **(d) the ceiling**: 19.215 → 82.782 s per silent window, 4.3×, from the first arming window
  on. `_listen_for` prices the whole robust family's worst frame (rung 18, 45.8 s) the moment
  `fade_listen_rungs` is non-empty, and stays there until a frame decodes — which, with the peer
  gone, is never. Its own comment says a ceiling that is too long "costs a streaming receiver
  nothing, since it replies when the burst resolves"; that is true of a window with a burst in it
  and false of a silent one, and while armed every window is silent.
- **(b) the credit**: each fallback-rung change grants `extra = 4` windows against the `N = 3` it
  consumed, floored at 0, so `retries` never exceeds 3 while the walk continues. The budget binds
  only after the walk ends at rung 18: **3 + 5 × 3 + 7 = 25** silent windows before give-up,
  against 7.

Together: 25 × ~93.7 s ≈ **2200 s** against 7 × ~22 s ≈ 160 s after the peer died. Measured with
the horizon lifted (`max_virtual_s = 3000`, `max_keydowns = 200` — note this re-seeds the fade
realisation over the longer `span_s`, so it is a different channel draw: 110 B delivered,
initiator dead at 55.9 s): the survivor gives up at **2092.5 s** after exactly **25** silent
windows with its fallback at rung 18, `retries` 7. A late give-up, not a hang — protosim's T2 in
`below_band_hold_instruments_2026-09-26.md` (4115.8 s on the 8× ceiling) is the same arithmetic.

The survivor's keyed airtime on a dead channel: 25 × 4.159 s = **104 s** in 25 PTT cycles over
~35 min, against 7 × 1.99 s = **14 s** in 7 cycles over ~2.7 min.

## Counterfactuals — seed 7, one term removed at a time

| arm | closed | delivered | session s | key-downs | note |
|---|---|---|---|---|---|
| S2 off | yes | 600 | 215.6 | 17 | initiator gave up 53.9 s; responder 7 windows of 19.2 s |
| S2 on (shipped) | **no** | 600 | 873.6 (horizon) | 22 | responder mid-walk, fallback 19, 11 silent windows |
| on, credit off (`extra = 0`) | yes | 600 | **498.5** | 17 | 4 windows of 82.8 s after arming — predicted ~500 |
| on, ceiling widening off | yes | 600 | **699.0** | 35 | 25 windows of ~25–30 s — predicted ~640; the rung-19 KEEPALIVE cycle is longer than the rung-8 one I priced |
| on, both off | yes | 600 | **224.3** | 17 | the S2-off session plus 2.2 s per short KEEPALIVE — predicted 215–230 |
| on, mirror off | **no** | 600 | 873.6 | 22 | byte-identical to shipped |
| on, short frame off | **no** | 600 | 855.2 | 22 | KEEPALIVE back on the 1.99 s anchor; same walk |

Every prediction held in direction and, for the three that matter, within 10% in value. Bytes
are 600 in every arm: nothing here trades delivery.

## The other seeds

- **Seeds 2 and 6** are seed 7's shape exactly: initiator gives up at 47.9 s / 38.6 s (110 B /
  0 B delivered, in both arms), the responder walks 20 → 21 → 19 (→ 16 on seed 6, 12 silent
  windows) keying a 4.16 s rung-19 KEEPALIVE every ~91–94 s, still SENDING at the horizon.
- **Seed 4 is a different case and an S2 success.** The initiator's own walk reaches rung 20 and
  then 19 and delivers **600 B on rungs 20/19** where S2-off delivered 220 B and gave up. At the
  horizon it is *tearing down*: DISCONNECT keyed at 851.8 s (rung 19, short frame), ACK from the
  responder at 882.5 s, initiator DISCONNECTING with `retries` 0, responder LINGER. Slow on the
  legacy path's turn cadence (30–60 s per exchange), not stuck.
- **Seed 1** closes in both arms (600 B; 212 s off, 420 s on): the initiator arms its own fallback
  (rung 20 → 19) and the session ends by teardown.

So of the four non-closing seeds in `s2_real_phy_cost_2026-09-26.md`, three are a lone
survivor spending S2's extended budget on a peer that already gave up, and one is a rescued
session that the 900 s horizon cut mid-teardown. (Seed 1's teardown, read off its trace: two
DISCONNECTs on the rung-19 short frame at 236.8 and 292.3 s, ACK at 302.0 s, initiator DONE
312.5 s, responder's LINGER ends 419.6 s.)

### Seeds 1–12, three arms

Same operating point, 36 sessions (`scratchpad/s2term/sweep.py`). "open" = not `both_done` at
the 900 s horizon.

| seed | S2 off | S2 on (shipped) | S2 on, credit + ceiling off |
|---|---|---|---|
| 1 | 600 B / closed / 203 s / 17 kd | 600 B / closed / 420 s / 19 kd | 600 B / closed / 212 s / 17 kd |
| 2 | 110 B / closed / 207 s / 19 kd | 110 B / **open** / 866 s / 23 kd | 110 B / closed / 215 s / 19 kd |
| 3 | 600 B / closed / 141 s / 27 kd | 600 B / closed / 77 s / 16 kd | 600 B / closed / 77 s / 16 kd |
| 4 | 220 B / closed / 222 s / 17 kd | 600 B / **open** / 883 s / 40 kd | 220 B / closed / 210 s / 16 kd |
| 5 | 600 B / closed / 209 s / 17 kd | 600 B / closed / 178 s / 15 kd | 600 B / closed / 218 s / 17 kd |
| 6 | 0 B / closed / 82 s / 15 kd | 0 B / **open** / 870 s / 21 kd | 0 B / closed / 91 s / 15 kd |
| 7 | 600 B / closed / 216 s / 17 kd | 600 B / **open** / 874 s / 22 kd | 600 B / closed / 224 s / 17 kd |
| 8 | 550 B / closed / 237 s / 17 kd | 600 B / closed / 626 s / 25 kd | 440 B / closed / 198 s / 17 kd |
| 9 | 0 B / closed / 246 s / 16 kd | 600 B / closed / 866 s / 35 kd | 0 B / closed / 215 s / 16 kd |
| 10 | 110 B / closed / 218 s / 18 kd | 110 B / **open** / 876 s / 23 kd | 110 B / closed / 227 s / 18 kd |
| 11 | 600 B / closed / 225 s / 17 kd | 600 B / closed / 625 s / 24 kd | 440 B / closed / 190 s / 16 kd |
| 12 | 220 B / closed / 143 s / 21 kd | 600 B / closed / 627 s / 26 kd | 600 B / closed / 158 s / 24 kd |

| arm | closed | full 600 B | bytes total | median session | process time |
|---|---|---|---|---|---|
| S2 off | 12/12 | 5/12 | 4210 | 216 s | 358 s |
| S2 on (shipped) | **7/12** | **9/12** | **5620** | 866 s | 1408 s (3.9×) |
| S2 on, credit + ceiling off | 12/12 | 5/12 | 4320 | 212 s | 399 s |

Three things the table says that six seeds could not:

- **The five open sessions are two kinds.** Seeds 2, 6, 7, 10 are the lone survivor (initiator
  dead by give-up at 38–54 s with 0–600 B delivered, responder walking on 83 s windows). Seed 4 is
  a rescue cut mid-teardown. Seed 9 is the same rescue that happened to finish, at 866 s.
- **S2 delivers 1410 B more across 12 seeds** — seeds 4, 9, 12 go 220/0/220 → 600 B and 8/11 go
  550/600 → 600 — by walking the *initiator* to rungs 20/19 where the legacy path's window
  contains nothing on rung 7. That is the fade rescue the gate bought, on a real PHY.
- **The counterfactual that restores termination also removes the rescue**: with the credit and
  the ceiling off, closure is 12/12 and bytes fall back to the S2-off figure (4320 against 5620).
  The two terms that make the survivor outlive its peer are the two that carry a live session
  through. It is one dial, and the 2026-09-26 table's "bytes: the same or better" and
  "termination: 2/6" are the same fact read twice.

## Why the legacy par-bench path sees this on almost every session

The initiator's window is 3.08 s (`_listen_for` at its own rung 7/8, ×1.0) and it re-keys every
~8.8 s; the responder records its whole 19.2 s ceiling before it decodes and replies. On this
path a reply is contained only by phase luck (the T1 defect this harness exists to baseline —
`par_bench.run_one_session`'s own docstring). Seed 7's initiator heard the CONNECT_ACK and then
nothing: **four CONNECT retries plus three silent DATA windows reach `max_burst_retries` at
53.9 s** — the first reply came at 54.0 s. The CONNECT retries counting against the same budget
is the documented "`sess.retries` is not reset by CONNECT_ACK" (CLAUDE.md, C1); it is why the
initiator dies at the 3rd data window rather than the 7th.

So on this path the normal end of a session is *both ends giving up*, and "closed" in the
2026-09-26 table meant that. S2 does not touch the initiator's death (its walk arms at its third
in-session silent window, which is the window that exhausts the budget — the credit lands after
`advance` has already set DONE); it multiplies the survivor's.

## Why protosim did not show it

Measured, not argued (`scratchpad/s2term/proto_end.py`, S2 on, seeds 0–3, tree `3bd9a25`):

| protosim arm | seeds | complete | `gave_up` | ends by | responder's last key-down after initiator's | longest silence run |
|---|---|---|---|---|---|---|
| `static+12`, `static+4`, `static+12-loss0.2`, `drift+10-at--6dB/h` | 16 | 16/16 | 0 | DISCONNECT / ACK | 2.6–2.9 s | 0–2 |
| `fade+6-to--6@10s`, `fade+6-to-0@8s`, `h6-static0` | 12 | 12/12 | 0 | DISCONNECT / ACK | 2.6–4.9 s | ≤ 5 (fade arm: exactly 3, the arming point) |
| `static-15-robust` | 4 | 4/4 | 0 | DISCONNECT / ACK | 27.7 s (rung-17 ACK) | 1 |
| `vanish@10s` (out of the matrix) | 4 | 0/4 | **4** | both give up | 4.7 s | **25 / 25** |

Three differences, in order of weight:

1. **The standing matrix never exercises the give-up path.** Every session on every shallow arm
   ends by clean teardown, because protosim's receiver resolves at the peer's burst-end
   (`robust=True`, `_streaming_close_time`), so the reply is always contained and the S2 arming
   that does happen (the fade arm's run of exactly 3) is cleared by the next decode. The credit
   and the widened ceiling only accumulate on a station that keeps hearing nothing, which on the
   matrix is nobody. The legacy par-bench path puts nearly every session there.
2. **Where protosim does exercise it, the windows are short.** On `vanish@10s` both stations
   walk the full 25 windows — the same arithmetic — in ~523 s, because each station's inaudible
   burst pulls the *other's* window close to its burst-end (`reschedule_peer_close`). A survivor
   whose peer is DONE and silent has nothing to pull its close in and pays the full 82.8 s ceiling:
   25 × 93 s. `below_band_hold_instruments` found this survivor on `fade+6-to--13@10s-vanish@300s`
   and the −18 dB arms ("the responder still ends 15–24 min after its initiator ... structural in
   every arm today").
3. **The verdicts differ.** Protosim reports `delivery_complete` and `terminated` on a 3600 s
   horizon with a 900 s no-progress liveness window; a 523 s or 2092 s give-up passes. The
   par-bench reports `both_done` at a 900 s horizon, where a 2092 s give-up reads as
   "did not close".

## Classification

Every behaviour in the trace is the one its gate described. The credit's own docstring says it
grants extra windows "each time the fallback rung actually CHANGES, bounded by the robust family
being finite (six members)", and its gate table priced the cost as "~3× the airtime ... on a
channel that might simply be gone" — measured on a fade arm where the peer returns. The ceiling's
widening to the deepest rung was chosen because the two ends' silence counters diverge. What this
measurement adds is the price on the arm the gate did not run: a peer that is gone. There it is
**~10× in time (2092 s against 215 s) and ~7× in keyed airtime (104 s against 14 s)** for the
survivor, and the smoke test pays it on every session.

Not a defect fix, so nothing is changed in `arq/`. Options, with what each costs:

1. **Bound the survivor in time, not windows** — the bounded hold `prd_short_payload_frame.md`
   step 3 (b) already proposes for the below-band case. A station that has decoded nothing for
   `T_hold` seconds gives up whatever its window count; `T_hold` sized to the longest fade worth
   waiting out. This measurement is a second, independent reason for it: the window-counted budget
   is what lets the ceiling and the credit multiply. Cost: the sweep across fade durations the PRD
   already says it needs; the peer-vanishes arms are the tripwire (`peer_vanishes_scenarios`).
2. **Do not widen the ceiling on a station that is not itself walking** — price `fade_listen_rungs`
   at the peer's *observed* rung plus one step rather than rung 18 for everyone. Recovers most of
   (d) (82.8 → ~25–30 s on rung 20/21) but re-opens the diverging-counters failure the doc measured
   (sender at 19 while the receiver was armed for 20/21); needs the −13/−18 fade arms re-run.
3. **`extra = N − 1`** so the budget still binds during the walk. Measured already in the gate table:
   `extra = 2` completes 0/16 on the fade arm. Not viable at N = 3. Zeroing the credit and the
   ceiling widening outright is the "both off" arm above: 12/12 closure and S2's rescue gone
   (4320 B against 5620) — so neither term can simply be removed; they have to be **bounded**,
   which is option 1.
4. **For the suite now**: the smoke baselines the pre-S2 legacy path; run it with
   `fade_fallback_after_silent_windows = 0`, or on `streaming=True`, or with a shorter horizon.
   One line either way; it changes what the smoke asserts, so it is the owner's, and it does not
   touch the protocol.

Recommendation: 1 as the protocol answer (it is already on the roadmap and this doubles its
evidence), 4 immediately so T1 can go green. *Option 1 is prototyped DEFAULT OFF and measured in
`docs/reference/prd_time_bounded_hold.md` (2026-09-27), including this arm's 12 seeds under the
hold.* 2 only if 1 is refused.

## What is not established

- One channel, one SNR, one payload size on the real PHY; the sweep above is 12 seeds. The
  mechanism is arithmetic and reproduced in protosim, so wider sweeps would move the fractions,
  not the shape.
- Nothing on a radio. The deployable runs the streaming receiver, on which a *silent* window still
  runs to its ceiling, so (b) × (d) applies there for a vanished peer; the ~93 s cycle and the 25
  windows are what a live station would key.
- The horizon-lifted run is a different channel draw (see above); its 25-window count is the
  reproduced fact, its 2092.5 s is one draw.
