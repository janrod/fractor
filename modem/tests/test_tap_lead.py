"""The channel estimate's tap lead: inert at 0, and correct where it is not.

``docs/reference/prd_tap_alignment_2026-09-22.md`` §2 option A — the estimator fits lags
``−P … L−1−P`` instead of ``0 … L−1`` so it can hold energy arriving *before* the frame
anchor, which is the one direction this receiver is systematically biased in
(``docs/bench_results/timing_under_fading_2026-09-22.md``: the decoder tolerates
−4…−1 symbols 32/32 at every rung and +1 symbol 0/32).

Two things are asserted here and they are the whole contract:

1. **``tap_lead = 0`` is byte-identical to the code before the field existed.** Option A is
   a default-off switch; if any of these drift, every published figure moves.
2. **The estimator and the equalizer agree on what index ``j`` means.** A lead changes the
   *indexing contract* between them: the estimate's element ``j`` becomes lag ``j − P``, the
   equalizer's desired-symbol column moves to ``nw + P``, and its soft reconstruction shifts
   by ``P``. Getting that wrong looks like a working change that quietly mis-equalizes, so
   each half is pinned against the other on a channel that is PURE pre-cursor — a channel
   the causal contract cannot represent at any tap count.
"""

from __future__ import annotations

import numpy as np
import pytest

from modem.channel_est import estimate_channel_ls
from modem.turbo_eq import equalize_time_varying
from modem.turbo_eq_fs import equalize_time_varying_fs
from modem.turbo_link import TurboLinkConfig
from modem.turbo_qam import QAMTurboConfig


def _pn(n: int, seed: int) -> np.ndarray:
    return (1 - 2 * np.random.default_rng(seed).integers(0, 2, n)).astype(complex)


def _receive(x: np.ndarray, h: np.ndarray, lead: int) -> np.ndarray:
    """``y[n] = Σ_j h[j]·x[n + lead − j]`` — the led channel model, computed directly.

    Zero-padded at both ends so the model holds at every n in range; this is the reference
    the estimator and the equalizer are both measured against, written once.
    """
    n = x.size
    L = h.size
    y = np.zeros(n, dtype=complex)
    for j in range(L):
        s = lead - j                      # lag = j − lead, so y[n] reads x[n + lead − j]
        src = np.zeros(n, dtype=complex)
        lo, hi = max(0, -s), min(n, n - s)
        if lo < hi:
            src[lo:hi] = x[lo + s : hi + s]
        y += h[j] * src
    return y


# --------------------------------------------------------------------------- #
# 1. Inertness at lead 0
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("n_taps", [2, 3, 6, 12])
def test_estimate_channel_ls_lead_zero_is_byte_identical(n_taps):
    """``lead=0`` must be the strictly causal fit, to the last bit of the mantissa."""
    t = _pn(120, seed=4)
    h = np.array([0.8 + 0.1j, -0.3, 0.2 - 0.4j, 0.05, 0.0, 0.0])[:n_taps]
    y = _receive(t, h, lead=0) + 0.01 * _pn(120, seed=5)
    causal = estimate_channel_ls(y, t, n_taps, ridge=1e-3)
    led0 = estimate_channel_ls(y, t, n_taps, ridge=1e-3, lead=0)
    assert np.array_equal(causal, led0)


def test_equalize_time_varying_lead_zero_is_byte_identical():
    """The equalizer's default path must not move when the parameter is left alone."""
    rng = np.random.default_rng(11)
    n, L = 400, 4
    x = (1 - 2 * rng.integers(0, 2, n)).astype(complex)
    h = np.array([1.0, 0.4, -0.2, 0.05])
    y = _receive(x, h, lead=0) + 0.05 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    hser = np.tile(h.astype(complex), (n, 1))
    a = equalize_time_varying(y, hser, 0.005, half_window=10, block=16)
    b = equalize_time_varying(y, hser, 0.005, half_window=10, block=16, tap_lead=0)
    assert np.array_equal(a, b)


