"""Deep-SNR precision pins for the grown noise gap: no worse than the unbounded gap it replaced.

At -17 dB@4k the gap method subtracts sigma^2 from a burst power that is only ~4 % above it, so the
noise estimate needs seconds of samples. Bounding the gap to the 0.2 s guaranteed lead collapsed the
report (-inf on 3 of 8 seeds, sim) and stopped three robust sessions delivering; growing it back
from the lead (`modem.snr.grown_noise_gap`) must restore the old precision on a clean record.

The reference is computed on the SAME audio: the estimator is spied, and the historical unbounded
slice ``[guard, stop)`` -- whose ``stop`` the new slice shares -- is evaluated alongside. 20 seeds.
The prior-tail limit is documented, not asserted away: a 0.5 s tail at these SNRs is below the
power test's detection limit (``modem.snr`` "Detection limit"), so the tail pin uses a 4 s clean gap
where the undetected fraction is small.
"""

from __future__ import annotations

import importlib

import numpy as np
import pytest

from arq.phy import RungLink
from radio.tnc import make_hf_channel
from scripts.run_station_sim import snr_tolerance_db

SEEDS = range(1, 21)


def _run(rung: int, snr4k_db: float, tail_s: float, gap_s: float) -> dict:
    """One receive per seed at one point, everything both test families read off it.

    Per seed: the spied estimator's report on the decoded frame (``new``), the historical
    unbounded slice evaluated on the same audio (``old``), the frame's gap and in-burst reports,
    and whether it decoded bit-exact. The precision tests and the in-burst policy tests used to
    build this identical audio and run this identical receive separately; at (5, -17),
    (6, -17) and the 162 s-per-seed (9, -18) clean points it now runs once per worker (the
    tests sharing a point carry one ``xdist_group``). Every array is copied out, so no test sees
    another's mutation.
    """
    key = (rung, snr4k_db, tail_s, gap_s)
    if key not in _RUNS:
        _RUNS[key] = _receive(*key)
    return {k: v.copy() for k, v in _RUNS[key].items()}


_RUNS: dict = {}


def _receive(rung: int, snr4k_db: float, tail_s: float, gap_s: float) -> dict:
    rl = RungLink(rung)
    mod = importlib.import_module(type(rl.ota).__module__)
    real = mod.estimate_snr4k_db
    calls: list = []

    def spy(audio, noise_slice, signal_slice, fs, *a, **kw):
        new = real(audio, noise_slice, signal_slice, fs, *a, **kw)
        calls.append((audio, noise_slice, signal_slice, fs, kw, new))
        return new

    guard = rl.ota._pre_fsk.sps if rl.is_robust else rl.ota.fsk.sps
    new, old, gap, inb, ok = [], [], [], [], []
    # Patched by hand rather than through `monkeypatch`: the result outlives the test that
    # first asks for it, so the spy must be gone before this returns.
    mod.estimate_snr4k_db = spy
    try:
        for seed in SEEDS:
            rng = np.random.default_rng(seed)
            m = rng.integers(0, 2, rl.k)
            parts = []
            if tail_s > 0:
                pr = rl.transmit_burst([rng.integers(0, 2, rl.k)])
                nz = np.flatnonzero(pr)
                parts.append(pr[nz[0]:nz[-1] + 1][-int(round(tail_s * rl.fs)):])
            parts += [np.zeros(int(round(gap_s * rl.fs))), rl.transmit_burst([m])]
            y = make_hf_channel(rl.fs, snr4k_db=snr4k_db, seed=seed)(np.concatenate(parts))
            calls.clear()
            rx, _ = rl.receive_burst(y, 1)
            ok.append(bool(rx[0].bits is not None and np.array_equal(rx[0].bits, m)))
            gap.append(float(rx[0].snr4k_db))
            inb.append(float(rx[0].snr4k_inburst_db))
            audio, ns, ss, fs, kw, got = calls[-1]
            new.append(got)
            old.append(real(audio, slice(guard, ns.stop), ss, fs, **kw))
    finally:
        mod.estimate_snr4k_db = real
    return {"new": np.asarray(new), "old": np.asarray(old), "gap": np.asarray(gap),
            "inb": np.asarray(inb), "ok": np.asarray(ok)}


def _reports(rung: int, snr4k_db: float, tail_s: float, gap_s: float):
    """(spied report, unbounded-slice report, bit-exact count) per seed."""
    r = _run(rung, snr4k_db, tail_s, gap_s)
    return r["new"], r["old"], int(r["ok"].sum())


def _shared(rung: int, snr4k_db: float) -> pytest.MarkDecorator:
    """The xdist group of the clean 4 s record at one point, shared across test families."""
    return pytest.mark.xdist_group(f"snr_deep_clean_{rung}_{snr4k_db:g}")


def _finite(x):
    return x[np.isfinite(x)]


