# The frame-driven receiver, steps 7–9 on stack-sim: step 9 holds falsifier 6, fires falsifiers 3 and 5 (2026-11-23)

Dated record; not edited after the fact. Evidence class `stack-sim`
([protocol](../reference/stacksim_test_protocol.md)); every run counted only with zero late blocks and zero TX
underruns ([validity record](frame_driven_validity_2026-11-23.md)); void runs re-run, up to three tries. Builds: step 7
`2666565` (branch `rx/frame-driven-step7`), step 8 `f0cc391` (`rx/frame-driven-step8`, on step 6), step 9 `941d08c`
(`rx/frame-driven-step9`, on step 8), main `2f6fc66`. PRD: [`prd_frame_driven_receiver_2026-11-22.md`](../reference/prd_frame_driven_receiver_2026-11-22.md).

## Steps 7 and 8: a second turnaround loss, traced

Step 6 fixed the span opened at the declared bound less 1.0 s; with the bench's declared 2.54 s (both stations seeded
from the FTX-1F history x1.555, `--turnaround-seed`) replies were still resolved late.

- **Step 7** (one shared decode group per reply, timed from a reply-start estimate) fired all three of its falsifiers:
  mpg10 at 2.54 s read 620–715 bps on four runs where the same build without the shared group read 1606–1908, 0.37x.
  The group let a failing candidate cancel the right one, and the estimate armed too late. Not flown (s280 stopped in
  the responder's start-up).
- **Step 8** traced the root: `_fd_covered` let a late expected decode suppress the detection of an early coherent reply.
  A detection now covers only entries due within 0.25 s of its own end. Coherent replies were fixed; detected ACKs,
  which have no preamble, were still timed from the bound: one heard at 3.41 s that main heard at 0.93 s (wgn10 s2,
  0.880x main).
- **Step 9** times the detected-ACK decode from the measured starts of the last 16 in-session replies (0.9 quantile +
  0.1 s, from 2 samples). Its own falsifiers, written before the sweep: (a) wgn10 at 2.54 s 1.037 / 1.036 / 1.034x
  main, holds; (b) at 0.5 s wgn10 1.04x step 6, mpg10 1753 vs 588 bps, holds; (c) CPU on wgn10 +4.9% / +4.4% on the
  laptop against a 5% bar, holds.

## Step 9 against main: the regression grid (falsifier 3, bench-b, 0.5 s declared)

Eleven cells, seeds 1 and 2, 10 kB, cap 1800 s; main run twice (N, N2) for its own spread; 66 of 66 runs valid.
Falsifier 3 as written: every cell bit-exact, geometric mean >= 0.97, no cell more than 5% below main's lower run.

| cell | seed | step 9 bps | main | main again | step 9 / main | / main's lower |
|---|---|---|---|---|---|---|
| wgn20 | 1 / 2 | 3174 / 3203 | 3091 / 3111 | 3099 / 3099 | 1.03 / 1.03 | 1.03 / 1.03 |
| mpg10 | 1 / 2 | 1612 / 1382 | 1932 / 1472 | 1974 / 1484 | 0.83 / 0.94 | **0.83 / 0.94** |
| wgnm2 | 1 / 2 | 244 / 150 | 224 / 198 | 213 / 224 | 1.09 / 0.76 | 1.14 / **0.76** |
| wgn10 | 1 / 2 | 1770 / 1772 | 1709 / 1707 | 1707 / 1701 | 1.04 / 1.04 | 1.04 / 1.04 |
| mpg15 | 1 / 2 | 2780 / 2201 | 1379 / 2073 | 1376 / 2140 | 2.02 / 1.06 | 2.02 / 1.06 |
| mpg5 | 1 / 2 | 759 / 738 | 852 / 572 | 741 / 537 | 0.89 / 1.29 | 1.02 / 1.37 |
| mpm15 | 1 / 2 | 2218 / 2369 | 2149 / 2146 | 2215 / 2139 | 1.03 / 1.10 | 1.03 / 1.11 |
| mpm10 | 1 / 2 | 1752 / 1393 | 1511 / 891 | 1509 / 844 | 1.16 / 1.56 | 1.16 / 1.65 |
| mpp15 | 1 / 2 | 2664 / 1884 | 2583 / 2369 | 2397 / 2390 | 1.03 / 0.80 | 1.11 / **0.80** |
| mpp10 | 1 / 2 | 657 / 1575 | 315 / 1594 | 347 / 1601 | 2.08 / 0.99 | 2.08 / 0.99 |
| wgn0 | 1 / 2 | 395 / 361 | 359 / 390 | 359 / 390 | 1.10 / 0.93 | 1.10 / **0.93** |

- **Bit-exact and the mean hold:** 22 of 22 delivered bit-exact, geometric mean 1.088x main.
- **The per-cell clause fires on five cells:** mpg10 s1 0.835, mpg10 s2 0.939, wgnm2 s2 0.761, mpp15 s2 0.795,
  wgn0 s2 0.927. Main's two passes agree to within 0–8% on every cell (exactly, on the AWGN cells), so these are
  not main's spread.

## Step 9 at the bench's 2.54 s (laptop, seed 1)

Eleven cells, 10 kB, both stations seeded to declare 2.54 s; 22 of 22 valid. Geometric mean 1.178x main. Per cell:
wgn20 1.02, mpg10 0.98, wgnm2 1.07, wgn10 1.03, mpg15 2.24, mpg5 2.29, mpm15 1.03, mpm10 1.13, mpp15 1.02, mpp10 0.92,
wgn0 0.98. One main run per cell, so the per-cell clause is not scored here; mpp10 (0.92) is the one cell below 0.95.

## Falsifier 6: the fading cells (laptop, two runs on the bench-b)

The cells of [`stacksim_fading_2026-11-13.md`](stacksim_fading_2026-11-13.md), seeds 1 and 2, cap 2100 s. Registered
before the run: wrong if any fading cell fails to deliver.

| cell | payload | seed 1: delivery, bps | seed 2: delivery, bps |
|---|---|---|---|
| `good` +12 | 20 kB | 58.6 s, 2731 | 67.4 s, 2374 |
| `good` +20 | 20 kB | 39.0 s, 4099 | 52.9 s, 3027 |
| `moderate` +6 | 20 kB | 92.3 s, 1733 | 127.9 s, 1251 |
| `moderate` 0 | 10 kB | 268.5 s, 298 | 203.7 s, 393 |
| `moderate` −6 | 5 kB | 840.3 s, 48 | 840.2 s, 48 |
| `poor` −10 | 3 kB | 540.5 s, 44 | 465.3 s, 52 |
| `flutter` +6 | 10 kB | 52.0 s, 1537 | 50.6 s, 1581 |
| −13 dB fade on `moderate` | 20 kB | 1073.8 s, 149 | 1020.6 s, 157 (bench-b) |
| New Zealand trace on `moderate` | 20 kB | 91.9 s, 1740 (bench-b) | 176.3 s, 907 |

**Falsifier 6 holds:** 18 of 18 delivered bit-exact. No same-day main arm ran on these cells, and the 2026-11-13
record scored span goodput (which counted the linger), so no time ratio is claimed.

## Falsifier 5: CPU (bench-b grid, `time -l` user + sys)

As written, step 9's CPU per second of session no higher than main's on each cell: **fires on 17 of 22 cells**,
geometric mean 1.068x, range 0.74–1.44x. Total CPU per session is lower: 0.864x, range 0.38–1.29x. Step 9 spends less
CPU on a session but in a shorter one; the per-second rate is the one a Pi has to keep up with. The laptop's step-9
check (c) read wgn10 +4.4–4.9%; the bench-b reads 1.15–1.25x on the same cell.

## The five fired cells, traced from the station logs (both stations share one clock on the bench-b)

- **mpp15 s2 (0.80x): no SNR, so no upshift.** Step 9's responder logged `snr4k_db` null on both 27-frame rung-2
  bursts; main read 14.35 dB on the first and commanded rung 12 (7 frames), step 9 stayed on rung 2 (27 more frames
  plus 4), 42.5 s to delivery against 33.8 s. Across the grid a coherent window's SNR is missing on 29 of 29 windows
  whose preamble starts 0–0.15 s after the window opens and on 56 of 83 at 0.15–0.3 s (main: 4 of 20 at
  0.15–0.3 s, none earlier); 7 of 91 step-9 bursts against 1 of 146. The coherent gap estimate needs 151 ms of noise
  before the preamble (`modem/snr.py` `min_report_gap_samples`). Step 9 replies faster, so the peer's 0.3 s lead
  silence now often begins before the other station's window opens, about 0.3 s after its own audio ends (playback
  drain 0.22 s, PTT release 0.08 s).
