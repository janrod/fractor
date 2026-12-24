# PRD — price the coherent rungs on the receiver the station runs (T/2)

**Status: Step 0 done 2026-10-15 and re-run 2026-10-18 after C-turn — the falsifier fires both times, identically; not proposed. Waits on pricing a lost reply's timeout (C-price's open part), not on C-turn.** No pricing change.
Owner decision 2026-10-15 (`DECISIONS.md`): write this PRD, falsifier first, then the gate. Part of the T-qam
path ([`prd_top_rung_2026-10-14.md`](prd_top_rung_2026-10-14.md) §7, step 5).

## 1. The problem, measured

The selector prices every coherent rung on `arq/fer_surface_chain.py`, measured with the bare
symbol-spaced `RungLink`. The station has run the fractionally-spaced (T/2) receiver by default since
the 2026-09-13 gate (`--t2`). Step 5 decoded the same audio on both
([`top_rows_t2_2026-10-15.md`](../bench_results/top_rows_t2_2026-10-15.md), `passband-sim`, 256 blocks):
* T/2 gains 0.5–1.1 dB on `good` for the dense and lean rungs (0, 3, 24, 27). It loses 0.2–0.9 dB on
  `moderate` and AWGN, one-sidedly (rung 0 on AWGN 0 won / 21 lost).
* Own-regime shifts spread 1.23 dB, so the bare rows mis-rank the rungs against the receiver that
  flies.
* Rung 3's `good` row is 0.76 dB stale, carried from before the long-delay fit reached it.

## 2. Research — the baseline and the improvement

* **Baseline copied: this repo's own rule**, earned twice. Price on the station chain, not a genie
  (the 2026-09-27 honest-pricing correction, `honest_pricing_2026-09-27.md`); a rung's floor is the
  measured crossing of the row it is priced on (ladder programme B, 2026-10-11). The incumbents price
  on the receiver they ship, by construction. This change applies the rule to the receiver that ships.
* **Improvement:** none beyond fidelity. The rows become the receiver the station runs; rung 3's
  stale row goes.
* **Cost:**
  * every coherent declared floor moves to its T/2 crossing (rung 0 +17.9 → +17.2, rung 3 +9.3 → +9.1,
    others within 0.3 dB), with the pinned floor and scorecard tests re-derived;
  * the selector leans more robust on `moderate`, where sim T/2 is worse.
  * Sim T/2 may not be the radio's T/2: the default rests on real-radio evidence (the FTX-1F's
    16-QAM) that this simulator does not model. That is a stated limit, not a reason to price on a
    receiver the station does not run.

## 3. Solution

Emit `FER_SURFACE_CHAIN` from the chain generator's arm Z (`frac_spaced=True`) for every coherent
rung on the module's grid (−2…+26 dB, unchanged; extending it to +30 dB is a separate question that
matters only for rung 27's top, deferred to its landing). Step 5's rows already cover the selectable
rungs 0, 3, 6, 8, 22, 23, 24, 25. The retired rungs 1, 2, 4, 5, 7 are measured the same way so the
module stays one receiver (not priced; about 1.5 h). The legacy and baseband columns are untouched.
Declared floors follow the new rows (programme B).

## 4. Step 0 and the landing falsifier, written 2026-10-15 before the run

**Step 0** (`scripts/run_t2_pricing_protosim.py`, `sim`): protosim on the T-qam matrix (42 scenarios:
the standing matrix, the deep fades, and `good` / `moderate` at +16…+30 dB at 3 kB and 20 kB), 16
paired seeds, today's ladder (no rung 27). The channel's truth is the T/2 rows in **both** arms, since
that is the receiver that flies. Only the selector's belief differs:
* ``bare``: the selector prices on today's module (bare rows, today's floors);
* ``t2``: the selector prices on the T/2 rows, with each coherent floor set to its T/2 own-regime
  crossing.

**The T/2 surface goes to the owner for landing** only if:
* no scenario falls below 0.98× median goodput (``t2`` against ``bare``);
* zero invariant or integrity failures;
* the full suite passes with every re-derived pin carrying its reason.

A gain is reported, not required: a price corrected toward the receiver that flies is adopted if it
is never worse. If a scenario falls below 0.98×, the cell is traced before anything is proposed.

## 5. Evidence log

* 2026-10-15: Step 0 run (`scripts/run_t2_pricing_protosim.py`, `sim`, rows
  `results/top_rung_2026-10-14/t2_pricing.json`; T/2 floors used: rung 0 17.2, 3 9.1, 6 8.7, 8 1.6, 22 −3.0,
  23 5.1, 24 9.6, 25 3.6). **The falsifier fires**: two scenarios fall below 0.98×, with zero invariant or
  integrity failures. Gains elsewhere: the −6 dB/h drift 1.336×, `moderate` +18 dB 1.124× (3 kB) and
  1.048× (20 kB), the fades 1.005–1.018×.
  * `good` +18 dB, 20 kB: **0.805×**. The truth is the same in both arms. The T/2 rows make rung 0 look
    better (FER 0.109 against 0.141 at +16 dB), so the selector flies rung 0 in 12 of 16 sessions
    against 7. Its 1458-bit frames need more turns for 20 kB than rung 24's 3888-bit frames, and the
    price under-charges a turn. A better-informed selector does worse because its objective misprices
    turns. This is the cause behind rung 27's +20 / +22 dB loss (T-qam path step 3, C-turn).
  * `static+4`: **0.945×**. With the Doppler unknown, the coherent rungs fall back to floor + margin.
    Rung 25's floor moves 3.4 → 3.6 dB on T/2, past the margin at +4 dB, and 9 of 16 sessions stay on
    rung 8 (5 with bare pricing). Rung 25 still reads FER 0.078 there on T/2: the rule's discreteness,
    not a row error.
  Not proposed. The T/2 rows are the receiver that flies, but they pay only once the turn is priced.
  Re-run this Step 0 after C-turn settles the turn price.
* 2026-10-18: re-run after C-turn, identical to the decimal (0.805× at `good` +18 dB 20 kB, 0.945× at `static+4`, 0 failures); the turn's airtime is priced right and a lost reply's timeout is not ([record](../bench_results/t2_pricing_rerun_2026-10-18.md)).
