"""The dead-rung ledger (`arq/dead_rungs.py`): Mercury's carousel rules (`prior_art_rate_control_2026-11-25.md` A.4,
`carousel.c:1060-1107`), each as a count against its constant."""
from __future__ import annotations

import pytest

from arq.dead_rungs import (DEAD_AFTER_LOST, DEAD_AFTER_LOST_NEAR, DEAD_BACKOFF_MAX_S, DEAD_BACKOFF_S, DECAY,
                            FLOOR_FALLBACK_S, NEAR_FLOOR_DB, DeadRungs)

FLOOR = -14.4


def test_a_rung_dies_after_mercurys_run_of_lost_frames():
    led = DeadRungs()
    far = FLOOR + NEAR_FLOOR_DB + 3.0                   # well above the floor: the long run
    for k in range(DEAD_AFTER_LOST - 1):
        assert not led.observe_round(14, 1, 0, float(k), snr_db=far, floor_db=FLOOR)
    assert led.observe_round(14, 1, 0, 10.0, snr_db=far, floor_db=FLOOR)
    assert led.dead(14, 10.0) and led.dead_set(10.0) == frozenset({14})


def test_near_its_floor_two_lost_frames_kill_it():
    led = DeadRungs()
    near = FLOOR + 1.0
    assert not led.observe_round(14, 1, 0, 0.0, snr_db=near, floor_db=FLOOR)
    assert led.observe_round(14, 1, 0, 1.0, snr_db=near, floor_db=FLOOR)
    assert DEAD_AFTER_LOST_NEAR == 2


def test_a_dead_rung_is_reprobed_on_a_doubling_clock():
    led = DeadRungs()
    for k in range(2):
        led.observe_round(7, 1, 0, float(k), snr_db=FLOOR, floor_db=FLOOR)
    assert led.dead(7, 1.0) and not led.dead(7, 1.0 + DEAD_BACKOFF_S)
    for k in range(2):
        led.observe_round(7, 1, 0, 100.0 + k, snr_db=FLOOR, floor_db=FLOOR)
    assert led.dead(7, 101.0 + 2 * DEAD_BACKOFF_S - 1.0) and not led.dead(7, 101.0 + 2 * DEAD_BACKOFF_S)
    assert DEAD_BACKOFF_MAX_S == 8 * DEAD_BACKOFF_S


def test_a_heard_frame_ends_the_run():
    led = DeadRungs()
    far = FLOOR + 10.0
    for k in range(DEAD_AFTER_LOST - 1):
        led.observe_round(13, 1, 0, float(k), snr_db=far, floor_db=FLOOR)
    led.observe_round(13, 3, 1, 5.0, snr_db=far, floor_db=FLOOR)
    for k in range(DEAD_AFTER_LOST - 1):
        assert not led.observe_round(13, 1, 0, 10.0 + k, snr_db=far, floor_db=FLOOR)


def test_dark_windows_bill_one_lost_frame_each_and_two_dark_rounds_shorten_the_run():
    led = DeadRungs()
    far = FLOOR + 10.0
    assert not led.observe_dark(14, 0.0, snr_db=far, floor_db=FLOOR)
    assert led.observe_dark(14, 1.0, snr_db=far, floor_db=FLOOR)      # the second dark round: the near run, 2
    st = led._st(14)
    assert st.asked == pytest.approx(1.0 * DECAY + 1.0) and st.heard == pytest.approx(0.0)   # decayed, one a round


def test_the_floor_fallback_waits_mercurys_90_s_after_the_last_decode():
    led = DeadRungs()
    led.observe_decode(10.0)
    assert not led.floor_fallback(10.0 + FLOOR_FALLBACK_S - 0.1)
    assert led.floor_fallback(10.0 + FLOOR_FALLBACK_S)
