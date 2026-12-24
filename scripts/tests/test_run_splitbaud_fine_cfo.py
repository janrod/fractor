"""Guards for ``scripts/run_splitbaud_fine_cfo.py`` — the split-baud fine-CFO harness.

The measurement this harness exists to make had already been made once and read
wrong, and the reason was the *harness*, not the receiver: an offset applied by
multiplying the real audio by a cosine puts an equal-power image at −f as well as +f,
so the spectrum stays symmetric about the original and no estimator can recover an
offset from it. That reproduces "the estimate never tracks" exactly, on a channel no
radio produces. So the first test here is on the offset itself
(:func:`apply_dial_offset`), against the spectrum, not against the receiver.

CLAUDE.md's rule: never trust a measurement harness that has not decoded a known-good
input — and a guard is only as good as what it is pointed at.
"""

from __future__ import annotations

import numpy as np
import pytest

from scripts.run_splitbaud_fine_cfo import (BOUNDS, OFFSETS_HZ, RUNGS, WHOLE_S,
                                            FS, _trial, aggregate,
                                            apply_dial_offset, build, floor_db,
                                            mirrored_offset)


def _tone_power(x: np.ndarray, f_hz: float, fs: float = FS) -> float:
    """Power of ``x`` at ``f_hz`` by direct correlation (no window, no leakage math)."""
    t = np.arange(x.size) / fs
    return float(abs(np.vdot(np.exp(2j * np.pi * f_hz * t), x) / x.size) ** 2)


@pytest.mark.parametrize("offset_hz", [3.0, -7.0, 30.0])
def test_the_dial_offset_is_single_sideband_and_has_no_image(offset_hz):
    """A dial offset translates the spectrum; it does not mirror it.

    Measured on a pure 700 Hz tone: the power lands at 700+offset and the image at
    700−offset is at least 40 dB down. Multiplying by a cosine instead would put the
    two within 0 dB of each other, which is the harness defect this test exists for.
    """
    t = np.arange(int(4 * FS)) / FS
    tone = np.cos(2 * np.pi * 700.0 * t)
    shifted = apply_dial_offset(tone, offset_hz)
    wanted = _tone_power(shifted, 700.0 + offset_hz)
    image = _tone_power(shifted, 700.0 - offset_hz)
    assert wanted > 0.2                      # the tone is still there, at full scale
    assert image < wanted * 1e-4             # ... and its mirror is > 40 dB down
    # A zero offset is the identity, byte-for-byte (no Hilbert round-trip error).
    assert np.array_equal(apply_dial_offset(tone, 0.0), tone)


def test_the_standard_offsets_cover_the_radio_and_the_capture_range():
    """±7 Hz (an IC-7300's ±0.5 ppm at 14 MHz) and ±60 Hz (the acquirer's declared
    capture range) are both swept, symmetrically — a one-sided sweep cannot see a
    sign error in the estimator."""
    assert 7.0 in OFFSETS_HZ and -7.0 in OFFSETS_HZ
    assert 60.0 in OFFSETS_HZ and -60.0 in OFFSETS_HZ
    assert all(-o in OFFSETS_HZ for o in OFFSETS_HZ)


def test_the_bound_sweep_brackets_the_coherence_time_and_includes_both_controls():
    """The swept bounds straddle CCIR-moderate's coherence time and carry the two
    controls the conclusion needs: the pre-fix receiver (``None``) and the whole-
    preamble coherent periodogram (one segment)."""
    assert None in BOUNDS and WHOLE_S in BOUNDS
    assert {0.25, 0.5, 0.75, 1.0, 2.0} <= set(b for b in BOUNDS if b is not None)
    whole = build(4, WHOLE_S)
    assert whole.acq.fine_segments == 1


@pytest.mark.parametrize("rung", sorted(RUNGS))
def test_every_rung_under_test_is_the_shipped_waveform_not_a_copy_of_it(rung):
    """Geometry and operating point both come from the ladder, never from this file.

    Rung 7 was re-pointed from ``payload_m=8`` to ``payload_m=32`` on 2026-09-22
    (`df163f6`), which moved its payload order, baud, comb and f0 *and* its floor from
    −10.0 to −11.0 dB@4k. A harness holding its own copy of any of that would have gone
    on measuring the retired rung and reported it as the shipped one — so this test
    reads ``ROBUST_CRAWL_RUNGS`` back rather than restating it.
    """
    from modem.split_baud import ROBUST_CRAWL_RUNGS
    spec = ROBUST_CRAWL_RUNGS[rung]
    link = build(rung, None)
    assert floor_db(rung) == spec["design_snr_db"]
    assert link.payload.fsk.m == spec.get("payload_m", link.cfg.m)
    assert link.payload.fsk.baud == pytest.approx(spec["payload_baud"])
    assert link.cfg.repeat == spec["repeat"]
    # And the acquisition preamble — the only part of this waveform with real-HF
    # evidence — is the same binary one on every rung under test, at the length the rung
    # declares (rung 4 keys L48 since owner gate 9, 2026-09-28; the others L192).
    assert link.cfg.preamble_len == spec["preamble_len"] and link.cfg.m == 2
    assert link._pre_fsk.tone_spacing == 120.0
    assert link.acq_timing_grid_drift_samples == 0
    assert link.cfg.conv_code == "k9_r13"


