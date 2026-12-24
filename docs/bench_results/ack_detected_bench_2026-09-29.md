# The detected ACK on real radios — 2026-09-29 (`RF-bench`)

IC-7300 (10 W) ↔ FTX-1F (3 W, AMP1) into dummy loads, leakage-coupled, 7.065 MHz, interlock
`dummy`, `two_station_exchange.py` (`TAPS=12`, `MAX_BURST=8`), a 20 kB incompressible message
each way, `DETECTED_ACK=1` on both stations for the "on" arm (`--detected-ack`, negotiated as
`CAP_DETECTED_ACK`). Bench SNR@4k ≈ 31 dB (IC-7300 → FTX-1F) and ≈ 18 dB (FTX-1F → IC-7300);
data flew rung 5 throughout. Build: branch `ws-h/detected-ack` at `4c60376`.

## The clean set (runs 10–13, interleaved off/on/off/on, no other job on the machine)

| arm | runs | detected ACKs sent/heard | delivered | retx | ACK airtime/session | keyed airtime | wall time |
|---|---|---|---|---|---|---|---|
| off | 10, 12 | — | 20000 B bit-exact ×4 | 0 | 21.3 s | 93.3–95.3 s | 156.6–167.0 s (mean 161.4) |
| on | 11, 13 | **48 / 48** | 20000 B bit-exact ×4 | 0 | **16.2 s (−24%)** | **88.2 s (−5.5%)** | 152.0–155.2 s (mean **153.5, −4.9%**) |

Every acknowledgement between bursts went out as a 0.54 s code at the anchor instead of a 0.96 s
coded rung-5 KEEPALIVE; every 4th and the completing one stayed full, as designed. The −5% sits
inside protosim's prediction for a strong coherent path (+1…+10%); the large predicted gains
(+28…+47%) are near a floor and in fades, which a 18–31 dB bench cannot produce.

## What the first nine runs found (each fixed, each with a regression test)

- **Runs 1–4: the feature never engaged.** Instrumented (`dack` reason logged per key-down): every
  reply was declined as a ±13.5 dB "drift" — the bench's own path asymmetry. One reference served
  both the receiver's sent report and the sender's read one, so each end overwrote it with the peer's
  report of the other direction. Symmetric simulator scenarios and a symmetric dry run could not
  show it. Fixed (`24f1155`), asymmetric-path test added.
- **Run 5: the live station crashed on the first detected ACK** — its receive printout reads
  `f.type.name` on everything heard. Fixed by giving the marker a `type` (`4dce8c5`).
