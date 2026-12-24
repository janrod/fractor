"""No A/B switch is read by shipped code (`docs/reference/prd_station_ops_2026-11-25.md` §7, falsifier 1).

Every `FRACTOR_*` environment read outside tests is an identity key the config file documents, a location override
(`FRACTOR_CONFIG`, `FRACTOR_ENV`, `FRACTOR_DATA_DIR`: where the configuration and the data live, not how the station behaves), or an
instrument named here with its reason. An A/B arm is an operator-invisible second settings surface: the owner's
2026-11-25 call was good defaults and settings that make sense, documented in one file.
"""
from __future__ import annotations

import ast
from pathlib import Path

import radio.station_config as sc

REPO = Path(__file__).resolve().parents[2]
SHIPPED = ("arq", "modem", "fec", "radio", "channel_sim", "scripts/stations")

#: Instruments, not settings: each reason says why it is not a setting yet.
INSTRUMENTS = {
    "FRACTOR_WIRE_STRICT": "a developer check: a wire-constant table miss raises instead of regenerating (fec/wire_rng)",
    "FRACTOR_DUMP_ALL_RX": "a diagnostics dump of every receive window for the differential harness; becomes a "
                           "[diagnostics] setting with the remaining station options",
    "FRACTOR_RAMP_LBT_DUMP": "a diagnostics dump of the calibration ramp's listen windows; as above",
    "FRACTOR_FINAL_DECODE_BUDGET": "B4, built off; the real-time budget (prd_realtime_budget_2026-11-25.md) replaces it",
}


def _is_environ(node) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "environ") or (isinstance(node, ast.Name)
                                                                          and node.id == "environ")


def _fractor(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("FRACTOR_"):
        return node.value
    return None


def _env_reads(tree) -> set[str]:
    """`FRACTOR_*` names read from the environment: ``environ.get(...)`` / ``environ.setdefault`` / ``getenv(...)`` /
    ``environ[...]`` / ``... in environ``, and module constants naming one (``DUMP_ALL_RX_ENV = "FRACTOR_..."``, read
    through the constant)."""
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and n.args:
            f = n.func
            if (isinstance(f, ast.Attribute) and f.attr in ("get", "setdefault", "pop") and _is_environ(f.value)) or \
                    (isinstance(f, ast.Attribute) and f.attr == "getenv") or (isinstance(f, ast.Name) and f.id == "getenv"):
                if _fractor(n.args[0]):
                    out.add(_fractor(n.args[0]))
        elif isinstance(n, ast.Subscript) and _is_environ(n.value) and _fractor(n.slice):
            out.add(_fractor(n.slice))
        elif isinstance(n, ast.Compare) and _fractor(n.left) and any(_is_environ(c) for c in n.comparators):
            out.add(_fractor(n.left))
        elif isinstance(n, ast.Assign) and _fractor(n.value) and any(
                isinstance(t, ast.Name) and t.id.endswith("_ENV") for t in n.targets):
            out.add(_fractor(n.value))
    return out


def test_shipped_code_reads_no_ab_switch():
    allowed = {e.env for e in sc.SCHEMA if e.env} | {"FRACTOR_CONFIG", "FRACTOR_ENV", "FRACTOR_DATA_DIR"} | set(INSTRUMENTS)
    found = {}
    for top in SHIPPED:
        for p in sorted((REPO / top).rglob("*.py")):
            rel = p.relative_to(REPO).as_posix()
            if "/tests/" in rel:
                continue
            for name in _env_reads(ast.parse(p.read_text())):
                if name not in allowed:
                    found.setdefault(name, []).append(rel)
    assert not found, f"FRACTOR_* names in shipped code that are neither settings nor named instruments: {found}"


def test_every_named_instrument_is_still_read():
    """A stale allowlist entry would let a switch of that name come back unnoticed."""
    seen = set()
    for top in SHIPPED:
        for p in (REPO / top).rglob("*.py"):
            if "/tests/" not in p.as_posix():
                seen |= _env_reads(ast.parse(p.read_text()))
    assert set(INSTRUMENTS) <= seen, set(INSTRUMENTS) - seen
