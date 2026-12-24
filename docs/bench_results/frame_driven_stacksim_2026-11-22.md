# The frame-driven receiver, step 4, on stack-sim: falsifiers 3, 5 and 6 fire (2026-11-22)

> Superseded in part 2026-11-23: its stack-sim verdicts counted runs with late blocks, which the protocol voids; re-read in [`frame_driven_validity_2026-11-23.md`](frame_driven_validity_2026-11-23.md).

Dated record; not edited after the fact. Evidence class `stack-sim` (the laptop, M2 Max, one lane; the real stations at
their defaults, a simulated channel). Falsifiers 3, 5 and 6 of
[`prd_frame_driven_receiver_2026-11-22.md`](../reference/prd_frame_driven_receiver_2026-11-22.md) §5, written before
the build. Arms: G = `rx/frame-driven-step4` @ `fae6ba1` (the frame-driven receiver through step 4), M = main
`2f6fc66`, M2 = main again the same day (main's own spread, falsifier 3's comparator). Cells in dB@3k (the medium
takes dB@4k = −1.25), 10 kB, deep cells 3 kB; two seeds. Driver and scorer: `~/fractor-bench-data/2026-11-22_bench/fd/`
(`campaign.zsh`, `score.py`, `ARM=G`). Step 5 (`51f6e09`) is measured against main on the Mac mini, a separate
record.

## The regular cells

| cell | seed | G bps | M bps | M2 bps | G/M | G/min(M, M2) | G cpu/s | M cpu/s |
|---|---|---|---|---|---|---|---|---|
| wgn20 | 1 | 3082.0 | 3113.9 | 3132.7 | 0.990 | 0.990 | 0.608 | 0.618 |
| wgn20 | 2 | 3077.0 | 3129.0 | 3109.8 | 0.983 | 0.989 | 0.605 | 0.648 |
| mpg10 | 1 | 1716.2 | 1757.0 | 1981.2 | 0.977 | 0.977 | 0.678 | 0.571 |
| mpg10 | 2 | 1411.4 | 1486.9 | 1785.5 | 0.949 | 0.949 | 0.822 | 0.663 |
| wgnm2 | 1 | 214.4 | 224.1 | 224.5 | 0.957 | 0.957 | 0.276 | 0.287 |
| wgnm2 | 2 | 200.4 | 216.1 | 225.3 | 0.927 | 0.927 | 0.276 | 0.315 |
| wgn10 | 1 | 1737.4 | 1718.8 | 1712.4 | 1.011 | 1.015 | 0.556 | 0.648 |
| wgn10 | 2 | 1735.6 | 1709.4 | 1713.0 | 1.015 | 1.015 | 0.590 | 0.502 |
| mpg15 | 1 | 1361.4 | 1390.9 | 1385.3 | 0.979 | 0.983 | 0.797 | 0.699 |
| mpg15 | 2 | 2167.5 | 2159.8 | 2109.1 | 1.004 | 1.028 | 0.739 | 0.600 |
| mpg5 | 1 | 724.4 | 875.5 | 583.9 | 0.827 | 1.241 | 0.580 | 0.742 |
| mpg5 | 2 | 735.2 | 361.3 | 576.8 | 2.035 | 2.035 | 0.647 | 0.865 |
| mpm15 | 1 | 2192.0 | 2214.2 | 2211.5 | 0.990 | 0.991 | 0.645 | 0.618 |
| mpm15 | 2 | 2325.6 | 2351.0 | 2151.1 | 0.989 | 1.081 | 0.666 | 0.763 |
| mpm10 | 1 | 1478.7 | 1517.4 | 1501.3 | 0.974 | 0.985 | 0.631 | 0.693 |
| mpm10 | 2 | 122.8 | 1164.2 | 1023.0 | **0.105** | **0.120** | 0.976 | 0.665 |
| mpp15 | 1 | 2577.1 | 2653.5 | 2643.7 | 0.971 | 0.975 | 0.720 | 0.750 |
| mpp15 | 2 | 2272.7 | 2388.0 | 2387.4 | 0.952 | 0.952 | 0.610 | 0.696 |
| mpp10 | 1 | 525.6 | 215.9 | 324.6 | 2.434 | 2.434 | 0.980 | 1.432 |
| mpp10 | 2 | 1591.0 | 1609.8 | 1606.2 | 0.988 | 0.991 | 0.560 | 0.643 |
| wgn0 | 1 | 371.5 | 359.0 | 389.3 | 1.035 | 1.035 | 0.360 | 0.306 |
| wgn0 | 2 | 359.1 | 388.2 | 389.8 | 0.925 | 0.925 | 0.406 | 0.311 |

