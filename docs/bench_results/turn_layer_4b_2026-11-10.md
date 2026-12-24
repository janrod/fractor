# Turn layer: rung 5, the per-block CFO (2g), and step 4b's first rules (2026-11-10)

Dated record; not edited after the fact. Evidence classes `sim` (protosim, the session fuzzer, unit tests) and
`passband-sim` (F1); stack-sim in its own section. Every falsifier is the PRD's as written
([PRD §6](../reference/prd_turn_layer_2026-11-09.md)); "v7" is `55ac702`, the shipped default; "the layer" is
`FRACTOR_TURN_LAYER=1` on this tree. Rows: `results/turn_layer_4b_2026-11-10/`.

## Rung 5 (a defect against the step-0 record)

Under the switch rung 5 flew a 5-block train of its 96-bit block (55.2 s key-down), which no F1 had checked: the step-0
record keeps it on today's frame, but `KEPT_FRAME_RUNGS` listed only rungs 6 and 14. Fixed in `1683845`; the test now
pins every robust rung's block count in both profiles.

## 2g: per-block residual CFO on a train's later blocks

Mechanism, from the F1 instrument's arms: a CFO ramp of ±1 Hz/min reaches ~0.15 Hz at a train's first block and ~0.9 Hz
at rung 7's third. The non-coherent first pass cannot see sub-Hz offsets (its FER was equal on every block); the
decision-directed retry fits the channel over a 0.3 s box, and 0.9 Hz turns 1.7 rad across it. That is six of F1's eight
fired cells and the record's "DD rescue weaker on later blocks". Built: each train block after the first estimates its
residual CFO from the fitted channel's phase advance one window apart, summed over the tone comb (unambiguous to
±1.7 Hz), and de-rotates before the coherent passes; below 0.05 Hz nothing changes. Lone frames and block 1 are as
shipped. Closed-form test: offsets of 0, 0.3, −0.9 and 1.4 Hz recovered within 0.03 Hz.

F1 rerun as written (rungs 7 / 8 / 9, 28 cells each, 1024 paired seeds, 172 032 trials on three machines, rows
`results/turn_layer_4b_2026-11-10/f1_2g/`): **one cell fires of 84.** Rung 7 holds on all 28 (it fired on five), rung 8
on all 28, rung 9 on 27. Rung 9's one is `good` a dB below the floor at +50 ppm, last block 0.170 against the first's
0.140 (p 0.033), the same numbers as the first F1: a clock arm the CFO change does not touch; its two ramp cells, which
fired, hold. Rung 7 holds near the bar on `moderate` a dB below the floor (last worse than first by 0.021-0.026 at
p 0.006-0.014; the bar is a 0.03 gap). By the PRD's rule rung 7 now keys trains (three blocks at 60 s, one under a
host) and rung 9 keeps one block (`TRAIN_N_LIMIT = {9: 1}`).

## Rule 3: the control-shape window, and the announce rule

Built: a peer whose post-CONNECT frames say it has no data (no DATA ever, more-queued clear on its last flagged frame;
CONNECT / CONNECT_ACK and reconstructed detected ACKs carry no evidence) is answered by a control shape, so its window is
that shape plus T and G, not a full train on the commanded rung (the 121–237 s windows stack-sim logged). The sending
half: a station that told its peer it has nothing queued announces its first data with a more-queued KEEPALIVE a turn
ahead. Unit tests for both halves and the evidence rule.

## Rule 4: Y with the responder's probe fires F11

Built behind `FRACTOR_TURN_LAYER_ROLE`: H-overlap's Y (a confirmed responder never keys on its own silence), plus the
PRD's probe (a responder that detected the initiator's key-down three windows running without decoding it keys one robust
KEEPALIVE at t0 + S_max + T) and the initiator's window held to t0 + 60 s + T + G + R for a silent responder. Protosim,
16 seeds, `--ack-model detected`, against v7:

| cell | v7 | layer, Y off | Y on | Y + probe |
|---|---|---|---|---|
| fade +6 → −13 dB | 205.9 | 207.1 | 186.0 | 180.9 (0.88×) |
| fade +6 → −18 dB | 177.2 | 199.6 | 162.4 | 180.9 |
| −18 dB, 300 s blackout | 387.9 | 407.7 | 396.3 | 403.1 |
| −18 dB, 1200 s blackout | 3/16 | 5/16 | 0/16 | 0/16 |

