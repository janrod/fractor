"""Tests for Doppler-spread estimation (modem.doppler).

Single-frame Doppler estimation from a random fading realization is inherently
high-variance, so the receiver accumulates channel snapshots across frames; these
tests mirror that by estimating over a multi-second record (and, for the calibration
checks, over several realizations) — the regime the controller uses it in.
"""

from __future__ import annotations

import numpy as np
import pytest

from channel_sim.watterson import gaussian_doppler_process
from modem.doppler import DopplerTracker, estimate_doppler_spread_hz

# The Watterson generator warns when a low Doppler is under-resolved in a short window;
# harmless here (we estimate from the realized process, not its exact spectral width).
pytestmark = pytest.mark.filterwarnings("ignore::RuntimeWarning")

FS = 2400.0
DT = 0.028  # ~68-symbol pilot spacing at 2400 baud


def _snapshots(fd, T, seed):
    rng = np.random.default_rng(seed)
    g = gaussian_doppler_process(int(T * FS), FS, fd, rng=rng)
    step = int(round(DT * FS))
    return g[::step][:, None], step / FS


def _median_est(fd, T=12.0, seeds=20):
    ests = [estimate_doppler_spread_hz(*_snapshots(fd, T, s)) for s in range(seeds)]
    return float(np.median(ests))


def test_static_channel_reads_zero():
    # A constant channel has no Doppler.
    snaps = np.ones((40, 2), dtype=complex)
    assert estimate_doppler_spread_hz(snaps, DT) == 0.0


def test_too_few_snapshots_is_unknown():
    # Fail closed (review T-1.10): too few snapshots or a bad dt is absence of evidence ->
    # None ("unknown", keeps aggressive rungs locked), NOT 0.0 ("measured static", unlocks).
    assert estimate_doppler_spread_hz(np.ones((3, 1), dtype=complex), DT) is None
    assert estimate_doppler_spread_hz(np.ones((10, 1), dtype=complex), 0.0) is None


def test_monotonic_in_doppler():
    # More Doppler -> larger estimate (the property the controller relies on).
    e = [_median_est(fd) for fd in (0.1, 0.25, 0.5, 1.0, 2.0)]
    assert e == sorted(e)
    assert e[0] < e[-1]


def test_calibration_within_band():
    # Rough absolute calibration over a long accumulation (the 2σ Watterson convention).
    assert _median_est(1.0) == pytest.approx(1.0, abs=0.35)
    assert _median_est(2.0) == pytest.approx(2.0, abs=0.5)


def test_separates_good_from_moderate():
    # The load-bearing classification: 0.1 Hz (good) must read well below the ~0.15 Hz
    # gate while 0.5 Hz (moderate) reads clearly above it.
    good = _median_est(0.1)
    moderate = _median_est(0.5)
    assert good < 0.15
    assert moderate > 0.25
    assert good < moderate


def test_immune_to_bulk_doppler_shift():
    # A common carrier rotation across snapshots (Doppler *shift*, not spread) must not
    # inflate the spread estimate — the estimator fits |R|, which is shift-invariant.
    snaps, dt = _snapshots(0.5, 12.0, seed=1)
    k = np.arange(snaps.shape[0])[:, None]
    shifted = snaps * np.exp(1j * 2 * np.pi * 0.3 * k * dt)  # +0.3 Hz bulk shift
    a = estimate_doppler_spread_hz(snaps, dt)
    b = estimate_doppler_spread_hz(shifted, dt)
    assert b == pytest.approx(a, abs=0.05)


def _frame_snaps(fd, k_per_frame, seed, offset):
    """A frame's worth of contiguous snapshots carved from one continuous process."""
    rng = np.random.default_rng(seed)
    step = int(round(DT * FS))
    g = gaussian_doppler_process(int((offset + k_per_frame + 2) * step), FS, fd, rng=rng)
    seg = g[offset * step: (offset + k_per_frame) * step: step]
    return seg[:, None], step / FS


