"""A ceiling inside a partial coherent burst extends to the burst's ANNOUNCED end (`RF-bench` defect).

2026-09-30, IC-7300 -> FTX-1F at ~-1 dB@4k: the responder's 7.6 s first-data window closed 6 s
into a 12.2 s 8-frame burst holding 4/8 frames, because the energy tracker (the anti-truncation
rule's only input) lost the weak carrier mid-burst. The responder then stayed silent, the pair
never re-synchronised, and every run of that direction delivered 0 B. The decoded frames announce
``burst_len``; the receiver now keeps capturing to that burst's end once, then decodes it whole.
The tracker's blindness is reproduced here by holding it off, which is exactly its bench state.
"""
import pytest

import arq.streaming_rx as srx
from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.streaming_rx import StreamingReceiver
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
from arq.wallclock_sim import RadioChannel, WallClockStreamingCapture, build_stations


@pytest.fixture(autouse=True)
def _uncapped_anchor(monkeypatch):
    """These fixtures feed multi-frame rung-3 DATA bursts to a receiver whose session is still IDLE, a shortcut no
    deployed station sees (DATA arrives in CONNECTED windows). R-anchor's slot cap (default 2 since 2026-10-21) applies
    to idle and control windows, so the shortcut needs the uncapped anchor pass these tests were written against."""
    monkeypatch.setattr(AdaptiveLink, "anchor_slot_cap", None)

N = 8


def _run(monkeypatch, ceiling_s: float = 6.0):
    monkeypatch.setattr(srx._CarrierTracker, "update", lambda self, rms, elapsed: None)
    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=N, rungs=[3])
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 100,
                    burst_len=N, end_of_turn=(i == N - 1)) for i in range(N)]
    audio, _ = a.link.transmit(frames, built_k=a.link.link(3).k)
    fs = a.fs
    ch = RadioChannel(fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    ch.emit("initiator", 0.5, audio)
    clock = {"t": 0.5}
    cap = WallClockStreamingCapture(ch, "responder", t0=0.5, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    link = AdaptiveLink()
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = StreamingReceiver(link, sess)
    assert ceiling_s < audio.size / fs, "the ceiling must fire inside the burst"
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=ceiling_s))
    return out, rx, audio.size / fs


def test_the_announced_burst_is_captured_whole(monkeypatch):
    out, rx, burst_s = _run(monkeypatch)
    assert out.n_heard == N, f"{out.n_heard}/{N}"
    assert out.burst_end_reason == "end_of_turn"
    assert out.elapsed_at_stop_s == pytest.approx(burst_s, abs=1.5)
