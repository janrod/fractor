# D4's prior: does making a repeat bit-identical again raise delivered bytes?

**Answer: the effect is large and the opportunity does not exist. Close D4.**

Holding the announced `burst_len` between looks moves delivered bytes enormously — **5880 B
against 640 B at −5.0 dB@4k, 2760 B against 0 B at −6.0 dB@4k** (rung 8, burst 4 × 40 B, 4
looks, 40 paired seeds). But the arm that loses those bytes is a configuration the protocol
**never builds**: across 2161 DATA repeats from real `TurnSession` pairs at rungs 0 and 8 and
FER 0.05–0.40, the number of repeats that D4 would have made combinable, and that Chase could
actually have used, is **0**.

`docs/reference/prd_pedestal_2026-09-21.md` §D4 asked for exactly this before any wire change
was considered, and the owner gate of 2026-09-22 approved **only** the measurement. The PRD's
own prior — "the honest expectation is that D4 buys little" — holds, but for a mechanism it
did not name.

**Evidence class:** Part 1 `passband-sim` (real acquisition and the passband chain through
`arq.phy.RungLink`, calibrated AWGN@4k, no fading). Part 2 `sim` (protocol state machine,
independent Bernoulli loss mask, no channel and no decoder).
**Harness:** `scripts/run_chase_burst_shape.py` · **Tests:** `scripts/tests/test_chase_burst_shape.py`
· **Raw:** `results/chase_burst_shape.json`

## Why two parts

An effect that never occurs is worth nothing however large it is, and an effect that occurs
constantly is worth nothing if it is small. D4 needs both, and they live at different layers,
so they are measured separately.

## Part 1 — effect size, on the flown path

One `arq.link.AdaptiveLink` pinned to the anchor (rung 8, `turbo-bpsk-803bps`, coherent BPSK
r1/2 at 2000 Bd). M4's re-measurement found the `TurboLink`/`ChaseRx` 5/6 figure does **not**
transfer to `AdaptiveLink`, so measuring anywhere else would reproduce a number already known
not to transfer.

Four looks of the **same four frames at the same slots** through the **same channel
realisations**. The arms differ in the bits on the air and in nothing else — same airtime,
same noise draws, same seeds:

* **held** — one announced `burst_len` on every look, so every repeat is bit-identical. D4's
  upper bound.
* **change** — the announced `burst_len` moves between looks (4 → 3 → 2 → 3). The only field
  that differs from `held`.
* **nocombine** — the held-shape audio with `chase=False`: plain best-of-4 retransmission, the
  baseline M4 was gated against.

Delivered **bytes**, never combine counts: 15 genuine combines once delivered 0 bytes at
−5 dB (M4, `prd_turn_protocol.md`).

| SNR@4k | held | change | nocombine | held frames | change frames | H>C | C>H | tied |
|---|---|---|---|---|---|---|---|---|
| **+10.0 (sanity)** | **6400 B** | **6400 B** | **6400 B** | **160/160** | **160/160** | 0 | 0 | 40 |
| −4.0 | 6400 B | 6400 B | 6400 B | 160/160 | 160/160 | 0 | 0 | 40 |
| −4.5 | 6360 B | 5880 B | 5880 B | 159/160 | 147/160 | 11 | 1 | 28 |
| −5.0 | 5880 B | 640 B | 560 B | 147/160 | 16/160 | 38 | 0 | 2 |
| −6.0 | 2760 B | 0 B | 0 B | 69/160 | 0/160 | 19 | 0 | 21 |

The sanity row is reported first and it passes: every arm delivers every frame at +10 dB@4k,
so no row beneath it is measuring a broken harness.

Two things to read off it. **`change` tracks `nocombine` to within one frame at every point**,
so a forced shape change costs exactly all of Chase's gain — the combiner sums two different
codewords and the CRC throws the result away, which is the M4 diagnosis reproduced with
`burst_len` as the only moving field. And **Chase's whole win on this path is 4 looks, not 2**:
at −4.0 dB plain best-of-4 already delivers everything, so the two arms can only separate in
the −4.5…−6.0 dB band where a single look almost never decodes.

Operating point, and it does not generalise: rung 8, burst 4 frames × 40 B, 4 looks, AWGN@4k,
no fading. At −4.0 dB and above the arms are identical; at −6.0 dB, 21 of 40 seeds deliver
nothing in either arm.

## Part 2 — prevalence, against Chase's own eviction rules

A real `TurnSession` pair is driven to completion under an independent Bernoulli mask (the
`arq.pedestal_audit` model), and every DATA repeat is classified against what `AdaptiveLink`
would actually have done with it, not against bytes alone. Three rules decide it:

1. the accumulator is keyed `(rung, slot)`, so a chunk that changes position combines nothing;
2. `AdaptiveLink.transmit` **clears every accumulator** when the acknowledgement state it puts
   on the wire — `(ack_seq, seq)` of an outgoing non-DATA frame — changes;
3. `_drop_unoffered_slots` evicts every accumulator at slot ≥ n on each decode of an n-frame
   burst.

12 seeds × 3.6 kB of incompressible ASCII, rung held fixed:

