"""4f, listen before the first call (`docs/reference/prd_listen_before_call_2026-11-26.md`): the busy detector seeds a
cold floor from its warm-up's low percentile, the station's call gate defers a call whose listen never warmed, and the
listen hears the capture's history before the call. Numerical against the detector's own constants (Mercury's: 4 dB
over the floor, 0.3 s on-debounce) and closed-form levels (an in-band tone N dB over white noise)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from modem.channel_busy import ChannelBusyDetector
from radio.streaming import MockStreamingCapture, ScriptedEmission

STATION = Path(__file__).resolve().parents[1] / "stations" / "station_v0_03.py"
FS = 8000.0
BAND = (300.0, 2700.0)


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("station_v0_03_4f", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _noise(seconds: float, seed: int, std: float = 0.01) -> np.ndarray:
    return np.random.default_rng(seed).normal(0.0, std, int(round(seconds * FS)))


def _tone(seconds: float, amp: float, f: float = 1500.0) -> np.ndarray:
    t = np.arange(int(round(seconds * FS))) / FS
    return amp * np.sin(2 * np.pi * f * t)


def test_a_cold_floor_is_the_warm_up_s_low_percentile_not_its_first_poll():
    """An occupant keyed for the first 0.3 s of a cold detector's audio (a tone ~23 dB over the in-band noise) used to
    become the floor; the warm-up's 10th percentile is the noise, within 1 dB of a noise-only detector's floor, and
    the same occupant keying again later reads busy."""
    noise = _noise(3.0, seed=1)
    lead = noise.copy()
    lead[: int(0.3 * FS)] += _tone(0.3, amp=0.1)
    ref = ChannelBusyDetector(fs=FS, band_hz=BAND)
    ref.update(noise[: int(1.5 * FS)])
    det = ChannelBusyDetector(fs=FS, band_hz=BAND)
    det.update(lead[: int(1.5 * FS)])
    assert det.floor_db is not None and abs(det.floor_db - ref.floor_db) < 1.0
    later = _noise(2.0, seed=2)
    later[: int(1.0 * FS)] += _tone(1.0, amp=0.1)
    assert det.update(later[: int(1.0 * FS)]) is True


def test_the_call_gate_defers_a_cold_listen_until_the_detector_warms(st):
    """`_CallGate`: clear while the detector is warm and quiet; busy while a listen that heard audio left it cold; clear
    again once ``warmup_s`` of quiet has warmed it."""
    det = ChannelBusyDetector(fs=FS, band_hz=BAND)
    gate = st._CallGate(det)
    assert gate() is False                       # cold and never listened: A8 fails open
    gate.cold = True
    assert gate() is True
    det.update(_noise(2.0, seed=3))
    assert det.warm and gate() is False and gate.cold is False


def test_the_listen_hears_the_history_before_the_call(st):
    """A capture whose history holds 3 s of band noise warms a cold detector at once: no live audio is waited for,
    the call is clear."""
    cap = MockStreamingCapture(fs=FS, emissions=[ScriptedEmission(0.0, _noise(8.0, seed=4))], duration_s=8.0)
    det = ChannelBusyDetector(fs=FS, band_hz=BAND)
    gate = st._CallGate(det)
    logs = []
    rec = st._listen_before_call(cap, gate, lambda ev, **kw: logs.append((ev, kw)), max_s=3.0)
    assert rec["warm"] and not rec["cold_defers"] and not gate()
    assert rec["listened_s"] <= 3.0 + 1e-9 and logs[0][0] == "listen_before_call"


def _warm_busy_detector() -> ChannelBusyDetector:
    """A detector warmed on band noise, then latched BUSY by an in-band tone ~23 dB over it: the state a long-lived
    station's kept detector holds when its last session's last window heard the peer's closing CW ID."""
    det = ChannelBusyDetector(fs=FS, band_hz=BAND)
    det.update(_noise(2.0, seed=6))
    assert det.warm and det.busy is False
    det.update(_noise(1.0, seed=7) + _tone(1.0, amp=0.1))
    assert det.busy is True
    return det


def test_a_warm_detector_hears_the_history_so_a_stale_busy_clears(st):
    """BACKLOG 4d (bench 2026-12-06, a back-to-back dial 89.6 s to its first key-down): a warm detector latched BUSY
    while nothing fed it reads the capture's history before the call; 5 s of quiet releases it (``hang_s`` 1.5 s), so
    the call is clear and nothing live is waited for."""
    det = _warm_busy_detector()
    gate = st._CallGate(det)
    cap = MockStreamingCapture(fs=FS, emissions=[ScriptedEmission(0.0, _noise(8.0, seed=8))], duration_s=8.0)
    rec = st._listen_before_call(cap, gate, lambda ev, **kw: None, max_s=5.0)
    assert rec["warm_before"] is True and rec["busy"] is False and gate() is False
    assert 0.0 < rec["listened_s"] <= 5.0 + 1e-9


