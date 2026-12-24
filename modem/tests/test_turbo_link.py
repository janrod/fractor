"""Tests for the end-to-end fading turbo link.

Frame-geometry checks are cheap and deterministic; the end-to-end fading test is
kept to a couple of blocks (the full pipeline is expensive) at a comfortable SNR,
asserting the link closes on a fading channel.
"""

from __future__ import annotations

import numpy as np
import pytest

from channel_sim import get_profile
from channel_sim.watterson import WattersonChannel
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.turbo_link import TurboLink, TurboLinkConfig


@pytest.fixture(scope="module")
def link_bits():
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)
    return code, il, dec


def test_frame_layout(link_bits):
    code, il, dec = link_bits
    cfg = TurboLinkConfig(n_taps=6, pilot_len=20, data_block=48, preamble_len=100)
    link = TurboLink(code, il, dec, cfg)
    rng = np.random.default_rng(0)
    m = rng.integers(0, 2, code.k)
    stream, meta = link.modulate(m)
    known, dpos = meta["known"], meta["data_pos"]
    # All codeword symbols are placed at data positions, disjoint from pilots.
    assert dpos.size == code.n
    assert not known[dpos].any()
    # Preamble is known; every symbol is either known or a data symbol.
    assert known[:100].all()
    assert known.sum() + dpos.size == meta["n"]


def test_auto_taps_matches_channel_and_is_safe(link_bits):
    """Adaptive tap selection: pick few taps on a flat channel, enough on multipath.

    Over-provisioning n_taps injects empty-tap estimation noise into the equalizer
    (~2 dB loss on a near-flat channel, docs/bench_results/coherent_depth_ota.md).
    auto_taps chooses the effective tap count per frame from the pilot delay-power
    profile: it must collapse to the fractional-delay floor (2) on a single-tap
    channel yet keep the significant echoes on real multipath — and decode either way.
    """
    code, il, dec = link_bits
    link = TurboLink(code, il, dec, TurboLinkConfig(n_taps=8, n_turbo=6, auto_taps=True))
    rng = np.random.default_rng(4)
    msg = rng.integers(0, 2, code.k)
    stream, meta = link.modulate(msg)
    s = np.asarray(stream)
    kval = np.asarray(meta["kval"], dtype=complex)
    known = np.asarray(meta["known"], dtype=bool)

    def run(h, snr_db):
        y = np.convolve(s, h)[: s.size]
        es = np.mean(np.abs(y) ** 2)
        n0 = es / 10 ** (snr_db / 10)
        y = y + np.sqrt(n0 / 2) * (rng.standard_normal(y.size) + 1j * rng.standard_normal(y.size))
        L = link._select_taps(y.astype(complex), kval, known)
        res = link.demodulate(y, meta, noise_var=n0, true_message=msg)
        return L, np.array_equal(res.message_bits, msg)

    # Flat (single-tap) channel -> collapses to the fractional-delay floor of 2, decodes.
    L_flat, ok_flat = run(np.array([1.0], dtype=complex), 8.0)
    assert L_flat == 2
    assert ok_flat
    # Multipath (rays at delays 0 and 2) -> keeps enough taps to span the echo, decodes.
    L_mp, ok_mp = run(np.array([1.0, 0.0, 0.6], dtype=complex), 8.0)
    assert L_mp >= 3
    assert ok_mp
    # Default off: the effective tap count is exactly cfg.n_taps (no behaviour change).
    off = TurboLink(code, il, dec, TurboLinkConfig(n_taps=8, n_turbo=6))
    off.demodulate(np.convolve(s, np.array([1.0], complex))[: s.size], meta, noise_var=0.1)
    assert off._n_taps == 8


