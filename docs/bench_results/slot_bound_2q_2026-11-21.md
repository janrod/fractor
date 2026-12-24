# 2q's high measured reply slot: the falsifier fires at depth (2026-11-21)

Dated record; not edited after the fact. Evidence class `stack-sim`, one local lane (both stations and the medium on
the laptop, M2 Max), code `9669576`. Owner GO 2026-11-21 on building the bound behind `FRACTOR_SLOT_BOUND=1`
(`DECISIONS.md`); pre-registered falsifier: the bound must cut retransmits over the campaign and no cell's median
delivery may be more than 3% slower. Driver and seeds: `~/fractor-bench-data/2026-11-21_bench/slot_2q/`; runs:
`results/stacksim/slot2q_2026-11-21/`.

## Set-up

- Arms: off (A5's p90) and on (max of the last 50 turnaround samples under this version + 0.3 s, clamped 0.5–2.55 s;
  samples above 2.55 s skipped; 2.55 s until 10 samples).
- Histories, per station per run (the runner fix `9669576`): **fresh** (none) and **stale**, a synthetic 200-sample
  history matched to the bench morning's state (median 0.46 s, p90 0.73 s, max 1.23 s). The bench file itself was not
  reachable; the October logs alone held 16 recovery windows in 59 samples (p90 15 s).
- Cells: WGN +8 dB@4k with 5 kB, WGN −2 dB@4k with 1.5 kB, medium seeds 1 and 2. The `good`-fading cells did not run
  (the driver named the profile `ccir_good`, which the medium does not know); not re-run, since the falsifier had fired.

## Result

| cell | history | median delivery off | on | ratio | retransmits off / on |
|---|---|---|---|---|---|
| WGN +8, 5 kB | fresh | 28.67 s | 28.64 s | 0.999 | 0 / 0 |
| WGN +8, 5 kB | stale | 28.98 s | 28.70 s | 0.991 | 0 / 0 |
| WGN −2, 1.5 kB | fresh | 57.05 s | 56.70 s | 0.994 | 0 / 0 |
| WGN −2, 1.5 kB | stale | 46.32 s | 87.62 s | **1.89** | 0 / **10** |

Per seed, the stale deep cell ran 1.27× and 2.28× (the second with 10 retransmits where off had none). The falsifier
fires on its 3% clause, and there was nothing to cut: no off arm retransmitted at all. With the two defects fixed the
same day (`0397bd4`, `5c298ad`; [re-fly](refly_dack_cfo_2026-11-21.md)), the bench's retransmits are gone, and this
medium has no carrier offset. A longer slot also lengthens every session's linger: the span after delivery ran
11–17 s longer on the strong cells, because the closing windows scale with the slot.

Not traced: why the bound slows the deep, stale cell. Hypotheses, unmeasured: a longer negotiated slot lengthens the
robust windows' ceilings and the recovery grid `Q = 2 × (slot + 0.3 s)`, shifting rule 5's timing at depth.

## What it shows

The bound is not proposed for default; the switch stays off. Whether to delete it is the owner's call. Also measured on
the way: A5's p90 rule is unstable over a day, 0.81 s in the morning and capped at 2.55 s by evening on the same
station (24 of 145 samples were recovery windows above 2.55 s), so the declaration is still worth a look, but no rule
change has shown a gain to pay for.
