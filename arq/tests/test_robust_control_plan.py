"""The receive pass plan carries the rung the peer's robust LEAN control will fly.

Owner gate 2026-09-18 (`docs/bench_results/ws2_on_air_2026-09-14.md`). Robust control is pinned to a
rung by the peer's view of OUR path (`AdaptiveLink._robust_control_target`: 5 above −17 dB@4k, 6
below), while the rate command follows the ladder — since the crawl rungs are priced on a measured
FER surface, the two maps disagree over whole bands of report. A control burst on a rung the receiver
never tries cannot be heard at any SNR; measured on d6e9a52 itself, 62 such bursts in 10 of 64 robust
sessions and one session lost outright. Evidence class of every number here: sim.
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.link import CONTROL_COHERENT_LINE_DB, AdaptiveLink

CRAWL = [4, 5, 6]


def _link(rungs=None, robust_control=True, engaged=True, report=None):
    link = AdaptiveLink(rungs=rungs, robust_control=robust_control)
    if engaged:
        link.engage_robust_establishment()
    link._report_rungs = [link.anchor]
    link._reported_snr = report
    return link


def _base_plan(link, expect_control=False):
    """The plan as it stood before the gate: the last two commanded rungs (anchor first for
    control), plus the anchor."""
    first, second = (link.anchor, link.rx_rung) if expect_control else link.rx_rungs
    plan = [first] if first == second else [first, second]
    if link.anchor not in plan:
        plan.append(link.anchor)
    return tuple(plan)


# ------------------------------------------------------------------ the rung, from our own report

def _commanded(link, snr):
    """Steer the sender's control as its peer does (frame v9, one decider per direction): the command the peer's
    receiver keys for a measurement of ``snr`` dB@4k, its tier H-ctl's rule; ``None`` is no command."""
    from arq.frame import DOPPLER_UNKNOWN, quantize_snr
    link._peer_cmd = None if snr is None else link.command_for(quantize_snr(snr), DOPPLER_UNKNOWN)

@pytest.mark.parametrize("report,want", [(-30.0, 6), (-17.5, 6), (-17.0, 5), (-11.0, 5),
                                         (0.0, 5), (None, 5)])
def test_the_predicted_control_rung_is_the_one_the_peer_would_key(report, want):
    """Both ends key it from the same decision (frame v9, one decider per direction): the tier we commanded is the
    peer's, and `_robust_control_target` is a pure function of it."""
    link = _link(CRAWL, report=report)
    assert link.peer_lean_control_rung == want
    peer = _link(CRAWL, report=None)
    _commanded(peer, report)
    assert peer._robust_control_target(FrameType.DISCONNECT)[0] == want


def test_a_ladder_without_rung_5_predicts_the_deep_rung():
    link = _link([4, 6], report=-11.0)
    assert link.peer_lean_control_rung == 6


# ------------------------------------------------------------------ the plan
def test_the_plan_carries_the_control_rung_where_the_command_does_not():
    """The measured bands: a report at/above −10 dB commands rung 4 while control flies 5, and
    −17.0…−16.5 commanded rung 6 on d6e9a52 while control flew 5."""
    link = _link(CRAWL, report=-9.0)
    assert link.rx_rung == 4 and link.anchor == 4
    assert link.rx_pass_plan() == (4, 5)
    assert _base_plan(link) == (4,)


def test_the_extra_pass_is_last_so_a_window_that_decodes_never_runs_it():
    link = _link(CRAWL, report=-9.0)
    plan = link.rx_pass_plan()
    assert plan[-1] == link.peer_lean_control_rung
    assert plan[:-1] == _base_plan(link)


def test_a_plan_that_already_contains_the_control_rung_is_unchanged():
    link = _link(CRAWL, report=-17.0)   # between the 6/5 and 5/4 crossovers (v8: rung 4's 448-bit block reaches -16.5)
    assert link.rx_rung == 5 == link.peer_lean_control_rung
    assert link.rx_pass_plan() == _base_plan(link)


# ------------------------------------------------------------------ nothing else moves
@pytest.mark.parametrize("rungs,label", [(None, "session"), (list(range(4)), "coherent-only"),
                                         ([3], "pinned"), (CRAWL, "crawl-only")])
def test_the_plan_is_unchanged_wherever_robust_control_is_not_in_play(rungs, label):
    """Sweep every ladder x capability x engaged flag x report x expect_control. A pass may be
    added ONLY where the peer would route control robustly at all, and then only as a last pass.
    (3904 cases in the research sweep,
    `~/fractor-bench-data/2026-09-17_crawl_surface/control_rung/coherent_plan_identity.txt`.)"""
    seen_change = 0
    for robust_control in (False, True):
        for engaged in (False, True):
            for report in [None] + list(np.arange(-30.0, 30.01, 0.5)):
                link = _link(rungs, robust_control=robust_control, engaged=engaged,
                             report=None if report is None else float(report))
                in_play = (robust_control and link.robust_control_available
                           and (engaged or (report is not None
                                            and report < CONTROL_COHERENT_LINE_DB)))
                for expect_control in (False, True):
                    base = _base_plan(link, expect_control)
                    new = link.rx_pass_plan(expect_control)
                    if new == base:
                        continue
                    seen_change += 1
                    assert in_play, (label, robust_control, engaged, report, base, new)
                    assert new[:-1] == base and new[-1] in (5, 6)
    if label in ("coherent-only", "pinned"):
        assert seen_change == 0, "a ladder without rung 6 must never gain a pass"
    else:
        assert seen_change > 0


# ------------------------------------------------------------------ on the real receive path
@pytest.mark.slow
def test_a_robustly_routed_disconnect_is_heard_while_the_command_is_rung_4():
    """End to end through the split-baud PHY: the peer keys a DISCONNECT on the lean control rung
    (5) while our reports command rung 4, exactly the −11 dB@4k teardown that cost ~500 s of
    timeouts before the gate. Pass 1 (rung 4) must fail and the control pass must deliver it."""
    from radio.tnc import make_hf_channel

    tx = _link(CRAWL, report=None)
    tx._peer_snr = -11.0
    audio, rung = tx.transmit([Frame(type=FrameType.DISCONNECT, session_id=9, seq=0, payload=b"")])
    assert rung == 5, "the peer's lean control must ride rung 5 at this report"

    rx = _link(CRAWL, report=-11.0)
    assert rx.rx_rung == 4 and rx.rx_pass_plan() == (4, 5)
    rec = make_hf_channel(rx.link(5).fs, cfo_hz=4.0, snr4k_db=-11.0, seed=918)(audio)
    heard, _snr, used = rx.receive(rec, 1, fs=rx.link(5).fs)
    assert used == 5 and any(f is not None for f in heard)
    assert heard[0].type is FrameType.DISCONNECT
