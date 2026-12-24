# The acknowledgement-state clear is NOT the Chase blocker — PRD option B closes negative

**2026-09-23** · `passband-sim`, `AdaptiveLink` anchor (rung 8, coherent BPSK r1/2), AWGN@4k ·
`scripts/run_chase_ack_clear.py` · 40 paired seeds × 2 SNR × 2 configurations, four arms on
identical frames, audio and noise draws

## Verdict

`prd_chase_ack_clear_2026-09-22.md` gated **measuring** option B — narrow the clear instead of
wiping every accumulator. Measured: **it produces more combines and not one more delivered
byte.** The PRD's own closing rule applies verbatim:

> If item 1 does not move delivered bytes, close this the way D4 was closed.

**Closed negative.** And the PRD predicted its own fate: *"This is the third consecutive Chase
diagnosis to overturn its predecessor… treat any mechanism proposed here as a hypothesis until
an arm confirms it, **including this one**."* It is now the fourth.

## The harness the existing one could not be

`run_chase_burst_shape.py` **cannot** measure this, and says so in its own docstring: *"this
burst is all-DATA, so no acknowledgement state exists here at all."* The clear fires in
`AdaptiveLink.transmit`; D4's receiving arm only ever calls `receive`. **D4 never fired the
clear once** — it measured "repeats must be bit-identical", a different thing.

This harness models where the cost lives: a **partial** decode advances the frontier, the
receiver acknowledges (firing the clear), and the sender re-cuts, so a frame that sat at slot
`s` returns at slot `s-d`. Two configurations separate the PRD's "one event, two consequences":
**re-cut** (realistic — `burst_len` rides inside the frame, so a reshape changes the codeword)
and **HELD** (a constant announced `burst_len`, so repeats are bit-identical and the clear is
the only obstacle left).

## Delivered bytes, 40 paired seeds, 6400 B offered

| config | SNR@4k | `no_ack` | **`evict_all`** | `evict_covered` | `evict_none` |
|---|---|---|---|---|---|
| re-cut | −5.0 | 5160 | **5600** | 4920 | 4280 |
| re-cut | −6.0 | 2680 | **3040** | 2200 | 2120 |
| HELD | −5.0 | 5240 | **5640** | 5440 | 4280 |
| HELD | −6.0 | 2680 | **3040** | 2200 | 2120 |

Paired sign tests against `evict_all`:

| config | SNR | `covered` win/loss/tie | p | `none` | p |
|---|---|---|---|---|---|
| re-cut | −5.0 | 8/15/17 | 0.210 | 2/20/18 | **0.000** |
| re-cut | −6.0 | 11/15/14 | 0.557 | 9/15/16 | 0.307 |
| HELD | −5.0 | 8/7/25 | **1.000** | 3/21/16 | **0.000** |
| HELD | −6.0 | 11/15/14 | 0.557 | 9/15/16 | 0.307 |

**Narrowing changes nothing** — dead even at 8/7/25 in the configuration built to favour it.
**Removing the clear entirely is significantly worse** at −5 dB in both configurations.

## And the diagnostic says why, which is the useful part

| arm | combines | evictions | delivered |
|---|---|---|---|
| `evict_all` | 265 | 161 | **5640** |
| `evict_covered` | **290** (+25) | 126 (−35) | 5440 |
| `evict_none` | **307** (+42) | 36 | 4280 |

**The narrowing works.** It preserves 35 accumulators the clear would have destroyed and turns
them into 25 extra combines. **Those combines deliver nothing**, and `evict_none` — the most
combines of all — delivers the least, which proves the extra ones are cross-sums that fail CRC.

That reproduces M4's original observation (*"15 genuine combines delivering 0 bytes at −5 dB"*)
with a mechanism attached: **the clear is not costing throughput, it is discarding accumulators
that would not have completed anyway.** At these SNRs a combine of two failed looks usually
still fails, so *which* accumulators you keep is not the binding constraint. Nothing about
eviction policy is.

## What this points at instead, measured the same night

`docs/bench_results/shortfall_distribution_2026-09-23.md`: a failed frame is short by a median
of **2.5% (AWGN) to 9.3% (fading)** of a frame. Chase re-adds the **same** codeword for
10·log₁₀(K) dB. Incremental redundancy sends **new parity** and recovered 77–100% of failures
for 2.5–13% more airtime.

**So stop trying to make Chase pay and wire up `fec.harq.IRReceiver`**, which is built, tested
and `parked` with no production caller. The two measurements join: eviction policy cannot fix
Chase because repetition is the wrong lever at these SNRs, and the right lever already exists.

## One bug, recorded because it looked exactly like a null result

The first `covered` implementation re-keyed `AdaptiveLink._combiners` and nothing else. **The
slot is carried in two places** — that dict key *and* `ChaseCombiner._acc`'s own tag — so the
evidence was orphaned under the old tag and the next `add` started from zero. It combined
nothing while reporting plausible numbers (520 B against `all`'s 760). Fixed with
`ChaseCombiner.retag`, which refuses a collision rather than summing two codewords; the effect
recovered to 720 immediately. **A narrowing that silently combines nothing is indistinguishable
from a narrowing that does not help** — which is how a wrong negative gets published.

## Status of the code

`chase_evict` ships **default `"all"`**, the measured winner, so nothing changes unless asked.
Kept rather than reverted: it is the instrument that produced this result, and `"none"` is now
evidence that the clear earns its place rather than an untested assumption. `arq/tests/
test_chase_evict_modes.py` pins the default, the re-tagging, and the bitmap-only fallback.
Suite: **872 passed, 10 xfailed** in `arq/tests` with the change in.

## Reproducing

```sh
python3 scripts/run_chase_ack_clear.py --grid -5 -6 --seeds 40 --jobs 3
python3 scripts/run_chase_ack_clear.py --grid -5 -6 --seeds 40 --jobs 3 --hold-shape
```
