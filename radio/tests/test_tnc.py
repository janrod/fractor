"""Tests for the TNC: loopback, WAV round-trip, and the full mock-hardware flow."""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from radio.hardware import MockAudio, MockRig, run_transaction
from radio.tnc import Tnc, make_hf_channel
from radio.wav import read_wav


@pytest.fixture(scope="module")
def tnc_and_code():
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=20, alpha=0.8)
    turbo = TurboLink(code, il, dec, TurboLinkConfig(n_taps=8, n_turbo=6))
    ota = OTALink(turbo, PassbandModem(), OTALinkConfig(ls=16, m=16))
    return Tnc(ota, lead_silence_s=0.2), code


def test_transmit_is_keyed_real_audio(tnc_and_code):
    tnc, code = tnc_and_code
    audio, meta = tnc.transmit(np.zeros(code.k, dtype=int))
    assert np.isrealobj(audio)
    lead = int(round(tnc.lead_silence_s * tnc.audio_fs))
    assert np.allclose(audio[: lead - 1], 0.0)  # leading silence (keying gap)


@pytest.mark.slow
def test_loopback_noiseless_bit_exact(tnc_and_code):
    tnc, code = tnc_and_code
    msg = np.random.default_rng(1).integers(0, 2, code.k)
    res, info = tnc.loopback(msg)
    assert res.converged and np.array_equal(res.message_bits, msg)


@pytest.mark.slow
def test_loopback_through_hf_channel(tnc_and_code):
    tnc, code = tnc_and_code
    msg = np.random.default_rng(2).integers(0, 2, code.k)
    ch = make_hf_channel(tnc.audio_fs, cfo_hz=30.0, echo_ms=1.0, snr4k_db=8.0, seed=3)
    res, info = tnc.loopback(msg, ch)
    assert info.cfo_hz == pytest.approx(30.0, abs=1.5)
    assert res.converged and np.array_equal(res.message_bits, msg)
    assert info.snr4k_db == pytest.approx(8.0, abs=1.0)


@pytest.mark.slow
def test_wav_roundtrip_bit_exact(tnc_and_code, tmp_path):
    tnc, code = tnc_and_code
    msg = np.random.default_rng(4).integers(0, 2, code.k)
    p = tmp_path / "tx.wav"
    meta = tnc.to_wav(p, msg)
    _, fs = read_wav(p)
    assert fs == tnc.audio_fs
    res, info = tnc.from_wav(p, meta, true_message=msg)
    assert res.converged and np.array_equal(res.message_bits, msg)


@pytest.mark.slow
def test_full_mock_hardware_flow(tnc_and_code):
    # The whole contact through the hardware interface: build TX audio, key up /
    # play / key down, "record" the played audio through an HF channel, decode.
    tnc, code = tnc_and_code
    msg = np.random.default_rng(5).integers(0, 2, code.k)
    audio, meta = tnc.transmit(msg)
    ch = make_hf_channel(tnc.audio_fs, cfo_hz=-20.0, echo_ms=1.0, snr4k_db=8.0, seed=6)
    dev = MockAudio(channel=ch)
    rig = MockRig()
    # Ask for what was played plus slack: the burst is 86 800 samples = 1.808 s at
    # 48 kHz, and MockAudio now honours the requested window, so a flat 1.0 s would
    # truncate the frame to 55 % of itself (build_spec D-10).
    rx = run_transaction(audio, tnc.audio_fs, rig, dev,
                         record_seconds=audio.size / tnc.audio_fs + 0.2)
    assert rig.events == [("ptt", True), ("ptt", False)]
    res, info = tnc.receive(rx, meta, true_message=msg)
    assert res.converged and np.array_equal(res.message_bits, msg)


@pytest.mark.parametrize("echo_gain", [0.5, 0.9])
def test_make_hf_channel_snr_label_holds_with_an_echo(echo_gain):
    """The SNR label must be the realised SNR, echo or no echo (P1 D-15).

    ``make_hf_channel`` references the noise to the **transmit** power (the active,
    pre-channel samples), which is the convention the P1 consolidation put back
    everywhere. That leaves one loose end here: an un-normalised 2-ray filter
    ``[1, g]`` has power gain ``1 + g²``, a deterministic array gain the label did
    not know about — **+0.97 dB at g = 0.5 and +2.58 dB at g = 0.9**, so the channel
    ran that much easier than it said. Normalising the filter to unit energy
    (``h = [1, g]/sqrt(1+g²)``) makes it a unit-average-gain channel exactly as
    ``WattersonChannel(normalize_power=True)`` is, and label == realised without
    moving the power reference.

    Measured on white audio with a 1 ms echo at fs = 48 kHz, label +6 dB@4k.
    """
    from channel_sim.awgn import tx_power
    from channel_sim.profiles import measure_snr4k_real

    fs, label = 48000.0, 6.0
    rng = np.random.default_rng(21)
    audio = rng.standard_normal(int(0.5 * fs))
    clean = make_hf_channel(fs, echo_ms=1.0, echo_gain=echo_gain)(audio)
    noisy = make_hf_channel(fs, echo_ms=1.0, echo_gain=echo_gain,
                            snr4k_db=label, seed=3)(audio)
    noise = noisy - clean
    assert measure_snr4k_real(clean, noise, fs) == pytest.approx(label, abs=0.2)
    # ...and the echo neither adds nor removes average power (the fix itself).
    assert tx_power(clean) == pytest.approx(tx_power(audio), rel=0.02)
