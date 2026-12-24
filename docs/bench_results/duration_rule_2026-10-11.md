# Step 3: is codeword length a rule in seconds? (2026-10-11)

Dated record; not edited after the fact. Programme: [review](../reference/ladder_review_2026-10-11.md)
(the observation and the falsifier), engineered-ladder PRD step 8.

## The hypothesis

The review read N4's session results as one window: a codeword of 1.3–2.3 s won (rungs 4 and 5 at
4×), 3 s was mixed (rung 7 at 4×), 4.5–6 s lost (rung 4 at 8×, rung 8 at 4×), so codeword length
might be one rule in seconds, as MIL-STD sizes its interleaver. Falsifier: rung 6's 4× twin slower
anywhere in the twins protosim harness, or rung 7's 2× twin not beating its 4× at +2 dB with 3 kB.

## Evidence

**Already contradicted on `good`** before this run, by data the review should have read:
rungs 2 and 3 gain nothing from 4× or 8× on `good` (rung 3 +9.37 → +9.68 / +9.28 dB,
[`g1_chain_diversity_rungs23_2026-10-10.md`](g1_chain_diversity_rungs23_2026-10-10.md)): a 1–3 s
codeword is still one fade at 0.1 Hz. Any duration rule is per channel class.

**On `moderate`, at the FER level the gain is monotone in length** (`passband-sim`, station chain,
128 paired blocks; rung 7's 2× arm measured here, `scripts/run_g1_chain_diversity.py` arm
`r7_q3888`, the others from the 2026-10-10 cells):

| rung | shipped | 2× | 4× | 8× |
|---|---|---|---|---|
| 7 (QPSK), codeword s | 0.77 | 1.45 | 2.82 | 5.58 |
| 7, FER ≤ 0.10 dB@4k | +4.62 | +3.76 | +3.35 | +2.13 |
| 6 (8PSK), dB@4k | +8.43 | — | +8.01 | +6.76 |
| 8 (BPSK), dB@4k | +1.82 | — | −0.08 | — |

No window: every doubling still gains. The session-level window N4 saw comes from frame-loss
granularity and transfer size (one lost 5 s frame of a 3 kB message costs a turn), not from the
channel.

**As sessions** (`sim`, protosim faithful channel, burst 16, 8 seeds,
`scripts/run_duration_twins_protosim.py`): the twins were barely selected. Rung 6's 4× twin flew in
5 of 80 sessions (+10 dB: 1.03 / 1.07×, 1.00× elsewhere); rung 7's 2× and 4× twins in none, because
rungs 23 and 24 now take rungs 6 and 7's SNR bands. The falsifier's rung-7 clause "fired" on a tie
(828 vs 828 bps), which is no evidence either way.

## Reading

**The duration rule is not adopted.** As physics it is wrong (no window at the FER level on
`moderate`, no gain at all on `good`); as session economics it is a payload-size question, which
the payload-aware work already measured and parked
([`prd_payload_aware_selection_2026-10-11.md`](../reference/prd_payload_aware_selection_2026-10-11.md)).
With step 2 also fired, the v5 code-family-plus-duration package (programme step 4) does not happen.
