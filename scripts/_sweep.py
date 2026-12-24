"""Shared sweep plumbing: non-vacuity assertions, exit codes, artefact envelope.

Engineering review 2026-09-05 R5. A sweep whose independent variable never
reaches the device under test still passes its gate, because every gate here is
a *ratio* and a ratio of two identical arms is 1.00. ``run_burst_sizing.py``
swept ``max_burst_frames`` over a **1-frame** payload for a month in exactly
that state: the knob could not move anything, the adaptive/fixed ratio was
1.000 at every row, and the gate read "pass". The measurement discipline in
CLAUDE.md ("sweep, don't sample") assumes the sweep is wired; this module is
the assertion that it is.

Why a shared module rather than a rule: the same three lines belong in seven
harnesses, and per-script copies drift. The review's own diagnosis of the
recurrence class is "rules that are prose rather than tests"
(``engineering_review_2026-09-05.md``).

Exit codes — the distinction is the point
-----------------------------------------
``0`` the gate passed · ``1`` the gate's stated criterion failed · ``2`` the
sweep measured nothing. A CI line that treats "measured a failure" and
"measured nothing" identically is how R5 survived for a month. Callers that
only test ``!= 0`` are unaffected.

Usage::

    from scripts._sweep import (EXIT_OK, EXIT_VACUOUS, VacuousSweep,
                                assert_varies, write_result)

    try:
        assert_varies("max_burst_frames", [r["goodput_bps"] for r in rows])
    except VacuousSweep as exc:
        print(f"VACUOUS: {exc}")
        return EXIT_VACUOUS
    write_result(args.out, record, evidence="sim")
    return EXIT_OK
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

__all__ = [
    "VacuousSweep",
    "EXIT_OK",
    "EXIT_GATE_FAIL",
    "EXIT_VACUOUS",
    "EVIDENCE_CLASSES",
    "assert_varies",
    "write_result",
    "rule_of_three",
]


class VacuousSweep(RuntimeError):
    """The swept axis produced indistinguishable results — nothing was measured.

    Raised by :func:`assert_varies`. The message is the operator-facing sentence
    minus its ``VACUOUS: `` prefix, so a caller prints ``f"VACUOUS: {exc}"``.
    """


EXIT_OK, EXIT_GATE_FAIL, EXIT_VACUOUS = 0, 1, 2

#: The evidence classes ``docs/RESULTS.md`` defines. ``model-sim`` is the class
#: for a statistical surrogate whose decode probability comes from the ladder's
#: own floor constants rather than from the PHY.
EVIDENCE_CLASSES = (
    "sim",
    "model-sim",
    "passband-sim",
    "sound-card",
    "RF-bench",
    "real-HF",
)


def assert_varies(
    axis: str, values: Sequence[float], *, rel_tol: float = 1e-9
) -> None:
    """Raise :class:`VacuousSweep` when ``axis`` produced identical results.

    Parameters
    ----------
    axis:
        The name of the independent variable, as the operator asked for it
        (``"max_burst_frames"``, ``"snr4k_db"``). It goes in the message.
    values:
        The dependent quantity, one entry per point of the sweep — the column
        the gate reads, not the axis itself.
    rel_tol:
        Relative tolerance. The comparison is a *relative* one rather than
        ``len(set(values)) > 1`` because a float column can differ in the last
        bit and still be vacuous — the todo's set-based form passes on a sweep
        whose arms agree to 15 significant figures.

    Non-finite entries (a NaN row, an infinite margin) count as variation when
    they sit beside a finite one: a sweep that produced a number at one point
    and nothing at another did reach the DUT.
    """
    vals = [float(v) for v in values]
    if len(vals) < 2:
        raise VacuousSweep(
            f"{axis} produced identical results across {vals} — "
            f"the knob is not reaching the DUT (a {len(vals)}-point sweep "
            f"cannot show variation)"
        )

    finite = [v for v in vals if math.isfinite(v)]
    if finite and len(finite) != len(vals):
        return  # a finite point beside a non-finite one is variation
    if not finite:
        # All non-finite: identical (all +inf, all NaN) is vacuous; mixed is not.
        kinds = {("nan" if math.isnan(v) else repr(v)) for v in vals}
        if len(kinds) > 1:
            return
        raise VacuousSweep(
            f"{axis} produced identical results across {vals} — "
            f"the knob is not reaching the DUT"
        )

    lo, hi = min(finite), max(finite)
    scale = max(abs(lo), abs(hi))
    if (hi - lo) <= rel_tol * scale:
        raise VacuousSweep(
            f"{axis} produced identical results across {vals} — "
            f"the knob is not reaching the DUT "
            f"(spread {hi - lo:.3g} within rel_tol {rel_tol:g} of {scale:.3g})"
        )


def rule_of_three(n: int) -> float:
    """Upper 95% bound on a rate whose numerator is 0 (or whose k equals n).

    ``3/n``: with ``n`` independent trials and no observed failures, the true
    failure rate is below ``3/n`` with ~95% confidence. Printed beside every
    ``k == n`` row so an ``8/8`` never reads as a floor — at n = 8 the bound is
    **0.375**, which is not a small number.

    Wilson's interval is the right tool once ``k < n``
    (``arq.par_bench.wilson``); this is the degenerate end it does not cover.
    """
    if n <= 0:
        raise ValueError("n must be positive")
    return 3.0 / float(n)


def assert_any_varies(
    axis: str, families: dict[str, Sequence[float]], *, rel_tol: float = 1e-9
) -> list[str]:
    """Table-wise non-vacuity: raise only when EVERY family is flat along ``axis``.

    The per-row form (:func:`assert_varies` on each channel / rung / repetition
    factor) mis-reads a legitimate result as a wiring fault: a floor sweep whose
    AWGN row is error-free at every swept SNR has not failed to reach the DUT --
    it has measured that the floor lies below the swept range, while the flutter
    row beside it varies (P1 runbook, ``run_floor_mode_validation`` at its default
    4 blocks/pt: AWGN 0/0/0/0, flutter 0/0/0/0.097 -> falsely VACUOUS). The knob
    demonstrably reaches the DUT when *any* family responds to it; a family that
    does not is reported back to the caller so it can say "floor not reached in
    range" -- a different message, and a different remedy (extend the sweep).

    Returns the names of the flat families (empty when all vary).
    """
    flat: list[str] = []
    for name, values in families.items():
        try:
            assert_varies(f"{axis} ({name})", values, rel_tol=rel_tol)
        except VacuousSweep:
            flat.append(name)
    if families and len(flat) == len(families):
        raise VacuousSweep(
            f"{axis}: every family ({', '.join(flat)}) produced identical results -- "
            f"the knob is not reaching the DUT")
    return flat


def write_result(path: str | Path, record: dict, *, evidence: str) -> None:
    """Write a sweep artefact with the standard envelope.

    ``evidence`` is required and validated against :data:`EVIDENCE_CLASSES`:
    CLAUDE.md's documentation convention is that *every* claim carries its
    evidence class, and an artefact that omits it lets a simulation result be
    read later as an on-air one. The class is stamped at the top level **and**
    on every entry of ``record["rows"]`` that does not already carry one, so a
    row lifted out of the file keeps its provenance.

    ``argv`` (the exact invocation) is recorded because a sweep's numbers are
    meaningless without their operating point, and the flags are half of it.

    The envelope is modelled on ``results/chase_transfer.json`` (top-level
    provenance, then ``rows``) — not on ``results/station_sim.json``, whose
    operating point is spread across bare top-level scalars.
    """
    if evidence not in EVIDENCE_CLASSES:
        raise ValueError(
            f"unknown evidence class {evidence!r}; "
            f"docs/RESULTS.md defines {list(EVIDENCE_CLASSES)}"
        )

    out: dict[str, Any] = dict(record)
    out["evidence"] = evidence
    out.setdefault("script", sys.argv[0])
    out.setdefault("argv", list(sys.argv[1:]))

    rows = out.get("rows")
    if isinstance(rows, list):
        out["rows"] = [
            ({**r, "evidence": r.get("evidence", evidence)} if isinstance(r, dict) else r)
            for r in rows
        ]

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=2, default=_jsonable) + "\n")


def _jsonable(o: Any) -> Any:
    """Fallback encoder: NumPy scalars/arrays are common in these records."""
    if hasattr(o, "tolist"):
        return o.tolist()
    if isinstance(o, Iterable):
        return list(o)
    return str(o)
