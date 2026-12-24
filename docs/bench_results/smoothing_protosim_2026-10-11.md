# Selection smoothing is not on the station's path (2026-10-11)

Dated record; not edited after the fact. Evidence class `sim` (protosim, the station's own session
code). Harness `scripts/run_smoothing_protosim.py`; rows `results/smoothing_2026-10-11/ab.json`.

**Question (BACKLOG C-tie).** The unit model showed that selecting on the smoothed OLLA offset
(`RateController.sel_smoothing`) cuts rung changes 2.9–6× but realises 1–3% less priced goodput,
because a switch is free there. Does it cost or buy goodput in whole sessions?

**Falsifier, written before the run.** Smoothing stays the default unless the raw-offset arm is ≥ 5%
faster in median goodput in at least two scenarios and never ≥ 5% slower.

**Result.** 36 scenarios (the standing matrix, plus static `good` +4…+22 and `moderate` +2…+14 dB
with a known Doppler, 3 kB and 20 kB, faithful channel, burst 16) × 8 paired seeds: **identical**
in every scenario, to the bit/s, completion 8/8 in both arms. The patch was checked to reach both
stations' controllers (0.05 → 1.0) before the run.

**Why.** The station never calls the stateful `RateController.select`, where `sel_smoothing` lives.
Both ends run `select_stateless` on the wire report with the raw OLLA offset folded in, by design
(`arq/link.py` module docstring, "Determinism over hysteresis": private hysteresis would split the
two ends' rung choice and lose a key-down; "if flap shows up, fix it with a smoothed *report*").
Only the legacy stop-and-wait `arq/session.py` calls `select`. The reachability register now pins
the stateful selector as `known_dead` from the deployable (`stateful_selector_smoothing`).

**What it changes.** The 2026-10-11 C-tie test and the RESULTS row describe a mechanism the station
does not run; the question "does smoothing stay the default" is moot. The station's flap protection
is the half-dB report grid and the burst-long measurement. Whether a smoothed *report* would help
is open and unmeasured; the unit model's 1–3% says a free switch makes flapping cheap.
