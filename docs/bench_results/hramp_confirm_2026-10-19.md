# H-ramp confirmed on hardware (2026-10-19)

Dated record; not edited after the fact. Evidence class `RF-bench`. The bench check of
[`hramp_stall_2026-10-19.md`](hramp_stall_2026-10-19.md) (the tracker walks the backlog) on top of
[`hramp_fix_2026-10-18.md`](hramp_fix_2026-10-18.md) (the second look). FTX-1F initiator with `--calibrate-drive`,
IC-7300 responder at `762c140`, ~5 W each, 28.580 MHz, both `--doppler 0.05`, the same 3000-byte message; a
read-only parallel capture of the IC-7300's codec on each. Counts from the initiator's own `tx` events.

| receiver | sessions | CONNECTs lost per calibrated session |
|---|---|---|
| before any fix (2026-10-18) | 111, 112, cal1 | 2, 2, 2 |
| second look only | 130, 131, 133, 134, 135, 136 | 1, 0, 1, 1, 0, 0 |
| second look + backlog tracking | **137, 138, 139, 140** | **0, 0, 0, 0** |

All delivered, 0 retransmits, both rigs read unkeyed after each.

**What it still costs.** The CONNECT_ACK came back 64–78 s after CONNECT 1 (initiator clock 91.0–104.9 s, CONNECT at
26.9 s), against ~16 s with no ramp in front (session 113). The responder's whole-buffer idle decodes over the ramp's
long window are slow, and its reply waits on them: a calibrated session now loses about a minute instead of about
three and a half. That is decode cost (BACKLOG R-anchor, H-ceil), not a lost frame.

**Correction to [`hramp_stall_2026-10-19.md`](hramp_stall_2026-10-19.md):** its per-session counts (1, 0, 2, 2, 1, 1)
counted the initiator's `[CONNECT_ACK]` output line as a CONNECT sent; from the `tx` events they are the 1, 0, 1, 1, 0, 0
above. Its diagnosis is unaffected: session 133 lost CONNECT 1, and its replay reproduces that.
