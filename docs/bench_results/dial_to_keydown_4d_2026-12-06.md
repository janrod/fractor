# 4d: dial to first key-down on the long-lived station (2026-12-06 morning, `RF-bench`)

**Owner, 2026-12-06 ~05:05:** "4d now, 6a after rebase"; ~05:24, after D1a fired on `main`: "stop main, fly the fix".

**Driver and data:** `~/fractor-bench-data/2026-12-06_4d`:
- `d4.zsh`, whose header is the registration, written 05:12 before any key-down;
- `vdial.py`, the IC-7300's dials over the TNC's VARA command port, timed on one clock;
- `dscore.py`, which reads Pat's VARA_DEBUG log (`writing cmd: CONNECT` to the first `got cmd: PTT ON`).

**Setup:** 28.580 MHz into dummy loads at the strong level, tone check 05:14 (IC->FTX +19.5, FTX->IC +21.1 dB@4k). The
FTX-1F was on external power (12.1 V), and the stations were reached through the Tailscale jump host. Each TNC is
`fractor_tnc.py --radio`, one process a side. The FTX-1F (JA1CALL, Pat) dials the IC-7300 (N1CALL, Pat listening),
1024 B a message. A dial goes out only once both ends' previous sessions have ended, plus 10 s.

The falsifier is the station-ops PRD's §5 item 1 ([PRD](../reference/prd_station_ops_2026-11-25.md)): "a dial into a
running station keys its first CONNECT within 5 s ... and ten back-to-back Pat sessions run without a restart". It
was read in four parts, D1a–D2, and the table below states each.

## Results

| reading | `main` `24dd3c6e` | fix `84e74b58` |
|---|---|---|
| D1a FTX-1F, a dial into a held, idle TNC: Pat's CONNECT to the first PTT ON | **89.6, 89.3 s** (dials 2, 3) | **0.63–1.18 s** (dials 2–10, median 0.66) |
| D1a IC-7300, the same through `vdial.py` | not flown | **0.98, 1.01 s** (dials 2, 3) |
| D1b, the first dial into a fresh TNC (the bring-up runs inside it) | FTX 73.0 s | FTX 72.5 s, IC 39.0 s |
| D1c, a dial from a TNC that is `LISTEN ON` | not flown | **no CONNECT in 150 s** |
| D2, ten Pat sessions on one process | stopped at 3 (3 of 3 delivered) | **10 of 10 delivered**, one pid, one calibration, one rigctld, `bring_up_kept` on 2–10 |
| H, X2 | PTT 0, 0 tracebacks | PTT 0, 0 tracebacks |

Pat's CONNECT to CONNECTED: 94.2 / 94.2 s on `main`, and 5.4–5.8 s on the fix.

### D1a: fired on `main`, holds on the fix

On `main` the dialler's `listen_before_call` logged `warm_before: true, listened_s: 0.0, busy: true` on both held
dials. The CONNECT then keyed at 89.25 / 89.23 s of session time on a quiet channel: the IC-7300's session had ended
over 30 s earlier. That is the 2026-12-01 r6 number (89 s) again.

The cause is in the long-lived station:
- The station keeps its busy detector across sessions, and nothing feeds it while the station idles.
- The warm branch of `_listen_before_call` returned the verdict the last session's last window had left, without
  listening.
- The A8 gate then deferred the CONNECT for one listen window, about 88 s, because the detector is fed once per
  window.

The fix (`fix/4d-warm-listen` `84e74b58`) has a warm detector read the same ≤ 5 s of capture history that the cold one
reads, with no live wait. Every held dial on the fix logged `listened_s: 5.0, busy: false`, and the first key-down was
its CONNECT at 0.48–0.56 s of session time, on both rigs. The fix's two tests fail on `main`:
- a stale BUSY holds;
- an occupant who started after a clear verdict is not heard.

That second test is the converse exposure: a warm station calling over an occupant it never listened for.

### D1b: fires, by design, on both arms

The TNC's engine brings the station up on its first session (`fractor_tnc.py` `RadioEngine.run_forever`). So the first
dial carries the whole bring-up:
- the rig and rigctld;
- the preflight;
- the drive calibration's listen and ramp, with its CW ID.

That took 72.5–73.0 s on the FTX-1F and 39.0 s on the IC-7300. VARA's TNC is ready when it starts. Moving the bring-up
earlier is a station behaviour (the calibration keys the rig), so it is the owner's call.

