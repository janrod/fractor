# Tonight's receive speedups on the real-HF corpus, and the corpus scoring again (2026-11-06)

Dated record; not edited after the fact. Evidence class `real-HF` (KiwiSDR captures re-decoded on the laptop).
Two findings:

- The sounding corpus had been unscoreable since the v5 renumber; that defect is fixed.
- On the revived corpus, tonight's receive speedups ([`wsr_algorithms_first_2026-11-06.md`](wsr_algorithms_first_2026-11-06.md),
  [`wsr_acquisition_2026-11-06.md`](wsr_acquisition_2026-11-06.md)) change 6 knife-edge decodes of 18 195 frame
  outcomes. The simulated corpora showed none.

## The corpus defect

`scripts/redecode_coherent_captures.py` (356 receiver captures, 3639 coherent frames, five receiver arms) decoded
**0 of 3639** frames in every arm on both `88e0211` and head. Its gate failed on 123 recorded decodes. The session
decoder agreed: `sky_2026-10-10_C5`, tokyo, gave 0 blocks where `decodes.json` records 2 and `5a0f1a6` (2026-10-13)
decodes 4.

**Cause.** `run_active_sounding.frame_bits` seeded each block's payload with the rung number. The corpus was keyed
under v4 numbers and is translated to v5 on load, so a block keyed as v4 rung 16 was rebuilt with rung 4's seed: the
wrong payload, never bit-exact. `git bisect` placed it in the B2–B5 window (2026-10-21/22). Commit `60b2312` left
`frame_bits` alone, against B2's own rule that rung-seeded RNGs seed with the v4 index.

**Fixed in `4bd03f9`**: a ladder rung seeds with `V4_RATE_IDX`. No session was keyed under v5 numbering, so nothing
on the air is re-scored by the fix. The stored `decodes.json` files, and the scorecard built from them, were written
before the renumber and are unaffected. What the defect broke was re-scoring.

## The speedups on real captures

The same five arms on base (`88e0211` with only the `frame_bits` fix applied) and on head (`4bd03f9`):

| arm | base frames | head frames | blocks with a decode |
|---|---|---|---|
| `shipped` (symbol-spaced, 6 taps, lead 0) | 269 | 270 | 82 / 82 |
| `fallback` | 272 | 272 | 84 / 84 |
| `pre_opt3` | 238 | 238 | 81 / 81 |
| `current` (the bare rung today, symbol-spaced) | 247 | 248 | 89 / 90 |
| `t2_12_current` (the station's receiver: T/2, 12 taps) | 232 | 232 | 98 / 99 |

**17 of 18 195 frame outcomes differ (0.09%):**

- **8 are the lead the list-decoding fallback converged on first.** The frame decodes on both trees.
- **3 are one Okayama rung-10 frame**, decoded with identical bits on both trees, whose LDPC convergence flag turns
  true on head in three arms. That matters only where unconverged frames are dropped.
- **6 change the decode:**
  - 4 frames decode only on head: one rung-3 frame on `shipped` (Tokyo), one rung-10 frame on `current` (Tokyo),
    and on `t2_12_current` one rung-3 frame (Taiwan) and one rung-10 frame (Tokyo);
  - 2 decode only on base: Philippines rung-3 frames 13 and 15, on `t2_12_current`.
- **On the station's receiver** (`t2_12_current`) it is 2 lost and 2 gained, net 0.

Each changed frame sits at its rung's edge. Rung 3's are at −0.3 to −0.1 dB in-burst against its +1.0 floor, except
one at −11.5 dB in the 40-repeat Chase session. Rung 10's are at −5.7 to −7.4 dB against its −3.0. These are the frames where a turbo loop near threshold goes either way on rounding-level
differences. The equalizer's banded factorisation, the stacked DD fit and the blocked phase ramps all change rounding.

**What this does to the claims.** "Every decision unchanged" holds for the 324 simulated windows. It does not hold
for real HF, where 6 marginal decodes of 18 195 frame outcomes flip both ways: net +2 frames over all arms, 0 on
the station's receiver. That is no measurable loss, but it is not identity. The speed records' "decision-identical"
means the simulated corpora only.
