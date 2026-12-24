"""Tests for the hardware layer's mocks and the transaction orchestration."""

from __future__ import annotations

import numpy as np
import pytest

from radio.hardware import (
    MockAudio,
    MockRig,
    SoundDeviceAudio,
    resample_rational,
    run_transaction,
)


def test_run_transaction_keys_around_play():
    rig = MockRig()
    dev = MockAudio()
    audio = np.ones(100)
    run_transaction(audio, 8000.0, rig, dev)
    # PTT on before play, off after; audio reached the device.
    assert rig.events == [("ptt", True), ("ptt", False)]
    assert np.array_equal(dev.last_played, audio)


def test_ptt_drops_even_if_play_raises():
    class Boom(MockAudio):
        def play(self, audio, fs):
            raise RuntimeError("device error")

    rig = MockRig()
    try:
        run_transaction(np.ones(10), 8000.0, rig, Boom())
    except RuntimeError:
        pass
    assert rig.events[-1] == ("ptt", False)  # unkeyed despite the error


def test_mock_record_applies_channel_to_played_audio():
    dev = MockAudio(channel=lambda a: 2.0 * a)
    rig = MockRig()
    # Ask for exactly what was played: the mock now honours the requested length, so a
    # longer window would (correctly) pad with silence and this assertion would be
    # about the padding rather than about the channel.
    rx = run_transaction(np.ones(50), 8000.0, rig, dev, record_seconds=50 / 8000.0)
    assert rx.size == 50
    assert np.allclose(rx, 2.0)  # the "echo" is the played audio through the channel


def test_mock_record_returns_preset_response():
    resp = np.arange(10.0)
    dev = MockAudio(response=resp)
    rx = run_transaction(np.ones(5), 8000.0, MockRig(), dev, record_seconds=0.01)
    assert np.array_equal(rx, resp)


# --------------------------------------------------------------------------- #
# 0.9 — MockAudio models the card: length and rate (build_spec D-9)
# --------------------------------------------------------------------------- #
def test_mock_record_honours_seconds_and_fs():
    """A recording is exactly as long as you asked for, padded with silence.

    The old mock returned the whole played burst whatever the caller asked, so a
    station that asked for a window shorter than its own frame still decoded here and
    would have truncated on air."""
    dev = MockAudio()
    dev.play(np.ones(50), 8000.0)
    rx = dev.record(0.01, 8000.0)
    assert rx.size == 80
    assert np.allclose(rx[:50], 1.0) and np.allclose(rx[50:], 0.0)


def test_mock_record_truncates_a_short_window():
    """The half with real detection power: asking for less than was played must cut."""
    dev = MockAudio()
    dev.play(np.ones(8000), 8000.0)
    assert dev.record(0.5, 8000.0).size == 4000


def test_mock_record_models_the_card_rate():
    """`device_fs` makes the mock a 48 kHz codec, like the one on the bench.

    Why it matters (D-9): with the ladder spanning two rates, a dry run plays a 4 kHz
    crawl burst and a 48 kHz coherent burst through the *same* channel object. Modelling
    the card puts both at the card's rate, which is what real hardware does — and
    without it a channel built at one rate mis-scales the noise and the CFO for the
    other family."""
    dev = MockAudio(device_fs=48000.0)
    fs_in, secs, f0 = 4000.0, 0.5, 300.0
    t = np.arange(int(fs_in * secs)) / fs_in
    dev.play(np.sin(2 * np.pi * f0 * t), fs_in)
    assert dev.last_played.size == int(round(fs_in * secs)) * 12    # resampled up

    wide = dev.record(secs, 48000.0)
    assert wide.size == int(round(secs * 48000.0))
    assert _peak_hz(wide, 48000.0) == pytest.approx(f0, abs=5.0)

    dev.play(np.sin(2 * np.pi * f0 * t), fs_in)
    narrow = dev.record(secs, fs_in)                                # 4000 -> 48000 -> 4000
    assert narrow.size == int(round(secs * fs_in))
    assert _peak_hz(narrow, fs_in) == pytest.approx(f0, abs=5.0)
    # and the round trip is not just the right frequency, it is the same waveform
    assert np.corrcoef(narrow[200:-200], np.sin(2 * np.pi * f0 * t)[200:-200])[0, 1] > 0.99


def _peak_hz(x: np.ndarray, fs: float) -> float:
    spec = np.abs(np.fft.rfft(x))
    return float(np.fft.rfftfreq(x.size, 1.0 / fs)[int(np.argmax(spec))])


def test_mock_audio_records_the_played_rate():
    dev = MockAudio()
    assert dev.last_played_fs is None
    dev.play(np.ones(10), 4000.0)
    assert dev.last_played_fs == 4000.0


def test_mock_audio_default_device_fs_is_the_identity():
    """Existing 8 kHz callers must stay on the path they were written for."""
    dev = MockAudio()
    x = np.arange(64.0)
    dev.play(x, 8000.0)
    assert np.array_equal(dev.last_played, x)


def test_resample_rational_is_identity_at_equal_rates():
    x = np.arange(16.0)
    assert np.array_equal(resample_rational(x, 8000.0, 8000.0), x)
    assert resample_rational(x, 4000.0, 48000.0).size == 16 * 12


