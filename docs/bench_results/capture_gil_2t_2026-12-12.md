# 2t: the capture drops a block whenever the GIL is held past one block (2026-12-12, `sound-card` / `stack-sim`)

**Question.** The A13 bench ([record](a13_bench_2026-12-11.md)) logged CAPTURE GAP on the Mac mini in every session
and none on the bench-b. Is the drop rate tied to the receiver's load, and what mechanism drops a block?
Scripts: `~/fractor-bench-data/2026-12-12_2t/` (`gilcap.py`, the probe; `sitecustomize.py`, the GIL watchdog).

## From the bench's own logs

Over the mini's 155 receive windows (5116 s), 35 blocks were missing in 23 windows, one every 146 s; the largest gap was
0.111 s. The bench-b's 158 windows had none. The rate rises with the window's receive CPU fraction: 0.0044 /s at
0.15-0.25, 0.0087 /s at 0.25-0.35, 0.0142 /s above 0.35 (the middle two bins 11 against 20 blocks, p about 0.03).

## The probe

A capture-only callback `InputStream` with the station's settings (48 kHz, float32, blocksize 0 → 512, a Python
callback), on the mini's IC-7300 codec with the rig off; gaps read from the ADC timestamps as the station reads them;
30-60 s an arm, while the mini ran Step C's stack-sim lanes.

| main thread | holds the GIL per call | gaps | largest |
|---|---|---|---|
| sleeping | - | 2 in 60 s | 0.032 s |
| Python bytecode | yields every 5 ms | 2 in 60 s | 0.022 s |
| `sorted` on a list | 0.011 s | 5 in 30 s | 0.013 s |
| same | 0.021 s | 91 | 0.023 s |
| same | 0.030 s | 125 | 0.040 s |
| same | 0.052 s | 115 | 0.065 s |
| same | 0.092 s | 100 | 0.111 s |
| same | 0.494 s | 85 in 60 s | 0.518 s |

A hold longer than about one block (10.7 ms) drops audio, and the gap is the hold's length. The same holds on the
bench-b's built-in microphone (0.020 s: 87 gaps; 0.091 s: 102), on a duplex stream on the IC-7300's codec (the FTX-1F
station's form: 0.019 s: 79; 0.091 s: 100) and at `latency='high'` (CoreAudio reports 56 ms either way; 0.088 s: 102
gaps). The FTX-1F's codec was not tested: it does not enumerate with the rig off.

## Who holds it

A watchdog thread (injected through `sitecustomize`, no repo change) that sleeps 2 ms and logs every thread's stack when
it gets the GIL back more than 8 ms late, in real-time stack-sim on the laptop on `main` `b0bcb73c` (lockstep shims the
clock, so its readings there are void). MPP 10 at 3 kB: no hold past 13 ms. WGN −14 dB@3k at 600 B: holds to 25-30 ms,
the recurring holder `radio/streaming.py` `_window` (the drain under the capture's lock: it copies every sample since
the last read, so a poll after a long decode copies seconds of audio while the capture callback waits on the lock;
one sample shows the callback blocked at `with self._lock`). The callback's own buffer growth past its 60 s
preallocation also runs under that lock; the bench's gap windows were mostly 70-170 s long.

## What it means

The mechanism is shown on the hardware: any stall of the capture callback, a GIL hold or the window's lock, past one
block loses audio. The holder of the bench's 0.1 s gaps is not found: stack-sim's deepest session held 30 ms. Next is
the watchdog on a real station on the bench. The fix is a design call for 2t (capture that needs neither the GIL nor
the window's lock for longer than a block); a larger requested latency does not widen the tolerance.
