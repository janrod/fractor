# The deployable's crawl receive path: three defects fixed, one left as design (2026-09-28)

`crawl_receive_fidelity_2026-09-28.md` gave the session simulators the deployable's crawl
receive window and found, on the real receiver, four things the ideal scheduler never showed. This
note fixes three of them in `arq/streaming_rx.py` (defect fixes: each restores an intent the
receiver already states), re-measures the fourth, re-runs the verdict table on the fixed receiver,
and prices the design question that remains. Evidence class of every number: **`passband-sim`**
for the receiver measurements (the station's own `build` → `AdaptiveLink.transmit` → 48 kHz card
→ `ccir_moderate` + 8 Hz → `RxTurn.receive_streaming`, paired seeds, 24 or 16 per point) and
**`sim`** for the protosim tables (the window model's constants are `passband-sim`). Regression
tests: `arq/tests/test_crawl_receive_defects.py`; instrument:
`scripts/run_crawl_receive_fidelity.py control-ab / grid-ab`, whose docstring carries the
falsifiers below, committed before either sweep ran (`ecfaffb`).

## Falsifiers, written before the runs

* **F_D1.** With windows that try the robust control candidates onset-blind, the idle rung-18
  CONNECT at −15 dB@4k decodes at offsets 1/5/10 s wherever the genie decodes. Dead if the fixed
  receiver loses more than 1 of 12 at any offset, or if any seed decodes before the fix and not
  after (paired). Controls: the CONNECTING window (0/24 lost before) stays at 0 lost; a window that
  tries no robust candidate keeps an identical span anchor on both arms.
* **F_D2.** A robust-only ladder ([16, 17, 18], 4 kHz) receives through the real
  `StreamingReceiver` without an exception, decodes a crawl frame from the whole buffer, and runs no
  coherent detect pass. Dead if any of the three fails.
* **F_D3.** Holding a robust decode until the decoded frame's audio has ended stops the early
  resolve without losing a decode. On the points where the pre-fix receiver resolved on the carrier
  before the burst end (rungs 17/18/19 at +5/+8 dB@4k), the fixed receiver stops no earlier than
  0.5 s before the burst end on every seed and decodes on every seed the pre-fix receiver decoded;
  dead if any pre-decoded seed fails on the fixed receiver, or if its median stop − burst end lies
  outside [−0.5, +1.5] s. Control: at floor + 3 dB (tracker blind) the two arms are identical seed
  for seed in stop time and outcome.
* **F_D4.** After D1 and D3, `static−15-robust` still fails on the modelled deployable, by the
  arithmetic in §4: the responder resolves its idle window at its 168.46 s ceiling whatever D1
  recovers, so the CONNECT_ACK keys at ≈170 s into a CONNECTING window that closes at ≈191 s. Dead
  if it completes ≥ 12/16 under the fixed tracker model, or if a real-receiver seed closes.
* **F_O1 / F_O2 / F_O3** (the latency options, §5). O1 restores in-session crawl latency to
  within 1.1× the ideal on the fade arms and does **not** rescue `static−15-robust` (the idle
  window has no onset prior); dead if the fade arms stay above 1.5× ideal (then the in-session
  window is not the dominant term) or if `static−15-robust` completes under O1 (then the idle
  window is not the binding term). O2 rescues `static−15-robust` (≥ 14/16) and matches the ideal
  within 1.1× everywhere; dead otherwise (then the tracker is not the binding term and the option's
  premise is wrong). O3 changes nothing against the fixed receiver, since the receiver-side
  commanded floor already prices the ceiling the root fix would price; dead if it moves a
  completion count.

## 1. D1 — the onset fix never reached a robust CONTROL window (defect fix)

**Mechanism.** `StreamingReceiver._onset_is_blind` (2026-09-27) reads the decode plan
(`AdaptiveLink.rx_pass_plan`) and treats the coherent onset as blind when a robust rung is in it.
But `AdaptiveLink.receive` tries the **robust control candidates before the plan** whenever its own
gate says so — an idle robust-capable responder waiting for the deep CONNECT, a CONNECTING
initiator routed robustly, an end armed for a fade fallback — and those windows run a coherent plan
(`(8,)` on the full ladder). So the coherent CFAR onset still anchored the span, and a rung-18
CONNECT arriving early in the idle window lost its preamble exactly as the 2026-09-27 data bursts
had: 11/12 lost at a 1 s offset, 6/12 at 5 s, 3/12 at 10 s, every lost span starting inside the
burst (`crawl_receive_fidelity_2026-09-28.md` 1c).

**Fix.** The window's rule is now the gate `receive` runs, exposed as
`AdaptiveLink.robust_rx_scan(idle, expect_control)` — one predicate, read by the receiver and by
the simulators' window model, pinned to `receive`'s own terms by
`test_robust_rx_scan_is_receives_own_gate`. A window that will try a crawl candidate cannot trust
the coherent onset; it takes the same whole-buffer (in session) or carrier-edge (idle, latched)
fallback a crawl DATA window takes. No wire, ladder or turn-timing change; `control_onset_blind=False`
restores the previous receiver for the A/B.

**Before / after** (`control-ab`, rung-18 robust CONNECT at −15 dB@4k into the responder's
168.46 s idle window; 12 paired seeds per offset):

| window | SNR@4k | offset | main decoded | fixed decoded | main:fixed discordant | genie | span anchor main / fixed | lost spans began inside the burst (main) |
|---|---|---|---|---|---|---|---|---|
| CONNECTING (control) | −15 | turnaround | 12/12 | 12/12 | 0:0 | 12 | whole / whole | — |
| idle | −15 | 1 s | **1/12** | **12/12** | 0:11 | 12 | cfar / whole | 11/11, 0.56–23.4 s |
| idle | −15 | 5 s | **6/12** | **12/12** | 0:6 | 12 | cfar / whole | 6/6, 2.8–16.8 s |
| idle | −15 | 10 s | **9/12** | **12/12** | 0:3 | 12 | cfar / whole | 3/3, 0.3–10.5 s |
| idle | +5 | 1 s | 9/12 | **12/12** | 0:3 | 12 | cfar 5, energy 7 / whole | 3/3 (edge span on the first fix: 4/12 lost) |
| idle | +5 | 10 s | 12/12 | **12/12** | 0:0 | 12 | cfar 8, energy 4 / whole | — (edge span on the first fix: 5/12 lost) |

**F_D1 did not fire at the operating point.** Every idle loss at −15 dB@4k is recovered (0 lost
of 36 against 16 on main, no seed the other way), the CONNECTING control is unchanged, and every
window stops at the same instant on both arms (the 168.46 s ceiling: the tracker is blind at
−15 dB, so D1 changes what is decoded, not when).

**The +5 dB probe found the second half of the defect.** Above the tracker's threshold the idle
window anchors its span at the latched carrier edge minus the 1.4 s lead sized for a coherent
CONNECT (b-wide, owner gate 2026-09-17). The tracker latches on a *crawl* carrier under fading
anywhere in the burst — on these seeds **−0.9 to +82.4 s** after the CONNECT's start (5.0, 9.1,
35.3 and 82.4 s late on the lost ones) — so the edge span cut the preamble and the first version of
this fix lost 4/12 and 5/12 there, where main, anchoring on a CFAR crossing or the energy bound,
lost 3 and 0. No lead can be sized for a latch that late. A robust-scan window therefore hands
`receive` the whole buffer even with a latched edge, and keeps b-wide's slot count from the edge
for the coherent pass (which places its slots at its own acquisition, not at the buffer's start),
so what b-wide bought at Pi class is not given back. Coherent-only idle windows keep the
carrier-edge span byte for byte (`test_a_latched_edge_does_not_cut_a_robust_scan_window_but_still_sizes_its_slots`).
Re-measured on the corrected fix (`control-ab --hi-only`, 12 paired seeds): **12/12 and 12/12** against main's 9/12 and 12/12, 0 discordant the other way, the tracker seeing the carrier on 11/12 seeds at each offset. Note also main's `stop − burst end` at +5 dB:
**−45…−75 s** — the D3 early resolve in the idle window (a CONNECT_ACK keyed into the peer's
CONNECT), held to +0.34 s on the fixed receiver.

Cost: in the robust-capable configuration only (`--robust-establish --allow-cross-fs`), a
coherent CONNECT that arrives late in the idle window is acquired over the whole captured buffer
rather than from the edge; the slot count, which is what the decode's cost follows, is unchanged.

## 2. D2 — a robust-only ladder crashed the receiver (defect fix, instrument path)

**Mechanism.** `[16, 17, 18]` at 4 kHz passes the constructor's capture-rate check (anchor and
capture both 4 kHz) and its anchor's `ota` is a `SplitBaudLink`, which has no coherent `_detect`,
so the first poll raised `AttributeError` out of `_ota()._detect` (4/4 seeds through the real
receiver in the 2026-09-28 note). **Reachability, checked rather than assumed:** the station
cannot build that ladder. `build()` has no rung selector (`--allow-cross-fs` only widens the
anchor-rate filter to `session_rungs()`, which is coherent-first, and `--pinned` pins the *rate
loop*, not a rung), so the anchor is rung 8 in every station configuration. The path is reached by
`wallclock_sim.build_stations(rungs=[16,17,18])` — the robust-only wallclock scenario and the
`crawl_fidelity_e2e.py` harness — i.e. by instruments.