def test_receiver_recovers_known_pilots_position():
    # The receiver reconstructs pilot values from the frame geometry; the data
    # symbols recovered from their positions must equal the transmitted bits.
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)
    link = TurboLink(code, il, dec, TurboLinkConfig(pilot_len=20, data_block=64))
    rng = np.random.default_rng(1)
    m = rng.integers(0, 2, code.k)
    stream, meta = link.modulate(m)
    ci = il.interleave(code.encode(m))
    recovered = (stream[meta["data_pos"]].real < 0).astype(int)
    assert np.array_equal(recovered, ci)


def test_wiener_smoother_denoises_and_adapts():
    # The Wiener tap smoother must (a) denoise a Gaussian-Doppler tap, and (b) at
    # high Doppler beat a large fixed moving average (which goes stale) — the
    # adaptivity that defends the deep floor as Doppler rises.
    from channel_sim.watterson import gaussian_doppler_process
    from modem.turbo_link import _wiener_smooth

    rng = np.random.default_rng(0)
    sr, n = 2400.0, 6000

    def relerr(est, truth):
        return np.mean(np.abs(est - truth) ** 2) / np.mean(np.abs(truth) ** 2)

    for dop in (0.5, 3.0):
        g = gaussian_doppler_process(n, sr, dop, rng=rng)
        noise = 0.7 * (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
        obs = g + noise
        w = _wiener_smooth(obs, dop, sr)
        assert relerr(w, g) < 0.1  # strong denoising
        assert relerr(w, g) < relerr(obs, g)  # better than raw
    # At high Doppler, a big fixed average is stale; Wiener must beat it.
    g = gaussian_doppler_process(n, sr, 3.0, rng=rng)
    obs = g + 0.7 * (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    big_avg = np.convolve(obs, np.ones(1500) / 1500, "same")
    assert relerr(_wiener_smooth(obs, 3.0, sr), g) < relerr(big_avg, g)


def test_kalman_tracks_fading_two_ray_channel():
    # The causal Kalman tracker must follow a fast-fading 2-ray channel from noisy
    # observations of known symbols (the fast-fading estimator, docs/
    # fast_fading_analysis.md). Direct channel-tracking check, no decode.
    from channel_sim.watterson import gaussian_doppler_process

    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)
    dop = 5.0
    link = TurboLink(code, il, dec,
                     TurboLinkConfig(n_taps=16, estimator="kalman", doppler_hz=dop))
    rng = np.random.default_rng(0)
    n = 4000
    x = (1 - 2 * rng.integers(0, 2, n)).astype(complex)  # known ±1 symbols
    d = 10  # second ray at delay 10
    g0 = gaussian_doppler_process(n, 2400.0, dop, rng=rng)
    g1 = gaussian_doppler_process(n, 2400.0, dop, rng=rng) / np.sqrt(2)
    xd = np.concatenate([np.zeros(d, dtype=complex), x])[:n]
    y_clean = g0 * x + g1 * xd
    s2 = 0.1 * float(np.mean(np.abs(y_clean) ** 2))
    y = y_clean + np.sqrt(s2 / 2) * (rng.standard_normal(n) + 1j * rng.standard_normal(n))
    link._noise = s2
    hser = link._kalman_channel(y, x, n)
    # Reconstruct the tracked channel output and compare to the clean signal.
    yhat = hser[:, 0] * x + hser[:, d] * xd
    sl = slice(200, n - 200)
    relerr = np.mean(np.abs(yhat[sl] - y_clean[sl]) ** 2) / np.mean(np.abs(y_clean[sl]) ** 2)
    assert relerr < 0.2  # tracks the fade well below the 10% noise level's naive floor


def test_spread_frame_despreads_to_coded_bits():
    # With spreading, the transmitted data chips must despread back to the coded
    # bits (plumbing check for the robust-mode integration).
    from modem.robust_mode import despread_llr

    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)
    R = 4
    link = TurboLink(code, il, dec, TurboLinkConfig(spread_factor=R, data_block=48))
    rng = np.random.default_rng(2)
    m = rng.integers(0, 2, code.k)
    stream, meta = link.modulate(m)
    ci = il.interleave(code.encode(m))
    # Treat the transmitted chip values as (noiseless) LLRs and despread.
    chip_vals = stream[meta["data_pos"]].real
    combined = despread_llr(chip_vals, R, link.cfg.spread_seed)
    assert np.array_equal((combined < 0).astype(int), ci)


