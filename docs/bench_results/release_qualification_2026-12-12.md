# Release qualification rehearsal, 2026-12-12, on `main` plus the 2t split

Dated record; not edited after the fact. The laptop rows of [`release_checklist.md`](../reference/release_checklist.md)
(BACKLOG A10), run on the staged `merge/a10-2t-1212` `70e579f2`: `main` `a909aad0` plus `build/2t-capture-only`
`9c5e7740` ([the split](capture_ring_split_2026-12-12.md)), so the merge call on 2t has a qualified tree behind it.
The one conflict, the capture-ring PRD's status line, kept `main`'s newer text. The tree is not `main`.

Machine: the Mac mini (Mac14,12, 12 cores, Python 3.12.12 in the bench venv), no station running, the bench off.
Sequential, each step gated on its own exit code (`~/fractor-bench-data/a10.zsh`, logs in
`~/fractor-bench-data/a10_2026-12-12/`). Evidence class `sim` throughout; no radio was keyed. Before:
[2026-12-11](release_qualification_2026-12-11.md).

| # | check | result |
|---|---|---|
| 1 | Full suite, `python -m pytest -n 8`, gated on `$?` | **pass** (13:28–13:45 JST): 6762 passed, 5 skipped, 5 xfailed, 0 failed, 17 min 05 s |
| 2 | Reachability register | **pass** inside row 1 |
| 3 | Acceptance run | **pass**: 7 of 7 sections in 134 s, 0 skipped |
| 4 | Fresh install, macOS | **pass**: `scripts/check_fresh_install.py` prints `fresh install PASSES` |
| 5 | Protosim standing matrix | **pass**: 8 scenarios × 16 seeds, 16 of 16 complete in each, 0 integrity, liveness or exception violations |

The protosim matrix, for the record (goodput bps, mean retransmits and key-downs a session):

| scenario | goodput | complete | retx | key-downs |
|---|---|---|---|---|
| static+12 | 1314.58 | 16/16 | 0.1 | 8.1 |
| static+4 | 860.93 | 16/16 | 0.1 | 8.1 |
| static+12-loss0.2 | 746.11 | 16/16 | 2.3 | 12.8 |
| drift+10-at--6dB/h | 1224.32 | 16/16 | 0.6 | 8.9 |
| fade+6-to--6@10s | 218.43 | 16/16 | 3.9 | 34.8 |
| static-15-robust | 3.77 | 16/16 | 0.1 | 7.4 |
| fade+6-to-0@8s | 435.84 | 16/16 | 1.6 | 13.9 |
| h6-static0 | 189.98 | 16/16 | 0.4 | 8.5 |

## What it says

The first rehearsal with nothing to trace: 0 failures in the full suite, where 2026-12-11's had two (a rung-1 list,
fixed then, and the wall-time flake of BACKLOG 4e, which did not recur here on the mini's 8-way run). The split adds no
failure on the whole tree; its own blast radius (2833 passed) and C3'' (33 of 33 identical to `main`, `stack-sim`) were
measured before. What the rehearsal cannot say: C4'', 2t's duplex check on the air, waits on the bench (BACKLOG A3), and
the release commit itself is still to come (A10 runs again on it).
