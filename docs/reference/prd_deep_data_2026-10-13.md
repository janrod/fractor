# PRD — user data below −12 dB (BACKLOG P9, owner direction 2026-10-13)

**Status: Step 0 done 2026-10-13 — option B passes, A fires; a new rung (B) awaits the owner gate.
No rung, default or wire format has changed.** Owner decision 2026-10-13 (`DECISIONS.md`): "research PRD first". A new rung or a
wire change returns to the owner with its measurement.

## 1. The problem, measured

A robust-established session below rung 19's reach cannot move data.
* With the DD retry, rung 19 is the deepest rung with a 972-bit block: FER ≤ 0.10 from −12.4 dB@4k
  on `moderate`, carrying 34.6 bps of user payload after its 88-bit header + CRC, preamble and
  silence.
* Below it only rungs 16/17/18 remain. Their 96-bit block is 88 bits of header + CRC and one payload
  byte: about 0.9 / 0.45 / 0.17 bps of user payload.
* In protosim a robust session at −15…−20 dB never moved 600 B in 3 h
  ([`mirror_lock_2026-10-12.md`](../bench_results/mirror_lock_2026-10-12.md)).

The user-payload rate falls about 40× across 2 dB.

## 2. Research — what the incumbents carry there

[`prior_art_phy.md`](prior_art_phy.md) §1 (the yardstick) and §12.1 (PACTOR-4's claims):

| incumbent | user rate | threshold dB@4k | channel / criterion |
|---|---|---|---|
| PACTOR-4 SL1 (2-tone chirp DBPSK, K = 9 r1/2) | 46.9 bps | realistically about −14 (§12.1; the published −20 is impossible) | AWGN, inferred |
| STANAG 4415 (4-ary Walsh) | 75 bps | −10.3 (spec) / −12.9 (vendor) | AWGN, BER 1e-3 |
| Mercury DATAC15 (3 carriers, LDPC r1/3) | 68 bps | −10.75 AWGN; −5.25 on 1 Hz / 2 ms (81%) | 90% delivery |
| FST4-60 | 1.49 bps | −30.1 | AWGN, 50% decode |

The incumbents keep tens of bps to about −14 dB with blocks of hundreds of bits. None carries a
data frame that is 92% header. FST4's construction (§3, P9) holds Eb/N0 flat by changing only the
keying rate at a fixed block and code.

## 3. Options

| | what | baseline copied | cost |
|---|---|---|---|
| B | **A k = 972 rung below 19: rung 19's 32-FSK at half the baud**, spacing tracking (42.8 s key-down, 20.7 bps of payload) | FST4 / P9: only the keying rate changes | a new rung (`rate_idx` append, the ladder's wire field); its own floor, chain rows, selection |
| A | **Rung 16's waveform at k = 972** (61.1 s key-down, 14.5 bps of payload) | PACTOR-4 SL1-class binary waveform with a long block | a new rung, as B; near the 64 s cap |
| C | **A compact header on the 96-bit robust data frame** (for example 40 bits of header + CRC instead of 88, so 56 payload bits per frame) | ARDOP/VARA short frame types | a wire change, fits the v5 bundle (W-frz); multiplies 16/17/18's payload rate about 7× but leaves them at single-digit bps |

## 4. Step 0 and its falsifiers, written 2026-10-13 before the run

Step 0 (`scripts/run_p9_deep_data_step0.py`, `sim`): the crawl harness's `moderate` channel, own
acquisition, 128 paired seeds, the shipped receiver and the shipped ∪ DD-retry union, judged
bit-exact.
* **B passes** if its union floor is ≥ 2.5 dB below rung 19's. Halving the keying rate should buy
  about 3 dB at a fixed block and code; less than 2.5 says the construction does not hold at k = 972
  on fading.
* **A passes** if its union floor is at or below −13.5 dB.
* **C** needs no Step 0; it is arithmetic on the frame layout.

## 5. Evidence log

* 2026-10-13: PRD written; Step 0 run ([record](../bench_results/p9_deep_data_step0_2026-10-13.md)).
  **B passes**: rung 19 at half baud reaches −15.27 dB with the DD retry, 3.12 dB below rung 19, at
  20.7 bps of user payload. **A fires**: −12.85 dB, dominated by rung 19. Next, for the owner: B as a
  new rung (an appended `rate_idx`, its own floor and chain/crawl rows, a protosim price, a sky test).
  C stays in the v5 bundle.
* 2026-10-14: owner gate, build B as rung 26 (`DECISIONS.md`). **The landing falsifier, written before the
  measurement and the price**: with its crawl-surface rows measured on all five channels (the
  surface harness, as every robust row), rung 26 lands only if protosim on today's ladder, with it
  added:
  * delivers robust 3 kB sessions at −13 / −14 / −15 / −16 dB on `moderate` ≥ 1.5× faster (median
    over 16 seeds) in at least two of those cells;
  * puts no standing-matrix, deep-fade or deep-robust scenario below 0.95×;
  * has zero invariant violations.

  Otherwise it stays a measured option off the ladder.
