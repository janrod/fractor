"""SP-3, the per-window decode budget (`docs/reference/prd_window_turbo_budget_2026-10-19.md` §6).

Pinned here: the budget's own arithmetic; no budget open is byte-identical to the decoder without SP-3; a spent budget
stops a turbo decode at its next iteration (the frame fails, nothing raises) and skips whole slots; one frame's worth
always decodes in full.
"""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem import decode_budget
from modem.turbo_qam import QAMTurboConfig, QAMTurboLink


def test_the_budget_takes_until_spent_and_counts_refusals():
    b = decode_budget.Budget(10.0)
    assert b.take(4) and b.take(6) and not b.take(1)
    assert b.spent == 10.0 and b.refused == 1 and b.exhausted


def test_no_budget_open_always_spends_and_nesting_restores_the_outer_one():
    assert decode_budget.current() is None and decode_budget.spend(1e9) and not decode_budget.spent_out()
    with decode_budget.window(5) as outer:
        with decode_budget.window(None) as inner:
            assert inner is None and decode_budget.spend(1e9)
        assert decode_budget.current() is outer and not decode_budget.spend(6) and decode_budget.spent_out()
    assert decode_budget.current() is None


@pytest.fixture(scope="module")
def link():
    code = LDPCCode.from_802_11n("1/2")
    return QAMTurboLink(code, Interleaver(code.n, seed=1), BPDecoder(code.H, max_iter=12, alpha=0.8),
                        QAMTurboConfig(constellation="qpsk", n_turbo=6))


def _noise_frame(link, seed=0):
    m = np.random.default_rng(seed).integers(0, 2, link.code.k)
    stream, meta = link.modulate(m)
    y = np.random.default_rng(seed + 1).normal(size=stream.size) + 1j * np.random.default_rng(seed + 2).normal(
        size=stream.size)
    return y, meta


def test_off_is_byte_identical_to_no_budget(link):
    """A frame of pure noise runs every turbo iteration and fails: the costliest case, decoded identically with an
    unbounded budget open and with none."""
    y, meta = _noise_frame(link)
    bare = link.demodulate(y, meta, noise_var=2.0)
    with decode_budget.window(float("inf")) as b:
        inside = link.demodulate(y, meta, noise_var=2.0)
    assert not bare.converged and bare.iterations == inside.iterations == link.cfg.n_turbo
    assert np.array_equal(bare.message_bits, inside.message_bits)
    assert b.spent == link.cfg.n_turbo * meta["data_pos"].size     # one charge per iteration, its data symbols


@pytest.mark.parametrize("iterations", [0, 1, 3])
def test_a_spent_budget_stops_the_turbo_loop_and_the_frame_fails(link, iterations):
    y, meta = _noise_frame(link)
    with decode_budget.window(iterations * meta["data_pos"].size) as b:
        res = link.demodulate(y, meta, noise_var=2.0)
    assert not res.converged and res.iterations == iterations and b.refused == 1


def test_a_clean_frame_inside_its_budget_decodes_as_without_one(link):
    m = np.random.default_rng(3).integers(0, 2, link.code.k)
    stream, meta = link.modulate(m)
    y = stream + 0.05 * np.random.default_rng(4).normal(size=stream.size)
    with decode_budget.window(link.cfg.n_turbo * meta["data_pos"].size):
        res = link.demodulate(y, meta, noise_var=0.0025)
    assert res.converged and np.array_equal(res.message_bits, m)


def test_a_budget_reopened_is_the_same_budget_and_charges_it():
    """A nested decode (the receiver's second look) draws on its caller's budget, not a fresh one (§7)."""
    with decode_budget.window(10) as outer:
        assert decode_budget.spend(6)
    with decode_budget.window(outer) as again:
        assert again is outer and not decode_budget.spend(6) and decode_budget.spend(4)
    assert outer.spent == 10.0 and outer.refused == 1
