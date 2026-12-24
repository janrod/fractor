"""Tests for the non-coherent FSK floor mode."""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.fsk_floor import NoncoherentFSK


def test_noiseless_llr_recovers_bits():
    # Non-coherent demod must recover the bits with (essentially) no noise; the
    # LLR sign convention is LLR > 0 => bit 0 (tone0).
    fsk = NoncoherentFSK(baud=50.0, fs=8000.0, f0=1200.0, tone_spacing=400.0)
    rng = np.random.default_rng(0)
    bits = rng.integers(0, 2, 500)
    x = fsk.modulate(bits)
    y = x + 1e-3 * (rng.standard_normal(x.size) + 1j * rng.standard_normal(x.size))
    llr = fsk.demodulate_llr(y, bits.size, noise_var=1e-6)
    recovered = (llr < 0).astype(int)  # LLR<0 => bit 1
    assert np.array_equal(recovered, bits)


def test_mary_bicm_roundtrips():
    # 8-FSK BICM: bits -> tones -> per-bit max-log LLRs must recover the bits with
    # (essentially) no noise, at 3 bits/symbol.
    fsk = NoncoherentFSK(m=8, baud=24.0, fs=8000.0, f0=900.0, tone_spacing=50.0)
    assert fsk.bits_per_symbol == 3
    rng = np.random.default_rng(0)
    bits = rng.integers(0, 2, 600)  # multiple of 3
    x = fsk.modulate(bits)
    y = x + 1e-3 * (rng.standard_normal(x.size) + 1j * rng.standard_normal(x.size))
    llr = fsk.demodulate_llr(y, bits.size, noise_var=1e-6)
    assert np.array_equal((llr < 0).astype(int), bits)


def test_full_log_bicm_roundtrips_high_m():
    # Full-log (log-sum-exp) BICM at 16-FSK must recover the bits noiselessly at
    # 4 bits/symbol and agree in sign with max-log. Full-log is the correct demod
    # for high M on the fading floor (avoids the max-over-noise-bins penalty).
    fsk = NoncoherentFSK(m=16, baud=12.0, fs=8000.0, f0=700.0, tone_spacing=48.0)
    assert fsk.bits_per_symbol == 4
    rng = np.random.default_rng(0)
    bits = rng.integers(0, 2, 800)  # multiple of 4
    x = fsk.modulate(bits)
    y = x + 1e-3 * (rng.standard_normal(x.size) + 1j * rng.standard_normal(x.size))
    llr_full = fsk.demodulate_llr(y, bits.size, noise_var=1e-6, soft="full")
    llr_max = fsk.demodulate_llr(y, bits.size, noise_var=1e-6, soft="maxlog")
    assert np.array_equal((llr_full < 0).astype(int), bits)
    assert np.array_equal((llr_full < 0).astype(int), (llr_max < 0).astype(int))
    with pytest.raises(ValueError):
        fsk.demodulate_llr(y, bits.size, noise_var=1e-6, soft="bogus")


def test_snr4k_calibration_roundtrips():
    # noise_var_for_snr4k inverts the SNR@4kHz convention: injecting that variance
    # yields the target measured SNR in the 4 kHz band.
    fsk = NoncoherentFSK()
    sp = 1.0
    nv = fsk.noise_var_for_snr4k(-18.0, sp)
    # measured SNR@4k = sp / (N0 * 4000), N0 = nv / fs
    n0 = nv / fsk.fs
    snr4k = 10 * np.log10(sp / (n0 * 4000.0))
    assert snr4k == pytest.approx(-18.0, abs=1e-6)


def test_floor_decodes_deep_snr_awgn():
    # The floor mode must decode at a deep SNR@4kHz on AWGN (the sensitivity the
    # coherent turbo loop cannot reach): BER 0 at −16 dB @ 4 kHz.
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=40, alpha=0.8)
    fsk = NoncoherentFSK(baud=12.0, fs=8000.0, f0=1200.0, tone_spacing=400.0)
    rng = np.random.default_rng(7)
    m = rng.integers(0, 2, code.k)
    cw = il.interleave(code.encode(m)).astype(int)
    x = fsk.modulate(cw)
    nv = fsk.noise_var_for_snr4k(-16.0, float(np.mean(np.abs(x) ** 2)))
    y = x + np.sqrt(nv / 2) * (rng.standard_normal(x.size) + 1j * rng.standard_normal(x.size))
    out = dec.decode(il.deinterleave(fsk.demodulate_llr(y, cw.size, nv)))
    mb = np.asarray(code.message_bits(out.bits)).astype(int)
    assert np.array_equal(mb, m)


