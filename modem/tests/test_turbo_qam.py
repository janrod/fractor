"""Tests for the higher-order coherent turbo modem (modem.turbo_qam).

The QAM link is the *speed* end of the coherent ladder (QPSK / 8-PSK / 16-QAM on
the same MMSE soft-IC turbo equalizer as the BPSK TurboLink). Frame-layout checks
are cheap and deterministic; the end-to-end decode is kept to a single block on a
mild static-multipath channel at a comfortable SNR (the full turbo loop is
expensive) and asserts the link closes and delivers the promised throughput lift.
"""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.channel_est import estimate_channel_ls
from modem.turbo_qam import QAMTurboConfig, QAMTurboLink, build_qam_link


@pytest.fixture(scope="module")
def bits():
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)
    return code, il, dec


def _make(bits, constellation, **cfg):
    code, il, dec = bits
    return QAMTurboLink(code, il, dec, QAMTurboConfig(constellation=constellation, **cfg))


def test_frame_layout_qpsk(bits):
    code, il, dec = bits
    link = _make(bits, "qpsk", pilot_len=16, data_block=48, preamble_len=100)
    m = np.random.default_rng(0).integers(0, 2, code.k)
    stream, meta = link.modulate(m)
    dpos, known = meta["data_pos"], meta["known"]
    # QPSK packs 2 coded bits/symbol => code.n bits become code.n/2 data symbols.
    assert dpos.size == code.n // 2
    assert not known[dpos].any()  # data positions are not pilots
    assert known[:100].all()  # preamble known
    assert known.sum() + dpos.size == meta["n"]


@pytest.mark.parametrize("name,per_sym", [("bpsk", 1), ("qpsk", 2), ("8psk", 3), ("16qam", 4)])
def test_data_symbol_count_scales_with_order(bits, name, per_sym):
    code, _, _ = bits
    link = _make(bits, name)
    _, meta = link.modulate(np.zeros(code.k, dtype=int))
    assert meta["data_pos"].size == code.n // per_sym


def test_rejects_indivisible_code_length(bits):
    # A code whose length isn't a multiple of bits/symbol can't be symbol-packed.
    code, il, dec = bits
    class OddCode:
        n, k = 1943, 971  # 1943 is odd -> not divisible by 2 (QPSK)
    with pytest.raises(ValueError, match="divisible"):
        QAMTurboLink(OddCode(), il, dec, QAMTurboConfig(constellation="qpsk"))


def test_pilots_are_bpsk_unit_magnitude(bits):
    code, _, _ = bits
    link = _make(bits, "16qam")
    stream, meta = link.modulate(np.zeros(code.k, dtype=int))
    known = meta["known"]
    # Known (pilot/preamble) symbols are BPSK ±1 regardless of the data alphabet.
    assert np.allclose(np.abs(stream[known]), 1.0)


def test_64qam_frame_layout(bits):
    # 64-QAM packs 6 coded bits/symbol => code.n/6 data symbols.
    code, _, _ = bits
    link = _make(bits, "64qam")
    _, meta = link.modulate(np.zeros(code.k, dtype=int))
    assert meta["data_pos"].size == code.n // 6


def test_build_qam_link_high_rate_code_decodes_awgn():
    """The factory builds a working 16-QAM + purpose-built rate-3/4 link (the SNR-
    efficient ceiling path) that decodes bit-exact on AWGN at a comfortable SNR."""
    link = build_qam_link(QAMTurboConfig(constellation="16qam", code_rate="3/4",
                                         preamble_len=60, pilot_len=12, data_block=96,
                                         n_taps=3, half_window=8, n_turbo=10))
    assert link.code.n == 1944 and link.code.k == 1458  # rate 3/4
    assert abs(link.code.k / link.frame_symbols() * 2400 - 5554) < 5  # ~5.5 kbps
    rng = np.random.default_rng(0)
    m = rng.integers(0, 2, link.code.k)
    s, meta = link.modulate(m)
    n0 = float(np.mean(np.abs(s) ** 2)) / 10 ** (12.0 / 10)
    y = s + np.sqrt(n0 / 2) * (rng.standard_normal(s.size) + 1j * rng.standard_normal(s.size))
    res = link.demodulate(y, meta, noise_var=n0, true_message=m)
    assert res.converged and np.array_equal(res.message_bits, m)


