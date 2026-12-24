# How sharp is a rung's cliff? Not one number — it splits by family and by fade rate

**Evidence class:** `sim`, from the shipped FER surfaces. **No new measurement** —
`arq/fer_surface.py` (coherent, 2 dB grid) and `arq/fer_surface_crawl.py` (crawl/mid,
0.5 dB grid) as committed.

## The question

C3 carried a cheap check imported from Mercury, whose modes show *"the cliff is 1–2 dB in
every case"*, concluding that *"a mode chosen 3 dB above its floor is not meaningfully more
reliable than one chosen 1 dB above it; it is either decoding or it is not."* If that held
for Fractor, the ladder's floor-plus-margin selection rule would be spending rate for no
reliability, and the fix would need no radio.

**Falsifier written first:** if the FER 0.9 → 0.1 transition is ≤2 dB for most rungs, the
margin is waste. If it is materially wider, margin buys reliability and the rule stands.

## The answer

| family / channel | 0.9 → 0.5 | 0.9 → 0.1 |
|---|---|---|
| coherent, all 11 rungs × good/moderate | 3.78–6.46 dB (median 5.15) | 9.52–15.37 (median 11.10) |
| crawl on `flutter` (10 Hz Doppler) | 0.79–1.02 | 1.75–2.28 |
| crawl on `poor` (1 Hz) | 1.06–1.65 | 2.21–3.44 |
| crawl on `moderate` (0.5 Hz) | 1.22–2.54 | 2.68–5.36 |
| crawl on `good` (0.1 Hz) | 2.31–4.27 | 5.50–9.42 |
| crawl on `static` | 0.76–0.87 | 1.56–1.80 |

**Mercury's 1–2 dB holds for the crawl family on fast-fading channels, and nowhere else.**
Zero of 19 coherent rung × channel pairs fall within 2 dB on the full transition; the
crawl family manages 33%.

**The ordering is the mechanism, and it is monotonic in fade rate.** A frame under 10 Hz
flutter spans many independent fades, so the channel averages within the frame and the
threshold sharpens; a frame under 0.1 Hz sees essentially one fade state, so whether it
decodes is a draw from the fade distribution and the transition is statistical and broad.
`static` is sharpest of all, as a no-fading control should be.

## Robustness

The surface's fading columns carry the known two-symbol timing defect
(`shipped_rung_genie_ladder_2026-09-22.md`), which appears as a high-SNR error floor and
so contaminates the 0.1 crossing much more than the 0.5 one. The **0.9 → 0.5 column is
the defect-insensitive read**, and the coherent family is still 3.78–6.46 dB there —
2–3× Mercury's range. The conclusion does not depend on the defect. Spot-checking the top
of the surface confirms C2's regeneration cleared the floor for the shipped rungs
(FER 0.000–0.004 at +26 dB); only the unselectable 64-QAM entries still show 0.05–0.24.

## What follows

* **The floor-plus-margin rule is justified where it matters most** — the coherent family
  and any slow-fading path — and is plausibly over-conservative for the crawl rungs on
  fast-fading channels, where 1 dB and 3 dB of margin really are near-equivalent.
* **It reconciles an on-air oddity.** Rung 16 has decoded 3.3–3.7 dB *below* its declared
  floor at four receivers and failed above it at others. On a 5.5–9.4 dB wide transition
  (crawl on `good`, the slow-fading case a long DX path resembles) that is not a
  contradiction, it is the expected scatter. A "floor" on a slow-fading channel names a
  point on a broad curve, not an edge.
* **It bounds C1's fade-cliff work.** Mercury's ISI-limited stall is a different failure
  from ours: their delivery is flat across 12 dB because the channel is ISI-limited, while
  our rungs have a genuine, wide SNR response. Their downgrade-on-ACK-timeout fix is still
  worth copying; their *reasoning* about margin is not transferable here.

Falsifier outcome: **not fired.** The margin is not waste.