@pytest.mark.slow
def test_floor_reaches_minus20_on_flutter():
    # The headline: the non-coherent floor mode + R=4 interleaved repetition
    # decodes at −20 dB SNR@4kHz through 10 Hz flutter over 8.8 ms delay.
    from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap

    code = LDPCCode.from_802_11n("1/2")
    dec = BPDecoder(code.H, max_iter=40, alpha=0.8)
    fsk = NoncoherentFSK(baud=12.0, fs=8000.0, f0=1200.0, tone_spacing=400.0)
    prof = ChannelProfile("p88", (WattersonTap(0.0, 0.0, 10.0),
                                   WattersonTap(8.8e-3, 0.0, 10.0)))
    rng = np.random.default_rng(7)
    R = 4
    errs = 0
    for _ in range(3):
        m = rng.integers(0, 2, code.k)
        rep = np.repeat(code.encode(m).astype(int), R)
        il = Interleaver(rep.size, seed=99)
        x = fsk.modulate(il.interleave(rep))
        faded = WattersonChannel(prof, fs=fsk.fs, rng=rng).apply(x)
        nv = fsk.noise_var_for_snr4k(-20.0, float(np.mean(np.abs(faded) ** 2)))
        y = faded + np.sqrt(nv / 2) * (
            rng.standard_normal(x.size) + 1j * rng.standard_normal(x.size)
        )
        llr = il.deinterleave(fsk.demodulate_llr(y, il.interleave(rep).size, nv))
        out = dec.decode(llr.reshape(code.n, R).sum(axis=1))
        mb = np.asarray(code.message_bits(out.bits)).astype(int)
        errs += int(np.sum(mb != m))
    assert errs == 0  # BER 0 at −20 dB @ 4 kHz on 10 Hz flutter


def test_frequency_hopping_roundtrips_and_backward_compatible():
    # n_hops=1 is the classic fixed-tone modem; hopping still round-trips on a clean
    # channel (TX and RX share the PN hop pattern from the seed).
    bits = np.random.default_rng(0).integers(0, 2, 400)
    plain = NoncoherentFSK(m=2, baud=100.0, fs=8000.0, f0=500.0, tone_spacing=200.0)
    hop = NoncoherentFSK(m=2, baud=100.0, fs=8000.0, f0=500.0, tone_spacing=200.0,
                         n_hops=4, hop_step=700.0)
    for f in (plain, hop):
        dec = (f.demodulate_llr(f.modulate(bits), bits.size, 1e-6) < 0).astype(int)
        assert np.array_equal(dec, bits)
    # hopping widens the occupied band (bands are spread in frequency)
    assert hop.occupied_bw_hz() > plain.occupied_bw_hz()


def test_hopping_needs_matching_seed():
    # A receiver with the wrong hop pattern cannot de-hop -> decoding fails: the hop
    # pattern is shared secret framing, not free.
    bits = np.random.default_rng(1).integers(0, 2, 200)
    tx = NoncoherentFSK(m=2, baud=100.0, fs=8000.0, f0=500.0, tone_spacing=200.0,
                        n_hops=4, hop_step=700.0, hop_seed=1)
    rx_wrong = NoncoherentFSK(m=2, baud=100.0, fs=8000.0, f0=500.0, tone_spacing=200.0,
                              n_hops=4, hop_step=700.0, hop_seed=999)
    dec = (rx_wrong.demodulate_llr(tx.modulate(bits), bits.size, 1e-6) < 0).astype(int)
    assert not np.array_equal(dec, bits)


def test_fsk_floor_noise_var_matches_snr4k_helper():
    """The floor mode's own 4 kHz conversion must equal the shared one.

    ``modem`` may not import ``channel_sim`` in production (the stack rule is
    one-directional: ``channel_sim`` → ``fec``/``modem``), so
    :meth:`NoncoherentFSK.noise_var_for_snr4k` keeps its own copy of the
    convention. A *test* may cross the boundary, and this is the assertion that
    stops the copy drifting — the R3 defect class is two implementations of one
    convention with no test between them (CLAUDE.md, "the model and the
    implementation must assert against each other").

    ``signal_power · (fs/4000) / 10^(snr/10)`` is
    ``snr4k_noise_var(..., band="complex")`` term for term: the floor mode's
    signal is complex baseband at ``fs``.
    """
    from channel_sim.awgn import snr4k_noise_var

    for fs in (2400.0, 8000.0, 48000.0):
        fsk = NoncoherentFSK(baud=12.0, fs=fs, f0=1200.0, tone_spacing=100.0)
        for snr4k_db in (-30.0, -20.0, -8.0, 0.0, 6.0):
            for sig_p in (1e-3, 1.0, 4.25):
                assert fsk.noise_var_for_snr4k(snr4k_db, sig_p) == pytest.approx(
                    snr4k_noise_var(sig_p, snr4k_db, fs, band="complex"), rel=1e-12
                )