def test_resample_delegation_keeps_the_staticmethod_behaviour():
    """`SoundDeviceAudio._resample` kept its name and behaviour when the function moved
    to module level — it has callers in this repo (`cross_play_record`, `TwoCardLink`,
    `test_soundcard.py`) and in `docs/bench_results/`. The cross-module twin test
    against `arq.phy.resample_rational` (`test_resample_rational_matches_the_hardware_
    resampler`) is Lane A's and lands beside this one."""
    x = np.random.default_rng(0).standard_normal(400)
    for a, b in ((4000.0, 48000.0), (48000.0, 4000.0), (8000.0, 8000.0)):
        assert np.array_equal(SoundDeviceAudio._resample(x, a, b),
                              resample_rational(x, a, b))


# --------------------------------------------------------------------------- #
# 0.5 — over/underrun flags (todo 0.5)
# --------------------------------------------------------------------------- #
class _Flags:
    """Stands in for PortAudio's CallbackFlags without needing PortAudio."""

    def __init__(self, **kw) -> None:
        for name in ("input_underflow", "input_overflow",
                     "output_underflow", "output_overflow", "priming_output"):
            setattr(self, name, kw.get(name, False))

    def __bool__(self) -> bool:
        return any(getattr(self, n) for n in
                   ("input_underflow", "input_overflow", "output_underflow",
                    "output_overflow", "priming_output"))


class _StubSd:
    """A `sounddevice` stand-in: records the calls and returns canned flags."""

    def __init__(self, status) -> None:
        self.status = status
        self.default = type("D", (), {"device": None})()

    def play(self, data, rate):
        self.played = (np.asarray(data), rate)

    def rec(self, n, samplerate, channels, dtype):
        return np.zeros((n, 1), dtype="float32")

    def wait(self):
        return self.status


def _stubbed(status) -> SoundDeviceAudio:
    dev = SoundDeviceAudio(device_fs=8000.0)
    dev._sd = lambda: _StubSd(status)          # type: ignore[method-assign]
    return dev


def test_soundcard_surfaces_input_overflow():
    """A capture that dropped samples used to look exactly like a clean one, so a
    failed decode had no attributable cause."""
    dev = _stubbed(_Flags(input_overflow=True))
    dev.record(0.01, 8000.0)
    assert dev.xruns == 1
    assert dev.status_dict() == {"input_overflow": True}


def test_clean_capture_reports_no_xrun():
    dev = _stubbed(_Flags())
    dev.record(0.01, 8000.0)
    dev.play(np.zeros(80), 8000.0)
    assert dev.xruns == 0
    assert dev.status_dict() == {}


def test_priming_output_is_not_counted_as_an_xrun():
    """Normal stream start-up. Counting it would make every session look degraded."""
    dev = _stubbed(_Flags(priming_output=True))
    dev.play(np.zeros(80), 8000.0)
    assert dev.xruns == 0
    assert dev.status_dict() == {"priming_output": True}


def test_soundcard_surfaces_a_real_callbackflags():
    """Against the genuine PortAudio type, so the getattr-based reader is not merely
    consistent with our own stub. paInputOverflow == 2."""
    sd = pytest.importorskip("sounddevice")
    dev = _stubbed(sd.CallbackFlags(2))
    dev.record(0.01, 8000.0)
    assert dev.xruns == 1
    assert dev.status_dict() == {"input_overflow": True}


def test_xruns_counts_calls_not_dropped_blocks():
    """The contract, pinned: a flag means "at least one over/underrun of this kind
    somewhere in this call" — never a count and never a position. PortAudio
    OR-accumulates the per-callback flags over the whole stream."""
    dev = _stubbed(_Flags(input_overflow=True))
    for _ in range(3):
        dev.record(0.01, 8000.0)
    assert dev.xruns == 3


def test_mock_audio_has_the_same_status_contract():
    """The station logs `dev.status_dict()` and `dev.xruns` unconditionally, so the
    mock must answer them — cleanly, since a mock never over/underruns."""
    dev = MockAudio()
    assert dev.status_dict() == {}
    assert dev.xruns == 0
    dev.play(np.ones(10), 8000.0)
    dev.record(0.001, 8000.0)
    assert dev.status_dict() == {} and dev.xruns == 0


def test_run_transaction_stamps_each_stage_in_order():
    """Turnaround instrument: key command, play, and release are each stamped, in order."""
    stamps: dict = {}
    run_transaction(np.ones(400), 8000.0, MockRig(), MockAudio(), stamps=stamps)
    order = ["ptt_on_start", "ptt_on_done", "play_done", "release_done"]
    assert all(k in stamps for k in order)
    assert [stamps[k] for k in order] == sorted(stamps[k] for k in order)
    assert stamps["release_verdict"] in ("confirmed", "assumed")


@pytest.mark.parametrize("underflow", [True, False])
def test_sd_play_records_its_output_underrun_flag(monkeypatch, underflow):
    """BACKLOG 2t: the IC-7300's playback runs on ``sd.play`` (not a duplex stream), and its underruns went unrecorded,
    so a slip mid-frame (s325, s334) could not be placed on the sending or the receiving side. ``sd.wait()``'s flags
    now land in ``last_play["out_xruns"]`` (a flag: at least one underrun in the call), as on the duplex path."""
    from types import SimpleNamespace

    class FakeSd:
        def play(self, data, rate):
            self.played = (len(data), rate)

        def wait(self):
            return SimpleNamespace(output_underflow=underflow, output_overflow=False, input_overflow=False,
                                   input_underflow=False, priming_output=False)

    fake = FakeSd()
    dev = SoundDeviceAudio(device_fs=8000.0)
    monkeypatch.setattr(SoundDeviceAudio, "_sd", lambda self: fake)
    dev.play(np.zeros(800), 8000.0)
    assert dev.last_play["path"] == "sd.play"
    assert dev.last_play["out_xruns"] == int(underflow)
