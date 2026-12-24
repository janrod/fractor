# Campaign — a real dataset for the robust control path

**Queued 2026-09-24, off bench.** Replaces the anecdote in
[`robust_establish_on_air_2026-09-24.md`](../bench_results/robust_establish_on_air_2026-09-24.md)
with something quantitative.

## Why

That note's headline — *"rung 18 CONNECT decoded at −14.6 dB@4k"* — rests on **one decode**.
One decode is not a floor, not a rate, and not a number anything should be built on. The
project has a standing rule about exactly this (*"Sweep, don't sample… a single point is a
hypothesis, not a result"*) and the bench write-up broke it.

**What one decode does establish** is that the mechanism runs end to end on hardware: the
trigger latches, the capability negotiates across two radios, and a rung-18 CONNECT can be
demodulated by a real receiver. That much is real. The *level* attached to it is not.

## The instrument gap, and it is the whole cost of this campaign

There is **no harness that keys a chosen rung repeatedly between two local radios and counts
decodes.**

* `scripts/stations/station_v0_03.py` runs *sessions*, not trials. A session bundles
  establishment, rate adaptation, retransmission and teardown, so a failure is not
  attributable to a rung.
* `scripts/run_active_sounding.py` has **everything except the receiver**: gated keying through
  `check_transmit`, `--repeats`, `render_repeats()`, **`decode_repeats()`**, and
  `set_power_and_verify()` — monotonic RF power with per-block read-back, which is a far better
  level axis than the station has. But `start_receivers()` launches **kiwirecorder** processes
  and records continuously before the first key-down. That model suits a 20-minute KiwiSDR
  capture; it does not suit a local radio.

**The change needed is one receive backend**: a `--local-rx DEVICE` that records from a local
audio device around each key-down and hands the audio to the existing `decode_repeats()`.
Contained, and it reuses the gated keying path rather than adding a second one —
**CLAUDE.md: never key from a one-off script.**

**Do not substitute `--tx-peak` for RF power here.** Measured on this pair 2026-09-24: above
the ALC knee 12 dB of drive moved the SNR by **0 dB**; below it, one step 0.005 → 0.004 went
from **+2 dB to no contact at all**. It is unusable as a swept axis.
`--drive-as-rf-power` gives 16.0 dB monotonic and reads back per block (A4).

## The design

Reported per level: **decode rate with a Wilson 95% interval**, and the distribution of
measured `snr4k_inburst_db` — never a single SNR.

| tier | question | rung | levels | n/level | frames | air time |
|---|---|---|---|---|---|---|
| **1** | Was the −14.6 dB decode luck? | 18 | 1 (as flown) | **12** | 12 | **~19 min** |
| **2** | Where is rung 18's real floor on this pair? | 18 | 4 | 12 | 48 | ~76 min |
| **3** | The ACK path — cheaper and used far more often | 17 | 5 | 24 | 120 | ~54 min |

Rung 18 is 94.8 s per frame and rung 17 is 27.1 s, which is why tier 3 buys three times the
statistics for less time. **Tier 3 matters more operationally**: rung 17 carries
`_ROBUST_LEAN_BITS = 96` — every ACK, NAK, DISCONNECT and recovery KEEPALIVE — while rung 18
carries only the CONNECT.

**Tier 1 alone retires the anecdote in twenty minutes.** Run it first even if nothing else fits.

### Sample size, stated honestly

n=12 at a true rate of 0.9 gives a Wilson interval of roughly **[0.65, 0.98]** — enough to
separate "works" from "marginal", not enough to quote a floor to a dB. n=24 tightens that to
about **[0.75, 0.97]**. Neither approaches the 128–512 seeds the sim sweeps use, and on-air
frames at 95 s each never will. **So the deliverable is a rate with an interval, not a floor
with a decimal.**

## Pre-declared falsifiers

Written before the run, per the rule added 2026-09-23.

1. **Tier 1 kills the claim** if rung 18 decodes **< 6 of 12** at the level that produced
   −14.6 dB. The bench note's headline would then be a lucky draw and must be retracted, not
   softened.
2. **Tier 2 kills the declared floor** if the 50% point sits **more than 3 dB** from the
   sim-declared −20.0 dB@4k. The ladder's floors have been *conservative* on real paths every
   time so far (rung 16 by 1.8 and 3.7 dB); a floor that is *optimistic* is a different and
   worse finding.
3. **Tier 3 kills the lean-control routing** if rung 17 at −17 dB@4k decodes worse than rung 18
   at −20. The ladder assumes 17 is the shallower, cheaper home for lean control; if it is not,
   `_ROBUST_LEAN_RUNG` is mis-chosen.

## What this campaign deliberately does not measure

* **Payload.** No bytes crossed a robust-established session on 2026-09-24, and this campaign
  does not fix that — it measures *frames*, not sessions. The data-after-establishment problem
  is a separate, larger item.
* **Fading, Doppler, delay spread.** Dummy loads are `SSB-pair`, not `real-HF`.
* **Symmetry.** The 2026-09-24 session was 25 dB asymmetric by construction. Both directions
  should be levelled before tier 2, or the two paths are measuring different channels.

## Before the next session

- `pgrep -fl rigctld`, and the FTX-1F's CAT was **unresponsive** when the bench ended
  (`rc=2`, port free, IC-7300 answering fine) — a replug is the documented recovery.
- IC-7300 **USB MOD Level at 80**, which levelled the pair to 4 dB. Leave it.
- Both radios on the same dial; they were 7.5 MHz apart at the start of the last session.
