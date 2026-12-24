"""The one wiring (owner GO 2026-11-25, `docs/reference/prd_harnesses_2026-11-25.md` §6): the station and the harnesses
build the protocol stack through `arq.stack.build_stack`, and nothing else assembles it.

Falsifier 2 (the station is unchanged): the station's `build`, through its real parser, for its defaults and every
argument varied one at a time, produces exactly what the pre-change `build` produced, pinned by value in
`scripts/tests/data/station_build_golden_2026-11-25.json` (captured from 0443dc8 before the change). Falsifier 3 (no
silent difference): the harness's settings differ from the station's only where `arq.stack.HARNESS_DIFFERENCES` says why.
"""
from __future__ import annotations

import dataclasses
import json
import time
from pathlib import Path

import pytest

import arq.stack as stack
from arq.stack import HARNESS_DIFFERENCES, NOT_WIRED_IN_HARNESS, StackSettings, build_stack
from arq.turn import TurnRole

GOLDEN = Path(__file__).parent / "data" / "station_build_golden_2026-11-25.json"
BASE = ["--dry-run", "--session-id", "7", "--callsign", "JA1ZZZ", "--role", "initiator", "--message", "hello"]


def _scalar(v):
    return v if isinstance(v, (int, float, str, bool, type(None))) else repr(v)


def _snap(link, sess) -> dict:
    """What the build produced: every TurnConfig field (the two rung functions by value), the link's settings and wired
    attributes, the session's identity, sensors, hooks and clock."""
    cfg = sess.cfg
    c = {}
    for f in dataclasses.fields(cfg):
        v = getattr(cfg, f.name)
        if callable(v):
            c[f.name] = ({str(r): (round(float(v(r)), 6) if v(r) is not None else None) for r in link.rungs}
                         if f.name in ("k_of_rate", "airtime_of_rate") else "callable")
        else:
            c[f.name] = _scalar(v)
    names = ("frac_spaced", "n_taps", "ceiling_upshift_db", "acq_gate_k", "acq_gate_audit_n", "whiten",
             "whiten_fallback", "whiten_fallback_trigger", "known_bits", "robust_dd_retry", "reply_sized_search",
             "anchor_slot_cap", "anchor", "k")
    L = {k: _scalar(getattr(link, k, "<absent>")) for k in names}
    L["ctl_ceiling_upshift_db"] = float(link._ctl.ceiling_upshift_db)
    L["rungs"] = list(link.rungs)
    L["robust_control_available"] = bool(link.robust_control_available)
    L["detected_ack_armed_fn"] = link.detected_ack_armed_fn is not None
    L["pre_receive"] = getattr(link, "pre_receive", None) is not None
    S = {k: _scalar(getattr(sess, k, "<absent>")) for k in ("role", "session_id", "k", "callsign", "declared_doppler",
                                                             "detected_ack", "target", "stream", "idle_close_s")}
    S["_declared_doppler"] = getattr(sess, "_declared_doppler", "<absent>")
    S["_target"] = repr(getattr(sess, "target_callsign", "<absent>"))
    S["data_len"] = len(getattr(sess, "data", b"") or b"")
    S["busy_detector"] = type(getattr(sess, "busy_detector", None)).__name__
    S["clock_is_monotonic"] = getattr(sess, "clock", None) is time.monotonic
    return {"cfg": c, "link": L, "sess": S}


def _station_snaps(st, variants: dict) -> dict:
    out = {}
    orig = st.build

    class _Got(Exception):
        pass
    for name, extra in variants.items():
        argv = BASE + extra
        if name == "responder":
            argv = [a for a in BASE if a not in ("--role", "initiator", "--message", "hello")] + extra

        def cap(args, _n=name):
            link, sess = orig(args)
            out[_n] = _snap(link, sess)
            raise _Got()
        st.build = cap
        try:
            st.main(argv)
        except _Got:
            pass
        finally:
            st.build = orig
    return out


