"""Tests for the belief-propagation LDPC decoder.

The waterfall test is the substantive one: at Eb/N0 = 2.0 dB the rate-1/2
N=1944 code should already be essentially error-free, well below the uncoded
BPSK BER — i.e. the codec delivers its coding gain.
"""

from __future__ import annotations

import numpy as np

from fec.bp_decoder import BPDecoder
from fec.ldpc import LDPCCode


def _code_and_decoder():
    code = LDPCCode.from_802_11n("1/2")
    return code, BPDecoder(code.H, max_iter=50, alpha=0.8)


def test_noiseless_decodes_exactly():
    code, dec = _code_and_decoder()
    rng = np.random.default_rng(0)
    m = rng.integers(0, 2, code.k)
    c = code.encode(m)
    llr = np.where(c == 0, 10.0, -10.0)
    out = dec.decode(llr)
    assert out.success
    assert np.array_equal(out.bits, c)
    assert out.iterations == 1  # zero syndrome immediately


def test_corrects_a_few_errors():
    code, dec = _code_and_decoder()
    rng = np.random.default_rng(1)
    m = rng.integers(0, 2, code.k)
    c = code.encode(m)
    llr = np.where(c == 0, 6.0, -6.0)
    # Flip a handful of bits (well within the code's correction capability).
    flip = rng.choice(code.n, size=15, replace=False)
    llr[flip] *= -1
    out = dec.decode(llr)
    assert out.success
    assert np.array_equal(out.bits, c)


def test_syndrome_early_termination():
    code, dec = _code_and_decoder()
    rng = np.random.default_rng(2)
    c = code.encode(rng.integers(0, 2, code.k))
    out = dec.decode(np.where(c == 0, 5.0, -5.0))
    assert out.success and out.iterations < dec.max_iter


def test_waterfall_coding_gain():
    code, dec = _code_and_decoder()
    rng = np.random.default_rng(3)
    r = code.rate
    ebn0_db = 2.0
    esn0 = 10 ** (ebn0_db / 10) * r
    sigma = np.sqrt(1 / (2 * esn0))
    n_blocks = 25
    bit_errors = 0
    for _ in range(n_blocks):
        m = rng.integers(0, 2, code.k)
        c = code.encode(m)
        x = 1 - 2 * c.astype(float)
        y = x + sigma * rng.standard_normal(code.n)
        out = dec.decode(2 * y / sigma**2)
        bit_errors += int(np.sum(code.message_bits(out.bits) != m))
    ber = bit_errors / (n_blocks * code.k)
    # At 2 dB the coded BER is far below uncoded BPSK (~3.8e-2); expect near-zero.
    assert ber < 1e-3


def test_sumproduct_decodes_and_matches_or_beats_minsum():
    # Exact sum-product BP must decode a clean codeword, and at a near-threshold
    # SNR it should do at least as well as normalized min-sum (typically ~0.5 dB
    # better) — the right decoder for deep-SNR floor-mode work.
    from fec.ldpc import LDPCCode

    code = LDPCCode.from_802_11n("1/2")
    sp = BPDecoder(code.H, max_iter=50, method="sumproduct")
    ms = BPDecoder(code.H, max_iter=50, alpha=0.8, method="minsum")
    rng = np.random.default_rng(4)
    c = code.encode(rng.integers(0, 2, code.k))
    out = sp.decode(np.where(c == 0, 8.0, -8.0))
    assert out.success and np.array_equal(out.bits, c)

    sigma = np.sqrt(1 / (2 * 10 ** (1.0 / 10) * code.rate))  # Eb/N0 = 1 dB
    esp = ems = 0
    for _ in range(8):
        m = rng.integers(0, 2, code.k)
        y = (1 - 2 * code.encode(m).astype(float)) + sigma * rng.standard_normal(code.n)
        llr = 2 * y / sigma**2
        esp += int(np.sum(code.message_bits(sp.decode(llr).bits) != m))
        ems += int(np.sum(code.message_bits(ms.decode(llr).bits) != m))
    assert esp <= ems  # sum-product no worse than min-sum near threshold


# --- Sum-product numerical guards (P2 2.3) ------------------------------------
#
# Three linked defects, all live: an exactly-zero variable->check message makes
# ``np.log(|tanh(0)|) = -inf`` at ``_check_update_sp``, ``exp(-inf - -inf)`` is
# NaN, ``bits = (post < 0)`` maps NaN to 0, the all-zero vector zeroes the
# syndrome, and ``decode`` reports ``success=True`` on a wrong answer. A
# degree-1 check separately fabricates the saturated +-28.32419 that min-sum's
# own guard (``_check_update``) suppresses. Reached today through
# ``modem/floor_otalink.py``'s zero-pad of a short capture, and one config word
# away on the coherent ladder (rung v4-1 depunctures 16.7% of every codeword to
# exact zeros).


def _scalar_sumproduct_reference(H: np.ndarray, ch: np.ndarray,
                                 iters: int) -> np.ndarray:
    """Textbook per-edge sum-product BP, written for clarity not speed.

    ``cv_e = 2*atanh( prod_{e' != e} tanh(vc_e'/2) )`` computed as an explicit
    product over the *other* edges of the check — no log-domain trick — so it
    is an independent oracle for the vectorised implementation. Degree-1 checks
    return 0 (the convention ``_check_update`` uses at ``:140``).
    """
    m, n = H.shape
    edges = [(c, v) for c in range(m) for v in range(n) if H[c, v]]
    deg = {c: int(H[c].sum()) for c in range(m)}
    vc = {e: float(ch[e[1]]) for e in edges}
    cv = {e: 0.0 for e in edges}
    post = ch.astype(float).copy()
    for _ in range(iters):
        for (c, v) in edges:
            if deg[c] < 2:
                cv[(c, v)] = 0.0
                continue
            prod = 1.0
            for (c2, v2) in edges:
                if c2 == c and v2 != v:
                    t = np.tanh(np.clip(vc[(c2, v2)] / 2.0, -30.0, 30.0))
                    prod *= float(np.clip(t, -1.0 + 1e-12, 1.0 - 1e-12))
            prod = float(np.clip(prod, -1.0 + 1e-12, 1.0 - 1e-12))
            cv[(c, v)] = 2.0 * float(np.arctanh(prod))
        post = ch.astype(float).copy()
        for (c, v) in edges:
            post[v] += cv[(c, v)]
        for (c, v) in edges:
            vc[(c, v)] = post[v] - cv[(c, v)]
        if not np.any((H @ (post < 0).astype(np.uint8)) % 2):
            break
    return post


