# R-eq follow-up: the long-delay fit as a fallback on rungs 3, 6 and 22 (2026-10-15)

Dated record; not edited after the fact. Owner decision 2026-10-15 (`DECISIONS.md`): research the
long-delay fit as a fallback, Step 0 first. Falsifier written before the run in
[`prd_req_fallback_2026-10-15.md`](../reference/prd_req_fallback_2026-10-15.md) §3. Evidence class
`passband-sim`. Rows `results/top_rung_2026-10-14/req_fallback.jsonl` (git-ignored).

## What was measured

`scripts/run_req_fallback.py`, the station's T/2 receiver. Every block is decoded on the same audio by
two receivers:
* **shipped**: the 6 ms fit, as today;
* **plain**: the fit off, R-eq's `DDOFF` receiver; the equalizer window stays at its shipped
  half-width.

The **fallback** is plain first, then shipped on a failure. It succeeds if either does, and its CPU
is plain's plus shipped's on plain's failures (`time.process_time`, one thread, the laptop). Channels:
* `good` and `moderate` through `chain_audio`, 256 blocks on the campaign seeds: rungs 3 and 6 at
  +4…+16 dB, rung 22 at −6…+4 dB;
* R-eq's delay set, two equal paths 2.8 / 4.2 / 6 ms apart, 64 blocks at +20 / +30 dB.

58 cells, about 45 minutes on 8 cores.

**Known-good:** all 36 shipped cells that overlap step 5's T/2 arm reproduce its decoded counts block
for block ([`top_rows_t2_2026-10-15.md`](top_rows_t2_2026-10-15.md)).

## Crossings (FER ≤ 0.10, dB@4k) and CPU near the floor

| rung | channel | shipped | plain | fallback | paired plain won / shipped won | fallback CPU / shipped |
|---|---|---|---|---|---|---|
| 3 | **`good`** (own) | +9.09 | +9.14 | +9.04 | 9 / 4 | **1.51×** |
| 3 | `moderate` | +8.72 | +8.72 | +8.67 | 5 / 6 | 1.60× |
| 6 | `good` | +9.57 | +9.38 | +9.38 | 15 / 2 | **1.53×** |
| 6 | **`moderate`** (own) | +8.65 | +8.58 | +8.58 | 15 / 5 | **1.83×** |
| 22 | `good` | −1.09 | −1.51 | −1.51 | 48 / 0 | 1.33× |
| 22 | **`moderate`** (own) | −2.21 | −2.82 | −2.82 | 55 / 0 | 1.23× |

The CPU column is the median, over the cells within ±2 dB of the declared floor, of the fallback's CPU
divided by the shipped receiver's. Across these cells plain alone costs 0.83–1.08× shipped on rungs 3
and 6, and 0.64–0.70× on rung 22.

## The delay set (FER, 64 blocks)

| rung | delay | +20 dB shipped / plain / fallback | +30 dB shipped / plain / fallback | fallback CPU / shipped |
|---|---|---|---|---|
| 3 | 2.8 ms | 0.031 / 0.438 / 0.031 | 0.000 / 0.391 / 0.000 | |
| 3 | 4.2 ms | 0.031 / 0.469 / 0.031 | 0.031 / 0.406 / 0.031 | median 3.78× |
| 3 | 6 ms | 0.125 / 0.484 / 0.125 | 0.078 / 0.422 / 0.078 | |
| 6 | 2.8 ms | 0.000 / 0.609 / 0.000 | 0.000 / 0.547 / 0.000 | |
| 6 | 4.2 ms | 0.000 / 0.625 / 0.000 | 0.000 / 0.547 / 0.000 | median 7.16× |
| 6 | 6 ms | 0.000 / 0.625 / 0.000 | 0.000 / 0.562 / 0.000 | |
| 22 | 2.8 ms | 0.016 / 0.016 / 0.016 | 0.000 / 0.000 / 0.000 | |
| 22 | 4.2 ms | 0.016 / 0.031 / 0.016 | 0.000 / 0.062 / 0.000 | median 1.18× |
| 22 | 6 ms | 0.016 / 0.016 / 0.016 | 0.000 / 0.000 / 0.000 | |

## Verdict against the falsifier as written

* **(1) Crossings hold.** On each rung's own regime and on `good`, the fallback is within 0.2 dB of the
  better single receiver: it is never worse, and at most 0.05 dB better.
* **(2) The delay cells hold.** The fallback equals the shipped fit in every cell.
* **(3) CPU fails.** Rungs 3 and 6 read 1.51–1.83× near the floor against the 1.5× bound; rung 22
  reads 1.23–1.33×.

**Parked; the shipped fit stays.** The PRD's reported-not-gated figure is the CPU on the delay set:
3.78× on rung 3 and 7.16× on rung 6. This is the price a dispersive path would charge a Pi under a
plain-first receiver.

## What the run also shows

* **On the T/2 receiver the fit costs rungs 3 and 6 nothing on calm paths.** Rung 3 on `good` reads
  +9.09 with the fit and +9.14 without (4 / 9 paired). Step 5's 0.76 dB (+10.05 against +9.29) was
  measured on the bare receiver. The bare chain row is stale; the receiver that flies is not hurt.
  Nothing on rungs 3 and 6 is left for a fallback to recover, and the CPU bound is what it hits.
* **On rung 22 the fit costs 0.42 dB on `good` and 0.61 dB on its own regime, one-sidedly.** Plain
  wins 48 / 0 and 55 / 0 paired blocks. On the delay set it buys rung 22 only 5 of 384 blocks, all at
  4.2 ms. At 6 ms the plain receiver decodes rung 22 on its shipped equalizer window alone; R-eq never
  measured rung 22 without the fit ([`req_6ms_2026-10-12.md`](req_6ms_2026-10-12.md) has no
  fit-off cell for it).
  On these numbers a rung-22-only fallback passes all three criteria. Turning the fit off on rung 22
  fails (2): 4.2 ms at +30 dB reads 0.062 against 0.000. That subset was chosen after seeing the data,
  so it is an observation, not a proposal. It would need its own falsifier and a fresh run on new
  seeds.
