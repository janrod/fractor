# Release qualification rehearsal, 2026-12-07 night, on `main` `a5ba8b94`

Dated record; not edited after the fact. The laptop rows of [`release_checklist.md`](../reference/release_checklist.md) on
`main` `a5ba8b94` (2ad, the wsr branches, T2's deletions, the packaging, the UI fixes; pushed 2026-12-07), run
unattended overnight (owner). Evidence class `sim` throughout; no radio was keyed. Before:
[2026-12-06](release_qualification_2026-12-06.md).

| # | check | result |
|---|---|---|
| 1 | Full suite, `python -m pytest -n 8`, gated on `$?` | **pass**: 6619 passed, 13 skipped, 5 xfailed, rc 0, 19 min 45 s (bench-b, 21:55-22:24 JST, 31 minutes after a restart; the last worker ran a long simulation test alone for ~8 min) |
| 2 | Reachability register | **pass** inside row 1: no `known_dead` row (T2) |
| 3 | Acceptance run | **pass**: 7 of 7 sections in 136 s (the mini); raw 4629 bps at +18 dB@4k (0.617x PACTOR-4's 7500 coded raw), delivered 1126 bps (0.204x their 5512 net, a lower bound on our side) |
| 4 | Fresh install, macOS | **pass**: `scripts/check_fresh_install.py` prints `fresh install PASSES` (the mini) |
| 4a | The packages | **Linux**: the `.deb` built on Debian 12 arm64 and amd64, `version`, the dry run (`WIRING OK`) and the console (HTTP 200) pass, apt installs it on arm64 ([record](packaging_linux_2026-12-07.md)). **macOS**: `Fractor.app` `a5ba8b94` built and installed on the bench-b 2026-12-07; its window stayed white until the bench-b was restarted (Safari loaded no local page either: macOS's WebKit, not the app) |
| 5 | Protosim standing matrix | **pass**: 8 scenarios x 16 seeds, 16 of 16 complete in each, 0 integrity, liveness or exception violations |
| 7 | Versions | package `0.1.0.dev0`, frame version 10 (v9 on the wire), `LOG_SCHEMA_VERSION` 1 |

Rows 6 (the claims audit) and 11-14 (before the repository goes public) were worked the same night on
`merge/night-1208`: a fresh-eyes documentation review (81 findings) and the pass on it, SECURITY.md, the rig port's
default from the author's machine removed. The public scrub itself (callsigns, host names, recordings) is the owner's
(O-pub).
