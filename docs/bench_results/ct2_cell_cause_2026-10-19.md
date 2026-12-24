# C-t2's 0.805× cell is burst count, not a lost reply: C-loss's premise checked before building (2026-10-19)

Dated record; not edited after the fact. Evidence class `sim` (protosim, `fer_source = "chain"`). Owner GO 2026-10-19:
build C-loss A and B behind flags and run them paired; the PRD's falsifier F1 asks them to lift C-t2's `good` +18 dB
20 kB cell (0.805×, [`t2_pricing_rerun_2026-10-18.md`](t2_pricing_rerun_2026-10-18.md)) to ≥ 0.98×. Before building,
the premise was measured.

**The lost-turn cost in protosim** (`good` / `moderate` +14…+24 dB, 20 kB, 16 seeds, every coherent DATA burst whose
next transmission was our own resend): rung 0, 14 lost of 348 turns, median gap 3.87 s against 2.83 s for a normal turn,
**about 1 s extra**; rung 24, 1 lost of 100. Not the 15–50 s of the rung-27 traces.

**The cell itself, both arms, 16 seeds:**

| arm | goodput median | session median | DATA bursts median | lost turns | DATA bursts by rung |
|---|---|---|---|---|---|
| bare (today's pricing) | 8932 bps | 24.2 s | 1 | 1 | 0: 20, 24: 13 |
| T/2 rows priced | 7192 bps | 30.1 s | 3 | 1 | 0: 35, 24: 11 |

**Reading.** The arms lose the same one turn; they differ in how many turns the message takes. The compressed message
fits one rung-24 burst (8 × 475 B) and needs three rung-0 bursts (8 × 171 B), each with its turnaround and reply. The T/2
rows make rung 0 look a little better, the steady-state goodput price picks it more often, and the short message takes
more turns. That is payload-aware selection ([`prd_payload_aware_selection_2026-10-11.md`](../reference/prd_payload_aware_selection_2026-10-11.md)),
not the lost reply. C-loss A (a ~1 s lost-turn charge here) or B (a step-up margin) would not reach F1 by construction,
so neither was built; the choice goes back to the owner.
