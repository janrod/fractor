# Rung 7's 4× twin passes on today's ladder (2026-10-12)

Dated record; not edited after the fact. Evidence class `sim` (protosim, faithful channel
`fer_source = "chain"`, burst 16). Harness `scripts/run_twin7_confirm.py`; rows
`results/twin7_confirm_2026-10-12.json`. Revisits rung 7 in
[`twins_protosim_2026-10-11.md`](twins_protosim_2026-10-11.md) ("fires, on the line": 0.90× at
+2 dB, 3 kB, 8 seeds).

**Why it needed re-asking.** Programme B (2026-10-11 evening) made every declared floor the measured
crossing: rung 7 +2.0 → +4.7 dB. With the Doppler unknown the selector admits a rung from floor +
margin, so on today's ladder neither rung 7 nor its twin flies at +1…+3 dB — a first confirm leg there
came out identical to the bit in all six cells. And the 2026-10-11 harness had copied rung 7's floor
onto the twin; its own measured floor is +3.4 dB (its chain row, `results/g1_chain_2026-10-10/`, 128 blocks).

**Falsifier, written before the run:** ≥ 10% better median goodput in at least one cell, none ≥ 10%
worse. 32 fresh paired seeds (9–40), `moderate` +3…+8 dB, 3 kB and 20 kB; the twin appended (index
25) with its own floor, rung 7 retired from selection, as rungs 23/24 were.

| `moderate` | 3 kB | 20 kB | seeds twin better / worse (3 kB; 20 kB) |
|---|---|---|---|
| +3 dB | 1.00× | 0.99× | 4/2; 5/15 |
| +4 dB | 1.00× | **1.22×** | 9/2; 25/6 |
| +5 dB | **1.62×** | **1.42×** | 22/0; 32/0 |
| +6 dB | **1.62×** | **1.73×** | 32/0; 31/1 |
| +7 dB | 1.10× | **1.50×** | 32/0; 31/1 |
| +8 dB | 1.10× | **1.26×** | 29/3; 26/6 |

**Held.** A proposal in rungs 23/24's shape for the owner: rung 7's twin as rung 25 (QPSK r1/2 at
k = 3888, its own measured floor), rung 7 retired from selection. Landing it means emitting its chain
rows at 256 blocks (as for rung 24) and re-deriving the pinned tests; nothing is landed here.

## Rung 8's twin, the same harness (`RUNG=8`), beside the anchor

Same falsifier, written before its run; the twin appended with its own measured floor, rung 8 kept
(it is the anchor and carries control). `moderate` −2…+6 dB, 32 seeds:

| `moderate` | 3 kB | 20 kB | seeds twin better / worse (3 kB; 20 kB) |
|---|---|---|---|
| −1 dB | 1.09× | 1.00× | 2/3; 3/7 |
| 0 dB | 1.03× | 1.09× | 10/8; 16/13 |
| +1 dB | 1.09× | 1.19× | 23/8; 25/7 |
| +2 dB | **1.78×** | 1.19× | 27/5; 24/8 |
| +4 dB | 1.11× | **0.90×** | 31/1; **2/30** |
| +6 dB | 1.11× | 0.95× | 18/4; 11/21 |

**Fired, on the line, and not noise** (30 of 32 seeds worse at +4 dB, 20 kB): rung 8's twin wins
near its floor and loses long transfers where the selector flies it instead of rung 7 / 22. The
2026-10-11 verdict stands on today's ladder; not proposed.