- **Run 7: 2 of 14 ACKs missed**, each costing an 8-frame resend. Replayed from the dumped
  captures: both started 1.53 s into the window, past the 1.5 s search (the ACK's 0.3 s lead
  silence plus the FTX-1F's slow reply); a 3 s search finds them at statistic 212 vs threshold
  26.5. Search widened to 3 s (`4c60376`, +0.1 dB of threshold).
- **Run 8: one lost data burst** (FTX-1F → IC-7300), recovered by resend; the window was empty at
  the listener and the burst undecodable at the responder. Flown with the full test suite running
  (load 22 on 12 cores) — not attributable, and absent from the clean set.
- Runs 5–9 were flown under that contention and are not used for the comparison.

## Still open

- A weaker bench path (lower drive) to reach the regime where the simulator predicts the large
  gains; then the two-machine bench (FTX-1F on a second computer), then 6 m.
- `RF-bench` only: nothing here is on-air evidence.

## Weak path, same evening (runs flown 18:39–19:26; `RF-bench`)

**Lever, measured before flying:** moving the dummy loads changed nothing (32.7 / 18.5 dB, the
bench SNR is the transmitter's own noise riding with its leakage), so each receiver's front end
over CAT was used as the dial — IC-7300 ATT 20 + RF gain 0.9 / 0.8 / 0.7 / 0.6 / 0.55 →
10.7 / 7.1 / 3.7 / 0.0 / −2.5 dB; FTX-1F ATT 12 + RF gain 0.30 / 0.28 / 0.26 / 0.24 → 7.2 / 2.6 /
0.0 / −2.6 dB (rung 8 one-way). AWGN-like: no fading. 8 kB incompressible message each way,
`MAX_BURST=8`, coherent ladder only (no `--allow-cross-fs`).

**Corrected 2026-09-30: the FTX-1F half of that dial is not an RF SNR.** Re-measured one-way
(IC-7300 → FTX-1F, ATT 12): RF gain 1.0 / 0.8 / 0.6 all read **+27 dB** with the codec at −14…−30
dBFS; at **0.26 the audio falls to −70 dBFS (~20 distinct 16-bit levels)** and the reading drops to
+3 dB because the floor is now the codec's, 80% of it outside the signal band. The frames still
decode (8/8), but it is not a weak radio path, and it exposed a receiver defect (below). The
IC-7300 half holds up: its audio stays at −34 dBFS and 96% of its floor is in-band (IF-filtered),
so its reading is real receiver noise. `night_bench_2026-09-30` captures.

**7 dB set (runs 1–4, rungs 6–7):** 8/8 directions 8000 B bit-exact, 0 retx; **16/16 detected ACKs
heard**; ACK airtime −23%, keyed −5.4% (63.1 → 59.7 s), wall −3.2% (112.0 → 108.4 s) — the same
shape as the strong bench.

**0 dB set (runs 5–8, rung 8 on its own floor, no fallback below it):**

| | off (runs 5, 7) | on (runs 6, 8) |
|---|---|---|
| direction B (IC-7300 acks into FTX-1F) complete | **0/2** | **2/2** |
| its acknowledgements heard | 5/11 coded (and 0 — run 7 never connected) | **10/11 detected**, 4/10 coded |
| direction A complete | 0/2 | 0/2 |

The detected ACK got through about twice as often as the coded KEEPALIVE on the same path at the
floor, and that was the difference between completing and failing in direction B. **Confounded
(2026-09-30):** those acknowledgements were received by the FTX-1F at RF gain 0.26, whose energy
tracker was blind (below). The detected ACK's own correlator search does not use the tracker; the
coded KEEPALIVE's window does. Two runs per arm: suggestive, not established. The comparison
wants a re-fly on a receiver whose tracker works.

**Direction A failed in every arm. The cause is a receiver defect exposed by the codec-starved
FTX-1F, not the reply window — corrected 2026-09-30.** This section first read it as a late reply:
the FTX-1F answered ~2.9 s after the IC-7300 unkeyed, and the IC-7300 listens 3.08 s. The lateness
was real, but it was a symptom. The streaming receiver's energy tracker measured **full-band**
RMS. At RF gain 0.26 a decodable burst read only **1.25× the floor**, under its `on_mult` = 1.35
(in-band it reads 1.96×), so no carrier was ever declared and no burst end detected. Every window
ran to its listen ceiling: the first data window truncated a 12 s burst at 3–4 of 8 frames, later
windows ran 27–166 s and swallowed several re-sends, and the stations desynchronised. The slow
decodes were the FTX-1F grinding through damaged and colliding windows.

Tested on 2026-09-30, 10 of 10 direction-A runs failed. Each check excluded one cause:

- **Acknowledgement leg under the floor:** falsified. Lifting it to +0.1…+1.1 dB still failed.
- **IC-7300 transmit chain:** clean. The AirSpy decoded its bursts bit-exact at +49 dB.
- **Damaged frames:** they aren't. Real noise at +2…−2 dB decodes 88/88.
- **Tracker:** replaying the captures through an in-band tracker latches at the burst and drops at
  its end, as on clean captures.

Fix: `ws-h/tracker-inband`. The 2026-09-29 reply-window PRD's bench case rests on this artefact;
see its correction.

Also open: the same 0 dB case with the robust rungs available (`--allow-cross-fs`), where the
controller can leave rung 8 and the simulator predicts the large gains.
