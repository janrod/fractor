# Release qualification rehearsal, laptop lines, on `005de8d` (2026-11-06)

Dated record; not edited after the fact. This rehearses the laptop half of
[`release_checklist.md`](../reference/release_checklist.md) (BACKLOG T-rq), run overnight with the bench off. It is a
rehearsal, not the release commit: spine step 5a (B1c, the 2026-10-25 defaults on the radios) and the owner's calls
come first, and the checklist runs again on the commit to be tagged. Logs (git-ignored) are in
`results/release_qualification_2026-11-06/`. Apple M2 Max, macOS, Python 3.13; Linux in Docker.

## On the laptop

| # | check | result | evidence |
|---|---|---|---|
| 1 | Full suite on the exact commit | **pass**: 5199 passed, 5 skipped, 16 xfailed, exit 0 (`pytest -n 9`, 16 min 18 s) | `fullsuite.log` |
| 2 | Reachability register | **pass**: 87 rows (59 `required`, 5 `opt_in`, 16 `parked`, 7 `known_dead`), closure 63. `ARCHITECTURE.md` still gave the 2026-10-23 count (86, 58 `required`; `late_reply_deferral` joined on 2026-10-25); corrected | `scripts/tests/test_reachability.py`, in the suite |
| 3 | Acceptance run | **pass**: 7 of 7 sections, 137 s | `acceptance.log` |
| 4 | Fresh-clone install | **pass on macOS** (Python 3.13) **and on Linux** (Debian 12 `python:3.11-slim-bookworm`, x86_64, Python 3.11.18, `libportaudio2`), both from `005de8d`: every file compiles, `WIRING OK`, the editable install imports from outside the checkout | `fresh_macos.log`, `fresh_linux.log` |
| 5 | Protosim standing matrix | **pass**: 8 scenarios × 16 seeds, 16/16 complete in each, 0 integrity, liveness or exception violations, the station's detected ACK | `protosim.log` |
| 6 | Claims audit | **only tonight's edits audited**: the RESULTS real-time envelope rows (`passband-sim`, platform and operating point named) and the README's file-send and Pat lines (no number). The rest of the README and RESULTS is not re-audited here | this run |
| 7 | Versions | package `fractor 0.1.0.dev0`; wire **v5** (`arq.frame.FRAME_VERSION`); `LOG_SCHEMA_VERSION = 1` | `pyproject.toml`, `arq/frame.py`, `station_v0_03.py` |
| 7a | Jurisdiction declared | decided 2026-10-24 (option A); the release notes must state it | `DECISIONS.md` |

## Also run

`scripts/run_station_sim.py`, the two v0.03 stations through the real PHY in virtual time. Its output on `005de8d` is
identical, line for line outside timing, to its output on `88e0211` (before tonight's receive speedups,
[`wsr_algorithms_first_2026-11-06.md`](wsr_algorithms_first_2026-11-06.md)): 5/5 points bit-exact and closed cleanly,
with the same rungs, key-downs and SNR reports.

## Not run

- The bench lines 8–10.
- The owner lines 11–14.
- H-file (branch `ws-h/file-send`, unmerged): the rehearsal is of `main`.
