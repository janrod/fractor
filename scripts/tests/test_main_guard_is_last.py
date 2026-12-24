"""Nothing a script needs is defined after its ``if __name__ == "__main__":`` guard.

A definition placed after the guard exists when a test imports the module, and never when the file
runs as a command: the guard calls ``main()`` first. The v5 renumber (B2, 2026-10-21) appended a
``_v4`` helper below the guard in 16 scripts; the suite stayed green while
``scripts/run_acceptance.py`` died with ``NameError`` in section G (found 2026-10-23, T-rq), and a
``_load_manifest`` helper in 7 corpus scripts. Test modules are skipped: pytest imports them.
"""
from __future__ import annotations

import ast
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_SKIP = {".venv", "node_modules", "scratchpad", "results", ".git", ".claude", "tests"}


def _is_main_guard(node: ast.stmt) -> bool:
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__")


def _sources():
    for p in sorted(_REPO.rglob("*.py")):
        if not _SKIP.intersection(p.relative_to(_REPO).parts):
            yield p


def test_no_top_level_definition_follows_a_main_guard():
    bad = []
    for p in _sources():
        body = ast.parse(p.read_bytes(), str(p)).body
        guards = [i for i, n in enumerate(body) if _is_main_guard(n)]
        if not guards:
            continue
        for n in body[guards[0] + 1:]:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Assign,
                              ast.AnnAssign, ast.Import, ast.ImportFrom)):
                bad.append(f"{p.relative_to(_REPO)}:{n.lineno}")
    assert not bad, f"defined after the main guard, so missing when run as a command: {bad}"


def test_the_probe_sees_a_definition_after_the_guard():
    """Negative control: the shape B2 produced is caught."""
    body = ast.parse('def main(): pass\nif __name__ == "__main__":\n    main()\ndef _v4(r): return r\n').body
    guard = next(i for i, n in enumerate(body) if _is_main_guard(n))
    assert any(isinstance(n, ast.FunctionDef) for n in body[guard + 1:])