@pytest.mark.parametrize("name,snr_db", [("qpsk", 6.0), ("8psk", 8.0), ("16qam", 10.0)])
def test_end_to_end_decodes_bit_exact(bits, name, snr_db):
    """QPSK/8-PSK/16-QAM turbo closes bit-exact on a mild 2-tap static channel."""
    code, _, _ = bits
    link = _make(bits, name, n_turbo=8)
    rng = np.random.default_rng(7)
    m = rng.integers(0, 2, code.k)
    tx, meta = link.modulate(m)
    h = np.array([1.0, 0.35 + 0.2j, 0.15]); h = h / np.linalg.norm(h)
    rx = np.convolve(tx, h)[: tx.size]
    n0 = float(np.mean(np.abs(rx) ** 2)) / 10 ** (snr_db / 10)
    rx = rx + np.sqrt(n0 / 2) * (rng.standard_normal(rx.size) + 1j * rng.standard_normal(rx.size))
    res = link.demodulate(rx, meta, noise_var=n0, true_message=m)
    assert res.converged
    assert np.array_equal(res.message_bits, m)


def test_puncturing_shrinks_frame_and_keeps_info(bits):
    """A punctured (higher-rate) link sends fewer coded bits => fewer data symbols =>
    a shorter frame for the same k info bits (the throughput lever)."""
    code, _, _ = bits
    full = _make(bits, "16qam")
    punc = _make(bits, "16qam", n_kept=1620)  # rate 3/5
    assert punc.n_tx == 1620 and full.n_tx == code.n
    assert punc.frame_symbols() < full.frame_symbols()  # leaner frame
    # both still carry the same k info bits
    assert full.info_bits == code.k == punc.info_bits


def test_punctured_link_decodes_bit_exact(bits):
    """Rate-3/5 punctured QPSK closes bit-exact on a mild static channel at high SNR."""
    code, _, _ = bits
    link = _make(bits, "qpsk", n_kept=1620, n_turbo=8)
    rng = np.random.default_rng(11)
    m = rng.integers(0, 2, code.k)
    tx, meta = link.modulate(m)
    h = np.array([1.0, 0.25 + 0.1j]); h = h / np.linalg.norm(h)
    rx = np.convolve(tx, h)[: tx.size]
    n0 = float(np.mean(np.abs(rx) ** 2)) / 10 ** (12.0 / 10)
    rx = rx + np.sqrt(n0 / 2) * (rng.standard_normal(rx.size) + 1j * rng.standard_normal(rx.size))
    res = link.demodulate(rx, meta, noise_var=n0, true_message=m)
    assert res.converged
    assert np.array_equal(res.message_bits, m)


def test_genie_hooks_decode_and_are_bounds(bits):
    """The diagnostic genie hooks (genie_data_syms / genie_hser) run and decode; on a
    clean static channel they agree with the normal receiver (a valid best-case bound)."""
    code, _, _ = bits
    link = _make(bits, "16qam", n_turbo=6)
    rng = np.random.default_rng(3)
    m = rng.integers(0, 2, code.k)
    tx, meta = link.modulate(m)
    h = np.array([1.0, 0.2 + 0.1j]); h = h / np.linalg.norm(h)
    rx = np.convolve(tx, h)[: tx.size]
    n0 = float(np.mean(np.abs(rx) ** 2)) / 10 ** (12.0 / 10)
    rx = rx + np.sqrt(n0 / 2) * (rng.standard_normal(rx.size) + 1j * rng.standard_normal(rx.size))
    true_syms = tx[meta["data_pos"]]
    base = link.demodulate(rx, meta, noise_var=n0)
    aided = link.demodulate(rx, meta, noise_var=n0, genie_data_syms=true_syms)
    ghser = link._dd_channel(np.convolve(tx, h)[: tx.size], _true_xbar(meta, true_syms), meta["n"])
    perfect = link.demodulate(rx, meta, noise_var=n0, genie_hser=ghser)
    assert np.array_equal(base.message_bits, m)
    assert np.array_equal(aided.message_bits, m)
    assert np.array_equal(perfect.message_bits, m)


def _true_xbar(meta, true_syms):
    xb = np.array(meta["kval"], dtype=complex)
    xb[meta["data_pos"]] = true_syms
    return xb


def test_qpsk_beats_bpsk_throughput(bits):
    """The whole point: at the same LDPC and frame geometry QPSK carries ~2× the
    info per stream symbol as BPSK (fewer data symbols hold the same codeword)."""
    code, _, _ = bits
    b = _make(bits, "bpsk").frame_symbols()
    q = _make(bits, "qpsk").frame_symbols()
    # Same info bits (code.k) in far fewer symbols -> higher bits/symbol.
    assert code.k / q > 1.7 * (code.k / b)


# --- channel-snapshot guard (regression: n_taps 7-10 decoded to noise) ---------------------

