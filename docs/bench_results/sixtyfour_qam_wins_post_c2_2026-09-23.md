# 64-QAM wins at high SNR on the regenerated surface — the "never wins" claim is stale

**Evidence class:** `sim`, from the C2-regenerated `arq.fer_surface` (2000 Bd)
**Rates:** derived from geometry, not measured — see the caveat

## The claim being checked

CLAUDE.md's MASTER PLAN §4 — the section the file calls its single source of truth — lists
the orphaned surface keys and says of them:

> `lean-64qam-r12/r23/r34` — `docs/RESULTS.md:248`, *"64-QAM never wins on delivered goodput,
> at any SNR on either profile"*; **never the argmax at any of 24 points.**

That was measured on the **pre-C2 surface**, emitted at 2400 Bd. C2 regenerated every FER at
the shipped 2000 Bd on 2026-09-22 and every FER fell.

## Result: it is now the argmax at 6 of 24 points

Delivered (`rate × (1 − FER)`) from the current surface, best shipped rung against the best
64-QAM orphan:

| SNR@4k | good: shipped | good: 64-QAM | moderate: shipped | moderate: 64-QAM |
|---|---|---|---|---|
| +18 | 4158 | 4098 | 4285 | 4147 |
| +20 | 4466 | **5153** | 4556 | 4363 |
| +22 | 4574 | **5424** | 4592 | 4580 |
| +24 | 4629 | **5994** | 4611 | **4854** |
| +26 | 4629 | **6021** | 4611 | **5261** |

**4 of 12 points on `good` and 2 of 12 on `moderate`**, up to **1.30×** at +26 dB on `good`.
The claim "never the argmax at any of 24 points" does not survive the regeneration that the
same document records two rows above it.

The mechanism is simply that C2 lowered every FER: 64-QAM's rate advantage over 16-QAM at the
same geometry and code rate is exactly **6/4 = 1.5×**, and it only needed its error rate to
come down far enough for that to pay.

## Caveat on the rates, stated plainly

The FERs are the surface's own. **The rates are derived, not measured**: `2000 × bits ×
(96/108) × code_rate`, scaled by a framing factor of 0.8679 calibrated so rung 0 reproduces
its declared 4628.6 bps. For the `r34` comparison the derivation is on firm ground — same
geometry, same code rate, 6 bits against 4, so the 1.5× ratio is exact — but the absolute
figures inherit rung 0's framing and the orphans were never built through `RungLink`.

## What this does NOT mean

**It does not mean ship them, and the precedent is in the same paragraph.** The MASTER PLAN
records `wide-16qam-r45/r56/r78` as *"the trap"*: they were the goodput argmax at 7 of 24
surface points, were shipped as rungs 19/20/21 on 2026-09-07, and were **reverted — 0/6
sessions delivered at +22 dB against 6/6 without them**. They won on the surface and lost
through the deployed chain.

So the correct status for WS-P **P4** is not "reopened" but: *the reason it was closed is no
longer true, and the documented reopening condition — a station-chain measurement, not a
surface one — is now worth paying for.* That condition is what the next surface regeneration
was already supposed to carry (`C2b`).

Also unchanged: 64-QAM has **no ladder entry at all**. P4's "built, unselectable" is accurate
— these are surface keys for a capability `DEFAULT_LADDER` never offers.