### D1c: fires, a TNC defect

The dialler was sent `LISTEN ON` (as a listening Pat leaves it: Pat-Vara sends `LISTEN OFF` only at modem start), then
`CONNECT`:
- The TNC answered `OK`, and the CONNECT job queued behind the responder session the listen had started.
- That session keyed only an owed CW ID (`station_id` `deferred`, the PTT ON at 149 s).
- It ended only when the driver's `LISTEN OFF` arrived at 287 s. The queued call then started and was stopped with
  the TNC.

So a Pat that listens and dials out from one TNC cannot dial until a call is heard. VARA accepts a CONNECT while it
listens. Fixed the same morning (below).

### On the way

- The 2t instrument logged its first capture slip on the bench: one 21 ms block missing from the IC-7300's capture
  (ADC timestamps), in the D1c responder window, on an idle channel, with nothing lost.
- The driver broke after `main`'s dial 1 on its own idle count (`grep -c` printing two lines on a zero count). The
  driver stopped, the TNCs ran on, and the resumed loop used the same processes. No bar changed (noted in the
  driver's header at 05:18).

## D1b and D1c fixed, and the busy re-check (06:11-06:44)

Owner ~06:06: build D1c's fix now, and bring the station up at TNC start. Both are on `fix/4d-tnc-dial`:
- `17960937`: D1b's bring-up at start, and D1c's idle-listen abort, which the receiver, the station and the TNC host
  all take part in.
- `ea49d038`: the busy re-check, a third defect, found in block B.

Fresh TNCs (tag r, then s), the same levels and bars, registered in `d4.zsh`'s header before each block.

| reading | block B `17960937` | block B again `ea49d038` |
|---|---|---|
| bring-up at start, both TNCs | 83 s after start, no host attached | 83 s |
| Pat dial 1 (FTX-1F), the first dial | 89.6 s (a real busy, below) | **25.5 s**, keyed 7.2 s after the occupant stopped |
| Pat dials 2-3 | 0.81, 0.63 s | 0.64, 1.17 s |
| IC-7300 dial 1, ending Pat K's idle listen | 89.8 s (a real busy, below); `listen_ended` at once | **0.97 s** |
| IC-7300 dial 2 | 0.97 s | 1.17 s |
| D1c, the IC-7300 dialling while `LISTEN ON` | **1.83 s**, connected 6.5 s (287 s before) | **1.79 s**, connected 6.3 s |
| delivered / connected | 3 of 3, 3 of 3 | 3 of 3, 3 of 3 |
| H, X2 | PTT 0, 0 tracebacks | PTT 0, 0 tracebacks |

- **D1b holds.** Each TNC brought its station up 83 s after it started, with no host attached, and the FTX-1F's first
  session ran on that bring-up (`bring_up_kept`, session 0).
- **On the mini, D1b did not stick.** Both stations' `.env` name `JA1CALL`, while Pat on the IC-7300 calls itself
  `N1CALL`. So the mini redid the whole bring-up, its calibration ramp and CW ID included, when Pat's MYCALL arrived.
  `run_held` does that by design, since the ID keyed is the callsign's. A station whose `.env` and host agree keeps
  its bring-up.
- **D1c holds.** The listening responder logged `listen_ended: the host dialled` and ended its session; the queued
  call ran on the held bring-up. The TNC host does not report that session's close, which it would otherwise turn
  into `DISCONNECTED` on the connecting host.

### The busy re-check (a third defect)

In block B, two dials met a real occupant:
- Pat dial 1 met the IC-7300's second calibration (20 s of ramp and ID).
- IC-7300 dial 1 met the FTX-1F's owed closing ID (5.6 s).

Each call then waited a whole recovery window, 87.7 s, because a deferred opening listened `_recovery_listen()` and the
station feeds its busy detector once per window. ARDOP's call waits until its detector reads clear.

`ea49d038` makes both opening deferrals, the call and its retry, listen `LBT_RECHECK_S` = 3 s before asking again;
`call_cap_s` bounds the call in seconds, so retries cannot run out. In the re-fly, Pat dial 1 met the IC-7300's second
calibration (06:30:43 to its ramp's end at 06:31:03.73). The FTX-1F re-checked every ~6 s (3 s windows and their
decode) and keyed at 06:31:10.97: R1 (within 10 s of the occupant's end) holds at 7.2 s.
