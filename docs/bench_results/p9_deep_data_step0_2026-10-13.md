# Deep data below −12 dB: Step 0 (2026-10-13)

Dated record; not edited after the fact. Evidence class `sim`: the crawl harness's `ccir_moderate`
with an 8 Hz dial offset, own acquisition, 128 seeds per point. The shipped decode and the DD-retry
union are judged bit-exact. Harness `scripts/run_p9_deep_data_step0.py`; rows
`results/p9_deep_data/step0_2026-10-13.json`. Step 0 of
[`prd_deep_data_2026-10-13.md`](../reference/prd_deep_data_2026-10-13.md). The falsifiers were written
in the PRD before the run.

| arm | key-down | user payload (972 − 88 bits) | floor, shipped | **floor with the DD retry** | falsifier |
|---|---|---|---|---|---|
| rung 19 as shipped (control) | 25.6 s | 34.6 bps | −11.14 | **−12.15** dB@4k | — |
| **B: rung 19 at half baud** (32-FSK, 17.1 Bd, spacing 1/T) | 42.8 s | **20.7 bps** | −14.45 | **−15.27** | passes: 3.12 dB below rung 19 (≥ 2.5 asked) |
| A: rung 16's waveform at k = 972 | 61.1 s | 14.5 bps | −12.12 | −12.85 | **fires** (≤ −13.5 asked) |

**Reading.**
* Halving the keying rate at a fixed block, code and order buys 3.12 dB, close to the 3 dB FST4's
  construction predicts, so the construction holds at k = 972 on fading.
* B carries 20.7 bps of user payload to −15.3 dB. Rung 16, today's only data path there, carries
  about 1.3 bps of payload. B is in PACTOR-4 SL1's realistic floor region (about −14 dB@4k, inferred,
  AWGN) at about 44% of SL1's 46.9 bps.
* A is dominated: 14.5 bps at −12.85 dB against rung 19's 34.6 bps at −12.15. Dropped.
* A quarter-baud B would need a 78 s key-down, over the 64 s robust frame cap.
* Not shown: B's acquisition at its depth separately (it shares rung 19's L192 preamble, and the
  floor includes acquisition misses), other channels, protosim pricing, a sky test.