def test_tracker_returns_none_until_enough_history():
    trk = DopplerTracker(min_snapshots=100)
    # One small frame -> not enough yet.
    snaps, dt = _frame_snaps(0.5, 20, seed=0, offset=0)
    trk.update(snaps, dt)
    assert trk.estimate() is None
    # Accumulate contiguous frames until the threshold is crossed.
    for f in range(1, 8):
        s, _ = _frame_snaps(0.5, 20, seed=0, offset=20 * f)
        trk.update(s, dt)
    assert trk.estimate() is not None


def test_tracker_ignores_degenerate_updates():
    trk = DopplerTracker(min_snapshots=10)
    trk.update(np.ones((1, 1), dtype=complex), DT)  # too few rows
    trk.update(np.ones((5, 1), dtype=complex), 0.0)  # bad dt
    assert trk.estimate() is None


def test_tracker_reset_clears():
    trk = DopplerTracker(min_snapshots=10)
    for f in range(4):
        s, dt = _frame_snaps(0.5, 20, seed=1, offset=20 * f)
        trk.update(s, dt)
    assert trk.estimate() is not None
    trk.reset()
    assert trk.estimate() is None


# --- NaN / degenerate-input guards (adversarial_review_2026-08-29.md T-1.10) --------------
#
# The estimate must FAIL CLOSED: a degenerate or NaN input yields None ("unknown", which the
# rate controller reads as "assume moderate" and keeps the aggressive rungs *locked*), never
# 0.0 ("known static", which UNLOCKS them) and never NaN (which slips through the downstream
# `fd > max_doppler_hz` gate because NaN > x is False, opening the fast-fading gate on a
# channel we could not measure). The estimator must never produce the poison in the first
# place; the rate-control backstop is a separate brief.

def test_all_nan_buffer_is_unknown_not_static():
    # An all-NaN channel record is absence of evidence, not evidence of a static channel.
    # Returning 0.0 here is the review's poison: it would unlock the good-channel rungs.
    allnan = np.full((40, 2), np.nan, dtype=complex)
    assert estimate_doppler_spread_hz(allnan, DT) is None


def test_partial_nan_rows_do_not_leak_nan():
    # Good geometry (plenty of snapshots) but some NaN cells: the estimate must not be NaN.
    rng = np.random.default_rng(0)
    h = rng.standard_normal((40, 2)) + 1j * rng.standard_normal((40, 2))
    h[5, 1] = np.nan
    h[17, 0] = np.nan
    out = estimate_doppler_spread_hz(h, DT)
    assert out is None or np.isfinite(out)
    assert out != 0.0 or out is None  # never a fabricated "static"


def test_nonfinite_dt_or_inputs_are_unknown():
    # An infinite tap or a NaN dt cannot yield a meaningful spread.
    h = np.ones((20, 1), dtype=complex)
    h[3, 0] = np.inf
    assert estimate_doppler_spread_hz(h, DT) is None
    assert estimate_doppler_spread_hz(np.ones((20, 1), dtype=complex), np.nan) is None


def test_static_channel_still_reads_zero_not_none():
    # A genuinely measured constant channel is 0.0 Hz (known static), distinct from None.
    # This is the whole point of the None/0.0 split: absence-of-evidence must not masquerade
    # as this measured result.
    snaps = np.ones((40, 2), dtype=complex)
    assert estimate_doppler_spread_hz(snaps, DT) == 0.0


def test_tracker_filters_nan_snapshots():
    # The review's scenario: good geometry, short runs, NaN rows arriving from the PHY. The
    # tracker must not let a NaN snapshot into the buffer and must never emit NaN.
    trk = DopplerTracker(min_snapshots=10)
    rng = np.random.default_rng(1)
    for f in range(8):
        s, dt = _frame_snaps(0.5, 20, seed=1, offset=20 * f)
        s = s.copy()
        s[2, 0] = np.nan  # PHY handed a NaN row (underdetermined LS on a short run)
        trk.update(s, dt)
    e = trk.estimate()
    assert e is None or np.isfinite(e)


