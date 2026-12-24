"""`TurboLinkConfig.symbol_rate` is 2400 and the waveform is 2000. That is safe — because
nothing live builds a `TurboLink`. This pins the "because".

WS-P **P5** carries this as an open housekeeping item: `TurboLinkConfig.symbol_rate` defaults
to **2400.0** while `PassbandModem.symbol_rate` defaults to `SHIPPED_SYMBOL_RATE` = **2000.0**
since the 2026-09-21 narrowing. Every Doppler-dependent estimator inside `TurboLink` converts
Hz to symbols through that field, so a 2400-configured link driving a 2000-baud modem has all
of them 20% out.

It is not a live defect: `TurboLink` is the **retired v0.01/v0.02** waveform. Station v0.03
goes through `RungLink` -> `QAMTurboLink`, and `QAMTurboConfig` has no `symbol_rate` field at
all — the coherent rungs take theirs from `PassbandModem`.

**Changing the default would be the wrong fix.** Its own comment says it "preserves every
published result byte for byte", and the published TurboLink corpus was measured at 2400.

So the safety is entirely the claim "nothing live constructs one", and that claim is what
rots. These tests make it fail loudly if someone wires `TurboLink` back into a live path
while its default still disagrees with the shipped waveform.

The remaining trap, deliberately not fixed here: the historical reproduction scripts under
`docs/bench_results/` pair `TurboLink(... 2400 default ...)` with a bare `PassbandModem()`,
which now means 2000. Re-running one to reproduce a past result gets the mismatch silently.
They are records of runs that happened, not live code, so they are left as they are — but
that is a reason to re-read this file before trusting a re-run, not a reason to assume it.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from modem.passband import SHIPPED_SYMBOL_RATE
from modem.turbo_link import TurboLinkConfig

REPO = Path(__file__).resolve().parents[2]

#: Trees whose code runs in a deployed session. `scripts/stations/archive/` is excluded by
#: name: those are the retired generations TurboLink belongs to.
LIVE_TREES = ("arq", "modem", "radio", "fec", "channel_sim")


def _constructs_turbo_link(path: Path) -> bool:
    """Does this file call `TurboLink(...)` — not `QAMTurboLink`, not a class definition?"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "TurboLink":
                return True
    return False


def test_the_default_still_disagrees_with_the_shipped_waveform():
    """If these ever match, this whole file is obsolete and should be deleted."""
    assert TurboLinkConfig().symbol_rate != SHIPPED_SYMBOL_RATE, (
        "TurboLinkConfig.symbol_rate now equals SHIPPED_SYMBOL_RATE — the hazard this file "
        "guards is gone, so delete it and close WS-P P5's symbol-rate item"
    )
    assert TurboLinkConfig().symbol_rate == 2400.0
    assert SHIPPED_SYMBOL_RATE == 2000.0


def test_no_live_module_constructs_a_turbo_link():
    """The safety of the mismatch rests entirely on this, so assert it rather than assume it."""
    offenders = []
    for tree in LIVE_TREES:
        for path in (REPO / tree).rglob("*.py"):
            if "tests" in path.parts or "archive" in path.parts:
                continue
            if _constructs_turbo_link(path):
                offenders.append(path.relative_to(REPO).as_posix())
    assert not offenders, (
        f"{offenders} construct a TurboLink, whose config defaults to "
        f"{TurboLinkConfig().symbol_rate} Bd against a shipped {SHIPPED_SYMBOL_RATE} Bd "
        f"waveform. Every Doppler-dependent estimator inside it converts Hz to symbols "
        f"through that field, so they are 20% out. Pass symbol_rate=SHIPPED_SYMBOL_RATE "
        f"explicitly, or use RungLink."
    )


def test_the_shipped_coherent_config_carries_no_symbol_rate_to_disagree():
    """`QAMTurboConfig` deliberately has no such field; the rate comes from PassbandModem."""
    import dataclasses

    from modem.turbo_qam import QAMTurboConfig

    fields = {f.name for f in dataclasses.fields(QAMTurboConfig)}
    assert "symbol_rate" not in fields, (
        "QAMTurboConfig gained a symbol_rate — it must agree with PassbandModem's, and this "
        "test should become that assertion rather than this one"
    )
