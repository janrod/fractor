# PRD — the deep-fade control path: the S2 mirror, gate 13's cap and the silence term as one design

**Status: solution step measured 2026-11-12/13 night, on the branch `wip/2j-fade-control`, behind `FRACTOR_FADE_CONTROL`
(off): D fires one protosim clause and the stack-sim falsifier (four span clauses, one overlap clause), so it is not
proposed for default-on (§9); on the real stack, depth is set by the decode-cost overrun (SP-3) and rule 4's collision
class, which come first.** Research done
2026-11-12 (owner: "go for the research first"); the instrument fix landed and Q4 was taken the same day. BACKLOG 2j.

## 1. The question

In a deep fade three mechanisms decide what the two ends key, and they were built at different times:
- **The S2 fade fallback** (owner 2026-09-25/26). A silent end walks down the robust rungs (8, 9, 7, 14, 5, 6), one
  rung per three silent windows. The end that still hears copies the peer's robust rung (the mirror).
- **Gate 13** (2026-09-28). While a fallback is armed, an all-control burst rides the fallback rung, capped at
  rung 7. Lean control rides rung 7's 4.16 s short frame (A7 (a)).
- **The silence term.** Each silent window lowers this end's report by 0.5 dB. Since G4, a decode on a slower rung
  leaves the term in place.

Six patches have reached the mirror and its releases. The last three what-ifs each fired their falsifiers
([C1, C2](../bench_results/fade_rung_lock_2026-11-12.md), [C3](../bench_results/fade_control_route_2026-11-12.md)).
This document is the research step: what the repo knows, what the incumbents do, and one measurement that changes
the question.

## 2. What the repo already knows

- **Why the cap is at rung 7.** When control rides the fallback rung uncapped, the k = 96 rungs 4/5/6 stopped the
  link recovering. A k = 972 cap carried the −13 dB fade 19/24, against 9/24 for the next cap (`sim`, v4 numbers,
  [record](../bench_results/c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md)). Rung 7 is dead below about
  −14 dB: FER 0.93 at −14 dB and 1.0 from −16 dB down ([C3](../bench_results/fade_control_route_2026-11-12.md)).
- **Why the mirror exists.** The end that hears never goes silent, so its own walk never arms. Before the mirror,
  it went on answering on the coherent anchor at FER 1.000 (`arq/link.py` `_peer_fade_mirror`). Restricting the
  mirror to the peer's DATA broke S2 outright ([2026-09-29](../bench_results/rx_mirror_rung_2026-09-29.md)).
- **H-ctl already sizes control by depth, but only on the robust route.** Short frame at or above −11 dB, rung 5's
  lean frame (17.7 s) to −17 dB, rung 6's (45.8 s) below
  ([PRD](prd_hctl_tiered_control_2026-10-17.md), 1.2–1.8× on deep 3 kB, `sim`). Control takes that route
  (`_route_control_robust`) only when `robust_control` is negotiated and either robust establishment latched or
  the peer reports this end's path below −5 dB.
- **The detected ACK reaches −20 dB, but only at 16384 chips (8.2 s)**
  ([`prd_ack_ir_2026-09-29.md`](prd_ack_ir_2026-09-29.md)).
- **No configuration delivers during a −18 dB fade.** The −18 dB cells measure survival until the lift
  ([record](../bench_results/c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md)). The 1200 s blackout outlasts the
  900 s hold; its survivors on shipped came from one reply that happened to land
  ([C3 record](../bench_results/fade_control_route_2026-11-12.md)).

## 3. The fade cells do not run the deployable's configuration

The deployable advertises `robust_control` (`--robust-establish`, default on since the owner gate of 2026-10-06,
pinned by `scripts/tests/test_deployable_defaults.py`). Protosim's `Scenario.robust_control` defaults to `False`,
and every fade cell inherits that. Every 2j measurement, the strict −13 dB xfail included, therefore ran a station
started with `--no-robust-establish`. No guard ties protosim's default to the station's.

`sim`, protosim on `4b1dce2`, 16 seeds (seed0 1), `--ack-model detected`, the 15 cells of
[`fade_rung_lock`](../bench_results/fade_rung_lock_2026-11-12.md). Arm `rc` is shipped code with
`robust_control=True` on every cell. Prediction written before the run: the −13 dB fade may improve and the −18 dB
cells will not move.