**F11 fires.** At −13 dB the initiator's rung-8 trains are ~7 dB below the responder's detection threshold, so no probe
fires; descent is the initiator's own fallback walk, one rung per three silent windows, each now 60–110 s. Seed 2: the
first byte after the fade at 74 s (v7), 184 s (Y off), 615 s (Y on), 802 s (Y + probe). The code stays behind its
switch, default off.

Re-tested after slow start and the rule-3 bound fix (below), on the shallower fades as well, and split into its
parts: Y alone (no probe, no initiator hold), Y with the probe but no hold, and the rule as built.

| cell | v7 | the layer | Y alone | Y + probe | rule 4 as built |
|---|---|---|---|---|---|
| fade +6 → −6 dB | 240.3 | 239.5 | 99.3, 7/16 | 100.2, 7/16 | 147.0, 11/16 |
| fade +6 → 0 dB | 282.3 | 299.3 | 202.7, 14/16 | 202.3, 14/16 | 99.2 |
| fade +6 → −13 dB | 205.9 | 214.3 | 194.0 | 197.8 | 180.8 |
| −18 dB, 300 s blackout | 387.9 | 385.8 | 287.9 | 287.7 | 250.4 |
| −18 dB, 1200 s blackout | 3/16 | 3/16 | — | — | 0/16 |
| vanish | 15/16 | 15/16 | 0/16 | 0/16 | 0/16 |

F11 fires in every variant, and Y alone carries the loss: the probe and the hold move it little. In a fade the
responder's own recovery key-down is what carries its report and moves the fallback, and Y removes it. The probe
needs a detection, and below the detection threshold there is none. By the PRD's rule this path stops here.

## The switch off is v7

This tree with `FRACTOR_TURN_LAYER` unset, F8's 13 cells and the vanish cell, 16 seeds: all 14 rows identical to v7's
(goodput, completions, retransmissions, key-downs; rows `off/`).

## The descent with trains, and slow start

Found (not an F8 cell): `fade+6-to--13@10s-vanish@300s` (3 kB to deliver inside a −13 dB fade before the path vanishes)
delivered 9 of 16 on the layer against v7's 15, since `435e56a`. Seed 3: v7 steps 13 → 8 → 7 on lone frames and delivers
at 83 s; the layer keys three unanswered 9-block rung-8 trains (~58 s each) before the fallback steps, and reaches
rung 7 at 282 s. Slow start built: a robust train rung the session fell to on the fade fallback keys one block until a
turn on it is answered; a rung a report commanded keeps its train.

Three earlier slow-start runs keyed on the session's `rate_idx`, which is fixed at construction (the link stamps the
keying rung on frame copies); they measured a degenerate rule and are discarded. A one-seed trace showed it; the link
now stamps the keying rung and its fallback state on the session (`_stamp_tx`). With it, seed 3 delivers at 83.3 s.

F8 (its 13 cells), the layer without slow start and with it, against v7:

| cell | v7 | layer | layer + slow start |
|---|---|---|---|
| static +12 / +4 / +12 loss 0.2 | 2110 / 1262 / 1432 | 1.03 / 1.08 / 0.995× | the same (coherent rungs never slow-start) |
| drift +10 at −6 dB/h | 1461 | 1.15× | 1.15× |
| fade → −6 / → 0 | 240 / 282 | 1.01 / 1.05× | 1.00 / 1.06× |
| static −15 robust | 2.58 | 1.12× | 1.12× |
| h6 static 0 | 272 | 1.00× | 1.00× |
| fade → −13 | 205.9 | 1.006× | **0.996×** |
| fade → −18 (and its 600 s) | 177.2 | 1.13× | **0.991×** |
| −18, 300 s blackout | 387.9 | 1.05× | **0.992×** |
| −18, 1200 s blackout | 3/16 | 5/16 | 3/16 |
| vanish (not F8) | 15/16 | 9/16 | **15/16** |

