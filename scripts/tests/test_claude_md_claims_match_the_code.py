#!/usr/bin/env python3
"""`CLAUDE.md` is read every session — its claims about the code must still be true.

## The failure this exists to stop

On 2026-09-22 the workstream row for C2 read *"blocked: `SYMBOL_RATE = 2400.0` in
`run_goodput_selection_campaign.py`"*. Commit `7f5e3e6`, **earlier in the same session**,
had replaced that literal with `SHIPPED_SYMBOL_RATE`. C2 was unblocked, needed no radio,
and was the highest-value item available — and it went unrun for hours because the file
everybody reads said it was blocked.

Nothing caught it, because nothing checked. Every other artefact in this repo that can
drift from the code has a guard asserting the two against each other
(`test_cost_model_burst_structure_matches_what_the_phy_transmits`,
`test_shipped_symbol_rate.py`, `test_airtime_budgets_agree.py`,
`test_surface_geometry_is_declared.py`). The always-read planning file did not.

The harm is not that a document was wrong. It is that **a wrong document routed the work**.

## What it checks, and what it deliberately does not

It extracts claims of the shape `` `NAME = value` `` from `CLAUDE.md` — the exact shape the
stale row used — and, where `NAME` is a module-level constant this repo actually defines,
asserts the value still matches.

**Historical references are allowed and necessary**: this repo's convention is "newest fact
wins — retire, don't accrete", so text that *records* a retired value ("`7f5e3e6` replaced
the stale `SYMBOL_RATE = 2400.0`") is correct prose, not drift. A claim is treated as
historical only when its own line says so. That keeps the escape hatch narrow and visible
rather than making the guard toothless.

This is deliberately a **small** check. It cannot verify prose, and it is not trying to: it
verifies the one class of claim that is mechanically checkable and that has already routed
work wrongly once.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

#: Packages searched for the assignment. Source text, not imports: the claims worth
#: checking include harness constants (`SYMBOL_RATE` lives in a `scripts/` module) and
#: dataclass field defaults (`max_burst_s`), neither of which a module-attribute lookup
#: reaches — and a guard that skips the claim that actually caused the incident is inert.
SEARCH_DIRS = ("arq", "modem", "fec", "channel_sim", "radio", "scripts")

#: Words that mark a claim as a record of something retired rather than a live assertion.
HISTORICAL = ("stale", "was ", "were ", "retired", "until", "no longer", "formerly",
              "replaced", "before", "old ", "previously", "used to", "superseded")

#: SCREAMING_CASE only — module-level constants, which is the shape the incident had
#: (`SYMBOL_RATE = 2400.0`). Lower-case field defaults are deliberately EXCLUDED: a claim
#: like "floor and crawl rungs are `max_burst_frames=1`" is scoped to a subset of rungs and
#: is true, while the dataclass default is 16, so checking them produces false positives.
#: A guard that cries wolf gets muted, and a muted guard is how this class of drift survives.
#: The trade is explicit: narrower, and every failure it reports is real.
CLAIM = re.compile(r"`([A-Z][A-Z0-9_]{2,}(?:\.[A-Za-z0-9_]+)?)\s*=\s*([-\w.\"']+)`")


def _lines_with_claims():
    for lineno, line in enumerate((ROOT / "CLAUDE.md").read_text().splitlines(), 1):
        for name, value in CLAIM.findall(line):
            yield lineno, line, name, value


#: A claim that names a source file is checked against THAT FILE ONLY. This is the whole
#: point: the stale row said "blocked: `SYMBOL_RATE = 2400.0` in
#: `run_goodput_selection_campaign.py`", and `2400.0` is still legitimately assigned in the
#: twelve harnesses that reproduce published 2400 Bd results
#: (`scripts/tests/test_shipped_symbol_rate.py` PINNED). A repo-wide search therefore passes
#: the very claim that routed the work wrongly; only the file scope catches it.
FILE_IN_LINE = re.compile(r"`?([A-Za-z0-9_/]+\.py)`?")


def _assignments(name: str, only_file: str | None = None) -> set[str]:
    """Every value this repo assigns to ``name``, read from source rather than imported.

    Source text on purpose: importing would miss dataclass field defaults and would drag in
    every `scripts/` harness. Returns an empty set when the repo never assigns the name,
    which is the "not a claim about our code" case.
    """
    bare = name.split(".")[-1]
    pat = re.compile(rf"^\s*{re.escape(bare)}\s*(?::\s*[^=\n]+)?=\s*([-\w.\"']+)",
                     re.M)
    found: set[str] = set()
    if only_file:
        hits = [q for d in SEARCH_DIRS for q in (ROOT / d).rglob("*.py")
                if str(q).endswith(only_file)]
    else:
        hits = [q for d in SEARCH_DIRS for q in (ROOT / d).rglob("*.py")
                if "/tests/" not in str(q)]   # a test may legitimately pin a retired value
    for f in hits:
        for m in pat.finditer(f.read_text(errors="ignore")):
            found.add(m.group(1))
    return found


def test_claude_md_makes_at_least_one_checkable_claim():
    """If this goes to zero, the regex has drifted and the guard is silently inert —
    the exact failure mode this file was written about."""
    assert list(_lines_with_claims()), (
        "no `NAME = value` claims found in CLAUDE.md. Either the file stopped making them "
        "or CLAIM no longer matches their shape; a guard that checks nothing is worse than "
        "no guard."
    )


@pytest.mark.parametrize(
    "lineno,line,name,value",
    [pytest.param(*c, id=f"L{c[0]}-{c[2]}") for c in _lines_with_claims()],
)
def test_a_live_claim_about_a_constant_is_still_true(lineno, line, name, value):
    named = FILE_IN_LINE.search(line)
    only = named.group(1) if named else None
    live = _assignments(name, only)
    if not live:
        where = f" in {only}" if only else ""
        pytest.skip(f"this repo assigns no {name}{where}; not a claim about our code")

    def _num(s):
        try:
            return float(s)
        except ValueError:
            return None

    claimed = _num(value)
    if any(v == value or (claimed is not None and _num(v) == claimed) for v in live):
        return

    lowered = line.lower()
    assert any(h in lowered for h in HISTORICAL), (
        f"CLAUDE.md:{lineno} claims `{name} = {value}` but the code assigns "
        f"{sorted(live)}.\n\n"
        f"If this is a live claim it is STALE — and a stale claim in the always-read file "
        f"routes the work, which is how C2 sat 'blocked' for hours by a constant that had "
        f"already been removed.\n\n"
        f"If it is a deliberate record of a retired value, say so on the same line (any of: "
        f"{', '.join(repr(h.strip()) for h in HISTORICAL)}).\n\n"
        f"  line: {line.strip()[:200]}"
    )
