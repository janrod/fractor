# H-ramp, part 2: the carrier tracker skipped audio during a slow decode (2026-10-19)

> **Correction (same day):** the per-session counts below counted a `[CONNECT_ACK]` output line as a CONNECT; from the initiator's `tx` events they are 1, 0, 1, 1, 0, 0 ([`hramp_confirm_2026-10-19.md`](hramp_confirm_2026-10-19.md)).

Dated record; not edited after the fact. Evidence: `RF-bench` captures replayed through the station's own receive
path (`sim` driver, real audio). Follows [`bench_2026-10-19_hramp_r3_qam.md`](bench_2026-10-19_hramp_r3_qam.md) and
[`hramp_fix_2026-10-18.md`](hramp_fix_2026-10-18.md).

**On hardware the second-look fix was partial.** CONNECTs lost per `--calibrate-drive` session (FTX-1F initiator,
IC-7300 responder, ~5 W, sessions 130–136): **1, 0, 2, 2, 1, 1**, against 2, 2, 2 before any fix. Sessions 133–136 ran
with a read-only parallel capture of the IC-7300's codec.

**Replay of session 133's captured window** through `RxTurn.receive_streaming` with the fix:

| capture clock | CONNECT 1 | why |
|---|---|---|
| lock-step (`MockStreamingCapture`) | heard at 50.5 s | every ramp burst noted dead, second look from the CONNECT's edge |
| pinned to the wall clock (a live sound card) | **lost, ceiling at 149.8 s** — the bench's outcome | below |

At real pace the whole-buffer decode at 46.0 s of a 46 s buffer took about 5.5 s of CPU (M2 Max), and CONNECT 1
(48.7–50.5 s) aired inside it. The carrier tracker then saw only the newest 0.12 s, never the ramp burst's end or the
CONNECT's start, merged the two into one "dead" burst (44.6–51.4 s) and the second look could only start after it.

**Fix (`StreamingReceiver._track_backlog`, a defect fix).** After a stall the tracker walks the backlog one poll at a
time at its true elapsed time, stopping at the first confirmed drop so the loop decodes and re-arms on it first. With
no stall the backlog is one poll and it is the single update it replaced. Replayed at real pace, session 133's window
now sees the ramp end at 47.8 s and the CONNECT start at 48.7 s and **hears CONNECT 1** (resolved at 64.4 s; the 14 s
is the decode CPU, inside the initiator's ~100 s reply window). Pinned by
`scripts/tests/test_idle_dead_burst.py::test_a_decode_stall_does_not_hide_the_connect_from_the_carrier_tracker` and its
before-the-fix twin. Blast radius: 1350 passed, 11 xfailed. Not yet shown: the same on the bench.

The deeper cost is the stall itself: a whole-buffer idle decode grows with the window, so on a Pi a 46 s buffer is
several times worse (R-anchor, H-ceil).
