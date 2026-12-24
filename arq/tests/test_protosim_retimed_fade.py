"""protosim's re-timed fade (instrument, 2026-11-29; `prd_compact_connect_2026-11-29.md` S5).

`Scenario.fade_after_first_data_s` starts the trajectory's first change that many seconds after the initiator's first
DATA key-down, so a fade written for 10 s lands inside the session whatever the opening costs. Off, the channel is the
trajectory as written, draw for draw.
"""
from __future__ import annotations

import dataclasses

from arq import protosim as ps


def _j1():
    return next(s for s in ps.deep_fade_scenarios() if s.name == "fade+6-to--13@10s")


def test_the_anchor_is_the_last_knot_before_the_first_change():
    assert _j1().fade_anchor_s() == 10.0
    vanish = next(s for s in ps.peer_vanishes_scenarios() if s.name == "fade+6-to--13@10s-vanish@300s")
    assert vanish.fade_anchor_s() == 10.0


def test_off_the_channel_reads_the_trajectory_as_written():
    sc = _j1()
    ch = ps.ReplayChannel(sc, 0, 48000.0, None)   # `_snr` reads no FER
    for t in (0.0, 9.0, 11.0, 300.0, 700.0):
        assert ch._snr(t, True) == sc.snr_at(t)


def test_on_the_fade_starts_five_seconds_after_the_first_data_keydown():
    sc = dataclasses.replace(_j1(), fade_after_first_data_s=5.0, max_virtual_s=60.0)
    rec = ps.run_one(sc, 0)
    shift = rec["fade_shift_s"]
    assert shift is not None
    first_data = shift + 10.0 - 5.0                  # the key-down the shift was taken at
    assert 0.0 < first_data < 40.0
    ch = ps.ReplayChannel(sc, 0, 48000.0, None)   # `_snr` reads no FER
    ch.fade_shift_s = shift
    assert ch._snr(first_data + 4.9, True) == 6.0    # flat until 5 s after the first DATA
    assert ch._snr(first_data + 5.0 + 2.0, True) == -13.0


def test_before_any_data_the_channel_holds_its_opening_value():
    sc = dataclasses.replace(_j1(), fade_after_first_data_s=5.0)
    ch = ps.ReplayChannel(sc, 0, 48000.0, None)   # `_snr` reads no FER
    assert ch._snr(500.0, True) == 6.0