def test_spread_factor_must_divide_data_block():
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=12, alpha=0.8)
    with pytest.raises(ValueError):
        TurboLink(code, il, dec, TurboLinkConfig(spread_factor=5, data_block=48))


def test_beachhead_path_closes_on_easy_channel(link_bits):
    # Exercise the beachhead bootstrap path (hard-promote confident coded bits to
    # pilots): on an easy channel at comfortable SNR it must still close cleanly,
    # confirming the alternate decision-feedback path is wired correctly.
    code, il, dec = link_bits
    cfg = TurboLinkConfig(n_taps=6, half_window=10, pilot_len=20, data_block=48,
                          preamble_len=200, n_turbo=8, beachhead_llr=6.0)
    link = TurboLink(code, il, dec, cfg)
    prof = get_profile("moderate")
    rng = np.random.default_rng(11)
    esn0 = code.rate * 10 ** (10.0 / 10)
    m = rng.integers(0, 2, code.k)
    stream, meta = link.modulate(m)
    faded = WattersonChannel(prof, fs=2400.0, rng=rng).apply(stream)
    s2 = float(np.mean(np.abs(faded) ** 2)) / esn0
    y = faded + np.sqrt(s2 / 2) * (
        rng.standard_normal(len(stream)) + 1j * rng.standard_normal(len(stream))
    )
    res = link.demodulate(y, meta, noise_var=s2, true_message=m)
    assert np.array_equal(res.message_bits, m)


@pytest.mark.slow
def test_link_closes_on_fading_channel(link_bits):
    code, il, dec = link_bits
    cfg = TurboLinkConfig(n_taps=6, half_window=10, pilot_len=20, data_block=48,
                          preamble_len=200, n_turbo=8)
    link = TurboLink(code, il, dec, cfg)
    prof = get_profile("moderate")
    rng = np.random.default_rng(11)
    ebn0 = 10.0
    esn0 = code.rate * 10 ** (ebn0 / 10)
    errs = 0
    for _ in range(2):
        m = rng.integers(0, 2, code.k)
        stream, meta = link.modulate(m)
        faded = WattersonChannel(prof, fs=2400.0, rng=rng).apply(stream)
        s2 = float(np.mean(np.abs(faded) ** 2)) / esn0
        y = faded + np.sqrt(s2 / 2) * (
            rng.standard_normal(len(stream)) + 1j * rng.standard_normal(len(stream))
        )
        res = link.demodulate(y, meta, noise_var=s2, true_message=m)
        errs += int(np.sum(res.message_bits != m))
    assert errs == 0  # link closes cleanly on a moderate fading channel @10 dB


