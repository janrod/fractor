"""Does the deployable reach what we built? — the assertions over the register.

The machinery, the registry and the full rationale live in
:mod:`scripts.tests.reachability`; this file holds only assertions, so a harness can print
the register without importing a test module.

**A green `required` row means "called", never "works.**" The standing counterexample is in
this repo and in the register: `chase_combining` is `required` and green, because
`arq/link.py:179,880` construct and feed the combiner on the deployed waveform — and
`results/chase_transfer.json` records Chase delivering **0 of 30 at SNR@4k −5 dB**. Nothing
here licenses a performance claim. Reachability is necessary, not sufficient (CLAUDE.md,
"Design discipline").

The four statuses and what each one asserts:

* ``required`` — the closure reaches it. A plain regression guard.
* ``opt_in`` — the closure reaches it AND the station exposes the documented flag. Asserts
  nothing about the default; `--t2` is off and that is the point.
* ``parked`` — dead, deliberately, AND the defining module carries a `PARKED:` banner, so the
  decision lives where the code is and the capability cannot quietly come back.
* ``known_dead`` — dead, under `xfail(strict=True)`. It flips the suite red the moment
  someone wires the capability without updating the register, which is the failure mode
  `arq/tests/test_turn_fuzz.py:117-121` records happening before.
"""

from __future__ import annotations

import ast
import re

import pytest

from scripts.tests.reachability import (
    CLOSURE_SIZE, PARK_BANNER, REGISTRY, R8_RETIRED, R8_ROWS, REPO_ROOT, STATION,
    Capability, banner_missing_in, by_status, closure, closure_trees,
    flags_named_in, is_reached, reached_in, station_flags, symbol_home)


def _ids(caps: tuple[Capability, ...]) -> list[str]:
    return [c.name for c in caps]


# --------------------------------------------------------------------------- #
# The walk itself — the register's one catastrophic failure mode
# --------------------------------------------------------------------------- #
def test_the_walk_reaches_the_modules_it_should():
    """A walker that stops resolving imports turns every row green.

    So the closure is pinned exactly, not loosely: a floor of ">= 40" would not catch a drop
    from 43 to 41, and 41 modules of silence would report ten orphans as fixed. Three modules
    are named individually because they carry most of the registered symbols. When this
    number moves, move it deliberately and say in the commit which module joined or left.
    """
    mods = closure()
    assert len(mods) == CLOSURE_SIZE, (
        f"the deployable's import closure is {len(mods)} modules, pinned at {CLOSURE_SIZE}. "
        f"If an import genuinely moved, update CLOSURE_SIZE deliberately and name the module "
        f"in the commit. Current closure: {sorted(mods)}")
    for rel in ("arq/turn.py", "arq/link.py", "modem/split_baud.py"):
        assert rel in mods, f"{rel} is not in the deployable's import closure"


def test_the_walk_excludes_test_modules():
    """A test calling a capability is not the deployable reaching it — that is the whole
    confusion the register exists to end (every orphan R8 found had passing unit tests)."""
    assert not [m for m in closure() if "/tests/" in m or m.startswith("test_")]


def test_the_registry_covers_every_r8_row():
    """The thirteen rows of the 2026-09-05 review, none quietly dropped.

    A row may be *split* — v4 negotiation is four capabilities here, one of them a *writer*
    the review did not have — but it may not vanish. The one exit is ``R8_RETIRED``: a row whose
    capability was deleted names no entry and must carry its reason there.
    """
    names = {c.name for c in REGISTRY}
    assert set(R8_RETIRED) <= set(R8_ROWS)
    for row, why in R8_RETIRED.items():
        assert R8_ROWS[row] == () and len(why) > 40, f"R8 {row}: a retirement names nothing live and says why"
    for row, covered in R8_ROWS.items():
        if row in R8_RETIRED:
            continue
        assert covered, f"R8 {row} names no registry entry"
        missing = [n for n in covered if n not in names]
        assert not missing, f"R8 {row} lost {missing} from the register"


