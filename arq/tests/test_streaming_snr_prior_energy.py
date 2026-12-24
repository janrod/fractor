"""Streaming receive: the reported SNR must not depend on where a prior burst's tail sits.

A streaming span keeps ``_snr_guard_s`` before a CFAR onset and, when the carrier tracker's energy
edge is earlier, starts at that edge minus its latency — so the span routinely opens on the tail of
the burst before. On air 2026-09-14 that produced 5 low SNR outliers of 214 reports, up to ~15 dB
under (``docs/bench_results/ws2_on_air_2026-09-14.md``, SSB-pair). The receiver-side fix bounds the
noise gap to the transmitter's guaranteed lead silence (``modem.snr.lead_noise_gap``).

Here a prior burst ends 0.5 s into the capture and the next burst's lead silence starts 0.00-0.09 s
later, swept across one 0.1 s poll in 10 ms steps, so every span/poll alignment is visited once
(``sim``). That is the window where the span reaches the tail: the energy anchor backs off by the
tracker latency (0.32 s) and the span keeps a further 0.3 s guard, 0.62 s in front of the preamble
against a 0.30 s lead. Measured on the unfixed receiver (+17 dB@4k, seed 3): a gap of 0.00 / 0.05 /
0.10 s reported +2.1 / +2.7 / +3.8 dB, 0.15 s +14.8 dB, and 0.20 s or more read correctly (+16.5 to
+16.8). With the bound every gap reads +16.7 to +16.8 dB.
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.streaming_rx import StreamingReceiver
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
from radio.streaming import MockStreamingCapture, ScriptedEmission
from radio.tnc import make_hf_channel
from scripts.run_station_sim import snr_tolerance_db


@pytest.fixture(autouse=True)
def _uncapped_anchor(monkeypatch):
    """These fixtures feed multi-frame rung-3 DATA bursts to a receiver whose session is still IDLE, a shortcut no
    deployed station sees (DATA arrives in CONNECTED windows). R-anchor's slot cap (default 2 since 2026-10-21) applies
    to idle and control windows, so the shortcut needs the uncapped anchor pass these tests were written against."""
    monkeypatch.setattr(AdaptiveLink, "anchor_slot_cap", None)

TRUE_SNR4K_DB = 17.0          # the on-air case: true ~+17.3 dB, reported as low as +3.6
PRIOR_END_S = 0.5
POLL_S = 0.1
PHASES_S = [round(0.01 * k, 2) for k in range(int(round(POLL_S / 0.01)))]   # tail end -> lead start


def _burst(link: AdaptiveLink, seq0: int, n: int) -> np.ndarray:
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=seq0 + i, payload=bytes([i + 1]) * 8,
                    end_of_turn=(i == n - 1)) for i in range(n)]
    audio, _rung = link.transmit(frames, built_k=link.link(link.anchor).k)
    return np.asarray(audio, dtype=float)


@pytest.mark.parametrize("gap_s", PHASES_S)
def test_streaming_report_is_in_tolerance_at_every_onset_phase(gap_s):
    tx = AdaptiveLink()
    fs = tx.capture_fs
    # The prior is a 4-frame burst (1.8 s at the anchor) so its last 0.5 s is a TAIL -- payload
    # symbols, no preamble -- as on air, rather than a whole decodable frame.
    prior = _burst(tx, 100, 4)
    nz = np.flatnonzero(prior)
    prior_active = prior[nz[0]:nz[-1] + 1]
    tail = prior_active[-int(round(PRIOR_END_S * fs)):]
    burst = _burst(tx, 1, 3)
    x = np.concatenate([tail, np.zeros(int(round(gap_s * fs))), burst, np.zeros(int(fs))])
    y = make_hf_channel(fs, cfo_hz=8.0, snr4k_db=TRUE_SNR4K_DB, seed=3)(x)

    link = AdaptiveLink()
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = StreamingReceiver(link, sess, poll_s=POLL_S)
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(0.0, y)], duration_s=y.size / fs)
    cap.start()
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    got = rx.capture_burst(cap, TurnAction(frames=[], listen_s=y.size / fs - 0.5))

    seqs = sorted(f.seq for f in got.heard if f is not None)
    assert {1, 2, 3} <= set(seqs), f"gap {gap_s}: the burst must decode (heard seqs {seqs})"
    tol = snr_tolerance_db(TRUE_SNR4K_DB)
    assert np.isfinite(got.meas) and abs(got.meas - TRUE_SNR4K_DB) <= tol, (
        f"gap {gap_s} s (span anchor {got.onset.span_anchor}, start {got.onset.span_start}): "
        f"reported {got.meas:+.2f} dB vs true {TRUE_SNR4K_DB:+.1f} dB@4k, tolerance {tol:.2f}")
