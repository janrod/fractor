# Deep-fade control, design D, against its falsifier (2026-11-12 night)

Dated record; not edited after the fact. Owner 2026-11-12: "keep going, I agree with your recommendation ... leverage
stack-sim". The design and its falsifier were committed before any arm ran (`0be4f45`,
[PRD](../reference/prd_deep_fade_control_2026-11-12.md) §8). Protosim, `sim`, `--ack-model detected`, 16 seeds
(seed0 1), on the branch `wip/2j-fade-control`. Stack-sim results are in the section below.

## Two defects found on the way, both independent of D

- **The refit trimmed a burst at a stale cut, and `transmit` raised.** The sequence: a train built for rung 7
  (k = 972), the session re-cut for rung 5 (k = 96), the report back on rung 14 (k = 972, one block a turn). The built
  k matched the keying rung, so `refit_for_rung` skipped its re-cut. Its trim then cut the train at the session's stale
  k = 96, and `transmit` raised "a burst cut at k=96 reached rung 14": the session died (D seed 13 of the −13 dB
  fade; D2 seeds 4, 13, 16). Shipped reaches it whenever reports cross the 96/972 boundary with a train in flight;
  C1 + C2 raised the same way on 2026-11-12 ([record](fade_rung_lock_2026-11-12.md)). Fix: the refit re-cuts
  whenever the session's cut is not the keying rung's. Test:
  `test_a_burst_built_at_the_keying_rungs_k_is_trimmed_at_that_k_after_the_session_was_re_cut_for_another`.
- **Protosim did not model the station's announced-end reply.** The station's coherent windows resolve at a burst's
  announced end when its handoff frame is lost (`--scheduled-end`, default on since 2026-10-06), and the session
  answers. Protosim's windows passed no `burst_over`. So a responder that decoded 3 of 5 frames stayed silent until
  the sender's ceiling: 130 s at a fade to 0 dB, seed 14. This is the second simulator default found lagging the
  deployable on 2026-11-12, after robust control. Fix: `WallClockStation.receive_and_advance` passes `burst_over` on a
  coherent decode, tied to the station by `test_deployable_defaults.py`. Robust crawl bursts resolve "detected" on
  the station and stay silent in both.

Every number below is on the corrected instrument, both fixes in every arm. The instrument fix alone moves shipped:
fade to −6 dB 682 → 632 s, to 0 dB 87 → 79 s, the 1200 s blackout 6/16 → 8/16.

## The arms

