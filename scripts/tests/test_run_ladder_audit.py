"""Numerical tests for the ladder audit harness (``scripts/run_ladder_audit.py``).

Validated against closed-form limits and against published reference points, not against
"does it run" — a plausible-but-wrong efficiency number is the worst outcome here, because
the whole audit is a recommendation built on these figures (``CLAUDE.md``).

The load-bearing check is :func:`test_shannon_convention_reproduces_pactor4`: the Shannon
convention (which bandwidth, and which SNR in it) is a choice, and the only way to know the
one used here is the same one the repo's published 35.9% was computed with is to recompute
that number from PACTOR-4's published point and require it back.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arq.phy import RungLink, selectable_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402
from scripts.run_ladder_audit import (PACTOR4_POINT, SYMBOL_RATE,  # noqa: E402
                                      measured_bw26_hz, shannon_capacity_bps,
                                      shannon_efficiency, surface_argmax)


def test_harness_tracks_the_shipped_symbol_rate():
    """It must read the constant, never restate the number (that is how it drifted once)."""
    assert SYMBOL_RATE == SHIPPED_SYMBOL_RATE


# ---------------------------------------------------------------------------- #
# Shannon convention
# ---------------------------------------------------------------------------- #
def test_shannon_capacity_is_the_textbook_formula_when_no_conversion_is_needed():
    """With the SNR already quoted in the signal's own band, C = B log2(1 + S/N) exactly."""
    for bw, snr_db in ((2648.0, 12.0), (595.0, -11.0), (286.0, -20.0)):
        got = shannon_capacity_bps(bw, snr_db, ref_bw_hz=bw)
        assert got == pytest.approx(bw * math.log2(1 + 10 ** (snr_db / 10)), rel=1e-12)


def test_shannon_conversion_is_the_processing_gain_and_nothing_else():
    """Quoting the same SNR at 4 kHz instead of in-band must shift it by 10log10(4000/B)."""
    bw = 286.0
    a = shannon_capacity_bps(bw, -20.0, ref_bw_hz=4000.0)
    b = shannon_capacity_bps(bw, -20.0 + 10 * math.log10(4000.0 / bw), ref_bw_hz=bw)
    assert a == pytest.approx(b, rel=1e-12)


def test_shannon_convention_reproduces_pactor4():
    """PACTOR-4's published point must come back as the 35.9% the repo already quotes.

    5512 bps @ +17 dB AWGN in 2400 Hz (`docs/reference/par_scorecard.md` dimension 2,
    evidence class `their-spec`). This is the anchor for every efficiency figure the audit
    prints: if the convention here drifts, this test goes red before the write-up does.
    """
    rate, snr_db, bw = PACTOR4_POINT
    assert 100 * shannon_efficiency(rate, bw, snr_db) == pytest.approx(35.9, abs=0.1)


def test_efficiency_is_monotone_in_rate_and_bounded_by_one_at_capacity():
    """Sanity on the metric itself: a rung at capacity scores 1.0, above it scores >1."""
    bw, snr_db = 2648.0, 12.0
    cap = shannon_capacity_bps(bw, snr_db)
    assert shannon_efficiency(cap, bw, snr_db) == pytest.approx(1.0, rel=1e-12)
    assert shannon_efficiency(0.5 * cap, bw, snr_db) == pytest.approx(0.5, rel=1e-12)


# ---------------------------------------------------------------------------- #
# Measured bandwidth
# ---------------------------------------------------------------------------- #
def test_measured_bandwidth_reproduces_the_shipped_coherent_figure():
    """A coherent rung must measure the 2648 Hz at −26 dB that `modem.passband` documents.

    That number is the whole USA-compliance argument (2648 < the 2800 Hz cap of 47 CFR
    §97.307), so the audit measuring something else would mean the audit is measuring the
    wrong waveform, not that the compliance figure moved.
    """
    got = measured_bw26_hz(3, symbols=8000)["bw26_hz"]
    assert got == pytest.approx(2648.0, abs=40.0), got


def test_measured_minus_3db_width_is_about_the_symbol_rate():
    """The closed-form check on the measurement itself: an RRC is 1/sqrt(2) at Nyquist, so
    its −3 dB width is the symbol rate at EVERY roll-off (``modem/spectrum.py``).

    The tolerance is 12%, not the 1% ``modem/tests/test_spectrum.py`` holds the clean filter
    to, and the difference is the point: this measures a REAL frame — preamble, pilots,
    framing — whose symbol stream is not white, so the PSD has structure the closed form does
    not. Measured 1852 Hz against 2000 (−7.4%). Tight enough to catch measuring the wrong
    signal, loose enough not to re-test `modem.spectrum` here.
    """
    got = measured_bw26_hz(3, symbols=8000)["bw3_hz"]
    assert got == pytest.approx(SHIPPED_SYMBOL_RATE, rel=0.12), got


@pytest.mark.parametrize("idx", [4, 6])
def test_narrow_families_measure_narrower_than_the_coherent_one(idx):
    """The crawl family must come back narrower than 2648 Hz — it is the
    narrow-band half of the ladder and an equal figure would mean the measurement is
    reading the wrong signal."""
    assert measured_bw26_hz(idx, symbols=4000)["bw26_hz"] < 2000.0


# ---------------------------------------------------------------------------- #
# The structural claims the write-up makes about the shipped ladder
# ---------------------------------------------------------------------------- #
def test_the_crawl_rungs_declare_exactly_what_they_emit():
    """The control for the test above: emitter-truth airtime has no gap at all."""
    for idx in (4, 5, 6):
        link = RungLink(idx)
        emitted = link.ota.transmit(np.zeros(link.k, dtype=int)).size / link.fs
        assert emitted == pytest.approx(DEFAULT_LADDER[idx].frame_airtime_s, abs=1e-6)


def test_rungs_five_six_and_seven_are_not_dominated():
    """The counter-finding: the moderate-safe rungs win where the lean twins have no curve.

    Worth pinning because the audit was commissioned on the hypothesis that rung v4-5 is
    dominated by rung 0, and it is not — it is the argmax on `poor` and `flutter`, which the
    coherent FER surface does not cover and the Doppler gate therefore locks the lean rungs
    out of.
    """
    res = surface_argmax(step_db=0.5)
    # Rung v4-5 was retired from selection 2026-10-11 for its 4x twin, rung 12 (N4), which now holds
    # its role (+13...+15 dB on `good`, and the moderate-safe top). Rung v4-7 was retired 2026-10-12
    # for its 4x twin, rung 13, which now holds its band: 2, 12 and 13 must each win somewhere
    # (their v4 predecessors 5, 7 and 2 were deleted in the v5 renumbering).
    for idx in (2, 12, 13):
        assert res["unrestricted"][idx], idx