@pytest.mark.slow
@pytest.mark.parametrize("rung", [pytest.param(r, marks=_shared(r, -17.0)) for r in (4, 5, 6)])
def test_crawl_precision_at_minus_17_matches_the_unbounded_gap(rung):
    new, old, _ok = _reports(rung, -17.0, 0.0, 4.0)
    assert np.all(np.isfinite(new)), f"rung {rung}: a clean 4 s record must always measure: {new}"
    # Measured (sim, 2026-09-14): spread 1.67/1.39/1.13 dB vs 1.70/1.41/1.17 dB for 91b269b.
    assert np.std(new, ddof=1) <= np.std(_finite(old), ddof=1) + 0.1, (np.std(new), np.std(old))
    assert abs(np.mean(new) + 17.0) <= snr_tolerance_db(-17.0), np.mean(new)


@pytest.mark.slow
@pytest.mark.parametrize("rung", [5, 6])
def test_crawl_prior_tail_bias_is_no_worse_than_the_unbounded_gap(rung):
    """0.5 s prior tail then 4 s of noise: within tolerance, and no more biased than the old slice."""
    new, old, _ok = _reports(rung, -17.0, 0.5, 4.0)
    err_new = np.mean(_finite(new)) + 17.0
    err_old = np.mean(_finite(old)) + 17.0
    assert abs(err_new) <= snr_tolerance_db(-17.0), err_new
    assert abs(err_new) <= abs(err_old) + 0.1, (err_new, err_old)


def _policy_reports(rung: int, snr4k_db: float, tail_s: float, gap_s: float):
    """Per seed: (gap report, in-burst report, decoded bit-exact). Same receive as :func:`_reports`."""
    r = _run(rung, snr4k_db, tail_s, gap_s)
    return r["gap"], r["inb"], r["ok"]


# In-burst N0 (owner gate 2026-09-15). The falsifier: behind a 0.5 s prior tail -- below the power
# test's detection limit at these depths -- the gap estimate's mean error on ca480b5 is rung 5
# -3.49/-2.14 dB, rung 6 -3.26/-2.64 dB (0.3/1 s gap, -17 dB@4k) and floor rung v4-9 -2.46/-1.80 dB
# (-18 dB), all outside the 2.0 dB tolerance. The report of a decoded frame must be inside it.
@pytest.mark.slow
@pytest.mark.parametrize("gap_s", [0.3, 1.0])
@pytest.mark.parametrize("rung,snr4k_db", [(5, -17.0), (6, -17.0)])
def test_inburst_report_holds_tolerance_behind_an_undetectable_prior_tail(rung, snr4k_db, gap_s):
    gap, inb, ok = _policy_reports(rung, snr4k_db, 0.5, gap_s)
    assert ok.all(), f"delivery at this point is 20/20 on ca480b5: {ok.sum()}"
    assert np.all(np.isfinite(inb)), inb
    assert abs(np.mean(inb) - snr4k_db) <= snr_tolerance_db(snr4k_db), np.mean(inb)
    # Non-vacuity: the same audio's gap estimate is the biased one.
    if gap_s == 1.0:
        # Rung 6's P9 geometry (2026-10-02) leaves the gap estimate only -1.53 dB off here (mean of
        # 20 seeds), inside the tolerance, so the absolute form cannot fire; what still holds is
        # that the in-burst report is the more accurate of the two on the same audio. Rung 5 joins it
        # with the 2m label fix (2026-12-05): its frames' single-sample zeros had read the label high, so
        # the gap estimate looked 0.2-0.3 dB worse than it was; at the true label it reads -1.56 dB.
        assert abs(np.mean(inb) - snr4k_db) < abs(np.mean(_finite(gap)) - snr4k_db), (
            np.mean(inb), np.mean(_finite(gap)))
        return
    assert np.mean(_finite(gap)) - snr4k_db < -snr_tolerance_db(snr4k_db) + 0.3, np.mean(_finite(gap))


@pytest.mark.slow
@pytest.mark.parametrize("rung,snr4k_db", [
    pytest.param(r, snr, marks=_shared(r, snr))
    for r, snr in [(5, -17.0), (6, -17.0), (4, -11.0)]])
def test_inburst_clean_spread_is_no_worse_than_the_grown_gap(rung, snr4k_db):
    """A clean 4 s record, where the grown gap is at its best: the in-burst spread must not exceed it
    (grown gap, sim, 20 seeds: rung 5 1.39 dB, 6 1.13 dB, 9 1.78 dB at their points)."""
    gap, inb, ok = _policy_reports(rung, snr4k_db, 0.0, 4.0)
    assert ok.sum() >= 19, ok.sum()
    assert abs(np.mean(inb[ok]) - snr4k_db) <= snr_tolerance_db(snr4k_db), np.mean(inb[ok])
    assert np.std(inb[ok], ddof=1) <= np.std(_finite(gap[ok]), ddof=1), (
        np.std(inb[ok], ddof=1), np.std(_finite(gap[ok]), ddof=1))
