# PRD — payload-aware rate selection (BACKLOG T-qam, top goal 2)

**Status: parked 2026-10-11** (option C, the no-wire-change shape, falsified 2026-10-12) — the oracle fired its falsifier, and correcting the ACK price did not
rescue it (§5); no wire change proposed. No selector, default or wire format has changed.

## 1. The problem, measured

The goodput selector prices asymptotic throughput: bits per second of a long transfer. A short
transfer is decided by completion time, and one lost frame there costs a whole extra turn. Measured
(`qam_protosim_chain_2026-10-11.md`, `sim`): a 4× 64-QAM rung delivers +60% on 20 kB from +20 dB,
but a 3 kB message (950 wire bytes, two of its frames) at +24 dB, where its FER is about 0.12, took
7.8–19.3 s against the ladder's steady 8.2 s on rung 0 (0.82× median). The same asymmetry was
measured on 2026-09-19: over-reach at 600 B delivered nothing in 26 key-downs; at 3 kB it recovered
(`station_over_measured_2026-09-19.md`).

## 2. What the incumbents do (the baseline to copy)

* **Mercury** "never upgrades when the backlog fits one frame" (`arq_fsm.c:598-700`; `prior_art_arq.md`
  frame table). The sender picks the rate and knows its own backlog.
* **STANAG 5066 Edition 4** keeps two rate recommendations: EOW 8 for bulk throughput, EOW 9 for the
  fastest speed with very low loss on short, latency-sensitive traffic. Isode's parameter study: for
  short messages, use a speed significantly slower than the throughput optimum (`prior_art_arq.md`).

## 3. The constraint the incumbents do not have

Fractor's rate is **receiver-commanded** through a shared rule (WS2.y): the receiver's report picks
the rung, and the sender may only fly a rung the receiver is listening on (its last two commands).
The receiver does not know how much the sender has left. Making selection payload-aware therefore
needs the remaining size to reach the receiver:

| option | baseline | wire | cost |
|---|---|---|---|
| A | CONNECT carries the transfer's wire size; the receiver counts down | none of the incumbents (they are sender-driven) | a CONNECT field: W-frz |
| B | each burst carries the sender's remaining bytes (a coarse field) | STANAG 5066 D_PDU segment info | a header field: W-frz |
| C | the sender caps its own rung when its backlog fits one burst, flying the more robust of the receiver's two listened rungs | Mercury's rule, within the listened pair | no wire change; only helps when the pair holds a more robust rung |

## 4. Step 1: measure the upside before choosing a wire change

An **oracle** arm in protosim: the receiver's selector is told the true remaining wire bits and
picks the rung minimising expected completion time for them (frames needed, the rung's FER, the
turn's fixed cost, the whole-burst resend charge), falling back to the throughput price once the
remainder exceeds a few bursts. This is an upper bound on what A or B could buy.

**Falsifier, written 2026-10-11 before any run:** if the oracle does not deliver ≥ 10% faster
median completion on short transfers (600 B and 3 kB) in at least two scenarios, or leaves any
scenario (including 20 kB) ≥ 10% worse, no wire change is proposed and the item closes with
option C at most.

## 5. Evidence log

* 2026-10-11: problem measured (§1).
* 2026-10-11: **Step 1, the oracle** (`scripts/run_payload_oracle_protosim.py`, faithful channel, burst
  16, 8 seeds; rows `results/payload_oracle_2026-10-11/`). Known-good checks first: the oracle was
  installed but never consulted until the scenarios declared a known Doppler (with the Doppler
  unknown the selector ranks coherent rungs by raw rate behind their declared floors and prices no
  FER curve at all); its price reduces to the shipped one for a 200 kB remainder (0.99–1.00×).
  Result: **worse almost everywhere** — 20 kB 0.47–0.89×, `good` +4/+8 dB 0.68–0.87× at every size —
  with gains only at 600 B / +2 dB (1.15×) and the target 64-QAM case (3 kB / +24 dB, 1.21×). The
  falsifier fired; no wire change.
* Reading (a hypothesis with two measurements behind it): pricing that leans harder on the turn
  cost model selects worse in whole sessions, here and in C-burst (`qam_protosim_chain_2026-10-11.md`):
  20 kB of prose is ~5.5 kB on the wire, a "short" remainder for 3888-bit frames, and the oracle
  steered away from the long frames that sessions show winning. `CostModel.cycle_s` likely
  under-charges each turn's fixed cost against what a session pays. Next: calibrate it against
  protosim's measured turn times (BACKLOG C-turn), then re-ask this question.
* 2026-10-11: **the ACK-price hypothesis, tested and falsified** (`scripts/run_ack_price_protosim.py`,
  53 scenarios × 8 seeds, faithful channel). `cycle_s` prices each turn's acknowledgement as one
  data-rung block (rung 0 0.85 s … rung 23 2.76 s) where the session flies a 1.99 s anchor key-down;
  pricing it at 1.99 s left the shipped selector at 1.00× everywhere (+3–5% only at `good` +20 dB),
  so the price stays; and the oracle on the corrected price was still worse on 20 kB (0.72–0.90×),
  one win (600 B / +2 dB, 1.15×). The ACK term is not why the oracle fails.
* Open, a hypothesis only: the pricing ignores Chase combining (`CostModel.goodput_bps` says so: a
  lower bound), so it over-charges high-FER rungs, and a completion model, built on retries, feels
  that most. Payload-aware selection is parked until a price that models retries the way sessions
  pay them exists.
* 2026-10-12: **option C falsified** (`scripts/run_option_c_protosim.py`, faithful channel, 44 scenarios × 8
  seeds): flying the more robust listened rung while the backlog fits one burst made 3 kB transfers
  0.10–0.53× and the standing matrix 0.04–0.59×; one 600 B cell gained (1.16×). A size-dependent
  rung choice appears to thrash the block size mid-transfer (hypothesis) — [record](../bench_results/option_c_protosim_2026-10-12.md).