- **Shipped:** the switch off.
- **D1:** the silence term ends at any decode that carries an SNR (C2's what-if, now code).
- **D:** D1 plus the lean-control tier as the deeper of the report and reciprocity. Reciprocity is this end's own
  measurement of the peer's last robust frame.
- **D + E:** D plus escalation, one tier per silent window from the second on. Built and measured, then deleted.
- **D + E + U:** D + E plus D3, in which the walk counts unanswered DATA bursts at its own step. Built and measured,
  then deleted.

## Result (median delivery, delivered / 16)

| cell | shipped | D1 | D | D + E + U |
|---|---|---|---|---|
| fade to −13 dB | 714.4 s | 704.1 (0.986×) | 705.1 (0.987×) | 708.6 (0.992×) |
| −13 dB, peer vanishes at 300 s | 15/16, 141.9 | 15/16, 141.9 | 15/16, 141.9 | 16/16, 107.2 (0.756×) |
| −18 dB for 600 s | 924.1 | 692.3 (0.749×) | 693.7 (0.751×) | 692.5 (0.749×) |
| −18 dB for 300 s | 413.7 | 357.8 (0.865×) | 357.8 (0.865×) | 396.7 (0.959×) |
| −18 dB for 1200 s | 8/16 | 1/16 | **16/16**, 1291.8 | 16/16, 1293.9 |
| fade to −6 dB | 631.7 | 604.7 (0.957×) | 604.7 (0.957×) | 597.5 (0.946×) |
| fade to 0 dB | 79.2 | 79.2 | 79.2 (1.000×) | **109.1 (1.378×)** |

The other seven cells (static +12, +12 with loss, +4, −15 robust, h6, the drift) are identical in every arm. Invariant
violations are zero in every arm. One cell, `static-2-robust`, exits 2 in every arm, because it is not a CLI scenario.

The falsifier's other clauses:

| clause | shipped | D | D + E + U |
|---|---|---|---|
| −13 dB guard, seeds 0–7, bytes 30–610 s | 108, 113, 756, 560, 756, 653, 972, 972 | 108, 113, 756, 540, 756, 756, 972, 756 | — |
| guard minimum / median | 108 / 704.5 | 108 / 756 (holds) | — |
| −18 dB, wire bytes 40–610 s, median (matrix seeds 1–8) | 0 | **20** | **70** |
| 1200 s cell, every seed ends within hold + one turn (200 s) | 8 delivered, 8 give up ≤ 173 s past hold | 16 delivered | 16 delivered |

## Verdict: the falsifier fires on every arm

- **D fires on one clause:** bytes moved during the −18 dB fade, 20 B median against the 100 B bar. Every other
  clause holds:
  - it is never slower than shipped (0.751–1.000×);
  - the 1200 s cell goes 8/16 → 16/16;
  - the −13 dB guard holds.
- **D + E + U fires on the fade to 0 dB, at 1.378×.** It also misses the bytes bar, at 70 B.
- **The bar itself was too high.** It was set from a half-duplex ceiling of about 370 B on rung 5. That estimate
  priced neither the walk's 430 s to reach rung 5 nor rung 6's 45.8 s lean ACKs. It is the same lesson as the C1/C2
  bar.

Where each part's effect comes from:

- **D1 alone carries every delivery-time gain.** The two columns are identical except the 1200 s cell.
- **Reciprocity is what holds the 1200 s cell.** Once the walk reaches rung 5, the responder decodes it and answers
  on rung 6's lean frame. The initiator hears that, the hold sees progress, and the session outlives the 900 s hold.
  D1 alone loses that cell, 1/16. Under Q4 that is a clean give-up, not a failure, but D keeps the session.
- **Escalation is what moves data in the fade:** the responder's control reaches rung 5 at 76 s instead of 432 s
  (seed 0 trace). It costs the fade to 0 dB, because there the peer hears every escalated frame. The dead rung at
  0 dB is the DATA's, so 17.7–45.8 s KEEPALIVEs lengthen every cycle. A frame on rung 5 or 6 would also pull the
  mirror's data that deep. D3 measured nothing and is dropped.

## The escalation reading, re-chosen: unheard acknowledgements, not silent windows

The one-way fades are not in the falsifier, which was written for two-way fades. They were added after a stack-sim
cell (below) showed the case. Protosim's `Scenario` gained a reverse-path trajectory (`snr_knots_ba`), and two cells
use it:
- `ackfade+6-to--13@10s`: only the responder's path fades;
- `datafade+6-to--13@10s`: only the initiator's does.

In the ACK-path fade, shipped delivers **0 of 16**. The responder hears every DATA burst at +6 dB and acknowledges it
on the anchor, which dies at −13 dB. The initiator, deaf, resends, and the session gives up when the 900 s hold
expires. D as measured above cannot help either. Reciprocity reads the responder's +6 dB reception, and the
initiator's report of the responder's path decays by 0.5 dB a window, which is bounded at −10 dB of offset.

The session already sees the right evidence. A peer burst that brings no new byte and resends bytes we acknowledged
says our acknowledgement went unheard. That is how ARDOP's IRS reads a repeated frame, and it is H-ctl's own CONNECT
ladder rule: one tier per unanswered attempt. So D's escalation counts those bursts (`TurnSession.acks_unheard`, fed
to `AdaptiveLink.observe_acks_unheard`, reset by any new byte). Unlike silent windows, it cannot fire when the
peer heard us, which was the 0 dB fade's failure.

D with that escalation, all cells, 16 seeds (`results/.../design_d_resend/`):