def test_tracker_never_returns_nan_from_all_nan_stream():
    # Every update carries NaN -> the tracker holds no valid history -> None, not NaN, not 0.0.
    trk = DopplerTracker(min_snapshots=10)
    for f in range(8):
        s = np.full((20, 2), np.nan, dtype=complex)
        trk.update(s, DT)
    assert trk.estimate() is None


# --- Evidence properties and the measured gate leak (P2 2.10c) ------------------

BAUD, SPACING = 2400.0, 108           # good-rung pilot spacing: 108 symbols = 45 ms
DT_GOOD = SPACING / BAUD


def _continuous_snaps(fd, seed, k):
    """K channel snapshots at the good-rung pilot spacing, P1 continuous generator."""
    from channel_sim.watterson import ChannelProfile, WattersonChannel, WattersonTap

    prof = ChannelProfile(name="flat", taps=(WattersonTap(0.0, 0.0, fd),), description="")
    ch = WattersonChannel(prof, fs=BAUD, seed=seed, normalize_power=True,
                          continuous=True)
    g = np.asarray(ch.apply(np.ones(k * SPACING, dtype=complex)))
    return g[::SPACING][:k].reshape(k, 1)


def test_tracker_reports_its_record_length():
    """``n_snapshots`` / ``record_span_s`` expose the evidence, change no behaviour."""
    trk = DopplerTracker(min_snapshots=100)
    assert trk.n_snapshots == 0
    assert trk.record_span_s is None
    for f in range(4):
        s, dt = _frame_snaps(0.5, 20, seed=0, offset=20 * f)
        trk.update(s, dt)
    assert trk.n_snapshots == 80
    assert trk.record_span_s == pytest.approx(79 * dt)
    trk.reset()
    assert trk.n_snapshots == 0 and trk.record_span_s is None


@pytest.mark.parametrize("fd", [0.3, 0.5, 1.0])
def test_tracker_estimate_is_within_20_percent_at_a_full_record(fd):
    """At K = 1200 (``max_snapshots``, 54 s) the estimate is good.

    Passes today. It is the guard on the other side of the gated
    ``DOPPLER_MIN_SNAPSHOTS`` raise: whoever sets that constant higher must not
    set it past the point where the tracker still tells the truth.
    """
    ests = [estimate_doppler_spread_hz(_continuous_snaps(fd, 900 + s, 1200), DT_GOOD)
            for s in range(20)]
    ests = [e for e in ests if e is not None]
    assert len(ests) >= 18
    assert abs(float(np.median(ests)) / fd - 1.0) < 0.20


@pytest.mark.xfail(strict=True, reason=(
    "Measured: at the shipped DOPPLER_MIN_SNAPSHOTS=300 a 0.30 Hz path reports "
    "<=0.15 Hz in 27% of seeds, so it unlocks rungs it cannot hold. Raising the "
    "constant to 1200 takes that to 0% and is the owner's gate (38-66 s of keyed "
    "receive before the aggressive rungs unlock). When that lands, delete this "
    "marker — the assertion below then passes as it stands."))
def test_the_good_channel_gate_leaks_at_the_shipped_min_snapshots():
    """A 0.30 Hz path must not open the 0.15 Hz good-channel gate.

    ``arq/rate_control.GOOD_DOPPLER_HZ = 0.15`` gates rungs 0-1. This is the
    end-to-end statement the finding is about, recorded as an executable xfail
    rather than a doc line so it cannot be silently re-forgotten.
    """
    from modem.doppler import DOPPLER_MIN_SNAPSHOTS

    k = DOPPLER_MIN_SNAPSHOTS
    ests = [estimate_doppler_spread_hz(_continuous_snaps(0.30, 900 + s, k), DT_GOOD)
            for s in range(40)]
    leaks = sum(1 for e in ests if e is not None and e <= 0.15)
    assert leaks == 0, f"{leaks}/40 seeds opened the 0.15 Hz gate at K={k}"


