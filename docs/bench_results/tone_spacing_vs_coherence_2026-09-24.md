# M-ary FSK breaks when tone spacing approaches the coherence bandwidth — not when the comb is wide

**Evidence class:** `sim` (passband, own acquisition). `scripts/run_delay_spread_rung_sweep.py`,
48 trials/point, **Doppler held at 0.5 Hz** and delay spread swept alone, every rung at its own
**floor + 1 dB** so margin cannot masquerade as the effect. Common random numbers across rungs.

## The result

| rung | m | tone spacing | comb (−26 dB) | spacing ÷ coherence BW @ 4 ms | FER 0.5 → 4 ms |
|---|---|---|---|---|---|
| 18 | 2 | — | 287 Hz | — | 0.000 → 0.000 |
| 16 | 2 | — | 850 Hz | — | 0.042 → 0.000 |
| **21** | 8 | **100 Hz** | 880 Hz | 0.40 | 0.000 → **0.188** |
| **19** | 32 | **34.2 Hz** | 1219 Hz | 0.14 | 0.000 → **0.000** |
| **20** | 8 | **200 Hz** | 1634 Hz | 0.80 | 0.000 → **0.833** |

**Comb width does not predict it.** Rung 19 at 1219 Hz is immune while rung 21 at 880 Hz
degrades and rung 20 at 1634 Hz collapses. Ordered by comb width the column is not monotone.

**Tone spacing does, and monotonically**: 34.2 → 100 → 200 Hz maps to 0.000 → 0.188 → 0.833.

## Mechanism

An M-ary FSK decision is an amplitude comparison across tones. Two-path fading decorrelates
frequencies separated by more than the coherence bandwidth (≈ 1/delay; 250 Hz at 4 ms). Tones
packed well inside it fade **together**, so their ratios — which is all the detector uses —
survive. Tones approaching it fade **independently**, so one can sit in a null while its
neighbour does not, and the max-tone decision picks the wrong one. The binary rungs are immune
or improve, because a binary decision with repetition converts the same selectivity into
frequency **diversity**.

The design rule is therefore the opposite of the intuitive one: **a wide M-ary comb is fine; a
coarsely-spaced one is not.** Rung 19 packs 32 tones into 1219 Hz and is the most robust of the
three; rung 20 spreads 8 tones across 1634 Hz and is the most fragile.

## It corrects an earlier attribution

P6b recorded *"2.00 of mid-200-m8's 3.55 dB is frequency selectivity across its 1400 Hz comb
(same arm, flat −4 dB vs moderate −2 dB; the 700 Hz comb shows none)"*. Those two arms are m=8
at **200 Hz** and **100 Hz** tone spacing. The same observation is explained by spacing rather
than width, and spacing is what generalises — it predicts rung 19's immunity, which comb width
gets backwards.

## What it does NOT explain

**The 9:0.** This sweep was run chasing why rung 16 beats rung 19 on air 9:0 (p = 0.0039) while
the surface says rung 19 should win by 2.5–6×. At floor + 1 dB **rung 19 is completely immune to
delay spread**, so frequency selectivity is not the answer. It degraded in the first sweep
(0.104 → 0.208) only because that ran at −11 dB, one dB *below* rung 19's re-declared floor.

Three hypotheses have now been tried and all three are dead as explanations for the 9:0:

1. **a regime effect** — falsified: of the 15 paired cases where both decoded, rung 16's
   in-burst SNR ran −16.4…+0.8 dB (median −2.1), well above both floors, and rung 19 won none;
2. **a stationary per-frame fade** the sim under-models for long frames — falsified by direct
   measurement, the channel already evolves within a frame (envelope CV 0.33–0.49);
3. **frequency selectivity** — falsified here at matched margin.

What survives is narrower and real: rung 19 *is* delay-spread-sensitive **below** its floor,
and on air the paths are frequently at or below floor. That is a candidate, not a finding, and
it would need the paired on-air comparison stratified by in-burst SNR — which the corpus cannot
supply, because in-burst SNR is only observable on frames that decoded.

## A methodological note, because the first version of this test was worthless

Run at a **common −2 dB**, the same five rungs produced a spectacular and meaningless table:
rung 18 sat 18 dB above its floor and rung 20 exactly on its own, so comb width and margin were
the same ordering and the result confirmed whatever you were looking for. `--at-floor-plus`
exists to prevent that and its help text says why.
