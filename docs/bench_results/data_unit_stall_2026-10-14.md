# A rung-independent data unit, priced against the re-cut stall: parked again (2026-10-14)

Dated record; not edited after the fact. Evidence class `sim` (protosim). Owner decision 2026-10-14
(`DECISIONS.md`): a Step 0 for C2 toward the v5 bundle, C1 skipped. PRD
[`prd_block_boundary_2026-10-14.md`](../reference/prd_block_boundary_2026-10-14.md) §7, falsifier written
before the run; context [`top_rung_path_2026-10-14.md`](top_rung_path_2026-10-14.md). Rows
`results/top_rung_2026-10-14/data_unit_stall.json`.

## What was measured

`scripts/run_data_unit_stall_oracle.py`: an oracle, no protocol change. A rung-independent unit never
waits for a current acknowledgement to change rate. The oracle lands a pending block-size re-cut on
any fresh acknowledgement, one whose frontier equals the receiver's true frontier at that instant (read
from the peer session), so a hole no longer blocks it and no quiet probe is flown. The T-qam matrix,
42 scenarios × 16 seeds, paired against the fixed simulator's runs.

## Result — the falsifier fires

| scenario (today's ladder) | median goodput, oracle / today | recovery after the fade lifts, today → oracle |
|---|---|---|
| fade to −13 dB, 20 kB | **1.136×** | 419 → 295 s |
| `static+12`, 20% loss | 1.072× | — |
| fade to −6 dB, 20 kB | 0.982× | 150 → 151 s |
| fade to −18 dB, 20 kB | **0.942×** | 835 → 925 s |
| every other scenario | 1.000× | — |

* No scenario reaches the 1.2× the falsifier asked, and the −18 dB fade falls below 0.98×.
* One `fade+6-to--6` seed (6) gives up and delivers nothing under the oracle, in both arms, where
  today it completes in 812 s. Its stream prefix is intact and the invariants pass, so this is a
  failure to finish, not corruption.
* With rung 27 offered, the fired cells read 0.852× (+20 dB) and 0.971× (+22 dB), against 0.782× /
  0.900× today.

## Reading

The quiet-probe stall that costs the deep fade 36.6% of its delivery time is partly protective.
Landing the re-cut early commits the sender to 96-bit crawl blocks (about one byte of payload a frame)
inside the fade; today's stall waits the fade out and resumes on larger blocks. Removing the wait buys
at most 13.6% anywhere on today's ladder. **C2 is parked again, now with the stall counted**, and it does
not go to the v5 bundle on this evidence. The oracle needs an acknowledgement to land a re-cut where a
real data unit would not, so in the deepest fade it understates C2. The traced seed suggests the 96-bit block, not the wait,
limits delivery there (a hypothesis, one seed). Rung 27's remaining loss at +20 dB is the selection side (T-qam path steps 3–5).
