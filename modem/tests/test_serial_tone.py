"""Tests for the serial-tone framed modem.

Covers frame geometry, a clean AWGN roundtrip (equalizer must not wreck a
benign channel), and equalization of a static 2-ray channel from the real
Phase 0 bench.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy.special import erfc

import channel_sim as cs
from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap
from modem.rls_dfe import RLSDFE
from modem.serial_tone import FrameConfig, SerialToneModem


def test_frame_training_fraction():
    fc = FrameConfig(data_block=8, midamble_len=8)
    assert fc.training_fraction_steady == 0.5
    fc2 = FrameConfig(data_block=24, midamble_len=8)
    assert fc2.training_fraction_steady == pytest.approx(0.25)


def test_frame_structure_roundtrips_symbols():
    st = SerialToneModem(frame=FrameConfig(preamble_len=32, data_block=8, midamble_len=4))
    rng = np.random.default_rng(0)
    bits = rng.integers(0, 2, 500)
    symbols, known, data_index = st.build_symbol_stream(bits)
    # Data symbols recoverable from their positions match the input.
    recovered = (symbols[data_index] < 0).astype(int)
    assert np.array_equal(recovered, bits)
    # Known mask and data index are disjoint and cover the stream.
    assert known[data_index].sum() == 0
    assert known.sum() + len(data_index) == len(symbols)
    assert known[:32].all()  # preamble is all known


def test_receiver_reconstructs_known_symbols():
    # The receiver must regenerate the exact PN training the transmitter placed.
    st = SerialToneModem(frame=FrameConfig(preamble_len=40, data_block=8, midamble_len=8))
    rng = np.random.default_rng(1)
    bits = rng.integers(0, 2, 400)
    symbols, known, _ = st.build_symbol_stream(bits)
    tx, meta = st.modulate(bits)
    # Noiseless, ISI-free: recovered data bits must be exact.
    rx = tx
    res = st.demodulate(rx, meta)
    assert np.array_equal(res.data_bits, bits[: len(res.data_bits)])


def test_awgn_roundtrip_near_theory():
    # The equalizer (lam=0.995 default) must not badly degrade a clean channel.
    st = SerialToneModem()
    rng = np.random.default_rng(2)
    bits = rng.integers(0, 2, 30_000)
    tx, meta = st.modulate(bits)
    rx = cs.add_awgn(tx, st.modem.ebn0_to_snr4k_db(6.0), fs=st.modem.fs, rng=rng)
    res = st.demodulate(rx, meta)
    ber = np.mean(res.data_bits != bits[: len(res.data_bits)])
    theory = 0.5 * erfc(np.sqrt(10 ** 0.6))
    assert ber < 5 * theory  # within a few dB of theory (misadjustment allowed)


def test_equalizes_static_two_ray_from_bench():
    # Static 2-ray from the real channel sim: RLS-DFE should reach low BER where
    # a memoryless slicer floors out.
    st = SerialToneModem(
        equalizer=RLSDFE(n_ff=21, n_fb=8, lam=1.0, delta=1e-2, decision_delay=10)
    )
    rng = np.random.default_rng(3)
    bits = rng.integers(0, 2, 20_000)
    tx, meta = st.modulate(bits)
    prof = ChannelProfile(
        "static2ray", (WattersonTap(0.0, 0.0, 0.0), WattersonTap(2e-3, 0.0, 0.0))
    )
    ch = WattersonChannel(prof, fs=st.modem.fs, rng=rng)
    faded = ch.apply(tx)
    rx = cs.add_awgn(faded, st.modem.ebn0_to_snr4k_db(14.0), fs=st.modem.fs, rng=rng)
    res = st.demodulate(rx, meta)
    ber = np.mean(res.data_bits != bits[: len(res.data_bits)])
    # RLS-DFE resolves the 2-ray ISI to low BER. (A random static realization
    # can be benign or harsh; low BER holds either way — the memoryless-slicer
    # ISI-floor comparison lives in the Phase 1 validation script, where the
    # channel is chosen to floor.)
    assert ber < 1e-2
