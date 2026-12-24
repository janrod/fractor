"""The SNR noise gap is the transmitter's guaranteed lead silence, not everything before the burst.

Defect (fixed 2026-09-14): every gap-method estimator took ``[guard, onset - guard)`` as noise —
unbounded — while the transmitter only guarantees its own lead silence (0.30 s coherent,
0.20 s split-baud). Audio a receiver is handed often starts earlier: a streaming span, a legacy
listen window. The previous burst's tail then sat inside the "noise" and the report fell by up to
~15 dB (true +25 → +10.3 dB@4k, rung 3, tail + 4 s gap, ``sim``). Decode survived; the wire SNR
(rate control) and the demodulators' noise variance did not.

Nothing caught it because every harness handed the receiver exactly the clean lead
(``scripts/run_station_sim.py``) or a hand-cut slice (``test_snr.py``). These tests put real prior
energy in front of the lead, at the ladder's own rungs through ``RungLink``, and gate the report
with the station sim's own derived tolerance (:func:`scripts.run_station_sim.snr_tolerance_db`),
applied the way that schedule is defined — to the mean of ``MIN_SNR_REPORTS`` reports.
"""

from __future__ import annotations

import os

import numpy as np
import pytest

from arq.phy import RungLink
from radio.tnc import make_hf_channel
from scripts.run_station_sim import MIN_SNR_REPORTS, snr_tolerance_db

#: Seconds of the prior burst's active (keyed) audio left in front of the gap: the tail a streaming
#: span or a long listen window carries.
PRIOR_TAIL_S = 0.5
SEEDS = tuple(range(1, MIN_SNR_REPORTS + 1))

#: ``(prior tail present, extra gap seconds)`` in front of the burst's own lead silence. The control
#: is the clean lead alone — the only layout the harnesses ever used, which must stay in tolerance.
CONTROL = (False, 0.0)
LAYOUTS = (CONTROL, (True, 0.3), (True, 1.0), (True, 4.0))


def _lead_silence_s(rl: RungLink) -> float:
    return float(rl.ota.cfg.lead_silence_s)


def _active(rl: RungLink, audio: np.ndarray) -> np.ndarray:
    """The keyed part of a transmission: the lead and tail silence stripped."""
    nz = np.flatnonzero(audio)
    return audio[nz[0]:nz[-1] + 1]


def _layout_audio(rl: RungLink, n_frames: int, layout: tuple[bool, float], seed: int):
    rng = np.random.default_rng(seed)
    msgs = [rng.integers(0, 2, rl.k) for _ in range(n_frames)]
    burst = rl.transmit_burst(msgs)
    tail_on, gap_s = layout
    parts = []
    if tail_on:
        # A burst's TAIL: the end of a key-down, never its preamble. A coherent frame can be
        # shorter than PRIOR_TAIL_S (rung v4-5), and a tail holding a whole frame is a second burst the
        # receiver rightly acquires instead, so the prior is as many frames as keep the preamble out.
        n_prior = 1
        if not rl.is_robust:
            n_prior = int(np.ceil(PRIOR_TAIL_S / rl.frame_airtime_s)) + 2
        prior = _active(rl, rl.transmit_burst([rng.integers(0, 2, rl.k) for _ in range(n_prior)]))
        tail = prior[-int(round(PRIOR_TAIL_S * rl.fs)):]
        pre = (rl.ota.preamble_samples if rl.is_robust
               else rl.ota.preamble_symbols * rl.ota.pm.sps)
        assert prior.size - tail.size > pre, "the prior tail must not contain the prior preamble"
        parts.append(tail)
    parts.append(np.zeros(int(round(gap_s * rl.fs))))
    parts.append(burst)
    return np.concatenate(parts), msgs