@pytest.mark.parametrize("cap", REGISTRY, ids=_ids(REGISTRY))
def test_every_registered_symbol_exists(cap):
    """A misspelled symbol reads DEAD forever, and DEAD is what most rows expect.

    That is the register's *quiet* failure mode, as opposed to a broken walk's loud one, and
    it happened here: the prototype registered `modem.fsk_floor.FSKFloorConfig.n_hops`, a
    class that does not exist (`NoncoherentFSK` carries the field; `FloorLinkConfig` is the
    ladder-facing one). The row would have stayed comfortably green through any future
    wiring, which is precisely the pattern the register exists to stop.
    """
    home = symbol_home(cap)
    assert home is not None, f"{cap.name}: {cap.symbol} names no module in this repo"
    src = (REPO_ROOT / home).read_text(encoding="utf-8")
    if cap.owner:
        assert f"class {cap.owner}" in src, (
            f"{cap.name}: {home} defines no `class {cap.owner}` — check the symbol")
    assert re.search(rf"\b{re.escape(cap.leaf)}\b", src), (
        f"{cap.name}: `{cap.leaf}` does not appear in {home}")


def test_every_registry_row_has_a_reason():
    """A row with no `why` is a claim with no provenance, and the next reader deletes it."""
    for cap in REGISTRY:
        assert len(cap.why) > 40, f"{cap.name}: `why` must name the review row or the park reason"


# --------------------------------------------------------------------------- #
# required / opt_in / parked / known_dead
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("cap", by_status("required"), ids=_ids(by_status("required")))
def test_every_required_capability_is_reached_from_the_deployable(cap):
    """`required` means the station can get there. It does NOT mean the capability works.

    `chase_combining` passes this test at every SNR, including the −5 dB at which
    `results/chase_transfer.json` records 0/30 delivered. Read a green row as "called".
    """
    where = reached_in(cap)
    assert where, (
        f"{cap.name} ({cap.symbol}) is registered `required` and NOTHING in the station's "
        f"import closure reaches it — either wire it, or change the row's status and say why. "
        f"{cap.why}")


@pytest.mark.parametrize("cap", by_status("opt_in"), ids=_ids(by_status("opt_in")))
def test_opt_in_capabilities_are_reachable_and_have_a_station_flag(cap):
    """Reachable behind a documented default-off switch — the fourth status.

    `required` / `parked` / `known_dead` cannot describe this shape, and mislabelling it
    either way is how the in-repo precedent (`--t2`) would have been read as an orphan. The
    row asserts two things and deliberately not a third: the symbol is reached, and the
    station names the flag. Whether the operator throws it is a runtime fact.
    """
    assert is_reached(cap), f"{cap.name} is `opt_in` but nothing in the closure reaches it"
    flags = flags_named_in(cap)
    assert flags, f"{cap.name}: an `opt_in` row must name its station flag in `why`"
    have = station_flags()
    for flag in flags:
        assert flag in have, (
            f"{cap.name} claims `{flag}` but {STATION} defines no such option "
            f"(defined: {sorted(have)})")


# Every parked row's banner is in place; this map is the hook for the next capability whose
# banner home belongs to another lane (strict xfail that goes red the moment the banner lands).
_BANNER_PENDING_ON_ANOTHER_LANE: dict[str, str] = {}


def _park_params():
    for cap in by_status("parked"):
        reason = _BANNER_PENDING_ON_ANOTHER_LANE.get(cap.name)
        marks = (pytest.mark.xfail(strict=True, reason=reason),) if reason else ()
        yield pytest.param(cap, marks=marks, id=cap.name)


@pytest.mark.parametrize("cap", list(_park_params()))
def test_parked_capabilities_carry_a_banner(cap):
    """A park is a decision, so it must be written where the code is, not only in a row here.

    The banner is the literal `PARKED:` in the defining module — its module docstring for a
    parked module, or the class docstring beside a parked field
    (`OperatingPoint.hardware_class` is one inert field of a live dataclass). One banner
    settles one park: `streaming_receive` is a single capability across `arq/streaming_rx.py`
    and its capture backend `radio/streaming.py`, so either file may carry it.
    """
    missing = banner_missing_in(cap)
    assert not missing, (
        f"{cap.name} is parked and none of {list(missing)} carries a `{PARK_BANNER}` banner. "
        f"Park reason: {cap.why}")