**Fix.** The receiver's own contract is that the split-baud family carries its own acquisition.
With no coherent detector it now runs energy-only with the onset blind (whole-buffer decode, burst
end from the tracker and the ceiling), which is what a crawl window does on the mixed ladder. Pinned
by `test_a_robust_only_ladder_receives_without_a_coherent_detector` (decodes a rung-16 frame, zero
detect passes). It also lets the robust-only scenario run through the *real* receiver for the first
time (§4).

## 3. D3 — the station replied into the peer's still-running burst (defect fix)

**Mechanism, exactly.** The receiver's burst-end authority is a decoded `end_of_turn`; a carrier
drop is a hint that a speculative decode is worth attempting, and "if that speculative decode carries
the handoff the burst is genuinely over" (`_poll_for_burst_end`'s docstring). That inference is
false for the crawl family: measured on AWGN at +8 and +15 dB@4k, **rung 18 decodes bit-exact from
50 % of its 45.8 s frame and rung 19 from 70 %** of its 25.6 s (6/6 at every fraction from there
up; 0/6 below). Under fading the energy tracker declares a drop inside a deep dip, the speculative
decode has enough of the frame, finds `end_of_turn`, and the window resolves with the peer still
keying — a median 29.1 s early on rung 18 at +8 dB@4k, 14.6 s on rung 17, 7.4 s on rung 19. The
station then keys its reply over the peer's transmission; on a half-duplex link both bursts are
lost. It is not the tracker's energy-down edge (that only triggered the decode) and not a wrong
decode (every early resolve was bit-exact): it is a correct decode read as evidence about the
*audio*, which for a heavily redundant frame it is not.

