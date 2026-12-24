# H-cr: the deep CONNECT handshake holds at Pi-class decode latency (2026-10-11)

Dated record; not edited after the fact. Evidence class `sim` (protosim, the station's own session
code on the wall-clock simulator). Harness `scripts/run_hcr_protosim.py`; rows
`results/hcr_2026-10-11/rows.json`.

**Question.** In B1b (`bench_defaults_2026-10-06.md`) the initiator re-keyed CONNECT over an arriving
84 s CONNECT_ACK and gave up. Its listen ceiling after a deep CONNECT is the peer's worst frame
(94.8 s) + a turnaround + a 1.0 s guard; the responder's decode of our CONNECT is not budgeted.
Continuous receive (default since 2026-10-06) cut that lag from up to a window (64 s in B1b) to the
decode's CPU time. Does a slow machine still break the handshake?

**Falsifier, written before the run.** If no paired seed connects at `cpu_factor` 1 and fails at 10,
H-cr is not reproduced in sim.

| SNR dB@4k | delivered, cpu 1 / 10 | gave up | collisions | median time to deliver 60 B, cpu 1 / 10 |
|---|---|---|---|---|
| −12 | 8/8 / 8/8 | 0 / 0 | 0 / 0 | 482 / 726 s |
| −15 | 8/8 / 8/8 | 0 / 0 | 0 / 0 | 2185 / 2556 s |
| −18 | 8/8 / 8/8 | 0 / 0 | 0 / 0 | 4928 / 5357 s |

Robust control on, static channel, 8 paired seeds. **The falsifier fired: not reproduced.** Pi-class
decoding costs 8–51% more time and never breaks the handshake; no station keyed over an arriving frame.
The B1b loss was the window-scoped receiver, which continuous receive replaced.

**Limits.** protosim charges a crawl decode at rung 8's per-slot cost × `cpu_factor`, not a measured
crawl decode; static channel only; 60 B. The bench re-fly (BACKLOG B1) is where H-cr is confirmed or
reopened.