def test_parked_capabilities_are_actually_dead():
    """A park that is silently reachable is not a park — it is an undocumented feature."""
    live = {c.name: reached_in(c) for c in by_status("parked") if is_reached(c)}
    assert not live, (
        f"parked capabilities are being reached: {live}. Promote the row to `required` (or "
        f"`opt_in`) and say what changed — do not leave a live capability marked parked.")


@pytest.mark.parametrize("cap", by_status("known_dead"), ids=_ids(by_status("known_dead")))
@pytest.mark.xfail(strict=True, reason="registered known_dead — see the row's `why`")
def test_known_dead_capabilities_are_still_dead(cap):
    """The tripwire. These xfail today, and the suite goes RED the moment one is wired.

    That is the point: a capability arriving without its register row updated is exactly how
    six of them shipped unreachable, and how one fix landed while its xfail marker stayed on
    (`arq/tests/test_turn_fuzz.py:119-122`). When one of these turns green, do not delete the
    test — change the row's `status` and its `why`.
    """
    assert is_reached(cap), (
        f"{cap.name} is still unreachable from {STATION}. {cap.why}")


# --------------------------------------------------------------------------- #
# What this instrument cannot do — pinned, not hoped
# --------------------------------------------------------------------------- #
def test_a_static_walk_cannot_falsify_a_dead_branch():
    """The register's stated limitation, asserted so nobody over-reads a green row.

    The falsifier proposed for this work was: revert `arq/link.py:723-727` to the pre-0.7
    gate and `robust_establishment` must go red. **It does not, and cannot** — todo 0.7
    changed a *condition* (`(expect_control or idle) and self._route_control_robust()` →
    `(expect_control and self._route_control_robust()) or (idle and
    self._robust_control_available)`), and every symbol involved still appears in the source
    either way. That is R8 row 6's exact shape: referenced, called, and unsatisfiable for a
    cold responder. Catching it needs the dynamic pass (P3), and until that exists a green
    row means the name is reachable, not that the branch can be taken.

    Measured 2026-09-06 on a scratch copy of the tree: with the pre-0.7 condition restored,
    `robust_establishment` still reports LIVE at `station_v0_03.py:232,254,1026`.
    """
    gate = (REPO_ROOT / "arq/link.py").read_text(encoding="utf-8")
    assert "or (idle and self._robust_control_available)" in gate, (
        "todo 0.7's availability gate has moved; re-run the falsifier and restate this test")
    cap = next(c for c in REGISTRY if c.name == "robust_establishment")
    # The station's reads are what the probe sees, and none of them is inside the gate.
    assert set(reached_in(cap)) == {STATION}


def test_the_probes_do_not_count_a_membership_test_as_a_construction():
    """Lesson 3, pinned: `arq/turn.py`'s receive branch tests ``FrameType.BREAK in types``, and code that
    *reads* a codepoint is not a station *emitting* one. Without this the parked `break_frame` row would read
    green. (Pinned on NAK's anchor-pin table until 2026-12-07, when that row's code was deleted, T2.)"""
    brk = next(c for c in REGISTRY if c.name == "break_frame")
    turn = closure_trees()["arq/turn.py"]
    assert any(isinstance(n, ast.Attribute) and n.attr == "BREAK" for n in ast.walk(turn))
    assert "arq/turn.py" not in reached_in(brk)


def test_a_short_method_leaf_needs_its_owning_class():
    """Lesson 1, pinned: `ChaseCombiner.add` matched `fec/bp_decoder.py:92` and
    `modem/turbo_link.py:428` in the prototype — a false LIVE from a leaf collision, which is
    the failure that would make the whole register worthless."""
    collide = Capability("probe", "fec.harq.ChaseCombiner.add", "call",
                         defined_in=("fec/harq.py", "arq/link.py"), why="x" * 41)
    assert not is_reached(collide), (
        "a bare method leaf is matching modules that do not name its class")
