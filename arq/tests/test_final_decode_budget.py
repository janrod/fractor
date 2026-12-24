"""B4: the frame-driven receiver's final decode, bounded by the reply slot (owner GO 2026-11-24,
`docs/reference/prd_final_decode_budget_2026-11-24.md`; SP-3's per-window turbo budget ported from `sp3/turbo-budget`).

On the bench (s285, `s285_trace_2026-11-24.md`) a responder's final decode of a 25-frame burst whose frames 2-24 sat
off its slot grid ran the lead list on every failing slot, 10.4 s of CPU, and its reply keyed into the initiator's
on-time resend. The budget bounds a decode that resolves the window to `BUDGET_REPLY_MARGIN` of the reply slot at the
station's measured ``t_symiter``, never less than one full frame; off by default (``sim``).
"""
from __future__ import annotations

import pytest

import arq.streaming_rx as srx
from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.streaming_rx import StreamingReceiver
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
from arq.wallclock_sim import RadioChannel, build_stations, make_streaming_receiver


@pytest.fixture(autouse=True)
def _clean_calibration(monkeypatch):
    monkeypatch.setattr(srx, "_T_SYMITER_MEASURED", {})


def _sess(link):
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    return TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)


@pytest.mark.parametrize("env, arg, want", [(None, None, False), ("1", None, True), ("", None, False),
                                            ("1", False, False), (None, True, True)])
def test_the_budget_is_off_unless_asked(monkeypatch, env, arg, want):
    if env is None:
        monkeypatch.delenv("FRACTOR_FINAL_DECODE_BUDGET", raising=False)
    else:
        monkeypatch.setenv("FRACTOR_FINAL_DECODE_BUDGET", env)
    link = AdaptiveLink()
    assert StreamingReceiver(link, _sess(link), final_decode_budget=arg).final_decode_budget is want


def test_the_units_are_the_reply_slot_at_t_symiter_floored_at_one_frame(monkeypatch):
    link = AdaptiveLink()
    sess = _sess(link)
    rx = StreamingReceiver(link, sess, final_decode_budget=True)
    assert rx._final_budget_units() is None, "uncalibrated: no bound"
    one = rx._one_frame_units()
    assert one > 0
    slot = float(sess.turnaround_s) + float(sess.cfg.listen_guard_s)
    monkeypatch.setitem(srx._T_SYMITER_MEASURED, "s", 1e-9)
    assert rx._final_budget_units() == pytest.approx(srx.BUDGET_REPLY_MARGIN * slot / 1e-9)
    monkeypatch.setitem(srx._T_SYMITER_MEASURED, "s", 1.0)
    assert rx._final_budget_units() == pytest.approx(one), "a slow machine still decodes one full frame"
    assert StreamingReceiver(link, sess, final_decode_budget=False)._final_budget_units() is None


def test_the_calibration_measures_a_plausible_t_symiter():
    """Known-good first: the fixed calibration burst charges units and yields seconds per unit in a plausible range
    (SP-3 read 1.40-1.59e-5 s on an M2 Max; any machine this runs on is within 100x of that)."""
    t = srx.calibrate_t_symiter(AdaptiveLink())
    assert t is not None and 1e-7 < t < 1e-3, t
    assert srx._T_SYMITER_MEASURED.get("how") == "fixed"


#: s285's slip: 582 samples (12.1 ms at 48 kHz) lost inside the burst's second frame.
SLIP = 582


def _burst_window(monkeypatch, t_symiter, slip=False):
    a, b = build_stations(b"x" * 600, max_burst=16, rungs=[3], settings_overrides={"anchor_slot_cap": None})
    n = 8
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 60, burst_len=n,
                    end_of_turn=(i == n - 1)) for i in range(n)]
    audio, _rung = a.link.transmit(frames, built_k=a.link.link(3).k)
    if slip:
        import numpy as np
        cut = int(audio.size * 0.18)
        audio = np.concatenate([audio[:cut], audio[cut + SLIP:]])
    ch = RadioChannel(a.fs, snr4k_db=14.0, cfo_hz=8.0, seed=5)
    ch.emit("initiator", 0.5, audio)
    clock = {"t": 0.0}
    monkeypatch.setenv("FRACTOR_FINAL_DECODE_BUDGET", "1")
    monkeypatch.setitem(srx._T_SYMITER_MEASURED, "s", t_symiter)
    seen = []
    orig = srx.StreamingReceiver._note_final_budget

    def spy(self, bgt):
        seen.append((float(bgt.units), float(bgt.spent), int(bgt.refused)))
        return orig(self, bgt)
    monkeypatch.setattr(srx.StreamingReceiver, "_note_final_budget", spy)
    cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"], scheduled_end=True,
                                      advance=lambda dt: clock.__setitem__("t", clock["t"] + dt))
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=20.0), reply_at_s=0.5)
    return out, n, seen, rx


def test_a_one_frame_budget_never_cuts_a_healthy_burst(monkeypatch):
    """The floor is one full frame of the largest coherent rung (n_turbo iterations); a clean burst's frames converge in
    one or two, so even the tightest budget hears the whole burst and logs its spend."""
    out, n, seen, rx = _burst_window(monkeypatch, 1.0)
    assert out.n_heard == n, out.n_heard
    assert seen and all(spent <= units for units, spent, _r in seen), seen
    assert not any(r for _u, _s, r in seen), seen
    assert "budget_final_units" in (rx._last_decode_timing or {}), rx._last_decode_timing


def test_a_slipped_burst_is_bounded_by_the_budget(monkeypatch):
    """Falsifier 1's bound, in sim, on s285's mechanism (12.1 ms lost mid-burst, the later slots off the grid): the final
    decode spends no more than its units and refuses the rest. The control, the same burst under a generous budget,
    must spend more than the tight budget allows, or this proves nothing."""
    _out, _n, ctl, _rx = _burst_window(monkeypatch, 1e-9, slip=True)
    out, n, seen, _rx = _burst_window(monkeypatch, 1.0, slip=True)
    assert ctl and seen, (ctl, seen)
    tight = max(u for u, _s, _r in seen)
    assert max(s for _u, s, _r in ctl) > tight, ("the slipped burst cost no more than one frame, so this proves "
                                                 "nothing", ctl, seen)
    assert all(spent <= units + 1e-9 for units, spent, _r in seen), seen
    assert any(r for _u, _s, r in seen), seen
