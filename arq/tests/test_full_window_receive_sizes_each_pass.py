"""The full-window receive sizes each decode pass on its own rung (defect fix 2026-10-14).

The streaming receiver has sized each pass on its own rung's burst geometry since 2026-09-15: a
crossing burst flies the PREVIOUS command, and a faster previous rung packs more frames into the
span than the newest command has slots, so a count sized at ``rx_rung`` never decodes the handoff
and the window runs to its ceiling (``docs/bench_results/ws2_on_air_2026-09-14.md``). The
full-window receive -- the station's ``--legacy-rx`` path and the wall-clock simulator every protosim
window runs through -- kept the ``rx_rung`` count. A 64-QAM top rung (a 0.77 s frame) exposed it in
protosim as a 50 s stall: the responder decoded 5 of a 9-frame rung-0 burst and never its handoff
(``docs/bench_results/top_rung_2026-10-14.md``). ``AdaptiveLink.slots_for_span`` is now the one rule.
"""
from __future__ import annotations

import math

import numpy as np

from arq.link import AdaptiveLink
from arq.wallclock_sim import build_stations

NEWEST, PREV = 13, 0        # rung 13 keys a 2.95 s frame; rung 0 a 0.32 s one
SPAN_S = 4.0


def test_slots_for_span_is_each_rungs_own_burst_geometry():
    link = AdaptiveLink()
    at = link.slots_for_span(SPAN_S)
    for rung in (PREV, NEWEST, link.anchor):
        rl = link.link(rung)
        expect = max(1, math.floor((SPAN_S - rl.burst_preamble_s) / rl.burst_frame_period_s + 1e-9))
        assert at(rung) == rl.slots_in_span(SPAN_S) == expect
    # the case the rule exists for: the faster previous rung holds far more slots than the newest
    assert at(PREV) >= 10 > 2 >= at(NEWEST)


def test_the_full_window_receive_gives_the_crossing_pass_its_own_slots(monkeypatch):
    _a, b = build_stations(b"crossing burst", max_burst=16)
    link = b.link
    link._report_rungs = [link.anchor, PREV, NEWEST]
    assert link.rx_pass_plan()[:2] == (NEWEST, PREV)
    calls: list[tuple[int, int]] = []

    def fake(rung, audio, n_frames, gate_k=None, feed_chase=True):
        calls.append((int(rung), int(n_frames)))
        return [None] * int(n_frames), float("nan"), rung, None

    monkeypatch.setattr(link, "_decode_at", fake)
    b.receive_and_advance(np.zeros(int(SPAN_S * b.fs)), SPAN_S)
    by_rung = dict(calls)
    old_count = b.decode_slots(SPAN_S)               # what every pass ran before the fix
    assert by_rung[NEWEST] == link.link(NEWEST).slots_in_span(SPAN_S)
    assert by_rung[PREV] == link.link(PREV).slots_in_span(SPAN_S) > old_count