def test_equalize_time_varying_fs_lead_zero_is_byte_identical():
    rng = np.random.default_rng(12)
    n, L = 300, 3
    x = (1 - 2 * rng.integers(0, 2, n)).astype(complex)
    h0 = np.array([1.0, 0.3, -0.1])
    h1 = np.array([0.6, 0.5, 0.0])
    y0 = _receive(x, h0, lead=0)
    y1 = _receive(x, h1, lead=0)
    hs = [np.tile(h0.astype(complex), (n, 1)), np.tile(h1.astype(complex), (n, 1))]
    a = equalize_time_varying_fs([y0, y1], hs, 0.01, half_window=8, block=16)
    b = equalize_time_varying_fs([y0, y1], hs, 0.01, half_window=8, block=16, tap_lead=0)
    assert np.array_equal(a, b)


def test_shipped_configs_default_to_no_lead():
    """Option A is DEFAULT OFF. Both config families, and every coherent rung on the ladder."""
    from arq.rate_control import DEFAULT_LADDER

    assert QAMTurboConfig().tap_lead == 0
    assert TurboLinkConfig().tap_lead == 0
    for i, op in enumerate(DEFAULT_LADDER):
        if op.turbo_config is not None:
            assert op.turbo_config.tap_lead == 0, f"rung {i} ({op.name}) ships a tap lead"


# --------------------------------------------------------------------------- #
# 2. Correctness where the lead is not zero
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("lead", [1, 2, 3])
def test_led_ls_recovers_a_precursor_channel_the_causal_fit_cannot(lead):
    """A channel with energy at lag −``lead`` is recovered exactly, and only with the lead.

    Noiseless, so the led fit is the exact solution: the residual is an LS diagnostic, not a
    tolerance. The causal arm is the control — it is handed the same observation and cannot
    place the energy, so its residual stays at O(1) of the received power.
    """
    t = _pn(200, seed=7)
    L = 6
    h_true = np.zeros(L, dtype=complex)
    h_true[0] = 1.0                 # all the energy at the most NEGATIVE lag, −lead
    h_true[lead + 1] = 0.3          # plus one post-cursor ray, so the fit is not degenerate
    y = _receive(t, h_true, lead=lead)

    led = estimate_channel_ls(y, t, L, ridge=0.0, lead=lead)
    assert np.allclose(led, h_true, atol=1e-6), f"led fit missed: {led}"

    causal = estimate_channel_ls(y, t, L, ridge=0.0, lead=0)
    resid = np.linalg.norm(y - _receive(t, causal, lead=0)) / np.linalg.norm(y)
    assert resid > 0.3, f"causal fit should not represent a lag −{lead} channel (resid {resid})"


@pytest.mark.parametrize("lead", [1, 2])
def test_equalizer_and_estimator_share_the_same_index_contract(lead):
    """Estimate → equalize on a pre-cursor channel: led decodes the bits, causal does not.

    This is the test the indexing contract needs. Both arms see the SAME observation; the
    led arm fits with ``lead`` and equalizes with ``tap_lead=lead``, the causal arm does
    neither. Scored on raw LLR sign agreement with the transmitted BPSK symbols (no FEC), at
    a high SNR so a failure is the alignment and not the noise.
    """
    rng = np.random.default_rng(21 + lead)
    n, L = 1200, 6
    x = (1 - 2 * rng.integers(0, 2, n)).astype(complex)
    h_true = np.zeros(L, dtype=complex)
    h_true[0] = 1.0
    h_true[lead + 1] = 0.35
    noise = 0.02 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    y = _receive(x, h_true, lead=lead) + noise
    nvar = float(np.mean(np.abs(noise) ** 2))

    h_led = estimate_channel_ls(y, x, L, ridge=1e-6, lead=lead)
    le_led = equalize_time_varying(y, np.tile(h_led, (n, 1)), nvar, half_window=10,
                                   block=16, tap_lead=lead)
    agree_led = float(np.mean(np.sign(le_led) == np.sign(x.real)))

    h_causal = estimate_channel_ls(y, x, L, ridge=1e-6, lead=0)
    le_causal = equalize_time_varying(y, np.tile(h_causal, (n, 1)), nvar, half_window=10,
                                      block=16)
    agree_causal = float(np.mean(np.sign(le_causal) == np.sign(x.real)))

    assert agree_led > 0.99, f"led chain should be essentially error-free, got {agree_led}"
    assert agree_causal < 0.75, (
        f"causal chain should lose a pure pre-cursor channel, got {agree_causal}")


