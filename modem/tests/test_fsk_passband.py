"""Tests for the real-audio passband chain of the FSK floor mode."""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.fsk_floor import NoncoherentFSK
from modem.fsk_passband import FSKPassband
from modem.snr import estimate_snr4k_db


def _pb(m=8, fs=48000.0):
    return FSKPassband(NoncoherentFSK(baud=12.0, fs=fs, f0=700.0,
                                      tone_spacing=48.0, m=m))


def test_audio_is_real_unit_rms():
    # to_audio must produce a real signal at ~unit RMS (the √2 restores the power
    # a cosine loses versus the unit complex tone).
    pb = _pb()
    rng = np.random.default_rng(0)
    audio = pb.to_audio(rng.integers(0, 2, 600))
    assert np.isrealobj(audio)
    assert np.sqrt(np.mean(audio ** 2)) == pytest.approx(1.0, abs=0.02)


def test_noiseless_roundtrip_recovers_bits():
    # Real passband audio -> energy demod recovers the bits with (essentially) no
    # noise: the negative-frequency image is rejected by the complex correlation.
    pb = _pb()
    rng = np.random.default_rng(1)
    bits = rng.integers(0, 2, 600)  # multiple of 3 (8-FSK)
    audio = pb.to_audio(bits)
    y = audio + 1e-4 * rng.standard_normal(audio.size)
    llr = pb.from_audio(y, bits.size, noise_var=1e-8, soft="full")
    assert np.array_equal((llr < 0).astype(int), bits)


def test_snr4k_injection_reads_back():
    # The real-audio noise convention is the inverse of estimate_snr4k_db: inject
    # noise for a target SNR@4k, measure it back through the gap method (at a
    # usable SNR where the P−σ² subtraction is well-conditioned).
    pb = _pb(fs=12000.0)
    rng = np.random.default_rng(2)
    audio = pb.to_audio(rng.integers(0, 2, 1200))
    s = float(np.mean(audio ** 2))
    nv = pb.noise_var_for_snr4k(6.0, s)
    gap = 12000
    rec = np.concatenate([np.zeros(gap), audio]) + np.sqrt(nv) * rng.standard_normal(
        gap + audio.size
    )
    meas = estimate_snr4k_db(rec, slice(1000, gap - 1000),
                             slice(gap + pb.sps, gap + audio.size - pb.sps), pb.audio_fs)
    assert meas == pytest.approx(6.0, abs=0.5)


@pytest.mark.slow
def test_floor_decodes_through_real_audio():
    # The floor mode must still decode at a deep SNR@4kHz through the real-audio
    # chain (the passband step must not cost the floor). AWGN, 3 bps, −20 dB.
    pb = _pb(fs=8000.0)  # fs-invariant floor; low rate for test speed
    fsk = pb.fsk
    code = LDPCCode.from_802_11n("1/2")
    dec = BPDecoder(code.H, max_iter=50, alpha=0.8, method="sumproduct")
    rng = np.random.default_rng(7)
    R = 6
    m = rng.integers(0, 2, code.k)
    rep = np.repeat(code.encode(m).astype(int), R)
    il = Interleaver(rep.size, seed=99)
    tx = il.interleave(rep)
    faded = np.sqrt(2.0) * fsk.modulate(tx).real  # real passband audio (AWGN case)
    s = float(np.mean(faded ** 2))
    nv = pb.noise_var_for_snr4k(-20.0, s)
    y = faded + np.sqrt(nv) * rng.standard_normal(faded.size)
    llr = il.deinterleave(pb.from_audio(y, tx.size, nv, soft="full")).reshape(
        code.n, R
    ).sum(axis=1)
    out = dec.decode(llr)
    mb = np.asarray(code.message_bits(out.bits)).astype(int)
    assert np.array_equal(mb, m)  # BER 0 at −20 dB @ 4 kHz on AWGN, real audio
