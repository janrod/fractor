"""A burst keyed behind the peer's CW ID: its announced end is measured from the ID's start unless the receiver allows
for the ID, and a fade dip that drops the carrier then ends the window inside the burst (stack-sim 2026-11-13,
`moderate`: a 3.75 s collision). The receiver asks its ceiling hook, which knows a window that opened on an ID."""
from __future__ import annotations

import numpy as np
import pytest

from radio.station_id import excise_cw_tone, id_text, leading_id_end_s, render_cw

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.streaming_rx import StreamingReceiver
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
from arq.wallclock_sim import RadioChannel, WallClockStreamingCapture, build_stations

CALL = "JA1CALL"
TONE_HZ = 1500.0           # the station's ID tone: the modem's carrier (`STATION_ID_TONE_HZ`)
GAP_S = 0.25               # `STATION_ID_GAP_S`


def _window(monkeypatch, with_hook: bool):
    monkeypatch.setattr(AdaptiveLink, "anchor_slot_cap", None)
    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=8, rungs=[3])
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 100,
                    end_of_turn=(i == 2)) for i in range(3)]
    burst, _rung = a.link.transmit(frames, built_k=a.link.link(3).k)
    fs = a.fs
    text = id_text(CALL)
    # The station's own key-down: [ID][gap][burst] at the burst's peak (`StationId.prepend`).
    cw = np.concatenate([render_cw(text, fs, TONE_HZ, peak=float(np.max(np.abs(burst)))), np.zeros(int(GAP_S * fs))])
    audio = np.concatenate([cw, burst])
    lo, hi = int(cw.size + burst.size * 0.42), int(cw.size + burst.size * 0.62)
    audio[lo:hi] *= 10 ** (-14 / 20)                              # a fade dip that drops the carrier mid-burst
    ch = RadioChannel(fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    ch.emit("initiator", 0.5, audio)
    clock = {"t": 0.5}
    cap = WallClockStreamingCapture(ch, "responder", t0=0.5, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    link = AdaptiveLink()
    link.pre_receive = lambda x, fs_: excise_cw_tone(x, fs_, text, TONE_HZ, trim_leading_id=True)
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = StreamingReceiver(link, sess)
    if with_hook:
        # The station's hook (`peer_id_ceiling_extension`): one ID longer, if this window opened on the peer's ID.
        rx.ceiling_extension = lambda buf, fs_: (cw.size / fs if leading_id_end_s(buf, fs_, text, TONE_HZ) is not None
                                                 else 0.0)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=audio.size / fs + 3.0))
    return out, (cw.size + burst.size) / fs


def test_a_burst_behind_a_peer_id_is_heard_to_its_end(monkeypatch):
    out, end_s = _window(monkeypatch, with_hook=True)
    assert out.n_heard == 3
    assert out.elapsed_at_stop_s >= end_s - 0.5