| cell | shipped | `rc` | `rc` + C2 |
|---|---|---|---|
| fade to −13 dB | 16/16, 735 s | 16/16, 729 s (0.99×) | 16/16, 709 s (0.97×) |
| fade to −18 dB, 600 s | 16/16, 915 s | 16/16, 915 s (1.00×) | 16/16, 694 s (0.76×) |
| fade to −18 dB, 300 s | 16/16, 416 s | 16/16, 416 s | 16/16, 358 s (0.86×) |
| fade to −18 dB, 1200 s | 3/16 | 6/16 | 0/16 |
| fade to −6 dB | 16/16, 681 s | 16/16, 682 s | 16/16, 611 s (0.90×) |

The other nine cells are identical in all three arms. Invariant violations are zero everywhere.

The guard as the strict xfail measures it (`run_one`, seeds 0–7, bytes moved 30–610 s, bar 100 B):

| arm | bytes moved, seeds 0–7 | seeds at or above 100 B |
|---|---|---|
| shipped | 5, 216, 0, 108, 324, 216, 432, 0 | 5/8 |
| `rc` | 452, 108, 756, 118, 560, 466, 756, 648 | 8/8 |

Why it moves, from the rungs keyed inside the fade (seeds 0–7):

| | shipped | `rc` |
|---|---|---|
| responder | rung 7 75 times, the anchor (rung 3) 19 | rung 14 37 times, rung 7 33, rung 5 12, rung 6 6, the anchor 16 |
| initiator | rung 7 72 times | rung 14 30 times, rung 7 26 |

A few of the responder's rung-7 replies land, and the initiator's report then puts the responder's path below
−5 dB. From there H-ctl routes the responder's ACKs onto rungs 5/6, which −13 dB carries. Honest reports then put
both ends on rung 14.

Prediction against result:
- **−13 dB:** confirmed.
- **−18 dB at 300 and 600 s:** confirmed.
- **1200 s blackout:** went from 3/16 to 6/16, which the prediction did not expect.

Three conclusions:
- **The −13 dB rung lock is a harness configuration gap.** The deployable passes the guard 8/8.
- **The silence-term trade is real in the deployable too.** C2 buys 3–24% on the fade recoveries and loses every
  1200 s survivor.
- **The S2 path still runs before the report arrives.** Even in `rc`, the responder keys rung 7 and the anchor in
  the fade's first windows.

## 4. The incumbents

