"""Tests for incremental-redundancy hybrid ARQ (fec.harq)."""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.harq import IRReceiver, IRScheme
from fec.ldpc import LDPCCode


@pytest.fixture(scope="module")
def code():
    return LDPCCode.from_802_11n("1/2")


def test_increments_partition_the_codeword(code):
    sch = IRScheme(code, rates=(2 / 3, 3 / 5, 0.5), seed=7)
    idx = np.concatenate(sch.increments)
    assert np.array_equal(np.sort(idx), np.arange(code.n))  # disjoint and cover
    # increment 0 carries all the systematic bits (payload goes out first)
    assert set(code.info_cols).issubset(set(sch.increments[0].tolist()))


def test_cumulative_length_hits_the_rates(code):
    sch = IRScheme(code, rates=(2 / 3, 0.5), seed=1)
    cum = 0
    for j, r in enumerate(sch.rates):
        cum += sch.increments[j].size
        assert cum == round(code.k / r)  # cumulative length == k/rate


def test_rejects_non_decreasing_rates(code):
    with pytest.raises(ValueError):
        IRScheme(code, rates=(0.5, 2 / 3))


def test_deterministic_from_seed(code):
    a = IRScheme(code, seed=5).increments
    b = IRScheme(code, seed=5).increments
    assert all(np.array_equal(x, y) for x, y in zip(a, b))  # receiver reproduces layout


def test_ir_decodes_incrementally_and_saves_airtime(code):
    """On a marginal channel the first increment fails and the receiver adds parity until
    it decodes — using fewer bits than sending the full rate-1/2 codeword up front."""
    dec = BPDecoder(code.H, max_iter=50, alpha=0.8)
    sch = IRScheme(code, rates=(2 / 3, 0.5), seed=7)
    rng = np.random.default_rng(0)

    def channel(bits, ebn0_db):
        n0 = 1.0 / (2 * 10 ** (ebn0_db / 10))  # per info-bit Eb/N0, unit-energy BPSK
        y = (1 - 2 * bits.astype(float)) + np.sqrt(n0) * rng.standard_normal(bits.size)
        return 2 * y / n0

    # A comfortable channel: increment 0 (rate 2/3) alone should decode -> < n bits.
    ok0 = 0
    for _ in range(20):
        m = rng.integers(0, 2, code.k); cw = code.encode(m)
        rx = IRReceiver(sch, dec)
        rx.add(0, channel(sch.transmit(cw, 0), 6.0))
        if np.array_equal(code.message_bits(rx.decode().bits), m):
            ok0 += 1
            assert rx.bits_seen < code.n  # decoded on fewer than the full-code bits
    assert ok0 >= 18  # nearly always decodes at rate 2/3 on a good channel

    # A weak channel: increment 0 often fails, the +parity increment recovers it.
    recovered = 0
    for _ in range(20):
        m = rng.integers(0, 2, code.k); cw = code.encode(m)
        rx = IRReceiver(sch, dec)
        rx.add(0, channel(sch.transmit(cw, 0), 0.5))
        if not np.array_equal(code.message_bits(rx.decode().bits), m):
            rx.add(1, channel(sch.transmit(cw, 1), 0.5))  # send the extra parity
            if np.array_equal(code.message_bits(rx.decode().bits), m):
                recovered += 1
                assert rx.bits_seen == code.n  # now the full rate-1/2 code
    assert recovered >= 1  # the increment rescues frames the first shot missed


def test_chase_combining_on_repeat(code):
    """Re-adding the same increment combines LLRs (Chase), strengthening the estimate."""
    dec = BPDecoder(code.H, max_iter=50, alpha=0.8)
    sch = IRScheme(code, rates=(2 / 3, 0.5), seed=2)
    rng = np.random.default_rng(3)
    m = rng.integers(0, 2, code.k); cw = code.encode(m)
    inc0 = sch.transmit(cw, 0)
    n0 = 1.0 / (2 * 10 ** (2.0 / 10))

    def rx_llr():
        y = (1 - 2 * inc0.astype(float)) + np.sqrt(n0) * rng.standard_normal(inc0.size)
        return 2 * y / n0

    rx = IRReceiver(sch, dec)
    rx.add(0, rx_llr())
    peak1 = np.abs(rx.llr[sch.increments[0]]).mean()
    rx.add(0, rx_llr())  # same increment again -> LLRs add
    peak2 = np.abs(rx.llr[sch.increments[0]]).mean()
    assert peak2 > peak1  # accumulation strengthened the evidence


