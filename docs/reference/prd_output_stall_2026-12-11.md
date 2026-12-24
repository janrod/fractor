# A sound card that stops in a key-down (BACKLOG 2af, A2)

Status: closed 2026-12-12 (owner: BACKLOG A2 closes on the merged fix). Before: B1 no verdict again 2026-12-12 evening (`RF-bench`, [record](../bench_results/bench_evening_2026-12-12.md)): the FTX-1F keyed 8 times under a 10 min lock, no err-35, 12288 B bit-exact; the lock did not break the stream. Before: merged 2026-12-11 (owner, before R0 and B1; blast radius 3651 passed); built on `fix/2af-output-stall` (S1-S3 hold, `sim`; S4 structural: stack-sim's `netsd` has no callback context, so its
wait is unchanged, lockstep unrun); R0 no verdict (two locks, the built-in output and the FTX-1F's codec, 157 plays per arm, none stopped; [record](../bench_results/r0_output_stall_2026-12-11.md)); B1 unflown. Before: GO on (1)-(3) with a new exit 5
(owner 2026-12-11, through questions). Before: proposed 2026-12-11. Its falsifiers below were registered before any
build or run. The trace (§1) is read from the s450 record and the library source; the bench-b reproduction (R0) is
unflown. The measurement it rests on: [L, the screen lock under s450](../bench_results/bench_a6_2af_2026-12-11.md).

## 1. What is measured, and where the station blocks

On the bench (`RF-bench`, s450), a screen lock on the bench-b broke coreaudiod's stream on the FTX-1F's codec
(AUHAL err 35). The responder's log reads, in order:

* 7.36 s: `ramp_lbt clear=True reason="record failed: PortAudioError"`. The listen before the drive-calibration ramp
  could not record, and the rule fails open ("a station that can never transmit is the worse failure"), so it keyed.
* 7.41 s: `ptt on what=id`, the CW ID keyed for 5.6 s through `run_transaction` → `SoundDevice.play`.
* 20.94 s: the PTT watchdog tripped at its 13.4 s bound and dropped PTT from its own thread.
* Nothing more until the SIGTERM at the session cap (1028 s).

At 7.4 s no streaming capture is open yet, so `SoundDevice.play` takes its `sd.play` path, not the duplex one
(`radio/hardware.py`, `play`). That path calls `sd.wait()`, and sounddevice 0.5.6's wait is `self.event.wait()` with
no timeout: the event is set by the stream's finished callback, which a stopped card never calls. The main thread
therefore blocks for ever. It never reaches the `TxArmError` handler that would end the station on exit 4 after a
watchdog trip. The duplex path already has the bound: `cap.play(timeout_s=audio_s + 5.0)` raises when the card
stops calling back.

Two further facts limit what a fix can do:

* The card does not come back by itself. Every capture after a lock raised −9986 until the owner restarted
  coreaudiod (2026-12-10 s421/s422/s431, 2026-12-11 tone a). 2ab's re-initialisation without that restart does not
  help: re-initialising PortAudio does not restart coreaudiod.
* The watchdog held the rig safe throughout. The hazard is a station that is hung and says nothing, not one that
  stays keyed.

## 2. What the incumbents do, and the baseline copied

None of the prior-art files covers a sound card that dies under a key-down. The baseline is the repo's own: 2ab's
capture stall. A capture that stops delivering is re-opened once, and if it still delivers nothing the station ends
on `CaptureStalled`, a clean exit. The duplex play path already bounds its wait the same way.

## 3. The proposal

1. **A bounded `sd.play` path.** Wait for the finished callback for at most `audio_s + 5.0` s, the duplex path's
   bound. On a timeout, abort and close the stream and raise `PlaybackStalled`, a `RuntimeError` beside
   `CaptureStalled`. `run_transaction`'s `finally` already releases PTT, so a raise leaves the rig un-keyed and
   verified.
2. **A stalled card ends the station on exit 5 (new), `EXIT_AUDIO`,** with one line: `*** STOPPING: the sound card
   stopped during a key-down (…); restart coreaudiod or replug the codec, then restart the station ***`. The service
   loop treats it as terminal, as it treats 3 and 4. A re-listen two seconds later would find the same dead card,
   because only a coreaudiod restart recovers it. The console reads the `***` line as it reads every stop (U5).
3. **The ramp's listen-before-talk does not key on a record failure.** A sensor that raised is not a clear channel.
   The fail-open rule stays for a busy channel past its bound, its intent. A record failure re-tries once after 2 s,
   then ends the station as in (2), with the reason "the sound card would not record".

Cost: one exit code and one `***` line; no wire change. What it forecloses: a station that rides through a dead card
waiting for coreaudiod to come back. Nothing measured shows that coming back without a restart.

## 4. Falsifiers, registered before the build

* **R0, the reproduction (trace, ungated):** on the bench-b with the rig off, a 5 s tone at −60 dBFS through
  `SoundDevice.play` on the built-in output, in a loop. `pmset displaysleepnow` lands mid-tone. The hang is shown when
  a play has not returned 30 s after its start. If no play hangs in 5 locks, the built-in output does not reproduce
  the codec's failure: R0 is recorded as no verdict, and S1 runs on a fake only. The owner restarts coreaudiod after
  each lock that breaks a stream.
* **S1 (`sim`, a fake `sd` whose callback never fires):** `SoundDevice.play` raises `PlaybackStalled` within
  `audio_s + 6` s. The test fails on `main`, which hangs; a thread timeout makes it fail fast.
* **S2 (`sim`):** a station whose play raises `PlaybackStalled` exits 5 within 10 s, prints one `***` line, and
  leaves PTT released "confirmed". The serve loop does not restart it.
* **S3 (`sim`):** the ramp's listen-before-talk with a raising `record` does not key; the station exits 5 after its
  one retry.
* **S4 (no regression, `stack-sim` lockstep phase C):** decision-identical to `main` on every cell, because nothing
  there raises.
* **B1 (`RF-bench`, after the merge):** L re-flown on the bench-b with `pmset displaysleepnow` under a session. The
  responder exits 5 within 15 s of the err-35 line, PTT 0 on both rigs. A hang past 60 s fires B1.

## 4a. As built (2026-12-11)

The bound polls sounddevice's own finished-callback event (`_last_callback.event`, private; a test pins it) against
`time.monotonic`, not a thread's join: a stand-in without that context (stack-sim's `netsd`, whose lockstep clock is not
the wall's) keeps its own `wait()`, so stack-sim's path does not change. On a stall the stream is aborted from a daemon
thread, never joined. Not covered, for B1 to read: the next `sd` call, or PortAudio's own exit handler, may block on the
dead stream after the `***` line and the PTT release.

## 5. Open for the owner

* GO on (1)–(3), or (1)–(2) only, keeping the ramp's listen fail-open on a record error.
* Exit 5 as a new code, or exit 2 (preflight) re-used. A new code is recommended: 2 re-listens after 15 s in the
  service loop, and a dead card will not fix itself.
