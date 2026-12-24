"""SDR IQ -> modem passband audio (SSB demod) — offline validation of the RX front end."""
from __future__ import annotations

import numpy as np
from scipy.signal import hilbert, resample_poly

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from radio.sdr_rx import coarse_tune_hz, read_iq, sdr_iq_to_audio

AFS = 48000.0
SDR_FS = 192000.0


def _simulate_sdr(audio, dial_off, cfo, snr_db, seed=0):
    """What an SDR sees of a radio's USB transmission of ``audio``: the analytic signal at
    the SDR rate, offset by (dial + LO mismatch) from centre, plus AWGN."""
    an = hilbert(np.asarray(audio, dtype=float))
    up = resample_poly(an, int(SDR_FS), int(AFS))
    t = np.arange(up.size)
    iq = up * np.exp(2j * np.pi * (dial_off + cfo) * t / SDR_FS)
    rng = np.random.default_rng(seed)
    p = np.mean(np.abs(iq) ** 2)
    n0 = p / 10 ** (snr_db / 10)
    iq += np.sqrt(n0 / 2) * (rng.standard_normal(iq.size) + 1j * rng.standard_normal(iq.size))
    return iq


def test_usb_demod_recovers_audio():
    """Re(analytic) round-trips: sdr_iq_to_audio of a USB-modulated tone returns the tone."""
    t = np.arange(int(0.05 * AFS)) / AFS
    audio = np.cos(2 * np.pi * 1500.0 * t)  # a 1.5 kHz passband tone
    iq = _simulate_sdr(audio, dial_off=0.0, cfo=0.0, snr_db=60)
    rec = sdr_iq_to_audio(iq, SDR_FS, AFS, tune_hz=0.0, usb=True)
    m = min(rec.size, audio.size)
    # High correlation with the original passband audio (up to a constant scale).
    c = np.corrcoef(rec[:m], audio[:m])[0, 1]
    assert c > 0.99


def test_coarse_tune_finds_offset():
    # A band-filling signal (like the real modem passband ~300-2700 Hz), not a single tone
    # (which is ambiguous — many one-sided windows cover it).
    from scipy.signal import butter, filtfilt
    rng = np.random.default_rng(0)
    a = rng.standard_normal(int(0.2 * AFS))
    b, aa = butter(4, [300 / (AFS / 2), 2700 / (AFS / 2)], btype="band")
    audio = filtfilt(b, aa, a)
    iq = _simulate_sdr(audio, dial_off=1200.0, cfo=0.0, snr_db=40)
    est = coarse_tune_hz(iq, SDR_FS)
    assert abs(est - 1200.0) < 300.0  # within the modem's CFO capture range


def test_sdr_capture_decodes_modem_frame():
    """End-to-end: modem frame -> USB -> SDR IQ (dial offset + LO mismatch + noise) ->
    coarse tune -> sdr_iq_to_audio -> OTALink decode, bit-exact."""
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
    ota = OTALink(TurboLink(code, il, dec, TurboLinkConfig(n_taps=2, n_turbo=8, auto_taps=True)),
                  PassbandModem(), OTALinkConfig(ls=16, m=16))
    msg = np.random.default_rng(3).integers(0, 2, code.k)
    audio, meta = ota.transmit(msg)
    audio = np.concatenate([np.zeros(2000), np.asarray(audio, float), np.zeros(2000)])
    iq = _simulate_sdr(audio, dial_off=-800.0, cfo=-30.0, snr_db=18)
    est = coarse_tune_hz(iq, SDR_FS)
    rx = sdr_iq_to_audio(iq, SDR_FS, AFS, tune_hz=est, usb=True)
    res, _info = ota.receive(rx, meta, true_message=msg)
    assert np.array_equal(res.message_bits, msg)


def test_read_iq_formats(tmp_path):
    z = (np.arange(8) + 1j * np.arange(8)).astype(complex) / 8.0
    p = tmp_path / "x.cf32"
    np.stack([z.real, z.imag], axis=1).astype(np.float32).tofile(p)
    back = read_iq(str(p), "cf32")
    assert np.allclose(back, z, atol=1e-6)
