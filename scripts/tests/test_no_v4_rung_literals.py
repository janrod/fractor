"""No pre-v5 rung number is left where code names a rung.

The v5 renumber (W-v5 B2, 2026-10-21) moved the ladder from 0-27 to 0-15. Its check ("no rung literal
above 15") looked at a few call shapes, and the release dry run of 2026-10-23 found v4 numbers it could
not see: dict keys, (rung, SNR) grids and ``rung == 16`` comparisons, in acceptance section G and 14
research harnesses, one of which wrote historical floors onto the wrong v5 rungs. This scans every
non-test module for an integer 16-27 in a rung position: a dict key, a ``rung``-named comparison or
keyword, the first argument of a rung constructor, or the first of each (int, float) pair in a
grid of them. A table whose 16-27 are not rungs is listed in
:data:`NOT_RUNGS` with its reason. Pre-v5 data keeps v4 numbers on purpose, but in data files and
through ``arq.rate_control.V4_RATE_IDX``, never as literals here.
"""
from __future__ import annotations

import ast
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_SKIP = {".venv", ".claude", "scratchpad", "results", "node_modules", "tests", ".git"}
#: The app build's output (git-ignored): a frozen copy of the source, not a second home for it.
_BUILD_OUTPUT = {("packaging", "dist"), ("packaging", "build")}
_RUNG_CALLS = {"RungLink", "_crawl_deliver", "_coherent_deliver", "_link"}

#: (module, top-level name) -> why its 16-27 are not rung numbers.
NOT_RUNGS = {
    ("modem/carrier_channel.py", "_SPREAD_NOISE_RATIO"): "keys are fade counts per window",
    ("scripts/run_midladder_rungs.py", "SNR_GRIDS"): "keys are DS spreading factors (powers of two)",
    ("scripts/run_differential_rungs.py", "leg_x"): "arms are (DS spreading factor, SNR) pairs",
}


def _top_name(stmt: ast.stmt) -> str | None:
    if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name):
        return stmt.targets[0].id
    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        return stmt.target.id
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return stmt.name
    return None


def _float_const(n: ast.AST) -> bool:
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
        n = n.operand
    return isinstance(n, ast.Constant) and type(n.value) is float


def _rung_snr_pair(n: ast.AST) -> bool:
    """``(rung, snr_db)``: an int then a float. (M, R) or (spread, k) pairs are int, int."""
    return (isinstance(n, ast.Tuple) and len(n.elts) == 2 and isinstance(n.elts[0], ast.Constant)
            and type(n.elts[0].value) is int and _float_const(n.elts[1]))


def v4_rung_literals(source: str) -> list[tuple[str | None, int, int]]:
    """``(enclosing top-level name, line, value)`` for each 16-27 integer in a rung position."""
    found = []
    for stmt in ast.parse(source).body:
        for n in ast.walk(stmt):
            cands = []
            if isinstance(n, ast.Dict):
                cands += [k for k in n.keys if k is not None]
            if isinstance(n, ast.Compare) and isinstance(n.left, ast.Name) and "rung" in n.left.id.lower():
                cands += n.comparators
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in _RUNG_CALLS:
                cands += n.args[:1]
            if isinstance(n, (ast.Tuple, ast.List)) and len(n.elts) >= 2 and all(_rung_snr_pair(e) for e in n.elts):
                cands += [e.elts[0] for e in n.elts]
            if isinstance(n, ast.keyword) and n.arg and "rung" in n.arg.lower():
                v = n.value
                cands += v.elts if isinstance(v, (ast.List, ast.Tuple)) else [v]
            for c in cands:
                if isinstance(c, ast.Constant) and type(c.value) is int and 16 <= c.value <= 27:
                    found.append((_top_name(stmt), c.lineno, c.value))
    return found


def test_no_module_names_a_rung_by_its_v4_number():
    bad = []
    for p in sorted(_REPO.rglob("*.py")):
        rel = p.relative_to(_REPO)
        if _SKIP.intersection(rel.parts) or rel.parts[:2] in _BUILD_OUTPUT:
            continue
        src = p.read_text(errors="ignore")
        if "rung" not in src.lower():
            continue
        for name, line, value in v4_rung_literals(src):
            if (rel.as_posix(), name) not in NOT_RUNGS:
                bad.append(f"{rel}:{line} ({name}): {value}")
    assert not bad, ("v4 rung numbers (map them by docs/reference/v5_rung_map.md, or list the table in "
                     f"NOT_RUNGS with its reason): {bad}")


def test_every_exception_still_exists():
    """A stale exception would excuse whatever lands under its name next."""
    for (module, name), why in NOT_RUNGS.items():
        hits = v4_rung_literals((_REPO / module).read_text())
        assert any(n == name for n, _, _ in hits), (module, name, why)


def test_the_scan_sees_each_shape_the_dry_run_found():
    """Negative control: the shapes that slipped past B2's check (a dict key, a (rung, SNR) grid,
    a comparison, a rung call and a rung keyword)."""
    src = ("FLOOR_DB = {8: 0.0, 16: -11.0}\n"
           "GRID = ((18, 8.0), (6, -17.0))\n"
           "def f(rung):\n    return rung == 19 or _crawl_deliver(17, 'x')\n"
           "AB = dict(rungs=[20, 21])\n")
    values = sorted(v for _, _, v in v4_rung_literals(src))
    assert values == [16, 17, 18, 19, 20, 21], values
