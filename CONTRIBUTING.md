# Contributing to Fractor

Fractor is open to be forked, scrutinized, explored, reviewed, and improved.
Replications, reviews, bug reports, and on-air reports are all as welcome as code.

## License & why there's a CLA

Fractor is source-available under the **PolyForm Noncommercial License 1.0.0**
([`LICENSE`](LICENSE)). It is free for any noncommercial purpose, including all
amateur-radio use, research, education, and use by charitable, public-safety and
government organizations. Commercial use requires a separate license from the
maintainer.

That model only works if the maintainer holds the rights to license the whole
codebase, so **contributions require agreeing to a lightweight Contributor License
Agreement** ([`CLA.md`](CLA.md)). You keep the copyright to your work and grant the
project the right to license it, including commercially.

If you don't want to agree to the CLA, you're still free to fork, modify and use
Fractor for any noncommercial purpose under the PolyForm Noncommercial license.

## How to contribute code

1. **Discuss first for anything non-trivial** — open an issue describing the
   change and the channel/physics reasoning behind it.
2. **Match the codebase conventions** (see [`CLAUDE.md`](CLAUDE.md)):
   - Python 3.11+, NumPy/SciPy. Type hints throughout.
   - Docstrings explain the **physics/design intent**, not just parameter types,
     with a citation back to the relevant `docs/design.md` section where relevant.
   - Every DSP block is validated against a **closed-form limit or a known
     reference curve** — not just "does it run." A plausible-but-wrong result is
     the worst outcome in a research codebase.
   - Every module has a `tests/` sibling. Before a change merges, the tests it can reach pass:
     `python scripts/select_tests.py --worktree --run` (its blast radius); the full suite
     (`python -m pytest -n 8`) runs at release.
   - Phases live in separate top-level packages (`channel_sim/`, `modem/`, `fec/`, `arq/`,
     `radio/`, plus `net/`, `stacksim/`, `scripts/gui/`, `packaging/`) with one-directional
     dependencies.
3. **Add a runnable harness** under `scripts/` for any new result, and document it
   in the relevant `docs/` memo — the project log is meant to be reproducible.
4. **Run the tests and the relevant validation script** before opening a PR.

## What's most useful right now

**On-air reports.** The alpha exists so that other operators test it over real HF paths: a two-way session over the
ionosphere is the one thing the bench cannot prove. Every session is worth a report, the ones that delivered most of
all, because they are the on-air reference:

1. Install, and run `fractor doctor` until it passes. If a row will not pass, open an issue with that row: it is a
   report about the install.
2. With a partner station, run sessions on the bands both licences allow, at least one in each direction.
3. After each session, select it in the console's History tab and press **Session report**, which writes one zip of
   the session's log, versions and `FRACTOR_*` settings (or run `python scripts/bug_report.py --log <session log>`,
   with `--worked` if it delivered). Look inside it, then open a **Session report** issue and attach it. The form
   asks for what the log cannot know: the antennas, the power, the path and what else was on the frequency.

What is open is [`docs/BACKLOG.md`](docs/BACKLOG.md); independent reviews of the deep-SNR floor claims are also
valuable.

**Security issues** go through [`SECURITY.md`](SECURITY.md), not a public issue.

*73.*
