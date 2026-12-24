# PRD — O5: the host interface (owner decision 2026-10-13: copy the ARDOP/VARA TCP shape)

**Status: design (2026-10-13); nothing built.** Research: [`prior_art_host_interface.md`](prior_art_host_interface.md)
(the vendors' interfaces summarised from memory: verify every verb and port against the current
specifications and Pat's source before Step 1 ships). The owner chose the two-port TCP shape; this
note answers the research note's three open questions and lays out the build.

## 1. Decisions this design takes (for the owner to overrule)

1. **VARA's verb set on 8300/8301** (command port, data port = command + 1).
   * Mercury chose VARA compatibility so that Pat and Winlink Express drive it unchanged; copying
     that is the incumbents' answer.
   * ARDOP's verbs can follow as an alias table later.
   * Step 1 verifies against Pat's VARA driver whether it accepts a non-VARA identity string and
     which bandwidth verbs it requires.
2. **Destination addressing rides in the CONNECT payload** (O7, added to the v5 bundle). VARA's
   `CONNECT <mycall> <target>` names the station called; today any responder with the session id
   answers. The responder answers only a CONNECT that names it (or one that names no target, while
   v4 peers remain).
3. **The modem keys the radio, always.** The host never keys.
   * `PTT ON/OFF` lines are status only.
   * A host that asks the modem to delegate PTT is refused with an error line.
   * Every key-down still goes through `radio.band_plan.check_transmit` on the read-back dial, the
     antenna interlock, the callsign, the station ID and the watchdog: the interlocks stay inside
     the modem, whoever drives it.
4. **The process model becomes a daemon.** `scripts/stations/fractor_tnc.py` owns the rig, the audio
   and the ports, and runs one session at a time using the existing `live()` session engine:
   * `LISTEN ON` runs the responder duty cycle, the shape of today's `serve()`;
   * `CONNECT` runs an initiator session to the named target;
   * data written to the data port is the session's message; bytes received are written back.

## 2. The verb subset for Step 1

| host → modem | effect |
|---|---|
| `MYCALL <call>` | sets the callsign (validated as today) |
| `LISTEN ON` / `LISTEN OFF` | responder duty cycle on/off |
| `CONNECT <mycall> <target>` | initiator session to `target` (needs O7 on the wire) |
| `DISCONNECT` / `ABORT` | clean close / immediate unkey and drop |
| `VERSION` | identity line |

| modem → host | meaning |
|---|---|
| `CONNECTED <mycall> <target> <bw>` / `DISCONNECTED` | session state |
| `BUFFER <n>` | bytes queued not yet acknowledged; 0 only on end-to-end CRC-32 verified delivery |
| `PTT ON` / `PTT OFF` | status only |
| `BUSY ON` / `BUSY OFF` | the listen-before-talk sensor's verdict |

## 3. Steps and falsifiers, written 2026-10-13 before any build

1. **Daemon skeleton + parser, no radio.** The command and data ports are driven by a test client
   against a simulated pair (`arq.wallclock_sim`).
   * Falsifier: a 3 kB message delivered bit-exact with `BUFFER` reaching 0 only after the peer's
     `delivery_complete`, and no key-down request that bypasses `check_transmit` (asserted with a
     spy).
2. **Real station engine on the dummy-load bench.**
   * Falsifier: Pat's VARA driver completes a message exchange between the two bench stations; if
     Pat refuses the identity, the alias table is the fix, not a fake VARA version string.
3. **Sky:** one Pat-driven exchange on air (with A3).

## 4. Costs

* A long-running process now owns the rig. A crash must leave PTT released: O1's kill-9 test
  becomes a precondition for Step 2.
* O7 is a wire change: it waits for, or rides, the v5 version bump.
* A host can queue far more data than a deep robust session can move. `BUFFER` makes that visible
  but does not cure it (P9).

## 5. Evidence log

* 2026-10-13: **Step 1 built** (`scripts/stations/fractor_tnc.py --sim`, `scripts/tests/test_fractor_tnc.py`): the
  two TCP ports, VARA's verb subset, a simulated engine (protosim carrying the host's own bytes; `arq.protosim.run_one`
  gained an optional `payload`). The Step 1 falsifier passes in `sim`:
  * a 300 B message is delivered bit-exact;
  * `BUFFER <n>` is reported on arrival and reaches 0 only after verified delivery;
  * `PTT` from the host is refused, and so is a `CONNECT` before `MYCALL`;
  * bytes outside a session are dropped.

  Next is Step 2: the real station engine on the bench. O1's kill-9 PTT test is its precondition.
