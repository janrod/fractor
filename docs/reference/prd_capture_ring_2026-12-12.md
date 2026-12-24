# Capture that outlives a stalled interpreter (BACKLOG 2t, alpha A3)

Status: merged 2026-12-12 (owner, after C4''; blast radius 2839 passed, 11 skipped, 2 xfailed on the merge tree `3ade8ef7`, the bench-b). Before: C4'' holds 2026-12-12 evening (`RF-bench`, [record](../bench_results/bench_evening_2026-12-12.md)): s494–s498 on `9c5e7740`, 0 capture overflows on the mini, every valid session bit-exact, overlap 0, the FTX-1F's frames whole on the AirSpy; s497 void on the path's level; the merge the owner's. Before: split built 2026-12-12 (`build/2t-capture-only` `9c5e7740`, [record](../bench_results/capture_ring_split_2026-12-12.md)): C3'' holds (33 of 33 identical, `stack-sim`); C4's mechanism measured on the AirSpy (the duplex form's frames reached the air ~1.4 s late and PTT dropped on time, so each lost ~1.46 s); C4'' no verdict (the rigs off), waits on the bench; the duplex form BACKLOG 38d. Before: C4 fires 2026-12-12 (`RF-bench`, [record](../bench_results/capture_ring_c4_2026-12-12.md)): on the FTX-1F's duplex station the ring's output path cut coherent singles to their first 0.4–1.2 s on the air (the AirSpy; `main` radiates them whole), so s484 lost its DISCONNECTs; the capture-only form held (0 gaps under main-thread holds to 121 ms). Owner: capture-only first, the duplex form its own item. Before: C3 holds 2026-12-12 on the fixed harness (`stack-sim` lockstep, [record](../bench_results/capture_ring_c3_2026-12-12.md)): C3 fired on MPM 10 seed 2 (2.22 s on one DISCONNECT, delivery identical), traced to stack-sim's one shared noise stream; with per-station streams C3' is 33 of 33 identical; C4 waits on the bench path. Before: GO (owner) and built on `build/2t-capture-ring`, C1 holds on both codecs. Before: proposed 2026-12-12 00:55 (owner asleep), for the owner's gate. The research (§2) is measured on the laptop's
built-in microphone and a virtual duplex device (`sound-card`, M2 Max); the falsifiers (§5) are written before any
build or run. Nothing is built in the station.

## 1. What is measured

On the bench the Mac mini's capture drops ADC blocks in every session, 1 a strong session and 4–6 a deep one
([2026-12-11 evening](../bench_results/a13_bench_2026-12-11.md)), concentrated in windows with 16–43 s of receive CPU
(`RF-bench`, [2026-12-11 morning](../bench_results/main_bench_2026-12-11.md)); a dropped block slips every
later symbol of a frame (s325, s334). The mechanism is shown on the hardware ([record](../bench_results/capture_gil_2t_2026-12-12.md)):
the station's capture is a Python callback that needs the GIL and the window's lock on every block, so any stall
longer than one 512-sample block (10.7 ms) loses audio, and the gap is the stall's length. A larger requested latency
does not widen that tolerance. Which code holds the bench's 0.1 s stalls is not found; stack-sim's deepest session held
30 ms (`radio/streaming.py` `_window`, the drain under the lock).

## 2. Research

**The incumbents.** ARDOP reads ALSA in a polling loop from ALSA's own ring, which the kernel fills by DMA with no
interpreter in the path: period 600 frames, "ideally call at least every 100 mS, more than 200 will loose data", an
overrun recovered by reopening capture ([prior art](prior_art_realtime_budget_2026-11-25.md) A.1). Mercury's capture
dispatcher is C, teeing into per-plane rings (A.2). Neither runs interpreted code once per audio block.

**This repo's history.** On 2026-08-20 (`af756161`) `TwoCardLink` moved from a blocking read loop to the callback,
because the loop, run in the working thread, overran the input ring under load and dropped samples silently. The
callback was taken to copy "every block in its own high-priority thread, so no samples are lost"
(`radio/hardware.py`); 2026-12-12 showed that holds only while the GIL is free within a block.

**The probe** (`~/fractor-bench-data/2026-12-12_2t/blkcap.py`, `blkduplex.py`; `sound-card`, the laptop, 15–20 s
each, the main thread holding the GIL in `sorted()` of a large list every 0.2 s). PortAudio's blocking path keeps its
own ring, filled by its native callback; a Python thread that blocks in `read` releases the GIL while it waits.

| form | requested / reported latency | hold | samples received / wall | flags |
|---|---|---|---|---|
| callback `InputStream` (the station's) | 0.5 / 0.116 s | 0.10 s | 0.9635 | none raised |
| callback `InputStream` | 0.5 / 0.116 s | 0.49 s | 0.3872 | none raised |
| blocking `InputStream`, reader thread | 0.5 / 1.482 s | 0.10 s | 1.0002 | 0 overflows |
| blocking `InputStream`, reader thread | 0.5 / 1.482 s | 0.49 s | 1.0078 | 0 overflows |
| blocking `InputStream`, reader thread | 0.05 / 0.221 s | 0.10 s | 1.0002 | 0 overflows |
| blocking `InputStream`, reader thread | 0.1 / 0.441 s | 0.49 s | 0.8147 | 29 overflows, one a hold |
| blocking duplex `Stream`, one I/O thread | 0.3 / 0.70 s in, 0.75 s out | 0.10 s | in 1.0023 | 0 overflows; 0 burst underflows |
| blocking duplex `Stream`, one I/O thread | 0.3 / 0.70 s in, 0.75 s out | 0.50 s | in 1.0100 | 0 overflows; 0 burst underflows |

A hold shorter than the reported ring loses nothing, and a longer one raises the overflow flag once per hold, where the
callback form loses the hold's length and raises nothing. The ratios above 1.0 are the reader catching up after the
timed loop ends. In the duplex rows a 3 s burst every 5 s is written ahead as far as the output ring takes it; idle
keeps at most 50 ms of silence queued, and only that idle silence underflowed (11–21 times, zeros either way, PTT off).
The output ring starts primed full, 32768 samples here.

## 3. The solution

1. **Capture-only (the IC-7300 class).** A blocking `InputStream` at a requested latency of 0.5 s, read by one
   dedicated thread that blocks in `read` and appends each chunk under the window's lock for a copy of one chunk. The
   drain (`_window`) takes the indices under the lock and copies outside it, from storage that only grows (a chunk
   list), so neither side holds the lock for longer than one chunk. The callback form is deleted.
2. **Duplex (the FTX-1F class, one stream on a combined codec).** One blocking duplex `Stream` served by one I/O thread:
   it reads what the input ring holds, keeps at most 50 ms of silence queued while idle, and writes a burst ahead as
   far as the output ring takes it. The burst's end is the last write plus the queued audio's drain, read from
   `write_available`.
3. **The loss signal.** The overflow flag of each read is counted per window (`cap_overflows`, in the place of
   `cap_adc_gaps`, which a blocking read cannot see), so a loss is logged where it happens and never silent.

The baseline copied is ARDOP's capture: a native ring read by polling, with overruns detected and recovered. The
improvement is a reader on its own thread, so the decode loop never sets the deadline (ARDOP's only deadline is a 200 ms
comment). The ring is also sized past the stalls measured: 0.2–1.5 s reported, against today's 10.7 ms.

## 4. Costs

* **No wire change.** No decision changes where nothing stalls (§5 C3).
* **The duplex burst can start up to 50 ms later** than through today's callback (the idle queue), and the station's
  declared turnaround does not count it. C4 measures it.
* **The ADC-timestamp diagnostic goes**: a blocking read carries no `time_info`. The overflow flag replaces it, and the
  recorded audio's tone breaks still show a slip after the fact.
* **Stack-sim's `netsd` stand-in** models the callback; it needs the blocking calls (`read`, `write`, the two
  `_available` counts) in lockstep. That is harness work (BACKLOG 4e: the model follows the implementation).
* **Linux is unmeasured.** PortAudio's ALSA host reads ALSA's own ring in blocking mode, so the same property is
  expected. C5 is the check, on the CM5.
* **Forecloses nothing.** A native callback (a Rust kernel through the binding) stays open if a blocking ring ever
  falls short.

## 5. Falsifiers, written before any build

* **C1 (`sound-card`, both bench codecs on their own Macs, the rig on and unkeyed):** 60 s of 0.1 s holds and 60 s of
  0.5 s holds through the built capture. Any lost sample or overflow flag at a hold shorter than the reported ring
  fires. The callback form's loss on the same codec is measured beside it as the control.
* **C2 (`sim`):** the seamless-resampling property holds on the new path (`stop()` equals one resample of the whole
  record to 1e-12, as today's tests assert), and a fake blocking `sd` whose reads stall loses nothing.
* **C3 (`stack-sim` lockstep phase C, 33 cells, one machine):** decision-identical to `main` on every cell.
* **C4 (`RF-bench`, one strong and one deep session each way, the 2t watchdog on both stations):** 0 overflows on the
  Mac mini, where `main` logged 4–6 ADC gaps a deep session; every session bit-exact; overlap ≤ 0.5 s; the
  duplex station's PTT-to-audio within 50 ms of `main`'s on the ramp's own timing read.
* **C5 (`sound-card`, the CM5):** C1 with any USB codec at hand. With none, C5 is recorded as no verdict.

## 6. Owner decisions asked for

1. **GO on the build**, both forms as one design (recommended), or the capture-only form first. The gaps are measured
   on the mini (capture-only); the bench-b's duplex station logged none, but its tolerance is the same 10.7 ms.
2. **Where the alpha stands meanwhile.** 2t is carried instrumented (owner 2026-12-11). This PRD does not change that
   until C4 holds.
