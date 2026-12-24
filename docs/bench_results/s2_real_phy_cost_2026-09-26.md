# S2 on the real PHY: same bytes, sessions that do not end — 2026-09-26

> **Diagnosed 2026-09-27, `s2_termination_2026-09-27.md`.** Not a teardown failure and not a
> hang. The initiator gives up early in both arms; the surviving responder then outlives it,
> because S2's ceiling widening (82.8 s per silent window) and its give-up credit (`extra = 4`
> per fallback step) together stretch the budget to 25 windows, 2092 s on seed 7. Over 12 seeds
> S2 delivers **+1410 B (5620 vs 4210)** and closes 7/12 against 12/12; removing both terms
> restores closure and **loses the rescue**. One dial, so design, not defect: the fix is the
> time-bounded hold of `prd_short_payload_frame.md` step 3 (b).

**Evidence class: `sim` (real PHY, two-station wall-clock sim, not protosim).** `arq.par_bench.
run_one_session`, `ccir_moderate`, +8 dB@4k, 600 B payload, `max_burst` 16, cfo 8 Hz, cpu_factor
1.0, `max_keydowns` 60, `max_virtual_s` 900. Paired seeds 2–7; S2 at the shipped N=3 / extra=4
against S2 disabled (`fade_fallback_after_silent_windows = 0`), on the tree **before** A7 (a)
(`c2e185a`). Harness: `scratchpad/s2_probe.py` (not in the repo; one call per session).

## Why this was measured

S2 was enabled at N=3 / extra=4 on an owner gate at 05:20 on 2026-09-26 (`e002734`), on a
**protosim** matrix. No full suite has run since. The next one stalled on
`test_par_bench.py::test_run_all_smoke_emits_all_four_families_and_round_trips` — a smoke that
runs real-PHY sessions — for more than 30 minutes on both the pre- and post-(a) trees. The
question was whether S2 changes real-PHY sessions that protosim called unaffected.

## Result

| seed | S2 off: delivered / closed / session | S2 on: delivered / closed / session |
|---|---|---|
| 2 | 110 B / yes / 220 s | 110 B / **no** / 638 s |
| 3 | 600 B / yes / 77 s | 600 B / yes / 77 s |
| 4 | 220 B / yes / 222 s | **550 B** / **no** / 869 s |
| 5 | 600 B / yes / 209 s | 600 B / yes / 178 s |
| 6 | 0 B / yes / 82 s | 0 B / **no** / 851 s |
| 7 | 600 B / yes / 216 s | 600 B / **no** / 647 s |

"closed" is `both_done`: both stations ended the session. Seed 1, on the post-(a) tree: 600 B
closed in 203 s off, 600 B in 420 s on.

**Bytes: the same or better.** S2 never delivers less. Seed 4 delivers 2.5× more, because the
session survives where it gave up without S2.

**Termination: 6/6 closed without S2, 2/6 with it.** Four sessions run to or toward the 900 s cap,
one (seed 7) after delivering all 600 B. The goodput figures that first looked like "S2 halves
goodput" (23.7 → 11.4 bps on seed 1) mostly measure this tail, not slower delivery.

**Why the par-bench smoke stalls.** Each non-closing session decodes real audio to the 900 s cap,
many times over in a smoke of dozens of sessions. It is slow, not hung.

**Why protosim did not show it.** protosim's shallow arms reported S2 as neutral on completion,
and its liveness invariant only fires after 900 s without progress. A session that delivered and
then fails to close inside the 900 s horizon passes that invariant. How the two simulators differ
on termination is not diagnosed.

## What is not established

- The mechanism. Candidates, none tested: the teardown exchange (DISCONNECT / linger) keyed on a
  fallback rung the peer is not listening for; the give-up credit (`extra = 4` per rung change)
  extending a session that has nothing left to do; the S2 peer mirror keeping a fallback armed
  after recovery (measured today in protosim, `docs/reference/prd_short_payload_frame.md`).
- Six seeds, one SNR, one channel. A sweep across SNR and channels is the obvious next step and
  is cheap.
- Whether A7 (a) changes it: the post-(a) tree shows the same pattern on the seeds it completed.

## For the owner

S2 was gated on its fade rescue, which stands. This adds a cost it was not priced on:
**sessions that should close do not.** Options, in increasing order of commitment:
1. keep S2 on, and treat non-termination as a defect to diagnose (liveness, not design);
2. keep S2 on but move the par-bench smoke out of the default suite until it is fixed;
3. disable S2 until termination is fixed.

Recommendation: 1, with the diagnosis at P0. The rescue is real and measured, and nothing here
shows lost bytes.