Without slow start F8 holds on every cell; with it F8 fires as written on the three deep-fade cells by 0.4–0.9% (16
seeds) and the abrupt-drop delivery is v7's.

With rung 7's trains on (after its F1) and slow start (rows `ss5/`; with the rule-3 bound fix `ss6/`, identical but
fade → 0 at 299.3): fade → −13 214.3 (1.041×), → −18 175.1 (0.988×), −18 / 300 s
385.8 (0.995×), −18 / 1200 s 3/16 (v7 3/16), → −6 0.997×, → 0 1.063×, drift 1.15×, static −15 1.12×, vanish 15/16
(v7 15/16). F8 still fires as written on the −18 cells by 0.5–1.2%; without slow start they pass and vanish fails. In a ramping fade the descent also runs on the fallback, and trains on a
fallback rung that still carries are the layer's deep-fade gain; no rule at the move tells that rung from one that does
not. An owner decision.

## Regression guards

The session fuzzer, 500 seeds a scenario, the layer and rule 4 on: only the designed `silent_loss_prefix` (`heavy_loss`
37 against 39 today, `torture` 9 against 9, `adaptive` 0 against 1); every other scenario clean.

## Stack-sim

Campaign 7, 06:32–08:16 JST, three machines as in [campaign 6](stacksim_turn_layer_4a_2026-11-09.md): the tree above
at `9a7c8ad` (rule 3, the announce rule, 2g, rung 7 trains, slow start; rule 4 off), reply probes on, against v7
and the final 4a commit (`tl5`). Span to the last key-down, seconds; collisions with their overlap. Rows:
`results/stacksim/turn_layer_4a_2026-11-09/*_4b`.

| cell | v7 | 4a | 4b |
|---|---|---|---|
| −6 dB@4k, 3 kB, seed 1 | 702 | 698 | 888, none |
| seed 2 | failed twice (1062 s with a 3.15 s collision; 1230 s) | 1194, six of 4.5–4.7 s | 833, none |
| seed 3 | 700 | 681 | 836, none |
| −2 dB@4k, 10 kB, seed 1 | 430 | 457 (`tl3`) | 450, 0.05 / 0.33 s |
| seed 2 | 568 | 381 | 508, 0.01 / 2.15 s |

At −6 dB the ceiling-race collisions are gone on all three seeds and seed 2 delivers, but seeds 1 and 3 run
0.79× / 0.84× v7. Both losses trace to rule 3's bound, not to the rule. `turn_layer_reply_max_s` took the longest
shape the control window *decodes*, and that includes the 232-bit CONNECT tiers (84.1 s), so the initiator's
control-only window was 85.8 s. Seed 1 at 444 s: B's 2.5 s rung-3 KEEPALIVE was missed, A held 85.8 s, and B's own
34.8 s ceiling re-keyed first (527 s); under v7 A re-drives some 25 s sooner. The same shape costs 63 s at 482 s on
seed 1 and 67 s at 375 s on seed 3. Seed 1 also lost 115 s in the connect: B decoded the rung-7 CONNECT 27 s after it
ended and deferred the late reply; that path is not the layer's.

The 2.15 s collision at −2 dB is A's DISCONNECT retry against B's ACK of the first, after delivery, outside the
layer's rules. Not run: seed 3 at −2 dB and +12 dB, because the medium machine left the network at 08:15 (the laptop
moved to another LAN).

