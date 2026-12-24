# Two station defects found on T3's soak: a held station's finished sessions, and a `rigctld` on every interface (2026-12-14 night)

Dated record; not edited after the fact (addenda stamped). BACKLOG 2ai, T3. Defect fixes, not gated (CLAUDE.md "Design
discipline": they restore existing intent), found and fixed unattended under the owner's overnight mandate. Evidence
classes as marked per section; the laptop is an Apple M2 Max, the Mac mini an M2 Pro.

## (a) A held station kept every finished session's link stack until a full collection (`stack-sim`)

**What showed it.** Soak 2 of the [daemon soak](daemon_soak_2026-12-14.md) runs `main` with the decoder memory fix
(`90b633d5`) on the mini. Its responder's footprint climbed about 15 MB a session: 720, 729, 784, 807, 840 ... 1224 MB
by session 33. A 9-dump tracemalloc run of the same tree on the laptop read flat (traced 410–577 MB, footprint
667–891 MB, sessions 1–8). That instrument ran `gc.collect()` before each dump, which was the difference. Read to its
stop at session 80, soak 2's footprint is a sawtooth: it climbs to 1.32 GB and falls to 0.64 GB when a full collection
runs, so on `main` it is bounded, not a leak, and its registered growth bar holds (below).

**What it was.** A census hook (`gc.DEBUG_SAVEALL` once a minute, a 6-session serve run on the laptop) found each
finished session's whole link stack in cyclic garbage: one `AdaptiveLink`, its `TurnSession`, 21 `RungLink`s with their
modems, acquirers and decoders, about 290 objects referencing about 19 MB of arrays. A second hook walked the garbage
from the `AdaptiveLink` back to itself:

* `AdaptiveLink._robust_ctl_links[(7, 96)]` is a `RungLink` whose `frame_ok` is the bound method
  `AdaptiveLink._phy_frame_ok`;
* `TurnSession.command_of` is the bound method `AdaptiveLink.command_for`, and the link's `pre_receive` is a lambda in
  `build()` closing over the `TurnSession`.

Both are callbacks by design. Reference counting never frees a cycle, and CPython's cyclic collector schedules its
full pass on object counts, not bytes. So a long-lived station (`--serve`, the TNC) kept each finished session's
arrays until a full collection happened to run. With the dense parity-check matrices (fixed 2026-12-13,
[record](responder_memory_2026-12-13.md)) that was 3–8 GB. Without them it is about 15 MB a session, up to
~0.7 GB of dead sessions above the live set before a full collection clears them.

**The fix.** `run_held` (the one session path of `serve()` and the TNC's engine) runs a full collection before it
builds the next session's link (`_collect_finished_session`, `scripts/stations/station_v0_03.py`). At that point
nothing decodes and nothing is keyed. It logs `session_gc` (objects collected, seconds; `station_v0_03.md`). The
alternative, weak references at both cycles, touches the link's hot callbacks in several places for the same effect;
the test below names the cycle, so its removal would show. Tests in `scripts/tests/test_station_session_gc.py`:
* a station's link is still alive after its last reference goes with the collector off, and the boundary collection
  frees it;
* `run_held` collects before it builds.

**Soak 2 read by its rule at its stop** (sessions 1–80, stopped after session 80 at 02:38 to soak the fix; session
81 was cut short, its samples in the last window): 80 of 80 bit-exact, sessions 20–50 footprint median 1162 MB (min
1006) against the last 30 sessions' 915 MB (min 637), −21%; fds 141 throughout; the bar "sessions 20–50 under
1.5 GB" holds (1162 MB). Its PTT and turnaround bars are read from `serve_run`'s summary, which an interrupted run
does not write; soak 3 reads them on the fix.

**Measured on the fix** (`fix/session-gc`, 12 sessions, the laptop, no hook): 12 of 12 bit-exact, the footprint flat at
375–574 MB over the run (17 samples, the last 397 MB). Each collection freed 290–291 objects a session in 9–24 ms. The
session-boundary turnaround read 0.57–0.64 s, against 0.64 s on soak 1's old form.

## (b) The station's `rigctld` listened on every interface, and a foreign loopback listener took its connection (`sim`)

**What showed it.** In the laptop's 30-session tracemalloc run, initiator 3 died at start: "rigctld closed the
connection" on its first command. The PTT release banner followed, its socket dead.

**The trace.** A loop of `HamlibRig.start` / `close` on the Dummy rig, as the station builds it, with `lsof` and
`netstat` read at any failure before the cleanup ran (the laptop, Hamlib 4.7.2): 1 failure in 600 starts, then 1 in
1500 (the first loop a different form, `rigctld` alive and no connection accepted in 6 s). At the traced failure
another app was already listening on `127.0.0.1` at the probed port: a VS Code helper, and in a second snapshot
Claude Code's IDE server. `rigctld` binds its default, the IPv6 wildcard, which BSD lets coexist with a specific
`127.0.0.1` listener. The station connects to `127.0.0.1`, so the kernel handed the connection to the more specific
listener, the other app, which closed it. The same snapshots show the daemon listening on `*:<port>`: any host on the
LAN that finds the port can connect and send `T 1`. The station's own docstring calls it "the loopback TCP port
rigctld is listening on". The TNC daemon already binds localhost for this reason (`test_pat_mode.py`).

**The fix** (`radio/hardware.py`):
* `rigctld` is started with `-T 127.0.0.1` (`HamlibRig.LISTEN_ADDR`) and the port probe binds that address. Checked
  against the real daemon: it listens on `127.0.0.1:<port>` alone, and beside a foreign `127.0.0.1` listener its bind
  fails (rc 1), so 2ae's fresh-port retry takes over. A foreign IPv6-wildcard listener no longer blocks it, since the
  more specific address wins. Both `rigctl -r 127.0.0.1:<port>` and `localhost:<port>` still reach it.
* `start()` completes a handshake on each connection before it counts the launch: the station's first command,
  `\set_cache 0`, which `rigctld` answers itself. Any `RPRT` (a rejection from an older Hamlib included) proves the
  daemon; anything else stops the launch and draws a fresh port. This is needed because the connect can reach a
  foreign listener's backlog before `rigctld`'s own bind has failed: the rewritten 2ae test failed without it,
  coming up on the taken port.
* The printed recovery command reads `rigctl -m 2 -r 127.0.0.1:<port> T 0`.

Tests in `radio/tests/test_hamlib_rig.py`: `-T 127.0.0.1` in the argv; a foreign `127.0.0.1` listener on the first
port makes `start()` come up on a fresh one and read PTT from `rigctld`; the daemon refuses a connection on the
machine's LAN address. With `test_ptt_release.py` and `test_ptt_guard.py`, 49 passed. The same 1500-start loop on
the fix tree: 0 failed, and no launch needed the handshake's retry (no foreign listener drew a probed port this time;
at the rate before, 2 in 2100, a clean 1500 is expected a quarter to a third of the time, so the loop
shows no regression and the unit test shows the cure).

## The blast radius

On `401dcb95` it failed once in 3720 (`test_station_dead_card.py`, `run_held`): the new function had been inserted
between `run_held` and its `@_exit_on_dead_card()` decorator, so a dead card in a held session no longer ended the
station on exit 5. Fixed (the decorator back on `run_held`); the result on the fixed tree is in the commit that
merges it. Soak 3 runs `c6114462`, which carries the misplaced decorator: it changes only the dead-card exit path,
which stack-sim does not exercise, so soak 3's memory and session readings stand.

## What this does not show

The collection's timing on a Pi (9–24 ms on the M2 Max) is unmeasured. `rigctld -T` is checked on Hamlib 4.7.2
(Homebrew) and 4.5.4 (Debian 12's `libhamlib-utils`, in a container: `-T, --listen-addr=IPADDR ... default ANY`), the
range the alpha meets; the handshake against a real rig's `rigctld` is unflown. Neither fix was flown on the bench.

**Addendum 2026-12-14 04:34 JST.** Merged `797fea29` under the owner's overnight mandate; the blast radius on that tree read 3717
passed, 3 skipped, 2 xfailed. Soak 3 on the fix (the mini, 150 sessions) holds every registered bar: footprint median
671 → 659 MB, the collection a median 32 ms (max 52 ms), turnaround 0.63 → 0.61 s, 150 of 150 bit-exact; the
in-process soak passes on `3f5589a5` (1340 sessions, 821 → 715 MB) ([soak record](daemon_soak_2026-12-14.md)).
