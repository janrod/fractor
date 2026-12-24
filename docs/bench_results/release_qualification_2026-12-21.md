# Release qualification rehearsal, 2026-12-21, on `main` after A6's Linux fixes, with the packages

Dated record; not edited after the fact. The laptop rows of [`release_checklist.md`](../reference/release_checklist.md)
(BACKLOG A10) on `main` `31c8ec11`, the first rehearsal since A6's real-rig fixes merged (the packaged PTT guard, the
old-Hamlib refusal, the drive-check advice; [record](a6_linux_ftx1f_linux-box_2026-12-16.md)). The code is identical to
today's `main` (`88207fc2` and `73251ff6` change docs only). Evidence class `sim` throughout; no radio was keyed.

**Method.** Rows 1–5 on the Mac mini, reached over Tailscale, in a detached clean worktree with no `.env`. A driver ran
the steps one after another, each gated on its own exit code. The mini was shared with another session's lockstep G1
grid (three runs at a time, [record](g1_top_rung15_2026-12-21.md)), so the suite ran at `-n 4` (agreed with that
session) where the checklist names `-n 8`. Row 4a on the laptop: each package built on `31c8ec11`, from a clean
worktree for macOS and from `git archive` of the commit for Linux.

| # | check | result |
|---|---|---|
| 1 | Full suite, `python -m pytest -n 4`, gated on `$?` | **pass** (09:44:13–10:04:43 JST): 6847 passed, 5 skipped, 5 xfailed, 0 failed, 20 min 30 s |
| 2 | Reachability register | **pass** inside row 1 |
| 3 | Acceptance run | **pass**: 7 of 7 sections in 134 s, 0 skipped |
| 4 | Fresh install, macOS | **pass**: `scripts/check_fresh_install.py` prints `fresh install PASSES` |
| 4a | The packages | **pass on every row a machine can run**: the three below; Gatekeeper's Open Anyway click on a Mac is the owner's |
| 5 | Protosim standing matrix | **pass**: 8 scenarios × 16 seeds, 16 of 16 complete in each, 0 integrity, liveness or exception violations |

The protosim matrix is identical to [2026-12-14 late's](release_qualification_2026-12-14_late.md) in all eight
scenarios (static+12 1314.58 bps, fade+6-to--6@10s 218.43, static-15-robust 3.77, h6-static0 189.98, the rest
likewise), as expected: A6's fixes touch the rig transport, the guard and a message, not a decision. The suite gained
7 tests over 12-14's 6840 (A6's).

## The packages (row 4a)

| package | built | SHA-256 (first 12) | checks |
|---|---|---|---|
| `Fractor-0.1.0.dev0-31c8ec11-macos-arm64.zip`, 61 MB (`Fractor.app` 148 MB) | `packaging/build_macos.sh`, a fresh venv (Homebrew Python 3.13, PyInstaller 6.22.3, NumPy 2.5.5, SciPy 1.18.1), 54 s | `4c9f88b5a722` | the seal valid (`codesign --verify --deep --strict`); from cwd `/` with `PATH=/usr/bin:/bin` and an empty home: `fractor version` names `31c8ec11`, frame 10; `fractor station --dry-run` prints `WIRING OK`, 29/29 bytes bit-exact; `fractor -m radio.ptt_guard --help` exits 0 (the entry point the guard needs); `fractor ui --no-browser` answers HTTP 200 after 3 s |
| `fractor_0.1.0~dev0+31c8ec11_amd64.deb`, 75 MB | `packaging/build_linux.sh` in the 2026-12-14 Debian 12 build image (Python 3.11, the same `requirements.txt`) | `46d28846dc56` | `apt install` on a clean Ubuntu 24.04 amd64 container (Hamlib 4.5.5 pulled in); as a normal user, `PATH=/usr/bin:/bin`: version `31c8ec11`, the dry run `WIRING OK` 29/29 bit-exact, the guard entry point exits 0 |
| `fractor_0.1.0~dev0+31c8ec11_arm64.deb`, 68 MB | the same script in a native arm64 build image made from the same Dockerfile (the CM5 is offline) | `74133d131eef` | the same four checks on a clean Ubuntu 24.04 arm64 container: all pass |

The packages stay on the laptop (`~/Dev/fractor-wt-pkg/packaging/dist`, `~/fractor-bench-data/2026-12-21_pkg`) and are
not published; the release commit gets its own builds.

## What it says

`main` with A6's fixes qualifies on every laptop row, and its three packages build and pass their checks, the PTT
guard's frozen entry point among them. That entry point is the one the 2026-12-16 fix restored; before, no package ran
the guard. Nothing to trace. Still to come: the release commit and its own builds, the Open Anyway click, the
IC-7300 on Ubuntu 26.04's own Hamlib, and the bench rows 8–10.
