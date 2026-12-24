"""End-to-end test of the fractionally-spaced (T/2) receive path on the QAM turbo link.

The value the T/2 path buys is not raw gain at perfect timing — there a symbol-spaced receiver
with a matched filter is already near-optimal — but *insensitivity to sampling-phase / timing
error*, which on a real independently-clocked, Doppler-shifted link is unavoidable. This drives
the same 2×-oversampled physical channel into both receivers with a half-symbol timing offset
and asserts the T/2 path decodes where symbol-spaced + matched filter collapses.
"""

from __future__ import annotations

import numpy as np

from channel_sim import get_profile
from channel_sim.watterson import WattersonChannel
from modem.reference_bpsk import root_raised_cosine
from modem.turbo_qam import QAMTurboConfig, build_qam_link
from modem.turbo_qam_fs import transmit_2x, to_branches, demodulate_fs, SPS, SPAN, BETA

SYMBOL_RATE = 2400.0
LEAN = dict(preamble_len=60, pilot_len=12, data_block=96, n_taps=6, half_window=20, n_turbo=10)
RRC = root_raised_cosine(SPS, SPAN, BETA)


def _frac_shift(sig, samples):
    idx = np.arange(sig.size)
    return np.interp(idx - samples, idx, sig.real) + 1j * np.interp(idx - samples, idx, sig.imag)


def _fer(constellation, code_rate, profile, esn0_db, timing_off, blocks, seed):
    link = build_qam_link(QAMTurboConfig(constellation=constellation, code_rate=code_rate, **LEAN))
    rng = np.random.default_rng(seed)
    mf = fs = 0
    for _ in range(blocks):
        m = rng.integers(0, 2, link.code.k)
        waveform, meta, fd = transmit_2x(link, m)
        faded = WattersonChannel(get_profile(profile), fs=SPS * SYMBOL_RATE, rng=rng).apply(waveform)
        npow = float(np.mean(np.abs(faded) ** 2)) / (10 ** (esn0_db / 10))
        r = faded + np.sqrt(npow / 2) * (rng.standard_normal(faded.size)
                                         + 1j * rng.standard_normal(faded.size))
        r = _frac_shift(r, timing_off * SPS)
        y0, y1 = to_branches(r, meta["n"], fd)
        y_mf = np.convolve(r, RRC)[2 * fd + SPS * np.arange(meta["n"])]
        mf += int(np.any(link.demodulate(y_mf, meta, noise_var=npow).message_bits != m))
        fs += int(np.any(demodulate_fs(link, y0, y1, meta, noise_var=npow).message_bits != m))
    return mf / blocks, fs / blocks


def test_demodulate_fs_decodes_a_clean_frame():
    """Sanity: at good conditions and perfect timing the T/2 path delivers frames."""
    fer_mf, fer_fs = _fer("16qam", "1/2", "good", 24.0, 0.0, blocks=6, seed=1)
    assert fer_fs == 0.0


def test_t2_survives_timing_offset_where_symbol_spaced_collapses():
    """The point of the build: a half-symbol timing error kills symbol-spaced + MF but not T/2.

    16-QAM r7/8 on `moderate` at +24 dB: with a half-symbol sampling-phase error the
    symbol-spaced receiver's aliased spectrum develops a near-null it must invert, and its FER
    climbs steeply, while the T/2 receiver — which sees the signal before symbol-rate aliasing —
    is unaffected. Margins are wide so noise cannot flip the verdict.
    """
    fer_mf, fer_fs = _fer("16qam", "7/8", "moderate", 24.0, 0.5, blocks=16, seed=7)
    assert fer_mf > 0.3, f"symbol-spaced+MF should collapse at half-symbol offset (got {fer_mf})"
    assert fer_fs < 0.15, f"T/2 should hold at half-symbol offset (got {fer_fs})"