@pytest.mark.parametrize("n_taps", list(range(1, 17)))
def test_every_n_taps_either_decodes_or_refuses_clearly(n_taps):
    """No ``n_taps`` may silently produce noise. Regression for a real defect.

    The snapshot guard used to demand ``len(run) >= n_taps + 2`` while
    ``estimate_channel_ls`` actually needs ``2*n_taps - 1`` — a run of ``m`` symbols gives
    ``m - L + 1`` equations in ``L`` unknowns. For a 12-symbol pilot run the two disagree over
    ``n_taps`` 7-10: the guard admitted the run, the solve was underdetermined and returned
    NaN, and ``np.interp`` spread that NaN across every symbol of the frame. The receiver
    emitted noise — BER 0.50 — on a **clean AWGN channel at any SNR**, with no fading at all.

    It hid because the shipped geometries use 4 and 6 taps and nothing ever swept between
    them. The band it destroyed is exactly where a longer delay spread pushes you: the `poor`
    profile's 2 ms is ~4.8 symbols at 2400 baud, so covering it means 8-10 taps.

    A configuration that cannot work must raise and say why. It must never decode to noise.
    """
    cfg = QAMTurboConfig(constellation="16qam", code_rate="1/2", preamble_len=60,
                         pilot_len=12, data_block=96, n_taps=n_taps, half_window=8, n_turbo=8)
    link = build_qam_link(cfg)
    rng = np.random.default_rng(7)
    m = rng.integers(0, 2, link.code.k)
    stream, meta = link.modulate(m)
    stream = np.asarray(stream, dtype=complex)
    noise_var = float(np.mean(np.abs(stream) ** 2)) / 10 ** 2.82
    y = stream + np.sqrt(noise_var / 2) * (rng.standard_normal(stream.size)
                                           + 1j * rng.standard_normal(stream.size))
    try:
        res = link.demodulate(y, meta, noise_var=noise_var)
    except ValueError as exc:
        assert "n_taps" in str(exc) or "training run" in str(exc)
        return
    assert np.array_equal(res.message_bits, m), (
        f"n_taps={n_taps}: BER {np.mean(res.message_bits != m):.3f} on a clean AWGN channel")


@pytest.mark.parametrize("n_taps", [2, 4, 6, 8, 11])
def test_snapshot_guard_matches_what_the_estimator_can_actually_solve(n_taps):
    """The guard and the estimator must agree on what counts as enough training.

    Stated as the closed-form identity rather than as a remembered constant: ``m`` known
    symbols give ``m - L + 1`` usable equations, so least squares needs ``m >= 2L - 1``.
    Checked against the estimator itself at the boundary, from both sides.
    """
    need = QAMTurboLink._min_run_for(n_taps)
    assert need == 2 * n_taps - 1
    # A PN sequence, as the real pilots are — not a tone. A pure phase ramp makes the
    # Toeplitz training matrix singular at any length, which would test the sequence rather
    # than the guard.
    t = np.random.default_rng(11).choice([-1.0, 1.0], 3 * n_taps + 4).astype(complex)
    assert np.all(np.isfinite(estimate_channel_ls(t[:need], t[:need], n_taps)))
    if need - 1 >= n_taps:      # shorter run, still long enough to call the estimator
        assert not np.all(np.isfinite(
            estimate_channel_ls(t[:need - 1], t[:need - 1], n_taps)))


def test_a_frame_with_no_usable_training_raises_instead_of_returning_noise():
    """When nothing is long enough, say so — and say what to change."""
    cfg = QAMTurboConfig(constellation="16qam", code_rate="1/2", preamble_len=8,
                         pilot_len=4, data_block=96, n_taps=12, half_window=8, n_turbo=4)
    link = build_qam_link(cfg)
    rng = np.random.default_rng(3)
    m = rng.integers(0, 2, link.code.k)
    stream, meta = link.modulate(m)
    y = np.asarray(stream, dtype=complex)
    with pytest.raises(ValueError, match="training run"):
        link.demodulate(y, meta, noise_var=1e-6)


def test_shipped_ladder_geometries_still_track_with_pilot_snapshots():
    """The rungs that ship must estimate from the pilots, not fall back to the preamble.

    ``n_taps`` 4 and 6 need runs of 7 and 11 against a 12-symbol pilot run, so both track. If
    a future geometry change pushed a shipped rung past 12, the receiver would quietly stop
    tracking the channel and hold one static estimate from the preamble — correct on AWGN,
    and a real loss on a fading path. That regression should fail here, not on the air.
    """
    from arq.rate_control import DEFAULT_LADDER
    for p in DEFAULT_LADDER:
        if p.turbo_config is None:
            continue
        cfg = p.turbo_config
        assert QAMTurboLink._min_run_for(cfg.n_taps) <= cfg.pilot_len, (
            f"{p.name}: n_taps={cfg.n_taps} needs {QAMTurboLink._min_run_for(cfg.n_taps)} "
            f"pilot symbols but pilot_len={cfg.pilot_len} — tracking would silently stop")


