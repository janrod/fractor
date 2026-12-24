# PRD — the block-size boundary and control on long-block rungs (T-qam path, step 2)

**Status: closed 2026-10-14 — the re-cut stall is real, and removing it does not pay on today's ladder; C2 parked again (§7), C1 skipped (owner), A1 waits for step 3. No protocol change.**
the T-qam path ([`prd_top_rung_2026-10-14.md`](prd_top_rung_2026-10-14.md) §7, owner 2026-10-14: "do
the path properly, in order"). Any option here changes station behaviour and returns to the owner
with its falsifier before code.

## 1. The problem, measured (`sim`, protosim, the fixed full-window receive)

With rung 27 (64-QAM, k = 5184) offered, `good` 20 kB sessions run 0.78× at +20 dB and 0.90× at
+22 dB ([record](../bench_results/top_rung_2026-10-14.md)). Fixing the full-window slot defect (step 1)
did not move either median. On the fixed simulator 17 of the 32 sessions in those two cells are
> 5% slower than today's ladder. Classified from each session's timeline
(`results/top_rung_2026-10-14/classify_fixed.json`):

| mechanism | in the 17 | sole cause |
|---|---|---|
| A. the responder's one-frame control lost on rung 27 (a 1.3 s frame at FER ≈ 0.21) | 6 | 2 |
| B. rung-27 data frames lost (5184-bit frames at FER ≈ 0.21) | 10 | 3 |
| C. the re-cut stall: the sender flies quiet probes instead of data while a block-size re-cut waits | 9 | 4 |

C is the largest link-layer share, and it also multiplies B: a lost rung-27 frame usually brings a
command back to rung 0, a block-size change with a hole outstanding.

**Why C happens** (`arq/turn.py`, `_build_burst` and `_consume_ack`). A re-cut to a new block size
lands only on a *current* acknowledgement, one whose cumulative frontier reaches one past the
highest chunk ever sent. It guards against the F2 stale-ack corruption. While the re-cut is
pending the sender flies no data, only robust KEEPALIVE probes (the F2 stage-2 quiet probe). With
one frame lost, every acknowledgement stops at that hole and none is current. The hole is never
retransmitted, so the re-cut waits for the quiet-probe escape after `recut_stall_turns` = 3 data-free
turns, about 13.5 s at these frame lengths. Seed 13 at +22 dB: one rung-0 frame lost, then 14 s of
heard KEEPALIVEs and no data. Nothing about this is specific to rung 27: rungs 23–25 (k = 3888)
cross block sizes too.

## 2. Research

* **The incumbents never re-cut on a rate change.** Mercury's in-session carousel cuts data into
  24-byte pieces every mode carries a whole number of, so *"a block survives any mode change"*.
  STANAG 5066 sizes its D_PDUs to the error rate, not the waveform
  ([`prior_art_arq.md`](prior_art_arq.md), the carousel section). TCP retransmits outstanding segments
  unchanged when its path changes.
* **They keep control short and robust.** PACTOR-4's control signals, VARA's 842 ms FSK ACK, and
  Mercury's control frames always on its most robust mode, *"so signalling survives when payload
  cannot"*.
* **This repo.**
  * The rung-independent unit was measured as programme step C and parked
    ([`prd_data_unit_2026-10-11.md`](prd_data_unit_2026-10-11.md)). Its oracle counted the frames
    the receiver discards at a re-cut (≤ 2.4%). It did not count the turns the sender spends waiting
    for a current acknowledgement before the re-cut can land, which is C. That PRD asked to be
    revisited if the ladder grew more block sizes.
  * KEEPALIVE rides the data rung by design: anchoring it cost a measured 13–18% at +12 dB
    ([`prd_turn_protocol.md`](prd_turn_protocol.md) §9, M7 review B).

## 3. Options (none built)

| | what | baseline copied | wire | risk |
|---|---|---|---|---|
| C1 | **Fill holes before the re-cut**: while a re-cut is pending, retransmit only the SACK holes at the block they were cut at, on a rung carrying it (`transmit_rung`'s `built_k` retarget already exists); the acknowledgement that fills them is current and lands the re-cut; after H turns without one, fall back to today's quiet probe | TCP / 5066: outstanding units are resent unchanged across a path or rate change | none | F2: data in flight during a pending re-cut is what the quiet probe forbids; the escape's soundness needs data-free turns, so C1 must hand over to a clean quiet probe |
| C2 | **A rung-independent data unit** (step C, revisited with the stall counted) | Mercury carousel, STANAG 5066 D_PDU sizing | DATA frame (v5 bundle) | a wire change; overlaps the byte-position v5 design |
| A1 | **Price the control rung**: a one-frame control burst rides whichever of {commanded rung, anchor} has the lower `airtime + FER × P_lost`, both of which the peer already decodes | Mercury: control on the most robust mode; M7-B's measured cost kept where FER ≈ 0 | none | needs `P_lost`, the cost of a lost reply, which step 3 (the turn price) measures |

## 4. Step 0 — how big is C, ladder-wide (written 2026-10-14 before the run)

An oracle, no protocol change (`scripts/run_recut_stall_oracle.py`). The §5 matrix of the T-qam PRD
(42 scenarios, 16 seeds, both arms, the fixed simulator). Per session it records the initiator's
quiet-probe turns (`_build_burst` taking the pending-re-cut branch) and the virtual time from each
to the initiator's next key-down, as a share of the session's delivery time.

* **C is worth building** if a scenario's median stall share (over its 16 seeds) reaches 10% of
  delivery time on today's ladder (the `without` arm). That is the data-unit PRD's bar, now on the
  quantity it did not count.
* **C is what blocks rung 27** if, in the two fired cells, removing the stall time from each
  `with` session would lift the median to ≥ 0.95×. That is an upper bound, since the time would
  partly be spent another way.
* If neither holds, C is parked again, now with the stall counted, and step 2 narrows to A1.

## 5. Falsifiers per option, written 2026-10-14 before anything is built

* **C1 (hole-fill before the re-cut).** While a re-cut is pending and unsynced, a turn with SACK holes
  re-flies only those chunks at their cut block, at most H = 1 such turn per pending re-cut; a
  hole-fill turn resets the quiet-probe clock (`_stall_turns`), so the escape still needs data-free
  turns. The current-ack gate is untouched, so a re-cut still lands only where the peer provably holds
  everything sent. It lands only if all hold:
  * the F2 suite passes unmodified: `arq/tests/test_turn_fuzz.py` (the `rechunk_delay` stale-ack
    scenarios), `arq/tests/test_turn.py` (the quiet-probe escape and stale-ack tests), and
    `radio/tests/test_station_transition.py`;
  * on today's ladder (the T-qam matrix, 16 seeds) no scenario falls below 0.98× and there are zero
    invariant or integrity failures;
  * it removes at least half of the stall time Step 0 measured, summed over the scenarios where Step
    0 found any.
* **A1 (priced control rung).** It needs `P_lost` from step 3 (the turn price). It lands only if
  today's ladder is never below 0.98× (M7 review B's +12 dB case included) and, with rung 27 offered,
  the sessions whose sole loss was a control frame on rung 27 (Step 0's class A) no longer lose it.
* **C2 (a rung-independent data unit)** is a wire change and goes to the v5 bundle decision with
  Step 0's stall share as its evidence. Nothing here builds it.

## 6. Evidence log

* 2026-10-14: Step 0 run (`scripts/run_recut_stall_oracle.py`, `sim`, rows
  `results/top_rung_2026-10-14/recut_stall.json`; [record](../bench_results/top_rung_path_2026-10-14.md)).
  * **C is worth building, on today's ladder.** The −18 dB deep fade spends a median 36.6% of its
    delivery time in quiet probes (worst session 45.7%). A traced seed waits through a 3888 → 972-bit
    re-cut and then a 972 → 96 one, 57 probe turns of about 10 s each. The −13 dB fade spends 7.0%;
    single sessions elsewhere reach 54% (`static+12` with 20% loss). This is probing time, not
    time lost: in a −18 dB fade little could be delivered anyway.
  * **C is not what blocks rung 27 at +20 dB.** With the stall removed (an upper bound) the fired
    cells read 0.865× at +20 dB and 1.016× at +22 dB. The +20 dB loss is mostly B: flying a
    5184-bit rung at FER ≈ 0.21, the selection question of steps 3–4.
  * **What it means for the options.** C1 (fill holes at the old block) helps only where a rung
    carrying the old block still flies, such as rung 27 ↔ rung 0 at +22 dB. In a deep fade no such
    rung survives, so it cannot help there. C2 (a rung-independent data unit) removes the re-cut
    everywhere and is a wire change, so it belongs to the v5 bundle decision, now with the stall
    counted. Its own Step 0 would measure the post-fade recovery delay, which this oracle does not
    separate. A1 stays small (sole cause in 2 of 17 slower sessions).

## 7. C2 Step 0 — what a rung-independent data unit would buy (owner 2026-10-14; written before the run)

Owner decision 2026-10-14 (`DECISIONS.md`): measure C2 toward the v5 bundle and skip C1. An oracle,
no protocol change (`scripts/run_data_unit_stall_oracle.py`, `sim`). A rung-independent unit never
waits for a current acknowledgement to change rate. The oracle removes that wait without F2 risk:
an acknowledgement consumed while a re-cut is pending lands the re-cut if it is fresh, that is, if
its frontier equals the receiver's true frontier at that instant (read from the peer session, both
in one process). A hole no longer blocks the re-cut. Two limits, both stated with the result:
* In a deep fade the oracle still needs an acknowledgement to arrive, and C2 would not, so there it
  understates C2.
* The receiver's out-of-order drop is left as today. The 2026-10-11 oracle bounded that term at
  ≤ 2.4% of data frames.

It runs on the T-qam matrix, 16 seeds, paired against the fixed simulator's runs
(`results/top_rung_2026-10-14/protosim_fixed.json`), today's ladder and with rung 27.

* **C2 goes to the v5 bundle as a measured candidate** only if, on today's ladder, the oracle
  delivers ≥ 1.2× median goodput in at least one scenario, puts none below 0.98×, and has zero
  integrity or invariant failures.
* **Reported, not gated:** the fade scenarios' recovery delay (delivery time less the fade's lift)
  under each arm, and the two rung-27 cells under the oracle.
* If the first condition does not hold, C2 is parked again with the stall counted.
* 2026-10-14: C2 Step 0 run (`scripts/run_data_unit_stall_oracle.py`, rows
  `results/top_rung_2026-10-14/data_unit_stall.json`). **The falsifier fires; C2 is parked again,
  now with the stall counted.** On today's ladder:
  * no scenario reaches 1.2×: the −13 dB fade gains most (1.136×, recovery after the lift 419 → 295 s),
    then `static+12` with 20% loss (1.072×);
  * the −18 dB fade falls to 0.942× (recovery 835 → 925 s). Landing the re-cut early commits the
    sender to 96-bit crawl blocks inside the fade, where today's stall waits the fade out;
  * one `fade+6-to--6` seed gives up and delivers nothing (both arms; prefix intact, invariants
    pass) where today it completes in 812 s.
  With rung 27 the fired cells read 0.852× (+20 dB) and 0.971× (+22 dB). The stall is not the
  blocker, and in fades it is partly protective. Rung 27's path goes on to the selection side (steps 3–5).
