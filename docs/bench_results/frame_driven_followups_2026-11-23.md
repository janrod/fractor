# The frame-driven receiver, the night's follow-ups: the span fix replicated, a seeded turnaround, the Pi 5 in the loop (2026-11-23)

> Superseded in part 2026-11-23: its stack-sim verdicts counted runs with late blocks, which the protocol voids; re-read in [`frame_driven_validity_2026-11-23.md`](frame_driven_validity_2026-11-23.md).

Dated record; not edited after the fact. Evidence class `stack-sim` throughout. It follows
[`frame_driven_bench_step5_2026-11-22.md`](frame_driven_bench_step5_2026-11-22.md) (leg B and the span fix) and
[`frame_driven_stacksim_2026-11-22.md`](frame_driven_stacksim_2026-11-22.md) (step 4 on the laptop). Builds: step 5
`51f6e09` (Mac mini tree `efd6074`, identical), step 6 `4e9f83e` (the span fix), main `2f6fc66`. Drivers in
`~/fractor-bench-data/2026-11-22_bench/fd/`.

## 1. The span fix, a second seed (bench-b)

The leg-B cell (−8 dB@4k forward, −10.5 dB@4k reply, 3 kB) with both stations' reply-latency histories seeded from
the FTX-1F station's file scaled ×1.555, so the pair declares 2.54 s as the bench did. The hypothesis was written
before seed 1 (step 5 loses its replies, step 6 and main do not).

| arm | seed 1 (Mac mini) | seed 2 (bench-b) |
|---|---|---|
| step 5 | 1402.2 s, 36 key-downs | **not delivered**, 1486.9 s (cap), 34 key-downs |
| step 6 | 638.3 s, 21 key-downs | 662.0 s, 23 key-downs |
| main | 648.1 s, 21 key-downs | 673.7 s, 21 key-downs |

Holds on both seeds.

## 2. Falsifier 3 on step 5, with main run twice (Mac mini)

Step 5 against main over the 22 regular cells (10 kB, two seeds, goodput to delivery): all bit-exact, geometric mean
1.131. Main was run once a cell, then a second time on the three cells where the per-cell clause fired:

| cell | seed | step 5 | main | main again | step 5 / lower main |
|---|---|---|---|---|---|
| mpg10 | 1 | 1335.5 | 1965.8 | 1973.0 | 0.679 |
| wgn0 | 1 | 361.5 | 389.5 | 389.0 | 0.929 |
| wgn0 | 2 | 359.2 | 385.6 | 386.5 | 0.932 |

Main repeats itself within 0.4%, so the three losses are the build's, not main's spread: **falsifier 3 fires** on its
per-cell clause (the mean clause holds). wgn0 (−1.25 dB@4k) also fell 7% on step 4 (laptop, seed 2). In mpg10 s1 the
two builds keyed the same first two bursts; step 5 then lost 3 of 38 data frames, over-rated once (rung 12) and
delivered in 59.9 s against 40.7 s. Not traced.

## 3. A regular cell at the bench's turnaround (bench-b)

Every stack-sim campaign before tonight ran at a declared 0.5 s turnaround (the stations start with empty histories);
the bench declares 1.6–2.6 s. Written before the run: another turnaround-dependent defect shows if step 6 falls more
than 5% below main on either cell. Seed 1, 10 kB, goodput to delivery:

| cell | declared | main | step 6 | step 6 / main |
|---|---|---|---|---|
| wgn10 | 0.5 s | 1699.6 | 1731.0 | 1.018 |
| wgn10 | 2.54 s | 1702.5 | 1552.0 | **0.912** |
| mpg10 | 2.54 s | 1746.5 | 1111.5 | **0.636** |

It fires on both cells. Seeds 2 (Mac mini) and 3 (bench-b) of wgn10 at 2.54 s, added after: main 1703.6 and 1707.0,
step 6 1553.5 and 1539.0 (0.912, 0.902). On wgn10 the turnaround costs main nothing and step 6 9–10% on three seeds:
a second turnaround-dependent loss in the frame-driven loop. Traced on seed 1: the two builds key the same rungs and
hear the same frames, but step 6 resolves three of its five reply windows 2.3–3.6 s later (4.53 against 2.27 s,
3.34 against 0.93 s, 5.72 against 2.16 s). Its expected and shape decodes still run at the declared bound plus the
reply's length (`4e9f83e` opened the spans at the window's start but left their ends on the bound), so a reply that
began 0.3–0.6 s in is heard about 2 s after it ended; main decodes as the frame ends. A remedy needs a
window-relative estimate of the reply's start that the receiver owns (the detected ACK's RFC 6298 estimator is fed
only when its reply-sized search is armed, and with span-relative samples). mpg10 s1 is the cell of §2, where step 5
already lost 32% at 0.5 s, so that row does not separate the two causes (one seed).

## 4. The Pi 5 in the loop (laptop runner, medium and initiator; the responder on the CM5)

The B station on the ClockworkPi CM5 (Debian 12, Hamlib 4.7.2 built into `/usr/local`), over the runner's ssh tunnel;
10 kB, seed 1; both ends the same build. Goodput to delivery:

| cell | step 5 | main | step 5 / main | step 5 worst reply slot | main worst reply slot |
|---|---|---|---|---|---|
| wgn20 | 709.9 (112.7 s) | 666.4 (120.0 s) | 1.07 | 11.74 s | 21.82 s |
| mpg10 | 578.0 (138.4 s) | 585.7 (136.6 s) | 0.99 | 2.50 s | 113.57 s |
| mpm15 | 632.5 (126.5 s) | 255.8 (312.7 s) | 2.47 | 6.16 s | 6.92 s |
| wgn0 | 271.2 (295.0 s) | 263.0 (304.1 s) | 1.03 | 1.90 s | 2.52 s |

- Every run bit-exact. The geometric mean of step 5 / main over the four cells is 1.28; without mpm15, 1.03. Neither build keeps the 0.5 s reply budget on the Pi: most replies run 0.6–2.5 s late on both.
  The longest decodes are main's (81.1 s at mpg10, 26.2 s at mpm15, 11.8 s at wgn20) against step 5's 11.2, 1.8 and
  5.3 s.
- **A harness defect, untraced:** 5 of the 8 runs waited to the runner's 1800 s cap after both stations had left
  the medium (step 5 on wgn20, mpg10 and mpm15; main on mpm15 and wgn0). The laptop's ssh to the Pi kept a forwarded
  connection to the medium in FIN_WAIT_2. It costs wall time only (the scores read delivery). The adaptation scorer counted 12 of 21 frames lost on
  step 5's wgn20 run where the responder decoded all 21 (the rung-0 burst logged a NaN SNR): an instrument question.
