# R0: does a screen lock stop the bench-b's sound card under a play? (BACKLOG 2af, 2026-12-11)

Evidence class: `sound-card` (the bench-b's own audio; nothing keyed, nothing radiated). Registered in
[the PRD](../reference/prd_output_stall_2026-12-11.md) §4 before the run. The fix (exit 5) was already on `main`
`104f2d53`, so R0 ran two arms at once on the same output: `raw` (sounddevice's own `sd.play` + `sd.wait()`, `main`
before the fix; a wait still pending 30 s after the play began counts as "hung") and `fixed` (`SoundDeviceAudio.play`).
Each looped a 5 s, 1 kHz tone at −60 dBFS with 1 s gaps. The lock was `pmset displaysleepnow` mid-tone, with the system
held awake (`caffeinate -i -s`). Driver: `~/fractor-bench-data/2026-12-11_bench/r0_play.py`, notes in `k11.zsh`.

## Result: not reproduced, no verdict

| output | lock | plays per arm after the lock | non-ok | longest play |
|---|---|---|---|---|
| built-in speakers | 09:33:13, ioreg `CGSSessionScreenIsLocked=Yes` | 30 + 88 over 10 min, past the 300 s lock delay | 0 | 5.26 s |
| FTX-1F's USB codec (rig on, never keyed) | 09:47:00, locked `Yes` | 39 over 4 min | 0 | 5.32 s |

* coreaudiod logged no error and needed no restart (up since 09:31:58 throughout).
* The codec run was stopped at 09:50:54, before its lock delay ran out (09:52), when the owner had to leave. In s450
  the err-35 line came within seconds of the lock, so the delay may not matter. That is unknown.
* The FTX-1F was read over CAT once before the codec run (VOX 0, PTT 0, 28.580 MHz PKTUSB), so a tone into its codec
  could not key it. CAT was not touched during the run. Both rigs were powered off at 09:51 (PTT 0, then `set_powerstat 0`).

## Invalid, recorded

A first dry run at 08:08–08:10 read "hung" on the raw arm. The bench-b had idle-slept at 08:08:00
(`pmset sleep 1`, display off 08:07:55 once the Pi WS session stopped its keep-awake). The process was frozen, the card
was not stopped. The fixed arm never ran (an import path, fixed). Both are kept under `/tmp/r0/invalid` on the bench-b.

## What it means

A forced display-off and lock alone did not stop either output in 157 plays per arm across two locks. The s450 and
2026-12-10 breaks (coreaudiod re-configuring the FTX-1F's codec as the lock fell) have a trigger R0 did not reproduce:
a hypothesis is the idle path (display sleep after 10 min without input) rather than `displaysleepnow`, or the
capture stream a station holds open beside its play. The fix stands on the trace and S1–S3 (`sim`). B1, a station
session under a lock, remains the on-air check, and R0 remains no verdict as registered (fewer than 5 locks, none broke).
