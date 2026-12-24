# Robust establishment works on real radios at −14.6 dB@4k — and the data does not follow it

**2026-09-24** · `SSB-pair` (FTX-1F ↔ IC-7300, both into dummy loads, 28.580 MHz PKTUSB,
RFPOWER at both radios' floors) · `scripts/stations/station_v0_03.py` with
`--robust-establish --allow-cross-fs` at both ends

## Verdict

**`--robust-establish` is proven on hardware.** Its own flag help said *"Opt-in until proven on
real hardware"*; that sentence can now go. **And the finding immediately behind it is that
establishment is not enough: zero payload bytes moved.**

| arm (identical drive, `--tx-peak 0.004`) | result |
|---|---|
| **without** robust control | rung 8 CONNECT ×7, **never connected** |
| **with** robust control | latched to rung 18, **CONNECT decoded at −14.6 dB@4k**, session established and closed |

```
TX 1-3:  rung 8  [CONNECT]  2.0s    coherent, all fail
TX 4-6:  rung 18 [CONNECT] 94.8s    robust fallback latched
  RESPONDER  RX rung 18 [CONNECT]      SNR -14.6 dB@4k   <-- decoded
             TX rung 18 [CONNECT_ACK] 94.8s
  INITIATOR  RX rung 18 [CONNECT_ACK]  +10.2 dB
             RX rung 17 [KEEPALIVE]     +9.1 dB
session done: True   key-downs 9   retransmits 1   rung changes 1
```

Three things this settles that no sim could:

* **The trigger fires at the right point** — three failed coherent attempts, then latch. Not
  immediately, not never.
* **The capability negotiates across two different radios**, FTX-1F to IC-7300.
* **Rung 18 carries control 14.6 dB below where the coherent anchor carries it**, and 5.4 dB
  above its own declared −20.0 floor.

## The finding that matters more: establishment succeeded, DATA did not

**Zero frames with `[DATA]` were decoded by the responder.** After establishing on rung 18 the
initiator sent:

```
TX 7: rung 8 (669 bps) x1 [DATA] 2.0s
```

**Rung 8 has a 0.0 dB@4k floor and the forward path measured −14.6 dB.** It could not possibly
land. The session then filled with rung-17 KEEPALIVEs and closed clean without moving payload.

**Why it chose rung 8 is the useful part.** The link was deliberately asymmetric — only the
initiator's drive was lowered — so the initiator *received* at **+10.2 dB** while *transmitting*
into a **−14.6 dB** path. It selected the rate on the SNR it could see, which on an asymmetric
link is the wrong direction. **Receiver-commanded rate did not rescue it.**

That is the trap Mercury documented on their own dummy-load bench — *"one direction ~0 dB, the
other ~12 dB, which caps throughput: ARQ needs BOTH the DATA path and the ACK path"* — now
reproduced here with a number attached.

**So the robust path is half a feature.** Control falls back; data does not follow. A session
that can open at −14.6 dB and then cannot carry a byte is not yet useful, and nothing in the
ladder currently routes DATA to a rung that matches a *transmit* path the station cannot
measure directly.

## A defect in the same path: `max_span_s` kills the initiator

On the **first** attempt of the day the initiator died mid-exchange:

```
RuntimeError: streaming capture span exceeded max_span_s = 196.5s
(9438145 samples at 48000 Hz) after 782 polls of 0.100s: 3135 samples over.
The window is unresolved -- the capture clock is running past the ceiling
with a carrier held up
```

The initiator's `StreamingReceiver` cannot span a 94.8 s rung-18 `CONNECT_ACK` followed by
27.1 s rung-17 KEEPALIVEs. **The responder then kept keying into a dead session** — the IC-7300
was still transmitting when the failure was noticed; the PTT watchdog would have caught it at
147.1 s.

**It did not recur on the successful run**, so it is conditional on the exchange pattern rather
than guaranteed. `run_station_sim` cannot find it: that harness drives `run_session`, which
never goes through `StreamingReceiver`. **Only a real run reaches this code path.**

## What the bench cost to set up, recorded because it is all reusable

1. **The two radios were on different bands** (FTX 28.580, IC-7300 21.080). Set over CAT.
2. **The link was ~30 dB asymmetric.** The IC-7300's **USB MOD Level was 60**; at **80** the
   two directions came within **4 dB** (forward +19.6…+20.1, reverse +23.7…+24.5). The
   *"IC-7300 transmits 29.8 dB low"* note is retired for this setup.
3. **Separation is NOT a level axis on this bench.** The forward path read **+19.5 to +20.1 dB
   across every dummy-load position tried.** An earlier session that looked like "separation
   dropped us below the floor" was the MOD-level asymmetry misattributed.
4. **`--tx-peak` IS a level axis, but only below the ALC knee** — and it was wrongly declared
   dead here first. Above the knee 12 dB of drive gave **0 dB** of SNR (0.2 → +27.1,
   0.05 → +27.6). Below it, one step from **0.005 → 0.004** went from **+2 dB to no contact**.
   That is A4b's rule exactly: a zero ALC reading means under-driven, not clean.

**The practical consequence for any future deep bench: the only working level control on this
pair is `--tx-peak` below ~0.005, and it is violently non-linear there.** Budget for a bisection,
not a ladder.

## What this does NOT establish

* **No payload has crossed a robust-established session**, here or anywhere.
* The −14.6 dB is **one decode**, not a floor. No seed count, no repetition.
* Both radios are on **dummy loads** — this is `SSB-pair`, not `real-HF`. No fading, no
  Doppler, no delay spread.
* The asymmetry was **deliberate and extreme** (25 dB). A symmetric deep path might select
  rungs correctly and is untested.
