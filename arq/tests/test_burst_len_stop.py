"""Decode-speed: slots past the burst's announced ``burst_len`` are not decoded (`passband-sim`).

The listen window is sized for the longest burst, so a short burst leaves slots of noise that each
ran a failing turbo decode to its iteration limit. Every frame v4 carries ``burst_len``; once one
decodes, the slots beyond it hold no frame of ours. Decisions must be identical to decoding them.
"""
import numpy as np
import pytest

import arq.link as L
from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from channel_sim.awgn import add_snr4k_noise, tx_power

FS = 48000.0


def _window(n, snr_db, seed, rung=3, pad_s=3.0):
    tx = AdaptiveLink()
    link = tx.link(rung)
    frames = [Frame(type=FrameType.DATA, rate_idx=rung, session_id=7, seq=i, burst_len=n,
                    end_of_turn=(i == n - 1), payload=bytes(range(i, i + 60))) for i in range(n)]
    audio = link.transmit_burst([f.to_bits(link.k) for f in frames])
    pad = np.zeros(int(pad_s * FS))
    x = np.concatenate([pad, audio, pad])
    y, _ = add_snr4k_noise(x, tx_power(audio), snr_db, FS, rng=np.random.default_rng(seed))
    return y


def _receive(window, n_hint, stop, monkeypatch):
    monkeypatch.setattr(L, "_BURST_LEN_STOP", stop)
    rx = AdaptiveLink(frac_spaced=True, n_taps=12)
    span = window.size / FS
    heard, _, _ = rx.receive(window, n_hint, fs=FS,
                             slots_at=lambda r: rx.link(r).slots_in_span(span))
    return [None if h is None else (h.seq, h.payload) for h in heard]


@pytest.mark.parametrize("n,snr", [(2, 20.0), (2, -2.0), (3, 0.0)])
def test_stop_changes_no_decision(n, snr, monkeypatch):
    w = _window(n, snr, 11)
    on = _receive(w, n, True, monkeypatch)
    off = _receive(w, n, False, monkeypatch)
    assert on == off
    assert sum(x is not None for x in on) == n


def test_unannounced_or_unconverged_makes_no_claim():
    class R:
        converged = False
        message_bits = np.zeros(10, dtype=int)
    assert AdaptiveLink._burst_len_of(0, R()) is None
