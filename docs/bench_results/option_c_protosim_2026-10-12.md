# Payload-aware option C (Mercury's "no upgrade while the backlog fits one burst"): falsified (2026-10-12)

Dated record; not edited after the fact. Evidence class `sim` (protosim, faithful channel, burst 16,
8 paired seeds). Harness `scripts/run_option_c_protosim.py`; rows `results/option_c_2026-10-12.json`.
PRD [`prd_payload_aware_selection_2026-10-11.md`](../reference/prd_payload_aware_selection_2026-10-11.md)
§3 option C, the no-wire-change shape; it followed C-turn's finding that transfer size decides the
crossovers ([`turn_price_ab_2026-10-12.md`](turn_price_ab_2026-10-12.md)).

**The rule:** when the sender's remaining wire bytes fit one burst on the more robust (lower declared
floor) of the receiver's last two commanded rungs, fly that rung — the receiver already listens
there. In-process on both stations via `AdaptiveLink.tx_rung`; coherent rungs only; never over the
fade fallback. Known-good: it changes the pick (a 600 B transfer at `good` +22 dB flies the anchor,
rung 8, instead of rung 0).

**Falsifier, written before the run:** ≥ 5% faster on short transfers (600 B / 3 kB) in ≥ 2 scenarios,
none ≥ 5% slower. **Fired, decisively:** 3 kB 0.10–0.53× in nearly every cell (`good` +6 dB 0.10×,
`moderate` +10 dB 0.41×), 600 B 0.65–0.80× except one 1.16× (`moderate` +2 dB), the standing
matrix 0.04–0.59× (`fade+6-to--6@10s` 0.04×), 20 kB unchanged except `moderate` +2 dB 0.75×.

**Reading (a hypothesis, untraced).** At session start the "previous command" is the anchor, so the
rule keeps short transfers on rung 8 (Mercury's rule does exactly that); but the worst 3 kB cells
(~220 bps) are far below even the anchor's rate, which points at thrash: the choice depends on the
remaining size, so as the remainder crosses the one-burst line the rung — and with it the block size
(3888 vs 972 bits) — flips mid-transfer and forces re-cuts. Either way option C is out; payload-aware
selection stays parked.
