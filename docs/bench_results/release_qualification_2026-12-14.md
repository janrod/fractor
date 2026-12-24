# Release qualification rehearsal, 2026-12-14 night, on `main` after the night's three station fixes

Dated record; not edited after the fact. The laptop rows of [`release_checklist.md`](../reference/release_checklist.md)
(BACKLOG A10), run unattended under the owner's overnight mandate on `main` `b176d013`. Since the last rehearsal
([2026-12-13](release_qualification_2026-12-13.md), `a1073da9`) the code gained three defect fixes: the decoder memory
fix (`d4c2f6d3`), 2ai (a full collection between held sessions; `rigctld` on loopback with a start handshake,
`797fea29`) and `run_soak`'s collection before its reading (`3f5589a5`).

Machine: the laptop (Apple M2 Max, Python 3.13 in the dev venv), the Mac mini and the bench-b busy with soaks, the
bench off. The mini's driver, each step gated on its own exit code, in a detached clean worktree (no `.env`), removed
after. Evidence class `sim` throughout; no radio was keyed.

| # | check | result |
|---|---|---|
| 1 | Full suite, `python -m pytest -n 8`, gated on `$?` | **pass** (03:12:11–03:29:00 JST): 6811 passed, 8 skipped, 5 xfailed, 0 failed, 16 min 48 s |
| 2 | Reachability register | **pass** inside row 1 |
| 3 | Acceptance run | **pass**: 7 of 7 sections in 133 s, 0 skipped |
| 4 | Fresh install, macOS | **pass**: `scripts/check_fresh_install.py` prints `fresh install PASSES` |
| 5 | Protosim standing matrix | **pass**: 8 scenarios × 16 seeds, 16 of 16 complete in each, 0 integrity, liveness or exception violations |

The protosim matrix is identical to 2026-12-13's in every scenario (static+12 1314.58 bps, static+4 860.93,
fade+6-to--6@10s 218.43, static-15-robust 3.77, h6-static0 189.98, the rest likewise). That is expected: the fixes
change memory and the rig transport, not a decision.

The skips, read with `-rs` on the 36 test files that can skip: the two parser fuzz tests (this venv has no
`hypothesis`; run separately with `hypothesis` installed to a scratch path, 14 of 14 passed), and data files not in
the checkout (a 2026-09-13 bench capture, a crawl calibration file, a recorded stack-sim run), a Doppler-gate case and
a claims test with nothing to check. The mini's venv has `hypothesis`, hence its 5 skips against these 8.

## What it says

`main` after the night's fixes qualifies on every laptop row: 19 tests more than 2026-12-13's tree (the fixes' tests
among them), nothing to trace. What it cannot say: the release commit is still to come, the Linux rows were last run
2026-12-11 in containers, and neither 2ai fix has been flown on the bench.