def test_the_station_build_matches_its_golden(capsys):
    import scripts.stations.station_v0_03 as st
    golden = json.loads(GOLDEN.read_text())["variants"]
    variants = {"default": [], "no-t2": ["--no-t2"], "taps8": ["--taps", "8"], "upshift0": ["--ceiling-upshift", "0"],
                "one-rate": ["--no-allow-cross-fs"], "acq-gate": ["--acq-gate", "3"],
                "no-robust-est": ["--no-robust-establish"], "whiten": ["--whiten"], "known-off": ["--known-bits", "off"],
                "no-dd": ["--no-robust-dd-retry"], "no-lbt": ["--no-lbt"], "turn1.2": ["--turnaround", "1.2"],
                "guard2": ["--listen-guard", "2"], "hold0": ["--fade-hold-s", "0"], "noprog60": ["--no-progress-s", "60"],
                "dop": ["--doppler", "0.1"], "target": ["--target", "JA2YYY"], "burst8": ["--max-burst", "8"],
                "no-rss": ["--no-reply-sized-search"], "cap0": ["--anchor-slot-cap", "0"],
                "responder": ["--role", "responder"]}
    assert set(variants) == set(golden), "the golden and the variants list must name the same cases"
    got = _station_snaps(st, variants)
    diffs = [(n, sec, k, golden[n][sec][k], got[n][sec].get(k, "<missing>"))
             for n in golden for sec in ("cfg", "link", "sess") for k in golden[n][sec]
             if golden[n][sec][k] != got[n][sec].get(k, "<missing>")]
    assert not diffs, diffs[:10]
    # The golden sees what it pins: every variant but the defaults moves something (a variant that moved nothing would
    # prove nothing about its flag).
    base = golden["default"]
    for n, v in golden.items():
        if n != "default":
            assert any(v[sec][k] != base[sec].get(k) for sec in ("cfg", "link", "sess") for k in v[sec]), n


def test_the_harness_differs_from_the_station_only_where_declared():
    from arq.wallclock_sim import harness_settings
    station, harness = StackSettings(), harness_settings()
    names = StackSettings.field_names()
    differing = {n for n in names if getattr(station, n) != getattr(harness, n)}
    assert set(HARNESS_DIFFERENCES) <= set(names), set(HARNESS_DIFFERENCES) - set(names)
    undeclared = differing - set(HARNESS_DIFFERENCES)
    assert not undeclared, f"the harness differs from the station on {sorted(undeclared)} with no declared reason"
    assert all(len(r) > 20 for r in HARNESS_DIFFERENCES.values()) and all(len(r) > 20 for r in NOT_WIRED_IN_HARNESS.values())


def test_link_options_cannot_smuggle_a_setting():
    with pytest.raises(ValueError):
        build_stack(StackSettings(), role=TurnRole.INITIATOR, session_id=1, link_kwargs={"known_bits": "off"})


def test_a_ladder_captured_below_the_detected_acks_rate_falls_back_to_the_coded_ack():
    """The stack's rule (moved from the harness, 2026-11-25): a 4 kHz robust-only ladder cannot hear a 48 kHz detected
    ACK, so its session does not advertise one; the mixed ladder does."""
    from arq.turn import CAP_DETECTED_ACK
    _l, robust = build_stack(StackSettings(), role=TurnRole.INITIATOR, session_id=1, rungs=[4, 5, 6])
    _l, mixed = build_stack(StackSettings(), role=TurnRole.INITIATOR, session_id=1)
    assert not robust._caps & CAP_DETECTED_ACK and mixed._caps & CAP_DETECTED_ACK


def test_k_of_rate_signals_a_rung_off_the_ladder():
    link, _s = build_stack(StackSettings(), role=TurnRole.INITIATOR, session_id=1)
    with pytest.raises(IndexError):
        stack.k_of_rate(link, 31)
    assert stack.k_of_rate(link, link.anchor) == link.link(link.anchor).k