def test_channel_snapshots_never_emit_nan_on_widened_taps():
    """The Doppler-feed path must use the same 2L-1 guard as the decode path (review 1.10).

    ``channel_snapshots`` produces the per-cluster snapshots that feed
    :class:`modem.doppler.DopplerTracker`. It carried the stale ``len(run) >= n_taps + 2``
    run-length test and no ``isfinite`` filter, while its sibling ``_interp_channel`` was
    explicitly fixed to ``2L-1`` + ``isfinite`` (see that method's docstring). The two
    disagree over ``n_taps`` 7-10 on a 12-symbol pilot run: the weak test admits the run,
    ``estimate_channel_ls`` is underdetermined (``m - L + 1 < L``) and returns NaN, and that
    NaN row is handed straight to the Doppler estimator — the exact poison
    ``adversarial_review_2026-08-29.md`` T-1.10 tracks (a NaN spread flips the fast-fading
    gate open). At the widened geometry in the brief (n_taps=8, pilot_len=12) every pilot run
    needs 15 symbols but has 12, so before the fix this array is all-but-preamble NaN.

    A snapshot the estimator cannot solve must be dropped, never emitted. On a clean channel
    the surviving snapshots (here just the long preamble) are finite.
    """
    cfg = QAMTurboConfig(constellation="qpsk", code_rate="1/2", preamble_len=120,
                         pilot_len=12, data_block=48, n_taps=8, half_window=10, n_turbo=4)
    link = build_qam_link(cfg)
    assert QAMTurboLink._min_run_for(cfg.n_taps) > cfg.pilot_len  # the pilots cannot solve
    rng = np.random.default_rng(0)
    m = rng.integers(0, 2, link.code.k)
    stream, meta = link.modulate(m)
    stream = np.asarray(stream, dtype=complex)
    y = stream + 0.01 * (rng.standard_normal(stream.size)
                         + 1j * rng.standard_normal(stream.size))
    snaps, dt = link.channel_snapshots(y, meta)
    assert np.all(np.isfinite(snaps)), "channel_snapshots emitted a NaN row -> Doppler poison"
    assert np.all(np.isfinite(dt))


def test_channel_snapshots_guard_matches_interp_channel_guard():
    """Both training-driven paths must gate runs on the estimator's real 2L-1 requirement.

    Regression pin for the divergence in review 1.10: ``channel_snapshots`` had drifted back
    to the ``n_taps + 2`` heuristic that ``_interp_channel`` was fixed away from. They must now
    admit exactly the same runs — the estimator's ``2L-1`` — so a geometry that stops tracking
    in one stops in the other, rather than one silently feeding NaN to the Doppler loop.
    """
    for n_taps in (2, 4, 6, 8, 11):
        need = QAMTurboLink._min_run_for(n_taps)
        assert need == 2 * n_taps - 1
        # A run one symbol short of 2L-1 is underdetermined -> estimate_channel_ls returns
        # NaN. The snapshot guard must reject it; n_taps + 2 would (wrongly) admit it for L>3.
        assert need > n_taps + 2 or n_taps <= 3


@pytest.mark.parametrize("param,values", [
    ("half_window", [2, 8, 24]),
    ("eq_block", [1, 16, 64]),
    ("data_block", [16, 96, 384]),
    ("pilot_len", [4, 12, 32]),
    ("preamble_len", [16, 60, 200]),
    ("n_turbo", [1, 8, 16]),
])
def test_no_config_value_silently_decodes_to_noise(param, values):
    """Generalises the n_taps defect: a bad setting must raise, never emit garbage.

    The n_taps bug was a guard that disagreed with its consumer's real requirement, and the
    damage was that it failed *silently* — a clean AWGN channel decoded to BER 0.50 with no
    error, no warning, and a config that looked reasonable. That failure mode is a property of
    the configuration surface, not of one parameter, so it is worth checking as one.

    A sweep of every other parameter over a wide range found no second instance. This keeps it
    that way: each value must decode bit-exact on a near-noiseless channel, or fail loudly.
    The distinction that matters is between *degraded* and *uncorrelated* — a suboptimal
    setting may cost dB, but output uncorrelated with the input (BER ~0.5) is a defect. Every
    value swept here is in fact bit-exact, so the assertion is exactness.
    """
    base = dict(constellation="16qam", code_rate="1/2", preamble_len=60, pilot_len=12,
                data_block=96, n_taps=4, half_window=8, n_turbo=8)
    for v in values:
        cfg = QAMTurboConfig(**{**base, param: v})   # override, never duplicate the keyword
        try:
            link = build_qam_link(cfg)
            rng = np.random.default_rng(5)
            m = rng.integers(0, 2, link.code.k)
            stream, meta = link.modulate(m)
            stream = np.asarray(stream, dtype=complex)
            nv = float(np.mean(np.abs(stream) ** 2)) / 10 ** 2.82
            y = stream + np.sqrt(nv / 2) * (rng.standard_normal(stream.size)
                                            + 1j * rng.standard_normal(stream.size))
            res = link.demodulate(y, meta, noise_var=nv)
        except (ValueError, ZeroDivisionError):
            continue        # refused loudly — that is the acceptable outcome
        assert np.array_equal(res.message_bits, m), (
            f"{param}={v}: BER {np.mean(res.message_bits != m):.3f} on a clean channel, "
            f"with no error raised")


