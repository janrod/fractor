"""The listen ceiling must cover the rung we ASKED for, not only the one we last heard.

`TurnSession._listen_for` prices its window from `cfg.airtime_of_rate(self._peer_rate_idx)` — the
rung of the last frame that DECODED. The receiver, though, commands the peer's rung with its own
SNR report, so after every rate change there is exactly one burst priced for where the peer *was*.
That burst is the one the ceiling cannot hold, and it is not an edge case: ordinary rate
adaptation, H6's re-cut and robust establishment all reach it.

Measured 2026-09-26 before the fix: a 25.56 s rung-19 frame against a 24.4 s capture span, which
`StreamingReceiver` refuses outright (correctly — it will not silently truncate a window).

The fix is bounded on purpose. It widens to the rung THIS RECEIVER COMMANDED, not to the deepest
rung on the ladder: the latter would pin every quiet window at rung 6's 45.8 s and make a lost
handoff take 45 s to notice instead of ~7.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

from arq.link import AdaptiveLink                              # noqa: E402
from arq.turn import TurnConfig, TurnRole, TurnSession          # noqa: E402

LONG_RUNG = 7          # robust-mid-57bps, the 25.56 s frame that overran a 24.4 s span
SHORT_RUNG = 3          # the coherent anchor, ~1.58 s


def _session(link: AdaptiveLink) -> TurnSession:
    cfg = TurnConfig(airtime_of_rate=link.rung_worst_frame_airtime_s)
    return TurnSession(TurnRole.RESPONDER, session_id=3, config=cfg)


def test_ceiling_covers_a_long_commanded_rung_before_any_frame_is_heard():
    link = AdaptiveLink(adaptive=True)
    s = _session(link)
    s._peer_rate_idx = SHORT_RUNG          # all we have HEARD is the short anchor

    narrow = s._listen_for(1)
    s.commanded_frame_airtime_s = float(link.rung_worst_frame_airtime_s(LONG_RUNG))
    wide = s._listen_for(1)

    assert wide > narrow, "commanding a longer rung must widen the ceiling"
    assert wide >= link.rung_worst_frame_airtime_s(LONG_RUNG), (
        "the ceiling must at least contain one frame of the rung we asked the peer to fly")


def test_it_widens_only_and_a_short_command_cannot_shrink_the_ceiling():
    """Widening only, like the `aor` clause it sits beside — a short command must not undo a
    long rung we have actually heard, or a real burst in flight would be cut off."""
    link = AdaptiveLink(adaptive=True)
    s = _session(link)
    s._peer_rate_idx = LONG_RUNG           # we HAVE heard the long rung
    heard_long = s._listen_for(1)

    s.commanded_frame_airtime_s = float(link.rung_worst_frame_airtime_s(SHORT_RUNG))
    assert s._listen_for(1) == heard_long, "a short command must not shrink a ceiling we need"


def test_absorb_window_sets_it_from_the_rung_the_receiver_commands():
    """The bridge, not just the arithmetic: the link owns `rx_rung` and the session cannot see it."""
    link = AdaptiveLink(adaptive=True)
    s = _session(link)
    assert s.commanded_frame_airtime_s is None, "nothing is assumed before a turn runs"

    from arq.link import absorb_window
    absorb_window(link, s, heard=[], meas=float("nan"), doppler_hz=1.0, feed=None)
    assert s.commanded_frame_airtime_s is not None
    assert s.commanded_frame_airtime_s == link.rung_worst_frame_airtime_s(link.rx_rung)


def test_the_fix_is_bounded_by_what_we_command_not_by_the_deepest_rung():
    """Rejecting the blunt version explicitly: widening to the ladder's deepest rung would pin a
    quiet window at rung 6's 45.8 s, so a lost handoff would take that long to detect."""
    link = AdaptiveLink(adaptive=True)
    s = _session(link)
    s._peer_rate_idx = SHORT_RUNG
    from arq.link import absorb_window
    absorb_window(link, s, heard=[], meas=float("nan"), doppler_hz=1.0, feed=None)

    deepest = max(link.rung_worst_frame_airtime_s(r) for r in link.rungs)
    assert s.commanded_frame_airtime_s < deepest, (
        "a healthy link commands a fast rung; the ceiling must not inherit the deepest rung's "
        "airtime just because that rung exists on the ladder")