def test_channel_snapshots_uses_2L_minus_1_pilot_runs(link_bits):
    """Pin the LS estimator's real run requirement (2L-1) in ``channel_snapshots``.

    Regression pin for the Fable review: the pilot-run gate was ``len(run) < n_taps + 2``,
    which at the deployed ``n_taps=2`` demanded 4 pilots where the least-squares fit needs
    only ``2L-1 = 3`` (a run of 3 gives rows ``L-1..2`` = 2 equations in 2 unknowns —
    determined). Those 3-pilot clusters were silently dropped, thinning the Doppler feed;
    now they are used. Mirrors ``QAMTurboLink.channel_snapshots`` (2L-1 + isfinite).
    """
    code, il, dec = link_bits
    link = TurboLink(code, il, dec, TurboLinkConfig(n_taps=2))
    assert link._n_taps == 2
    assert link._min_run_for(2) == 3  # 2L-1, the estimator's real floor

    # Three known pilot clusters of EXACTLY 3 symbols each (the boundary length), spaced by
    # unknown data gaps. Over a flat unit channel the LS fit is well determined and finite.
    rng = np.random.default_rng(7)
    n = 21
    known = np.zeros(n, dtype=bool)
    kval = np.zeros(n, dtype=complex)
    starts = (0, 9, 18)
    for st in starts:
        pil = (1 - 2 * rng.integers(0, 2, 3)).astype(complex)  # ±1 BPSK pilots
        known[st:st + 3] = True
        kval[st:st + 3] = pil
    y = kval.copy()  # flat unit channel, noiseless
    y[~known] = (rng.standard_normal((~known).sum())
                 + 1j * rng.standard_normal((~known).sum()))  # data: irrelevant to the gate

    snaps, dt_symbols = link.channel_snapshots(y, {"known": known, "kval": kval})
    # All three 3-pilot runs are USED (old `< n_taps + 2` == `< 4` gate would have dropped
    # every one and raised "not enough pilot clusters"). Values are ridge-biased at this
    # boundary length, so the pin is on the run being ADMITTED and finite, not on the taps.
    assert snaps.shape == (3, 2)
    assert np.all(np.isfinite(snaps))
    assert dt_symbols == pytest.approx(9.0)  # cluster-centre spacing

    # Failing-then-green witness: the old weak gate (`< self._n_taps + 2`) dropped every
    # 3-pilot run and raised. Reproduce that gate here to lock the regression direction.
    old_gate_kept = [st for st in starts if not (3 < link._n_taps + 2)]
    assert old_gate_kept == []  # old threshold admitted none of the boundary-length runs


# --- Pilot-run length gate (P2 2.7 / R6) --------------------------------------
#
# ``_select_taps`` and ``_interp_channel`` tested pilot runs against
# ``n_taps + 2`` where ``estimate_channel_ls`` needs ``2L - 1``, and neither
# filtered a non-finite snapshot. The result was a dead band
# ``L in [ceil((pilot_len+2)/2), pilot_len-2]`` — 13...22 at the default
# ``pilot_len=24`` — inside which 96.7% of the interpolated channel is NaN, and,
# with ``auto_taps=True``, a tap selector that is non-monotonic in ``n_taps``.
# The live exposure is ``scripts/run_frac_spaced_station.py --n-taps``, which is
# exactly the knob the open "n_taps=2 vs 8.8 ms ~= 21 symbols" question points at.


def _wide_tap_link(n_taps: int, *, auto_taps: bool = False):
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=25, alpha=0.8)
    cfg = TurboLinkConfig(n_taps=n_taps, pilot_len=24, preamble_len=200, n_turbo=4,
                          auto_taps=auto_taps)
    return TurboLink(code, il, dec, cfg)


def test_interp_channel_is_finite_at_a_wide_tap_geometry():
    """21 taps at pilot_len 24 must decode, not interpolate NaN over the frame."""
    link = _wide_tap_link(21)
    rng = np.random.default_rng(5)
    msg = rng.integers(0, 2, link.code.k).astype(int)
    tx, meta = link.modulate(msg)
    nv = 1e-4
    r = np.random.default_rng(9)
    rx = tx + np.sqrt(nv / 2) * (r.standard_normal(tx.size)
                                 + 1j * r.standard_normal(tx.size))
    res = link.demodulate(rx, meta, noise_var=nv)
    assert np.array_equal(np.asarray(res.message_bits).astype(int), msg)


