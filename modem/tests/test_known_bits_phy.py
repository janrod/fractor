"""A-priori knowledge crossing the link->PHY boundary, on the waveform that will fly it.

Two things are asserted, and the first is the one that protects shipped rungs: passing
``known=None`` (or nothing at all) must leave the crawl decode **bit-identical** to what
the crawl FER surface measured. The second is that the split — demodulate once, decode
many — is exact, because the paired sweep in ``scripts/run_known_bits_rung16.py`` depends
on it: if ``receive_soft`` + ``decode_soft`` were not identical to ``receive``, every arm
would be measured against a control that is not the shipped receiver.
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.phy import RungLink
from channel_sim.profiles import make_profile
from fec.known_bits import KnownBits
from modem.split_baud import SplitBaudLink, rung_config

FS = 4000.0


@pytest.mark.parametrize("rung", [4, 7])
def test_no_claim_is_the_shipped_crawl_decode_bit_for_bit(rung):
    k = 96 if rung == 4 else 972
    link = SplitBaudLink(rung_config(rung, message_len=k, fs=FS))
    rng = np.random.default_rng(4)
    msg = rng.integers(0, 2, link.message_bits)
    rx = make_profile("ccir_moderate", fs=FS, snr4k_db=-9.0, seed=4)(link.transmit(msg))
    base, ib = link.receive(rx)
    for known in (None, KnownBits.empty(link.message_bits)):
        again, ia = link.receive(rx, known=known)
        assert np.array_equal(again, base)
        assert ia.timing == ib.timing and ia.cfo_hz == ib.cfo_hz
        assert ia.snr4k_inburst_db == ib.snr4k_inburst_db


def test_receive_splits_exactly_into_receive_soft_plus_decode_soft():
    """The paired sweep decodes one LLR vector under every arm; it must be the same path."""
    link = SplitBaudLink(rung_config(4, message_len=96, fs=FS))
    rng = np.random.default_rng(11)
    msg = rng.integers(0, 2, link.message_bits)
    rx = make_profile("ccir_moderate", fs=FS, snr4k_db=-12.0, seed=11)(link.transmit(msg))
    one_shot, info1 = link.receive(rx)
    soft = link.receive_soft(rx)
    split, info2 = link.decode_soft(soft)
    assert np.array_equal(one_shot, split)
    assert info1 == info2
    # Decoding the same soft record twice must not share state between the two calls.
    kb = KnownBits.from_prefix(96, msg[:40])
    claimed, info3 = link.decode_soft(soft, known=kb)
    again, info4 = link.decode_soft(soft)
    assert np.array_equal(again, split) and info4 == info2
    assert kb.agrees_with(claimed)
    assert info3.timing == info2.timing


def test_a_claim_reaches_the_trellis_through_the_whole_stack():
    """End to end: audio in, and the decode obeys what the link layer claimed."""
    link = SplitBaudLink(rung_config(4, message_len=96, fs=FS))
    rng = np.random.default_rng(21)
    msg = rng.integers(0, 2, link.message_bits)
    rx = make_profile("ccir_moderate", fs=FS, snr4k_db=-15.0, seed=21)(link.transmit(msg))
    kb = KnownBits.from_prefix(link.message_bits, msg[:48])
    decoded, info = link.receive(rx, known=kb)
    assert kb.agrees_with(decoded)
    assert np.isfinite(info.metric)


def test_the_transmitted_burst_is_unchanged_by_any_claim():
    """Receiver-side only: no wire change, so the emitter cannot see the claim at all."""
    link = SplitBaudLink(rung_config(4, message_len=96, fs=FS))
    msg = np.random.default_rng(3).integers(0, 2, link.message_bits)
    assert np.array_equal(link.transmit(msg), link.transmit(msg))
    assert "known" not in link.transmit.__code__.co_varnames


def test_runglink_threads_the_claim_on_a_robust_rung_and_refuses_it_elsewhere():
    L = RungLink(4)
    rng = np.random.default_rng(5)
    msg = rng.integers(0, 2, L.k)
    audio = np.concatenate([np.zeros(4000), L.transmit_burst([msg]), np.zeros(2000)])
    base, _ = L.receive_burst(audio, 1)
    same, _ = L.receive_burst(audio, 1, known=None)
    assert np.array_equal(base[0].bits, same[0].bits)
    kb = KnownBits.from_prefix(L.k, msg[:30])
    got, _ = L.receive_burst(audio, 1, known=kb)
    assert kb.agrees_with(got[0].bits)
    with pytest.raises(ValueError, match="not a robust rung"):
        RungLink(3).receive_burst(np.zeros(48000), 1, known=KnownBits.empty(972))
