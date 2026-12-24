# Step 2: one NR LDPC family against the three shipped constructions (2026-10-11)

Dated record; not edited after the fact. Evidence class `passband-sim`: station chain (own
acquisition, the station's T/2 receiver, 8 Hz dial), 128 paired blocks per cell, `good` and
`moderate`. Harness `scripts/run_nr_family_chain.py` (branch `ws-p/nr-bg1`, which adds NR base graph
1 and TS 38.212 §7.2.2's graph rule to `fec/nr_ldpc.py`); cells in the session scratchpad
(`nr_family_cells.jsonl`, 168 cells). Programme: [review](../reference/ladder_review_2026-10-11.md),
engineered-ladder PRD step 7.

## Method

Each coherent rung flies its shipped code against the NR code at the same k and the same
transmitted length (same frame, rate, pilots, modulation, receiver, 25-iteration flooding BP):
rung 0 → BG1 r3/4 k = 1458; rungs 3/6/7/8 → BG2 r1/2 k = 972; rungs 23/24 → BG1 r1/2 k = 3888.
Known-good check first: both arms bit-exact at high SNR on rungs 0, 6, 8 and 23.
Falsifier (written before the run): the family replaces the constructions only if, on every rung, the
NR crossing on its own regime is ≤ 0.2 dB worse and its receive CPU ≤ 1.2×.

## FER ≤ 0.10 crossings, own regime (dB@4k)

| rung | regime | shipped | NR | Δ | CPU |
|---|---|---|---|---|---|
| 0 (16-QAM r3/4) | good | +16.53 | +18.06 | +1.53 | 1.18× |
| 3 (8PSK r1/2) | good | +9.37 | +9.80 | +0.43 | 1.10× |
| 23 (QPSK r1/2, n 7776) | good | +5.02 | +5.82 | +0.80 | 1.25× |
| 24 (16-QAM r1/2, n 7776) | moderate | +9.64 | +10.38 | +0.75 | 1.29× |
| 6 (8PSK r1/2) | moderate | +8.43 | +8.70 | +0.27 | 1.13× |
| 7 (QPSK r1/2) | moderate | +4.62 | +4.90 | +0.28 | 1.11× |
| 8 (BPSK r1/2) | moderate | +1.82 | +2.02 | +0.19 | 1.05× |

The other channel tells the same story (NR worse by 0.01–1.53 dB).

## Reading

**The falsifier fired: the NR family is not adopted, and step 4's code-family half is off.** Only rung
8 passes (+0.19 dB, 1.05×). The shipped constructions stay; the ladder keeps three LDPC
constructions until something better is measured.

The likeliest cause is the decoder, not the family: NR graphs carry punctured systematic columns and
degree-1 extension parity and are designed for layered (row-serial) decoding, while every arm here
ran the repo's 25-iteration flooding BP. That is a hypothesis; the test is the same harness with a
layered schedule (or more iterations at matched CPU), and it is not run. BG1 and the graph rule stay
in `fec/nr_ldpc.py` as the instrument; no rung uses BG1, and rung 22's BG2 code is bit-identical.