def test_select_taps_finds_a_real_echo_at_a_wide_tap_maximum():
    """Asking for MORE taps must not return FEWER.

    On a 2-ray channel (1.0 + 0.7 at 8 symbols) every pilot cluster's LS came
    back NaN inside the dead band, the averaged PDP was NaN, ``pdp >= thr`` was
    false everywhere, and the real 8-symbol ray was discarded with no warning
    and no NaN downstream — because ``self._n_taps`` had silently collapsed to
    ``auto_taps_min``. Separate from the NaN test above, which cannot see it.
    """
    echo_delay, echo_amp = 8, 0.7
    link = _wide_tap_link(16, auto_taps=True)
    rng = np.random.default_rng(5)
    msg = rng.integers(0, 2, link.code.k).astype(int)
    tx, meta = link.modulate(msg)
    h = np.zeros(echo_delay + 1, dtype=complex)
    h[0], h[echo_delay] = 1.0, echo_amp
    y = np.convolve(tx, h)[: tx.size]
    nv = 1e-3
    r = np.random.default_rng(9)
    y = y + np.sqrt(nv / 2) * (r.standard_normal(y.size) + 1j * r.standard_normal(y.size))
    link.demodulate(y, meta, noise_var=nv)
    # The ray sits at tap 8, so a selector that sees it keeps at least 9 taps.
    assert link._n_taps >= 9


def test_min_run_for_is_the_estimator_requirement_everywhere():
    """All three pilot-run gates use 2L-1, so the third cannot drift back.

    Structural, by source inspection: ``_select_taps``, ``_interp_channel`` and
    ``channel_snapshots`` must each compute their threshold from
    ``_min_run_for`` and none may carry the stale ``n_taps + 2`` heuristic.
    Comments and docstrings are stripped first, so the prose that *explains* the
    old heuristic does not read as the heuristic.
    """
    import ast
    import inspect
    import textwrap

    for name in ("_select_taps", "_interp_channel", "channel_snapshots"):
        fn = ast.parse(textwrap.dedent(inspect.getsource(
            getattr(TurboLink, name)))).body[0]
        if (fn.body and isinstance(fn.body[0], ast.Expr)
                and isinstance(fn.body[0].value, ast.Constant)):
            fn.body = fn.body[1:]           # drop the docstring
        code = ast.unparse(fn)              # drops comments too
        assert "_min_run_for(" in code, name
        assert "n_taps + 2" not in code, name


def test_every_scripts_turbo_link_geometry_can_estimate_its_taps():
    """A tripwire over ``scripts/``: no harness may pin an unsatisfiable geometry.

    ``TurboLinkConfig(n_taps=L, pilot_len=P)`` with ``2L - 1 > P`` cannot fit a
    single pilot cluster; the frame then rides on the preamble cluster alone (a
    constant channel) with nothing saying so. Static ``ast`` walk over literal
    keyword arguments — a computed ``n_taps`` (a CLI flag) is skipped, which is
    why ``run_frac_spaced_station.py --n-taps`` needs the two tests above too.

    One site is exempt and named, not suppressed:
    ``run_turbo_robust_acq_validation.py`` pins ``n_taps=24`` at the default
    ``pilot_len=24``, so every pilot cluster is underdetermined and the frame
    rides on the 200-symbol preamble cluster alone (a constant channel over the
    frame). That is a real finding about that harness's geometry, but the file
    belongs to ``scripts/`` and not to this change; listing it here keeps it
    visible while still failing on any NEW offender.
    """
    import ast
    from pathlib import Path

    # site -> why it is known-unsatisfiable. Add nothing here without a reason.
    known_unsatisfiable = {
        "run_turbo_robust_acq_validation.py:61":
            "n_taps=24 at pilot_len=24: runs on the preamble cluster alone",
    }
    root = Path(__file__).resolve().parents[2] / "scripts"
    offenders = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "TurboLinkConfig"):
                continue
            kw = {k.arg: k.value for k in node.keywords if k.arg}
            n_taps, pilot_len = kw.get("n_taps"), kw.get("pilot_len")
            if not (isinstance(n_taps, ast.Constant) and isinstance(n_taps.value, int)):
                continue
            p = (pilot_len.value if isinstance(pilot_len, ast.Constant)
                 else TurboLinkConfig.pilot_len)
            if TurboLink._min_run_for(n_taps.value) > p:
                site = f"{path.name}:{node.lineno}"
                if site in known_unsatisfiable:
                    continue
                offenders.append(f"{site} n_taps={n_taps.value} pilot_len={p} "
                                 f"needs {TurboLink._min_run_for(n_taps.value)}")
    assert offenders == [], offenders


