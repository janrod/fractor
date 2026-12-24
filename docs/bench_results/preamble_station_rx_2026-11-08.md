# The robust preambles on the station's own receiver: L96 is free on rungs 7, 8 and 9, L48 is not (2026-11-08)

Dated record; not edited after the fact. Evidence class `passband-sim`. BACKLOG 28 (P11), after the owner's
gate of 2026-11-08 (DECISIONS). Harness `scripts/run_preamble_station_rx.py`; rows
`results/preamble_station_rx/rows_2026-11-08.json` (floor and floor − 1 dB, all three rungs) and
`rows_deep_2026-11-08.json` (floor − 2 and − 3 dB, rungs 8 and 9).

**Why it was re-measured.** The two earlier sweeps ([`per_rung_preamble_2026-09-28.md`](per_rung_preamble_2026-09-28.md),
[`preamble_rule_rerun_2026-10-11.md`](preamble_rule_rerun_2026-10-11.md)) decode random bits with the bare
split-baud `ota.receive`. That skips the timing retry and the CRC-arbitrated decision-directed retry, which
the station runs on rungs 4/7/8/9 since 2026-10-13 and which random bits can never win. The 09-28 table was
also read at the design SNRs, not today's declared floors. And the gate's absolute "FER ≤ 0.10 at the
floor" is ill-posed there: the declared floor is where L192 itself crosses 0.10.

**Method.** `run_dd_retry_surface.py`'s trial with the preamble as the arm: a real DATA frame, the crawl
surface's channel and seeding (`ccir_moderate`, one realisation per frame, 8 Hz dial, 1.0 s / 0.5 s noise),
`RungLink(rung, preamble_len=L).receive_burst`, own acquisition, the three arms on the same seed. 384 seeds
a point. Sanity first: every arm decodes +10 dB@4k, 27/27 frames.

**Decision rule, written in the harness before the run:** a shorter arm passes if its timing acquisition
holds ≥ 0.98 at the floor (the 10-11 record), if its paired losses against L192 are not significantly more
(exact one-sided McNemar, p < 0.05 fails), and if its FER at the floor is ≤ 0.10. The two deeper points
were added after the first leg showed FER ≤ 0.02 one dB under the rung 8 and 9 floors, too shallow to show
a cost.

| rung (declared floor) | SNR dB@4k | FER L48 | L96 | L192 | L48 losses vs L192, p | L96 vs L192, p |
|---|---|---|---|---|---|---|
| 7 (−11.2) | −11.2 | 0.052 | 0.008 | 0.000 | 20:0, < 0.001 | 3:0, 0.13 |
| | −12.2 | 0.117 | 0.068 | 0.049 | 44:18, 0.001 | 25:18, 0.18 |
| 8 (−3.3) | −3.3 | 0.010 | 0.005 | 0.010 | 4:4, 0.64 | 2:4, 0.89 |
| | −4.3 | 0.021 | 0.016 | 0.008 | 8:3, 0.11 | 6:3, 0.25 |
| | −5.3 | 0.089 | 0.039 | 0.068 | 32:24, 0.18 | 13:24, 0.98 |
| | −6.3 | 0.224 | 0.169 | 0.138 | 73:40, 0.001 | 57:45, 0.14 |
| 9 (−7.2) | −7.2 | 0.003 | 0.000 | 0.000 | 1:0, 0.50 | 0:0, 1.0 |
| | −8.2 | 0.005 | 0.005 | 0.005 | 2:2, 0.69 | 2:2, 0.69 |
| | −9.2 | 0.057 | 0.036 | 0.026 | 22:10, 0.025 | 14:10, 0.27 |
| | −10.2 | 0.201 | 0.128 | 0.182 | 63:56, 0.29 | 44:65, 0.98 |

* **L48 costs payload on every rung near the station receiver's own crossing**: rung 7 at the floor
  (20:0), rung 8 at −6.3 (73:40), rung 9 at −9.2 (22:10). The rule fails it on all three.
* **L96 shows no significant cost anywhere** (smallest p 0.13, ten points). The rule picks L96 on all
  three. The 09-28 key-downs: rung 7 25.56 → 21.53 s (−16%), rung 8 13.26 → 9.23 s (−30%), rung 9
  18.16 → 14.13 s (−22%).
* **The declared floors sit 1–2.5 dB above the station receiver's crossings** (L192 FER ≤ 0.01 at
  every declared floor; rung 7 below −12.2 (not reached), rungs 8 and 9 about −5.8 and −9.7 dB@4k,
  interpolated). That is the DD
  retry's known gain, left unpriced when it went default (2026-10-13). Not new, now measured beside the
  preamble; the floors themselves are not changed by this record.
* At the declared floors alone, rungs 8 and 9 could not have told L48 from L192. Sizing a preamble where
  the shipped arm decodes everything tests nothing.
