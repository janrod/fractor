# Release qualification rehearsal on `c8f1ec3`, and the quickstart walked cold on Python 3.15 (2026-11-08)

Dated record; not edited after the fact. The laptop half of [`release_checklist.md`](../reference/release_checklist.md)
(BACKLOG T-rq) again, after the night of 2026-11-07 moved `main` (H-file merged, the decode map, the replay fix), and
spine step 6 (O-doc): the README quickstart followed literally in a fresh clone of the public remote, as a second
operator would. Still a rehearsal: 5a (B1c on the radios) and the owner's calls come first. Logs (git-ignored):
`results/release_qualification_2026-11-08/`. Apple M2 Max, macOS; Linux in Docker.

## The quickstart, literally (fresh `git clone` of `origin`, `c8f1ec3`)

`python3` on this Mac is now **Python 3.15.2** (Homebrew), so `python3 -m venv .venv` built a 3.15 venv; the README
says "3.11+ (developed on 3.13)" and no run had used 3.15.

| README step | result |
|---|---|
| `pip install -r requirements.txt` | pass, 20 s, wheels only (numpy 2.5.4, scipy 1.18.1, sounddevice 0.5.6) |
| `pip install -r requirements-dev.txt && python -m pytest -n 8` | **pass: 5291 passed, 2 skipped, 16 xfailed**, 15 min 10 s (`-n 9`) |
| `python scripts/run_acceptance.py` | **pass**, 7 of 7 sections, 143 s |
| `python scripts/run_station_sim.py` | pass, 5/5 points bit-exact, closed cleanly, 21 s |
| `python scripts/stations/station_v0_03.py --dry-run` | `WIRING OK`, 29/29 bytes bit-exact, 23 s |
| `python scripts/run_phase0_validation.py` | `ACCEPTANCE: PASS`, 10 s |

Friction a second operator meets: `run_acceptance.py` and `run_station_sim.py` rewrite two **tracked** files
(`results/acceptance.json`, `results/station_sim.json`), so the quickstart leaves a fresh clone modified. Not fixed
tonight (whether those results stay tracked is a repository-layout call). The `.env` half of the quickstart (a
callsign, a rig) and the on-air commands need a station and were not walked.

## The checklist's laptop lines

| # | check | result |
|---|---|---|
| 1 | Full suite on the exact commit | **pass** on Python 3.15.2 (above); the 2026-11-06 rehearsal ran 3.13 |
| 2 | Reachability register | **pass** (in the suite); 89 rows, closure 64, as `ARCHITECTURE.md` states since H-file |
| 3 | Acceptance run | **pass**, 7/7 |
| 4 | Fresh-clone install | **pass on macOS, Python 3.15.2** (46 s) **and on Linux**, Debian 12 `python:3.11-slim-bookworm`, x86_64 under emulation, Python 3.11.18, `libportaudio2` (65 s): every file compiles, the requirements import, `WIRING OK`, the editable install imports from outside the checkout |
| 5 | Protosim standing matrix | **pass**: 8 scenarios × 16 seeds, 16/16 complete each, 0 integrity, liveness or exception violations, detected ACK; every number identical to 2026-11-06 |
| 6 | Claims audit | tonight's edits only: the README antenna bullet and the `RESULTS.md` 2026-11-07 line name `real-HF` and quote the operating point (20 m, 100 W, 9213 km); the scorecard's rung-15 RRL 5 cites its `RF-bench` record |
| 7 | Versions | unchanged: `fractor 0.1.0.dev0`, wire v5, `LOG_SCHEMA_VERSION = 1` |

Not run: the bench lines 8–10 and the owner lines 11–14.
