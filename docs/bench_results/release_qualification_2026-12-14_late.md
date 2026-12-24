# Release qualification rehearsal, 2026-12-14 late evening, on `main` after A6's two rig fixes

Dated record; not edited after the fact. The laptop rows of [`release_checklist.md`](../reference/release_checklist.md)
(BACKLOG A10), run unattended on `main` `0e3e7356` on the Mac mini (no station running, rigs off), the driver's steps
each gated on their own exit code, in a detached clean worktree with no `.env`. Since the morning's rehearsal
([2026-12-14](release_qualification_2026-12-14.md), `b176d013`) the code gained A6's two rig-control fixes (a level
read that does not answer no longer drops the rig transport; the FTX-1 refused on a Hamlib that numbers 1051 as another
radio; [record](packaging_a6_hamlib465_gatekeeper_2026-12-14.md)). Evidence class `sim` throughout; no radio was keyed.

| # | check | result |
|---|---|---|
| 1 | Full suite, `python -m pytest -n 8`, gated on `$?` | **pass** (22:55:30–23:12:29 JST): 6840 passed, 5 skipped, 5 xfailed, 0 failed, 16 min 59 s |
| 2 | Reachability register | **pass** inside row 1 |
| 3 | Acceptance run | **pass**: 7 of 7 sections in 133 s, 0 skipped |
| 4 | Fresh install, macOS | **pass**: `scripts/check_fresh_install.py` prints `fresh install PASSES` |
| 4a | The packages | **partly, on the night's builds** (the record above): the macOS app from `ed96f4b1` and the amd64 `.deb` from `bc0b2623`, the code this commit carries; the release commit's own builds are still to come |
| 5 | Protosim standing matrix | **pass**: 8 scenarios × 16 seeds, 16 of 16 complete in each, 0 integrity, liveness or exception violations |

The protosim matrix is identical to 2026-12-13's in every scenario (static+12 1314.58 bps, static+4 860.93,
fade+6-to--6@10s 218.43, static-15-robust 3.77, h6-static0 189.98, the rest likewise). That is expected: the fixes
change the rig transport, not a decision. Against the mini's last run (2026-12-13, 6792 passed) the suite gained 48 tests, the night's fixes'
among them; the morning's 6811 was the laptop's, whose venv lacks `hypothesis` (8 skipped against 5).

## What it says

`main` after A6's fixes qualifies on every laptop row, nothing to trace. Still to come: the release commit and its own
builds, and the bench rows, of which tomorrow morning's rig test flies the Linux package.
