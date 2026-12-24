"""Streaming receive: a window that opens with the burst already on air reports the in-burst SNR, not the gap's.

On air 2026-09-15 (megatest block E, ``SSB-pair``) the IC-7300 responder's first CONNECT after an
idle window resolved at its ceiling was captured by a window whose span started at sample 0 with
only 7 ms / 27 ms of audio before the preamble; the gap report read ~+8 dB high. The gap estimator
returns NaN below ``modem.snr.min_report_gap_samples``; until 2026-11-23 the window then reported NaN
and the ON_BURST SNR CONTRACT (``arq/turn.py``) kept the last real measurement on the wire.

Since the coherent in-burst fallback (owner 2026-11-23, ``prd_coherent_inburst_snr_2026-11-23.md``
section 4.2, ``AdaptiveLink._window_snr``) a window whose gap the rule withheld reports its first
CRC-valid frame's in-burst value, which needs no gap. Here a responder session first hears a CONNECT
with its full lead (+17 dB@4k, a real report), then a window whose capture opens ``lead_ms`` before a
DATA burst at +25 dB@4k: the frames decode, the window has no gap (span start 0), its report is the
in-burst value near +25, and the stored report and the wire move to it (``sim``). Whether the fallback
stays is the owner's call (S6 fired on its tails); this pins what the branch ships.
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame, FrameType, dequantize_snr
from arq.link import AdaptiveLink, absorb_window
from arq.streaming_rx import StreamingReceiver
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
from radio.streaming import MockStreamingCapture, ScriptedEmission
from radio.tnc import make_hf_channel
from scripts.run_station_sim import snr_tolerance_db

SID = 42
FIRST_SNR4K_DB = 17.0
SECOND_SNR4K_DB = 25.0
POLL_S = 0.1


def _burst(link: AdaptiveLink, frames: list[Frame]) -> np.ndarray:
    audio, _rung = link.transmit(frames, built_k=link.link(link.anchor).k)
    return np.asarray(audio, dtype=float)


def _capture(rx: StreamingReceiver, y: np.ndarray, fs: float):
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(0.0, y)], duration_s=y.size / fs)
    cap.start()
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    return rx.capture_burst(cap, TurnAction(frames=[], listen_s=y.size / fs - 0.5))


@pytest.mark.parametrize("lead_ms", [5, 25, 50])
def test_window_opening_on_the_burst_reports_the_inburst_value_not_the_gap(lead_ms):
    tx = AdaptiveLink()
    fs = tx.capture_fs
    link = AdaptiveLink()
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=SID, k=link.k, config=cfg)
    rx = StreamingReceiver(link, sess, poll_s=POLL_S)

    # Window 1: a CONNECT with the transmitter's full 0.30 s lead and 1 s of trailing audio.
    connect = _burst(tx, [Frame(type=FrameType.CONNECT, session_id=SID, end_of_turn=True)])
    y1 = make_hf_channel(fs, cfo_hz=8.0, snr4k_db=FIRST_SNR4K_DB, seed=3)(
        np.concatenate([np.zeros(int(0.5 * fs)), connect, np.zeros(int(fs))]))
    got1 = _capture(rx, y1, fs)
    assert any(f is not None and f.type == FrameType.CONNECT for f in got1.heard)
    assert abs(got1.meas - FIRST_SNR4K_DB) <= snr_tolerance_db(FIRST_SNR4K_DB), got1.meas
    absorb_window(link, sess, got1.heard, got1.meas, None, None)
    first_report = sess._last_snr
    assert np.isfinite(first_report)

    # Window 2: the capture opens `lead_ms` before a 3-frame DATA burst (span start 0).
    data = [Frame(type=FrameType.DATA, session_id=SID, seq=i, payload=bytes([i + 1]) * 8,
                  end_of_turn=(i == 2)) for i in range(3)]
    burst = _burst(tx, data)
    active = burst[np.flatnonzero(burst)[0]:]
    x2 = np.concatenate([np.zeros(int(round(lead_ms / 1000.0 * fs))), active, np.zeros(int(fs))])
    y2 = make_hf_channel(fs, cfo_hz=8.0, snr4k_db=SECOND_SNR4K_DB, seed=4)(x2)
    got2 = _capture(rx, y2, fs)

    seqs = sorted(f.seq for f in got2.heard if f is not None and f.type == FrameType.DATA)
    assert seqs == [0, 1, 2], f"{lead_ms} ms: the burst must still decode (heard {seqs})"
    assert got2.onset.span_start == 0, got2.onset
    assert np.isfinite(got2.meas) and abs(got2.meas - SECOND_SNR4K_DB) <= snr_tolerance_db(SECOND_SNR4K_DB), (
        f"capture opened {lead_ms} ms before the burst: no noise gap, so the in-burst value "
        f"(reported {got2.meas:+.2f} dB@4k against {SECOND_SNR4K_DB:+.1f})")

    action = absorb_window(link, sess, got2.heard, got2.meas, None, None)
    assert sess._last_snr != first_report, "the in-burst report must replace the stored one"
    wire = [f for f in action.frames if f is not None] or [sess._frame(FrameType.ACK, end_of_turn=True)]
    for f in wire:
        assert abs(dequantize_snr(f.snr_q) - got2.meas) <= 0.5, (
            f"{f.type.name} carries {dequantize_snr(f.snr_q)} on the wire, not this window's "
            f"in-burst report {got2.meas:+.2f}")
