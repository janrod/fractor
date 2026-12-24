"""The streaming receiver's post-window sequence IS the station's — the dispatch-order fix.

``StreamingReceiver._dispatch_burst`` ran ``on_burst -> on_peer_report -> rechunk`` while
``station_v0_03.live()`` runs ``ingest -> on_peer_report -> rechunk -> advance`` plus the OLLA
feed. ``on_burst`` builds the next burst BEFORE the peer's report can re-cut the send queue, so
wiring the streaming receiver verbatim would have regressed the cold-start anchor-burst fix
(``arq/turn.py`` issue 1) and un-wired the OLLA outer loop.

The reference here is the station's own code (``RxTurn.after_decode``), not a restatement of it.
The operating point is the one that exposes the difference: a CONNECT_ACK reporting SNR@4k
+25 dB on a Doppler-0.1 Hz declared pair, which moves the TX rung from the anchor (rung 3,
k=972) across the coherent block boundary to rung 0 (k=1458), both 48 kHz.
"""

from __future__ import annotations

import argparse
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from arq.frame import FrameType  # noqa: E402
from arq.streaming_rx import CapturedBurst, StreamingReceiver  # noqa: E402
from arq.turn import TurnAction  # noqa: E402
from arq.wallclock_sim import RadioChannel, WallClockStreamingCapture  # noqa: E402
from arq.tests._report import report

station = pytest.importorskip("scripts.stations.station_v0_03")

ANCHOR_K, RUNG0_K = 972, 1458
SNR4K_DB, DOPPLER_HZ = 25.0, 0.1
T_REPLY_S = 0.5


def _args(**over) -> argparse.Namespace:
    rng = np.random.default_rng(3)
    # Low-redundancy text, so the payload spans several blocks after compression.
    msg = "".join(chr(c) for c in rng.integers(33, 127, 4000))
    base = dict(role="initiator", message=msg, pinned=False, no_chase=False, t2=True,
                acq_gate=None, acq_gate_audit=0, robust_establish=False, allow_cross_fs=False,
                session_id=42, callsign="N0CALL", max_burst=16, doppler=DOPPLER_HZ)
    base.update(over)
    return argparse.Namespace(**base)


def _connect_ack_audio():
    """A real CONNECT_ACK, as the responder station keys it, reporting +25 dB of our path."""
    b_link, B = station.build(_args(role="responder", message=""))
    _l, A = station.build(_args())
    ack = B.on_burst(A.start().frames, SNR4K_DB, DOPPLER_HZ)
    assert [f.type for f in ack.frames] == [FrameType.CONNECT_ACK]
    audio, _rung = b_link.transmit(ack.frames, built_k=ack.built_k)
    return audio, b_link.capture_fs


def _initiator():
    """A fresh initiator (link, session) exactly as the station builds it, CONNECT already sent."""
    link, A = station.build(_args())
    A.start()
    assert link.k == ANCHOR_K
    return link, A


def _capture(audio: np.ndarray, fs: float):
    """A streaming capture of the reply on an identically-seeded channel (twins hear the same)."""
    ch = RadioChannel(fs, snr4k_db=14.0, cfo_hz=8.0, seed=5)
    ch.emit("responder", T_REPLY_S, audio)
    cursor = {"t": 0.0}
    cap = WallClockStreamingCapture(ch, "initiator", t0=0.0, now=lambda: cursor["t"])
    cap.advance = lambda dt: cursor.__setitem__("t", cursor["t"] + max(0.0, float(dt)))
    cap.start()
    return cap


def _signature(action: TurnAction):
    return ([(f.type, f.seq, bytes(f.payload), f.end_of_turn) for f in action.frames],
            action.built_k, round(float(action.listen_s), 9))