| system | control waveform, against its deepest data | who sets the data rate | what silence does | mirror |
|---|---|---|---|---|
| Mercury | always-on DATAC16 plane, about −10.5 dB@4k, below every payload mode; a 0.64 s MFSK tone ACK at the floor ([`prior_art_arq.md`](prior_art_arq.md) "Receive planes", geometry table) | sender, from the peer's SNR plus OLLA on ACK outcomes | an ACK timeout books failures; the probe moves down only; 180 s no-progress disconnect | none; `ARQ_REVERSE_HOLD_MAX = 3` holds the rate while reverse-path ACK loss is suspected |
| ARDOP | 200 ms 4FSK ACK/NAK; its deepest data is 4FSK.200.50S | ISS, from the IRS's quality field in each ACK/NAK | repeats the frame every 1.5–2.1 s; 120 s `ARQTimeout` | none |
| VARA | 842 ms two-FSK ACK, 6 dB PAPR against data's 9 dB, so it runs harder ([`prior_art_phy.md`](prior_art_phy.md)) | receiver: ACK2 / ACK3 | not published | none |
| PACTOR | short fixed control signal; CS4/CS5 change speed | receiver: `MAXDown` receive errors request the downgrade ([MFJ-1278B](https://office.manualsonline.com/manuals/mfg/epson/mfj1278b.html?p=238), defaults may differ from SCS) | `MAXErr` 70 cycles, about 88 s | none |
| STANAG 4538 (3G) | ACK on dedicated burst waveforms (BW1 for HDL, BW4 for LDL: 640 ms, 2 bits), the most robust in the suite ([wavecom](https://www.wavecom.ch/content/ext/DecoderOnlineHelp/worddocuments/mil188141bappendixc.htm), [sigidwiki](https://sigidwiki.com/wiki/STANAG_4538)); no published thresholds | negotiated per link | — | none |
| STANAG 5066 | ACKs ride D_PDUs at the current data rate, the one exception | sender (Edition 4 data rate selection) | TimeToLive per unit | none |

Four principles, all except 5066 following each:
1. **Control rides a fixed waveform at least as robust as the deepest data the session can fly.** Its rate never
   depends on session state, so nothing has to estimate the reverse path to pick it.
2. **The data rate comes from the receiver's measurement or error count, and silence counts as failure on the side
   that waits.** It moves the rate down only.
3. **No system mirrors the peer's rate.** Mercury's reverse hold is the nearest relative, and it points the other
   way: a suspected reverse-path loss holds the rate, bounded at three retries.
4. **No system survives a blackout longer than its no-progress budget** (ARDOP 120 s, Mercury 180 s, PACTOR about
   88 s). Fractor's 900 s hold is already beyond all of them.

## 5. Where Fractor cannot copy, and what that costs

Principle 1 is cheap for the incumbents because their deepest data mode is shallow: Mercury's merged floor is
DATAC15 at −10.75 dB, PACTOR-4 SL1 about −14 dB. Fractor's deepest is rung 6 at −22.7 dB, and its fixed control
frame would be 45.8 s lean and 84 s for CONNECT. That price is measured:
- control-only key-downs were 56–70% of key-down airtime in robust sessions before H-ctl;
- deep control on a fade to −6 dB raised keyed airtime from 423 to 580 s
  ([record](../bench_results/c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md)).

So Fractor tiers control by depth (H-ctl), which is the improvement. The cost of tiering is that control now needs
an estimate of the reverse path. Today that estimate is the peer's report, which a fade freezes, and the mirror and
gate 13's cap both patch over that estimate. ARDOP and H-ctl's own CONNECT ladder already use the incumbents'
answer to an unknown path: one tier deeper per unanswered attempt, moving down only.

## 6. Questions the solution must answer

- **Q1. Which configuration does the design serve?** The deployable has `robust_control` on. A station on
  `--no-robust-establish`, or on a coherent-only ladder, still has only the S2 path and gate 13's cap. Recommended:
  design for the deployable, and leave the S2 path as it is for the opt-out until the deployable's design shows
  whether it can serve both.
- **Q2. What sets the control tier when the report is stale?** Three candidates:
  - one tier deeper per unanswered control key-down, moving down only, which is H-ctl's CONNECT ladder and ARDOP's
    shape;
  - this end's own measurement (C3's shape, measured null where the cap binds);
  - the mirror (today).

  The first is the only one that copies an incumbent.
- **Q3. Where does silence get booked?** Mercury books it on the waiting sender; Fractor books it in the
  receiver's report. In the deployable C2 buys 3–24% on the fade recoveries, so the term costs that much. The
  solution has to buy it back without relying on the silence walk for survival.
- **Q4 (owner). Is surviving a blackout longer than the hold a requirement?** No incumbent does. The 3/16 and 6/16
  survivors each came from one lucky reply inside the walk, and every fix that makes reports honest removes them.
  Recommended restatement: the 1200 s cell passes when every seed ends cleanly within the hold plus one window, and
  the 300 / 600 s cells keep "deliver on every seed". Taken 2026-11-12 (owner: "go", DECISIONS).
  Measured on `32fa2cb`, `run_one`, seeds 1–16: every seed ends cleanly, and 11 give up by the hold. Counted from
  each station's own progress stamp, the initiator gives up 47–82 s inside 900 s plus its last listen window
  (86 s). Four give-ups run 15–23 s past 900 s plus the listen window alone (the responder's is 150 s). The
  hypothesis, not measured: the station's own key-down before that window. The solution's falsifier states the bar
  as the hold plus one turn (key-down and listen).
- **Q5. Does gate 13's cap still bind in the deployable?** Only in the S2 path's early windows, before the
  report crosses −5 dB (§3: rung 7 and the anchor in the fade's first windows). The answer to Q2 decides whether
  the cap stays.

## 7. Next

1. **Instrument fix, ungated.** Protosim's `Scenario.robust_control` defaults to the deployable's
   `--robust-establish`, read from one source, with a test that fails when the two differ. Re-pin what moves.
   The strict −13 dB xfail is then expected to pass; it lifts on its own measurement. Done 2026-11-12:
   `Scenario.robust_control` defaults to `True`, tied to the station by `test_deployable_defaults.py`. Two tests
   moved: the −13 dB guard passes and its strict xfail is lifted, and the sweep pin reads `True`. The blast radius
   is green (1083 passed).
2. **The solution step** on the deployable configuration, against Q2–Q5, with its falsifier written before the
   arms run. Owner gate before any code.

Reproduce §3: `ps.run_one(dataclasses.replace(sc, robust_control=True), seed)` on the cells named above, against
`ps.run_one(sc, seed)`. C2 is the what-if in [`fade_rung_lock_2026-11-12.md`](../bench_results/fade_rung_lock_2026-11-12.md).

## 8. The solution step (written 2026-11-12 night, before any arm ran; owner: "keep going, I agree")

### What the deployable keys in a −18 dB fade

Traced on `f094e6e` plus C2, `fade+6-to--18@10s` seed 0 (`sim`, one key-down per line in the scratch trace):
- **The initiator's silent walk takes 430 s to reach a rung the fade carries.** Rung 13, then three silent
  windows each on rungs 8, 9, 7 and 14, then rung 5 at 432 s and rung 6 at 502 s.
- **The responder decodes that data and its answers are never heard.** Rung 5 decodes at 432 and 479 s, rung 6 at
  502, 551 and 600 s. The responder answers on rung 7's short frame, then on the coherent anchor. Its control tier
  comes from the initiator's report of its path, which has been frozen at +6 dB since the fade began, and from the
  mirror, which `_peer_obeyed` turns off once the responder's own report commands rung 6.
- **The responder never routes control robustly in the fade.** Over seeds 0–3 it keys rung 7 60 times and the
  anchor 12, against the initiator's walk through rungs 8, 9, 7, 14, 5 and 6.

So Q5's answer is yes. Gate 13's cap, and the short-control route that sits at it, bind in the deployable, and
they are why nothing crosses a −18 dB fade before the lift.

### The design, D

- **D1 (Q3): silence ends at a measured decode.** This is C2: `note_decode` clears the silence term on every
  own-session decode that carries an SNR. Baseline: Mercury's single outer loop. Cost: G4's flap guard goes; the
  FER-driven OLLA keeps the dead rung's loss record.
- **D2 (Q2, Q5): the lean-control tier is the deepest of three readings.** It applies only where robust control
  is available, so the opt-out station keeps the S2 path and gate 13's cap (Q1). The tiers are the short frame
  (−11 dB), rung 5's lean frame (−17 dB) and rung 6's lean frame:
  1. the report, as today;
  2. reciprocity: this end's own measurement of the peer's last frame, when that frame was robust. A path that
     carries the peer's rung 6 to us is evidence about ours, and it is fresh where the report is not. Baseline:
     principle 1, control at least as robust as the data the session flies;
  3. escalation: one tier deeper per consecutive silent window from the second on, downward only, reset by any
     decode. The second window is where the listener arms for the robust family (`fade_listen_rungs`), so an
     escalated frame lands where the peer is listening. Baseline: H-ctl's own CONNECT ladder and ARDOP's repeat,
     one tier per unanswered attempt.

  Any tier from the short frame down routes control robustly (`_route_control_robust`). That subsumes the
  short-control route and gate 13's cap in the deployable. The listener's prediction of the peer's lean geometry
  (`peer_lean_control_rung`) takes the same reciprocity term from the peer's side, which is our own report's
  operand, so both ends reach one geometry from one wire fact.
- **The receiving half is already there.** Rung 5's and rung 6's lean frames are the 96-bit data geometry, which
  every armed fade listener already decodes (`fade_listen_rungs`). The short frame is armed by `_short_control_rx`.
- **No wire change.** Behind a switch, `FRACTOR_FADE_CONTROL=1`, off by default until the owner's gate. With the
  switch off, the code is byte-identical in behaviour.
- **Costs:**
  - lean control in a fade grows from 4.16 s to 17.7 s or 45.8 s per key-down;
  - a healthy asymmetric session whose return path is below −5 dB may move some control off the anchor
    (stack-sim's asymmetric cell measures it);
  - the reciprocity premise fails on a genuinely asymmetric fade, and the escalation term is the backstop there.

### The falsifier, written before the arms run

**Protosim:** `--ack-model detected`, 16 seeds (seed0 1), the 15 cells of §3, plus seeds 0–7 of the −13 dB guard.
Arms: `rc` (shipped, `f094e6e`), D1 alone (`rc_c2`, measured in §3), D2 alone, and D. D fails if:
- any cell delivers on fewer seeds than `rc`, other than the 1200 s blackout under Q4;
- any cell's median delivery exceeds 1.03× `rc`;
- any invariant is violated;
- on the 1200 s blackout, any seed fails to end within 900 s plus one turn (200 s) of its last progress;
- on `fade+6-to--18@10s`, the median over seeds 0–7 of wire bytes moved between 40 and 610 s is under 100 B.
  `rc` moves 0 on every seed. The half-duplex ceiling is about 370 B on rung 5 and 120 B on rung 6;
- the −13 dB guard moves under 100 B on any of seeds 0–7, or its median falls below `rc`'s;
- the blast radius fails with the switch off.

**Stack-sim:** the real stations over the medium, AWGN with scheduled SNR. The fade starts at 60 s, after
establishment. Cells:
- `f13`, `f18x600`, `f18x300` and `f6`: fades to −13, −18, −18 and −6 dB, for 600, 600, 300 and 600 s;
- `bo`: −18 dB for 1200 s, a blackout past the hold;
- `ackfade13`: only the B→A path fades to −13 dB;
- `datafade13`: only the A→B path does;
- `nz`: the New Zealand trace of 2026-11-07;
- `ou8`: an Ornstein–Uhlenbeck wander around −8 dB.

Each runs with 20 kB, except `ou8` at 5 kB. Arms: shipped (`S`) and D, which is the same tree with the switch on.
D fails if:
- a cell `S` delivers is undelivered or not bit-exact in D;
- D's longest both-keyed interval after establishment exceeds 0.5 s where `S`'s does not;
- a cell's span exceeds 1.05× `S`'s, other than `bo`.

A run with late medium blocks or transmit underruns does not count and is re-run. One seed per cell first, then a
second seed where the first pair splits. A pass goes to the owner for the gate. A fail is recorded here, and the
switch stays off.

## 9. Result (2026-11-12 night; [record](../bench_results/deep_fade_design_d_2026-11-12.md))

**D as built:**
- **D1:** the silence term ends at a measured decode.
- **D2:** the lean-control tier is the deepest of three readings:
  1. the report;
  2. reciprocity, our own measurement of the peer's last robust frame;
  3. one tier per peer burst that resent only what we had acknowledged (`acks_unheard`).

Two candidates were measured and deleted:
- **Escalation on silent windows** cost 1.38× at a fade to 0 dB, where the peer heard every escalated frame.
- **D3**, a walk counting unanswered DATA bursts, measured nothing.

**Protosim, 16 seeds, on an instrument corrected twice the same night** (both corrections are defect fixes, landing on
`main` separately):
- the refit no longer trims at a stale cut and raises;
- protosim now models the station's announced-end reply.

**The written falsifier fires on one clause,** in-fade bytes at −18 dB: 22.5 B median against 100 B. The bar
overestimated the half-duplex ceiling, as the C1/C2 bar did. Every other clause holds, and D is never slower than
shipped on any of 17 cells:
- the −18 dB fades are 0.75–0.87×;
- the 1200 s cell is 8/16 → 16/16;
- the fade to 0 dB is 0.94×;
- the data-path fade is 0.86×;
- in the ACK-path fade, which is not in the falsifier and was added after stack-sim showed it, shipped delivers
  **0/16** and D 16/16.

**Stack-sim fires its falsifier** ([record](../bench_results/deep_fade_design_d_2026-11-12.md), 30 runs, two seeds on
seven cells). D is 0.88–0.95× on four cells and 1.07–1.12× on four, and lengthens the deaf end's collisions from
1–4.75 s to 4–7 s. In both arms, silent windows at depth overrun their ceilings by a median 15 s and up to 64 s, on
speculative noise decodes. That cost, which protosim does not model, sets the real stack's fade times. So the next
step in 2j is not D: it is SP-3 (bound the window decode) and a rule-4 replacement, and D is re-measured after them.
