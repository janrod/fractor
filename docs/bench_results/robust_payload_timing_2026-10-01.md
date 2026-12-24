# Rung 20 fails through real radios on payload timing, and a CRC-gated re-time fixes it — 2026-10-01

**Evidence classes:** `RF-bench` (IC-7300 → FTX-1F on two machines, and → AirSpy, 28.580 MHz,
dummy loads, interlock `dummy`) and `passband-sim` (3072 paired receptions).
**Shipped:** `arq.phy.RungLink.robust_timing_retry = True` (default) over
`modem.split_baud.SplitBaudLink.retime_soft`. A defect fix (receiver-only, restores intent), not a
design change: no wire, waveform or default rung moves.

## What the bench found

Setting up WS-P's preamble A/B (`scripts/bench/two_station_bench/preamble_ab.py`), rung 20 and
`20-L48` **missed every capture at +17 dB@4k** (energy-measured) through the IC-7300 → FTX-1F chain,
while rung 19 and `19-L96` decoded every one. Acquisition was not the problem (metric 0.99, CFO
−16.4 Hz, well inside ±60 Hz); the payload bits were noise (376-485 errors in 972).

**Mechanism, measured three ways:**
1. **Timing sweep on the failed captures.** Moving the payload 2-4 ms relative to the preamble
   decodes all four; 0 ms and ≥ 5 ms fail.
2. **Delay per frequency band.** Through the chain the low band (the preamble's tones sit at
   300/420 Hz, `SplitBaudConfig.f0 = 300`) arrives several ms later than the payload's band —
   group delay on the SSB passband's lower edge, invisible in the magnitude response (flat to
   ±1.5 dB, 200-1900 Hz).
3. **AirSpy vs FTX-1F, the same key-down.** With no crystal filter (AirSpy) rung 20 decodes at
   0…+3 ms (centre ~+1.5): the IC-7300's transmit side alone contributes ~1.5 ms. Through the
   FTX-1F the window is +1…+5 ms (centre ~+3): its receive filter adds ~1.5 ms more, pushing past
   rung 20's tolerance. Rung 19 decodes at every shift −2…+6 ms.

**Why rung 20:** its payload runs at 200 baud — **5 ms symbols**, against rung 19's ~88 ms — so a
3 ms preamble-to-payload offset is 60% of a symbol. It is the likeliest explanation for rung 20's
on-air record (7/126 frames, the weakest robust rung) and for part of P6b's unexplained 2.0 dB
"frequency selectivity" loss on this family's high side.

## The fix, and the design it replaced

**Rejected first (measured):** a payload timing search on EVERY frame
(`SplitBaudConfig.payload_timing_search`, still available, default off). The metric — each
symbol's strongest-tone energy over its total, summed over the payload — repeats every symbol, so
the window must be one-sided and ≤ 1 symbol (the payload always arrives EARLY); even so, on a
correctly-timed `ccir_moderate` channel it cost rung 20 **17 and 21 frames in 128** at −2/−3 dB
(p = 5e-4 / 6e-6). A 5 ms symbol leaves a noisy metric no room.

**Shipped:** decode with the preamble's timing first; only when the frame **CRC fails**, re-time
the payload (`retime_soft`, reusing the acquisition) and decode once more. A frame the shipped
timing decodes is returned untouched, so it cannot lose one.

| paired, 128 seeds | channel | shipped | with retry |
|---|---|---|---|
| rungs 16-19, 21 at floor and floor−1 | `moderate` | — | **0 frames lost anywhere; +0…+9 gained** (rung 21 at −8: 92 → 101, p = 0.004) |
| rung 20 at −2 / −3 dB | `moderate` | 123 / 121 | 125 / 121 |
| rung 20 at −2 / −3 dB | `moderate` + SSB-like 250 Hz highpass | 111 / 91 | **128 / 125** (p = 2e-5 / 1e-10) |
| rung 21 at −7 / −8 dB | the same | 117 / 90 | 122 / **105** (p = 6e-5) |

**0 of 3072 pairs lost a frame**; median receive CPU **1.00×** (0.97-1.04), because the second
demodulation runs only on a failed frame. Cost: a second CRC-16 chance per failed window doubles
its false-accept rate (≈1.5e-5 → 3e-5 per failed window); the message CRC-32 stands behind it.

**On the real radios, real CRC'd frames, the deployable's own `RungLink`:** rung 20 **0/4 → 4/4**
(every one won by the retry); rung 21 2/2 either way, no retry used.

## Not established

* Only one radio pair and one band. Other transmitters/receivers (KiwiSDRs on air) will sit
  elsewhere in 0…~5 ms; the 5 ms early window covers what was measured, not everything that exists.
* The per-frame search as an alternative is closed for rung 20 on this evidence; a hypothesis test
  (move only when the metric gain exceeds its noise) could make it viable and was not built.
* The preamble's own group delay also biases acquisition timing on every robust rung; only rung 20
  was fragile enough to fail. Moving the preamble off the band edge would remove the cause, and is
  a waveform change behind an owner gate.

Reproduce: `scripts/run_payload_timing_search.py --seeds 128` (`--mode search` for the rejected
design); tests `arq/tests/test_robust_timing_retry.py`; captures
`~/fractor-bench-data/preamble_ab_2026-10-01/{cal2,air_vs_ftx,retry_frames}`.
