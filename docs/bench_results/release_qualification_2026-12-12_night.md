# Release qualification rehearsal, 2026-12-12 night, on `main` after 2t, A13 and A9

Dated record; not edited after the fact. The laptop rows of [`release_checklist.md`](../reference/release_checklist.md)
(BACKLOG A10), run on `main` `e2d89b11` (2t's split, A13's calibrated default and limp mode, A9's docs), a clean tree.
Unlike the afternoon's rehearsal this tree is `main` itself, so the rows below qualify what is pushed.

Machine: the Mac mini (Mac14,12, 12 cores, Python 3.12.12 in the bench venv), no station running, the bench off.
Sequential, each step gated on its own exit code (`~/fractor-bench-data/a10n.zsh`, logs in
`~/fractor-bench-data/a10_2026-12-12_night/`). Evidence class `sim` throughout; no radio was keyed. Before:
[the afternoon](release_qualification_2026-12-12.md).

| # | check | result |
|---|---|---|
| 1 | Full suite, `python -m pytest -n 8`, gated on `$?` | **pass** (22:13:48–22:25:31 JST): 6775 passed, 6 skipped, 5 xfailed, 0 failed, 11 min 42 s |
| 2 | Reachability register | **pass** inside row 1 |
| 3 | Acceptance run | **pass**: 7 of 7 sections in 133 s, 0 skipped |
| 4 | Fresh install, macOS | **pass**: `scripts/check_fresh_install.py` prints `fresh install PASSES` |
| 5 | Protosim standing matrix | **pass**: 8 scenarios × 16 seeds, 16 of 16 complete in each, 0 integrity, liveness or exception violations |

The protosim matrix is identical to the afternoon's to the second decimal in every scenario (static+12 1314.58 bps,
fade+6-to--6@10s 218.43, static-15-robust 3.77, h6-static0 189.98, the rest likewise), as expected: protosim models the
link layer, and nothing between the two trees changed it.

## What it says

`main` as pushed qualifies on every laptop row with nothing to trace: 13 tests more than the afternoon's tree (A13's and
A9's), one skip more (the log at `-q` names no reasons), no failure. What the rehearsal cannot say: the release commit is still to
come (A10 runs again on it), the Linux rows were last run 2026-12-11 in containers, and 2ag (a capped station's
coherent frames priced on a robust report, `stack-sim`) is an open design item that no row of the checklist exercises.
