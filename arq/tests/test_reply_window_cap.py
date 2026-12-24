"""The learned reply allowance is capped as a whole and not applied while lingering (`RF-bench` 2026-09-30).

Replies 15-20 s late inflated SRTT + 4*RTTVAR; only the backoff was capped at ``adaptive_reply_max_s``,
so every later window reached 73.5 s and a responder's four linger turns held the channel ~5 minutes
after teardown. The allowance is capped in total, and a linger window (waiting for a repeated 2 s
DISCONNECT) carries none of it.
"""
import pytest

from arq.link import AdaptiveLink
from arq.turn import TurnConfig, TurnRole, TurnSession, TurnState


def _sess(adaptive: bool) -> TurnSession:
    link = AdaptiveLink()
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k, adaptive_reply=adaptive)
    return TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)


def test_inflated_latency_is_capped_in_total():
    base = _sess(False)._listen_for(1)
    s = _sess(True)
    for lat in (19.0, 3.0, 20.0, 2.0, 18.0):          # the late replies of held-open windows
        s.observe_reply_latency(lat)
    s._reply_backoff_s = s.cfg.adaptive_reply_max_s     # and a backed-off timeout on top
    assert s._listen_for(1) == pytest.approx(base + s.cfg.adaptive_reply_max_s)


def test_a_linger_window_carries_no_reply_allowance():
    base = _sess(False)._listen_for(1)
    s = _sess(True)
    for lat in (19.0, 20.0, 18.0):
        s.observe_reply_latency(lat)
    s.state = TurnState.LINGER
    assert s._listen_for(1) == pytest.approx(base)


def test_a_modest_learned_latency_still_widens_the_window():
    base = _sess(False)._listen_for(1)
    s = _sess(True)
    s.observe_reply_latency(2.0)
    assert base < s._listen_for(1) < base + s.cfg.adaptive_reply_max_s