| cell | shipped | D |
|---|---|---|
| ACK-path fade to −13 dB | **0/16** | **16/16**, 659.6 s |
| data-path fade to −13 dB | 814.4 s | 703.3 (0.864×) |
| fade to −13 dB | 714.4 | 705.1 (0.987×) |
| −13 dB, peer vanishes at 300 s | 15/16, 141.9 | 15/16, 141.9 |
| −18 dB for 600 s | 924.1 | 693.8 (0.751×) |
| −18 dB for 300 s | 413.7 | 357.8 (0.865×) |
| −18 dB for 1200 s | 8/16 | 16/16, 1291.8 |
| fade to −6 dB | 631.7 | 606.2 (0.960×) |
| fade to 0 dB | 79.2 | 74.1 (0.936×) |
| the seven other cells | | identical |

Invariant violations are zero in both arms.
- **The −13 dB guard holds:** seeds 0–7 move 108, 113, 756, 540, 756, 756, 972 and 756 B, minimum 108, median 756.
- **The 1200 s cell:** all 16 seeds deliver.
- **In-fade bytes at −18 dB:** median 22.5 B on matrix seeds 1–8.

**D as built fires on one clause of the written falsifier,** in-fade bytes at −18 dB (22.5 B against 100 B), and holds
every other. It is never slower than shipped on any of the 17 cells.

## Stack-sim: D does not carry to the real stack (2026-11-12 22:38 → 2026-11-13 02:25)

`stack-sim`. The laptop is A, the bench-b is the medium, the Mac Mini is B. Shipped (`S`) is `main` at `f094e6e`,
and D is `7f5c687` with `FRACTOR_FADE_CONTROL=1`. Every cell delivers 20 kB (5 kB for `ou8`), with the fade starting
at 60 s, after establishment. All 30 runs have zero late blocks and zero underruns. The overlap column is the longest
both-keyed interval after 30 s. `D0` is D without the resend escalation.

| cell | S span, seeds 1 / 2 | D span, seeds 1 / 2 | D / S (mean) | longest overlap, S / D |
|---|---|---|---|---|
| ACK path to −13 dB, 600 s | 1142.9 / 888.1 | 939.6 / 839.6 | 0.88× | 0.17, 0.90 / **7.05**, 0.25 |
| data path to −13 dB, 600 s | 921.1 / 969.5 | 1022.5 / 1011.6 | **1.08×** | 4.75, 4.31 / 4.55, 4.16 |
| −13 dB, 600 s | 948.5 | 1026.8 (D0 962.1) | **1.08×** | 2.35 / 4.49 (D0 9.94) |
| −18 dB, 300 s | 580.9 / 661.1 | 666.5 / 726.9 | **1.12×** | 2.31, 4.47 / 0.00, 2.40 |
| −18 dB, 600 s | 1038.1 / 1059.5 | 990.2 / 971.3 | 0.94× | 0.20, 2.39 / 0.69, 4.01 |
| −6 dB, 600 s | 804.7 / 893.8 | 802.5 / 809.8 | 0.95× | 1.00, 2.40 / 4.47, 2.07 |
| New Zealand trace, 2026-11-07 | 153.4 / 148.2 | 164.4 / 158.0 | **1.07×** | 0.21, 0.20 / 0.22, 0.20 |
| wander around −8 dB, 5 kB | 1595.5 | 1488.2 | 0.93× | 0.00 / 0.28 |
| −18 dB, 1200 s (the hold is 900 s) | undelivered, ends 1211 s | undelivered, ends 1686 s | — | 0.00 / 4.60 |

**The stack-sim falsifier fires,** on four span clauses (data path 1.08×, −13 dB 1.08×, −18 dB 300 s 1.12×, the
New Zealand trace 1.07× on both seeds) and on the overlap clause (ACK path, seed 1: 7.05 s where shipped's longest is
0.17 s). D is faster on four cells (0.88–0.95×). Every run delivers bit-exact; the blackout delivers in neither arm,
as expected.

What separates the instruments:

- **Silent windows at depth overrun their own ceilings, equally in both arms.** Over 178 shipped and 179 D silent
  ceiling windows, the overrun is median 14.8 / 15.9 s, p90 46.4 / 47.9 s, max 61 / 64 s. The cause is speculative
  noise decodes, median 13 / 15 s of CPU a window. Every silent turn costs 1.5–2.5× its nominal length, so the S2 walk
  (three silent windows a rung) crawls, and the fade lift, not the design, sets most spans. Protosim charges none of
  this, which is why its 0.75–0.87× on the −18 dB cells does not reproduce. Long windows overrun most: the blackout
  responder's last 742 s window ran 890 s in S and 1115 s in D. In both arms the responder therefore ends 255 s and
  730 s past the hold, missing the restated Q4 bar (hold plus one turn). The initiator ends within it in both.
