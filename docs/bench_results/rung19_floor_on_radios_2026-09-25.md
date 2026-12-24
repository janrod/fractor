# Rung 19 holds 100% three dB below its declared floor on a static bench

**2026-09-25** · `RF-bench` (FTX-1F → IC-7300, dummy loads, 28.580 MHz PKTUSB, IC-7300 ATT 20 dB) ·
`two_station_bench/finish_17_19.sh`, 12 key-downs per level, one frame each

> **CORRECTION 2026-09-25.** This document was written against a **−10.0 dB** declared floor. That
> re-declaration (`85307de`) was **reverted in `65466cc`**, and `DEFAULT_LADDER` carries
> **−11.0 dB** today; CLAUDE.md's A2 row is stale on this point. Every margin below should be read
> against **−11.0**, which makes the measured result **2 dB conservative, not 3**. The measurement
> itself is unaffected — only what it is compared to.

## Why this run exists

Rung 19's floor was **re-declared from −11.0 to −10.0 dB@4k on an owner gate on 2026-09-24**, on
the strength of paired on-air evidence alone: rung 16 beat it 9:1 at identical commanded power
(McNemar exact p = 0.022; re-scored over the whole corpus 2026-09-27: 25:1 block pairs, p = 8e-7, `corpus_redecode_per_frame_2026-09-27.md`), with the 1 dB attributed to this station's measured transmit deficit.
There was **no bench measurement behind the new number** — rung 19's levels in the 2026-09-24
campaign aborted when a battery change made the FTX's CAT unreadable and the power interlock
fail-closed.

## Result

| peak | SNR@4k (decoded blocks) | decoded | Wilson 95% |
|---|---|---|---|
| 0.025 | −10.6 … −8.5 | **12/12 = 100%** | [76%, 100%] |
| 0.015 | −13.3 … −12.8 | **12/12 = 100%** | [76%, 100%] |
| 0.010 | ≈ −16.5 (drive-extrapolated) | **0/12 = 0%** | [0%, 24%] |

**Rung 19 holds FER = 0 at −13.0 dB, three dB below its declared −10.0 floor** — two dB below even
the −11.0 it carried before the re-declaration — and collapses to 0% by about −16.5 dB. Its static
transition therefore lies inside a 3.5 dB window between those two levels. 36 trials.

The deepest level's SNR is drive-extrapolated, not measured: every block failed, and a split-baud
rung's `snr4k_inburst_db` is undefined on a failure (it is computed against the decoded message's
own tones). The −18.0 dB the failed blocks reported describes nothing.

## Reading it

This does **not** overturn the owner gate, and the two results are not in conflict. The gate was
decided on `real-HF` fading paths; this is a **static** bench with negligible delay spread.
`floors_are_declared_on_the_wrong_channel_2026-09-24.md` measured the static-vs-declared offset
for the robust family and found floors are conservative on static — rung 16's static column
predicts −4.0 dB and this bench measured exactly −4.0. A 3 dB static margin on rung 19 is the
same phenomenon, not a contradiction.

What it does sharpen is the **diagnosis**. If rung 19 reaches −13 dB on static but loses 9:1 to
rung 16 on a fading path at the same declared floor, then its weakness is **fading-specific**
rather than a level or transmit-chain deficit. The gate's stated reason — "this station's
measured transmit deficit vs rung 16" (A4: 0.9 dB low at identical commanded power, 5 of 5
steps) — would then explain at most a third of the on-air gap, and the rest is the waveform's
behaviour under fading. Rung 19 is `payload_m=32` M-ary at 34 Bd against rung 16's binary 50 Bd,
and P10 measured the optimum M-ary order falling with rate on fading channels.

**The testable follow-up needs no radio:** rung 19 has `fer_key = None`, so it has no crawl-surface
row at all — its floor is its only selection mechanism, which is exactly why a 1 dB neighbour
demands knife-edge discrimination. Measuring that row (`run_crawl_fer_surface.py`) would put
rung 19 on measured goodput and make the discrimination unnecessary.

## Caveats

* **Static channel.** Two dummy loads a metre apart; the declaration is a `ccir_moderate` number.
* **The first level drifted.** Blocks 1–6 ran −10.6 → −8.5 dB as the transmitter warmed on
  external power, then held at −8.6 ±0.1 for blocks 7–12. The level is reported as a range, and
  the deepest verified decodes are the three earliest blocks at −10.6/−10.5/−10.5 dB.
* SNR is taken from **decoded blocks only** (`snr_valid` in the JSON); a split-baud rung measures
  `snr4k_inburst_db` against the decoded message's own tones, so the figure is undefined on a
  failure.
