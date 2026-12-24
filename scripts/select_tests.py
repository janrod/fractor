#!/usr/bin/env python3
"""Which tests does this change actually put at risk? — the blast radius of a diff.

The full suite is **~45 minutes single-process** and growing, which makes "run everything"
the wrong default for a PR and a merge: it is slow enough that it gets skipped, and the
2026-09-23 rungs 8/9 ship is what skipping it costs — seven tests red on main, five of
them guards, found only by a run nobody had done.

So this selects. Given a git range it prints the test files a change can plausibly break:

* a changed **test** file — run it;
* a changed **module or script** — every test whose transitive import closure reaches it: imports,
  ``importorskip("a.b")`` / ``import_module("a.b")`` strings, and paths named in code (whole, or as the
  last segment of a ``/``-built path, which covers ``spec_from_file_location`` loads), plus
  ``pkg/tests/test_*mod*.py`` by name;
* a changed **doc or data file** — every test whose code names it in a string literal, because several
  docs are *pinned* by tests (``docs/reference/station_v0_03.md`` is asserted field by field). A name in a
  comment or docstring does not count: until 2026-10-18 it did, and it doubled the selection.

**It is deliberately over-inclusive.** A missed test is a red main; an extra test costs
seconds. Where it cannot attribute a changed file to any test it says so explicitly rather
than reporting a clean selection — that is the case where the full suite is still the
honest answer.

**The gate since 2026-10-18** (owner: "only test changes that actually need testing"): `main` moves
after ``--worktree --run`` is green, and the full suite belongs to release qualification. So on top of
the token match, a changed module also selects every test whose **transitive import closure** reaches it
(imports, ``importorskip("a.b")`` / ``import_module("a.b")`` strings, and paths named whole or as the last
segment of a ``/``-built path); those hits are never narrowed. A dependency or test-config change selects
everything, and keying-capable code (``scripts/``, ``radio/``) runs the antenna-interlock guard.

**What it still cannot see**: runtime coupling with no import, such as a shipped constant that a distant
test asserts a number against without importing its module. The full suite at release catches those.

Usage::

    python scripts/select_tests.py --worktree --run      # uncommitted + untracked vs HEAD: the gate
    python scripts/select_tests.py                       # origin/main..HEAD
    python scripts/select_tests.py --range HEAD~5..HEAD
    python scripts/select_tests.py --run                  # select, then run them
"""
from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent

#: Guards that pin cross-cutting facts — the ladder's shape, what the deployable reaches,
#: which harnesses track the shipped symbol rate. They are cheap and they are exactly the
#: ones that went red when rungs 8/9 landed, so any change to Python code runs them.
ALWAYS_ON_CODE_CHANGE = (
    "scripts/tests/test_reachability.py",
    "scripts/tests/test_shipped_symbol_rate.py",
    "radio/tests/test_station_v0_03_doc.py",
    "scripts/tests/test_ladder_profile_bandwidths_are_measured.py",
    "scripts/tests/test_ladder_profile_tracks_the_controller.py",
)


#: A change to one of these can break anything: select every test.
EVERYTHING = {"pyproject.toml", "requirements.txt", "requirements-dev.txt", "conftest.py"}
INTERLOCK_TEST = "scripts/tests/test_antenna_interlock.py"


def worktree_files() -> list[str]:
    """Uncommitted (staged + unstaged) and untracked changes against HEAD."""
    def git(*a):
        r = subprocess.run(["git", *a], capture_output=True, text=True, cwd=_REPO)
        if r.returncode != 0:
            raise SystemExit(f"git {' '.join(a)} failed: {r.stderr.strip()}")
        return r.stdout.splitlines()
    names = git("diff", "--name-only", "HEAD") + git("ls-files", "--others", "--exclude-standard")
    return sorted({n for n in names if n.strip() and not n.startswith("scratchpad/")})


@lru_cache(maxsize=None)
def tracked_py() -> tuple[str, ...]:
    out = subprocess.run(["git", "ls-files", "*.py"], capture_output=True, text=True, cwd=_REPO)
    others = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "*.py"],
                            capture_output=True, text=True, cwd=_REPO)
    return tuple(sorted({f for f in out.stdout.splitlines() + others.stdout.splitlines()
                         if f and not f.startswith("scratchpad/")}))


