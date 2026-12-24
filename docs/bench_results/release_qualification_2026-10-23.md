# Release qualification, laptop lines, on frame v5 (2026-10-23)

Dated record; not edited after the fact. The laptop half of [`release_checklist.md`](../reference/release_checklist.md)
(BACKLOG T-rq), run overnight with the bench off, on `c7fccfb` and then on `9f4e73f`, which fixes what this run found; the Linux suite ran on `fa01bfc`.
It is a qualification run, not a tag: the bench lines and the owner lines are stated, not run. The previous rehearsal,
on wire v4, is [`release_qualification_dryrun_2026-10-17.md`](release_qualification_dryrun_2026-10-17.md). Logs are in
`results/release_qualification_2026-10-23/`. Apple M2 Max, macOS, Python 3.13; Linux in Docker, aarch64.

## On the laptop

| # | check | result | evidence |
|---|---|---|---|
| 1 | Full suite on the exact commit | **pass on `c7fccfb`**: 5099 passed, 6 skipped, 17 xfailed, exit 0 (`pytest -n 8`, 17 min 45 s). `9f4e73f` changes no runtime module; its blast radius ran green (999 passed, 7 xfailed) | `full_suite.log`, the gate |
| 2 | Reachability register | **pass after a doc fix**: 86 rows (58 `required`, 5 `opt_in`, 16 `parked`, 7 `known_dead`), closure 63. `ARCHITECTURE.md` §4 still listed six `known_dead` rows; `qrm_excision` and `tap_lead` (the 2026-10-21 flag audit) were missing, and `version_mismatch_log` had become `required` at B3. Corrected | `scripts/tests/test_reachability.py` |
| 3 | Acceptance run | **failed on `c7fccfb`, passes on `9f4e73f`**: 7 of 7 sections, 150 s. Two defects (below) | `acceptance.log`, `acceptance_c7fccfb_crash.log`, `acceptance_attempt2_nameerror.log` |
| 4 | Fresh-clone install | **pass on macOS and on Linux** (Debian 12, aarch64, Python 3.11.17, `libportaudio2`), `9f4e73f`; on `c7fccfb` the Linux check passed but its suite could not collect on 3.11 (below) | `fresh_install_macos.log`, `fresh_install_linux.log` |
| 5 | Protosim standing matrix | **pass**: 8 scenarios × 16 seeds, 16/16 complete in each, 0 integrity / liveness / exception violations, the station's detected ACK | `protosim.log` |
| 6 | Claims audit | **pass after two edits**: the README gave the FTX-1F's emission as 2630–2640 Hz at 5 and 10 W, which only rung 3 at the 10 W cap measured; every coherent rung measured ≤ 2680 Hz (2026-10-18). Now stated per measurement. The ladder-profile table in `RESULTS.md` named no class; it is `sim` | this run |
| 7 | Versions | package `fractor 0.1.0.dev0`; wire **v5** (`arq.frame.FRAME_VERSION`); `LOG_SCHEMA_VERSION = 1` | `pyproject.toml`, `arq/frame.py`, `station_v0_03.py` |
| 7a | Jurisdiction declared | **open** (owner): no decision in `DECISIONS.md` on refusing to key without `--jurisdiction` | — |

The acceptance best-result lines, unchanged since 2026-10-17 (`sim`): raw 4629 bps at +18 dB@4k against PACTOR-4's raw coded 7500 (0.62×); delivered 1016 bps at +18 dB@4k against their net 5512 at +17 dB (0.18×, a lower bound on our side).

## Defects found, all fixed in `9f4e73f`

1. **Acceptance section G ran on v4 rung numbers.** B2's renumber converted section G's comments and its gate test but
   not its code: `_crawl_deliver(17, …)` raised `unknown robust crawl rung 17`. Mapped by
   [`v5_rung_map.md`](../reference/v5_rung_map.md): 17/18 → 5/6, 16 → 4, the fast-fade anchor 8 → 3. The QRM leg ran on
   v4-7, deleted with v5; it now runs on rung 13, v4-7's documented successor, which the gate test already expected.
   Rung 13 holds the leg's rule: 8/8 at SIR +6 dB, 0/8 at SIR 0 (the documented gap).
2. **Twenty-three scripts were broken as commands.** B2's transformer appended a helper below the
   `if __name__ == "__main__":` guard: `_v4` in 16 scripts (`run_acceptance.py` among them, which then died with
   `NameError`) and `_load_manifest` in 7 corpus re-decode scripts. Importing defines it, so every test passed. Moved
   above the guard; `scripts/tests/test_main_guard_is_last.py` scans every non-test file, with a negative control.
