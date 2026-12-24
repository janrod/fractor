# The robust floors re-declaration priced with the full candidate surface (2026-10-13)

Dated record; not edited after the fact. Evidence class `sim` (protosim). Harness
`scripts/run_dd_candidate_protosim.py`; rows `results/dd_floors/candidate_2026-10-13.json`.
* The candidate surface is the retry's rows for rungs 16/19/20/21 on all five crawl channels
  ([`dd_crawl_rows_2026-10-13.md`](dd_crawl_rows_2026-10-13.md)).
* This **supersedes the `moderate`-rows-only verdict** of
  [`mirror_release_refined_2026-10-13.md`](mirror_release_refined_2026-10-13.md) on the
  re-declaration.
* The refined mirror release is in every arm.

**Arms** (16 paired seeds):
* `today`: the committed surface;
* `flag`: candidate fate with today's belief (`--robust-dd-retry` on);
* `full`: candidate fate and belief, with the floors of 16/19/20/21 at their `moderate` crossings.

**Falsifier, written before the run:** `full` against `flag` ≥ 5% faster in ≥ 2 deep cells, none
< 0.95×. **Falsified** by one cell.

| scenario | flag / today | full / flag |
|---|---|---|
| standing matrix (8) | 1.000 each | 1.000; −15 robust 1.092; fade+6→0 1.044 |
| `moderate` −12 / −10 / −8 / −5 / −3 dB, 3 kB | **1.338** / 1.000 / 1.076 / 1.000 / 1.079 | 0.980 / 1.066 / 1.080 / 1.120 / 1.001 |
| `good` −12 / −10 / −8 / −5 / −3 | **1.256** / 1.058 / 1.029 / 1.048 / 1.084 | 1.039 / **0.935** / 1.080 / 1.064 / 1.000 |
| `poor` −12 / −10 / −8 / −5 / −3 | **1.229** / 1.000 / 1.102 / 1.000 / 1.115 | 1.000 / 1.016 / 1.080 / 1.022 / 1.004 |

Every cell delivered 16/16, except `good` −12 dB `today` at 15/16. 0 violations in every arm.

**Reading.**
* **The flag is never worse, on any channel**, and gives +23–34% at −12 dB on all three channels.
  This is the case for call #1's first half.
* The re-declaration adds 4–12% in 8 of 15 deep cells and costs 6.5% in one: `good` −10 dB.
* Hypothesis, untraced: the floors are re-declared from `moderate` crossings, but on `good` rung 21's
  candidate crossing is −6.97 dB, not −9.9. With the Doppler unknown the controller prices on
  `moderate` and flies rung 21 into slow-fade outages at −10 dB. That belief-versus-channel mismatch
  exists in the shipped controller already; the re-declaration moves where it bites.
* As pre-registered, the re-declaration is not proposed. The flag is.