def test_rejects_rates_that_round_to_equal_lengths(code):
    # Rates too close together would produce a size-0 (empty on-air) increment.
    import pytest
    with pytest.raises(ValueError):
        IRScheme(code, rates=(code.k / 1000, code.k / 1000.4, 0.5))


def test_receiver_rejects_wrong_length_llr(code):
    import pytest
    from fec.bp_decoder import BPDecoder
    sch = IRScheme(code, rates=(2 / 3, 0.5))
    rx = IRReceiver(sch, BPDecoder(code.H))
    with pytest.raises(ValueError):
        rx.add(0, 3.0)  # a scalar would silently broadcast over the whole increment
    with pytest.raises(ValueError):
        rx.add(0, __import__("numpy").zeros(5))  # wrong-length array


# --------------------------------------------------------------------------- #
# Chase combining (docs/reference/prd_turn_protocol.md M4)
# --------------------------------------------------------------------------- #

def _llr(bits, esn0_db, rng):
    s = 1.0 - 2.0 * np.asarray(bits)
    sigma2 = 1.0 / (2 * 10 ** (esn0_db / 10))
    return 2.0 * (s + np.sqrt(sigma2) * rng.standard_normal(s.size)) / sigma2


def test_chase_beats_plain_retransmission_at_equal_airtime(code):
    """The measurement that justifies the plumbing, as a test.

    The baseline is **best-of-two**, not single-shot: plain ARQ already gives the receiver
    two independent attempts at the same codeword, and both spend identical airtime. Chase
    has to beat that. At Es/N0 = -3 dB the project's rate-1/2 code delivers nothing from two
    independent attempts and everything from the same two combined.
    """
    from fec.bp_decoder import BPDecoder
    from fec.harq import ChaseCombiner

    dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
    info = np.asarray(code.info_cols, dtype=int)
    rng = np.random.default_rng(11)
    trials, esn0 = 8, -3.0
    best_of_two = chase = 0
    for _ in range(trials):
        m = rng.integers(0, 2, code.k)
        cw = np.asarray(code.encode(m))
        l1, l2 = _llr(cw, esn0, rng), _llr(cw, esn0, rng)
        s1 = np.array_equal(np.asarray(dec.decode(l1).bits)[info], m)
        s2 = np.array_equal(np.asarray(dec.decode(l2).bits)[info], m)
        best_of_two += int(s1 or s2)
        ch = ChaseCombiner(dec, code.n)
        ch.add("f", l1)
        chase += int(np.array_equal(np.asarray(ch.add("f", l2).bits)[info], m))
    assert best_of_two == 0, "baseline should be hopeless here, or the test proves nothing"
    assert chase == trials, f"Chase delivered only {chase}/{trials}"


def test_first_reception_matches_an_uncombined_decode(code):
    """A single reception must behave exactly as it did before — no regression."""
    from fec.bp_decoder import BPDecoder
    from fec.harq import ChaseCombiner

    dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
    rng = np.random.default_rng(3)
    cw = np.asarray(code.encode(rng.integers(0, 2, code.k)))
    llr = _llr(cw, 0.0, rng)
    ch = ChaseCombiner(dec, code.n)
    assert np.array_equal(np.asarray(ch.add("f", llr).bits),
                          np.asarray(dec.decode(llr).bits))
    assert ch.combines == 0, "a first reception is not a combine"