- **mpg10 s2 (0.94x): the right decode waited behind wrong ones.** The initiator answered a rung-13 KEEPALIVE 3.5 s
  late (main 0.68 s): the frame started 3.58 s in, its "first" decode was due at 6.47 s and ran at 9.66 s, behind
  failing decodes of shorter candidate lengths and an expected decode, each a full-price coherent failure.
- **wgnm2 s2 (0.76x): a lone frame lost to noise after the faster connect.** Step 9 heard the rung-3 CONNECT at
  −2 dB (main fell to robust rung 7) and the sender opened with single-frame bursts on rungs 9 and 8. One rung-8
  frame was not decoded; both ends ran to their ceilings and B's recovery KEEPALIVE collided with A's resend
  (532 s to delivery, 37 key-downs, against main's 405 s, 21). Replayed (`replay_miss_data.py`, the ungated
  `AdaptiveLink.receive` over the dump, session 42, receive rung 8), neither main nor step 9 decodes the window or its
  expected span; the same tool decodes a synthetic rung-8 frame 0.07 s into the buffer on both trees, so the frame was
  not decodable from the audio, not cut by the window's edge (an explanation written earlier in the day, withdrawn).
- **wgn0 s2 (0.93x): one low SNR reading.** One reading of −2.55 dB (main about −1.3 at the same point) commanded a
  5-frame burst on rung 8 (32.9 s) instead of rung 10 (14.7 s): 221.7 s to delivery against 205.4 s. Step 9's readings
  are not noisier (rung 10 at wgn0: sd 0.54 dB against main's 0.51; wgnm2 0.70 against 0.66); it keys at other instants
  and so reads other noise, where main repeats its own exactly. Step 9 had 24 readings on the cell to main's 62.
- **mpg10 s1 (0.83x): one burst-tail frame, open.** Step 9 heard 26 of the first 27 frames (main 27); the hole forced
  full reports and a 3-frame resend, 49.6 s to delivery against 41.4 s. The burst decode runs about 50 ms after the
  signal's end by design (tail silence 0.1 s, guard 0.05 s), so the span does not cut the frame; per-frame loss across
  the grid does not separate the arms (step 9 4.2% of 644, main 3.7% of 1003). Not reproduced; no dump of the window.

## Instruments

- The step-9 worktree had no `results/stacksim/paths/` library, so the trace cell's medium could not start: mnz s1's
  three tries on the laptop void at start-up (11:42), re-run on the bench-b. A copy now sits in both step-9 trees.
- The bench-b's first re-run failed at start-up (`rigctld` not on a nohup shell's PATH), and its driver accepted the
  empty summary as valid (zero late blocks, zero key-downs). The driver now requires key-downs and sets PATH; the run
  was redone. The laptop's driver has the same check; every laptop run reported delivery, so none is affected.
- The laptop voided 7 runs on late blocks in the deep fading cells (fl6 s1 x2, mf13 s1, m-6 s2, p-10 s2, mf13 s2 x3),
  two of them while scoring ran beside the lane; mf13 s2's three laptop tries delivered (154, 163, 140 bps) and count
  through the bench-b's valid run.

## Verdict

Step 9 holds falsifier 6 and falsifier 3's mean, and fires falsifier 3's per-cell clause on five cells and falsifier 5
on 17 of 22. Two of the five fired cells are step-9 receiver mechanisms with a named fix (the window edge starving the
SNR estimate; candidate decodes ordered shortest first); two follow from step 9 behaving differently on unlucky noise
(the coherent connect at −2 dB, one SNR draw); one is open. Not proposed for merge. The fixes are the owner's call:
opening the window at the station's own audio end changes when every window opens.
