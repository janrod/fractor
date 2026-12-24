"""A noise gap too short to support the tolerance reports NO measurement, not an SNR.

Defect (on air 2026-09-15, megatest block E, ``SSB-pair``): in 2 of 194 decoded windows the IC-7300
responder's streaming window opened with the burst already on air -- span start 0, 7 ms and 27 ms of
audio before the preamble -- and the gap-method estimator reported +26.5 / +26.8 dB@4k against a
direction median of +18.5, about +8 dB high versus the AirSpy-decoded SNR of the same bursts.
``lead_noise_gap`` clamps to whatever precedes the onset, so a few ms of (possibly onset-smeared) audio
became the noise floor. The ON_BURST SNR CONTRACT is that no layer fabricates an SNR it did not
measure (``arq/turn.py``).

Law under test (``modem.snr.min_report_gap_samples``). The noise power is the mean of x^2 over T
seconds of noise band-limited to B Hz: relative spread 1/sqrt(B*T) (``grown_noise_gap``'s variance
law). At high SNR that is 10/ln(10)/sqrt(B*T) dB of reported error, so a report whose 2-sigma spread
sits inside the station sim's tolerance needs B*T >= (2 * 4.343 / tol)^2. Coherent rungs are gated
at the schedule's tightest band (0.5 dB, >= +6 dB) -> B*T >= 302, 151 ms at the shipped B = 2000 Hz
(126 ms at the 2400 Bd retired 2026-09-21; B is the -3 dB width, which is the baud). The robust
families are gated at their own band (2.0 dB, below the coherent control floor) and never asked for
more than the guarded lead their own transmitter guarantees. The sim's white noise does not reproduce
the on-air bias, so these tests pin the RULE; the sim does show the precision loss (rung 3, +25 dB@4k:
25-50 ms gaps read -0.3...-0.7 dB against -0.3 at 300 ms).
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from arq.phy import RungLink
from radio.tnc import make_hf_channel
from scripts.run_station_sim import MIN_SNR_REPORTS, snr_tolerance_db

SEEDS = tuple(range(1, MIN_SNR_REPORTS + 1))
DB_PER_REL = 10.0 / math.log(10.0)          # d(10 log10 x)/dx at x = 1


def _model_min_bt(tol_db: float) -> float:
    """The closed form, independent of the implementation: B*T so 2 sigma of the noise estimate
    fits inside ``tol_db``."""
    return (2.0 * DB_PER_REL / tol_db) ** 2


def _record(rl: RungLink, gap_s: float, seed: int, snr4k_db: float):
    """One frame keyed with its lead silence REPLACED by ``gap_s`` of audio before the preamble --
    a capture that opened ``gap_s`` before the burst -- through AWGN + 8 Hz CFO."""
    rng = np.random.default_rng(seed)
    msg = rng.integers(0, 2, rl.k)
    tx = rl.transmit_burst([msg])
    active = tx[np.flatnonzero(tx)[0]:]
    x = np.concatenate([np.zeros(int(round(gap_s * rl.fs))), active])
    y = make_hf_channel(rl.fs, cfo_hz=8.0, snr4k_db=snr4k_db, seed=seed)(x)
    return y, msg


# --------------------------------------------------------------------------- #
# Coherent family, through RungLink (the deployable's receive path): rungs 3 and v4-5.
# --------------------------------------------------------------------------- #
COHERENT_GAPS_MS = (0, 5, 10, 25, 50, 200, 300)


@pytest.mark.parametrize("gap_ms", COHERENT_GAPS_MS)
@pytest.mark.parametrize("snr4k_db", [10.0, 17.0, 25.0])
@pytest.mark.parametrize("rung", [3, 12])
def test_coherent_short_gap_reports_nan_and_still_decodes(rung, snr4k_db, gap_ms):
    rl = RungLink(rung, frac_spaced=True)
    band_hz = rl.ota.pm.symbol_rate
    t_min_s = _model_min_bt(snr_tolerance_db(+25.0)) / band_hz          # 0.151 s at B = 2000 Hz
    # Noise samples the receiver can use: the gap minus its edge guard at each end (2 sps).
    usable_s = gap_ms / 1000.0 - 2 * (2 * rl.ota.pm.sps) / rl.fs
    reps, ok = [], 0
    for seed in SEEDS:
        y, msg = _record(rl, gap_ms / 1000.0, seed, snr4k_db)
        rx, _info = rl.receive_burst(y, 1)
        reps.append(float(rx[0].snr4k_db))
        ok += int(rx[0].bits is not None and np.array_equal(rx[0].bits, msg))
    reps = np.asarray(reps)
    label = f"rung {rung}, +{snr4k_db:.0f} dB@4k, capture opened {gap_ms} ms before the burst"
    assert ok == len(SEEDS), f"{label}: decode must not depend on the gap ({ok}/{len(SEEDS)})"
    if usable_s < t_min_s:
        assert np.all(np.isnan(reps)), (
            f"{label}: {usable_s * 1e3:.1f} ms of noise < T_min {t_min_s * 1e3:.0f} ms, so the "
            f"estimator must report no measurement, got {np.round(reps, 2).tolist()}")
    else:
        tol = snr_tolerance_db(snr4k_db)
        assert np.all(np.isfinite(reps)), f"{label}: an adequate gap must be measured: {reps}"
        assert abs(float(np.mean(reps)) - snr4k_db) <= tol, (
            f"{label}: mean {np.mean(reps):+.2f} vs true {snr4k_db:+.1f}, tolerance {tol:.2f}")


# --------------------------------------------------------------------------- #
# The demodulator keeps a noise variance on a short gap: only the REPORT is withheld.
# --------------------------------------------------------------------------- #
def test_short_gap_keeps_the_demodulator_estimate_separate_from_the_report(monkeypatch):
    import modem.otalink as ol

    seen = []
    real = ol.OTALink._noise_var_for

    def spy(self, y, info, noise_var):
        out = real(self, y, info, noise_var)
        seen.append((float(info.snr4k_db), float(info.snr_demod_db), out))
        return out

    monkeypatch.setattr(ol.OTALink, "_noise_var_for", spy)
    rl = RungLink(3, frac_spaced=True)
    y, _msg = _record(rl, 0.010, 1, 25.0)
    rl.receive_burst(y, 1)
    (report, demod, nv), = seen
    assert np.isnan(report), "10 ms of noise is below T_min: no report"
    assert abs(demod - 25.0) <= 3.0, f"the demodulator keeps its gap estimate: {demod:+.2f}"
    assert nv is not None and nv > 0.0, "the equalizer still receives a derived noise variance"


# --------------------------------------------------------------------------- #
# Model vs implementation: the helper equals the closed form, per family.
# --------------------------------------------------------------------------- #
def _family_geometry(rung: int):
    rl = RungLink(rung)
    ota = rl.ota
    if rl.is_robust:
        from modem.fsk_passband import FSKPassband

        band = FSKPassband(ota.fsk).occupied_bw_hz()
        guard = getattr(ota, "_pre_fsk", ota.fsk).sps
        fs = float(ota.cfg.fs) if hasattr(ota.cfg, "fs") else float(ota.fsk.fs)
        tol = snr_tolerance_db(float("-inf"))
    else:
        pm = ota.pm
        band = (pm.carrier_hz - pm.symbol_rate / 2.0, pm.carrier_hz + pm.symbol_rate / 2.0)
        guard, fs, tol = 2 * pm.sps, float(pm.audio_fs), snr_tolerance_db(float("inf"))
    return ota, band, guard, fs, tol


@pytest.mark.parametrize("rung", [0, 3, 4, 6, 7, 8])
def test_min_report_gap_matches_the_variance_law(rung):
    from modem.snr import lead_noise_gap, min_report_gap_samples

    ota, band, guard, fs, tol = _family_geometry(rung)
    lead_s = float(ota.cfg.lead_silence_s)
    got = min_report_gap_samples(noise_band_hz=band, audio_fs=fs, tol_db=tol,
                                 lead_silence_s=lead_s, edge_guard=guard)
    stat = math.ceil(_model_min_bt(tol) / (band[1] - band[0]) * fs)
    full = lead_noise_gap(10 * int(lead_s * fs), lead_silence_s=lead_s, audio_fs=fs, edge_guard=guard)
    assert got == min(stat, full.stop - full.start), (rung, got, stat, full)
    if rung <= 3:
        # The coherent family is never clamped: its noise band is wide enough that the
        # 2-sigma statistic bites before the guarded lead does. The REQUIREMENT in seconds
        # moves with the symbol rate (the band is the -3 dB width, which IS the baud):
        # 151 ms at the shipped 2000 Bd, 126 ms at the 2400 Bd retired 2026-09-21. Derived
        # from the band rather than retyped -- the literal 0.1258 s silently became a
        # 2400-baud-only assertion. The loose bracket is the sanity guard the literal was
        # really providing: a coherent requirement outside it means the band or the
        # tolerance moved, not the baud.
        want_s = _model_min_bt(tol) / (band[1] - band[0])
        assert got == stat, f"rung {rung}: coherent gap was clamped to the lead ({got} vs {stat})"
        assert abs(got / fs - want_s) < 1e-3, (rung, got / fs, want_s)
        assert 0.10 < want_s < 0.25, (
            f"rung {rung}: coherent gap requirement {want_s * 1e3:.0f} ms is outside the "
            f"100-250 ms band every shipped baud has produced")


def test_report_tolerances_are_the_station_sim_schedule():
    from modem import snr

    assert snr.SNR_REPORT_TOL_COHERENT_DB == snr_tolerance_db(float("inf"))
    assert snr.SNR_REPORT_TOL_ROBUST_DB == snr_tolerance_db(float("-inf"))


@pytest.mark.parametrize("gap_ms", [150, 180, 200, 300])
def test_split_baud_rung16_short_gap_reports_nan_and_still_decodes(gap_ms):
    """Rung 4 at its representative point (0 dB@4k): a capture holding less than the 0.2 s lead
    reports nothing; the full lead reports within tolerance; every layout decodes."""
    rl = RungLink(4)
    reps, ok = [], 0
    for seed in SEEDS:
        y, msg = _record(rl, gap_ms / 1000.0, seed, 0.0)
        rx, _info = rl.receive_burst(y, 1)
        reps.append(float(rx[0].snr4k_db))
        ok += int(rx[0].bits is not None and np.array_equal(rx[0].bits, msg))
    reps = np.asarray(reps)
    assert ok == len(SEEDS), f"rung 4, {gap_ms} ms: decode must not depend on the gap ({ok})"
    if gap_ms < 200:
        assert np.all(np.isnan(reps)), f"rung 4, {gap_ms} ms < full lead: {reps}"
    else:
        assert np.all(np.isfinite(reps)), reps
        assert abs(float(np.mean(reps))) <= snr_tolerance_db(0.0), reps


# --------------------------------------------------------------------------- #
# A receiver muted by its own key-up is not noise (stack-sim 2026-11-09).
# --------------------------------------------------------------------------- #
def _muted_record(rl: RungLink, mute_s: float, seed: int, snr4k_db: float):
    """One frame keyed with its full lead silence, through AWGN, its first ``mute_s`` replaced by digital zeros:
    a half-duplex receiver still muted from its own key-up when the peer's reply began."""
    rng = np.random.default_rng(seed)
    msg = rng.integers(0, 2, rl.k)
    tx = rl.transmit_burst([msg])
    y = make_hf_channel(rl.fs, cfo_hz=8.0, snr4k_db=snr4k_db, seed=seed)(tx)
    y = np.asarray(y, dtype=float).copy()
    y[:int(round(mute_s * rl.fs))] = 0.0
    return y