def _reports(rung: int, snr4k_db: float, n_frames: int, layout, *, frac_spaced: bool = True):
    rl = RungLink(rung, frac_spaced=frac_spaced)
    reps, ok = [], 0
    for seed in SEEDS:
        x, msgs = _layout_audio(rl, n_frames, layout, seed)
        y = make_hf_channel(rl.fs, cfo_hz=8.0, snr4k_db=snr4k_db, seed=seed)(x)
        rx, _info = rl.receive_burst(y, n_frames)
        reps.append(float(rx[0].snr4k_db))
        ok += sum(r.bits is not None and np.array_equal(r.bits, m) for r, m in zip(rx, msgs))
    return np.asarray(reps), ok, len(SEEDS) * n_frames


def _assert_in_tolerance(reps, snr4k_db, label):
    assert np.all(np.isfinite(reps)), f"{label}: a gap was available, the SNR must be measured: {reps}"
    err = float(np.mean(reps)) - snr4k_db
    tol = snr_tolerance_db(snr4k_db)
    assert abs(err) <= tol, (
        f"{label}: mean report {np.mean(reps):+.2f} dB vs true {snr4k_db:+.1f} dB@4k "
        f"(error {err:+.2f}, tolerance {tol:.2f}; reports {np.round(reps, 2).tolist()})")


# --------------------------------------------------------------------------- #
# Coherent family: rungs 3 (BPSK anchor) and 12 (16-QAM), 1 and 3 frames.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("layout", LAYOUTS, ids=lambda l: f"tail{int(l[0])}-gap{l[1]}")
@pytest.mark.parametrize("snr4k_db", [6.0, 12.0, 17.0, 25.0])
@pytest.mark.parametrize("rung", [3, 12])
def test_coherent_report_ignores_energy_before_the_lead_silence(rung, snr4k_db, layout):
    reps, ok, n = _reports(rung, snr4k_db, 1, layout)
    _assert_in_tolerance(reps, snr4k_db, f"rung {rung}, 1 frame, layout {layout}")
    if snr4k_db >= 12.0:
        assert ok == n, f"delivery must not depend on the buffer layout: {ok}/{n}"


@pytest.mark.parametrize("layout", [CONTROL, (True, 1.0)], ids=["control", "tail1-gap1.0"])
@pytest.mark.parametrize("snr4k_db", [6.0, 12.0, 17.0, 25.0])
@pytest.mark.parametrize("rung", [3, 12])
def test_coherent_three_frame_burst_report_ignores_prior_energy(rung, snr4k_db, layout):
    reps, ok, n = _reports(rung, snr4k_db, 3, layout)
    _assert_in_tolerance(reps, snr4k_db, f"rung {rung}, 3 frames, layout {layout}")
    if snr4k_db >= 12.0:
        assert ok == n, f"delivery must not depend on the buffer layout: {ok}/{n}"


# --------------------------------------------------------------------------- #
# Split-baud crawl (rung 4, 4 kHz) at a representative point.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("layout", LAYOUTS, ids=lambda l: f"tail{int(l[0])}-gap{l[1]}")
def test_split_baud_report_ignores_energy_before_the_lead_silence(layout):
    reps, _ok, _n = _reports(4, 0.0, 1, layout)
    _assert_in_tolerance(reps, 0.0, f"split-baud rung 4, layout {layout}")