def test_a_warm_detector_still_hears_an_occupant_in_the_history(st):
    """The converse: the history the listen reads (the capture's first ``max_s`` here, the mock's lookback at its
    start) ends in an occupant, the same tone through its last 3 s, so the warm detector's verdict is BUSY and the call
    defers, as A8 does."""
    det = ChannelBusyDetector(fs=FS, band_hz=BAND)
    det.update(_noise(2.0, seed=9))
    assert det.warm and det.busy is False
    x = _noise(8.0, seed=10)
    x[int(2.0 * FS):int(5.0 * FS)] += _tone(3.0, amp=0.1)
    cap = MockStreamingCapture(fs=FS, emissions=[ScriptedEmission(0.0, x)], duration_s=8.0)
    gate = st._CallGate(det)
    rec = st._listen_before_call(cap, gate, lambda ev, **kw: None, max_s=5.0)
    assert rec["warm_before"] is True and rec["busy"] is True and gate() is True


def test_a_listen_that_never_warms_defers_the_call(st):
    """An occupant keyed through the whole bound (a continuous in-band tone over noise, then nothing quiet) leaves the
    detector without ``warmup_s`` of quiet only if its floor sits under the tone; a digital-silence capture (no audio
    the detector counts) fails open. Both clauses of 4f §3 item 2."""
    silent = MockStreamingCapture(fs=FS, emissions=[], duration_s=8.0)
    det = ChannelBusyDetector(fs=FS, band_hz=BAND)
    gate = st._CallGate(det)
    rec = st._listen_before_call(silent, gate, lambda ev, **kw: None, max_s=2.0)
    assert rec["cold_defers"] is False and gate() is False           # zeros are muted polls: fail open
    det2 = ChannelBusyDetector(fs=FS, band_hz=BAND, warmup_s=10.0)   # a bound shorter than the warm-up
    gate2 = st._CallGate(det2)
    cap2 = MockStreamingCapture(fs=FS, emissions=[ScriptedEmission(0.0, _noise(8.0, seed=5))], duration_s=8.0)
    rec2 = st._listen_before_call(cap2, gate2, lambda ev, **kw: None, max_s=2.0)
    assert rec2["cold_defers"] is True and gate2() is True


def test_the_peer_memory_trusts_only_a_fresh_strong_coherent_reading(st):
    """`_peer_path_says_coherent`: a coherent reading at or above +6 dB@4k under 30 min old says call coherent; an old
    one, a weak one, a robust-family one or an unknown peer says call robust."""
    now = 10_000.0
    store = {"JA2CALL": {"snr_db": 12.0, "family": "turbo", "t": now - 60.0},
             "OLD": {"snr_db": 12.0, "family": "turbo", "t": now - st.PEER_PATH_MAX_AGE_S - 1.0},
             "WEAK": {"snr_db": 3.0, "family": "turbo", "t": now},
             "DEEP": {"snr_db": 12.0, "family": "robust", "t": now}}
    assert st._peer_path_says_coherent(store, "ja2call", now)
    for target in ("OLD", "WEAK", "DEEP", "NOBODY", ""):
        assert not st._peer_path_says_coherent(store, target, now), target


def test_a_session_records_its_peer_s_last_reading(st):
    from types import SimpleNamespace
    store = {}
    st._peer_path_record(store, SimpleNamespace(peer_callsign="ja2call"), SimpleNamespace(_last_rx_rung=12, _last_rx_snr=9.5),
                         123.0)
    assert store == {"JA2CALL": {"snr_db": 9.5, "family": "turbo", "t": 123.0}}
    st._peer_path_record(store, SimpleNamespace(peer_callsign=""), SimpleNamespace(_last_rx_rung=12, _last_rx_snr=9.5), 1.0)
    assert list(store) == ["JA2CALL"]


def test_the_peer_s_closing_cw_id_reads_busy():
    """A caller's warm detector hears a peer's CW ID: the station's own ID at 20 WPM, 20 dB over the in-band noise,
    reads BUSY within its first 1.5 s (each 100 ms poll's mean stays above the threshold through the keying gaps).
    Falsifier 4's collisions were not this: the responder began its closing ID ~1.9 s after the caller's clear call."""
    from radio.station_id import render_cw
    det = ChannelBusyDetector(fs=FS, band_hz=BAND)
    det.update(_noise(1.5, seed=7))                       # warm on the floor first
    assert det.warm and not det.busy
    cw = render_cw("JA1CALL", FS, 700.0)
    cw = 0.1 * cw / max(1e-12, float(np.max(np.abs(cw))))
    x = _noise(cw.size / FS, seed=8) + cw
    hit = None
    for i in range(0, x.size, int(0.1 * FS)):
        if det.update(x[i:i + int(0.1 * FS)]):
            hit = i / FS
            break
    assert hit is not None and hit <= 1.5, hit
