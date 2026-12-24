# The ramp's listen-before-talk on the radios: built, falsifier fails, cause measured (2026-10-21)

Dated record; not edited after the fact. Evidence class `RF-bench`, with the same setup as
[`bench_2026-10-21_v5_and_b2_drive.md`](bench_2026-10-21_v5_and_b2_drive.md). The station listens one 6 s window
before the drive-calibration ramp and waits while `modem.channel_busy.busy_in_window` hears another station (commit
`0ee6447`; fail open at 180 s).

**The falsifier, written before the run.** A session with `--calibrate-drive` at both ends has its first CONNECT
answered: 3 initiator key-downs, not session 184's 4. It must keep the same drive decisions and deliver bit-exact.

| session | IC-7300 listen | initiator key-downs | delivery |
|---|---|---|---|
| 185 | clear on the first window (6.3 s) | 4 | 3000 B bit-exact |
| 186 | busy, then clear (12.5 s, 2 windows; dumped) | 4 | 3000 B bit-exact |

Both PTTs read back 0 every time. Both rigs calibrated as in session 184: the IC-7300 uncapped, the FTX-1F at 0.22.
**The falsifier fails.**

## What the listen heard

Measured on the windows dumped in session 186 (`FRACTOR_RAMP_LBT_DUMP`, commit `bb1d3ba`). Both windows fell inside
the FTX-1F's CW ID and ramp (17:30:55.8–17:31:32.9 by the logs' start times). In-band poll power against the window's
10th-percentile floor, per 0.5 s:

| window | margin (dB) per 0.5 s | verdict |
|---|---|---|
| 1 | 6.1 5.6 4.6 5.7 5.6 5.9 0.9 1.4 1.2 2.0 1.0 1.4 | busy |
| 2 | 1.1 0.5 2.0 1.6 1.9 2.0 2.0 2.2 1.7 0.5 3.2 3.4 | clear |

- **The peer's ramp arrives only 1–6 dB above the floor, against the detector's 4 dB threshold.**
  - A ramp is quiet by design: it keys drives 0.02–0.22, up to ~24 dB below the natural drive (0.32), to find the
    ALC knee from below.
  - Its CW ID keys at drive 0.05.
  - The same path carries a normal-drive tone at 24–27 dB presence (the day's tone check).
- **A first hypothesis, the 0.3 s debounce hiding a CW ID, was falsified offline before the dump.** The station's own
  `DE JA1CALL` at 20 WPM reads busy at 6 and 20 dB.

## Reading

The listen does what an occupancy check can do: a station keying at a normal drive is far above the threshold.
That is what it is for on air (not keying a ramp over someone's transmission), though it is not measured on air
yet. It cannot hear a peer that is itself ramping, because a ramp is deliberately quiet.

Session 184's lost CONNECT is two ramps overlapping, and the overlap comes from the bench driver launching the two
stations 10 s apart. The options, for the owner:
- stagger the stations on the bench (the initiator calibrates after the responder) and treat simultaneous ramps as
  a bench artifact;
- lower the threshold for the ramp listen, at the false-busy cost of reading 1–3 dB fluctuations as signal;
- or have the ramp itself key its first steps at a level an LBT can hear.

The listen stays built and opt-in with the calibration; the dump stays as an instrument.
