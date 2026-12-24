# C-t2: the T/2 pricing Step 0 re-run after C-turn (2026-10-18)

Dated record; not edited after the fact. Evidence class `sim` (protosim, `fer_source = "chain"`). The re-run the PRD
asked for once C-turn settled the turn price ([`prd_t2_pricing_2026-10-15.md`](../reference/prd_t2_pricing_2026-10-15.md)
§4–5, falsifier written 2026-10-15). Same instrument (`scripts/run_t2_pricing_protosim.py`), matrix (42 scenarios),
16 paired seeds and T/2 rows (`results/top_rung_2026-10-14/rows_t2.jsonl`, arm Z, 256 blocks); today's code (the
detected-ACK protosim default since 2026-10-17; rung 27 on the ladder and never selected, no calibrated drive).
Rows `results/top_rung_2026-10-14/t2_pricing_2026-10-18.json`.

**Result: identical to 2026-10-15 to the printed decimal.** `good` +18 dB 20 kB **0.805×** (8931.6 → 7192.5 bps) and
`static+4` **0.945×**, the two cells under 0.98×; zero invariant or integrity failures; the gains as before (the
−6 dB/h drift 1.336×, `moderate` +18 dB 1.124× at 3 kB and 1.048× at 20 kB, the fades 1.005–1.018×).

**Reading, by the falsifier as written: it fires again; nothing is proposed.** The PRD expected C-turn to clear the
0.805× cell. C-turn settled the turn price's airtime terms (dead air, ACK) and found them right; what remains
under-priced is a LOST reply's timeout ([`ack_term_2026-10-18.md`](ack_term_2026-10-18.md)). That is the cell's traced
cause (the T/2 rows favour rung 0, whose smaller frames need more turns), so the T/2 surface waits on pricing a lost
reply, not on C-turn. `static+4` is the floor + margin rule's discreteness (rung 25's T/2 floor 3.6 dB) and is
unchanged.