def test_a_lead_mismatched_between_estimator_and_equalizer_is_wrong():
    """The failure mode the one-config-field rule exists to prevent, pinned as a fact.

    A led estimate read by a causal equalizer (or the reverse) mis-equalizes rather than
    raising. That is why ``tap_lead`` is threaded from a single config field to both halves
    and never passed per call site.
    """
    rng = np.random.default_rng(33)
    n, L, lead = 1200, 6, 2
    x = (1 - 2 * rng.integers(0, 2, n)).astype(complex)
    h_true = np.zeros(L, dtype=complex)
    h_true[0] = 1.0
    h_true[lead + 1] = 0.35
    noise = 0.02 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    y = _receive(x, h_true, lead=lead) + noise
    nvar = float(np.mean(np.abs(noise) ** 2))
    h_led = estimate_channel_ls(y, x, L, ridge=1e-6, lead=lead)

    matched = equalize_time_varying(y, np.tile(h_led, (n, 1)), nvar, half_window=10,
                                    block=16, tap_lead=lead)
    mismatched = equalize_time_varying(y, np.tile(h_led, (n, 1)), nvar, half_window=10,
                                       block=16, tap_lead=0)
    assert float(np.mean(np.sign(matched) == np.sign(x.real))) > 0.99
    assert float(np.mean(np.sign(mismatched) == np.sign(x.real))) < 0.75


# --------------------------------------------------------------------------- #
# 3. The refusals — a half-applied indexing contract must not be constructible
# --------------------------------------------------------------------------- #
def test_a_lead_cannot_reach_or_exceed_the_span():
    with pytest.raises(ValueError, match="tap_lead"):
        QAMTurboConfig(n_taps=6, tap_lead=6)
    with pytest.raises(ValueError, match="tap_lead"):
        QAMTurboConfig(n_taps=6, tap_lead=-1)
    with pytest.raises(ValueError, match="tap_lead"):
        TurboLinkConfig(n_taps=6, tap_lead=6)
    with pytest.raises(ValueError, match="lead"):
        estimate_channel_ls(_pn(50, 1), _pn(50, 1), 6, lead=6)
    with pytest.raises(ValueError, match="tap_lead"):
        equalize_time_varying(np.zeros(50, dtype=complex), np.zeros((50, 4), dtype=complex),
                              0.1, tap_lead=4)


def test_the_estimators_that_do_not_implement_the_lead_refuse_it():
    """Wiener / BEM / Kalman and ``auto_taps`` index causally, so they refuse a lead.

    They would keep fitting lags 0…L−1 while the equalizer read them as −P…L−1−P: a silent
    mis-equalization, which is the class of defect this repo has been bitten by twice.
    """
    for est in ("wiener", "bem", "kalman"):
        with pytest.raises(ValueError, match="estimator"):
            TurboLinkConfig(n_taps=6, tap_lead=2, estimator=est)
    with pytest.raises(ValueError, match="auto_taps"):
        TurboLinkConfig(n_taps=6, tap_lead=2, auto_taps=True)


