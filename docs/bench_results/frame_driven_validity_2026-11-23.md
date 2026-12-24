# The frame-driven receiver's stack-sim records, re-read for validity: most of the night's verdicts rest on void runs (2026-11-23)

Dated record; not edited after the fact. Evidence class `stack-sim`. It corrects four records written the same night:
[`frame_driven_stacksim_2026-11-22.md`](frame_driven_stacksim_2026-11-22.md) (step 4, laptop),
[`frame_driven_bench_step5_2026-11-22.md`](frame_driven_bench_step5_2026-11-22.md) (its leg-B stack-sim section),
[`frame_driven_followups_2026-11-23.md`](frame_driven_followups_2026-11-23.md), and the fading half of falsifier 6,
which was reported but not recorded. Builds as there: step 4 `fae6ba1`, step 5 `51f6e09`, step 6 `4e9f83e`, main
`2f6fc66`.

## The rule the night's scorers skipped

The stack-sim protocol counts a run only with zero late blocks and zero TX underruns
([protocol](../reference/stacksim_test_protocol.md), "Scoring"); earlier records void a run on a single late block
([`incumbent_parity_2026-11-14.md`](incumbent_parity_2026-11-14.md)). The night's scorers (`fd/score.py`,
`score_mini.py`) never read either count, and the records voided only the one cell with 764 late blocks. Every run
re-read here had zero underruns; the voids are late blocks, 1 to 283 a run. On the Mac mini every wgn0 and wgnm2 run of
every arm is void, so that machine cannot carry the low-SNR cells as it stands.

## Step 4 against main (laptop)

Void: G on wgn10 s1 (4), mpg15 s1 (18), mpp10 s1 (2), wgn0 s1 (25); M on mpm10 s2 (283), mpp10 s1 (4), wgn0 s2 (17),
wgnm2 s1 (6); M2 on mpg10 s1 (5), mpg5 s1 (7), mpm10 s1 (31), mpp10 s1 (13). A cell is scored against main's valid runs.

- **Falsifier 3 still fires, and harder.** 18 valid cells, geometric-mean G/M 0.894 (recorded: 0.945 over 22).
  Per-cell fires: mpg10 s2 0.949, wgnm2 s2 0.927, mpg5 s1 0.827 (recorded 1.241, against a void M2), mpm10 s2 0.120
  (against M2; M void), wgn0 s2 0.921 (against M2; M void).
- **Falsifier 6, the deep cells, has no verdict.** G on wgnm15 s1 (764), wgnm20 s1 (43) and wgnm20 s2 (26) is void, and
  main on wgnm15 s2 (22) and wgnm20 s1 (6). The one valid G run, wgnm15 s2, delivered (1528.8 s); the one valid main
  run on wgnm20, s2, did not deliver (77 key-downs, 3588.6 s). The recorded "fires on both wgnm20
  cells" does not stand.

## Step 5 against main (Mac mini)

Void: S on mpg10 s2, wgnm2 s1/s2, mpg5 s2, mpm10 s2, mpp10 s2, wgn0 s1/s2; N on mpg15 s2, mpg5 s2, mpm10 s1/s2,
mpm15 s2, mpp10 s2, wgn0 s1/s2, wgnm2 s1/s2; N2 on wgn0 s1/s2.

- **Falsifier 3 fires on one cell.** 11 valid cells, geometric mean 1.160 (recorded 1.131 over 22); the per-cell clause
  fires on mpg10 s1, 0.679, where both main runs are valid (1965.8 and 1973.0). The two wgn0 fires (0.929, 0.932)
  do not stand: all six wgn0 runs are void, and "main repeats within 0.4%" was read between void runs.

## The span fix (leg B, seeded ×1.555, a declared 2.54 s)

Seed 1 (Mac mini): step 5 (43) and main (74) are void; step 6 is valid (638.3 s, bit-exact). Seed 2 (bench-b): all
three valid, as recorded (step 5 not delivered, step 6 662.0 s, main 673.7 s). The hypothesis holds on one valid seed,
not two. The earlier run at a declared 1.64 s (`S_legBt_s1`, 4; `N_legBt_s1`, 3; the unseeded `S_legB_s1`, 21) is void
throughout, so "a cut of up to 0.5 s costs nothing" has no stack-sim support. The bench's leg B (`RF-bench`) and the
unit test are unaffected.

## The second turnaround loss (wgn10 and mpg10 at 2.54 s)

| cell | seed | step 6 | main | step 6 / main |
|---|---|---|---|---|
| wgn10, 0.5 s | 1 | 1731.0 | 1699.6 | 1.018 |
| wgn10, 2.54 s | 1 | 1552.0 | void (7) | — |
| wgn10, 2.54 s | 2 | void (13) | 1703.6 | — |
| wgn10, 2.54 s | 3 | 1539.0 | 1707.0 | **0.902** |
| mpg10, 2.54 s | 1 | 1111.5 | 1746.5 | **0.636** |

The written check fires on the valid pairs, wgn10 s3 and mpg10 s1, but "three seeds, two machines" is one valid seed on
wgn10. The trace on wgn10 s1 compared step 6 against a void main run. The reply windows resolving 2.3–3.6 s late, and
the decode ends sitting on the declared bound, are read from step 6's own log and from the code, so they stand as the
mechanism. The size of the loss is one seed.

## Falsifier 6, fading (bench-b, step 5)

18 cells, two seeds a cell less one: `S_mf13_s1` is void (1 late block). The 17 valid runs all delivered bit-exact
(an interrupted `S_m-6_s1` was re-run to completion). Recorded in the night's report as 18 of 18.

## The Pi 5 in the loop (laptop)

Void: main on mpg10 (8) and mpm15 (5); step 5 on mpm15 (3) and wgn0 (3). One valid pair remains, wgn20: step 5 709.9,
main 666.4, 1.07. The 0.99, 2.47 and 1.03 ratios and the geometric mean of 1.28 do not stand. The worst reply slots
and decode times (read from the stations' own logs) and the harness hang are timing on a medium that fell behind, so
they stand only as hypotheses. Both builds missing the 0.5 s reply budget is read on valid wgn20 as well.

## What follows

The scorers now have to read `late_blocks` and `tx_underruns` before a ratio is printed. The void runs re-run on the
bench-b (zero late blocks on 28 of its 30 runs tonight): the seeded wgn10 pairs and leg-B seed 1, tagged `_r`.