#: Modules allowed to assemble a TurnConfig and an AdaptiveLink themselves, each a research instrument that never claims
#: to be the station (falsifier 1). Adding one is a reviewed change with its reason.
FSM_INSTRUMENTS: dict[str, str] = {
    "arq/stack.py": "the one wiring itself",
    "scripts/run_chase_burst_shape.py": "D4's prior measurement (prd_pedestal_2026-09-21.md): a fixed rung, a Bernoulli "
                                        "loss mask and no PHY, a study of the FSM's burst shape, not a station",
    "scripts/run_crawl_detector_calibration.py": "the crawl detector's calibration drives one receive window with a bare "
                                                 "responder session; the noise thresholds pinned in "
                                                 "modem.crawl_burst_detector come from this exact configuration",
}


def test_no_module_assembles_the_stack_but_the_one_wiring():
    """Falsifier 1 (`prd_harnesses_2026-11-25.md` §6): no non-test module outside `arq/stack.py` constructs a
    `TurnConfig` and an `AdaptiveLink` together, except the named research instruments. Before the one wiring three
    modules copied the station's blocks (the wall-clock harness, `run_station_sim`, the station itself)."""
    import ast
    root = Path(__file__).resolve().parents[2]
    found = set()
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root).as_posix()
        if "/tests/" in rel or rel.startswith(("docs/", "rust/", ".")) or "/." in rel or "site-packages" in rel:
            continue
        try:
            tree = ast.parse(p.read_text())
        except (SyntaxError, UnicodeDecodeError):
            continue
        calls = {n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", None)
                 for n in ast.walk(tree) if isinstance(n, ast.Call)}
        if "TurnConfig" in calls and "AdaptiveLink" in calls:
            found.add(rel)
    assert found - set(FSM_INSTRUMENTS) == set(), f"modules assembling the stack themselves: {sorted(found - set(FSM_INSTRUMENTS))}"
    # The one wiring builds its link through its ``link_cls`` parameter (default AdaptiveLink), so it is named, not found.
    instruments = set(FSM_INSTRUMENTS) - {"arq/stack.py"}
    assert instruments <= found, f"allowlisted but no longer assembling a stack: {sorted(instruments - found)}"


def test_the_station_sim_differs_from_the_station_only_where_declared():
    from scripts.run_station_sim import harness_settings
    station, harness = StackSettings(), harness_settings()
    differing = {n for n in StackSettings.field_names() if getattr(station, n) != getattr(harness, n)}
    assert differing <= set(HARNESS_DIFFERENCES), sorted(differing - set(HARNESS_DIFFERENCES))


#: The classes the one wiring builds. Reassigning one on a module (``wallclock_sim.AdaptiveLink = Stub``) aims at a name
#: `arq.stack.build_stack` never reads: on 2026-11-25 protosim's swap silently built real links once the build moved into
#: `arq/stack.py`, and 25 tests failed on a step this file's golden had passed. A stand-in is passed (``link_cls``).
_WIRED_CLASSES = {"AdaptiveLink", "TurnSession", "TurnConfig", "RungLink"}


def test_no_module_swaps_a_wired_class_by_name():
    import ast
    root = Path(__file__).resolve().parents[2]
    found = []
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root).as_posix()
        if rel.startswith(("docs/", "rust/", ".")) or "/." in rel or "site-packages" in rel:
            continue
        try:
            tree = ast.parse(p.read_text())
        except (SyntaxError, UnicodeDecodeError):
            continue
        for n in ast.walk(tree):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []
            for t in targets:
                if isinstance(t, ast.Attribute) and t.attr in _WIRED_CLASSES and isinstance(t.value, ast.Name):
                    found.append(f"{rel}:{n.lineno} {t.value.id}.{t.attr}")
            if (isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "setattr" and len(n.args) >= 2
                    and isinstance(n.args[1], ast.Constant) and n.args[1].value in _WIRED_CLASSES):
                found.append(f"{rel}:{n.lineno} setattr(..., {n.args[1].value!r})")
    assert not found, found


def test_a_stand_in_link_reaches_both_ends_of_every_harness():
    """Protosim's statistical link is what its stations carry: the property its 25 tests rest on."""
    from arq import protosim as ps
    from arq.wallclock_sim import build_stations
    a, b = build_stations(b"x", link_cls=ps.StatAdaptiveLink)
    assert type(a.link) is ps.StatAdaptiveLink and type(b.link) is ps.StatAdaptiveLink