Goodput is the runner's goodput to delivery (`goodput_to_delivery_bps`, what `score.py` reads). Corrected 2026-11-23: the first commit of this record called it span goodput. `cpu/s` is the run's CPU (both stations and the medium, `/usr/bin/time -l`) per
second of span, so it is whole-run, not the receive CPU falsifier 5 names.

- **Falsifier 3 fires.** Every cell bit-exact. The geometric-mean G/M over the 22 cells is 0.945 (bar 0.97); four cells
  fall more than 5% below main's lower run: mpg10 s2 (−5%), wgnm2 s2 (−7%), mpm10 s2 (−88%), wgn0 s2 (−7%).
- **mpm10 s2, traced:** G's responder missed three of the initiator's rung-11 bursts in a row (`B_rxfail_1..3`), the
  initiator stepped down to rung 8 and back, and the session took 692.9 s against main's 130.6–138.9 s. The same
  class as the bench's leg B: the frame-driven loop decodes nothing at the ceiling, so a frame no span decode holds
  whole is never heard. Not traced to a line.
- **Falsifier 5, as far as this instrument reads it:** the whole-run CPU per second exceeds main's on 9 of 22 cells (mpg10
  and mpg15 both seeds, wgn0 both, wgn10 s2, mpm15 s1, mpm10 s2).
  The receive CPU of the bar is not separated here; step 5's late-reply skip (decode CPU 0.75× main, wall-clock sim,
  six seeds) came after this build.

## The deep cells (3 kB, cap 3600 s)

| cell | seed | G | M |
|---|---|---|---|
| wgnm15 | 1 | delivered, 1967.9 s, **void** (764 late blocks) | delivered, 1662.9 s |
| wgnm15 | 2 | delivered, 1528.8 s | not delivered (80 key-downs, 3298.1 s) |
| wgnm20 | 1 | not delivered (cap) | not delivered (cap) |
| wgnm20 | 2 | not delivered (cap) | owed (the Pi-in-the-loop runs took the laptop first) |

- **Falsifier 6 fires as written:** G fails to deliver on both wgnm20 cells. Main fails there too, and on wgnm15 s2,
  where G delivered. The 1.24× read earlier on wgnm15 s1 does not stand: that cell is void.
- **wgnm15 s1's other finding stands as a hypothesis:** G's faster rung-5 CONNECT led to rung-5 DATA at the margin and
  a 17 s double-ceiling collision, where main opened late on rung 6 and sent rung-14 data. A rate-choice question
  (WS-C), not measured here.

## Other findings

- **G_mpg15_s1:** the data sender misses the responder's KEEPALIVE on the data rung; every arm shows it.
- **Stack-sim declares a 0.5 s turnaround:** its stations start with empty reply-latency histories, so every cell
  here ran at a turnaround the bench never sees (1.6–2.6 s). The frame-driven loop's expected spans opened at the
  turnaround less 1.0 s, so this campaign could not see the defect that leg B found on the bench
  ([`frame_driven_bench_step5_2026-11-22.md`](frame_driven_bench_step5_2026-11-22.md)); `--turnaround-seed` with a real
  history reproduces it.
