"""Every Chase combiner at a rung shares one decoder, and the decode is unchanged (2026-11-06, WS-R).

`BPDecoder.decode` keeps no state between calls, so one decoder can serve every combiner; building one per
combiner indexed the dense parity-check matrix each time (~69 ms on the 4x codes), and the combiners clear on
every acknowledgement, so a failed slot paid it every turn."""
from __future__ import annotations

import types

import numpy as np

from arq.link import AdaptiveLink
from fec.bp_decoder import BPDecoder


def _failed_look(n, seed):
    llr = np.random.default_rng(seed).normal(0.5, 2.0, n)        # noisy: will not converge as a codeword
    return types.SimpleNamespace(bits=None, channel_llr=llr, converged=False)


def test_combiners_at_one_rung_share_a_decoder_across_clears_and_decode_as_a_fresh_one():
    link = AdaptiveLink()
    rung = 12
    code = link.link(rung).code
    looks = [_failed_look(code.n, s) for s in range(3)]
    link._to_frame(looks[0], slot=0, rung=rung)
    link._to_frame(looks[1], slot=1, rung=rung)
    decs = {id(c.dec) for c in link._combiners.values()}
    assert len(link._combiners) == 2 and len(decs) == 1
    link._combiners.clear()                                         # an acknowledgement's clear
    link._to_frame(looks[2], slot=0, rung=rung)
    assert {id(c.dec) for c in link._combiners.values()} == decs
    fresh = BPDecoder(code.H, max_iter=link.link(rung).decoder_iters, alpha=link.link(rung).decoder_alpha)
    shared = next(iter(link._combiners.values())).dec
    for look in looks:
        a, b = shared.decode(look.channel_llr), fresh.decode(look.channel_llr)
        assert np.array_equal(a.llr, b.llr) and a.iterations == b.iterations
