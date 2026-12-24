# The public snapshot rehearsed: scrubbed, audited, its own suite and install (2026-12-13 night)

Dated record; not edited after the fact. BACKLOG A11 (O-pub). Run unattended under the owner's overnight mandate;
nothing was published and no repository was created (the owner's). Evidence class `sim` throughout.

## What was run

`scripts/make_public_snapshot.py OUT` (the owner's policy, DECISIONS 2026-12-06 / 2026-12-08: a fresh squashed tree,
placeholder calls, bench hostnames stripped, the tracked recordings dropped, the licensing contact kept). Each build
was copied into a folder on the bench-b with its own venv (`pip install -e .` of that folder, so the tests import
the snapshot's code, checked: `radio.__file__` inside it) and its full suite run there, `pytest -n 6`, next to a
running soak. The fresh-install check ran on the laptop from the snapshot's own `git init`.

| build (source) | audit | full suite | fresh install |
|---|---|---|---|
| `7e6c119e` (first tool) | passes | stopped at 24% (5 failures in, superseded) | — |
| `67e909c2` | passes | stopped at 29%, 0 failures (superseded by the map below) | **passes** (Python 3.13) |
| `fe025943` | passes | 6809 passed, 3 failed, 13 skipped, 5 xfailed (37 min) | — |
| `74ef83fd` | passes: 99 recordings dropped, 905 lines rewritten in 320 files, 4 paths renamed | the 9 files holding every failure so far and the callsign tests: 1230 passed, 1 skipped, 2 xfailed | **passes** |

Between `fe025943` and `74ef83fd` only three test files and one docstring changed, so the snapshot's suite at
`74ef83fd` is the 6809 that passed plus the three fixed ones.

## What it found, and what changed

In the tool (each now a test in `scripts/tests/test_make_public_snapshot.py`):

- **The map made the owner's call the "not configured" sentinel.** N0CALL is what `.env.example` ships and what the
  station refuses (`PLACEHOLDER_CALLSIGNS`), so JA1CALL rewritten to it was refused as no callsign in every test that
  used it as a real one. The second map (N1/N2/N3CALL) then broke the console's band-plan test, which reads JA1CALL as
  a JA call. The calls now map to **JA1CALL, N1CALL, JA2CALL** (JA1CALL, N1CALL, JA2CALL): each keeps its call's
  administration and none can be issued (four-letter suffixes). This deviates from DECISIONS 2026-12-08's
  "N0CALL / N1CALL" for those two reasons; the owner's to confirm.
- **Case and separators leaked**: `ja1call`, `ja1-call`, `JA1 CALL`, `n1call`, `ja2call`, `x86-box` and `bench-b` passed
  both the rewrite and the audit; calls now match in any case with one separator and keep both.
- **Host names inside file names**: `\bx86-box\b` missed `x86-box_stacksim_…` (underscore is a word character), and the
  tool renamed no paths. Paths are now renamed by the same map (4) and audited.
- **A dropped folder broke a link**: the recordings' removal emptied `docs/bench_results/wav/`, which a record links;
  an emptied folder now keeps a note saying the recordings are not published.

On `main`, seven tests whose content depended on the owner's calls now use their own literals or arithmetic (no code
path changed): the JA prefix fixture, the short CONNECT's frozen vectors (re-cut on JA1CALL/JA2CALL), the CW ID
airtime (PARIS units counted by hand; the owner gate's price stated as 93 units, 5.585 s), the sounding watchdog bound
(printed to 0.1 s), the 12- and 13-character callsign cases, and an ID-spacing assertion stricter than the rule it
tested (`IdTimer`'s docstring claimed that spacing; corrected).

## Left for the owner

| item | state | recommendation |
|---|---|---|
| the placeholder calls | JA1CALL / N1CALL / JA2CALL in the tool | keep: N0CALL cannot stand for a real call in this code |
| the station location | PM95tq and 35.69, 139.62 in 135 lines (tests, RESULTS, the sky records) | keep: the kept licensing contact names the callsign, and the call books publish the address |
| `CLAUDE.md` in the public tree | tracked, so published (154 lines of project rules); `.claude/` is untracked | keep: it is how the project is run |
| the LICENSE's Required Notice URL | `github.com/janrod/fractor`, the private repository | point it at the public repository's name once chosen |
| publishing | not done | the owner's: create the repository, push the snapshot |

**Addendum 2026-12-14 00:25 JST.** Checklist row 3 in the snapshot's own venv (the `74ef83fd` build, the
bench-b): `scripts/run_acceptance.py` 7 of 7 sections pass, 0 skipped, 158 s.

**Addendum 2026-12-14 00:25 JST.** Row 5 in the same venv: protosim 8 scenarios x 16 seeds, 16 of 16 complete
in each, 0 integrity, liveness or exception violations, every goodput identical to the 2026-12-13 afternoon rehearsal
on `main` (static+12 1314.58 bps, h6-static0 189.98). Rows 1, 3, 4 and 5 of the release checklist's laptop half
therefore pass on the public tree as built.