def test_combiner_rejects_wrong_length_and_bounds_its_memory(code):
    from fec.bp_decoder import BPDecoder
    from fec.harq import ChaseCombiner

    dec = BPDecoder(code.H, max_iter=5, alpha=0.8)
    ch = ChaseCombiner(dec, code.n, max_tags=3)
    with pytest.raises(ValueError):
        ch.add("f", np.zeros(code.n - 1))
    for t in range(6):
        ch.add(t, np.zeros(code.n))
    assert ch.held <= 3, "the combiner must not grow without bound on a long session"


def test_clear_forgets_a_delivered_codeword(code):
    """A delivered frame's buffer must not be reused by a later frame with the same tag."""
    from fec.bp_decoder import BPDecoder
    from fec.harq import ChaseCombiner

    dec = BPDecoder(code.H, max_iter=5, alpha=0.8)
    ch = ChaseCombiner(dec, code.n)
    ch.add("f", np.ones(code.n))
    ch.clear("f")
    ch.add("f", np.ones(code.n))
    assert ch.combines == 0, "after clear(), the next reception is a fresh first one"


def test_turbo_link_exposes_pure_channel_llrs():
    """Chase must combine channel LLRs, never posteriors — so the PHY has to expose them.

    Adding two posteriors would count the same parity checks twice and leave the decoder
    confidently wrong, so the value is taken from the first turbo iteration, where the a
    priori input is still zero.
    """
    from modem.turbo_qam import QAMTurboConfig, build_qam_link

    link = build_qam_link(QAMTurboConfig(
        constellation="bpsk", preamble_len=60, pilot_len=12, data_block=96,
        n_taps=4, half_window=8, n_turbo=4))
    rng = np.random.default_rng(0)
    m = rng.integers(0, 2, link.code.k)
    stream, meta = link.modulate(m)
    y = stream + 0.3 * (rng.standard_normal(len(stream))
                        + 1j * rng.standard_normal(len(stream)))
    res = link.demodulate(y, meta, noise_var=0.18)
    assert res.channel_llr is not None
    assert res.channel_llr.shape == (link.code.n,)
    assert np.all(np.isfinite(res.channel_llr))


# --------------------------------------------------------------------------------------- #
# Increment sizes must be distinct — the size IS the increment's identity on the air.
# --------------------------------------------------------------------------------------- #

def _shipped_code():
    from fec.qc_ldpc import make_qc_ldpc
    return make_qc_ldpc(rate="1/2", z=81, n_blocks=24)   # n=1944, k=972 — rung 3's own block


def test_increment_sizes_are_distinct_so_a_predecode_receiver_can_tell_them_apart():
    """The property IR-HARQ's signalling rests on, asserted rather than assumed.

    `Frame.to_bits(k)` packs header, payload and CRC into the single FEC-encoded block, so no
    frame field is readable before decoding. What IS readable is how many coded bits arrived —
    and `IRReceiver.add` already validates the LLR count against `increments[j].size`. So the
    increment's SIZE is its identity, and distinct sizes are what make an increment index
    recoverable with no wire field at all
    (`docs/bench_results/ir_harq_blocker_repriced_2026-09-24.md`).
    """
    from fec.harq import IRScheme
    code = _shipped_code()
    for rates in [(2 / 3, 0.5),
                  (0.8, 0.7, 0.6, 0.5),
                  (0.9, 0.8, 0.7, 0.65, 0.6, 0.55, 0.5)]:
        sizes = [inc.size for inc in IRScheme(code, rates=rates).increments]
        assert len(set(sizes)) == len(sizes), f"rates {rates} gave repeated sizes {sizes}"


def test_a_colliding_rate_schedule_is_refused_rather_than_built():
    """Distinctness is a property of the RATES, not a guarantee — so it is checked.

    Two rate steps can round to the same increment length. Without the check the scheme builds
    happily and two different increments become indistinguishable on the air: a pre-decode
    receiver combines parity into the wrong codeword positions, and only the CRC catches it,
    after the soft accumulator is already polluted. This schedule really does collide.
    """
    import pytest
    from fec.harq import IRScheme
    with pytest.raises(ValueError, match="non-distinct sizes"):
        IRScheme(_shipped_code(), rates=(0.8, 0.7, 0.6222, 0.56))