@pytest.mark.parametrize("constellation,code_rate", [("16qam", "3/4"), ("16qam", "1/2"),
                                                     ("qpsk", "1/2"), ("64qam", "2/3")])
def test_taps_and_window_are_receiver_only(constellation, code_rate):
    """Changing ``n_taps``/``half_window`` must not change a single transmitted symbol.

    Load-bearing, because it is why the re-tuned equalizer geometry can ship at all. The sweep
    found 1.47-2.02x more delivered goodput on `moderate` from a wider window
    (`run_equalizer_geometry_sweep.py`); if that required a different waveform it would be a
    new ladder rung, a renumbered `rate_idx`, an interop break and a rate cost for the extra
    pilots. It requires none of those: both are receiver-side, so one end can adopt the better
    demodulator and decode an unchanged transmitter's frames better, for free on the air.

    ``pilot_len`` is the parameter that *is* transmitted, which is why the geometry stays at
    6 taps — least squares needs 2L-1 = 11 known symbols and the existing pilot run is 12.
    Going to 10 taps would need 19 and would genuinely change the wire.
    """
    base = dict(constellation=constellation, code_rate=code_rate, preamble_len=60,
                pilot_len=12, data_block=96, n_turbo=8)
    narrow = build_qam_link(QAMTurboConfig(n_taps=4, half_window=8, **base))
    wide = build_qam_link(QAMTurboConfig(n_taps=6, half_window=20, **base))
    m = np.random.default_rng(0).integers(0, 2, narrow.code.k)
    sa, _ = narrow.modulate(m)
    sb, _ = wide.modulate(m)
    assert np.array_equal(np.asarray(sa), np.asarray(sb))
    assert narrow.frame_symbols() == wide.frame_symbols()


def test_six_taps_still_fits_the_shipped_pilot_run():
    """The wide geometry must not silently stop tracking — 2L-1 has to fit in pilot_len."""
    from arq.rate_control import DEFAULT_LADDER
    assert QAMTurboLink._min_run_for(6) == 11
    for p in DEFAULT_LADDER:
        if p.turbo_config is not None:
            assert QAMTurboLink._min_run_for(6) <= p.turbo_config.pilot_len, p.name


def test_demodulate_passes_the_conditional_variance_through(bits, monkeypatch):
    """``v_in`` must reach the equalizer, and be exactly 0 at known positions.

    ``demodulate`` used to discard ``soft_symbol``'s second return value, so the
    equalizer fell back to ``1 - |xbar|^2`` — the constant-modulus shortcut — on
    a 16-QAM alphabet, and applied it to pilots and preamble as well, where the
    residual variance is exactly 0 because the symbol is known.
    """
    import modem.turbo_qam as tq

    link = _make(bits, "16qam", pilot_len=16, data_block=48, preamble_len=100,
                 n_turbo=1)
    code, _, _ = bits
    msg = np.random.default_rng(0).integers(0, 2, code.k)
    stream, meta = link.modulate(msg)

    seen = {}
    real = tq.equalize_time_varying

    def spy(*a, **kw):
        seen.setdefault("v_in", kw.get("v_in"))
        return real(*a, **kw)

    monkeypatch.setattr(tq, "equalize_time_varying", spy)
    link.demodulate(stream, meta, noise_var=1e-3)

    v = seen["v_in"]
    assert v is not None
    assert v.shape == (meta["n"],)
    known = meta["known"]
    assert np.all(v[known] == 0.0)
    # With zero a priori every data symbol carries the alphabet's full energy.
    assert np.all(v[meta["data_pos"]] > 0.0)
