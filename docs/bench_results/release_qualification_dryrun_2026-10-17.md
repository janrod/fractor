# Release qualification, dry run on the laptop (2026-10-17)

Dated record; not edited after the fact. A rehearsal of [`release_checklist.md`](../reference/release_checklist.md)
on commit `2a3dfc0`, not a release run (BACKLOG T-rq): it shows which lines pass today on the laptop,
which wait for the bench, and which wait for the owner. CPU only; no radio. Apple M2 Max, macOS,
Python 3.13.

## On the laptop

| # | check | result | evidence |
|---|---|---|---|
| 1 | Full suite on the exact commit | **pass**: 4787 passed, 6 skipped, 15 xfailed, exit 0 (`pytest -n 8`, 14 min 40 s), on the tree committed as `2a3dfc0` | the summary line |
| 2 | Reachability register | **pass**: 76 rows (45 `required`, 9 `opt_in`, 16 `parked`, 6 `known_dead`), closure 61 modules; the six `known_dead` rows are documented in `ARCHITECTURE.md` §4 | `scripts/tests/test_reachability.py` |
| 3 | Acceptance run | **pass**: 7 of 7 sections (ladder, envelope, switches, robustness, WS2 streaming, channel readiness), 180 s | `results/release_dryrun/acceptance.log` |
| 4 | Fresh-clone install | **pass on macOS** (`scripts/check_fresh_install.py` on `2a3dfc0`); **Linux not run** (no machine; BACKLOG T-ci) | `results/release_dryrun/fresh_install.log` |
| 5 | Protosim standing matrix | **pass**: 8 scenarios × 16 seeds, 16/16 complete in each, 0 integrity / liveness / exception violations, the station's detected ACK (protosim's default since today) | `results/release_dryrun/protosim.log` |
| 6 | Claims audit | **pass**: README and RESULTS' opening (2026-10-16), every RESULTS section (2026-10-17) | BACKLOG T-claims |
| 7 | Versions | package `fractor 0.1.0.dev0`; wire **v4** (`arq.frame._VERSION`); `LOG_SCHEMA_VERSION = 1` | `pyproject.toml`, `arq/frame.py`, `station_v0_03.py` |

The acceptance run's best-result lines, for the release notes with their conditions: raw 4629 bps at
+18 dB@4k against PACTOR-4's raw coded 7500 (0.62×); delivered 1016 bps at +18 dB@4k against their net
5512 at +17 dB (0.18×, a lower bound on our side: the run's transfer is small). Both `sim`.

## On the bench — not run (radios)

| # | check | state |
|---|---|---|
| 8 | Kill-9 PTT latch (O1) | never run |
| 9 | Shipped defaults (B1) | waits for the bench |
| 10 | Emission | rungs 0 / 8 / 16 / 20 measured through the PA (A1); rungs 22, 26 and the FTX-1F unmeasured (P-emit) |

## Before the repository goes public — owner

| # | check | state |
|---|---|---|
| 11 | Scrub | not started; going public is the owner's TBD |
| 12 | Licence and policies | the PolyForm Noncommercial notice is in `LICENSE`; `CONTRIBUTING.md`, a security policy and issue templates are not written |
| 13 | First screen | **done** 2026-10-17: the README names the jurisdictions (JA / US / CA / AU / DE) and what is unproven (A3, the Pi, the 8 rungs never flown) |
| 14 | Quickstart | not tried by a second operator |

## What the dry run says

Every laptop line passes but Linux. What stands between this commit and a `v0.1.0a1` is the bench (O1,
B1, P-emit), the v5 bump the wire is waiting for (wire v4 today), a Linux install, the public-repo files
(line 12) and the owner's decisions on going public and on whether a station with no declared
jurisdiction should refuse to key.
