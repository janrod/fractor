# O1: a `kill -9` mid-key latches CAT PTT on both Icoms (2026-10-17)

Dated record; not edited after the fact. Evidence class `RF-bench`. BACKLOG O1 (alpha blocker 6),
the test `prd_hamlib_rig.md` §5 item 1 asks for, CAT-via-rigctld wiring only. Owner go 2026-10-17
("Go, both rigs"); the owner watched each rig's TX lamp.

**Setup.** Both transceivers into dummy loads, 40 m, 7.0535 MHz PKTUSB:
* IC-7300 on the laptop, CAT `/dev/cu.usbserial-0003` at 115200 (hamlib 3073), 10 W;
* IC-705 on the bench-b, external 13.8 V, CAT `/dev/cu.usbmodem1201` at 115200 (hamlib 3085),
  5 W. First run of the station on an IC-705: its `.env` written this day, dry run `WIRING OK`.

**Procedure** (one script per rig; the station keys through its own interlock, the script never
keys). Start `station_v0_03.py --role initiator` from `.env`. When it prints `TX 1:` (the line just
before PTT), wait half the announced key-down and `kill -9` the station process. Then read PTT
through the rigctld the station started, release with `T 0` through it, stop that rigctld, and read
PTT directly on the serial port.

**Measured.**

| | IC-7300 | IC-705 |
|---|---|---|
| key-down announced | rung 8 CONNECT, 2.0 s | rung 8 CONNECT, 2.0 s |
| `kill -9` at | 1.0 s into it | 1.0 s into it |
| rigctld after the kill | alive (own session, pid 25402) | alive (pid 68540) |
| PTT via rigctld, +1.0 s / +2.4 s after the kill | **1 / 1** | **1 / 1** (+1.1 / +2.5 s) |
| TX lamp (owner) | lit until the `T 0` | lit until the `T 0` |
| `T 0` via the surviving rigctld | released, +4.5 s after the kill; reads 0 | released, +3.9 s; reads 0 |
| direct serial PTT after stopping rigctld | 0 | 0 |
| `stty -a` on the CAT port | `hupcl` | `hupcl` |

**Verdict.** The prediction in §5 holds for CAT PTT: a hard-killed station leaves both rigs keyed,
held past the burst's own end, until something sends `T 0`. Nothing in today's station does that
once its process is gone. The rigctld it starts survives by design (`start_new_session=True`, so a
terminal Ctrl-C cannot race the station's own release) and keeps the port and the PTT state.
* The keyed rig radiates nothing while latched here, because no audio reaches it after the kill;
  the hazard is a transmitter held in TX (deaf, and keying whatever audio arrives next) until a
  timer, an operator or a new process releases it.
* The release path works: any client of the surviving rigctld, or the serial port once rigctld is
  stopped, un-keys it in one command.
* Not measured: the RTS and raw `--ptt-rts` wirings (§5 items 1–2; they need the rigs' USB SEND
  menu set to RTS), each rig's own time-out timer, and the PRD's cadence ratio (item 4).

**Consequence.** O5 Step 2 (a long-running TNC owning the rig) had this test as its precondition:
a crash must leave PTT released, and today it does not. The fix is a design change for the owner
(a separate guard process that un-keys and stops rigctld when the station dies, and the rig's own
time-out timer as a backstop), not a defect fix.

Raw: station logs `scratchpad/o1_7300.jsonl` (laptop session scratchpad) and `/tmp/o1/o1_705.jsonl`
(bench-b); not kept in the repository.
