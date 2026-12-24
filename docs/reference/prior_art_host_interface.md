# Prior art — how HF modems plug into host programs

**Status: research note for BACKLOG O5 (2026-10-06).** Owner direction the same day: Fractor stays
a text/bytes modem and plugs into a host program rather than growing its own file transfer or
mail. This is the research step before any design. **Evidence class: the vendors' published
interface documents, summarised from memory; verify every port, command and framing detail
against the current specifications before building.**

## The pattern every HF ARQ modem converged on

ARDOP, VARA and Mercury all present themselves to the host as a **TNC over TCP with two ports**:

* a **command port** carrying line-oriented ASCII commands from the host and asynchronous status
  lines back from the modem;
* a **data port** carrying the session's payload bytes in both directions.

The host (Winlink Express, Pat, or a chat/BBS program) owns addressing, mail, files and
compression policy; the modem owns the link: calling, ARQ, rate, PTT. That split is why one host
can drive several modems, and why a new modem that speaks the interface inherits the whole Winlink
ecosystem without anyone writing a driver.

| | ARDOP | VARA HF | Mercury |
|---|---|---|---|
| command port | TCP, default 8515 | TCP, default 8300 | TCP TNC, VARA-compatible by design |
| data port | TCP, command port + 1 | TCP, command port + 1 | as VARA |
| set own call | `MYC <call>` | `MYCALL <call>` | as VARA |
| answer calls | `LISTEN TRUE` | `LISTEN ON` | as VARA |
| place a call | `ARQCALL <target> <repeats>` | `CONNECT <mycall> <target>` | as VARA |
| end / abort | `DISCONNECT`, `ABORT` | `DISCONNECT`, `ABORT` | as VARA |
| bandwidth | `ARQBW` | `BW500` / `BW2300` / `BW2750` | — |
| modem → host | `NEWSTATE`, `CONNECTED`, `DISCONNECTED`, `BUFFER <n>`, `PTT TRUE/FALSE`, `BUSY` | `CONNECTED <a> <b> <bw>`, `DISCONNECTED`, `BUFFER <n>`, `PTT ON/OFF`, `BUSY ON/OFF`, `REGISTERED` | as VARA |
| also | — | a KISS port for packet-style use | — |

Two details every implementation carries, and Fractor would need:

* **The modem keys the radio itself, or tells the host to.** `PTT ON/OFF` lines exist because some
  hosts key the rig through their own CAT link. Fractor's interlocks (band plan on the read-back
  dial, antenna, callsign, watchdog) must stay inside the modem whichever side keys.
* **`BUFFER <n>`** reports bytes queued but not yet acknowledged (VARA's spec, 2021-11-01: "removes acked bytes
  from queue"; Pat throttles at 7 × its 127-byte write, [O5-buf](../bench_results/o5_buf_window_2026-10-23.md)), which is how the host knows a
  message has been delivered. Fractor's end-to-end CRC-32 gives this a stronger meaning: delivered
  whole and verified.

## What this implies for Fractor

* **Copy VARA's command set**, since Mercury already chose VARA-compatibility so that Pat and
  Winlink Express drive it unchanged. A Fractor TNC that answers on 8300/8301 with VARA's verbs
  would be drivable by the same hosts. Whether the host would accept a non-VARA modem behind that
  interface (version strings, bandwidth verbs) is the first thing to check against Pat's source.
* **It needs destination addressing** (BACKLOG O7). `CONNECT <mycall> <target>` names the station
  being called; Fractor's CONNECT carries only the caller, and any responder with the session id
  answers. The interface cannot be honoured without that wire field — a candidate to fold into
  frame v5 (A6).
* **The station becomes a long-running daemon.** Today `station_v0_03.py` is one process per
  session. A TNC listens indefinitely and takes commands, which is a change of process model, not
  only a new socket.

## Open questions for the design step

1. VARA-compatible (Pat/Winlink reach) or ARDOP-compatible (an open specification), or both?
2. Destination addressing on the wire — fold into frame v5 or a CONNECT payload field?
3. Who keys PTT when a host also holds CAT — and how the band-plan interlock stays authoritative.
