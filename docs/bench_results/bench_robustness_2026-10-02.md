# Bench robustness, two machines — 2026-10-02 (`RF-bench`)

FTX-1F on the laptop, IC-7300 on the Mac Mini, both into dummy loads at 28.580 MHz PKTUSB,
IC-7300 4.7 W / FTX-1F 5 W (external power), shipped defaults (detected ACK, short control,
`--taps 12`, max burst 8). Band noise from a HackRF beside the IC-7300's feed line
(`hackrf_interferer.py --mode noise`, gain 20, RF amp off). Builds `7034cda` (runs) and
`61a7fd7` (rung 18 check). Data: `~/fractor-bench-data/bench_robustness_2026-10-02/`.

| run | what | result |
|---|---|---|
| 200 kB IC-7300 → FTX-1F | endurance, no interferer | **200 000 B delivered, stream CRC verified, 0 retransmissions**, 174 key-downs, 1537.8 s = **1040 bps end to end** (rung 7, 1269 raw) |
| 200 kB FTX-1F → IC-7300 | first attempt | **gave up after 38 key-downs** — the Mac Mini's screen lock zeroed the IC-7300 station's open input (below) |
| 200 kB FTX-1F → IC-7300 | rerun, Mac Mini held awake | **200 000 B delivered**, 16 retransmissions, 176 key-downs, 1292.8 s = **1240 bps end to end** (rungs 6/7) |
| fade, shallow | 20 kB, FTX drive 0.075, noise 60–340 s | **20 000 B, 0 retransmissions**, 183 s; leg +11.6 → +6.5…+7.5 dB, sender stepped rung 6 → 7 within one burst |
| fade, deep | 20 kB, FTX drive 0.019, noise 60–340 s | **20 000 B intact**, 655 s = 244 bps; leg −0.8…0 dB → −4.0…−2.9 dB; 140 retransmissions over 37 key-downs (late-reply defect, below) |
| new rung 18 | P9 geometry vs `18-m2`, high SNR | **2/2 bit-exact** each (in-burst +3.2/+4.7 dB) — keys and decodes through the SSB chain; floor not tested here |

## Two findings

**1. A screen lock kills an open input stream (host, not protocol).** In the first FTX-1F → IC-7300
attempt the responder decoded 26/26 bursts 8/8 at +4…+9 dB, then heard nothing: its capture is
exact digital zero from 09:44:42.56. The Mac Mini's own log has the screen lock at 09:44:42.1
(display sleep 10 min + 300 s lock delay). A stream opened after the lock (the reverse run) was
unaffected. Mitigations now in place: `caffeinate -d -i` on the station Mac; a keyed two-way tone
check before every run (≥ 10 dB tone presence each way; measured +24…+34 dB); a two-ended watchdog
that alerts on 2 missed windows at either station. The station has no dead-input (all-zero)
detector — a candidate defect fix.

**2. Near rung 8's floor the responder replies one burst late (protocol).** In the deep fade the
IC-7300 found every burst's onset ~1 s into its window (CFAR 30–84) but never registered its end:
`burst_end` stays unset and the window stops 23–33 s after opening — at the 24.7 s listen ceiling
or after the sender's NEXT burst — against a 12.5 s burst. The sender's reply window closes ~6.5 s
after its own burst, so it retransmits, and only every other burst is acknowledged. The pattern
held after the noise lifted (leg ~0 dB), so it is a property of operating near the floor, not of
the interferer. Hypothesis: the end-of-burst detector is energy-based, and at ≤ 0 dB@4k the burst
is too close to the noise for an energy drop to show. Fix candidates (design, Research → Gate):
predict the burst end from the first decoded header's burst length, or decode frames as they
arrive and act on the end-of-turn flag. Relates to H2 (reply-time search). The session survives;
it pays about half its throughput.

Also seen: rung 8 decodes 8/8 at −4.0 dB@4k on this flat channel, 4 dB below its declared 0 dB
floor (declared on `ccir_moderate` fading, which costs that much). The responder's first reply in
the deep run went out on rung 5 (16-QAM) and the FTX-1F missed it at ~+15 dB. That is NOT the
known AMP2 overload: the owner confirmed the FTX-1F is on AMP1. Open.

## Afternoon: interference at a ~0 dB leg

Same bench, build `7d4a71f`, FTX-1F drive 0.034 (recalibrated: the morning's 0.019 read −5.2 dB
after the whip was moved, a ~5 dB coupling shift — that run was aborted and parked as
`ABORTED_qrm_control_drive0.019_leg-5dB`). The IC-7300 measured the FTX-1F at −0.7…−0.2 dB with
no interference. 20 kB, FTX-1F → IC-7300, interference 60–340 s at HackRF gain 20, each run gated
by the two-way tone check. Coherent ladder only (no `--allow-cross-fs`), so no robust fallback.

