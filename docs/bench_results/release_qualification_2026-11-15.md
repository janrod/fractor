# Release qualification, the laptop lines, on `f51bb60` (2026-11-15)

Dated record; not edited after the fact. The laptop half of [`release_checklist.md`](../reference/release_checklist.md)
(BACKLOG T-rq), run in the quiet window after the night's stack-sim campaigns
([release review](release_review_2026-11-14.md)). Still a rehearsal: the bench lines (B1c on v8) and the owner's calls
from the review come first. Apple M2 Max, macOS, Python 3.13 (the repository's `.venv`). Logs are in the session's
scratch directory, not kept.

| # | check | result |
|---|---|---|
| 1 | Full suite on `f51bb60`, `python -m pytest -n 8`, gated on `$?` | **pass**: 5453 passed, 6 skipped, 18 xfailed in 1199 s, rc 0 |
| 2 | Reachability register | **pass**: `test_reachability.py` inside row 1 |
| 3 | Acceptance run | **pass**: 7/7 sections in 196 s. Its raw line reads 4629 bps at +18 dB@4k, 0.617× PACTOR-4's 7500 coded raw. Its delivered line reads 1126 bps, 0.204× their 5512 net (a lower bound on our side) |
| 4 | Fresh install, macOS | **pass**: `scripts/check_fresh_install.py` prints `fresh install PASSES`. Linux not re-run (last pass 2026-11-08) |
| 5 | Protosim standing matrix | **pass**: 8 scenarios × 16 seeds, the detected ACK, 16/16 complete each, 0 integrity, liveness or exception violations |
| 6 | Claims audit | **done in the review**: the README and RESULTS now carry the measured comparison with the incumbents (`stack-sim`), the PHY figures labelled as such |
| 7 | Versions | package `0.1.0.dev0`, frame (wire) version 8, `LOG_SCHEMA_VERSION` 1 |

**Also run:** the branch `fix/t2-doppler-feed` at `a13a7eb` (main merged in) passes its blast radius: 3330 passed,
3 skipped, 17 xfailed. It is not merged (the owner's call, review §6).

**Friction, as on 2026-11-08:** the acceptance run rewrites the tracked `results/acceptance.json`. It was restored,
not committed.
