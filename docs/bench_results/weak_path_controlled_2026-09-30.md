# A controlled weak RF path on the bench, and three protocol questions flown on it — 2026-09-30 (`RF-bench`)

IC-7300 ↔ FTX-1F into dummy loads, leakage-coupled, **28.580 MHz** (owner go), interlock `dummy`,
build `main` `148ada5`. Receivers: IC-7300 ATT 20 / RF 1.0, FTX-1F ATT 12 / RF 1.0 (audio −20…−35 dBFS,
never codec-starved). Coherent ladder (a, b); `--allow-cross-fs` (c).

## Making the path weak for real, and holding it there

- **Noise:** HackRF band-limited noise (`hackrf_interferer.py --mode noise`, gain 12). The tool caps
  one transmission at 300 s, so it is re-invoked every 290 s, leaving about 1–2 s gaps.
- **The HackRF only reaches one receiver.** Its noise raises the FTX-1F's in-band floor (≈ +12 dB),
  but is **below the IC-7300's own floor**: −49.3 dBFS with it on or off. The FTX-1F → IC-7300 leg is
  set by drive against the IC-7300's receiver noise, not by the HackRF.
- **The bench drifts.** Between 08:00 and 10:30 both signal paths rose ≈ 8.4 dB (no-HackRF baseline
  vs now, identical in both directions) and the HackRF's noise at the FTX-1F rose ≈ 12 dB. Receiver
  floors didn't move, and the FTX-1F's power setting fell (0.083 → 0.05), which would push the other
  way. So it's the physical leakage geometry.
- **Not a person.** A seated person moved neither leg: medians −4.0 / −3.9 dB and +10.2 / +10.2 dB,
  ±0.3 dB.
- **One-time calibration is not enough, so every run is trimmed** (`trim_legs.py`, before each run,
  HackRF on). A 2-frame burst per leg; drive stepped by the error (IC-7300 damped: it doesn't track
  drive linearly at low level); ±1 dB or the run is skipped. It converged every time (IC-7300 ≤ 4
  steps, FTX-1F ≤ 2). The in-run per-window SNR held: medians −1.1…+0.3 dB on every receiver.
- **Read the SNR from the per-window log, not the summary line.** A session's `peer_snr` summary is
  the rate controller's adjusted report (it read −4.5…−8 dB where the channel measured ≈ −1…0 dB).

## (a) Detected ACK on vs off — both legs ≈ 0 dB, both directions, 8 kB each way

| direction | ACK on | ACK off |
|---|---|---|
| A (IC-7300 → FTX-1F) | 149 s / 1 retx, 149 s / 1 retx | 159 s / 2 retx, 166 s / 8 retx |
| B (FTX-1F → IC-7300) | 238 s / 37 retx, 270 s / 36 retx | 253 s / 44 retx, 371 s / 74 retx |

All delivered bit-exact. **The detected ACK won every pairing, 4 of 4:** −8% session time in A and
−19% in B (mean 254 vs 312 s), with fewer retransmissions. Two runs per arm: consistent, small n.
This is the first detected-ACK evidence on a controlled weak path. Earlier weak-path bench claims
were confounded, either by the codec-starved FTX-1F or by path drift.

## (b) Reply window on vs off — direction B, data leg ≈ −1 dB, ack leg ≈ 0 dB, no detected ACK

| reply window | time | retransmissions | key-downs | listen windows that heard a reply |
|---|---|---|---|---|
| on | 470 s, 375 s (mean 423) | 50, 60 | 16, 17 | 11/16 (run 5) |
| off | 350 s, 317 s (mean 334) | 92, 74 | 23, 21 | 10/23 (run 6) |

All delivered. The learned window works as designed: it grows to 6–8 s and catches more replies.
That cuts retransmissions ≈ 40% and key-downs ≈ 25% (less airtime), but costs **+27% session time**.
At this point many replies are lost outright, not late, so waiting longer does not recover them.
**On delivered goodput it loses: keep it off by default.** Revisit only if airtime or channel
occupancy becomes the objective.

## (c) Robust set (`--allow-cross-fs`, detected ACK on) — short-control switches on vs off, 1 kB, legs ≈ 0 dB

| switches | direction A | direction B |
|---|---|---|
| on (`--s2-night`) | 1000 B, 618 s, 5 retx | 1000 B, 386 s, 2 retx |
| off | 1000 B, 584 s, 4 retx | **gave up** after 6 key-downs, 0 B |

**One run per arm: suggestive, not established.** It points the way `sim` predicted: the switches
rescue a session that otherwise dies. On 2026-09-29 every robust-set direction-A run delivered 0 B,
but that bench was codec-starved and the tracker fix wasn't in. Both robust runs used rungs 19/20
(the weak leg) and 7 (the other).

## Also seen

- **No station crashed in any of the 10 runs.** The stuck-carrier bound (`efc74c6`) is on `main`,
  so this is also the first bench exposure of that bound.
- **Twice a responder kept listening after a DISCONNECT** until the harness terminated it at 300 s
  (runs with the session already over). A teardown weakness: open, not chased.

## Follow-up the same afternoon (`step3b`, same method, from `main` `148ada5`)

**Detected ACK, now 4 runs per arm** (legs ≈ 0 dB, both directions, 8 kB):

| direction | ACK on: mean time / retx | ACK off | ACK on faster |
|---|---|---|---|
| A | 151 s / 2.5 | 158 s / 2.8 | 3 of 4 pairings, −5% |
| B | 258 s / 36.5 | 285 s / 54.8 | 3 of 4 pairings, −10%, −33% retransmissions |

It was faster in 6 of 8 pairings and never much worse. Of the detected ACKs keyed, 26/28 (93%) were
heard at ≈ 0 dB. A moderate, consistent win on a static path; untested on fading, on real band
noise, and at the deeper code lengths.

**Robust set, now 3 runs per arm** (1 kB, both directions): **short-control switches on: 6 of 6
directions delivered** (runs 9, 6, 8); **off: 3 of 6** (run 10 A only; run 5 neither, direction A
timing out after 35 min; run 7 both). The switches-on arm never failed. One-sided Fisher on 6/6
against 3/6 gives p ≈ 0.09: suggestive, and consistent with `sim`. The switches are ON by default
on `main` since `784fa69`, in the variant that leaves the receive windows unchanged; these bench runs
flew the earlier variant.
