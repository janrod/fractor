# Protosim's default ACK barely moves its results (2026-10-12)

Dated record; not edited after the fact. Evidence class `sim`. Harness
`scripts/run_ack_model_fidelity.py`; rows `results/ack_fidelity_2026-10-12.json`. Question (BACKLOG
T-rd, sizing): protosim defaults to `ack_model = "frame"` (a coded acknowledgement frame) while the
station flies the detected ACK by default; does that change protosim's answers?

36 scenarios (the standing matrix + static `good` / `moderate` with a known Doppler at 3 kB and
20 kB; faithful channel, burst 16) × 8 paired seeds, `"frame"` against `"protocol"` (the implemented
detected ACK with the statistical air-interface stand-in): **median ratio 1.000**, 31 scenarios
identical to the bit/s, the long transfers +1–2%, one fade scenario +23% (`fade+6-to--6@10s`,
87 → 107 bps); completion 8/8 in every scenario in both.

So the night's protosim conclusions (C-disp, smoothing, C-turn) do not hinge on protosim's ACK
default, which the C-disp and C-turn re-runs with `ACK=protocol` also showed directly.