@pytest.mark.parametrize("mute_s", [0.2, 0.27])
def test_a_lead_gap_inside_the_receivers_own_mute_reports_no_measurement(mute_s):
    """The defect: a reply 0.46 s into a window put the lead slice inside the mute, and a -2 dB@4k burst reported
    +16.8 dB. Digital zeros are excluded, and what noise remains is too little to report on."""
    rl = RungLink(3, frac_spaced=True)
    lead = rl.ota.cfg.lead_silence_s
    assert mute_s < lead                       # the mute ends inside the peer's guaranteed lead silence
    for seed in SEEDS[:4]:
        rx, _ = rl.receive_burst(_muted_record(rl, mute_s, seed, 5.0), 1)
        assert not np.isfinite(rx[0].snr4k_db) or abs(rx[0].snr4k_db - 5.0) <= 1.5, (seed, rx[0].snr4k_db)


def test_a_short_mute_well_before_the_lead_still_reports_the_true_snr():
    rl = RungLink(3, frac_spaced=True)
    reps = [float(rl.receive_burst(_muted_record(rl, 0.02, s, 5.0), 1)[0][0].snr4k_db) for s in SEEDS[:4]]
    assert np.all(np.isfinite(reps)) and abs(float(np.mean(reps)) - 5.0) <= 1.0, reps


def test_after_zero_run_finds_the_last_long_run_and_ignores_single_zeros():
    from modem.snr import ZERO_RUN_MIN, after_zero_run
    x = np.ones(1000)
    x[[10, 500, 900]] = 0.0                    # isolated zeros, as int16 noise can hold
    assert after_zero_run(x, 1000) == 0
    x[100:100 + ZERO_RUN_MIN] = 0.0
    assert after_zero_run(x, 1000) == 100 + ZERO_RUN_MIN
    assert after_zero_run(x, 120) == 0         # the run is cut by `stop` below its minimum
