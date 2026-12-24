# C-turn step 2: neither price correction selects better; the turn price trades transfer sizes (2026-10-12)

Dated record; not edited after the fact. Evidence class `sim` (protosim, faithful channel, burst 16).
Harnesses `scripts/run_turn_price_ab.py` (36 scenarios × 8 seeds, rows
`results/turn_price_ab_2026-10-12.json`) and `scripts/run_turn_price_ta15_confirm.py` (rows
`results/turn_price_ta15_confirm_2026-10-12.json`). Follows
[`turn_price_validation_2026-10-12.md`](turn_price_validation_2026-10-12.md).

**Falsifier, written before the run:** an arm is a candidate only if ≥ 5% faster in ≥ 2 scenarios and
never ≥ 10% slower. Arms, in-process on both stations: `exp1` (frame loss charged once —
`turn_goodput_bps` → `goodput_bps`, i.e. owner gate 5's turn charge undone), `ta15` (turnaround
0.5 → 1.5 s), `both`.

| arm | ≥ 5% faster | ≥ 10% slower | verdict |
|---|---|---|---|
| `exp1` | `moderate` +2 dB 3 kB **1.64×**; +10 dB 1.06–1.08× | `good` +14 dB 0.52–0.61×, `moderate` +14 dB 0.61–0.77×, `good` +10/+18 dB 0.83–0.90× | falsified |
| `ta15` | `good` +18 dB 1.12× (3 kB), 1.29× (20 kB) | none (worst 0.99×) | candidate → confirm |
| `both` | as `exp1` | 4 scenarios | falsified |

**The confirm leg (written before it ran: ≥ 0.95× everywhere on `good` +15…+21 dB at both sizes,
fresh seeds 9–24, and the +18 dB gain replicating at ≥ 5%): fired.** 20 kB: 1.05× at +18,
1.09–1.17× at +19…+21. 3 kB: **0.89× at +19…+21**. A dearer turn moves the choice from rung 0
(fast, short frames) to rung 24 (more bits per turn): better for a long transfer, worse for a short one.

**Reading.** `exp1` confirms the calibration's caveat: the exponent sessions pay is rung-dependent
(≈ 0.5–1.4 on the 4× codeword rungs, 1.7–3 on the k = 972 ones), so a single global exponent of 1 is
too lenient for the fast rungs and picks rungs that lose at +14 dB. `ta15` shows the turn price is
the knob that trades transfer sizes at the rung 0 / rung 24 crossover. Neither is a default. The
selection question near crossovers is transfer-size dependent — the payload-aware question
([`prd_payload_aware_selection_2026-10-11.md`](../reference/prd_payload_aware_selection_2026-10-11.md)),
now with a measured, narrower shape: which rung, given the size left, at a crossover.
