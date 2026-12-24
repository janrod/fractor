# A5: the declared turnaround on the bench, F1–F3 (2026-10-18)

Dated record; not edited after the fact. Evidence class `RF-bench`. Falsifiers from
[`prd_a5_measured_turnaround_2026-10-06.md`](../reference/prd_a5_measured_turnaround_2026-10-06.md), written before
the build. IC-7300 responder (laptop) and FTX-1F initiator (bench-b), dummy loads at 28.580 MHz, ~5 W each,
FTX-1F `--tx-peak 0.066`, both `--doppler 0.05`; one 60 kB message per session, DATA on rung 0. Session 120 (A)
without the flag; 121 (B0) with `--declare-turnaround` on fresh history files (a reset history; under 10 turns it
declares nothing); 122 (B) with the same flag and files. Every session delivered, 32 key-downs a side,
0 retransmits. Logs: `~/fractor-bench-data/2026-10-18b_bench/s120…s122`.

| | A: replies over 0.5 s | A: latency median / p90 | B: declared | B: over the adopted 0.94 s | B: latency median / p90 | median cycle A → B |
|---|---|---|---|---|---|---|
| FTX-1F (initiator) | 21 / 31 | 0.915 / 0.935 s | 0.94 s | 1 / 31 (0.9435 s) | 0.916 / 0.938 s | 5.631 → 5.636 s |
| IC-7300 (responder) | 1 / 32 | 0.358 / 0.372 s | 0.39 s | 0 / 32 | 0.351 / 0.375 s | 5.623 → 5.626 s |

* **F1 passes:** turns over the slot fall from 21 of 31 to 1 of 31, timeouts and retransmits 0 in both arms.
* **F2 passes:** the median cycle grows 5 ms against a declared increase of 0.44 s.
* **F3 passes:** the reset history's declarations (0.94 / 0.39 s) sit within 0.3% / 4% of the next session's
  measured p90.

Two observations outside the rule:
* On this bench the lateness cost nothing: arm A's 21 late replies drew no timeout or retransmit (the listen guard
  absorbed them) and the cycle is the same in both arms. The flag makes the slot honest; it buys no goodput here.
* The FTX-1F's reply latency is bimodal, 0.35 s on about one turn in four and 0.91 s otherwise (its CAT keying).
* A logging defect: the station's `timing` record reads `slot_s` once before CONNECT (`station_v0_03.py:2156`), so
  it logs each station's own declaration, not the value the pair adopts (`arq/turn.py:2465`).
