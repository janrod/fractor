# Rung 21 misses its declared floor by ~5 dB on hardware — the only rung tonight that does

**2026-09-24** · `RF-bench` (FTX-1F → IC-7300, dummy loads, 28.580 MHz PKTUSB, 5.0 W) ·
`scripts/bench/two_station_bench/rung_trials.py`, 12 key-downs per point, one frame each

## The finding

Rung 21 (`robust-mid-99bps`, 99.18 bps, declared **−7.0 dB@4k** on `ccir_moderate`) delivers
**4/12 = 33%** at a measured **−2.2 dB@4k** — 4.8 dB *above* its declared floor.

| peak | SNR@4k | decoded | rate | Wilson 95% |
|---|---|---|---|---|
| 0.025 | +1.9 | 12/12 | 100% | [76%, 100%] |
| 0.015 | **−2.2** | **4/12** | **33%** | [14%, 61%] |
| 0.010 | ≈−5.8 | 7/12 | 58% | [32%, 81%] |

**Stated precisely: rung 21 holds FER ≤ 0.10 at +1.9 dB and fails it at every level below.** Its
working floor on this bench lies between +1.9 and −2.2 dB, against a declared −7.0 — a shortfall
of roughly 5 to 9 dB. (The 33%/58% ordering is not monotonic, but those intervals overlap
heavily, so that is sampling noise at n = 12 and not a feature; only the drop from 100% is
significant.)

Its sibling, shipped in the same owner gate the same day, goes the other way:

| rung | declared | 100% at | degrades at |
|---|---|---|---|
| 20 (`robust-mid-198bps`) | −2.0 | **−5.6 dB** (3.6 dB *below* floor) | −10.4 dB (8%) |
| 21 (`robust-mid-99bps`) | −7.0 | +2.0 dB | **−2.2 dB (33%)** |

**Every other rung measured on this bench decodes at or below its declaration.** Rung 21 is the
only one short of it, and the direction is wrong twice over: a dummy-load bench is a `static`
channel, and floors are declared on `moderate`, so a rung should *beat* its declaration here —
rung 16 does so by exactly the 4.0 dB its `static` column predicts.

## Why the measurement is trustworthy

* **The SNR is read from decoded blocks only.** `SplitBaudLink` computes `snr4k_inburst_db`
  against `payload.symbol_tones(message)` — the tones the *decoded* message re-encodes to — and
  its own comment says the link layer reports it only for a CRC-valid frame. On a failed decode
  the message is garbage, so the figure is measured against tones that were never sent and is
  undefined. Failed blocks here returned −9.2…−12.1 dB; those numbers describe nothing.
  The four decoded blocks read **−2.1, −2.1, −2.2, −2.2** — a 0.1 dB spread.
* **The x-value is corroborated by drive extrapolation, not just by the estimator.** Rung 21's
  100%-yield point (peak 0.025) reads +1.9 dB with no survivorship bias; peak 0.015 is 0.6x that
  drive, i.e. −4.4 dB, predicting **−2.5 dB** against the −2.2 dB measured. This matters because
  **decoded-only SNR is biased HIGH at low yield** — only frames that saw a favourable channel
  decode and report. Rung 20 at 8% yield reported −2.0 dB where drive extrapolation gives ≈−10.0.
  At rung 21's 33% the bias is small and the two methods agree; at single-digit yields they do not,
  and the extrapolated value should be used.
* **The estimator is not saturating.** `estimator_bias_2026-09-23.md` gives rung 21 a report
  ceiling of +13.8 dB@4k, but that is on `ccir_moderate` at 1 ms delay spread; on AWGN it tracks
  true SNR to within 0.5 dB, and this bench is AWGN-like with negligible delay spread.
* **It is not the harness.** `rung_trials.py --rung 21 --selftest` decodes a known-good input
  1/1 through the identical capture, onset-alignment and scoring path, and rung 20 — same path,
  same session — behaves correctly.

## What it does not establish

`floors_are_declared_on_the_wrong_channel_2026-09-24.md` lists rung 21's **`static` column as
not measured**, so there is no sim prediction to compare against; this may be a shortfall against
the declaration rather than against the waveform's real static behaviour. One point at 33% with
a Wilson interval of [14%, 61%] locates a problem, not its size.

## Next step, and it needs no radio

Run rung 21's **`static`** column with `run_crawl_fer_surface.py`. If sim says static is healthy
while hardware gives 33% at −2.2 dB, the loss is in the transmit/receive chain rather than the
waveform — and rung 21 is the 700 Hz-comb, 100-baud member of the family, the obvious place for
a chain effect to bite. If sim reproduces the shortfall, the declared floor is simply wrong and
the rung shipped on a number it does not hold.
