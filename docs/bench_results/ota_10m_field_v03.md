# First station v0.03 on-air contact — 10 m, 400 m, adaptive ARQ both ways

**Evidence class `real-radio-OTA`** — two independent transceivers over a real radiated path:
Lab599 **TX-500 @ 2 W** (initiator, portable, coil-loaded vertical, park) ↔ Icom **IC-7300 @
~5 W** (responder, home, coil-loaded vertical), **28.580 MHz USB-D**, ~400 m urban path,
2026-08-28 ≈ 18:41–18:43 JST. First v0.03 contact, first Fractor contact on 10 m, and the
**first time rate adaptation ran live on air** (every earlier OTA contact pinned its rung).

## Result

**Delivered and two-side confirmed:** the responder logged `delivered_bytes: 20` and printed
`received: b'FRACTOR V003 400M 2W'` — bit-exact under CRC. The initiator's queue drained and
it progressed to DISCONNECT, which only happens after the piggybacked SACK — delivery was
acknowledged over the air, not inferred.

| measure | initiator (TX-500, 2 W) | responder (IC-7300, ~5 W) |
|---|---|---|
| decodes of the peer | 2 (KEEPALIVE ×2) | 2 (CONNECT, DATA) |
| SNR@4k of those decodes | **+20.1, +19.8 dB** | **+12.6, +12.8 dB** |
| key-downs / retransmits | 10 / 3 | 10 / 0 |
| rungs used | 8 → 4 → **0 (5554 bps)**, 5 changes | [0, 2, 3, 4, 8], 11 changes |
| session close | done via bounded give-up | done via bounded give-up |

The ~7 dB SNR asymmetry is physical (2 W vs ~5 W plus antenna siting) and is the first
two-direction SNR pair the campaign has produced. Both directions were measured by the
stations themselves and carried on the wire — the telemetry that was hardcoded to 10.0 dB
before the consolidation.

The whole exchange was also captured as IQ by the co-sited Airspy HF+ Discovery
(`results/field_s2_400m/s2_400m_monitor.iq`, 10.8 GB at 768 kS/s, session at t ≈ 664–742 s;
responder bursts near full scale under AGC, the 400 m station at 300–560× the floor). Both
stations' JSONL logs are alongside it.

## What it proved

- The full v0.03 stack — RungLink ladder, AdaptiveLink rate agreement from measured SNR,
  TurnSession burst protocol — closes a two-way contact over a real radiated path.
- **Live rate adaptation works**: the initiator's report of +20 dB drove the responder's
  reply up to rung 0 (5554 bps) mid-session; the reverse direction settled on rungs 2–4.
- 2 W at 400 m has margin: nothing about this point was near threshold
  (`analyze_field_campaign.py`: the breakpoint is below the lowest power tested — the next
  runs go **down** in power, per the campaign design).

## The contact as the monitor SDR saw it

Aligning both stations' logged TX trains onto the IQ (fit residuals ≲0.3 s) reconstructs the
on-air timeline: 20 key-downs on a **~8.4 s cycle** (design intent: ~2.5 s), and **three
outright RF collisions**, all caused by decode latency — the responder decoded the first
CONNECT ~6 s after it aired, by which time the initiator was 0.5 s into re-sending it, so
CONNECT_ACK keyed on top of the retry (663.4 s); the same pattern recurs at 690.1 s
(KEEPALIVE vs DATA) and 716.6 s (KEEPALIVE vs DISCONNECT). Every successful decode shows a
2.7–6 s lag from burst-end to log. Two initiator bursts survive in the capture only as
~0.12 s stubs cut off by the responder keying over them — a collision, visible in RF. The
trimmed IQ (`s2_400m_contact_645-748s.iq`, 103 s) contains all 20 bursts including the first
CONNECT, which aired in a fade (~3 dB of wideband rms) and still decoded at +12.6 dB
in-channel.

## What it exposed (each now filed)

1. **The slot overruns are not a compute limit — they are the receive path decoding
   silence at full depth.** Measured on the M4 Max: a real burst decodes in **~70 ms**;
   thread pinning changes nothing (Apple Accelerate does not thrash like the cloud Xeon's
   OpenBLAS); Chase accumulation adds nothing measurable. The cost is structural: every
   listen window walks **9–14 slots** through the full turbo decoder — **twice** when silent
   (expected rung, then anchor rescue) — at ~70 ms/slot, ≈1.3–3 s per window, against a
   0.5 s slot budget that itself contains a fixed 0.3 s PTT allowance (0.2 s compute budget).
   The responder ran ~430 such windows idle before the contact. Both machines' measured
   spans reconcile exactly (initiator 3–8 slots → 0.48–1.47 s; responder 9–14 → 0.8–3.3 s).
   **Proposed fix (gated, not merged): skip the slot-walk when the acquisition correlator
   finds no preamble lock** — the correlator, not an energy gate, because an RMS gate would
   reject decodable deep-SNR signals the preamble is designed to find below the noise floor.
   The merge gate is a measured false-dismissal ROC for the acquisition threshold at deep
   SNR. The Phase 3 port remains desirable but would only shrink a cost that mostly should
   not exist.
2. **The station exits after one session** (v0.01's responder looped forever) — this blocked
   any second run the same outing, since the responder cannot be relaunched from the field.
3. **No clean close, again**: the final DISCONNECT/ACK exchange never completed (the
   responder decoded no frame after the DATA), so both ends tore down via the bounded
   ARDOP-style give-up — silence, not a storm, exactly as designed, but the 400 m teardown
   gap from v0.01 remains open.
4. **The IDLE-responder keepalive storm** — a fresh responder on a quiet frequency transmitted
  unsolicited KEEPALIVEs and exited (turn-protocol recovery rule applied in IDLE). Found at
  first bring-up, fixed and regression-tested the same hour (`arq/turn.py`).
5. **CAT preflight earned its place twice**: it caught the IC-7300 in voice-USB mode (audio
   never reaches the modulator — needs USB-D), and at the field end it read the TX-500's VFO
   at 26.0643 MHz after the knob spun in transport. Cost of initially distrusting that
   readback: two wasted transmit runs on the wrong frequency.
6. **`analyze_field_campaign.py` pollutes its SNR column** with silent-window noise
   measurements (reports −3.2 dB for a session whose decodes were +20 dB). Unfixed.

## Reproduce / artifacts

Initiator: `station_v0_03.py --role initiator --auto-audio --rig-model 2014
--rig-port /dev/cu.usbserial-0003 --rig-baud 9600 --doppler 0.1 --watts 2 --distance-m 400`;
responder: same with `--role responder --rig-model 3073 --rig-baud 115200` on the Mini (GUI
Terminal for mic permission). Radio prep per
[`../reference/field_campaign_v03.md`](../reference/field_campaign_v03.md) — USB-D both ends,
dial checked against the preflight readback. Logs + IQ: `results/field_s2_400m/` (gitignored).
