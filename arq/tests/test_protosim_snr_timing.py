"""protosim's per-frame SNR timing (``Scenario.snr_timing``), ``sim``.

``docs/bench_results/known_doppler_fade_2026-09-28.md``. The default channel draws every frame of a
key-down at the SNR the trajectory has at the key-down's START. On a fade that credits a long
burst keyed just before the drop with pre-fade frames it actually keyed into the ramp: rung v4-7's
8-frame burst at t = 5.41 s runs to 12.07 s across a fade that starts at 10.0 s, and all eight
frames were drawn at +6 dB. That artefact is what made "knowing the Doppler halves the fade
arms' goodput" -- the unknown-Doppler arm flies the slower rung v4-7, the known-Doppler arm the
faster rung 1/v4-4 whose burst ends before the fade. ``snr_timing="frame"`` draws each frame at its
own midpoint. These tests pin the three properties the doc's paired comparison rests on.
"""
from __future__ import annotations

import numpy as np
import pytest

from arq import protosim as ps
from arq.phy import RungLink


def _fade() -> ps.Scenario:
    return ps.Scenario.fade("f", 6.0, -6.0, t_start_s=10.0, duration_s=600.0, ramp_s=2.0)


def _emit(timing: str, rung: int = 13, n: int = 8, t0: float = 5.41):
    sc = ps.Scenario.from_dict({**_fade().to_dict(), "snr_timing": timing})
    ch = ps.ReplayChannel(sc, seed=3, fs=48000.0, fer=ps.FerModel("moderate"))
    real = RungLink(rung)
    tok = ps.StatRung(real).transmit_burst([np.zeros(real.k, dtype=int)] * n)
    ch.emit("initiator", t0, tok, fs_tx=real.fs)
    return sc, ch, tok, real


def test_unknown_timing_is_refused():
    with pytest.raises(ValueError, match="snr_timing"):
        ps.Scenario.static("t", 0.0, snr_timing="midburst")


def test_frame_timing_is_the_default():
    """Owner gate 14 of 2026-09-28: per-frame timing is protosim's default; "keydown" stays
    selectable (``docs/bench_results/ws_c_gates_2026-09-28.md``)."""
    assert ps.Scenario.static("t", 0.0).snr_timing == "frame"
    assert ps.Scenario.static("t", 0.0, snr_timing="keydown").snr_timing == "keydown"
    assert set(ps.SNR_TIMINGS) == {"keydown", "frame"}


def test_keydown_timing_draws_every_frame_at_the_start_snr():
    """The pre-gate-14 channel exactly: one SNR for the whole key-down."""
    _sc, ch, _tok, _real = _emit("keydown")
    assert [s for _r, s, _ok in ch.draws] == [6.0] * 8


def test_frame_timing_draws_each_frame_at_its_own_midpoint():
    """Rung v4-7's 8-frame burst at 5.41 s ends past 12 s: its last frames sit in the ramp."""
    sc, ch, tok, real = _emit("frame")
    dur = tok.size / real.fs
    assert 5.41 + dur > 12.0                     # the burst genuinely straddles the ramp
    want = [sc.snr_at(5.41 + dur * (i + 0.5) / 8) for i in range(8)]
    got = [s for _r, s, _ok in ch.draws]
    assert got == pytest.approx(want)
    assert got[0] == 6.0 and got[-1] < 0.0      # first frame pre-fade, last one deep in the ramp
    # The capture convention agrees: frame i ends at t_start + dur*(i+1)/n, so its midpoint is
    # inside [its start, its end] -- the two conventions describe the same frame grid.
    assert all(5.41 + dur * i / 8 <= 5.41 + dur * (i + 0.5) / 8 <= 5.41 + dur * (i + 1) / 8
               for i in range(8))


def test_a_burst_clear_of_the_ramp_is_drawn_identically():
    """Where the trajectory is flat over the whole key-down, the two timings are the same channel,
    draw for draw and generator state included. (They are NOT paired draw-for-draw once an outcome
    differs: `ok = a and b` short-circuits, so the draw count follows the outcomes. The pairing
    the doc relies on is by seed.)"""
    _, a, _, _ = _emit("keydown", rung=11, n=2, t0=0.5)
    _, b, _, _ = _emit("frame", rung=11, n=2, t0=0.5)
    assert a.draws == b.draws
    assert a._rng.bit_generator.state == b._rng.bit_generator.state


def test_a_static_session_is_identical_under_both_timings():
    """Control: with no SNR movement the per-frame draw changes nothing, end to end."""
    base = ps.Scenario.static("s", 12.0, payload_bytes=600, doppler=0.5)
    ra = ps.run_one(base, 4)
    rb = ps.run_one(ps.Scenario.from_dict({**base.to_dict(), "snr_timing": "frame"}), 4)
    for key in ("goodput_bps", "keydowns", "t_delivered_s", "frames_drawn", "frames_failed",
                "rung_history"):
        assert ra[key] == rb[key], key
