"""Tests for the HackRF modem backend (radio.hackrf.HackRFRadio) and audio↔IQ bridge."""

from __future__ import annotations

import numpy as np
import pytest

from radio.hackrf import HackRFRadio, MockHackRFRunner, TxArmError, TxInterlock
from radio.hackrf_iq import audio_to_iq, iq_to_audio


def _const_phase_awgn(phase: float = 0.9, sigma: float = 0.003, seed: int = 2):
    """A benign air channel: a constant carrier phase + a little AWGN (a clean link)."""
    def chan(c: np.ndarray) -> np.ndarray:
        rng = np.random.default_rng(seed)
        return c * np.exp(1j * phase) + sigma * (
            rng.standard_normal(c.size) + 1j * rng.standard_normal(c.size))
    return chan


# --- the audio↔IQ bridge ---------------------------------------------------- #
def test_audio_iq_roundtrip_recovers_through_arbitrary_phase():
    fs, srate, iff = 8000.0, 64000.0, 3000.0
    t = np.arange(int(0.05 * fs)) / fs
    audio = np.sin(2 * np.pi * 1500 * t) + 0.4 * np.sin(2 * np.pi * 2300 * t)
    from radio.hackrf_iq import complex_to_iq_bytes, iq_bytes_to_complex
    iq = audio_to_iq(audio, fs, srate, iff)
    c = iq_bytes_to_complex(iq) * np.exp(1j * 2.1)  # arbitrary channel phase
    rx = iq_to_audio(complex_to_iq_bytes(c), srate, fs, iff)
    n = min(audio.size, rx.size)
    corr = np.corrcoef(audio[100:n - 100], rx[100:n - 100])[0, 1]
    assert abs(corr) > 0.99  # phase-aligned recovery, no null


def test_empty_iq_to_audio_is_empty():
    assert iq_to_audio(b"", 2_000_000, 8000, 100_000).size == 0


# --- the backend as an AudioDevice ------------------------------------------ #
def test_play_record_loopback_recovers_audio():
    lock = TxInterlock()
    lock.arm_radiated(2.45e9, 2.0)
    radio = HackRFRadio(sample_rate=64000, if_offset_hz=5000, interlock=lock,
                        runner=MockHackRFRunner(_const_phase_awgn()))
    fs = 8000.0
    t = np.arange(int(0.05 * fs)) / fs
    audio = np.sin(2 * np.pi * 1500 * t)
    radio.play(audio, fs)
    rx = radio.record(audio.size / fs + 0.01, fs)
    n = min(audio.size, rx.size)
    assert abs(np.corrcoef(audio[100:n - 100], rx[100:n - 100])[0, 1]) > 0.99


def test_disarmed_radio_refuses_to_transmit():
    radio = HackRFRadio(interlock=TxInterlock(), runner=MockHackRFRunner())
    with pytest.raises(TxArmError):
        radio.play(np.zeros(100), 8000.0)


def test_no_interlock_transmits_freely():
    # Without an interlock attached, play is ungated (the caller owns safety) — useful
    # for a bare bring-up, but the station wiring attaches one.
    radio = HackRFRadio(runner=MockHackRFRunner())
    radio.play(np.zeros(100), 8000.0)  # no raise


def test_tx_command_uses_min_gain_and_amp_off_by_default():
    seen = {}

    def spy(args, **kw):
        seen["args"] = args
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    radio = HackRFRadio(runner=spy, center_freq_hz=2.45e9, sample_rate=2_000_000)
    radio.play(np.zeros(100), 8000.0)
    a = seen["args"]
    assert "-x" in a and a[a.index("-x") + 1] == "0"   # min TX gain
    assert "-a" in a and a[a.index("-a") + 1] == "0"   # amp off
    assert a[a.index("-f") + 1] == "2450000000"


def test_serial_selects_the_unit():
    seen = {}

    def spy(args, **kw):
        seen["args"] = args
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    HackRFRadio(runner=spy, serial="abc123").play(np.zeros(50), 8000.0)
    assert "-d" in seen["args"] and seen["args"][seen["args"].index("-d") + 1] == "abc123"


def test_run_raises_on_transfer_failure():
    def fail(args, **kw):
        return type("R", (), {"returncode": 1, "stdout": "", "stderr": "usb error"})()

    with pytest.raises(RuntimeError, match="usb error"):
        HackRFRadio(runner=fail).play(np.zeros(50), 8000.0)


# --- end to end: a real robust-rung frame over the simulated RF link --------- #
def test_robust_frame_decodes_over_hackrf_loopback():
    from arq.phy import RungLink

    # Rung 4, the establish rung: one 8.6 s self-acquiring frame, cheap for a unit test.
    phy = RungLink(4)
    fs = phy.fs
    radio = HackRFRadio(sample_rate=4 * fs, if_offset_hz=0.9 * fs,
                        runner=MockHackRFRunner(_const_phase_awgn(phase=0.7)))
    rng = np.random.default_rng(1)
    msg = rng.integers(0, 2, phy.k)

    tx = phy.transmit_burst([msg])
    radio.play(tx, fs)
    rx_audio = radio.record((tx.size / fs) + 0.05, fs)
    results, info = phy.receive_burst(rx_audio, 1)
    assert np.array_equal(results[0].bits, msg)   # bit-exact over the RF loopback
    assert abs(info.cfo_hz) < 5.0             # shared clock → ~0 CFO
