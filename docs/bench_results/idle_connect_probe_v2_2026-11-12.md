# An idle window decodes a coherent CONNECT its CFAR stands out on (2026-11-12)

Dated record; not edited after the fact. The second attempt at the idle coherent CONNECT gap: the first
(`idle_coherent_probe_2026-11-11.md`, owner-delegated) failed its falsifier, because the synthetic window did not
reproduce the miss and the probe fired on noise at the detector's own threshold.

## Why, measured

In campaign 17 (`recovery_order_2026-11-11.md`) two of six −2 dB@4k sessions opened robust: B's first idle window
did not decode A's one coherent CONNECT, keyed 2.5 s into it. That cost them about 100 s each (485 and 498 s against
317–430 s). The CONNECT-window dump caught both windows (`B_connect_1.npy`, seeds 1 and 5). Replayed through
`station.build()` with the station's idle arguments (`reply_at=None`), both windows resolve only on the rung-7
CONNECT, at 21.2 and 18.0 s. The energy tracker never latches on the rung-3 CONNECT and nothing else in an idle
window times a coherent burst. The first attempt's synthetic window did not reproduce this; these dumps do.

The coherent preamble's CFAR statistic, half-overlapping 0.5 s sub-windows over each dump (onset_k = 30):

| dump | the rung-3 CONNECT's preamble | the next highest in the window |
|---|---|---|
| seed 1 | 165.6 at 2.25 s | 36.6 (14.25 s, the rung-7 CONNECT's start), 26.7 |
| seed 5 | 126.1 at 2.25 s | 46.1 (6.25 s), 28.6 |

The first attempt fired on noise at k because its trigger was k. The real CONNECT stands 2.7–4.5× above the next
crossing.

## The change

Copied from the incumbents' rule that a reception ends at its start plus its known length, as the reply probes do.
In an idle window, a CFAR crossing at or above **2k (60)** with no carrier latched schedules one decode at the crossing
+ the anchor's one-frame key-down (the coherent CONNECT, 1.99 s) + the tail guard, one slot per rung. One pending at a
time. A robust detection still decides, as for every probe.

## Falsifier, written before the build

- **Reach, on the dumps** (`stack-sim` audio): with the probe, the rung-3 CONNECT in both dumped windows decodes
  within 1.0 s of its end; without it, neither decodes before 18 s (as reproduced).
- **Cost**: 60 minutes of the medium's noise (white Gaussian at its noise variance, `stacksim.medium`), through
  consecutive idle windows of the station's receiver: more than 6 probes, or probe CPU above 1% of the hour, fails.
- **No regression**: the blast radius green; protosim's 15 cells (V1's set) identical or better on every cell.

## Result: reach holds, cost fails; the probe is not kept

- **Reach holds.** The campaign-17 dumps are v7 frames, which a v8 build reports and does not parse, so the reach
  clause ran on `main` (`dd7cdbb`) with the probe applied and the layer's switches set. In both windows the probe
  decoded the rung-3 CONNECT at 5.0 s, 0.8 s after its end; without it they resolved at 21.2 and 18.0 s.
- **Cost fails.** 60.9 minutes of the medium's noise through 24 consecutive idle windows of the station's receiver
  (`sim`): **30 probes and 88.6 s of probe CPU, 2.4% of the hour**, against 6 and 1%. The dumps' 20 s windows held no
  noise crossing near 2k, and an hour holds one every two minutes.

Not built. The CFAR alone does not separate the CONNECT from noise at a threshold that keeps the reach at −2 dB@4k
(the CONNECTs read 126–166, k = 30, and noise reaches 60 about 30 times an hour). The next attempt needs the noise
CFAR's tail over an hour and the CONNECT's CFAR against SNR, measured, before a threshold is written.
