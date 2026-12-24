# PRD — IR-HARQ wired into the station: falsified at the station chain, not wired — 2026-09-30

**Status: CLOSED NEGATIVE before wiring (`passband-sim`).** Owner asked 2026-09-30 night to wire
IR-HARQ into the station to TRL 4 behind a flag, on the condition that the design survives its
own review. It did not: the falsifier written before the measurement fired on every rung and SNR
measured. Nothing touches the station, the wire or a default. The extension code and the
instrument stay (parked) so the result reproduces.

## Research — what the repo already knew, and one thing it had wrong

* `fec.harq.IRScheme` reveals parity a first transmission **withheld** — increment 0 is a
  punctured high-rate subset of a rate-1/2 mother code. The shipped ladder withholds nothing:
  read from each rung's `QAMTurboConfig`, **rungs 2-8 transmit the whole rate-1/2 802.11n code and
  rung 0 a whole rate-3/4 code**; only rung 1 punctures (1944 → 1620). So the PRD sketch's "a lost
  coherent frame is repaired by a 486-bit parity increment" had no parity to send.
  `prd_ack_ir_2026-09-29.md` part 2.
* Identity needs no wire field (`ir_harq_blocker_repriced_2026-09-24.md`), and the frame header
  has no spare type or flag — NAK (4) is the only codepoint the turn protocol never sends.
* The case for IR was `shortfall_distribution_2026-09-23.md`: the median failed reception is only
  2.5-13% short. **That was measured at baseband** (BPSK + AWGN / block-Rayleigh, genie timing),
  not through the station's acquisition and turbo equalizer.

## Solution, on paper (the design that was measured)

1. **Extension parity.** `fec.ir_extension.IRExtension`: new parity over the same 972 message bits,
   one check per extension bit (`E[r] = H[r, info] · msg[π]`), decoded jointly with the failed
   frame's stored `channel_llr` on the stacked matrix `[H1 | 0 ; A∘π | I]`. LDGM rather than a
   second full copy because the 802.11n parity part is a staircase: revealing part of a second
   copy's parity constrained almost nothing (3 rescues in 55 at Eb/N0 0.6 dB, AWGN).
2. **Carriage.** Increments ride as ordinary payload (two 432-bit repairs + target byte per k=972
   frame) on the NAK codepoint in a CAP_IR session, so their bits arrive exact.
3. **Identity.** The receiver tries a repair against every held failed look and accepts only a
   decode that passes the transmitted code's syndrome, the frame CRC, and matches the target seq.

## Review — the falsifier, written before the run

A 432-bit repair costs ~0.5 of a frame; a full retransmission rescues with probability ~0.9 at a
rung's floor, ~1.1 frames per recovery. **IR pays iff P(rescue | lost, m=432) > 0.45.**

## Measurement (`passband-sim`, `scripts/run_ir_rescue_chain.py`, 256 blocks per cell)

Station chain as `run_surface_through_chain.py` builds it (keying bracket, `ccir_moderate` on the
analytic passband, 8 Hz dial, random offset in a 3x window), shipped receiver `RungLink(rung)`.
For each LOST block: the joint decode with the first m exact extension bits; and, as the
baseline, the same bits through an independent realisation (alone, and Chase-combined).

| rung | SNR@4k | FER | lost | IR 216 | **IR 432** | IR 864 | Chase | retx alone |
|---|---|---|---|---|---|---|---|---|
| 8 | −2 | 0.375 | 96 | 0 | **0** | 5 | 36 | 57 |
| 8 | 0 | 0.191 | 49 | 0 | **0** | 6 | 30 | 42 |
| 8 | +2 | 0.094 | 24 | 0 | **0** | 2 | 21 | 21 |
| 7 | 0 | 0.512 | 131 | 0 | **1** | 13 | 39 | 58 |
| 7 | +2 | 0.324 | 83 | 0 | **2** | 13 | 44 | 61 |
| 7 | +4 | 0.141 | 36 | 0 | **1** | 7 | 26 | 31 |
| 4 | +2 | 0.332 | 85 | 0 | **0** | 0 | 13 | 58 |
| 4 | +4 | 0.180 | 46 | 0 | **0** | 0 | 11 | 39 |
| 4 | +6 | 0.074 | 19 | 0 | **0** | 0 | 8 | 18 |
| 5 | +6 | 0.574 | 147 | 0 | **9** | 34 | 48 | 67 |
| 5 | +8 | 0.410 | 105 | 1 | **14** | 29 | 57 | 72 |
| 5 | +10 | 0.176 | 45 | 0 | **3** | 13 | 34 | 37 |

**P(rescue | lost, 432) is 0-13% everywhere against the 45% kill line.** Even 864 bits — about a
whole frame's cost — rescues 0-32%, below a plain retransmission's 44-95% in every cell.

**Why: the chain's failures are not near misses.** First-pass hard agreement of the stored
`channel_llr` with the transmitted codeword separates decoded from lost frames cleanly:

| rung, SNR | decoded: median (p10) | lost: median (p90) |
|---|---|---|
| 8, −2 dB | 0.867 (0.819) | 0.691 (0.783) |
| 8, 0 dB | 0.889 (0.831) | 0.665 (0.788) |
| 5, +8 dB | 0.879 (0.841) | 0.733 (0.827) |
| 7, +2 dB | 0.891 (0.838) | 0.722 (0.808) |

A lost frame carries ~27-33% first-pass bit errors (misacquisition, a fade across the frame, an
equalizer that did not converge); none of 329 lost frames reached 0.9. The baseband shortfall
study could not see this — its failures were a well-acquired frame a little short of redundancy.
Through the station chain, frame loss is an outage, and an outage wants a new observation of the
whole frame (retransmission) rather than extra parity for an observation that was mostly noise.

**Side finding, no defect:** Chase-combining a garbage first look with a good second one can do
worse than the second alone (rung 4 at +2 dB: 13 against 58 of 85). The station is not exposed:
`AdaptiveLink._to_frame` decodes the new look on its own first and combines only when that fails.

## What would reopen it

Only a receiver-level design: feeding the increment as a prior INTO the turbo equalizer's
iterations rather than to a decoder after it, where the first-pass LLRs are the handicap. That is
a research redesign of the coherent receiver, not a wiring job, and it has no measurement behind
it. The extension code (`fec/ir_extension.py`) is parked for that, with the instrument that
measured this; `scripts/tests/reachability.py` rows `ir_harq` and `ir_extension`.
