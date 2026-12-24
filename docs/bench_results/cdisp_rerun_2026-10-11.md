# C-disp A re-run on today's receiver: rung 0 was the loss; the gate still stays (2026-10-11)

Dated record; not edited after the fact. Re-runs [`cdisp_protosim_2026-10-10.md`](cdisp_protosim_2026-10-10.md),
whose verdict charged the per-rung 4.2 ms losses of the receiver BEFORE the long-delay fit went
default (falsified at 08:52 on 2026-10-10, fit default at 19:37). Harness `scripts/run_cdisp_protosim.py`
with `DISP_CELLS` (the new table) and the `gate_off_3_23` arm; rows `results/cdisp_rerun_2026-10-11/`.

## 1. The per-rung table, re-measured (`passband-sim`)

`run_coherent_dispersion_sweep.py`, `SPLIT=1 T2=1` (the station's T/2 receiver with the shipped
long-delay fit), two equal paths with no shift, 0.5 Hz spread, 64 blocks per cell, FER at +20 / +30
dB@4k. Rows `results/disp_shipped_2026-10-11/cells.jsonl`.

| rung | 2.8 ms, then → now | 4.2 ms, then → now |
|---|---|---|
| 0 | 0.78 → 0.81–0.83 | 0.81 → 0.83 |
| 3 | 0.33–0.36 → 0.00–0.02 | 0.39–0.41 → 0.03 |
| 6 | 0.47 → 0.00 | 0.50–0.53 → 0.00 |
| 7 | 0.11–0.13 → 0.00–0.02 | 0.19–0.22 → 0.00–0.02 |
| 8 | 0.02–0.05 → 0.00 | 0.09–0.11 → 0.00 |
| 22 | 0.00–0.02 → 0.00–0.02 | 0.00–0.03 → 0.00–0.02 |
| 23 / 24 | (not built) → 0.00–0.02 | (not built) → 0.00–0.03 |

Every coherent session rung but rung 0 now holds FER ≤ 0.03 on both paths.

## 2. The protosim A/B (`sim`)

23 scenarios × 8 paired seeds, the PRD's falsifier unchanged (§5: an arm fails if any scenario's
median goodput is ≥ 10% below `today`). `gate_off` drops the gate on every gated rung (0, 3, 23);
`gate_off_3_23`, added after reading `gate_off`'s losses and given the same falsifier before its run,
keeps it on rung 0.

| scenario | today | gate_off | gate_off_3_23 |
|---|---|---|---|
| `disp4-static+20` | 2608 | 429 (0.16×) | 2608 (1.00×) |
| `dop1-static+20` | 2608 | 2115 (0.81×) | 2608 (1.00×) |
| `dop1-static+8`, `disp4-static+8` | 1196 | 2233 (1.87×) | 2233 (1.87×) |
| `fade+6-to--6/-13/-18@10s` (and the 300/600 s variants) | 35–91 | 2233 (24–65×) | 2233 (24–65×) |
| `fade+6-to--18@10s-for1200s`, `vanish@10s`, `…-vanish@300s` | 0 | 2233 | 2233 |
| `drift+10-at--6dB/h` | 1453 | 1611 (1.11×) | 1611 (1.11×) |
| `fade+6-to-0@8s` | 230 | 193 (0.84×) | 193 (0.84×) |
| `static+12-loss0.7` | 120 | 75 (0.63×) | 75 (0.63×) |
| the other 9 | — | 1.00–1.01× | 1.00–1.01× |

**Both arms fire the falsifier; the gate stays.** `gate_off`'s large losses were rung 0, which the
selector admits at +20 dB and which still fails at FER 0.83 on a dispersive path; keeping rung 0 gated
removes them. What remains is a trade: the faster rungs 3/23 finish a 3 kB transfer before a fade
arrives (the fade and vanish rows), and lose on a slow fade to 0 dB (`fade+6-to-0@8s`: worse on 4 of
8 paired seeds, better on 1 — rung 23's 2.5 s frames replace rung 7's and the session falls to the
robust rungs sooner) and on 70% random loss (worse on 3 seeds, identical on 4; noisy).

## Limits

`sim`: the per-rung loss is a static FER floor per rung, not a per-frame dispersive channel; robust
rungs are assumed unaffected by a 4 ms echo; the fade rows' gains depend on a 3 kB transfer finishing
inside the 10 s before the fade. The next C-disp option is unchanged: B1, a delay spread measured from
received frames (BACKLOG C-disp).
