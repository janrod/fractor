# The gate-9 preamble rule at the measured robust floors (2026-10-11)

Dated record; not edited after the fact. Evidence class `passband-sim` (`ccir_moderate`, 8 Hz dial,
own acquisition, the shipped split-baud receiver). Harness `scripts/run_per_rung_preamble.py` with
`--offsets` to each rung's ladder floor; rows `results/per_rung_preamble_2026-10-11/`
(`sweep_<rung>.json` seeds 0–127, `confirm_<rung>.json` fresh seeds 1000–1255 with a fresh noise
control). BACKLOG L-cons open item: programme B moved every robust floor to its measured FER ≤ 0.10
crossing, 0.2–1.3 dB below the design point the rule sized at
([`per_rung_preamble_2026-09-28.md`](per_rung_preamble_2026-09-28.md)).

**The rule (gate 9):** the shortest preamble with P(acquire) ≥ 0.98 at the rung's own floor.
**Written before the run:** a shipped preamble stands if it clears 0.98 over ≥ 128 seeds; within
0.02 of the line, a fresh-seed confirm leg decides; any payload difference is reported paired
against L192 (exact McNemar, arm-only : L192-only failures).

| rung | floor (was) | ships | P(acq), shipped | P(acq timing) | the rule's pick | payload vs L192 at the floor |
|---|---|---|---|---|---|---|
| 16 | −11.9 (−11.0) | L48 | 0.984 → confirm 0.980 (0.981 pooled, n = 384) | 0.969 / 0.977 | L48 by threshold, L96 by timing | 12:9 p = 0.66 → confirm 29:11 p = 0.006 (FER 0.121 vs 0.051) |
| 17 | −18.1 (−17.5) | L192 | 1.000 | 0.984 | L96 by threshold, L192 by timing | L96 costs it: 31:10, p = 0.001 (FER 0.266 vs 0.102) |
| 18 | −22.7 (−22.5) | L384 | 0.953 → confirm 0.922 (0.932 pooled) | 0.977 / 0.941 | **longer than L384: L768 acquires 1.000** (n = 256) | L768 FER 0.090 vs L384 0.102 (unpaired) |
| 19 | −11.2 (−11.0) | L192 | 1.000 | 1.000 | L48 by threshold, L96 by timing | L48 14:9 p = 0.41; L96 7:7 |
| 20 | −3.3 (−2.0) | L192 | 1.000 | 1.000 | L48 | 16:15 p = 1.0 |
| 21 | −7.2 (−7.0) | L192 | 1.000 | 1.000 | L48 | 19:7 p = 0.029 → confirm 26:35 p = 0.31 (pooled 45:42: chance) |

## Findings

1. **Rung 18's L384 is short for its own floor:** P(acquire) 0.932 over 384 seeds at −22.7 dB.
   The earlier open hold (0.977 at −22.0) is now measured. The rule's answer is L768, which acquires
   1.000 but keys 61.9 s instead of 45.8 (+35%, inside the 64 s robust cap), and rung 18's 94.8 s
   deep CONNECT and every listen window sized from it grow with it. Its FER at the floor barely moves
   (0.102 → 0.090) because the measured floor already counts acquisition misses. A rule-vs-rate
   decision for the owner.
2. **Rung 16 at L48 sits on the line** (0.981 pooled by threshold, 0.974 by timing) and pays for it
   in payload at the new floor (FER 0.121 vs 0.051 at L192, p = 0.006). The same trade the gate
   accepted at −11.0 (31:11, p = 0.003, `per_rung_preamble_2026-09-28.md`); unchanged, now recorded
   at the measured floor.
3. **Rungs 17, 19, 20, 21 ship a preamble that clears the rule.** The staged shorter arms of P11
   (19-L96/L48, 20-L48, 21-L48) still show no paired payload cost; rung 21's first-leg p = 0.029
   did not survive its confirm leg.
4. **Rung 17's threshold pick (L96) is a trap:** it clears 0.984 by the noise threshold but only
   0.805 of its acquisitions have the right timing, and payload FER rises 2.6×. L192 stays.

The harness's report step crashed when a sweep had no row at the design floor; fixed to read the
ladder floor (`ladder_floor_db`), with a test.