def test_streaming_dispatch_matches_the_station_across_the_block_boundary():
    """Streaming ``receive_window`` == ``capture_burst`` + the station's ``RxTurn.after_decode``.

    Three twins hear the identical reply. (R) drives the streaming receiver end to end. (S)
    takes the same decode through ``capture_burst`` and hands it to the STATION's post-decode
    body. (C) is the fails-before control: the old ``on_burst -> on_peer_report -> rechunk``
    order on the same decode. R and S must agree on everything the next key-down depends on;
    C must not — otherwise this operating point is not exercising the re-cut at all.
    """
    audio, fs = _connect_ack_audio()
    listen = TurnAction(frames=[], listen_s=8.0)

    # (R) the streaming receiver, end to end.
    link_r, sess_r = _initiator()
    rx_r = StreamingReceiver(link_r, sess_r)
    # The station's effective Doppler at this point: nothing measured yet, so the negotiated
    # operand, which before the peer is heard is our own declaration.
    rx_r.doppler = sess_r.negotiated_doppler_hz
    out = rx_r.receive_window(_capture(audio, fs), listen)

    # (S) capture only, then the station's own post-decode body.
    link_s, sess_s = _initiator()
    rx_s = StreamingReceiver(link_s, sess_s)
    burst = rx_s.capture_burst(_capture(audio, fs), listen, None)
    assert isinstance(burst, CapturedBurst)
    # capture_burst leaves the session alone: still waiting on the CONNECT_ACK it just decoded.
    assert sess_s.state.name == "CONNECTING" and not sess_s.heard_from_peer
    assert [f.type for f in burst.heard if f is not None] == [FrameType.CONNECT_ACK]
    assert burst.burst_end_reason == "end_of_turn"
    assert burst.decoded_end_elapsed_s is not None          # the burst end comes from its frames now
    burst_end = T_REPLY_S + audio.size / fs
    assert burst.decoded_end_elapsed_s <= burst.elapsed_at_stop_s
    assert abs(burst.decoded_end_elapsed_s - burst_end) < 0.5, (
        f"carrier drop at {burst.carrier_drop_elapsed_s:.3f}s vs audio end {burst_end:.3f}s")
    rx_turn = station.RxTurn(link_s, sess_s, station.SessionLog(None, {}), verbose=False)
    act_s = rx_turn.after_decode(burst.heard, burst.meas, burst.used, keyed=True, n=1,
                                 slots=1, listen_s=listen.listen_s)

    # (C) the pre-fix order on the same decode.
    link_c, sess_c = _initiator()
    stale = sess_c.on_burst(burst.heard, burst.meas, sess_c.negotiated_doppler_hz)
    link_c.on_peer_report(sess_c.peer_snr_db, sess_c.peer_command)
    sess_c.rechunk(link_c.tx_k, link_c.tx_max_burst_frames, link_c.tx_frame_airtime_s)

    # The operating point really crosses the boundary.
    assert link_s.tx_rung == 0 and link_s.tx_k == RUNG0_K and link_s.tx_on_anchor_fs
    data_s = [f for f in act_s.frames if f.type is FrameType.DATA]
    assert data_s, "the first turn after CONNECT_ACK carries DATA"
    assert act_s.built_k == RUNG0_K, (
        f"station order cut the first DATA burst at {act_s.built_k}, want {RUNG0_K}")

    # Streaming == station, on everything the next key-down and the rate loop depend on.
    assert out.n_heard == 1 and out.burst_end_reason == "end_of_turn"
    assert _signature(out.next_action) == _signature(act_s)
    assert (link_r.tx_rung, link_r.tx_k) == (link_s.tx_rung, link_s.tx_k)
    assert sess_r.k == sess_s.k and sess_r.state is sess_s.state
    assert link_r.olla_offset_db == link_s.olla_offset_db
    # WS2.y: the feed bills RECEIVED bursts (decoded vs announced), not the sender's counters, and
    # the offset it leaves is what the session reports. A CONNECT_ACK is control: nothing billed.
    assert rx_r.feed == rx_turn.feed
    assert rx_r.feed.prev == (0, 0) and rx_r.feed.silent == 0
    assert sess_r.snr_report_offset_db == sess_s.snr_report_offset_db == link_s.olla_offset_db

    # The control has teeth: building before the re-cut leaves the burst at the anchor block.
    assert stale.built_k == ANCHOR_K and stale.built_k != act_s.built_k
