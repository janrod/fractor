# T-qam step 4: the step-up margin for the top rung (2026-10-18)

Dated record; not edited after the fact. Evidence class `sim` (protosim, `fer_source = "chain"`). Reading rule in
[`prd_top_rung_2026-10-14.md`](../reference/prd_top_rung_2026-10-14.md) §7, "Step 4", written before the run; owner
2026-10-18: "do all the laptop-only steps towards the top rung".

**What was run.** `scripts/run_top_rung_protosim.py` on its full 42-scenario matrix (the standing matrix, the deep
fades, and `good` / `moderate` +16…+30 dB at 3 kB and 20 kB), 8 paired seeds. The `without` arm (today's ladder,
336 sessions: all delivered, 0 violations) is shared; each `with` arm appends the rung-27 candidate (64-QAM r2/3 ×4,
its 2026-10-14 chain rows) and makes it eligible only where its own row reads FER ≤ 0.10 at the measured SNR minus
`M` dB (`VARIANT=margin`; M = 0 is 2026-10-14's `atfloor`). Reading: `scripts/report_top_rung_margin.py`.

| M dB | worst scenario | `good` 20 kB: +20 / +22 / +24 / +26 / +28 / +30 dB | violations | qualifies |
|---|---|---|---|---|
| 0 | 0.992 (`good+22-20k`) | 1.000 / 0.992 / 1.167 / 1.303 / 1.303 / 1.303 | 0 | yes |
| **1** | 1.000 | 1.000 / 1.000 / **1.134 / 1.282** / 1.303 / 1.303 | 0 | yes |
| 2 | 1.000 | 1.000 / 1.000 / 1.000 / 1.039 / 1.303 / 1.303 | 0 | yes |
| 3 | 1.000 | 1.000 / 1.000 / 1.000 / 1.000 / 1.282 / 1.303 | 0 | yes |
| 5 | 1.000 | 1.000 / 1.000 / 1.000 / 1.000 / 1.000 / 1.282 | 0 | yes |

**Reading, by the rule as written.** Every margin qualifies (no scenario below 0.95×, zero violations). The rule
picks the qualifying M with the largest minimum over the six target cells: M = 1 and M = 2 tie at 1.000, and M = 1
is at least as large on every cell, so **step 4's margin is M = 1 dB**. M = 0 keeps a little more at the top
(+24 dB 1.167) but leaves the +22 dB cell at 0.992. Each dB past 1 hands one band of the gain back and buys nothing:
the loss the first landing run found (0.78× / 0.90× at +20 / +22 dB, 2026-10-14) is already gone at M = 1.

What it means: rung 27 helps only where the path is strong and steady (`good`, +24 dB@4k and up, 20 kB transfers),
up to 1.30× there, and with the 1 dB margin it costs nothing anywhere on this matrix. Step 7, the landing
falsifier at 32 seeds under both ACK models, runs with M = 1.
