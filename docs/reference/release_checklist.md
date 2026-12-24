# Release qualification checklist — v0.1.0a1 and after

The one list a release candidate passes before it is tagged (BACKLOG A10; the
[WS-T product PRD](prd_alpha_wst_evidence_2026-10-16.md) §5). Run it on the exact commit to be
tagged and record the run as a dated `bench_results/release_qualification_<date>.md`, one line per
item with its evidence. A line that cannot pass is stated in the release notes, never skipped
silently. The alpha's scope contract is [`alpha_v0.1_spec.md`](alpha_v0.1_spec.md).

## On the laptop

| # | check | passes when | evidence |
|---|---|---|---|
| 1 | Full suite on the exact commit | `python -m pytest -n 8` exits 0, gated on `$?`, with no pipe | the summary line and the commit hash |
| 2 | Reachability register | `scripts/tests/test_reachability.py` passes; every `known_dead` row is documented in `ARCHITECTURE.md` | the register's counts |
| 4a | The packages | `packaging/build_macos.sh` and `packaging/build_linux.sh` (arm64 and amd64) build on the release commit; each app's `fractor version` names it and `fractor station --dry-run` prints `WIRING OK` with `PATH=/usr/bin:/bin`; the `.deb` installs with apt; `Fractor.app` opens its window on a Mac that has not run it (Gatekeeper's Open Anyway, the microphone prompt) | the build logs and versions ([macOS](../bench_results/packaging_spike_2026-12-07.md), [Linux](../bench_results/packaging_linux_2026-12-07.md)) |
| 3 | Acceptance run | `scripts/run_acceptance.py` prints its passing verdict | the verdict line |
| 4 | Fresh-clone install, macOS and one Linux | a new venv, `pip install -r requirements.txt`, then `station_v0_03.py --dry-run` prints `WIRING OK`; `pip install -e .` imports the packages from outside the checkout | `scripts/check_fresh_install.py` prints `fresh install PASSES` on the laptop; on Linux, the same script's transcript |
| 5 | Protosim standing matrix | zero invariant or integrity failures and zero stranded sessions at 16 seeds, the station's ACK model | the harness table |
| 6 | Claims audit | every README and `RESULTS.md` headline names its evidence class, and none reads stronger than it (T-claims) | the audit's list |
| 7 | Versions recorded | the package version, the wire version and `LOG_SCHEMA_VERSION` are in the release notes | the notes |
| 7a | Jurisdiction declared | **decided 2026-10-24 (option A):** an undeclared station keys only where every plan it knows allows data (`radio.band_plan.COMMON`), never under one country's plan by default; the release notes state it | the decision in `DECISIONS.md` |

## On the bench (radios into dummy loads)

| # | check | passes when | evidence |
|---|---|---|---|
| 8 | Kill-9 PTT latch (O1) | a hard-killed station leaves both rigs un-keyed (`prd_hamlib_rig.md` §5) | `RF-bench` record |
| 9 | Shipped defaults (B1) | a two-machine session with every default on delivers bit-exact both ways and closes cleanly | `RF-bench` record |
| 10 | Emission | every keyable family ≤ 2.8 kHz at −26 dB through the PA (P-emit); an unmeasured family is named in the notes | `RF-bench` record |

## Before the repository goes public

| # | check | passes when |
|---|---|---|
| 11 | Scrub | no owner identity in defaults, no credentials or private recordings in the history being published |
| 12 | Licence and policies | the PolyForm Noncommercial notice, `CONTRIBUTING.md`, a security policy and issue templates are in place |
| 13 | First screen | the README's first screen states the covered jurisdictions and what is unproven (two-way over a real path, the Pi, rungs never flown) |
| 14 | Quickstart | the README's package quickstart, walked cold on a machine that never ran Fractor, reaches a passing dry run (an outside operator's run, F2, was dropped from the alpha on 2026-12-06: the testers' first installs, reported through F-evid, are that check) |