# --------------------------------------------------------------------------- #
# 4. Reachability of the switch through the deployable's own plumbing
# --------------------------------------------------------------------------- #
def test_widened_dd_span_recovers_a_two_sided_long_channel_the_shipped_span_cannot():
    """``dd_n_taps`` + ``dd_pre_taps`` fit lags ``−pre … dd_n_taps − 1``: a noiseless channel with
    a precursor 8 symbols ahead and an echo 9 behind (two equal paths 4.2 ms apart at 2000 Bd,
    seen from either one) comes back exactly from true symbols. The shipped 6-tap fit is the
    control: it cannot place either ray, so its residual stays O(1)."""
    from modem.turbo_qam import build_qam_link
    pre, post = 10, 12
    link = build_qam_link(QAMTurboConfig(constellation="qpsk", n_taps=6, dd_n_taps=post,
                                         dd_pre_taps=pre))
    x = _pn(1200, seed=11)
    h_true = np.zeros(pre + post, dtype=complex)
    h_true[pre - 8] = 0.8             # lag −8: the earlier path
    h_true[pre] = 1.0                 # lag 0: the anchor
    h_true[pre + 9] = 0.6j            # lag +9: the later path
    y = _receive(x, h_true, lead=pre)

    wide = link._dd_channel(y, x, x.size, lead=pre, n_taps=post)
    assert wide.shape == (x.size, pre + post)
    assert np.allclose(wide[200:1000], h_true[None, :], atol=1e-6)

    narrow = link._dd_channel(y, x, x.size, lead=0)
    assert narrow.shape == (x.size, 6)
    resid = np.linalg.norm(y - _receive(x, narrow[600], lead=0)) / np.linalg.norm(y)
    assert resid > 0.3, f"a 6-tap causal fit should not represent lags −8 and +9 (resid {resid})"


def test_dd_span_defaults_off_and_never_narrows_the_trained_span():
    """Default ``None`` / 0 is the shipped receiver; a DD span below ``n_taps`` is refused."""
    cfg = QAMTurboConfig()
    assert cfg.dd_n_taps is None and cfg.dd_pre_taps == 0
    with pytest.raises(ValueError, match="dd_n_taps"):
        QAMTurboConfig(n_taps=6, dd_n_taps=4)


def test_long_delay_fit_ships_where_measured_and_is_receiver_only():
    """Owner gate 2026-10-10: the DD long-delay fit is the default where it is measured to help without
    a `ccir_moderate` cost, and off on rung 0 (structural); rung v4-5 with a +-20 window and rung v4-2 with 12
    turbo passes and a 128-symbol DD window (2026-10-11). Owner gate 2026-10-13 (R-eq at 6 ms,
    `req_6ms_2026-10-12.md`): rungs 1/2/3/10/11/12/13 fit lags -12...13 and rungs 2/3/10/13 equalize over
    a half-window of 14; the retired rungs v4-2/v4-4/v4-5/v4-7 keep the -10...11 fit. R-eq-22 (2026-10-17,
    `req_eq22_2026-10-17.md`): rung 10 drops the fit and keeps the half-window 14. Receiver-only: a link
    with and without either transmits the identical stream."""
    from dataclasses import replace
    from arq.rate_control import DD_LONG_DELAY, DD_LONG_DELAY_6MS, DEFAULT_LADDER
    from modem.turbo_qam import build_qam_link
    rungs = (0, 2, 3, 10, 11, 12, 13)           # every coherent rung (v5 indices; rung 1 deleted 2026-12-10)
    pre = {i: DEFAULT_LADDER[i].turbo_config.dd_pre_taps for i in rungs}
    # the 4.2 ms fit rode only the v4 rungs 2/4/5/7, all retired; every kept DD rung carries the 6 ms span
    assert {i for i, p in pre.items() if p == DD_LONG_DELAY["dd_pre_taps"]} == set()
    assert {i for i, p in pre.items() if p == DD_LONG_DELAY_6MS["dd_pre_taps"]} == {2, 3, 11, 12, 13}
    assert pre[0] == pre[10] == 0
    assert DEFAULT_LADDER[10].turbo_config.dd_n_taps is None
    assert {i for i in rungs if DEFAULT_LADDER[i].turbo_config.half_window == 14} == {2, 3, 10, 13}
    for r in (3, 10):
        cfg = DEFAULT_LADDER[r].turbo_config
        bare = replace(cfg, dd_n_taps=None, dd_pre_taps=0, dd_tap_threshold=0.0, half_window=10)
        msg = np.random.default_rng(3).integers(0, 2, build_qam_link(cfg).code.k)
        a, _ = build_qam_link(cfg).modulate(msg)
        b, _ = build_qam_link(bare).modulate(msg)
        assert np.array_equal(a, b)
