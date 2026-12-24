# Release qualification rehearsal, 2026-12-10/11 night, on the staged `merge/night-1210-all`

Dated record; not edited after the fact. The laptop rows of [`release_checklist.md`](../reference/release_checklist.md),
run unattended overnight (owner asleep, the night's calls delegated) on the staged tree, not on `main`. The tree is
`main` `1c9a0ef0` plus four branches:

- the lockstep clock fix (`fix/lockstep-binade`);
- the OLLA pin fix (`fix/olla-pin`);
- rung 1's deletion (`build/retire-r1`);
- the UI review's A3 (`ui/a3-dead-code`).

Evidence class `sim` throughout; no radio was keyed. Before: [2026-12-08](release_qualification_2026-12-08.md).

| # | check | result |
|---|---|---|
| 1 | Full suite, `python -m pytest -n 8`, gated on `$?` | **2 failures, then traced** (bench-b, `340fa0bb`, 00:11–00:39 JST): 6667 passed, 13 skipped, 5 xfailed, 2 failed, 27 min 21 s. One was rung 1's deletion (the protosim ISI test's rung list), fixed in `0de93d7e`. The other, `test_pat_mode::test_the_real_tnc_runs_under_the_ui_supervisor_and_stops_on_sigint`, passes alone: a real TNC process waits up to 60 s under the 8-way run, the wall-time class of BACKLOG 4e. |
| 2 | Reachability register | **pass** inside row 1 |
| 3 | Acceptance run | **pass** (the mini, `340fa0bb`): 7 of 7 sections in 133 s. On the first tree (`b6757a5c`) it crashed in section F: its A2 walked rungs (0, 1) by literal index, which the blast radius cannot see. Fixed in `c5407eef` (A2 runs rung 0, as `test_A2` already did). |
| 4 | Fresh install, macOS | **pass** (the mini, `b6757a5c`): `scripts/check_fresh_install.py` prints `fresh install PASSES` |
| 5 | Protosim standing matrix | **pass** (the mini, `b6757a5c`): 8 scenarios × 16 seeds, 16 of 16 complete in each, 0 integrity, liveness or exception violations |

## What the rehearsal found

Rung 1's deletion had passed its own focused run (205 tests). The merge candidate's blast radius then failed 36 tests
in 20 files, and acceptance crashed on it. Every failure is code that names rung 1 by index or holds it in a frozen
table:

- literal rung lists in tests;
- the wire-constant and station-build goldens;
- the station doc's pinned ladder;
- the sounding plans' frame counts;
- a control operating point that had split on rung 1.

All were fixed on `build/retire-r1` (`c5407eef`, `cada1f69`, `0de93d7e`). The goldens lost rung 1's entries and
nothing else, which was checked by comparing the stripped golden with the build. A deletion is done when the blast
radius on the merge tree says so, not when the deleted thing's own tests pass.

## Re-run on the combined tree, 01:21–01:49 JST (added the same night)

On `6889fb39`: the tree above, the fixes it found, and the UI review's built items (A4, A8, U5, U7, U9, U11, U12).

| # | check | result |
|---|---|---|
| 1 | Full suite, `-n 8`, gated on `$?` | **pass** (bench-b, 01:21:51–01:49:03): 6677 passed, 13 skipped, 5 xfailed in 27 min 11 s, rc 0. `test_pat_mode`'s real-TNC test passed under the 8-way run this time; 4e's wall-time exposure stands. |
| 2 | Reachability register | **pass**, inside row 1 |
| 3 | Acceptance run | **pass** (the mini, 01:21:57–01:24:20): 7 of 7 sections |
| 4 | Fresh install, macOS | **pass** (the mini): `fresh install PASSES` |
| 5 | Protosim standing matrix | **pass** (the mini, done 01:25:07): 16 of 16 in every scenario, 0 violations |

Three commits followed on the same branch, each with a green blast radius on its exact tree:

- A6's console-crash measurement and stale-Sent fix (`1dd55044`);
- the departed host's data socket fix (`90f4f685`);
- the station-detach PRD (`99c43055`), whose delta from `a6b728ca` passed 1266 with 1 skipped.

The release commit still owes the full checklist; this tree is not it.
