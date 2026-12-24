# PRD — the PTT guard: un-key when the station dies (O1 fix)

**Status: shipped 2026-10-18 (owner: "just make that"); both falsifiers pass ([record](../bench_results/ptt_guard_2026-10-18.md)).** Evidence:
[`o1_kill9_ptt_latch_2026-10-17.md`](../bench_results/o1_kill9_ptt_latch_2026-10-17.md).

## 1. The problem, measured

A `kill -9` of a keyed station leaves CAT PTT latched (`RF-bench`, IC-7300 and IC-705, 2026-10-17).
The station's rigctld runs in its own session by design (`radio/hardware.py` `HamlibRig.start`, so a
terminal Ctrl-C cannot race the station's own release), survives the kill, and holds the port and
the PTT state. Nothing un-keys the rig until a person or a new process sends `T 0`.

## 2. Research — the baseline copied and the improvement

* **Baseline:** every incumbent on a CAT-PTT radio (WSJT-X, fldigi, Pat, JS8Call, all over hamlib)
  relies on the rig's own TX time-out timer for a hard death; hamlib has no release-on-client-death.
  PACTOR's hardware controllers carry their own watchdog. `prd_hamlib_rig.md` §3.2 item 4 named a
  separate heartbeat process as the future hard-death fix and left it out of v1.
* **Improvement:** a guard process, spawned beside rigctld, that watches the station's PID and, the
  moment it is gone, sends `T 0` through rigctld, verifies the readback, then stops rigctld. The rig's
  time-out timer stays the backstop for a death of the guard itself or of the whole machine.

## 3. The solution and its cost

* `radio/ptt_guard.py`: `python -m radio.ptt_guard --station-pid S --rigctld-pid R --port P`. It
  polls every 0.2 s. Station alive: wait. rigctld gone: exit (the station closed cleanly, or someone
  reaped the daemon). Station gone and rigctld alive: `T 0`, read `t` until it reads 0 (up to 5 tries),
  then SIGTERM rigctld's process group; every step on stderr, into a file beside the station's log.
* `HamlibRig.start` spawns it in its own session, after rigctld accepts a connection; `close` and the
  start-failure paths stop it. A clean exit keeps today's order (PTT off over the live socket, confirm,
  stop the daemon); the guard then sees rigctld gone and exits without sending anything.
* Costs: one more process per station; a PTT-off from the guard after a clean exit is harmless; PID
  reuse inside one 0.2 s poll is the residual race. No wire, ladder or default change beyond the
  station now running the guard, which is what the owner asked for.

## 4. Review — falsifiers, written 2026-10-18 before the build

* **Unit (`radio/tests/test_ptt_guard.py`), a fake rigctld on a loopback port:** a dead station
  makes the guard send `T 0`, read back 0 and stop the daemon; a live station makes it send nothing;
  a gone daemon makes it exit. Any other outcome fails the build.
* **Bench, `RF-bench`, the O1 procedure re-run** (IC-7300 here, FTX-1F on the bench-b, 28.580 MHz
  PKTUSB into dummy loads): `kill -9` the station 1 s into a CONNECT key-down. The fix fails if PTT
  reads 1 on a direct serial readback 2 s after the kill, or if any rigctld or guard process is left.
  The design predicts `T 0` within 0.5 s of the kill.
* Reachability: a `required` register row proving the station's `HamlibRig` path starts the guard.
