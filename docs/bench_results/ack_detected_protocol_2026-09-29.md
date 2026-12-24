# The detected ACK, implemented and falsified — 2026-09-29 (`sim`, protosim)

Step 2 of `docs/reference/prd_ack_ir_2026-09-29.md` (owner gate 2026-09-29: build and prove, ship
call on delivered goodput). This is the IMPLEMENTATION, not the earlier pricing model
(`ack_detected_session_price_2026-09-29.md`): the real `TurnSession` and `AdaptiveLink` code with
`--detected-ack` on both ends, and only the air interface stood in by `protosim.StatDackPhy`.

**What was built** (branch `ws-h/detected-ack`, behind `--detected-ack`, negotiated as
`CAP_DETECTED_ACK = 1 << 5`):
- `modem/detected_ack.py` — M = 8 PN codes on the coherent passband; detector with a closed-form
  Gamma threshold that matches simulated noise (106.80 vs 106.80 at 4096 chips, P(fa) 0.05).
- `arq/turn.py` — the receiver keys a code in place of an IDLE KEEPALIVE only when the burst was
  received WHOLE (its `end_of_turn` frame held, pointer one past it), never for a completing burst,
  at most K − 1 = 3 in a row and 48 frames between full frames, and only within ±3 dB of the last
  full report. The sender rebuilds the acknowledgement from what it knows it sent, SUPPRESSES the
  covered chunks rather than retiring them, and the next full acknowledgement retires or releases.
  Tag = the expected pointer's low bit; rate = hold / up / down by 1 dB (VARA's ACK1/2/3).
- `arq/link.py` — `DackPhy` keys the code at the anchor's 48 kHz with the keying bracket, at the
  design length for the floor of the rung the control would have flown; the listener tries each
  design length over the first 1.5 s of its window (the bench's measured reply arrival).

**Found while building** (each would have been a defect on air):
- A stale detected ACK cannot occur by construction (a station that heard nothing re-keys a full
  *robust* KEEPALIVE), so the alternating-bit counter first designed was withdrawn — counters would
  desync on the first lost ACK.
- An empty SACK bitmap is not "all received": a lost burst TAIL has no hole.
- The rebuilt frame must carry the PEER's last-keyed `rate_idx`: carrying our own made the link's
  peer-rung mirror move the sender onto rung 16 at −15 dB (FER high), 28% more key-downs and no
  gain, until fixed.
- In 600 B sessions the whole message is one burst, answered in full by design, so the pricing
  model's gain there was optimistic; the gain is on the acknowledgements BETWEEN bursts.

- **The station dry run (real audio, `passband-sim`) found what protosim structurally could not:**
  the detector "found" an ACK code inside the peer's ordinary coded KEEPALIVE in every exchange
  (22 key-downs against 6, still bit-exact — the guard held). Three fixes, each measured on strong
  +20 dB coded KEEPALIVEs, false detections per 60 frames at 256 / 1024 / 4096 chips:
  window-wide noise estimate (as built) → rung 8 38/33/28, rung 0 53/1/0; per-segment energy
  normalisation alone was not enough (statistic 27.8 vs threshold 25.8); **DC-balanced code
  segments** → rung 0 and rung 7 0/0/0, rung 8 5/7/0 (BPSK at our own chip rate, the closest
  waveform to ours); and **decode first, detect only when nothing decoded**, so a strong frame
  never reaches the detector. Where the detector does run on an undecodable rung-8 frame
  (−3…+3 dB) it trips 0–2/60 — inside the 1e-2 envelope F1/F2 were run at. After the fixes the
  dry run matches the baseline key-down for key-down on a compressible message, and on a 3 kB
  incompressible one keys four detected ACKs (0.54 s each) where the baseline keyed coded rung-7
  KEEPALIVEs, bit-exact, same 16 key-downs.

**Result, default matrix + deep fades, 8 seeds** — 44 wins, 0 losses over 80 pairs; 0 integrity /
liveness / exception violations: static+12 1.10, static+4 1.01, 20% loss 1.02, drift 1.02,
fade→−6 **1.28**, fade→0 1.07, rung 8 on its floor (h6-static0) **1.47** (75 → 50 s), deep robust
−15 dB **1.17** (3172 → 2700 s), fade→−13 1.01, fade→−18 1.05.

**By message length** (8 seeds, bit-exact in every run):

| scenario | 600 B | 2 kB | 5 kB | 15 kB |
|---|---|---|---|---|
| h6-static0 (rung 8 at 0 dB) | 1.47 | 1.47 | 1.45 | 1.51 |
| fade +6 → −6 dB | 1.00 | 1.02 | 1.26 | 1.38 |
| static +12 | 1.00 | 1.00 | 1.07 | 1.04 |
| static +4 | 1.00 | 1.00 | 1.01 | 1.03 |

**Falsifiers, written before the build (PRD step 2):**
- **F1 integrity — did not fire.** Worst-case false ACKs (always the expected tag) injected at 1%
  and 5% per armed window: 0 integrity violations, 0 sessions completing with wrong bytes over 160
  sessions (5 and 25 injections); a session test injects one at every opportunity, bit-exact.
- **F2 cost of the guard — did not fire at the stated 1e-2** (every scenario ≥ baseline). At 5%
  (50× the design rate) the two deepest fades drop to 0.93× / 0.97×: real headroom, finite.
- **F3 rate precision — did not fire.** hold/up/down vs a genie carrying the exact report,
  16 seeds: 1.000–1.068× on static+12, drift, rung 8 at 0 dB and both fades (kill: < 0.95).
- **F4 tag independence — did not fire.** 402 noise false alarms from the real detector spread
  evenly over the 8 codes; 0.371 land on the expected tag (design 3/8 = 0.375; kill > 0.5).

**Not yet evidence of anything on air.** The fate of a detected ACK is drawn from the route rung's
FER (conservative); the real detector has only been validated in `passband-sim`. Next: the bench
two-way session with `--detected-ack` on both stations (PRD step 4), then the ship call.
