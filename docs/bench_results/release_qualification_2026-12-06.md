# Release qualification rehearsal, the laptop lines, on `main` (2026-12-06 night)

Dated record; not edited after the fact. The laptop half of [`release_checklist.md`](../reference/release_checklist.md)
(BACKLOG T-rq), run under the owner's autonomous mandate (2026-12-05 ~22:00) after the night's bench. Still a
rehearsal: the release commit is not chosen (6a, F-evid, O-pub and O-rel are open). Run on the bench-b (Apple M1 Pro)
and the Mac mini (M2 Pro), Python 3.13, the bench venv; logs in `~/Dev/` on each machine.

| # | check | result |
|---|---|---|
| 1 | Full suite, `python -m pytest -n 8`, gated on `$?` | **fail, then pass**: on `9f33b859` 2 failed, 6584 passed (bench-b, 00:27-00:40). Both traced and fixed (below); on `d5429d50` (the fix) **6595 passed, 4 skipped, 13 xfailed, rc 0** (the mini, 00:44-01:00). `main` is `fb89fc9e`: that tree plus the `select_tests` fix, whose own tests and the doc test pass on it (762 passed) |
| 2 | Reachability register | **pass**: `test_reachability.py` inside row 1; 62 `required`, 8 `opt_in`, 16 `parked`, 7 `known_dead` (the `known_dead` rows documented in ARCHITECTURE; their per-row decision is T2, the owner's) |
| 3 | Acceptance run | **pass**: 7 of 7 sections in 157 s; raw 4629 bps at +18 dB@4k (0.617x PACTOR-4's 7500 coded raw), delivered 1126 bps (0.204x their 5512 net, a lower bound on our side) |
| 4 | Fresh install, macOS and Linux | **pass**: `scripts/check_fresh_install.py` prints `fresh install PASSES` (new venv, `WIRING OK`, packages import from outside the checkout) on macOS (`9f33b859`, bench-b) and on Linux (`c690aec2`, Debian 12 `python:3.11-slim-bookworm` in Docker on the laptop, aarch64, Python 3.11.18, `libportaudio2`, 01:03) |
| 5 | Protosim standing matrix | **pass**: 8 scenarios x 16 seeds, 16 of 16 complete in each, 0 integrity, liveness or exception violations (`sim`) |
| 6 | Claims audit | **done for the README and the alpha spec** the same night (O-doc): the bench, Doppler and blocker claims brought to the evidence |
| 7 | Versions | package `0.1.0.dev0`, frame version 10 (v9 on the wire), `LOG_SCHEMA_VERSION` 1 |

**The two full-suite failures, both outside the blast radii that had run:**

- `test_no_ab_switches`: Yr v10 (merged 2026-12-03) left four research env switches read in shipped code
  (`FRACTOR_SILENCE_OWNER`, `FRACTOR_ANSWER_START_WINDOW`, `FRACTOR_ANSWER_START_MARGIN_S`,
  `FRACTOR_ANSWER_START_MARGIN_COHERENT_S`). `TurnConfig`'s fields now take their shipped defaults directly,
  decision-identical with no environment set.
- `test_excision_qam::test_0db_sir_recovery[3]`: rung 3 without excision delivered 9 of 12 at 0 dB SIR against a bound
  of 8. It passes on `8f9f4eb0` and fails on `d193fcd8`, the 2m label fix: rung 3's frames ran 0.28 dB under their
  label and now sit at it. The bound re-pinned to 9 with the trace; excision ON still delivers strictly more.

**Why the blast radii missed them, and the fix:** `scripts/select_tests.py` skipped relative imports, so a change
reaching tests only through a package's `from .module import ...` selected none of them (2m's change to
`channel_sim/awgn.py` reaches the excision test only through `channel_sim.profiles`). Fixed with a test (`fb89fc9e`).
Blast radii taken before 2026-12-06 may have under-selected; this full suite on the merged code is the backstop.

Not run here: the bench lines 8-10 (O1 and the emission held on 2026-10-18/22; B1 is the night's bench,
[record](night_bench_2026-12-05.md)) and the before-public lines 11-14.
