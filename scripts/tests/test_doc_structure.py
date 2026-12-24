"""The documentation has a structure, and this test keeps it (owner, 2026-10-06).

The docs sprawled once: a 668-line `CLAUDE.md`, a 1344-line `STATUS.md` that turned from a
current-state file into a history file, a backlog scattered across six documents, and 28 evidence
notes linked from nowhere. Conventions written in prose did not stop it, for the same reason a
reachability rule in prose did not stop orphaned code: nothing checked. So this does, in the shape
of `scripts/tests/test_reachability.py` — a structural assertion that turns the suite red when a
document drifts out of its place. The architecture it enforces is `docs/README.md`.

What it asserts:
  * every relative link in every document resolves (records included — a dead link is a defect);
  * every spine document is linked directly from `CLAUDE.md`, the entry point;
  * every spine document stays within its line budget (living documents are edited in place);
  * no spine document links to a retirement stub;
  * every evidence note (`docs/bench_results/*.md`) and every proposal (`docs/reference/prd_*.md`)
    is cited by at least one document outside `docs/archive/`;
  * every proposal carries a ``Status`` line near its top.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

#: The spine: living documents, edited in place, each with one job and a line budget.
SPINE_BUDGET = {
    "CLAUDE.md": 200,
    "README.md": 350,
    "docs/README.md": 80,
    "docs/ARCHITECTURE.md": 400,
    "docs/BACKLOG.md": 300,
    "docs/DECISIONS.md": 200,
    "docs/RESULTS.md": 700,
    "docs/LESSONS.md": 300,
    "docs/PROTOCOL.md": 500,
}
#: Spine documents CLAUDE.md must link directly (the root README is the public face, not a
#: working document; `docs/README.md` is the map the root README links).
LINKED_FROM_CLAUDE = [p for p in SPINE_BUDGET if p not in ("CLAUDE.md", "README.md", "docs/README.md")]
#: Paths kept only so old citations resolve; nothing living may point at them.
STUBS = {
    "docs/STATUS.md",
    "docs/reference/open_workstreams_2026-09-21.md",
    "docs/reference/todo_from_review_2026-08-29.md",
    "docs/reference/todo_from_review_2026-09-05.md",
}

_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_FENCE = re.compile(r"```.*?```", re.S)


def _tracked() -> set[str] | None:
    """Repo-relative paths git tracks, or None outside a git checkout.

    The structure governs committed documents. An untracked draft (a PRD another workstream has
    not landed yet) is not an orphan of this tree, and judging it would make the test flag every
    local work-in-progress file."""
    import subprocess
    try:
        out = subprocess.run(["git", "ls-files", "docs", "CLAUDE.md", "README.md"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return set(out.split())


_TRACKED = _tracked()


def _is_doc(rel: str) -> bool:
    return _TRACKED is None or rel in _TRACKED


def _all_docs() -> list[str]:
    docs = {str(p.relative_to(ROOT)) for p in (ROOT / "docs").rglob("*.md")}
    return sorted(d for d in docs | {"CLAUDE.md", "README.md"} if _is_doc(d))


def _links(rel: str) -> list[str]:
    """Relative file targets of every markdown link in ``rel``, resolved to repo paths."""
    text = _FENCE.sub("", (ROOT / rel).read_text(errors="ignore"))
    out = []
    for m in _LINK.finditer(text):
        target = m.group(1).split("#", 1)[0]
        if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target):
            continue
        out.append(os.path.normpath(os.path.join(os.path.dirname(rel), target)))
    return out


@pytest.mark.parametrize("rel", _all_docs())
def test_every_relative_link_resolves(rel):
    missing = [t for t in _links(rel) if not (ROOT / t).exists()]
    assert not missing, f"{rel} links to paths that do not exist: {missing}"


def test_spine_is_linked_from_claude_md():
    linked = set(_links("CLAUDE.md"))
    absent = [p for p in LINKED_FROM_CLAUDE if p not in linked]
    assert not absent, f"CLAUDE.md is the entry point and must link every spine document: {absent}"


@pytest.mark.parametrize("rel,budget", sorted(SPINE_BUDGET.items()))
def test_spine_stays_within_its_line_budget(rel, budget):
    n = len((ROOT / rel).read_text().splitlines())
    assert n <= budget, (f"{rel} is {n} lines against a budget of {budget}. Move history to "
                         f"docs/devlog.md or docs/archive/, detail to its own note, and link it.")


@pytest.mark.parametrize("rel", sorted(SPINE_BUDGET))
def test_spine_does_not_link_to_retirement_stubs(rel):
    hits = sorted(set(_links(rel)) & STUBS)
    assert not hits, f"{rel} links to retired stubs {hits}; link the document that replaced them"


def test_no_evidence_note_or_proposal_is_an_orphan():
    citers = {p: (ROOT / p).read_text(errors="ignore") for p in _all_docs()
              if not p.startswith("docs/archive/")}
    candidates = [p for p in sorted((ROOT / "docs/bench_results").glob("*.md")) +
                  sorted((ROOT / "docs/reference").glob("prd_*.md"))
                  if _is_doc(str(p.relative_to(ROOT)))]
    orphans = []
    for path in candidates:
        rel = str(path.relative_to(ROOT))
        if not any(path.name in text for p, text in citers.items() if p != rel):
            orphans.append(rel)
    assert not orphans, ("cited by nothing outside docs/archive/ — give each a home in RESULTS.md "
                         f"(the evidence index), a PRD, or BACKLOG.md: {orphans}")


@pytest.mark.parametrize("path", [p for p in sorted((ROOT / "docs/reference").glob("prd_*.md"))
                                  if _is_doc(str(p.relative_to(ROOT)))],
                         ids=lambda p: p.name)
def test_every_proposal_carries_a_status_line(path):
    head = "\n".join(path.read_text(errors="ignore").splitlines()[:15])
    assert re.search(r"status", head, re.I), f"{path.name} has no Status line in its first 15 lines"


LAYER_STATES = {"designed", "redesigned", "grown"}


def _layer_rows() -> list[list[str]]:
    """The rows of ARCHITECTURE.md's layer table (the section "The stack, top to bottom")."""
    text = (ROOT / "docs/ARCHITECTURE.md").read_text()
    sec = text.split("## The stack, top to bottom", 1)[1].split("\n## ", 1)[0]
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in sec.splitlines()
            if line.startswith("| ") and not line.startswith("| layer |")]
    return rows


def test_every_layer_names_its_design():
    """Owner 2026-11-25, "every layer should be designed": each layer of ARCHITECTURE.md's table says whether it was
    designed, redesigned or grown; a designed or redesigned layer links its design document, and a grown one names the
    BACKLOG item that designs it, which must exist in BACKLOG.md."""
    rows = _layer_rows()
    assert len(rows) >= 10, rows
    backlog = (ROOT / "docs/BACKLOG.md").read_text()
    bad = []
    for row in rows:
        assert len(row) == 4, row
        layer, _code, state, doc = row
        if state not in LAYER_STATES:
            bad.append((layer, f"state {state!r}"))
        elif state in ("designed", "redesigned") and "](" not in doc:
            bad.append((layer, "no design document linked"))
        elif state == "grown":
            m = re.search(r"BACKLOG (\w+)", doc)
            if not m or not re.search(rf"^\| {re.escape(m.group(1))} \|", backlog, flags=re.M):
                bad.append((layer, "no BACKLOG item that exists"))
    assert not bad, bad