# --- decision-directed coherent detection (B(ii), 2026-10-12) -------------------------------

def _rung21_fsk() -> NoncoherentFSK:
    return NoncoherentFSK(baud=100.0, fs=4000.0, f0=300.0, tone_spacing=100.0, m=8)


def test_dd_channel_recovers_a_two_path_channel_across_the_comb_exactly():
    """Noise-free, a static two-path channel (0 and 1 ms, the `moderate` delays) observed only on
    each symbol's decided tone is recovered on EVERY tone. The model spans the delays, and every
    tone appears in each window."""
    fsk = _rung21_fsk()
    rng = np.random.default_rng(5)
    g0, g1 = 0.8 * np.exp(0.3j), 0.6 * np.exp(-1.1j)
    h_true = g0 + g1 * np.exp(-2j * np.pi * fsk.tone_hz * 1e-3)                 # (M,)
    tones = rng.integers(0, fsk.m, 400)
    r = np.zeros((tones.size, fsk.m), complex)
    r[np.arange(tones.size), tones] = h_true[tones]
    h = fsk.dd_channel(r, tones, np.arange(-1.0, 2.51, 0.5) * 1e-3, window_s=1.0, ridge=1e-9)
    assert np.max(np.abs(h[40:-40] - h_true[None, :])) < 1e-4


def test_dd_channel_window_is_a_box_average_of_a_rotating_channel():
    """With one delay tap the fit is a box average over the window, so a channel turning at
    0.5 Hz (the `moderate` Doppler scale) comes back as ``h(t)`` times the box's Dirichlet kernel
    ``sin(pi f N T) / (N sin(pi f T))`` over its ``N`` symbols (``~ sinc(f N T)``). That is the
    closed form the window length trades against noise."""
    fsk = _rung21_fsk()
    tones = np.random.default_rng(6).integers(0, fsk.m, 600)
    t = np.arange(tones.size) / fsk.effective_baud
    f, window_s = 0.5, 0.3
    h_true = np.exp(2j * np.pi * f * t)[:, None] * np.ones((1, fsk.m))
    r = np.zeros_like(h_true)
    r[np.arange(tones.size), tones] = h_true[np.arange(tones.size), tones]
    h = fsk.dd_channel(r, tones, np.array([0.0]), window_s=window_s, ridge=0.0)
    half = int(round(window_s * fsk.effective_baud / 2))
    n, T = 2 * half + 1, 1.0 / fsk.effective_baud
    want = h_true * np.sin(np.pi * f * n * T) / (n * np.sin(np.pi * f * T))
    assert np.max(np.abs(h - want)[half:-half]) < 1e-6


def test_coherent_llr_is_the_closed_form_for_binary_fsk():
    """M = 2: the bit LLR is the difference of the two tones' Gaussian log-likelihoods."""
    fsk = NoncoherentFSK(baud=50.0, fs=4000.0, f0=300.0, tone_spacing=120.0, m=2)
    rng = np.random.default_rng(7)
    r = rng.standard_normal((50, 2)) + 1j * rng.standard_normal((50, 2))
    h = rng.standard_normal((50, 2)) + 1j * rng.standard_normal((50, 2))
    n0 = 0.7
    m = (2 * np.real(np.conj(h) * r) - np.abs(h) ** 2) / n0
    zero = fsk._symbits[:, 0] == 0
    want = m[:, zero][:, 0] - m[:, ~zero][:, 0]
    assert np.allclose(fsk.coherent_llr(r, h, n0), want)


def test_coherent_llr_decides_every_symbol_noise_free():
    fsk = _rung21_fsk()
    bits = np.random.default_rng(8).integers(0, 2, 300)
    tones = fsk.symbol_indices(bits)
    h = np.full((tones.size, fsk.m), 0.9 * np.exp(0.7j))
    r = np.zeros_like(h)
    r[np.arange(tones.size), tones] = h[np.arange(tones.size), tones]
    llr = fsk.coherent_llr(r, h, 0.1)
    assert np.array_equal((llr < 0).astype(int), bits)