# A hand-built 6x10 H carrying, deliberately: a degree-1 row (row 5), a
# degree-2 row (row 0) and tied magnitudes inside a check (row 2 sees
# |-1.5| == |1.5|), which is where the min/second-min bookkeeping and the
# log-domain product are each most likely to diverge from the reference.
_REF_H = np.array(
    [[1, 1, 0, 0, 0, 0, 0, 0, 0, 0],
     [0, 1, 1, 1, 0, 0, 0, 0, 0, 0],
     [0, 0, 0, 1, 1, 1, 0, 0, 0, 0],
     [0, 0, 0, 0, 0, 1, 1, 1, 0, 0],
     [0, 0, 0, 0, 0, 0, 0, 1, 1, 1],
     [0, 0, 0, 0, 0, 0, 0, 0, 0, 1]], dtype=np.uint8)
_REF_CH = np.array([2.0, -2.0, 1.5, -1.5, 1.5, 3.0, -3.0, 0.5, -0.5, 4.0])


def test_sumproduct_on_depunctured_input_is_finite_and_correct():
    """A punctured->depunctured codeword must decode, not NaN.

    ``Puncturer.depuncture`` writes exact 0.0 into every punctured position,
    which is how a rate-3/4 transmission reaches the rate-1/2 mother decoder.
    """
    from fec.puncturer import Puncturer

    code = LDPCCode.from_802_11n("1/2")
    rng = np.random.default_rng(7)
    msg = rng.integers(0, 2, code.k).astype(np.uint8)
    cw = code.encode(msg)
    p = Puncturer(code, n_kept=1296, seed=0x5EED)
    llr = p.depuncture(p.puncture(np.where(cw == 1, -8.0, 8.0)))
    # Assert the zeros first: if puncturing ever stops writing exact zeros this
    # test would keep passing while no longer exercising the defect at all.
    assert int(np.sum(llr == 0.0)) == 648

    out = BPDecoder(code.H, max_iter=50, method="sumproduct").decode(llr)
    assert np.all(np.isfinite(out.llr))
    assert np.array_equal(np.asarray(code.message_bits(out.bits)).astype(np.uint8), msg)


def test_sumproduct_degree_one_check_carries_no_information():
    """A check with no *other* edge has no extrinsic to send (``:139-140``)."""
    H = np.array([[1, 0, 0]], dtype=np.uint8)
    ch = np.array([2.0, 1.0, -1.0])
    sp = BPDecoder(H, max_iter=1, alpha=1.0, method="sumproduct").decode(ch)
    ms = BPDecoder(H, max_iter=1, alpha=1.0, method="minsum").decode(ch)
    assert np.allclose(sp.llr, ms.llr, atol=1e-12)


def test_sumproduct_matches_the_scalar_reference_on_an_H_with_a_degree_one_row():
    """Vectorised log-domain product == explicit per-edge product.

    Agreement is to a few ulps rather than bit-exact: the implementation forms
    the product-excluding-self as ``exp(sum log|t| - log|t_e|)`` while the
    reference multiplies the other edges directly, so the two differ by
    floating-point association alone (measured max 1.3e-15 here).
    """
    for iters in (1, 2, 3):
        got = BPDecoder(_REF_H, max_iter=iters, method="sumproduct").decode(_REF_CH).llr
        want = _scalar_sumproduct_reference(_REF_H, _REF_CH, iters)
        assert np.max(np.abs(got - want)) < 1e-12, iters


def test_success_is_false_when_the_posterior_is_not_finite():
    """``success`` must mean "decoded", never "the NaNs zeroed the syndrome"."""
    H = np.array([[1, 1, 0], [0, 1, 1]], dtype=np.uint8)
    out = BPDecoder(H, max_iter=4, method="sumproduct").decode(
        np.array([1e-16, 40.0, -40.0]))
    assert np.all(np.isfinite(out.llr))
    assert out.success is False


def test_a_decoder_holds_its_edge_list_not_the_dense_H():
    """A decoder's memory is its edges, not the code's M x N matrix (a `--serve` station builds one per rung per
    session): its arrays together stay under a tenth of the dense H's bytes, and it still decodes exactly."""
    from modem.turbo_qam import get_code
    code = get_code("3/4@z324")                    # the 4x codeword the coherent rungs 11-13 fly (n = 7776)
    dec = BPDecoder(code.H, max_iter=25, alpha=0.8)
    held = sum(v.nbytes for v in vars(dec).values() if isinstance(v, np.ndarray))
    assert not hasattr(dec, "H")
    assert held < 0.1 * code.H.size, (held, code.H.size)
    msg = np.random.default_rng(3).integers(0, 2, code.k, dtype=np.uint8)
    out = dec.decode(np.where(code.encode(msg) == 0, 8.0, -8.0))
    assert out.success and np.array_equal(out.bits[code.info_cols], msg)
