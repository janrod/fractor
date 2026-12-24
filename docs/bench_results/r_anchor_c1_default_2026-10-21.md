# R-anchor's slot cap: the protosim leg holds, default-on (2026-10-21)

Dated record; not edited after the fact. Evidence class `sim`. The owner's C1 (DECISIONS 2026-10-21): run the cap's
protosim leg, then default-on before B1 if it holds. Instrument `scripts/run_r_anchor_step0.py` with the new
`CAP_MODE=flag` arm, which sets the built `AdaptiveLink.anchor_slot_cap = 2` (the station's `--anchor-slot-cap`)
rather than the harness's own patch. `LEG=protosim`, 12 scenarios × 16 seeds, both arms, on main at 7c1d675 plus B1
(see the note below). Rows `results/r_anchor/protosim_flag_2026-10-21.json`.

**The rule, written 2026-10-16 before the first run** (`r_anchor_step0_2026-10-16.md`): no scenario's median
goodput below 0.98×, none completes fewer, zero invariant failures.

| scenario | shipped bps | capped bps | ratio | completed |
|---|---|---|---|---|
| static+12 / static+4 / static+12-loss0.2 | 2608.1 / 1011.2 / 1558.7 | same | 1.000 | 16/16 each |
| drift+10-at--6dB/h | 1441.6 | 1441.6 | 1.000 | 16/16 |
| fade+6-to--6@10s / fade+6-to-0@8s | 227.3 / 157.1 | same | 1.000 | 16/16 each |
| fade+6-to--13@10s / fade+6-to--18@10s | 154.2 / 135.2 | same | 1.000 | 16/16 each |
| h6-static0 | 325.0 | 325.0 | 1.000 | 16/16 |
| static-15-robust / static-12-robust-3k / static-8-robust-3k | 1.0 / 24.7 / 31.0 | same | 1.000 | 16/16 each |

**It holds:** every scenario 1.000×, completions unchanged, zero invariant failures. What this leg can say is
limited. Protosim prices frames from FER surfaces and models no decode CPU, so it shows only that the cap leaves the
protocol's behaviour unchanged. The CPU saving is the passband measurement, 41–53% less window-decode CPU in
robust sessions with outcomes unchanged (`r_anchor_rerun_2026-10-21.md`).

**Default-on.** `AdaptiveLink.anchor_slot_cap = 2`; the station's `--anchor-slot-cap` defaults to 2, and 0 decodes
every slot. The reachability row is `required`. The Step 0 harness's `shipped` arm now pins `None`, so it remains the
uncapped reference.

**Note on the run.** The first launch died when a worker opened `fec/wire_tables.npz` while B1's recorder was
rewriting it (the writer is now atomic). The relaunch ran start to finish on one code state. Its workers imported
`fec/wire_rng.py`, which protosim reaches only through link construction; protosim decodes no audio, so the tables
cannot move its outcomes.

**What the flip touched in the tests.** 43 receiver tests fed multi-frame rung-8 DATA bursts to a receiver whose
session was still IDLE, a shortcut no deployed station sees: DATA arrives in CONNECTED windows, and the cap applies
only to idle and control windows (`TurnSession.is_idle`, `expects_control`). Those five files now pin the uncapped
anchor pass with a fixture that says why. One wall-clock CPU-model count moved with the cap, as expected: the idle
ceiling's decode frames went 3 → 2. The blast-radius gate passed afterwards (2606 passed).