3. **The suite did not collect on Python 3.11**, the project's floor: a PEP 701 f-string in
   `modem/tests/test_channel_busy.py` (one file in the tree; every file compiled under 3.11). Rewritten.
   `check_fresh_install.py` now compiles the whole tree under the interpreter it checks; on the old `HEAD` under 3.11
   that step fails, as it should.
4. **The README quickstart's suite line could not pass on a fresh install**: `requirements.txt` alone fails collection
   on `nicegui` (the GUI tests). The line now installs `requirements-dev.txt` first.

## The README quickstart on Linux, literally (Debian 12, Python 3.11.17, `9f4e73f`)

| command | result |
|---|---|
| `station_v0_03.py --dry-run` | `WIRING OK`, 29/29 bytes bit-exact, 9 s |
| `run_station_sim.py` | 5/5 points delivered bit-exact, closed cleanly, SNR believable, 22 s |
| `run_phase0_validation.py` | `ACCEPTANCE: PASS`, 10 s |
| `run_acceptance.py` | 7/7 sections pass, 169 s |
| the suite on `requirements.txt` only | collection fails on `nicegui` (2 GUI modules): the reason for fix 4 |
| the full suite on `requirements-dev.txt`, `fa01bfc` | see "The full suite on Linux" below |

## The full suite on Linux (Debian 12, aarch64, Python 3.11.17, in Docker)

- **One process, any number of workers, does not fit.** Docker's VM has 7.7 GB, about 6 GB of it free. `-n 8` and
  `-n 4` lost workers to the kernel's OOM killer at 2.6–3.4 GB each, and xdist then raised its own `KeyError`; a
  serial run was killed at 41% with 6.2 GB resident. On Linux that is real memory, not macOS's RSS.
- **So it ran one file per process**, two at a time: 273 of 277 files pass (4930 passed, 16 xfailed, 32 skipped).
  The extra skips are tools the container lacks (`rigctld`, `ft8code`, `jt9`).
- **The other four files.**
  - `radio/tests/test_station_env.py`: one test needed a git checkout, and the tree is a `git archive`. It now skips
    outside one (`74c1058`).
  - `scripts/tests/test_extract_block_decodes_a_synthetic_flight.py`: passes alone (5 passed, peak 4.4 GB).
  - `arq/tests/test_par_bench.py` and `arq/tests/test_wallclock_sim.py` each passed 6 GB as one process; they run
    one test per process (result below).
- **With Hamlib installed (Debian's 4.5.4)**, five tests failed: that Dummy rig has no CAT PTT, which 4.7.2's does.
  They now skip there with the reason named (`74c1058`); `test_ptt_release.py` passes 25/25.
- **A memory observation for WS-R**, not a defect claim: single simulation tests reach 4.3–5.6 GB peak on Linux
  (below). Whether the station's own receive path needs anything like that on
  a 4 GB Pi is not measured here.
- **Those two, one test per process: all pass** (`test_par_bench.py` 32/32, `test_wallclock_sim.py` 123/123, exit
  0 each). The peaks: 5.6 GB (`test_par_bench`'s goodput smoke at `ccir_moderate`), 4.8 GB (`test_wallclock_sim`'s
  keep-up break-even).
- **Verdict: every test file passes on Linux and Python 3.11** once the two environment fixes of `74c1058` are in.
  The suite cannot run as one process inside 6 GB.


## Not run here

- **On the bench** (lines 8–10): the kill-9 latch passed 2026-10-18 (`ptt_guard_2026-10-18.md`); the shipped defaults
  flew as B8 2026-10-23 (`v5_b8_bench_2026-10-23.md`); emission through the PA is measured on both rigs for every keyable
  family (P-emit, 2026-10-18; the FTX-1F's coherent rungs legal only at the calibrated drive, default-on since
  2026-10-22). A tagged release re-runs them on its commit.
- **Before going public** (lines 11–14): `CONTRIBUTING.md` and the licence notice exist; there is no security policy and
  no issue templates; the scrub has not started; no second operator has tried the quickstart. Going public is the
  owner's call.
- **Research harnesses, off the release path, carried v4 rung keys** (BACKLOG T-v4h). B2's check ("no rung literal
  above 15") missed dict keys, grids and comparisons. Two scans (rung tuples, then an AST scan for 16–27 in rung positions)
  flagged 17 harnesses; 14 were real, the other three key spreading factors or FSK parameters. Fixed in `7e655c6` and `fa01bfc`, each against the harness's own v5 code. The worst:
  `run_one_number_protosim` patched historical floors by index, writing v4-1's 16 dB onto v5 rung 1. All import;
  seven ran at minimum size. Stored v4 results are untouched.
