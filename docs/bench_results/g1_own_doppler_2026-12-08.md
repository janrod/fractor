# G1 lever: the command mapped with the receiver's own Doppler (2026-12-07 night, `stack-sim` lockstep) — falsified as built

Dated record; not edited after the fact. Research, not for `main`: branch `research/g1-own-doppler` `1bed7945` = `main`
`a5ba8b94` + one change in `AdaptiveLink._command`: when the peer's report carries no Doppler and none was negotiated,
the command is mapped with this end's own measurement (`last_doppler_hz`, the path it commands). The question came
from the [G1 re-run](g1_main_rerun_2026-12-08.md): at WGN 20–30 a session opened on rung 12 for about 50 s. Registered
before any run (`~/fractor-bench-data/2026-12-08_night/g1_own/header_own.txt` on the bench-b, 23:06 JST); the same
19-cell grid and MPP seeds 2–4 as the re-run, lockstep, the same payloads; on-air bytes (the payload over its 1.60–1.64×
compression).

## Falsifiers and outcome

| id | fires if | result |
|---|---|---|
| OD1 | WGN 20 or 30 under 1.15× `main` | **fires, narrowly**: 1.13× at both (2406 → 2718, 2404 → 2715 on-air bps) |
| OD2 | any cell under 0.95× `main` (MPP's four seeds summed) | **fires**: MPG 5 0.73× (388 → 284); MPP 10 summed over four seeds 0.94× (seed 4 0.76×) |
| OD3 | any run not bit-exact or not valid | holds: 28 of 28 |

Elsewhere: WGN 5 1.32×, WGN 10 1.03×, MPG 10 1.10×, MPG 15 1.08×; 14 cells within 1.0 ± 0.02.

## Traced

- **MPG 5** (`good` fading, +3.75 dB@4k): with its own early reading the receiver opened rung 11 (Doppler-gated) and the
  sender keyed it 9 times against 4, losing frames on the fades: 41 key-downs and 345 s to delivery against 32 and
  253 s. That is the case the Doppler gate exists for: an early 0 Hz reading on a channel that fades.
- **MPP 10 seed 4**: nearly the same rungs (13 on 16 bursts against 15), 44 key-downs against 40, 385 s against 292 s;
  a different stretch of the fade after the first divergent turn, read as the draw.
- **WGN 20–30**: rung 0 from the second DATA burst; the gain is the opening's 50 s, as the re-run predicted
  (1.13× measured against ~1.28× estimated: the estimate charged the whole four turns).

## What it means

The lever buys the top on a steady channel (WGN 1.13×, WGN 5 1.32×) and costs a fading channel at the gated rungs'
edge. As built it is not proposed. A form that keeps the gate's caution on fading (for example the receiver's own
reading only after several bursts agree, or only for rung 0 on a path whose power estimate shows no fading) is a
design question for the owner, with this record as its evidence; its falsifiers would be OD1–OD3 again.