@lru_cache(maxsize=None)
def module_index() -> dict[str, str]:
    """dotted module name -> repo path (and, for ``scripts/``, the bare name a sys.path insert imports)."""
    idx: dict[str, str] = {}
    for rel in tracked_py():
        parts = list(Path(rel).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts:
            idx.setdefault(".".join(parts), rel)
            if rel.startswith("scripts/"):
                idx.setdefault(parts[-1], rel)
    return idx


@lru_cache(maxsize=None)
def by_basename() -> dict[str, tuple[str, ...]]:
    out: dict[str, list[str]] = {}
    for rel in tracked_py():
        out.setdefault(Path(rel).name, []).append(rel)
    return {k: tuple(v) for k, v in out.items()}


@lru_cache(maxsize=None)
def edges(rel: str) -> frozenset[str]:
    """Repo files ``rel`` depends on: imports, module names in strings, and .py paths it names."""
    try:
        tree = ast.parse((_REPO / rel).read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, OSError):
        return frozenset()
    idx, deps = module_index(), set()
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level:
            # A relative import (``from .awgn import tx_power``): resolved against this file's package. Skipped before
            # 2026-12-06, so a change reaching tests only through a package's relative imports selected none of them
            # (2m's label fix missed `test_excision_qam`, which imports `channel_sim.profiles`, which imports `.awgn`).
            pkg = list(Path(rel).with_suffix("").parts)
            pkg = pkg[:-1] if pkg[-1] != "__init__" else pkg[:-1]
            base = pkg[:len(pkg) - (node.level - 1)] if node.level - 1 <= len(pkg) else []
            mod = ".".join(base + (node.module.split(".") if node.module else []))
            if mod:
                names = [mod] + [f"{mod}.{a.name}" for a in node.names]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value.strip()
            if v.endswith(".py"):
                v = v.lstrip("./")
                deps.update(r for r in by_basename().get(v.rsplit("/", 1)[-1], ()) if r.endswith(v))
            elif "." in v and v in idx:
                names = [v]
        for n in names:
            bits = n.split(".")
            for i in range(1, len(bits) + 1):           # a.b.c also runs a/__init__ and a/b/__init__
                if ".".join(bits[:i]) in idx:
                    deps.add(idx[".".join(bits[:i])])
    deps.discard(rel)
    return frozenset(deps)


@lru_cache(maxsize=None)
def closure(rel: str) -> frozenset[str]:
    seen, todo = {rel}, [rel]
    while todo:
        for nxt in edges(todo.pop()):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return frozenset(seen)


def changed_files(rng: str) -> list[str]:
    out = subprocess.run(["git", "diff", "--name-only", rng],
                         capture_output=True, text=True, cwd=_REPO)
    if out.returncode != 0:
        raise SystemExit(f"git diff {rng} failed: {out.stderr.strip()}")
    return [f for f in out.stdout.splitlines() if f.strip()]


def all_test_files() -> list[Path]:
    """Test files GIT TRACKS. Walking the tree instead picks up `.venv`'s vendored
    suites -- matplotlib alone ships hundreds -- and the first draft duly selected 396
    test files for a 23-file diff."""
    out = subprocess.run(["git", "ls-files", "*test_*.py"],
                         capture_output=True, text=True, cwd=_REPO)
    if out.returncode != 0:
        raise SystemExit(f"git ls-files failed: {out.stderr.strip()}")
    return sorted(_REPO / f for f in out.stdout.splitlines()
                  if Path(f).name.startswith("test_"))


def is_test(path: str) -> bool:
    return Path(path).name.startswith("test_") and path.endswith(".py")


def tests_referencing(tokens: set[str], corpus: dict[Path, str]) -> set[str]:
    """Test files whose SOURCE mentions any of these tokens."""
    hits = set()
    for path, text in corpus.items():
        for tok in tokens:
            if tok and tok in text:
                hits.add(str(path.relative_to(_REPO)))
                break
    return hits


@lru_cache(maxsize=None)
def literal_strings(rel: str) -> frozenset[str]:
    """The string literals a test's CODE uses, docstrings excluded: a doc named in prose is not a doc the
    test reads, and selecting on prose ran the comments' blast radius, not the code's (2026-10-18)."""
    try:
        tree = ast.parse((_REPO / rel).read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, OSError):
        return frozenset()
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    return frozenset(n.value for n in ast.walk(tree)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs)


def select(files: list[str]) -> tuple[set[str], list[str], bool, list]:
    """(tests to run, changed files no test is attributed to, whether code changed, unused).

    * a changed test file runs itself;
    * a changed ``.py`` selects every test whose transitive import closure reaches it (imports,
      ``importorskip("a.b")`` strings, paths named in code), plus ``pkg/tests/test_*mod*.py`` by name;
    * a changed doc or data file selects the tests whose code names it in a string literal;
    * a dependency or test-config file selects everything.
    """
    tests = [str(p.relative_to(_REPO)) for p in all_test_files()]
    if any(Path(f).name in EVERYTHING for f in files):
        return set(tests), [], True, []
    changed_py = {f for f in files if f.endswith(".py")}
    selected: set[str] = set()
    unattributed: list[str] = []
    code_changed = False
    for f in files:
        if is_test(f):
            selected.add(f)
            code_changed = True
            continue
        p = Path(f)
        if f.endswith(".py"):
            code_changed = True
            hits = {t for t in tests if f in closure(t)}
            sib = _REPO / p.parent / "tests"
            if sib.is_dir():
                hits |= {str(t.relative_to(_REPO)) for t in sib.glob(f"test_*{p.stem}*.py")}
        else:
            hits = {t for t in tests if any(p.name in v or f in v for v in literal_strings(t))}
        if hits:
            selected |= hits
        elif f.endswith((".py", ".toml", ".cfg", ".yml", ".yaml", ".json")):
            unattributed.append(f)
    if any(f.startswith(("scripts/", "radio/")) and f.endswith(".py") for f in files):
        selected.add(INTERLOCK_TEST)
    if code_changed:
        for g in ALWAYS_ON_CODE_CHANGE:
            if (_REPO / g).exists():
                selected.add(g)
    if any(f.endswith(".md") for f in files):
        selected.add("scripts/tests/test_doc_structure.py")
    return selected, unattributed, code_changed, []


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--range", dest="rng", default="origin/main..HEAD")
    ap.add_argument("--worktree", action="store_true",
                    help="select for the uncommitted and untracked changes against HEAD (the gate)")
    ap.add_argument("--run", action="store_true", help="run the selected tests")
    ap.add_argument("--list", action="store_true",
                    help="print ONLY the selected test paths, one per line, for shell use. "
                         "The human-readable output interleaves advisory sections whose "
                         "lines are also indented paths, and piping that into pytest feeds "
                         "it non-test files -- which is exactly how this failed once.")
    ap.add_argument("--jobs", default="auto", help="pass -n JOBS to pytest (default auto; 0 = one process)")
    args = ap.parse_args(argv)

    files = worktree_files() if args.worktree else changed_files(args.rng)
    if args.worktree:
        args.rng = "the working tree"
    if not files:
        if not args.list:
            print(f"no files changed in {args.rng}")
        return 0
    selected, unattributed, code_changed, too_broad = select(files)
    # A test the change deleted or renamed away is in the diff but not on disk; handing its path to pytest
    # collects nothing and fails the gate (exit 5) without running a test.
    selected = {t for t in selected if (_REPO / t).exists()}

    if args.list:
        for t in sorted(selected):
            print(t)
        return 0

    print(f"{len(files)} file(s) changed in {args.rng}; "
          f"{'code touched' if code_changed else 'docs/data only'}")
    if too_broad:
        print("\nmatched too much to be attribution, narrowed to name-matching tests "
              "(CI is the backstop for these):")
        for f, n in too_broad:
            print(f"    {f}  ({n} hits)")
    if unattributed:
        print("\nNOT attributable to any test — the full suite is still the honest answer "
              "if these matter:")
        for f in unattributed:
            print(f"    {f}")
    if not selected:
        print("\nno tests selected.")
        return 0

    print(f"\n{len(selected)} test file(s) selected:")
    for t in sorted(selected):
        print(f"    {t}")

    if not args.run:
        print("\n  python -m pytest " + " ".join(sorted(selected)))
        return 0

    cmd = [sys.executable, "-m", "pytest", "-p", "no:randomly", *sorted(selected)]
    if args.jobs and args.jobs != "0":
        cmd += ["-n", args.jobs]
    print("\nrunning...\n")
    return subprocess.run(cmd, cwd=_REPO).returncode


if __name__ == "__main__":
    raise SystemExit(main())
