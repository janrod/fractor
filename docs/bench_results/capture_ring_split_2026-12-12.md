# 2t split: C3'' holds, C4's mechanism measured, C4'' no verdict (2026-12-12)

Evidence: `stack-sim` (lockstep, the Mac mini) and `RF-bench` (AirSpy HF+ copies of s488/s489, re-read). BACKLOG A3,
[PRD](../reference/prd_capture_ring_2026-12-12.md). After [C4](capture_ring_c4_2026-12-12.md) the owner chose the
capture-only form first.

## The split

`build/2t-capture-only` `9c5e7740` (main `c3ba9ae9` plus the split): a capture-only station (the mini, the IC-7300's
split codec) reads a blocking PortAudio stream through the I/O thread, the form C1 and C3' held on. A duplex station
(the bench-b, the FTX-1F's one codec) keeps `main`'s callback stream and `play()` verbatim. The duplex callback
records ADC timestamps again, so its window keeps the CAPTURE GAP fields; the capture-only window reports the ring's
overflow. Tests: one fake stream, blocking for capture-only and calling back for duplex; the nine duplex tests are
`main`'s; one new duplex ADC-gap test. Blast radius 2833 passed, 3 skipped, 2 xfailed.

## C3'' (`stack-sim` lockstep, registered 10:20 before the run)

A = `main` `c3ba9ae9`, B = `9c5e7740`, harness B's, phase C (11 cells × seeds 1–3, 3000 B, cap 1800 s), the mini,
one `.env`. **Holds**: 33 of 33 pairs identical, `lockstep_diff` exit 0 (10:22–10:33). Goodput per cell as on C3'
(WGN 20 1295.5 bps, WGN 0 240.9–315.1 bps).

## C4's mechanism: the frames reached the air late

`keydown_envelope.py` (bench folder) matches every key-down the FTX-1F's station logged to the AirSpy's copy (50 ms
bins, segments over the floor + 3 dB). It aligns on the drive ramp's seven tones, then reads each frame's start delay
and radiated length. Validated on both known inputs (s488 cut, s489 whole) before use:

| tree | the ramp's tones | the frames (CONNECT, rungs 3, 7, 8, 11, 13) |
|---|---|---|
| `main` (s489) | on the air 0.16–0.26 s after the logged start, whole | 0.21–0.39 s after, whole (0.25–0.39 s short: the bins and the logged padding) |
| 2t's duplex form (s488) | 0.21–0.30 s after, whole | 1.54–1.75 s after, every one ~1.46 s short of its airtime, robust and coherent alike |

So the C4 record's "cut to their first 0.4–1.2 s" is the burst's start radiated until PTT dropped on schedule. The
duplex form queued each frame's audio about 1.4 s behind the key-down, and its drain estimate released PTT on the
logged airtime. The virtual loopback's "whole, about 1.4 s late" is the same delay with nothing to cut it. Why the
frames queue late and the ramp does not is not measured. Hypothesis: the idle silence the I/O thread kept queued
filled the codec's whole output buffer rather than 50 ms. The duplex form is a new item after the alpha (BACKLOG 38d).

## C4'' (`RF-bench`, registered 10:20, amended 10:38 and 10:39): no verdict

Both stations on `9c5e7740`. With the owner leaving, the sessions ran unattended from a wall clock on each station
machine (`auto.zsh`), s490 FTX-1F initiating 6144 B, s491 IC-7300 initiating 20480 B, the AirSpy on the mini.
The tone checks at the strong setting read IC→FTX +11.7 dB@4k and FTX→IC −16.9 dB@4k at 10:36 (the morning read
+4.5 / +15.3), and at 10:42 IC→FTX +12.3 and FTX→IC nothing; the FTX-1F was found off at ~10:40 (the owner powered it
back on). The rigs were then powered off by the owner. Each station's PTT release met a dead CAT link (s490 initiator
91 s, s491 initiator 36 s), and the FTX-1F's station then stopped on its card. No session flew, so C4'' has no
verdict; the rigs are off and C4'' waits on the bench.