def test_wiener_noise_floor_estimates_the_mean_not_the_median():
    """``_wiener_smooth``'s out-of-band floor is a MEAN power, not a median.

    ``|S_k|^2`` is exponentially distributed for white noise, and an
    exponential's median is ``ln 2 = 0.6931`` of its mean — so the raw median
    under-states the floor by 1.443x (1.59 dB) and the Wiener gain passes more
    estimation noise than the design intends. The pin is on the smoother's own
    output: it must match the closed form built on the corrected floor, and not
    the one built on the raw median.
    """
    from modem.turbo_link import _wiener_smooth

    rng = np.random.default_rng(2)
    m, sample_rate, doppler_hz = 4096, 100.0, 1.0
    sigma2 = 0.37  # known per-sample noise power
    obs = np.sqrt(sigma2 / 2) * (rng.standard_normal(m) + 1j * rng.standard_normal(m))

    def closed_form(n0):
        S = np.fft.fft(obs)
        f = np.fft.fftfreq(m, d=1.0 / sample_rate)
        sig = doppler_hz / 2.0
        Ph = np.exp(-(f ** 2) / (2.0 * sig ** 2))
        psig = np.maximum(np.abs(S) ** 2 - n0, 0.0)
        return np.fft.ifft(S * (Ph * psig / (Ph * psig + n0 + 1e-12)))

    S = np.fft.fft(obs)
    f = np.fft.fftfreq(m, d=1.0 / sample_rate)
    oob = np.abs(f) > 3.0 * (doppler_hz / 2.0)
    raw_median = float(np.median(np.abs(S[oob]) ** 2))
    true_mean = float(np.mean(np.abs(S[oob]) ** 2))
    # The distributional fact the fix rests on, measured on this draw.
    assert abs(raw_median / true_mean - np.log(2.0)) < 0.05

    got = _wiener_smooth(obs, doppler_hz, sample_rate)
    assert np.max(np.abs(got - closed_form(raw_median / np.log(2.0)))) < 1e-12
    assert np.max(np.abs(got - closed_form(raw_median))) > 1e-6


def test_symbol_rate_reaches_the_doppler_dependent_estimators():
    """``TurboLinkConfig.symbol_rate`` must drive the Kalman AR-1 coefficient.

    The AR-1 coefficient is ``exp(-2*(pi*(fd/2)/Rs)^2)``; halving ``Rs`` at a
    fixed ``doppler_hz`` squares it twice over, so the tracker's memory changes
    and its channel estimate must change with it. Six sites hardcoded 2400.0,
    so every Doppler-dependent estimator silently ignored any other baud —
    including ``scripts/run_baud_sweep.py``'s, which sweeps baud without setting
    this field (flagged, not fixed here).
    """
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=4, alpha=0.8)
    rng = np.random.default_rng(17)
    n = 600
    y = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    xbar = (1.0 - 2.0 * rng.integers(0, 2, n)).astype(complex)

    def hser(symbol_rate):
        cfg = TurboLinkConfig(n_taps=2, estimator="kalman", doppler_hz=40.0,
                              symbol_rate=symbol_rate)
        link = TurboLink(code, il, dec, cfg)
        link._n_taps = cfg.n_taps
        return link._kalman_channel(y, xbar, n)

    fast, slow = hser(2400.0), hser(300.0)
    assert fast.shape == slow.shape
    assert np.max(np.abs(fast - slow)) > 1e-6   # today: identical, the field is ignored
    # The default must reproduce every published result byte for byte.
    assert TurboLinkConfig.symbol_rate == 2400.0