**Against existing intent.** The turn protocol never keys while the peer holds the turn
(`TurnSession._recovery_listen`: "both stations must never seize at the same moment: a half-duplex
radio cannot hear a collision"), and the receiver's own rule is that it "never cuts a burst short
because a timer expired" and "a fade cannot truncate a burst". Replying into the burst does both.

**Fix, minimal.** After a robust decode the frame's end is known exactly: one frame per key-down,
the link that decoded it (`AdaptiveLink.last_decode_link` — a control-sized link's frame is not the
rung's DATA frame) has its preamble and payload sample counts, and its acquisition put the preamble
start at `last_reply_at_s` seconds into the decoded span (the robust DATA path had dropped that
instrument because `SplitBaudRxInfo` says `timing`, not `frame_start`; fixed in `_decode_at`). The
resolution is **held** — no further detect or decode — until that end plus the existing 0.25 s tail
guard, then released (`_decoded_burst_end_elapsed`, both resolution paths). Coherent bursts are
untouched: their frame count is not known pre-decode and their handoff rides the last frame, which
cannot decode before its own audio is in. This is the prior art's arithmetic rather than a new
mechanism: ARDOP, VARA, PACTOR and Mercury all know a frame's length from its type and reply after
start + length; none listens for silence to find a burst's end (`prior_art_arq.md` "Nobody guesses
at turnaround timing"). `hold_to_burst_end=False` restores the previous receiver for the A/B.

**Before / after** (`grid-ab`, in-session DATA burst at the turnaround, 16 paired seeds per point;
`main` = the receiver before this change):

| rung | SNR@4k | main: carrier-resolved | main: stop − burst end, carrier seeds (median / min) | fixed: same seeds | main early (< −0.5 s) | fixed early | held | decoded main / fixed | main:fixed discordant |
|---|---|---|---|---|---|---|---|---|---|
| 18 | +8 | 16/16 | **−29.11 / −32.16 s** | +0.30 / +0.25…+0.35 s | 15 | **0** | 16 | 16 / 16 | 0:0 |
| 17 | +5 | 8/16 | **−12.98 / −16.23 s** | +0.30 / +0.25…+0.34 s | 6 | **0** | 8 | 16 / 16 | 0:0 |
| 19 | +8 | 15/16 | **−7.42 / −9.74 s** | +0.28 / +0.26…+0.34 s | 15 | **0** | 15 | 16 / 16 | 0:0 |
| 16 | +8 | 14/16 | **−2.96 / −4.13 s** | +0.31 / +0.25…+0.35 s | 13 | **0** | 14 | 16 / 16 | 0:0 |
| 18 | −17 (floor + 3, blind) | 0/16 | ceiling, +36.36 s | identical, 16/16 seeds | 0 | 0 | 0 | 16 / 16 | 0:0 |
| 19 | −8 (floor + 3, blind) | 0/16 | ceiling, +21.19 s | identical, 16/16 seeds | 0 | 0 | 0 | 16 / 16 | 0:0 |

**F_D3 did not fire.** Every carrier-resolved window that replied into the burst on the pre-fix
receiver (49 of the 53 carrier seeds across the four points; the remaining four resolved within
0.5 s of the end) now stops **+0.25…+0.35 s after the burst's last sample** — the 0.25 s tail
guard plus one poll — with 0 discordant decodes on 96 paired seeds and the two blind points
byte-identical seed for seed. The cost is the hold itself: the reply keys a median 0.30 s after
the peer drops PTT instead of up to 32 s before it. The window model's carrier-resolved offset is
this measured +0.30 s (`POST_HOLD_OFFSET_S`); the pre-fix negative offsets stay in the
`tracker-pre` variant.

## 4. D4 — robust establishment at depth, re-measured

**F_D4 fired, half-way, and the half that fired is the informative one.** Its prediction was
that after D1 and D3 the deep CONNECT_ACK still lands outside the initiator's CONNECTING window,
so establishment fails. On the modelled receiver it does (`static−15-robust`: **0/16**, §6). On
the *real* receiver it does not: the full-ladder session at −15 dB@4k (`crawl_fidelity_e2e.py
--ladder full --arms real`, seed 0, AWGN, `passband-sim`) now **establishes** — and then stalls.

| t (s) | station | rung | frame | what happened |
|---|---|---|---|---|
| 0.1, 106.6, 213.3 | initiator | 8 | CONNECT | three coherent CONNECTs, unheard at −15 dB; the third retry latches robust establishment |
| 320.0–414.8 | initiator | 18 | CONNECT | the responder's blind idle window (168.46 s ceiling) closes ≈ 357 s with **≈ 39 %** of the CONNECT captured, and the partial decode *succeeds* |
| 423.2–518.0 | responder | 18 | CONNECT_ACK | **D3 held that decode to the CONNECT's end** (+0.25 s) and the ACK keys **8.46 s after** the CONNECT ended, decode cost included. This morning's receiver (same seed, same channel) keyed it at 364.8 s, 39 s *into* the CONNECT |
| ≈ 511 | initiator | — | — | its CONNECTING window (1.0 × 96.26 s from its PTT drop) closes with the ACK 7 s from its end: inside rung 18's tolerance, decoded, **session established** |
| 523.1, 626.6 | initiator | **8** | DATA | the first data bursts fly the coherent anchor at −15 dB@4k, where rung 8's FER is 1.000 |
| 695–6170 | both | 17 / 18 | KEEPALIVE, DATA, control | 142 key-downs, **47 of 60 B** delivered, not complete at the 6170 s horizon |

The robust-only ladder (`[16,17,18]`, 4 kHz, −17 dB, 2 seeds, identical to 0.1 s) is the
counter-example that shows what the hold needs: there the CONNECT starts at the window's *open*,
the whole frame is inside the ceiling, the decode happens at the ceiling 74 s after the frame
ended, and nothing is on the air to hold to — the ACK keys at 169.5 s into a CONNECTING window
that closed at 191 s with 22 s of it, the initiator re-keys into the ACK (−72 s), and the two ends
key over each other for 12 key-downs and 0 bytes. The seize asymmetry (1.0× / 1.75×,
`TurnSession._recovery_listen`) guarantees the two ends never *start* keying together; it does not
place a reply keyed at one end's ceiling inside the other end's window. What decides between the
two outcomes is only where the CONNECT falls in the responder's idle window: straddling the
ceiling, the hold answers it on time; wholly inside, the ceiling answers 74 s late.

**Why the model says 0/16 and the receiver establishes.** Two model terms. (a) The model had
no ceiling-path hold; it now has one (`_tracker_close_time`: a blind window whose ceiling falls
inside a decodable crawl burst resolves at the burst's end + 0.30 s, `held` in the counts). (b) Its
tail tolerance for rung 18 (8.5 s) was rung 17's fading fraction, never measured. Measured now on
the rung-18 CONNECT geometry (232 bits, 94.8 s), AWGN, 8 seeds per point: it decodes bit-exact
**from 30 % of the frame at −15 dB@4k** (8/8; 3/8 at 25 %), from 40–50 % at −17 and from 60 % at
−20 — a tolerance of ≈ 66 s at the scenario's SNR, not 8.5. With that one constant set to the
measured value the model reproduces the real receiver on 8/8 seeds: establishes (`held` windows
2–26 per session, rungs 8/17/18 used), delivers **6–32 of 60 B**, never completes, 62–107
key-downs (`sim`; the scratch is not a shipped constant — a fading measurement of the same
geometry is what the model's other tolerances rest on, and it has not been made).

**So D4 after D1–D3 is two things.** Establishment at depth *works* on the deployable — by D3's
hold, and only when the CONNECT straddles the responder's blind ceiling, which is a matter of
where in a 168 s window a 95 s frame lands. And delivery after establishment does not complete:
the first DATA bursts ride the coherent anchor at −15 dB (the anchor pin, C1's open gate), the
robust control exchanges that follow are each 27–95 s long against ceilings priced the same way,
and the session runs out the horizon at 47/60 B. That is the turn protocol's and the rate
controller's, not the receiver's; it is outside this note. What the receive path still owns is
the latency in §5, and the only option there that reaches an idle window is O2: under its model
`static−15-robust` completes 16/16 at ×1.02 of the ideal, the ACK starting at the CONNECT's end
and finishing 0.6 s inside the initiator's window — a fit tight enough that the CONNECTING
window's own price (1.0 × one deep frame + 1.5 s, no allowance for the responder's decode time)
deserves a look alongside the detector.

## 5. The latency design (owner gate; nothing implemented)

With D1–D3 fixed, what remains is not a defect: a blind-tracker crawl window resolves only at its
ceiling. In session that ceiling is the responder's recovery listen, 1.75 × (one commanded frame +
turnaround + guard), so every crawl turn replies 12–36 s late (`crawl_window_ceiling_2026-09-27.md`)
and crawl sessions run 1.8–3.3× slower than the ideal scheduler prices them. Idle, it is 168.46 s
for a robust-capable responder, which is what §4 shows blocks establishment at depth.

**Prior art (`prior_art_arq.md` "Nobody guesses at turnaround timing").** No incumbent finds a
burst's end by listening for the carrier to drop. PACTOR's cycle is synchronous; ARDOP decodes the
frame type from the leader and knows the frame's length from it, replying after start + length
plus a measured leader; VARA's data frame is a fixed 5225 ms; Mercury's `ack_timeout` is
`frame_duration + channel_guard + ACK_return_time`, arithmetic on a known frame length. Every one
of them therefore needs the burst's *start*, and every one gets it from its own waveform's
acquisition — none from broadband energy, which has no processing gain (A8: an energy detector
reaches ≈ −1 dB@4k on rung 8 and 0/10 at the crawl floors). Fractor's crawl family already carries
that acquisition: the split-baud preamble detects at 1.000 three dB below each payload floor (T7,
`prior_art_phy.md` §11), and P11 bracketed the short preamble's own limit at −13…−15 dB@4k.

**The options, as the window model states them** (`arq/rx_window_model.py`; each is the model's
claim of what the option would do, nothing is built):

* **O1 — scheduled speculative decode.** In session, decode at `reply_at` + one `rx_rung` frame
  + tail guard whether or not the tracker saw anything, and resolve on `end_of_turn`; a frame
  longer than expected decodes from the part in hand and is then held by D3. Baseline: the v4
  announced-count stop, which already does this for coherent bursts. The model resolves any
  crawl burst starting inside the onset prior (`reply_at ± 1.0 s`, + 0.3 s PTT jitter) at its end
  + 0.35 s. Idle windows are untouched: there is no `reply_at`. Cost: one extra decode per crawl
  window; a peer keying later than the prior falls through to today's ceiling.
* **O2 — a crawl-family burst detector.** Run the split-baud preamble correlator as a leader
  detector beside the coherent Schmidl-Cox, feeding the tracker (carrier up) and the onset (span
  start), idle windows included; burst end is then start + the decoded frame's length (D3's
  arithmetic). The model sees every crawl burst at or above its rung's floor − 6 dB and resolves
  at its end + 0.35 s. Cost: a second per-poll correlator on a Pi (the L192 preamble is 8 s at
  24 baud, so a sub-window at least that long, at 4 kHz), calibration against a noise control at
  a fixed false-acquire rate (T7's rule: the argmax always returns something), and one more
  thing that can latch on a foreign signal.
* **O3 — re-price the action at its root.** Fix `absorb_window`'s ordering / the transmit-time
  recording of the command in `arq/turn.py` so `listen_s` is priced for the commanded rung when
  `advance` freezes it. This changes the *ceiling*, not the *resolution*: the receiver-side
  commanded floor already prices exactly that ceiling, so against the fixed receiver it moves
  nothing on latency (the responder's 1.75× recovery multiplier stays), and its value is the
  legacy `--legacy-rx` path and one fewer receiver-side patch. Not a latency option.
* **O4 — leave it.** Accept 0.75 of a frame of reply latency per crawl turn, and establishment at
  depth as measured in §4.

**Priced** (protosim, `shipped` configuration, 16 seeds, paired by seed; `sim`, the model's
constants `passband-sim`):

| scenario | ideal | tracker-pre (main this morning) | **tracker (fixed)** | tracker-o1 | tracker-o2 |
|---|---|---|---|---|---|
| static+12 / +4 / +12-loss0.2 / drift | 16/16, ×1.00 | 16/16, ×1.00 | 16/16, ×1.00 | 16/16, ×1.00 | 16/16, ×1.00 |
| fade+6-to−6@10s | 16/16 (16 during), 292 s | 16/16, ×1.82, 536 s | 16/16, ×1.82, 532 s | 16/16, ×1.82, 547 s | 16/16, **×1.08**, 301 s |
| fade+6-to-0@8s | 16/16, 209 s | 16/16, ×2.54, 412 s | 16/16, ×2.54, 412 s | 16/16, ×1.58, 319 s | 16/16, **×1.43**, 225 s |
| h6-static0 | 16/16, 215 s | 16/16, ×3.30, 524 s | 16/16, ×3.30, 524 s | 16/16, **×1.00**, 234 s | 16/16, **×1.00**, 226 s |
| **static−15-robust** | 16/16, 3121 s | **0/16** | **0/16** | **0/16** | **16/16, ×1.02**, 3188 s |
| fade+6-to−13@10s | 16/16 (16 during) | 15/16 (6), ×2.19 | 15/16 (6), ×1.83 | 16/16 (6), ×1.96 | 16/16 (7), ×1.79 |
| fade+6-to−18@10s | 16/16 | 12/16, ×0.87 | 13/16, ×0.85 | 13/16, ×0.85 | **16/16**, ×0.84 |
| vanish@10s (end time) | 0/16, 993 s | 0/16, 981 s | 0/16, 981 s | 0/16, 981 s | 0/16, 981 s |
| fade−13, vanish@300s | 10/16 | 4/16 | 4/16 | 4/16 | 3/16 |

`×` = median `t_delivered` over the ideal, both-complete seeds; "s" = mean session length. 0
invariant violations in any cell (V_safety silent, 960 runs). Window counts per model are in
`results/crawl_receive_defects_verdicts_shipped.json` (`rx_window`).

**What the pricing says, against the falsifiers.**

* **F_O1 fired where it was written to.** O1 takes `h6-static0` from ×3.30 to **×1.00** — on a
  lock-step exchange at 0 dB every crawl burst starts inside the onset prior and the scheduled
  decode lands on it (116 of 200 windows) — and `fade+6-to-0` from ×2.54 to ×1.58. On the deeper
  fade arms it buys nothing (×1.82 → ×1.82 on −6 dB; 21 of 297 windows scheduled) because during a
  fade the exchange is *not* in lock-step: the peer keys at its own recovery ceiling, outside the
  prior, and the window still runs to its ceiling. And it cannot touch establishment (0/16 on
  `static−15-robust`: an idle window has no `reply_at`). So the in-session prior is the dominant
  term only where the link is already healthy.
* **F_O2 did not fire on what it was written for, and fired on the margin.** O2 rescues
  `static−15-robust` **16/16 at ×1.02** of the ideal, `fade−18` 13/16 → 16/16, and prices the
  lock-step arms at ×1.00–×1.08. It is not within 1.1× on the fade arms (×1.43 on −0 dB, ×1.79 on
  −13 dB), and the model's own counts say why: on `fade−13` no window is missed for want of
  detection (`carrier=0`, `detected=141`), but 43 windows close *late* — a detected burst whose
  decode fails holds the window one `gone_s` (a frame of `rx_rung`) past its end, the receiver's
  patience after a failed speculative decode — and 257 of 441 still hit the ceiling because the
  peer, in recovery itself, keyed nothing inside them. The first is a separate, unpriced item (with
  a detector supplying the start, a *failed* burst's end is also start + the acquired candidate's
  length, so the patience could become arithmetic too — a hypothesis, not a measurement); the
  second is the protocol's, and the ideal model carries it as well.
* **F_O3 stands by construction**: the fixed receiver's commanded floor already prices the ceiling
  O3 would price, so O3 is a cleanliness refactor of `arq/turn.py`, not a latency option; nothing was
  run for it.
* The `vanish` arms move for no option: they measure termination, not reception.

**Recommendation: O2**, the crawl-family burst detector, and O1 is not a substitute for it. O2 is
the only option that reaches the idle window — which §4 shows is what blocks robust establishment
— and it is the incumbents' shape (a burst's start from the waveform's own acquisition, its end
from the frame's known length), using an acquisition the family already carries and T7 has already
characterised against a noise control. It was measured against the falsifier that it must rescue
`static−15-robust` and match the ideal on lock-step arms, and it did; what it does not close is the
failed-burst patience, which is the next item to price. O1 is cheaper (no detector, one decode per
window) and is worth exactly the healthy-link case; if the owner wants the smaller change first,
its measured value is ×3.30 → ×1.00 on `h6-static0` and nothing at depth. Cost side of O2, stated
in the option above: a second correlator per poll on a Pi, a calibrated threshold, and a new way to
latch on a foreign signal. Owner gate: it changes when the station keys, on every crawl turn.
Nothing here is implemented.

## 6. The verdict table, re-run on the fixed receiver

`scripts/run_crawl_fidelity_verdicts.py --models ideal,tracker-pre,tracker` (16 seeds, paired by
seed; `shipped` = main: S2 at N=3 / extra=4 and the 900 s hold; `s2_off` / `hold_off` the two
verdicts' controls; `sim`, model constants `passband-sim`). `tracker-pre` reproduces the table
published in `crawl_receive_fidelity_2026-09-28.md` §4 cell for cell; `tracker` is the receiver
after this note's fixes. 0 invariant violations in 1728 runs (V_safety silent). The `tracker` column was measured before the model gained the ceiling-path hold of §4 and re-run after it (`results/crawl_receive_defects_verdicts_shipped_hold.json`): every completion count is identical and two session times move by a few seconds (`fade+6-to-0` 412 → 405 s, `h6-static0` 524 → 519 s), so the table below is the pre-hold run and stands.

| scenario | ideal | tracker-pre | **tracker (fixed)** | what the fixes moved |
|---|---|---|---|---|
| static+12 / +4 / +12-loss0.2 / drift | 16/16 | 16/16 | 16/16 | nothing (crawl rungs barely fly) |
| fade+6-to−6@10s | 16/16, 292 s | 16/16, 536 s, ×1.82 | 16/16, 532 s, ×1.82 | nothing measurable |
| static−15-robust | 16/16 | 0/16 | **0/16** | nothing — §4: the idle ceiling, not D1, is what blocks it |
| fade+6-to-0@8s | 16/16, 209 s | 16/16, 412 s, ×2.54 | 16/16, 412 s, ×2.54 | nothing |
| h6-static0 | 16/16, 215 s | 16/16, 524 s, ×3.30 | 16/16, 524 s, ×3.30 | nothing |
| fade+6-to−13@10s | 16/16 (16 during) | 15/16 (6), 1122 s, ×2.19 | 15/16 (6), 933 s, ×1.83 | D3: the replies that were keyed into the peer's burst now land after it; −17 % session time |
| fade+6-to−18@10s | 16/16 | 12/16, 1350 s | 13/16, 1104 s | D3, +1 completion (3:0 to ideal, p = 0.25), −18 % session time |
| vanish@10s | 0/16, 993 s | 0/16, 981 s | 0/16, 981 s | nothing |
| fade−13, vanish@300s | 10/16 | 4/16 | 4/16 | nothing |

**Verdict signs, `shipped` against each control, per model** (completions; tie → median
`t_delivered`):

| verdict | scenario | ideal | tracker-pre | tracker (fixed) | moved by the fixes? |
|---|---|---|---|---|---|
| S2 on vs off | fade+6-to−6 / −13 / −18 | 16v0 / 16v0 / 16v0 | 16v0 / 15v0 / 12v0 | 16v0 / 15v0 / 13v0 | no |
| S2 on vs off | fade+6-to-0 | 16v14 | 16v10 | 16v10 | no |
| S2 on vs off | h6-static0 | 16v16, S2 slower (+12 s) | **16v8** | **16v8** | no — the morning's flip in S2's favour stands |
| S2 on vs off | static−15-robust | 16v14 | 0v0 | 0v0 | no — moot on both |
| hold on vs off | fade−13 | 16v14 | 15v13 | 15v13 | no |
| hold on vs off | **fade−18** | 16v0 | 12v13 | **13v16** | no flip; the hold reads 3 worse rather than 1 (McNemar 3:0, p = 0.25) |
| hold on vs off | vanish@10s (end time) | 993 s v 520 s | 981 v 2035 | 981 v 2035 | no |

**What changes, and what does not.** Not one verdict sign moves between the receiver of this
morning and the fixed one: every re-opening the 2026-09-28 note listed stands, on the same
numbers. The fixes show up where they should — D3's held replies take 17–18 % off the deep fade
arms' session time and one more `fade−18` completion — and nowhere else, because the scenarios
that expose D1 (an idle robust CONNECT arriving early) and D3 (a crawl carrier the tracker can
see, ≥ +2 dB@4k) are rare in this matrix: `static−15-robust`'s CONNECT lands in a blind window
(D1's loss was measured at 1–10 s offsets, and the sim's CONNECT starts at the window's open), and
the fade arms spend their crawl time below the tracker's threshold. The re-opened items are
therefore not receiver defects; they are the ceiling latency of §5, and `static−15-robust` is the
idle window of §4.

## Tests

Single-process, BLAS pinned, gated on the exit code, on this branch:

* `arq/tests` minus `test_par_bench.py`: **1033 passed, 1 skipped, 7 xfailed, exit 0** (32:26).
  Collected minutes before the model's ceiling-path hold was committed (`bac2851`); the sim,
  protosim, window-model and crawl test files were re-run on the final tree afterwards
  (`test_wallclock_sim.py`, `test_protosim.py`, `test_rx_window_model.py`, `test_crawl_receive_defects.py`, `test_crawl_window_receive.py`: **186 passed, 1 xfailed, exit 0**, 18:58).
* `radio/tests` + `scripts/tests/test_reachability.py`: **588 passed, 1 skipped, 7 xfailed,
  exit 0**. No reachability row changes: every fix lives in `StreamingReceiver` (`required`),
  the link's new attributes are instruments on an already-reached path, and the model is an
  instrument module nothing on the station's closure imports.
* Station tests (`scripts/tests/test_station_streaming_rx.py`, `test_run_station_sim_mirror.py`,
  `test_archive_stations.py`, `test_sounding_station_id.py`): **38 passed, exit 0**.
* New: `arq/tests/test_crawl_receive_defects.py` (8 tests: the predicate pinned to `receive`'s
  gate, the idle robust CONNECT with a false in-burst onset, the latched-edge span rule, the
  robust-only ladder, the robust DATA timing instrument, the burst-end arithmetic, and the
  partial-frame hold end to end) and three in `test_rx_window_model.py` (the `pre`/fixed offsets,
  D1's window kind, the ceiling-path hold, the O1/O2 terms).
* Not run: `test_par_bench.py` (excluded per the brief), the modem/fec/channel_sim suites
  (untouched).

Reproduce:

    python scripts/run_crawl_receive_fidelity.py control-ab --jobs 2            # D1, -15 dB + the +5 dB probe
    python scripts/run_crawl_receive_fidelity.py control-ab --hi-only --jobs 2  # the corrected +5 dB probe
    python scripts/run_crawl_receive_fidelity.py grid-ab --jobs 1               # D3
    python scripts/run_crawl_fidelity_e2e.py --ladder full --snr -15 --seeds 0 --arms real --jobs 1
    python scripts/run_crawl_fidelity_e2e.py --ladder robust-only --snr -17 --seeds 3,1 --arms real --jobs 1
    python scripts/run_crawl_fidelity_verdicts.py --seeds 16 --jobs 2 --configs shipped \
        --models ideal,tracker-pre,tracker,tracker-o1,tracker-o2
    python scripts/run_crawl_fidelity_verdicts.py --seeds 16 --jobs 2 --configs s2_off,hold_off \
        --models ideal,tracker-pre,tracker

## Limits

* Receiver measurements: `ccir_moderate` + 8 Hz, one channel; the D1 A/B at −15 and +5 dB@4k, the
  D3 A/B at four seen points and two blind controls, 12–16 seeds per point. The real-receiver
  session checks ran on AWGN.
* D3's hold trusts the decoded frame's geometry and the acquisition's preamble start. A false
  robust decode (a CRC-16 collision on a partial frame; the robust family has no other guard,
  `prd_short_payload_frame.md`) would hold a window for the length of a frame that is not
  there — bounded by the arena (`max_span_s`), never a hang, but unmeasured.
* D3 is scoped to the robust family. A coherent burst can in principle decode its `end_of_turn`
  from a truncated last frame too; nothing here measures whether it does, and the coherent
  path is byte-identical to before.
* The `+0.30 s` post-hold offset was measured on full data frames at 48 kHz capture; the model
  applies it to control frames and to 4 kHz captures without a separate measurement.
* O1 and O2 are the model's statements of what each option would do, calibrated against nothing:
  O2's reach is T7's P(acquire) with a 6 dB margin below the floor and no false-acquire term; O1's
  prior is the receiver's own `DEFAULT_ONSET_GUARD_S` plus the harnesses' 0.3 s PTT jitter. Both
  are priced on the `shipped` configuration only.
* The verdict re-run is 16 seeds; the `fade−18` hold verdict (13v16, 3:0) is not significant.
* D2's fix is validated on the instrument path only (the station cannot build the ladder); the
  robust-only real-receiver sessions do not complete, for the §4 reason, not a receiver one.
