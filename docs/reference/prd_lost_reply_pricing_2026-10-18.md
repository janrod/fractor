# PRD — C-loss: price a lost turn on the coherent rungs

**Status: Draft 2026-10-18 (research and falsifiers; nothing built). Owner gate needed before any build.**
BACKLOG C-loss; blocks C-t2 ([`prd_t2_pricing_2026-10-15.md`](prd_t2_pricing_2026-10-15.md)).

## 1. The problem, measured

The selector prices a coherent rung with `CostModel.turn_goodput_bps` (`arq/airtime.py`): goodput × `(1 − p)**2`,
the end-of-turn frame and the acknowledgement each surviving with `(1 − p)`. Its docstring says what it leaves out:
it is "still charging a lost burst only one extra turn". In the sessions a lost reply costs the listener's ceiling
and a retry, 15–50 s at the top rung ([`top_rung_2026-10-14.md`](../bench_results/top_rung_2026-10-14.md),
[`ack_term_2026-10-18.md`](../bench_results/ack_term_2026-10-18.md)), against a turn of a few seconds.

The airtime terms are right ([`c_turn_span_2026-10-18.md`](../bench_results/c_turn_span_2026-10-18.md),
[`ack_term_2026-10-18.md`](../bench_results/ack_term_2026-10-18.md)). What this costs, `sim`:
* C-t2's Step 0, run twice with identical results: `good` +18 dB 20 kB **0.805×** when the selector is told the T/2
  receiver's better rung-0 row. Rung 0's 1458-bit frames need more turns than rung 24's 3888-bit frames, and each
  extra turn carries an unpriced chance of a long timeout ([`t2_pricing_rerun_2026-10-18.md`](../bench_results/t2_pricing_rerun_2026-10-18.md)).
* Rung 27's first landing lost 0.78× / 0.90× at +20 / +22 dB for the same reason; the 1 dB step-up margin masks it
  there ([`top_rung_margin_2026-10-18.md`](../bench_results/top_rung_margin_2026-10-18.md)).

## 2. Research — what the incumbents do (from [`prior_art_arq.md`](prior_art_arq.md), [`prior_art_phy.md`](prior_art_phy.md) §15)

No incumbent prices a turn at all. Mercury selects on reported SNR + OLLA + backlog, with coarse levels 4–6 dB apart,
stepping up only after +5 dB and two clean ACKs (`arq_protocol.h:368,392`). STANAG 5066 Ed4 separates a bulk and a
latency criterion. ARDOP and PACTOR adapt on delivery evidence. Their answer to "a faster rung that loses a reply now
and then costs more than it gains" is **hysteresis and margins**, not a model of the timeout. Fractor's goodput
pricing is its own improvement, and its measured blind spot is this term. The crawl rungs already carry the
measured analogue: `KEYDOWN_LOSS_COST` = 1.59 turns, fitted on whole sessions.

## 3. Two candidate solutions

* **A — price the loss in time (the improvement).** Charge each lost-turn event its measured cost: the probability of
  losing the handoff or the reply (`1 − (1 − p)**2`) times the session's own timeout cost (listen ceiling + retry
  turn), in seconds, folded into the cycle the turn is priced on. The coherent counterpart of `KEYDOWN_LOSS_COST`,
  fitted the same way on whole protosim sessions. Cost: one fitted constant per family; a price that now depends
  on the ceiling, so a ceiling change moves the ladder.
* **B — copy the incumbents (the baseline).** Generalise rung 27's measured step-up margin to every coherent rung
  whose next-lower neighbour carries more bits per turn (L-next's step hysteresis): a rung is eligible only where
  its row reads FER ≤ 0.10 at the report minus `M` dB. No model change; it gives back a little goodput near each
  boundary.

## 4. Review — falsifiers, written before any build

For either candidate, on the T-qam matrix (42 scenarios, 16 paired seeds, `fer_source = "chain"`, the detected ACK),
against today's pricing:
* **F1:** C-t2's `good` +18 dB 20 kB cell rises from 0.805× to ≥ 0.98× of the bare-row arm when the T/2 rows are
  priced (so C-t2 can land);
* **F2:** no scenario falls below 0.98× of today's selector with today's rows;
* **F3:** zero invariant or integrity failures;
* **F4 (A only):** the fitted constant reproduces the measured mean cost of a lost coherent turn within 20% on a
  held-out seed set.

A is preferred if both pass, since it fixes the cause and keeps the boundaries sharp; B is the fallback that
follows the incumbents exactly.

## 5. Gate

Owner: build A, B, or both behind a flag for the paired run.
