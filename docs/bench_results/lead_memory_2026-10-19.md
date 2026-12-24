# Why real 64-QAM bursts decode slowly: the wrong first lead, and a compressed drive (2026-10-19)

Dated record; not edited after the fact. Evidence: `RF-bench` captures (the station's new slow-decode dumps,
`SLOW_DECODE_DUMP_S` 1.5 s) replayed through the station's own `AdaptiveLink.receive` (`sim` driver, real audio);
CPU by `time.process_time` on one thread. Sessions 160–163: IC-7300 initiator at ~9 W flying rung 27 (6750 bps)
to the FTX-1F, 20 kB, both `--doppler 0.05`. Follows [`decode_cost_2026-10-19.md`](decode_cost_2026-10-19.md).

**The FTX-1F's live decodes:** 7.1–11.5 s per nine-frame burst with the IC-7300 at its R3-uncapped natural drive
(sessions 160–162, 35–62 retransmits each, 5–7 Chase combines); 3.9–4.3 s with `--tx-peak 0.066`, a linear drive
(163, 45 retransmits, 0 combines). The reply window is 3.08 s, so both lose the reply.

**Not the machine.** A synthetic nine-frame rung-27 burst decodes in 1.02 s of CPU on the FTX-1F's M1 Pro and 0.79 s on
the laptop's M2 Max (1.29×). The station's decode of session 163's real window takes 4.14 s of CPU on the M1 Pro, wall =
CPU, so not thread contention either: the real audio is what costs.

**Cause 1, the wrong first lead (fixed).** Per frame in session 163's window, the shipped channel-estimate lead 0
failed on 7 of 9 frames, each a full 8-iteration turbo decode (~286 ms on the M2 Max), before lead 1 converged in 3
(~95 ms): 92 turbo iterations for 9 frames. **Lead memory** (`modem/turbo_qam_fs.py`, mirrored in
`modem/turbo_qam.py`): a lead that converged is tried first on the next full-list frame. The candidate set is
unchanged, only its order. On every captured slow window (12, sessions 160–163), memory on vs off:

| windows | drive | decoded frames | CPU (M2 Max) |
|---|---|---|---|
| s163 #1, #2 | linear | identical (9, 9) | 4.07 → 1.86 s, 4.01 → 1.95 s (2.1–2.2×) |
| s163 #3 | linear | identical | 6.75 → 6.61 s (a second pass, not lead order) |
| s160–s162, 9 windows | R3 uncapped | identical | unchanged, 7.9–10.5 s |

Identical decodes 12 of 12.

**Cause 2, the compressed drive (open, a design call).** At the IC-7300's natural drive the ALC is pinned. R3 keys it
there because the bandwidth stays legal (2520–2550 Hz, [`p_emit_ic7300_power_2026-10-18.md`](p_emit_ic7300_power_2026-10-18.md)).
But 64-QAM frames from it fail on every lead and are recovered only by Chase over the retransmits, paying the whole
fallback each time. Legal bandwidth is not linear enough for 64-QAM: a drive rule for the dense constellations
needs the linear region, which R3 does not measure (BACKLOG P-drive).
