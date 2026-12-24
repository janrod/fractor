# The acquisition preamble is one constant sized for the deepest rung, and it costs the rest

**Evidence class:** `passband-sim` · `ccir_moderate`, own acquisition, **160 paired seeds**
**Harness:** scratch sweep over `SplitBaudConfig.preamble_len` with every other field held

## The question

Every split-baud rung carries the same acquisition preamble: **L192 at 24 baud, 8.0 s**. On
rung 18 that is 17% of a 45.8 s key-down. On the mid-ladder candidates measured the same day
(`mid_ladder_mary_2026-09-22.md`) it is **63% of a 13.26 s key-down** — a preamble built to
acquire at −20 dB, carried unchanged at −2 dB.

## Result: the cut is free at the top of the family and ruinous at the bottom

FER at each geometry's own operating depth, only `preamble_len` varying, paired seeds
(a seed fixes both the message and the fade, so both arms see the same channel):

| geometry | depth | L192 | L96 | L48 | L32 | L48 key-down |
|---|---|---|---|---|---|---|
| mid-200-m8 | −2 dB | 0.056 | 0.044 | **0.050** | 0.044 | **1.84×** shorter |
| rung 19 (m=32, shipped) | −11 dB | 0.087 | 0.087 | **0.094** | 0.175 | **1.31×** shorter |
| rung 17 (b50 R3, shipped) | −17 dB | 0.062 | 0.125 | **0.231** | 0.450 | 1.29× |
| rung 18 (b25 R3, shipped) | −20 dB | 0.044 | 0.212 | **0.575** | 0.700 | 1.15× |

Paired wins/losses against L192 — *short arm wins / L192 wins*, at each depth:

| | L96 | L48 | L32 |
|---|---|---|---|
| mid-200-m8 @ −2 dB | 9/7 | **9/8** | 9/7 |
| rung 19 @ −11 dB | 13/13 | **14/15** | 11/25 |
| rung 17 @ −17 dB | 8/18 | **6/33** | 6/68 |
| rung 18 @ −20 dB | 6/33 | **5/90** | 2/107 |

**At −2 and −11 dB the shorter preamble is a wash and the airtime is pure profit. At −17 and
−20 dB it collapses.** Rung 18 at L48 fails 57.5% of frames against 4.4%, losing 90 paired
seeds and winning 5.

## What it means

The constant is not wrong — **it is right for the rung it was designed on and carried
everywhere else.** Acquisition is the binding constraint at −20 dB and nowhere near binding
at −2 dB, so one preamble length cannot serve both ends of a family spanning 18 dB.

Making `preamble_len` per-rung is worth, at no measured FER cost:

* **rung 19: 25.56 s → 19.52 s**, 38.0 → 49.8 delivered bps/key-down (**1.31×**);
* **the mid-ladder candidates: 13.26 s → 7.22 s**, 73.3 → 134.6 (**1.84×**).

Rungs 16/17/18 keep L192. `ROBUST_CRAWL_RUNGS` already carries `preamble_len` per rung, so
the spec supports this today — every entry simply says 192.

## Corrections to what was said before this measurement

* **A 64-seed screen suggested the short preamble IMPROVED FER** (0.000 against 0.062 at
  −2 dB). It does not. At 160 paired seeds the difference is 9 wins to 8 — a wash. The
  screen was noise and it was quoted before it was confirmed.
* The airtime win is real and was never the doubtful part.

## What this does NOT establish

* **No ladder change is proposed.** `preamble_len` is a waveform field; changing it on a
  shipped rung changes what a peer must acquire, and rungs 16/17/18 have real-path evidence
  at L192. Owner gate.
* **Not for the 2026-09-23 flight.** Rung 19's rehearsal, its CFO tolerance table and the
  flight plan's §0 decision were all measured on the shipped L192 geometry. Changing the
  waveform hours before keying would invalidate all three.
* `ccir_moderate` only, own acquisition, one Doppler. Acquisition is the mechanism proposed
  here and it was not isolated — no acquisition-only metric was measured, only end-to-end
  FER, so "acquisition is what fails" is inference from the SNR dependence, not a direct
  observation.
* The L48/L32 boundary is measured at four depths on a 1 dB-ish grid.

## Follow-up: the boundary is the rung's own floor, not a depth

The obvious next question — *where between −11 and −17 dB does the cut stop being free?* —
has a better answer than a number, and the question was mis-framed. Rung 19's own geometry
walked down through the gap, 160 paired seeds, only `preamble_len` varying:

| preamble | −11 dB | −12 dB | −13 dB | −14 dB | −15 dB |
|---|---|---|---|---|---|
| L192 | 0.087 | 0.275 | 0.688 | 0.938 | 0.994 |
| L96 | 0.062 | 0.306 | 0.694 | 0.925 | 0.994 |
| L48 | 0.106 | 0.269 | 0.719 | 0.950 | 0.981 |

Paired against L192, L48: **14/17, 32/31, 30/35, 7/9, 3/1** — a wash at every depth. All
three lengths degrade *together*, because below about −12 dB it is the **payload** failing,
not the acquisition: rung 19 is already at FER 0.69 by −13 whatever preamble it carries.

**So there is no depth threshold.** A preamble only has to acquire where its own payload
still decodes. Rung 19's payload dies at ~−12, so L48 is sufficient for it at any SNR it can
usefully fly. Rung 17's payload survives to −17, so its preamble must too — and it does not:
L48 costs rung 17 at −15 dB already (0.069 against 0.000, paired 0/11).

That brackets **L48's own acquisition limit between −13 and −15 dB@4k**, and gives the
implementable rule: *size each rung's preamble to that rung's declared floor*, not to the
family's deepest member. It is also why the single constant was invisible for so long — it is
correct for rung 18, and rung 18 is the only rung whose floor needs it.
