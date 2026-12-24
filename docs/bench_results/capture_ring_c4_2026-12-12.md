# 2t's C4 on the bench: the capture ring holds, its duplex output cuts coherent frames (2026-12-12 morning)

Evidence class: `RF-bench` (28.580 MHz into the dummy loads; the IC-7300 on the Mac mini, a capture-only station; the
FTX-1F on the bench-b, a duplex station), the AirSpy HF+ on the laptop beside the IC-7300's dummy for s488 and s489.
C4 is the capture ring's bench falsifier ([PRD](../reference/prd_capture_ring_2026-12-12.md) §5), registered at 08:41
in the bench driver before its first session, with three trace amendments (09:30, 09:38, 09:49) before each trace
session. Both stations ran under the GIL watchdog. Rigs off at 09:55.

## The path first

The 08:31–08:40 tone checks found the FTX-1F deaf to the IC-7300 at the FTX-1F's ATT 12 (−9.3 dB@4k with ATT 0) while
the reverse leg held its dawn level (−16.6 dB), so the forward coupling is weaker than at 05:40 for no found reason
([record](watchdog_lock_width_bench_2026-12-12.md)). With the attenuators out (setP5) the tones read +4.5 / +15.3
dB@4k, and every session below flew there. The owner offered 50.535 MHz; it was not needed.

## The sessions

| session | tree, initiator | delivered | key-downs, retx | data rungs | capture gaps (mini) | largest main-thread hold (mini) |
|---|---|---|---|---|---|---|
| s483 | 2t `d969890a`, IC-7300 | 20480 B bit-exact, 910 s | 18, 35 | 8–10 | 0 of 18 windows | 100 ms |
| s484 | 2t, FTX-1F | 0 B (see below) | 18, 11 | 8, 12, 13 | 0 of 12 | 121 ms |
| s487 | `main` `c3ba9ae9`, FTX-1F | 20480 B bit-exact, 111 s | 5, 1 | 2, 11 | 1 of 9 (19.5 ms behind a 42 ms hold) | 42 ms |
| s488 | 2t, FTX-1F, the AirSpy recording | stopped at 464 s, as s484 | — | 3, 11, 8 | — | — |
| s489 | `main`, FTX-1F, the AirSpy recording | 20480 B bit-exact, 134 s | 5, 4 | 13 | 1 of 9 | 66 ms |

No overlap past 0.00 s, 0 tracebacks, PTT 0 after each. s483 is the ring's own case: the mini's main thread held the
GIL for up to 100 ms (203 holds logged) and the capture lost nothing, where `main` loses a block behind a hold past one
10.7 ms block (s487 and s489 again).

## s484: C4 fires

s484 delivered every byte to the mini's responder (its KEEPALIVE at t = 572 s acknowledged the whole compressed message,
2624 B), then missed all three of the FTX-1F's DISCONNECTs, so it never closed and never wrote the file: 0 B, not
bit-exact. C4 fires by its letter. Before them it had missed every coherent single the FTX-1F keyed (rung 13 ×5, rung 12
×3) and decoded every robust frame (rung 8) and the one six-frame rung-12 burst (5 of 6).

The mini's dumped windows hold each missed burst where the initiator's frame lands, 8–10 dB@4k at the FTX-1F's 12.5 Hz
offset, and no coherent rung decodes them offline (the T/2 receiver or the symbol-spaced one), where the same ring's
rung-12 dump decodes 5 of 5. So the audio reached the capture, and the frames in it were broken.

## s488 and s489: the AirSpy names the side

The AirSpy heard both rigs. Its own copy decodes the IC-7300's CONNECT_ACK (rung 3, 20.6 dB@4k) and does not decode
the FTX-1F's rung-3 DATA frames (acquired at 13–16 dB@4k), so the frames were broken on the air, not in the mini's
capture. Its envelope, 50 ms bins, of every FTX-1F key-down:

| tree | key-down | airtime | at full level on the air |
|---|---|---|---|
| 2t (s488) | rung 3 DATA ×3 | 1.99 s | 0.40–0.45 s, then ~20 dB down for the rest of the key-down |
| 2t | rung 11 DATA ×5 | 2.76 s | 1.15–1.20 s |
| 2t | rung 8 DATA (robust), the drive ramp, the CONNECT | 13.3 s, 3.0 s, 4.2 s | whole |
| `main` (s489) | rung 13 DATA ×1 | 3.4 s | 3.00 s, whole |
| `main` | rung 13 DATA ×5 | 14.7 s | 14.25 s, whole |

The drive calibration chose peak 0.150 for the coherent rungs on s484, s487 and s488 alike, the rig, its settings and
the path were the same, and the station's own play timing reads each burst handed over in its airtime (first feed
within 7 ms, 0.26 s drain wait, PTT released after). So 2t's duplex output path loses the coherent singles' audio after
their first 0.4–1.2 s on the FTX-1F's codec, which `main`'s callback path does not. The mechanism is not found: through
a virtual loopback (`ZoomAudioDevice`) the same play delivers the whole burst at full level, about 1.4 s late; an
acoustic test (laptop speaker to microphone) could not separate the path from the room in its control.

## What this decides

C4 fires, traced to the duplex form's output. The capture-only form held everything C4 reads on the mini. Owner
2026-12-12 (through questions): capture-only first. The ring serves capture-only stations, a duplex station keeps
`main`'s callback path, C3 re-runs and C4 flies again on the split; the duplex form becomes its own item, traced later
with the AirSpy.

Raw: `~/fractor-bench-data/2026-12-12_bench/` (`c4_s48*.out`, `s48*/`, the driver's amendments in `b.zsh`), the AirSpy
records `s488_air.iq` and `s489_air.iq` beside them (complex64, 192 kS/s), `air_vs_mini.py`.