Fixed after the campaign: the bound is now the reply a connected peer can key
(`AdaptiveLink.control_reply_shapes_s`): the detected ACKs, the lean frame our report routes it to, and one frame of
each control-plan rung, CONNECT geometries left out. At −6 it is 18.2 s (rung 9's own frame, a mirrored KEEPALIVE),
at −18 45.8 s (rung 6's lean frame). Unflown on stack-sim. A short bound brings the initiator's re-drive back inside
the responder's ceiling, so the race may return. That is what rule 4 exists for, and why its protosim re-test runs
on this tree.

## Where 4b stands

Built behind the switch: rung 5's fix, 2g (rung 7 trains, rung 9 one block), rule 3 with its bound fixed, the
announce rule, slow start; rule 4 behind `FRACTOR_TURN_LAYER_ROLE`, its F11 fired. Not built: rules 1, 2 and 5.
Slow start ships with the layer (owner 2026-11-10, an override of F8; DECISIONS). Owner calls: rule 4,
since Y is what fails (a redesign of the responder's recovery, or deletion); and the ceiling race, which the bound
fix may bring back with rule 4 unavailable. The next stack-sim needs the medium machine back on the laptop's network.

## Rule 5: look before a recovery key-down (afternoon)

The six ~4.5 s collisions of the 4a run were not two ceilings racing. Each is a responder recovery keyed 1.3–13.1 s
into the initiator's 18.6 s rung-9 re-drive. B's window reached its ceiling at 34.9 s and
closed 41.8 s after it opened. The ~7 s ceiling decode ran while A's re-drive started, and B keyed on audio up to
the ceiling only (`m6_s2_tl5`, B's windows before its key-downs at 260.6, 306.5 and 373.0 s).

Built behind the switch, the PRD's rule 5 as Mercury's `peer_is_transmitting`: a silent ceiling (nothing decoded,
not the stuck-carrier bound, in session) holds the window one look past its decode's end. The look is the longest
robust preamble the connected peer can open its next key-down with (`AdaptiveLink.peer_keydown_preamble_max_s`: 8.06
s at −6 and −14 dB, 16.13 s at −18 dB; the CONNECT tiers left out), plus the tail guard. A burst detected in the look
is decoded at its end; a carrier up in it is held; a look that hears nothing resolves on the decode already run, so
silence costs the look, not a second decode. The look may spend one crawl decode even if the window's budget is gone.
Unit test: a rung-7 burst keyed 2 s into a 7 s ceiling decode is decoded with the layer on, and missed without it.

Not measurable on protosim (full-window mode) or the wall-clock sim (it charges decode time after the window
returns); stack-sim is the instrument. **Falsifier, written before the run:** on stack-sim at −6 dB@4k, 3 kB, seeds
1–3, the layer with rule 3's fixed bound and rule 5 fails if:
- any both-keyed interval exceeds 0.5 s after CONNECT_ACK;
- any seed is undelivered that the same tree without rule 5 delivers;
- the median span exceeds 1.05× that arm's.

### Rule 5 on stack-sim: campaign 8 (19:07–21:20 JST)

Three machines, the laptop on another LAN (192.0.2.x). `16f2202` (rule 5) against `5091da2` (the same tree without
it), both the layer, reply probes on, the same medium seeds interleaved; then rule 5 alone at −2 and +12 dB. The first
start failed in 22 s: new checkouts lacked the git-ignored `.env`, and the antenna interlock refused to key (cells in
`failed_env/`). Rows: `results/stacksim/turn_layer_rule5_2026-11-10/`.

| cell | rule 5 | without | earlier, v7 / 4a / 4b |
|---|---|---|---|
| −6 dB, 3 kB, seed 1 | 743 s, 0.02 s overlap | 924 s, one 5.78 s collision | 702 / 698 / 888 |
| seed 2 | not delivered (1303 s), two 18.1 s collisions, 200 underruns | 953 s | failed / 1194 / 833 |
| seed 3 | 768 s, 0.27 s | 738 s, 0.17 s | 700 / 681 / 836 |
| −2 dB, 10 kB, seeds 1 / 2 / 3 | 393 / 609 / 1142 s, all ≤ 0.19 s | — | 430 / 568 / 503 (v7) |
| +12 dB, 30 kB, seed 1 | 137 s, 0.06 s | — | 112 / 113 / — |

**The falsifier fires as written** on seed 2's delivery clause. The median clause holds (768 against 924 s, 0.83×).
Both 18 s collisions fell in the connect, before any CONNECT_ACK was keyed, so the overlap clause holds as worded
but not in spirit. Mechanism, from both stations' logs:
1. Under a loaded Mac Mini (load 44, Spotlight), B decoded A's rung-7 CONNECT late, 110 s into its idle window.
   The late-reply rule withheld the CONNECT_ACK, by design, so that the repeat is answered. Seed 2 without rule 5
   did the same at 137 s.
2. Rule 5's look had stretched A's connect windows by ~15 s. A's rung-5 CONNECT therefore landed while B was between
   windows, and its rung-6 CONNECTs (84 s) came next.
3. **A defect, in v7 too:** a responder whose CONNECT_ACK is unconfirmed runs `receive`'s robust re-CONNECT pass,
   but `robust_rx_candidate_links` omitted that pass's candidates. The detector never saw the 84 s CONNECT, nothing
   held the window to its end, and B keyed recovery KEEPALIVEs into it twice. The link opened at ~600 s.
4. B's station then died at the session's end with `CaptureStalled` (its audio stand-in stalled 2 s). B had decoded
   all 20 data frames, but it had not yet written its inbox. Without the crash the session would have delivered.

Two more findings:
- **+12 dB:** the data phase is identical in all three arms. The 25 s is B's linger: rule 5 looked past four silent
  linger windows (5–10 s each), and a linger window keys nothing.
- **−2 dB seeds 2 and 3:** A flew rung-8 trains after a robust CONNECT while B commanded rung 10 (BACKLOG 2h, live).
  B missed both trains, decoded a single block 8 s late, and that reply was withheld as late. 1142 s on seed 3.

Fixed after the campaign:
- The unconfirmed responder's detector candidates (a defect fix, outside the switch).
- Its look counts the CONNECT tiers.
- No look in a linger or done window.
- **2h, traced from campaign 8's logs and fixed** (outside the switch, v7 too): the S2 mirror read the robust
  CONNECT_ACK's `rate_idx` (the CONNECT tier's rung 7) as a peer that had descended. With the release-within-robust
  rule, that put the initiator on rung 8 while the responder, from the same −1.7 dB report, commanded rung 10. An
  establishment frame no longer feeds the mirror. A unit test reproduces it through `absorb_window` (rung 8 before,
  10 after). Unflown on stack-sim.
  On protosim (static −8 dB, 3 kB, `robust_control`, seeds 1–12, `sim`) the lock walk to rung 5 now happens on 1
  seed against 4. With the default release, mean goodput goes from 65.7 to 66.8 bps; per seed it is mixed (seed 4
  +31%, seed 8 −13%). The mirror-release guard is re-pinned to seed 12, which still reproduces the lock.

## Overnight 2026-11-10/11 (owner asleep: "test everything in the stack simulator and fix any bugs")

**Decode cost per window, not per block** (`sim`, a replay of campaign 8's `m2_s3_r5/B_slow_1.npy`, 74 s, laptop,
one thread, BLAS pinned). Live the window took 8.04 s on the Mac Mini. Replayed with B's plan (rungs 10, 3, 5) it takes
4.16 s of CPU. Of that, 2.7 s is full coherent demodulation of rungs 10 and 3 on audio that holds a robust burst (ten
demodulation attempts, 80 equaliser calls) and 1.05 s is coherent acquisition on false peaks; the robust passes take
0.5 s. In session, coherent admission is never gated (R5), so every coherent pass of the plan pays its whole decode on
every window. F14 measured one block's decode (p90 × 4 = 0.92 s). The station's per-window cost is 4–8 s, which
is what made tonight's replies late enough for the late-reply rule to withhold them. A design question for the owner:
whether a window whose detector holds a robust burst may skip the coherent passes. Not built.

**The inbox is written when the message completes** (a defect fix, the default path). Campaign 8's `m6_s2_r5`
scored "not delivered" though B had decoded all 20 frames. B's capture stalled in its linger (the Mac Mini at load
44), the station died with `CaptureStalled`, and `_record_inbox` only ran after a clean session end. A real card
stalling after a complete message would lose it the same way. `RxTurn` now writes the record the window
`delivery_complete` turns true, once; the end-of-session write is kept for a session that did not deliver. Test:
`test_a_completed_delivery_is_recorded_before_the_session_ends`.

**What rule 1 would save** (`stack-sim`, campaign 8's rule-5 cells, `window_close_mono − burst_end_mono` on decoded
windows): rung-8 trains median 1.0 s, p90 3.8 s (13 windows); lone rung-9 DATA median 0.54 s (56); rung 10 and 12
trains 0.4–0.5 s. Decoding a train block by block (rule 1) would save ~0.5–3 s a train turn on these machines,
small beside the 10–60 s a lost turn costs, so the night stays on stack-sim failures.

**Campaign 9 (overnight, `41305e3`; layer on = L, off = T).** −6 dB seed 2: L 732 s with no collision, T 953 s with a
0.1 s overlap (v7 failed this seed twice before the evening's fixes). Seed 1, L: 1368 s with a 12.25 s and a 6.52 s
collision (campaign 8's rule-5 arm: 743 s). Both traced:
- **12.25 s at 252 s, a defect (in v7 too), fixed:** an unconfirmed responder decoded A's repeated 84 s rung-6
  CONNECT from its first 72 s. A replay of its dumped window decodes it there: start 28.0 s, end 111.9 s, window
  99.9 s. The hold to the frame's end is clamped to the capture arena, `max(listen, peer bound) + listen + 4 s`, and
  the peer bound never counted the CONNECT tiers. The CONNECT_ACK keyed 12 s into the CONNECT's end. While the
  CONNECT_ACK is unconfirmed the bound now includes the deepest tier (`AdaptiveLink.longest_connect_keydown_s`,
  84.1 s). The evening's detector fix made the early decode likelier; v7's ceiling decode meets the same clamp.
- **6.52 s at 893 s, rule 5 missing:** A's 18 s rung-9 DATA began ~3 s after B's 35 s ceiling, inside its ~7 s
  decode. The look ran to ~50 s, ~4 s past the preamble's completion, but the detector never fired and B keyed a
  10 s rung-7 KEEPALIVE into the DATA. Either detection at −6 dB on the 8.06 s preamble is not certain, or the
  look's margin over the detector's latency is too thin. No dump (the session's cap of three was spent), so it is
  recorded, not tuned.
- **Why −6 dB connects degenerate, a defect (in v7 too), fixed:** in 3 of campaign 9's first 4 cells B's idle window
  resolved 24 s, 37 s and 78 s after the decoded CONNECT went off the air (`burst_end_mono` against the stop).
  Those delays are the rung-5 tier's 30 s and the rung-6 tier's 84 s from the CONNECT's start. H-idle part 2 lets the
  best-scoring of nested same-start detections replace the scheduled one. A receiver keeping pace runs the shorter
  tier's decode before a longer correlator can fire; a lagging one, here the loaded Mac Mini, meets both in one
  poll, and the replacement deleted the decode that would have hit. The reply then came late, the late-reply rule
  deferred the CONNECT_ACK, and the session fell into the unconfirmed-responder cascade above. An offline harness
  (lone CONNECT, or after three undecodable coherent CONNECTs) never lags and resolves 0.27 s after the end every
  time. An entry already due (against the end of the audio just appended) is now kept and runs first; the tiered
  and idle CONNECT guards still pass.
- Seed 3, L: not delivered (1223 s), through both defects above. B's idle window decoded the rung-7 CONNECT late
  (an overdue entry replaced) and deferred the CONNECT_ACK. It then decoded the 84 s rung-6 CONNECT early, and the
  arena clamp released the ACK into its end (a 6.3 s collision). A never heard it, used up its tiers and quit.
  Campaign 9 was stopped after this cell, its remaining cells skipped: they would have re-measured known defects.
  Campaign 10 flies the matrix on the fixed tree.

**Correction (00:50): the late idle CONNECT was not lag, and the overdue-entry fix in `f911105` is reverted.**
Campaign 10 on that commit resolved seed 2's idle CONNECT 78 s late again, with the Mac Mini at load 2.6. An offline
replay through the station's own `build()` and receiver arguments reproduces it with no lag: seed 2 resolves
77.87 s after the CONNECT's end, with the layer on or off. The trace:
1. An L384 crossing at metric 0.595 (near threshold, before the CONNECT) is scheduled with the 84 s rung-6 CONNECT
   span.
2. The real rung-7 CONNECT's L48 preamble, 15 s later, scores 0.770 and then 0.955. It is suppressed as a
   "re-crossing" inside that span.
3. The weak detection, refined to the CONNECT's start, decodes it at the 84 s span's end.

Before the fix, 5 of 12 seeds resolve late (77.87 s × 3, 23.77 s × 2: the rung-6 and rung-5 spans), as stack-sim
showed. On an idle window, a detection of another length that outscores the scheduled one by `OUTSCORE_MARGIN` (0.1;
payload re-crossings 0.62–0.65 against a ~0.62 threshold, real preambles 0.77–0.96) is now scheduled alongside:
0 of 12 late. Unit and end-to-end tests pin both halves. The `rx` record gains the receiver's detection counters,
and a window resolving 10 s or more after its burst's end is dumped (`late_resolve_dump`).

**Evidence for BACKLOG 2d (an owner item, not changed).** Campaign 10, −2 dB@4k 10 kB seed 3, layer on: 1183 s at
68 bps.
1. The coherent CONNECT succeeded. A's first DATA flew rung 10.
2. B, its report straddling the rung 10/8 boundary at −2 dB, answered with a rung-8 KEEPALIVE.
3. A mirrored B's robust rung (S2) and fell back to rung 8, and the 900 s fade hold kept it there for the rest of
   the session, though B returned to coherent rung-3 KEEPALIVEs and A was commanded rung 10.

Under the layer the cost is larger, since rung 8 keys 57 s trains on a path that carries rung 10.

**Campaign 10 (`f911105`), the rest.** −2 dB 10 kB, seeds 1 / 2 / 3: L 523 / 320 / 1183 s, T 562 / 433 / 931 s.
Seed 3 L is the 2d evidence above. +12 dB 30 kB: L 117.9 s, T 118.3 s; the linger fix took back campaign 8's
137 s. Ramp (+12 → −6 → +12, 30 kB): L 186 s, T 379 s. Asymmetric (A→B +12, B→A −6, 10 kB): **L not delivered,
both stations crashed**. Rule 5's look raised the ceiling inside an arena sized for the original one (A: a 21 s
listen, a 45.9 s arena, the look to 41.87 s, the arena's own clamp). A stalled loop's next read brought 10.9 s at
once, 36.4 s in, before the raised ceiling, and the receiver took the fail-loud path that S-span keeps for a window
still due its ceiling. Fixed: an overflow during the look resolves on the ceiling decode already run, as past the
ceiling. The test reproduces the `RuntimeError` without the fix.

**Campaign 11 (`1bd5a21`, −6 dB@4k, 3 kB; layer L against off T).** Seed 2: L 760 s, T 713 s. Seed 1: L 812 s, T 704 s. Seed 3: L 767 s, T 741 s. All six delivered; median L 767 s, T 713 s (1.08×).
The idle CONNECT resolved on time in every cell. On seed 1 the outscore rule fired twice (`crawl_detect_outscored`
2) and the window resolved 0.4 s after the CONNECT's end, against 78 s late in campaign 10. No collision over 0.5 s
in any of the four. The layer is now behind at −6 dB, 1.07× and 1.15×, and the breakdown says where:
- Both arms key identical airtime (single rung-9 blocks: 24 A, 21 B key-downs).
- Median turn-around gaps are equal.
- The layer has one or two extra B→A gaps of 35–38 s a session. In each, A's detected-ACK window (listen 19.9 s)
  resolved at 35.2 s instead of ~3.5 s (2 of 12 such windows on seed 1, 1 on seed 2; 0 of 12 with the layer off).

The receiver's counters are identical in the two arms and rule 5 did not defer (`keydown_defers` 0). **Open, not
traced:** a detected ACK carries no burst-end stamp, so these windows were not dumped. The next instrument is a dump
for a detected-ACK window resolving more than 10 s after its known shape end.

**Campaign 12 (`f2564c8`, 04:03–04:40, −6 dB, layer on only):** seeds 2 / 1 / 3 delivered in 702 / 700 / 705 s, no
overlap over 0.5 s, against campaign 11's layer-off 713 / 704 / 741 s. No window resolved late, so nothing was dumped:
the 35 s detected-ACK windows did not recur in three sessions (36 such windows at 3.3–3.4 s). Across campaigns 11
and 12 the layer runs level with the shipped path at −6 dB once the defects are fixed. The late detected-ACK window
is intermittent, and the dump will catch it when it next appears.
