# The mid-ladder hole: 198 bps at −2 dB and 99 at −7, and the preamble is now the cost

**Evidence class:** `passband-sim` · `ccir_moderate`, own acquisition, 96 paired seeds
**Harness:** `scripts/run_deep_mary_rungs.py --family mid` · raw: `results/mid_mary.json`

## The gap this attacks

The shape table (CLAUDE.md, generated) says the ladder's largest remaining defect is not its
floor or its peak but a cliff at +2 dB@4k:

    +4 dB   rung 4    1434 bps delivered
    +2 dB   rung 8     669
     0 dB   rung 19     57      <- a 25x drop across two dB

VARA delivers 180–600 bps through that decade. Rung 19 (2026-09-22) lifted it from 15 bps to
57, which is 3.7× and still an order of magnitude short.

Unlike the deep end, this direction asks for **shorter** symbols as the rate rises — and the
deep-end sweep found short symbols are the side that works.

## Result

Every arm is the shipped split-baud structure with `message_len` 972 and the standard L192
24-baud preamble; only the payload's rate and order vary. Sanity first: all four arms
FER 0.000 at +10 dB@4k. Floors at the ladder's FER ≤ 0.10 gate, 96 paired seeds:

| arm | m | baud | rate | floor | Eb/N0 | key-down |
|---|---|---|---|---|---|---|
| mid-200-m4 | 4 | 307.7 | 203.45 bps | **+0.0 dB** | 12.94 | 13.14 s |
| **mid-200-m8** | 8 | 200.0 | **198.37 bps** | **−2.0 dB** | 11.05 | 13.26 s |
| **mid-100-m8** | 8 | 100.0 | **99.18 bps** | **−7.0 dB** | 9.06 | 18.16 s |
| mid-100-m16 | 16 | 75.5 | 99.81 bps | −7.0 dB | 9.03 | 18.10 s |

Against rung 19's 56.51 bps at −11.0 dB, at the SNRs where each is the better choice:
**3.5× at −2 dB and 1.7× at −7 dB.** Two arms were dropped before measuring by the geometry
leg's Nyquist check (`mid-200-m16` at 2667 Hz, `mid-400-m4` at 2286, against fs/2 = 2000):
the comb starts at f0 ≈ 300 Hz, so the usable span at fs = 4000 is ~1700 Hz, not the 2648 the
band allows. Raising fs is a real option at these rates and was not taken here.

## The family's efficiency is U-shaped

Collecting every `--family` measured on 2026-09-22, as Eb/N0 at each arm's own floor:

| rate | best Eb/N0 | best order |
|---|---|---|
| 4.13 bps | 10.86 | **m=2** |
| 6.78 bps | 9.71 | m=8/16 |
| 13.96 bps | **7.57** | m=16/32/64 |
| 56.51 bps (rung 19, shipped) | **7.50** | m=32 |
| 99.18 bps | 9.06 | m=8/16 |
| 198.37 bps | 11.05 | m=8 |

**The split-baud M-ary family has an efficiency optimum around 14–56 bps and degrades in both
directions**, by 3.4 dB going down to 4 bps and 3.6 dB going up to 200. The optimum order
falls with the rate at the deep end (m=2 wins at 4 bps) and also falls with the rate at the
fast end (m=8 beats m=16 at 200 bps, and m=4 fails entirely).

**Partly explained 2026-09-23: the high-rate side is mostly frequency selectivity.** The
valid test is the SAME arm across channels — comparing `mid-200-m8` against `mid-100-m8` at a
fixed SNR is not a comb comparison, because they are different rates and so different Eb/N0.
Held rate, 128 paired seeds:

| arm | comb span | flat (0 ms) floor | moderate (1 ms) floor | selectivity cost |
|---|---|---|---|---|
| `mid-200-m8` | 1400 Hz | −4 dB | −2 dB | **2.00 dB** |
| `mid-100-m8` | 700 Hz | −6 dB (FER 0.016) | −6 dB (0.000) | none measurable |

The wide comb pays; the narrow one does not — the signature of a comb spanning more than the
~160 Hz coherence bandwidth at 1 ms. That accounts for **2.00 of `mid-200-m8`'s 3.55 dB**
deficit against the 7.50 dB optimum, leaving **~1.55 dB unexplained**.

AWGN is error-free for both arms throughout, so nothing here is a detector limit.

The low-rate side remains open: coherence time was tested and falsified
(`deep_mary_rungs_2026-09-22.md`), and what is left there is an order × rate interaction with
no mechanism. This is a measurement, not a law.

## What now costs the most: the preamble

Every arm here carries the L192 24-baud acquisition preamble, which is **8.3 s** — designed
to acquire at −20 dB on the deep crawl rungs, and used unchanged at −2 dB.

| | key-down | delivered bps/key-down |
|---|---|---|
| rung 19 (shipped) | 25.56 s | 38.0 |
| mid-100-m8 | 18.16 s | 53.5 |
| mid-200-m8 | 13.26 s | 73.3 |
| mid-200-m8, preamble 4.0 s | 8.96 s | **108.5** |
| mid-200-m8, preamble 2.0 s | 6.96 s | **139.7** |

**The preamble is 63% of `mid-200-m8`'s key-down.** Shortening it is worth more than anything
else measured here — but it is a waveform change with its own gate, and the number that
decides it is the acquisition's own floor as a function of `preamble_len` and `pre_baud`,
which is not measured. The arithmetic above is what it would be worth, not what it costs.

## What this does NOT establish

* **No ladder change is proposed.** These are candidate geometries, not rungs. Appending one
  needs an owner gate, a selection review, and the `--26 dB` occupied width measured (none of
  these arms has one; the Nyquist check is not a bandwidth measurement).
* `passband-sim` on `ccir_moderate` only, own acquisition, no AWGN or `good` column.
* Floors are read on a 1 dB grid at FER ≤ 0.10, so "−2.0" means "clears at −2, not at −4"
  (the grid skipped −3).
* ~~`mid-200-m4`'s failure is a null across −2…−10 and is not explained.~~ **Resolved
  2026-09-23: it was not a null.** Its floor is **+0.0 dB**, and the sweep grid started at
  −2, so the arm never had a chance to clear the gate anywhere it was measured. m=8 is
  **1.89 dB** better than m=4 at the same rate (11.05 against 12.94 dB Eb/N0), which is the
  ordinary M-ary ordering on this side of the curve, not an anomaly. The lesson is the
  measurement's, not the waveform's: **before calling an arm a null, check the grid reached
  its floor.**