# --------------------------------------------------------------------------- #
# The FSK demodulators' noise variance: closed form, sigma^2 of the injected noise.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("rung", [4, 8])
def test_fsk_noise_variance_is_measured_in_the_lead_silence_only(rung):
    """``_measure_noise`` must return the injected sigma^2, whatever came before the lead.

    Buffer: [1 s of prior energy at 100x the noise power][lead silence][burst], plus white noise of
    variance sigma^2 everywhere, with the true ``timing``. The bounded gap holds only noise, so the
    estimate is chi-squared with N = gap samples: relative std sqrt(2/N). Five of those (N >= 432
    samples here, so <= 34%) bounds a correct estimator; the unbounded gap reads ~100x.
    """
    rl = RungLink(rung)
    ota, fs = rl.ota, rl.fs
    rng = np.random.default_rng(5)
    burst = rl.transmit_burst([rng.integers(0, 2, rl.k)])
    lead = int(round(_lead_silence_s(rl) * fs))
    sigma2 = 1e-2
    prior = rng.standard_normal(int(fs)) * np.sqrt(100.0 * sigma2)
    x = np.concatenate([prior, burst]) + rng.standard_normal(prior.size + burst.size) * np.sqrt(sigma2)
    timing = prior.size + lead
    nv = ota._measure_noise(x, timing)
    guard = ota.fsk.sps
    n_gap = lead - guard - max(guard, int(round(0.05 * fs)))
    assert abs(nv / sigma2 - 1.0) <= 5.0 * np.sqrt(2.0 / n_gap), (
        f"rung {rung}: noise variance {nv:.4g} vs injected {sigma2:.4g} (gap {n_gap} samples)")


# --------------------------------------------------------------------------- #
# Model vs implementation: the bound IS the transmitted lead silence minus the guards.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("rung", [3, 4, 8])
def test_noise_gap_is_the_transmitted_lead_silence_minus_guards(rung, monkeypatch):
    """Pin the receiver's noise slice against the audio the same rung actually transmits.

    The declared lead (``cfg.lead_silence_s``) must equal the zero run the transmitter emits, and on
    a buffer with strong energy immediately before that lead the slice handed to
    ``estimate_snr4k_db`` must (a) lie wholly inside the transmitted silence and (b) be exactly
    ``lead - edge_guard - max(edge_guard, NOISE_GAP_EDGE_MARGIN_S*fs)`` long.
    """
    import importlib

    from modem.snr import NOISE_GAP_EDGE_MARGIN_S

    rl = RungLink(rung)
    fs = rl.fs
    rng = np.random.default_rng(11)
    burst = rl.transmit_burst([rng.integers(0, 2, rl.k)])
    zero_run = int(np.flatnonzero(burst)[0])
    lead = int(round(_lead_silence_s(rl) * fs))
    assert zero_run == lead, f"rung {rung}: declared lead {lead} samples, transmitted {zero_run}"
    if not rl.is_robust:
        assert rl.ota.cfg.lead_silence_s == rl.LEAD_SILENCE_S

    active = _active(rl, burst)
    prior = rng.standard_normal(int(fs)) * np.sqrt(np.mean(active ** 2))
    x = np.concatenate([prior, burst])
    x = x + rng.standard_normal(x.size) * np.sqrt(np.mean(active ** 2)) * 10 ** (-30 / 20)

    mod = importlib.import_module(type(rl.ota).__module__)
    seen: list[slice] = []
    real = mod.estimate_snr4k_db

    def spy(audio, noise_slice, signal_slice, audio_fs, *a, **kw):
        seen.append(noise_slice)
        return real(audio, noise_slice, signal_slice, audio_fs, *a, **kw)

    monkeypatch.setattr(mod, "estimate_snr4k_db", spy)
    rl.receive_burst(x, 1)
    assert seen, f"rung {rung}: the SNR estimator was never called"
    s = seen[-1]
    if rl.is_robust:
        guard = rl.ota._pre_fsk.sps if rl.is_robust else rl.ota.fsk.sps
    else:
        guard = 2 * rl.ota.pm.sps
    margin = max(guard, int(round(NOISE_GAP_EDGE_MARGIN_S * fs)))
    assert s.stop - s.start == lead - guard - margin, (rung, s, lead, guard, margin)
    silence = (prior.size, prior.size + lead)
    assert silence[0] <= s.start and s.stop <= silence[1], (
        f"rung {rung}: noise slice {s} reaches outside the transmitted silence {silence}")


if os.environ.get("FRACTOR_SNR_GAP_DEBUG"):     # pragma: no cover - a debugging hook, not a test
    for _r in (3, 12):
        print(_r, _reports(_r, 17.0, 1, (True, 4.0)))
