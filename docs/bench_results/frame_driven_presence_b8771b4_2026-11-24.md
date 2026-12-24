# Falsifier 7 re-run on the candidate `b8771b4`: coherent presence holds (2026-11-24, 00:14)

Dated record; not edited after the fact. Evidence class `passband-sim` (Mac mini, 8 workers, BLAS pinned; the mini was
loaded by other processes, which changes no outcome here). Instrument and method as in
[`frame_driven_presence_2026-11-22.md`](frame_driven_presence_2026-11-22.md) (`scripts/run_fd_presence.py`, rung 3,
T/2, 256 blocks a cell, an idle window so detection is the engine's whole reach), on `rx/frame-driven-step11` at
`b8771b4`: steps 6–11 and tonight's three receive-loop fixes since step 4's run. Falsifier as registered, in the
run's header: wrong if any cell at or above the floor (FER ≤ 0.10 by the ungated decode, +2 dB@4k on both channels)
misses more than 1% of the frames the ungated receiver decodes, or the noise leg confirms more than once an hour.

| decodable missed | −2 | 0 | +2 | +4 | +6 | +8 | +10 | +12 dB@4k |
|---|---|---|---|---|---|---|---|---|
| `good` | 1.2% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |
| `moderate` | 0.6% | 1.4% | 0.4% | 0.0% | 0.0% | 0.0% | 0.0% | 0.0% |

**Holds:** the worst cell at or above the floor misses 0.4% (`moderate` +2 dB@4k, 1 frame of 234); no off-frame fires
in any cell; the noise leg confirmed 0 starts on 40.0 h of AWGN. Below the floor (−2 and 0 dB@4k, not counted)
1.2% and 1.4%. Step 4's run 2 read 0.4% worst too.