| rung | FER | repeats | combinable today | **D4 would rescue** | slot moved | already evicted | of those: bit-identical | of those: `burst_len` only |
|---|---|---|---|---|---|---|---|---|
| 0 | 0.05 | 69 | 0 (0 %) | **0** | 0 | 69 | 36 (52 %) | 1 (1 %) |
| 0 | 0.10 | 106 | 36 (34 %) | **0** | 0 | 70 | 18 (26 %) | 1 (1 %) |
| 0 | 0.25 | 343 | 89 (26 %) | **0** | 0 | 254 | 172 (68 %) | 7 (3 %) |
| 0 | 0.40 | 555 | 199 (36 %) | **0** | 0 | 356 | 259 (73 %) | 9 (3 %) |
| 8 | 0.05 | 54 | 18 (33 %) | **0** | 0 | 36 | 30 (83 %) | 5 (14 %) |
| 8 | 0.10 | 84 | 27 (32 %) | **0** | 0 | 57 | 48 (84 %) | 7 (12 %) |
| 8 | 0.25 | 305 | 144 (47 %) | **0** | 0 | 161 | 137 (85 %) | 20 (12 %) |
| 8 | 0.40 | 645 | 315 (49 %) | **0** | 1 | 329 | 295 (90 %) | 20 (6 %) |

**Zero, in every row.** Not one repeat in 2161 was blocked by `burst_len` alone while its
accumulator was still alive and in the right slot.

The reason is structural, and it is why this closes rather than waits for a bigger sample.
**The burst reshapes only when the receiver received something new, and receiving something
new is exactly what changes the receiver's outgoing `(ack_seq, seq)` and clears every
accumulator.** One event, two consequences. So the protocol has two regimes and neither leaves
work for D4:

* **Total loss** — the receiver's frontier does not move, nothing is cleared, and
  `_build_burst` rebuilds the same chunks at the same size, so the repeat is *already*
  bit-identical. This is the deep-SNR regime Chase's 0/24-vs-5/6 win lives in, and Part 1's
  `held` arm is today's behaviour there, not D4's improvement.
* **Partial loss** — the shape moves, and the accumulators were cleared before the repeat
  arrived. D4 would hand the combiner a matching codeword for an accumulator that no longer
  exists.

The last two columns bound D4 from above even if rule 2 were removed: of the 1332 repeats the
eviction already killed, **70 (5.3 %) differ from their prior look by `burst_len` alone** —
1–3 % at rung 0, 6–14 % at rung 8 — while **26–90 % were bit-identical** and lost purely to the eviction. D4 addresses a twentieth of what rule 2 discards.

### A number in the PRD that should be read differently

C4 measured the Chase *precondition* as bytes-identical repeats: 89–94 % at rung 8, 34–84 % at
rung 0. Applying the receiver's own eviction and slot rules, the fraction of repeats Chase
could actually stack is **32–49 % at rung 8 and 0–36 % at rung 0** across FER 0.05–0.40. The
precondition C4 priced is necessary and a long way from sufficient, and the gap is the
acknowledgement-state clear — a deliberate correctness choice (`arq/link.py`: "correctness over
combining gain"), not a defect.

## Threats to validity

* **Part 1 has no fading and no rate control.** AWGN@4k, one rung, one burst size. Fading
  decorrelates the looks, which is the regime Chase is *for*, so the held-arm advantage here is
  a floor on the mechanism, not a ceiling. It does not change Part 2, which is where the
  verdict comes from.
* **Part 2's losses are independent Bernoulli.** Real losses cluster, and clustering pushes
  traffic toward the total-loss regime — where the shape is already stable. That direction
  makes D4 worth *less*, not more.
* **Part 2 models the eviction rules rather than running `AdaptiveLink`.** The three rules are
  asserted against the live object in `test_chase_burst_shape.py`, including that an unchanged
  ack signature does not clear; the model is a driver, not a paraphrase.
* **Arm `change` is deliberately synthetic.** It forces a shape change with the accumulators
  intact, which Part 2 shows the protocol never produces. That is the finding, not a flaw: the
  arm measures how much a live opportunity *would* be worth.
* The −4.5 dB row has **one seed of 40 where `change` beat `held`**, against 11 the other way
  and 28 tied. At a cliff this steep a single seed flipping is noise; it is reported rather
  than dropped.

## Reproduce

```
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  .venv/bin/python scripts/run_chase_burst_shape.py \
  --seeds 40 --looks 4 --grid 10.0 -4.0 -4.5 -5.0 -6.0 --jobs 4 --part2-seeds 12
OMP_NUM_THREADS=1 .venv/bin/python -m pytest -o addopts= scripts/tests/test_chase_burst_shape.py
```

834 s wall at `--jobs 4`. Part 1 reproduced byte-for-byte across two independent runs.

## Verdict

**Close D4.** Moving `burst_len` out of the repeated codeword would buy nothing, and its two
costs stand unpaid: carrying it once re-couples burst-end detection to the survival of one
frame — what frame v4 spent a wire break to decouple — and excluding it from M8's cache guard
puts a *wrong* announced count on the air, the defect that lost an `end_of_turn` frame on
2026-09-14.

If Chase combining is ever revisited, the lever this measurement points at is **rule 2, the
acknowledgement-state clear**, which discards 26–90 % of the repeats it evicts despite their being already
bit-identical. That is a different change with a different risk (cross-summed codewords, the
s1+s3 scenario the rule exists to prevent) and it is not proposed here.
