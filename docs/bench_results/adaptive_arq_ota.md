# Adaptive-rate ARQ over the air — the capstone (2026-08-23)

Bench backlog item #4 (`docs/archive/project_tracker.md`): the whole hybrid-PHY stack as **one adaptive link
over real RF**. The `RateController` selects the operating point from the receiver-measured SNR; each
selected rung's frame is flown over the 915 MHz HackRF link (clone TX → Pro RX) and decoded with the real
`arq.frame.Frame` framing + CRC; failures retransmit. This ties together everything validated on the
bench (floor mode, the coherent QAM ladder, the coherent-depth fixes) into the adaptive system.

![Session screenshot: the adaptive-rate ARQ capstone trace — 8PSK→QPSK→BPSK→floor as the channel fades, a retransmit at the floor rung, then climbing back to QPSK, message reassembled bit-exact across all four PHY families](../photos/milestone_adaptive_rate_arq_capstone.jpeg)

*The capstone, as it ran: the `RateController` descending the ladder as the SNR fades,
retransmitting on the floor-rung CRC failure, and climbing back — every rung decoded over
the real HackRF link, the message reassembled bit-exact across the coherent QAM ladder and
the non-coherent floor mode.*

## Result — a fading message delivered across all four PHY families, bit-exact

A 4-fragment message is delivered as the channel fades and recovers. Each PHY mode's frame was flown once
over real RF and cached; the loop drives the `RateController` from the real measured SNR (1-step lag, as
on a real link), decodes the selected rung's real-RF frame at the current channel SNR, checks the CRC,
and delivers or retransmits.

```
step chSNR | mode   bps | realRF | measSNR | note
  0   +16 | 8psk   2184 |  OK  | +15.3  | deliver 'FRACTOR '
  1   +10 | 8psk   2184 |  OK  |  +9.5  | (dup)
  2    +6 | qpsk   1523 |  OK  |  +6.9  | deliver 'adaptive '
  3    +3 | qpsk   1523 |  OK  |  +3.4  | (dup)
  4    +2 | bpsk    803 |  OK  |  +3.9  | deliver 'rate '
  5    -3 | bpsk    803 |  OK  |        | (dup)
  6    +0 | floor   250 |  FAIL|  +0.0  | CRC FAIL -> retransmit/adapt
  7    +8 | floor   250 |  OK  |  +6.6  | deliver 'over-the-air!'
  8   +16 | qpsk   1523 |  OK  | +15.2  | (recovered)

fragments delivered over real RF: 8psk, qpsk, bpsk, floor   retransmits: 1
reassembled message: 'FRACTOR adaptive rate over-the-air!'
```

The controller descends the ladder **8PSK → QPSK → BPSK → floor** as the SNR fades, **retransmits on the
CRC failure** at the floor rung, and **climbs back** when the channel recovers — every rung decoded over
the real link, the message reassembled bit-exact across the **coherent QAM ladder AND the non-coherent
floor mode**. That is the hybrid PHY working as one adaptive ARQ link on real hardware.

> **Note — the per-rung bps here are the `RateController` ladder-advertised rates** (its `DEFAULT_LADDER`
> operating points: 8PSK 2184, QPSK 1523, BPSK 803, floor 250 bps) — the numbers the controller *selects*
> on. The speed-ceiling run (`speed_ceiling_ota.md`) reports slightly different bps for the same
> constellations (e.g. QPSK 1625, 8PSK 2269) because it measures the info rate at *that* test's own OTA
> framing (200-symbol preamble + pilots every 48). Same PHY, two bps accountings: **ladder-advertised**
> (here) vs **measured-at-framing** (speed ceiling).

## What this exercises end-to-end over real RF

- **RateController** mode/rate selection driven by the **real measured SNR** (`info.snr4k_db`), with the
  1-step feedback lag a real link has.
- Every PHY family decoded **over real RF**: coherent 8PSK/QPSK/BPSK (turbo-equalized, `QAMTurboLink`)
  and the non-coherent FSK **floor** — through the shared coherent OTA chain + the floor OTA chain, both
  with the two-stage fine-CFO and (coherent) the timing-tracker gate.
- Real `arq.frame.Frame` framing + **CRC** on every frame; **retransmission** on CRC failure; a
  multi-fragment message **reassembled** from the real-RF decodes.

## Honest scope

- **Forward link over real RF** (clone→Pro); the reverse SNR report is taken from the real per-frame
  measurement and fed back in-process. A fully bidirectional handshake over the air (DATA one way, ACK
  the other) was validated separately for a fixed mode (`hackrf_arq_handshake.py`, prior work) and the
  full closed-loop two-station adaptive ARQ in sim (`arq/two_station_sim.py`); this capstone adds the
  **adaptive PHY ladder driven by real measured SNR over real RF**.
- **16-QAM/64-QAM** are validated bit-exact over real RF (`speed_ceiling_ota.md`) but are Doppler-gated
  in the controller, so with Doppler unknown the moderate-safe ladder caps at 8PSK here.
- **Floor at bench baud** (R=1, ~0 dB static floor — the coherent↔floor handoff point). The deep −18…−26 dB
  *flutter* floor is sim/passband-validated (`floor_mode_ota.md`); its frames are 0.6–2.6 GB at 2 Msps,
  infeasible to fly.
- 915 MHz is not an HF ionospheric channel — that's Monkey #2 (the real radios, deferred).

## Reproduce

`hackrf_adaptive_arq.py` (fly + cache the per-mode real-RF frames) then `hackrf_adaptive_arq_loop.py`
(the adaptive delivery loop over the cached frames). Devices/recipe: `hackrf-ota-bench-quirks` memory.