# --- 2p: the power-autocovariance estimator (owner GO 2026-11-21; the tracker's estimator since 2026-11-22) ---------

from modem.doppler import estimate_doppler_power_hz  # noqa: E402

KF_BURST = 294        # snapshots in one key-down: six 49-snapshot frames at the good-rung spacing (13.2 s)


def _static_drift_bursts(n_bursts, drift_hz_s, seed, snr_db=None):
    """A static channel; each key-down drifts linearly in frequency, one CFO removed per burst (as the station does)."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n_bursts):
        t = (np.arange(KF_BURST) - (KF_BURST - 1) / 2) * DT_GOOD
        h = np.exp(1j * (np.pi * drift_hz_s * t ** 2 + rng.uniform(0, 2 * np.pi)))[:, None]
        if snr_db is not None:
            h = h + (rng.normal(size=h.shape) + 1j * rng.normal(size=h.shape)) * np.sqrt(10 ** (-snr_db / 10) / 2)
        out.append(h)
    return out


@pytest.mark.parametrize("drift", [0.05, 0.10])
def test_power_estimator_reads_a_drifting_static_path_as_static(drift):
    """The bench's case: a dummy-load path whose transmitter drifts during each key-down. The complex estimator reads
    it as fading (`RF-bench` 2026-11-21: 0.15-1.4 Hz); the power carries no phase, so it reads static."""
    bursts = _static_drift_bursts(4, drift, seed=1, snr_db=10.0)
    assert estimate_doppler_power_hz(bursts, DT_GOOD) == 0.0
    joined = estimate_doppler_spread_hz(np.vstack(bursts), DT_GOOD)
    assert joined is not None and joined > 0.3


@pytest.mark.parametrize("fd", [0.3, 0.5, 1.0])
def test_power_estimator_scale_on_watterson_fading(fd):
    """On the K-sweep's generator, bursts of one continuous fading record: the median reads within 25% of the truth
    (its residual bias is high and small, +3...+11% above 0.2 Hz in the PRD's table)."""
    ests = []
    for s in range(20):
        g = _continuous_snaps(fd, 900 + s, 4 * KF_BURST)
        e = estimate_doppler_power_hz([g[i:i + KF_BURST] for i in range(0, g.shape[0], KF_BURST)], DT_GOOD)
        if e is not None:
            ests.append(e)
    assert len(ests) >= 18
    assert abs(float(np.median(ests)) / fd - 1.0) < 0.25


def test_power_estimator_is_unknown_without_evidence():
    assert estimate_doppler_power_hz([], DT_GOOD) is None
    assert estimate_doppler_power_hz([np.ones((5, 1), complex)], DT_GOOD) is None      # too short to fit
    assert estimate_doppler_power_hz([np.full((40, 1), np.nan, complex)], DT_GOOD) is None
    assert estimate_doppler_power_hz([np.ones((40, 1), complex)], float("nan")) is None


def test_tracker_power_mode_keeps_key_downs_apart():
    """Each decoded burst is its own record: a lag never spans the gap between two key-downs."""
    trk = DopplerTracker(min_snapshots=300)
    for b in _static_drift_bursts(3, 0.10, seed=2, snr_db=10.0):
        trk.new_burst()
        for i in range(0, KF_BURST, 49):
            trk.update(b[i:i + 49], DT_GOOD)
    assert trk.estimate() == 0.0
    # the complex estimator, which the tracker used before 2026-11-22, reads the same input as fading
    joined = np.vstack(_static_drift_bursts(3, 0.10, seed=2, snr_db=10.0))
    assert estimate_doppler_spread_hz(joined, DT_GOOD) > 0.3


def test_calibration_inverts_its_own_table():
    """At a table span every measured median maps back to its true spread; between spans the map is monotone."""
    from modem.doppler import POWER_CAL_ROWS, POWER_CAL_TRUE_HZ, calibrate_power_doppler_hz
    span, row = POWER_CAL_ROWS[2]
    for raw, true in zip(row, POWER_CAL_TRUE_HZ):
        assert calibrate_power_doppler_hz(raw, span) == pytest.approx(true, rel=1e-6)
    xs = [calibrate_power_doppler_hz(r, 9.0) for r in np.linspace(0.05, 1.6, 40)]
    assert all(b >= a for a, b in zip(xs, xs[1:]))
    assert calibrate_power_doppler_hz(0.0, 13.2) == 0.0           # measured static stays static
    assert calibrate_power_doppler_hz(None, 13.2) is None         # unknown stays unknown
    assert calibrate_power_doppler_hz(0.30, 2.0) == calibrate_power_doppler_hz(0.30, POWER_CAL_ROWS[0][0])


def test_tracker_power_mode_reports_the_physical_spread():
    """End to end through the tracker on the K-sweep generator: the calibrated median is within 20% of the truth."""
    for fd in (0.2, 0.5):
        ests = []
        for s in range(16):
            trk = DopplerTracker(min_snapshots=300)
            g = _continuous_snaps(fd, 1300 + s, 4 * KF_BURST)
            for b in range(4):
                trk.new_burst()
                for i in range(b * KF_BURST, (b + 1) * KF_BURST, 49):
                    trk.update(g[i:i + 49], DT_GOOD)
            e = trk.estimate()
            if e is not None:
                ests.append(e)
        assert len(ests) >= 14
        assert abs(float(np.median(ests)) / fd - 1.0) < 0.20


def test_a_rate_switch_keeps_the_measurement_its_earlier_bursts_made():
    """4m (owner 2026-12-05; BACKLOG 4m): a rate switch changes the pilot spacing, and the tracker used to clear its
    buffer there; after a switch to rung 11 one 6-frame burst gave 294 snapshots against the 300 minimum, so the
    measurement vanished at every switch. Each frame now keeps its own spacing and the most recent spacing group holding
    the minimum is estimated: after 400 good-rung snapshots of a 0.30 Hz path, one short burst at another spacing leaves
    the estimate the good-rung history gives alone, and a long enough burst at the new spacing takes over."""
    ref = DopplerTracker(min_snapshots=300)
    trk = DopplerTracker(min_snapshots=300)
    for burst in range(4):                                  # 4 bursts x 100 snapshots at the 45 ms spacing
        s = _continuous_snaps(0.30, seed=10 + burst, k=100)
        for t in (ref, trk):
            t.new_burst(); t.update(s, DT_GOOD)
    before = ref.estimate()
    assert before is not None and 0.1 < before < 0.6, before
    short = _continuous_snaps(0.30, seed=20, k=294)[::2][:147]   # one burst at twice the spacing, under the minimum
    trk.new_burst(); trk.update(short, 2 * DT_GOOD)
    assert trk.estimate() == pytest.approx(before, rel=1e-12)    # main cleared here and returned None
    longer = _continuous_snaps(0.30, seed=21, k=700)[::2][:340]  # a group at the new spacing reaching the minimum
    trk.new_burst(); trk.update(longer, 2 * DT_GOOD)
    got = trk.estimate()
    assert got is not None and got != pytest.approx(before, rel=1e-6), (got, before)


def test_one_spacing_estimates_exactly_as_before():
    """A buffer of one spacing is one group: the estimate is the single-group computation (the rate-switch change
    moves nothing for a session that never switches)."""
    trk = DopplerTracker(min_snapshots=300)
    recs = []
    for burst in range(5):
        s = _continuous_snaps(0.10, seed=30 + burst, k=90)
        trk.new_burst(); trk.update(s, DT_GOOD); recs.append(s)
    from modem.doppler import calibrate_power_doppler_hz, estimate_doppler_power_hz
    want = calibrate_power_doppler_hz(estimate_doppler_power_hz(recs, DT_GOOD), float(np.median([90 * DT_GOOD] * 5)))
    assert trk.estimate() == pytest.approx(want, rel=1e-12)