- **The deaf end keys into a burst it cannot hear, in both arms.** This collision class is turn-layer rule 4's case, an
  owner item since rule 4's falsifier failed. Shipped overlaps 1.0–4.75 s on six of the eight cells it ran. D's lean
  recovery frames are longer (rung 5's 17.7 s against the anchor's 2 s), so the same collision lasts longer (4–7 s).
- **The ACK-path fade is where D helps** (0.88×). The responder's escalated acknowledgements reach the initiator. The
  mirror then pulls the initiator's DATA onto rung 14 on a +6 dB path after the lift (the next section), and that
  same pull slows the data-path cell.

## Not built: the receiving half of the peer's own walk

Found on stack-sim first (below), then in protosim. In a one-way fade the end that still hears is not silent, so
`fade_listen_rungs` never arms there. It decodes the peer's fallback rung only when it happens to have been silent for
two windows, and it loses it again after one decode. On stack-sim, shipped, ACK-path fade: the responder decoded the
initiator's rung-7 fallback at 335 s, then missed four bursts over 450 s on a +6 dB path. Every decode at a detected
burst's end ran no robust rung, and the ceiling decode spent 43 s of CPU on rungs 13 and 3.

Three repairs were measured in protosim, all on the ACK-path fade, 16 seeds:

| repair | on shipped | on D |
|---|---|---|
| W: the plan adds the robust family while the peer's last frame came on a robust rung our report did not command | 0 → 3/16; other cells 0.935–1.012× | **16 → 11/16** (the 11 deliver in the fade, 244 s) |
| W′: the plan adds only that rung | 0/16 | 12/16 |
| W′ with R pricing our reply at its real key-down (`keydown_s`) | **static −15 robust 16 → 0/16** | — |

The losses with W come from the late-reply rule (R). The responder now decodes the initiator's 42.8 s rung-14 frames,
2–4 s after they end, and R withdraws every reply against a 1.5 s deadline. The deadline is that small because R
prices our reply as a frame on our transmit rung, a mirrored 45 s rung-14 DATA frame, when the reply is an 8.5 s
detected ACK. Pricing the reply at its real key-down fixes that case and breaks the static −15 dB robust session,
so R's coupling to the turn timers needs its own design. Neither repair is in D. The reproduction is in the scratch
worktree `wt_w`.

## Not built: the mirror ignoring D's control tiers

Stack-sim's data-path fade showed D slower after the lift (1022 s against 921 s, below). A's post-lift resends of bytes
B held counted as unheard acknowledgements, and B's escalated rung-5 KEEPALIVE pulled A's DATA onto rung 14 through
the S2 mirror. That is the ratchet the 2026-09-29 record left for its own design. Two variants were measured in
protosim, 16 seeds, against D:

| variant | ACK-path fade | −13 dB, vanish at 300 s | fade to −6 dB | every other cell |
|---|---|---|---|---|
| M: the mirror ignores control-only windows | **659.6 → 88.3 s** | **15 → 9/16** | 1.063× | identical, or within 1.01× |
| M2: as M, only when the window answered our DATA | 88.3 s | 15/16, **1.618×** | 1.063× | identical, or within 1.01× |

The mirror's pull from the peer's control tier helps symmetric fades even when reports are fresh, and it hurts a
one-way fade. Neither variant passes, so the mirror stays as it is in D. This is the seventh patch the research step
warned against; the mirror needs one design that takes D's tiers as an input.

## Reproduce

Protosim: `scratchpad` scripts `dfc_arm.py`, `dfc_runall.py`, `dfc_cmpD.py`, `dfc_guard.py`, `dfc_clauses.py`;
results in `results/deep_fade_control_2026-11-12/design_d_fixed/` and `design_d_final/` (gitignored). The branch's
switch: `FRACTOR_FADE_CONTROL=1` sets both D attributes.
