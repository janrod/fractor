# The on-air validation table, regenerated from evidence

> **Superseded 2026-09-27 by [`corpus_redecode_per_frame_2026-09-27.md`](corpus_redecode_per_frame_2026-09-27.md)**: this table scored one acquisition per block and did not check the keyed window lay inside the recording. Its rates, "19 blocks fell outside a recording" (47), rung 19 "the exception at +0.8" (it decoded at −13.0) and rung 9 "0/10" (0/9) all moved.

**Evidence class:** `real-HF`, aggregated over **63 keyed sessions** by
`scripts/validation_table.py` from the per-session `decodes.json` written by
`scripts/decode_sounding_session.py`. Generated, never hand-written.

## Why it was rebuilt

The session manifest has always recorded the *transmission* in detail — rung, commanded
power, measured watts, ALC, SWR, key-on and key-off to the millisecond — and the
*reception* not at all. Decode outcomes existed only as terminal text, so the campaign's
headline results could not be regenerated from `results/`. On 2026-09-23 the table was
rebuilt by grepping 40 saved logs, which took an hour and still reported two rungs as
having zero decodes because the session that proved them was not among the files to hand.

## The table

| rung | name | bps | floor | decoded/attempted | rate | deepest | margin | receivers |
|---|---|---|---|---|---|---|---|---|
| 0 | turbo-good-16qam-r34 | 4628.6 | +12.0 | 0/24 | 0% | — | — | 0 |
| 1 | turbo-good-16qam-r35 | 3620.1 | +16.0 | 0/9 | 0% | — | — | 0 |
| 2 | turbo-good-16qam | 3085.7 | +12.0 | 0/19 | 0% | — | — | 0 |
| 3 | turbo-good-8psk | 2417.9 | +6.0 | 0/13 | 0% | — | — | 0 |
| 4 | turbo-good-qpsk | 1653.1 | +3.0 | 0/48 | 0% | — | — | 0 |
| 5 | turbo-16qam | 2297.9 | +12.0 | 0/9 | 0% | — | — | 0 |
| 6 | turbo-8psk | 1820.2 | +8.0 | 0/19 | 0% | — | — | 0 |
| **7** | turbo-qpsk | 1268.9 | +2.0 | **4/40** | 10% | NaN by design | — | 2 |
| **8** | turbo-bpsk | 669.4 | +0.0 | **1/88** | 1% | NaN by design | — | 1 |
| 9 | floor-6.0bps | 6.0 | −18.0 | **0/10** | 0% | — | — | 0 |
| **16** | robust-crawl-establish | 15.4 | −11.0 | **58/244** | 24% | **−16.4** | **−5.4** | 12 |
| **17** | robust-crawl-deep | 5.1 | −17.0 | **5/28** | 18% | **−18.4** | **−1.4** | 4 |
| **18** | robust-crawl-hold | 2.6 | −20.0 | **8/27** | 30% | −19.5 | +0.5 | 5 |
| **19** | robust-mid-57bps | 56.5 | −11.0 | **25/178** | 14% | −10.2 | +0.8 | 5 |
| **20** | robust-mid-198bps | 198.4 | −2.0 | **2/16** | 12% | −6.3 | **−4.3** | 2 |
| **21** | robust-mid-99bps | 99.2 | −7.0 | **3/19** | 16% | −6.8 | +0.2 | 2 |

Rungs 10–15 have never been keyed at all. `mid-100-m8` and `mid-200-m8` (P6b's swept arms,
flown before they became rungs 20/21) each read 1/4.

## What the regeneration changed

* **Rung 16's deepest decode is −16.4 dB@4k, 5.4 dB below its declared floor** — deeper
  than the 3.7 dB recorded in `CLAUDE.md` A2. It comes from `20260923T001042Z` at daegu
  **at 0.8 W**, a drive-ladder block. Sub-watt is a legitimate way to reach a floor: less
  power means less received SNR, which is the point of the ladder.
* **Decode *rates* are computable for the first time.** The old table counted decodes with
  no denominator, so "46 decodes" could not be read as reliability. Rung 16 is 24% and
  rung 19 is 14% across every session and distance pooled — not a reliability figure for
  any one path, but the first honest denominator the campaign has had.
* **Rung 9's failures are now evidence.** It reads 0/10 rather than being absent, which is
  the difference between "unproven" and "untested". Two complete 170 s key-downs are in
  that count.
* **Roster attrition is quantified: 39 of 301 receiver-sessions (13%) captured nothing**,
  and 19 blocks fell outside a recording. Previously invisible, because a receiver that
  wrote no file simply did not appear.
* **Three rungs have decoded below their declared floors** — 16 (−5.4), 17 (−1.4) and
  20 (−4.3) — reproducing the conservative-floor finding on a much larger sample. Rung 19
  remains the exception at +0.8, consistent with the open question about whether its
  −11.0 is optimistic.

Rung 17's −18.4 dB is **not** a change of sign: the 2026-09-21 first-ionospheric record
already had it 1.2 dB below floor. `CLAUDE.md` A2's −12.8/+2.2 figure is the New Zealand
session specifically, not the deepest ever recorded.

## Reading rules the generator enforces

* A block counts as attempted only if a receiver captured it — roughly half of any
  KiwiSDR roster fails, and that is evidence about the roster, not the rung.
* `snr4k_inburst_db` is meaningful only on a decode; on a failed block it reads the band.
  "Deepest" is therefore computed over decodes alone.
* It is NaN by design on the coherent rungs, whose evidence is bit-exact recovery rather
  than a level — hence decode counts with no depth for rungs 7 and 8.

Six tests in `scripts/tests/test_validation_table.py` pin each of the three ways the
hand-built ancestor lied, plus the empty-tree case (which must fail loudly rather than
print a table of zeros that reads as "nothing works").
