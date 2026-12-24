# Release qualification rehearsal, 2026-12-13 afternoon, on `main` after 2ag

Dated record; not edited after the fact. The laptop rows of [`release_checklist.md`](../reference/release_checklist.md)
(BACKLOG A10), run on `main` `a1073da9` (2ag merged as variant L: A1 for a limp peer, B1, B2), a clean tree. `main`'s
`2383a83d` adds docs only (PROTOCOL §8.2, README, the alpha spec), so the rows below qualify its code.

Machine: the Mac mini (Mac14,12, 12 cores, Python 3.12.12 in the bench venv), no station running, the bench off.
Sequential, each step gated on its own exit code (`~/fractor-bench-data/a10_1213.zsh`, logs in
`~/fractor-bench-data/a10_2026-12-13/`), in a detached worktree removed after. Evidence class `sim` throughout; no
radio was keyed. Before: [2026-12-12 night](release_qualification_2026-12-12_night.md).

| # | check | result |
|---|---|---|
| 1 | Full suite, `python -m pytest -n 8`, gated on `$?` | **pass** (14:50:10–15:08:21 JST): 6792 passed, 5 skipped, 5 xfailed, 0 failed, 18 min 10 s |
| 2 | Reachability register | **pass** inside row 1 |
| 3 | Acceptance run | **pass**: 7 of 7 sections in 136 s, 0 skipped |
| 4 | Fresh install, macOS | **pass**: `scripts/check_fresh_install.py` prints `fresh install PASSES` |
| 5 | Protosim standing matrix | **pass**: 8 scenarios × 16 seeds, 16 of 16 complete in each, 0 integrity, liveness or exception violations |

The protosim matrix is identical to 2026-12-12 night's in every scenario (static+12 1314.58 bps, static+4 860.93,
fade+6-to--6@10s 218.43, static-15-robust 3.77, h6-static0 189.98, the rest likewise). Protosim's stations are calibrated
and normalised, so 2ag's limp rule does not run there, and B1/B2 bite only on an unheard teardown, which no scenario
holds.

## What it says

`main` after 2ag qualifies on every laptop row with nothing to trace: 17 tests more than 2026-12-12 night's tree (A6's
Hamlib fix, 2ag's tests among them), one skip fewer, no failure. The suite ran 6.5 min longer than the night's 11 min 42 s
on the same machine; the ratio is not a budget and nothing else was measured. What the rehearsal cannot say: the release
commit is still to come, the Linux rows were last run 2026-12-11 in containers, and 2ag on air is the afternoon's bench.