| run | result | wall | sender key-downs / retx |
|---|---|---|---|
| control, no interference | **20 000 B delivered** | 547.7 s | 34 / 113 |
| pulsed noise (0.5 s on / 1.5 s off) | **20 000 B delivered**; 5–8 of 8 frames per burst | 614.7 s | 36 / 130 |
| CW carrier at 1500 Hz, shipped default (whitening off) | **gave up, 0 B**; the IC-7300 decoded 0 frames once the carrier was on | 254.2 s | 10 / 56 |
| control, `--whiten` both ends, no interference | **20 000 B delivered** — no visible cost; leg read +0.3…+2.1 dB against the control's −0.7…−0.2, so the better figures are not attributable to whitening | 447.5 s | 28 / 64 |
| CW carrier, `--whiten` both ends | **gave up, 0 B** — but reception was restored: 7, 8, 6 frames per burst at the IC-7300 | 470.5 s | 16 / 96 |

Readings:
* **Pulsed noise costs about 12% more airtime, not the link.** It also pushes the receiver's SNR
  report the wrong way (−0.3 → +0.5 dB while decodes fall), the effect the mode was built to show.
* **A co-channel carrier kills the shipped station at this leg.** `whiten_qrm` works on real radios
  — first `RF-bench` evidence, reception 0/8 → 6–8/8 — but it ships off.
* **With whitening the session still died, and the cause is finding 2.** The IC-7300's late
  acknowledgements now landed *while the FTX-1F was transmitting its retransmission* (160.3 s
  inside 151.8–164.4 s; 187.7 s inside 186.2–198.8 s), so the sender never heard one and exhausted
  its give-up budget with the data getting through. Whitening plus a fix for the late
  end-of-burst detection is what this regime needs; neither alone is enough. Mechanism and
  proposed fix: `docs/reference/prd_late_reply_2026-10-02.md` — the late reply is a burst whose
  LAST frame (the only one carrying `end_of_turn`) was lost, not a blind energy tracker.

**Not run:** a fade below rung 8's flat-channel floor. The HackRF
reaches at most +3.9 dB of noise rise at the IC-7300 (best whip position along the feed line), so
deeper fades need the wanted signal weakened further or conducted noise.

## Night: rung 18 (P9 geometry) vs `18-m2` at its floor, through real radios

FTX-1F → IC-7300, no interference, depth by FTX-1F drive alone (peak 0.0021 → steps 0/−3/−6 dB),
6 frames per arm per step, arm order alternating, decoded with the shipped receiver; SNR@4k from
capture energy (`energy_snr.py`), build `cc52c61`. Data: `r18_long/`.

| step | new rung 18 | `18-m2` (pre-re-point) |
|---|---|---|
| 0 dB | 6/6, median −16.6 dB | 6/6, median −17.3 dB |
| −3 dB | 6/6, median −21.4 dB | 6/6, median −18.4 dB |
| −6 dB | **6/6, median −22.8 dB** (range −28.8…−20.4) | **0/6, median −20.0 dB** |

At the deep step the new geometry decodes every frame at a median −22.8 dB while the old fails every
frame at −20.0 dB (Fisher exact p = 0.002), consistent with the declared floors (−22.5 vs −20.0).
The re-point's floor holds on hardware. **Narrowed 2026-10-03, still open:** at the lower drive
steps the old geometry measures stronger by capture energy, though the radio chain is flat
330–1500 Hz (±0.3 dB, `passband_tones/`). The difference is not a property of the geometry:

* **Transmitted power is identical.** Normalised to unit peak, as `--tx-peak` keys them, the two
  carry the same average power (−2.87 vs −2.86 dB) and the same envelope crest factor
  (3.66/3.67 dB).
* **The gap depends on drive.**

  | step | new − old, median | Mann-Whitney p |
  |---|---|---|
  | 0 dB | +0.7 dB | 0.34 |
  | −3 dB | −3.0 dB | 0.015 |
  | −6 dB | −2.8 dB | 0.065 |

  A waveform property would show at every step.
* **The estimator is noisy here.** At this depth it scatters 1.4–3.4 dB per frame at a fixed
  drive. The burst adds only ~1.4% to the in-band power, so a 1% noise-floor drift moves it by
  dB.

Remaining candidates: the FTX-1F's response at very low audio drive, and estimator variance.
The comparison is decided by decodes at measured SNR, which this does not change.