def test_the_preamble_is_the_same_waveform_on_every_rung_under_test():
    """One acquisition, four rungs — so a preamble-side result transfers across them.

    This is the premise the whole harness rests on: the fine-CFO stage reads the
    preamble only, so measuring it on rung 4 and rung 7 is measuring the same
    estimator twice unless the preambles differ. They do not.
    """
    # Since owner gate 9 (2026-09-28) the rungs declare different LENGTHS -- rung 4 L48,
    # the others L192 -- but every one is a prefix of the same pattern on the same tones at
    # the same baud, so the estimator is the same one run over fewer symbols. The fine-CFO
    # numbers this harness published were measured at L192 on every rung (2026-09-22).
    longest = max((build(r, None) for r in RUNGS), key=lambda lk: lk.preamble_samples)
    for rung in sorted(RUNGS):
        link = build(rung, None)
        n = link._pre_tones.size
        assert np.array_equal(link._pre_tones, longest._pre_tones[:n]), rung
        assert link._pre_fsk.sps == longest._pre_fsk.sps
        assert link.acq.fine_cfo_baseline_s is None


def test_a_trial_decodes_a_known_good_input_and_reports_its_own_offset():
    """The sanity condition, as a unit test: a +10 dB@4k trial at +7 Hz decodes, and
    the reported CFO error is against the offset the trial actually applied."""
    rung, bound, offset = 4, 0.75, 7.0
    out = _trial((rung, bound, 10.0, offset, 0))
    assert out[:4] == (rung, bound, 10.0, offset)
    assert out[4] == 1                                    # decoded bit-exact
    assert abs(out[5]) < 0.5 * build(rung, bound).acq.fine_resolution_hz
    assert abs(out[6]) <= build(rung, bound)._pre_fsk.sps  # timing within a symbol


def test_aggregate_reports_counts_and_not_just_fractions():
    """``decoded`` is kept alongside ``decode_frac`` so a row can be read as N/M —
    a fraction with no denominator is how a 6-seed probe gets quoted as a result."""
    rows = [(4, 0.75, -11.0, 0.0, 1, 0.05, 2, 0.4),
            (4, 0.75, -11.0, 0.0, 0, -0.30, -400, 0.1)]
    agg = aggregate(rows, {4: 168})
    row = agg[(4, 0.75, -11.0, 0.0)]
    assert (row["n"], row["decoded"]) == (2, 1)
    assert row["decode_frac"] == 0.5
    assert row["detect_frac"] == 0.5          # the −400-sample trial is not a detection
    assert row["cfo_err_max_hz"] == pytest.approx(0.30)


@pytest.mark.parametrize("offset_hz", [3.0, -7.0, 30.0])
def test_the_control_offset_really_does_leave_an_equal_power_image(offset_hz):
    """``mirrored_offset`` is the defect, reproduced deliberately — so pin the defect.

    The two sidebands must come out within a decibel of each other: that equality is the
    whole mechanism, because a spectrum symmetric about the original carries no offset
    for an estimator to find. If this ever stopped being true the ``artefact`` leg would
    be measuring something else and its table would stop meaning what it says.
    """
    t = np.arange(int(4 * FS)) / FS
    tone = np.cos(2 * np.pi * 700.0 * t)
    both = mirrored_offset(tone, offset_hz)
    up = _tone_power(both, 700.0 + offset_hz)
    down = _tone_power(both, 700.0 - offset_hz)
    assert 0.79 < up / down < 1.26                       # within 1 dB of each other
    assert np.array_equal(mirrored_offset(tone, 0.0), tone)
    # ... and the correct form does the opposite, on the same input.
    ssb = apply_dial_offset(tone, offset_hz)
    assert _tone_power(ssb, 700.0 - offset_hz) < _tone_power(ssb, 700.0 + offset_hz) * 1e-4


def test_the_artefact_leg_pairs_each_trial_against_its_own_twin():
    """The control arm differs in one line of arithmetic and nothing else.

    It is encoded as a negative seed so it goes through the same ``_trial``: same
    message, same fade, same rung, same receiver. A control that redrew the channel
    would not be a control.
    """
    a = _trial((4, 0.75, 10.0, 0.0, 3))
    b = _trial((4, 0.75, 10.0, 0.0, ~3))
    assert a[:4] == b[:4]
    # At zero offset the two ways of applying it are the identity, so the twin trials
    # must agree exactly — the pairing, checked rather than assumed.
    assert a[4] == b[4] and a[5] == pytest.approx(b[5]) and a[6] == b[6]
