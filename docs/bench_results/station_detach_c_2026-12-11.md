# Option C built: the station outlives its console (D1–D4)

Evidence classes: `stack-sim` (D1–D3) and `RF-bench` (D4). The [PRD](../reference/prd_station_detach_2026-12-11.md)
(GO on option C, owner 2026-12-11) registered D1–D4 before any build; D4's bench form was written into the driver
(`~/fractor-bench-data/2026-12-11_bench/k11.zsh`, 05:29) before its key-down. Tree: `build/station-detach` `6f3d7303`
on `main` `0dfeeecf`.

## What was built

* The console starts its station in its own session with its output in a file beside its log, and passes it the
  station lock (`procs.ProcRunner(out_path=, pass_fds=)`). Before, the output was a pipe to the console, the likely way
  a station followed a dead console within 3–7 s ([stack-sim](ui_crash_a6_2026-12-11.md), [bench](bench_a6_2af_2026-12-11.md) K).
* The console's presence is one API connection that sent the new `attach` command (`session_ctl._ConsoleLink`); the
  daemon counts them (`station_api.StationApi.consoles`). A console that dies closes it with the process.
* A daemon a console starts (`fractor_tnc.py --console`) answers calls only while a console is attached: the last one
  leaving ends an idle listen, drops the rig jobs it queued and lets the contact in progress finish; one attaching
  again resumes answering as asked. A Pat host's `LISTEN ON` while detached does not override it.
* A console starting beside a running station reattaches (`station.json` names it, the API's `hello` confirms its pid):
  its log replayed into a fresh reducer with nothing re-filed, the dead console's in-progress Sent record adopted and
  finished from the first `session` record after its log offset, the log and output followed live; Stop reaches it
  by pid. A deliberate quit still stops the station.

## D1–D3 on `stack-sim` (`scripts/stacksim/ui_crash.py`, six runs)

The stand-in console (the console's own `SessionController`) sends 3000 B to B and is SIGKILLed 0.2–2.8 s into its
station's first DATA key-down; then B calls the detached station; then a second console starts beside it.

| kill (s) | D1: delivered bit-exact, s after the kill | A key-downs closed on the medium | D2: A key-downs on B's call | D3: reattached, same station |
|---|---|---|---|---|
| 0.2 | yes, 34.2 | 5 of 5 | 0 | yes |
| 0.8 | yes, 34.2 | 5 of 5 | 0 | yes |
| 1.0 | yes, 33.2 | 5 of 5 | 0 | yes |
| 1.6 | yes, 33.2 | 5 of 5 | 0 | yes |
| 2.2 | yes, 32.2 | 5 of 5 | 0 | yes |
| 2.8 | yes, 32.2 | 5 of 5 | 0 | yes |

D1 holds (6 of 6, bar 5 of 6, no key-down left unclosed), D2 holds, D3 holds. D3's rigctld clause reads on the two
runs that ran alone (5 before, 5 after); four runs overlapped another run, whose daemons entered the count. The
station's output reads "console: the last console left; answering paused" at the kill.

## D4 on the bench

The IC-7300's station started by a stand-in console on the Mac mini (`a6_console.py`, the console's own controller and
`.env`), 20480 B to the FTX-1F (a plain responder), the console SIGKILLed 1.0 s after the first DATA `tx` (06:26:55);
the station left alone 75 s after its `session` record; then a second console (`a6_console2.py`, same data directory).

| clause | result |
|---|---|
| D4a: every IC key-down after the kill released "confirmed", every IC carrier within its airtime + 1.0 s | **holds**: 11 key-downs, all "confirmed"; on the AirSpy each carrier ran 0.3–0.4 s under its declared airtime (14.25 s against 14.658, 13.5 against 13.894) |
| D4b (reported): the FTX-1F received the 20480 B bit-exact | **yes**: 12 key-downs, 0 retransmits, the session ended 156.5 s after the station's start |
| D4c: no IC carrier from the `session` record + 15 s to the second console | **holds**: no IC carrier after the DISCONNECT (154 s) to the record's end (358 s) |
| D4d: the second console reattaches to the same pid, its Stop ends the station, no rigctld left, PTT 0 | **holds**: reattached and attached, phase "delivered" replayed, Stop "clean" (SIGINT, 0.75 s), no rigctld, `rigctl t` 0 |

Rigs powered off after (PTT 0, then `set_powerstat 0` on both).
