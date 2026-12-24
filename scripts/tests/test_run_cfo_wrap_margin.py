#!/usr/bin/env python3
"""The wrap probe must be the shipped resolver — asserted, not assumed.

``scripts/run_cfo_wrap_margin.py`` reports a *negative*: a perfect CFO-wrap resolver
buys nothing at the mid-ladder geometry. A negative rests entirely on the instrument
being the deployed code, because an instrument that paraphrases the receiver can
exonerate a defect it never measured. This file pins the claims the note rests on:

* the probe's :meth:`WrapProbeOTA._resolve_cfo_wrap` returns **exactly** what
  :meth:`modem.otalink.OTALink._resolve_cfo_wrap` returns on the same ``(bb, acq)``;
* ``force_k`` moves the answer by whole alias steps and by nothing else, so the
  ``genie_wrap`` arm differs from ``shipped`` in the branch alone;
* the true-CFO bookkeeping is right — an imposed dial offset lands on the wrap index
  the arithmetic says it should;
* the genie frame start is the one the shipped acquisition recovers on a clean path;
* the 0.55 floor rule really does require every point **above** the floor to pass too.

Kept to the cheapest rung (R=1, a 1.03 s frame) so it runs with the unit suite rather
than the sweeps, except where the alias arithmetic needs the family's own geometry.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from modem.otalink import OTALink  # noqa: E402
from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402
from scripts.run_cfo_wrap_margin import (  # noqa: E402
    ARMS,
    AUDIO_FS,
    CHIP_RATE,
    LEAD_SILENCE_S,
    PROBE_K,
    build_probe_ota,
    floors,
    flat_profile,
    make_frame,
    static_sel_profile,
    true_frame_start,
)
import scripts.run_midladder_rungs as MID  # noqa: E402

CHEAP_SPREAD, CHEAP_M = 1, 16
CLEAN_SNR_DB = 20.0


def _clean_frame(spread=CHEAP_SPREAD, m=CHEAP_M, dial=0.0):
    ota = build_probe_ota(spread, m)
    ota.true_cfo_hz = float(dial)
    msg, meta, n, noisy = make_frame(ota, None, CLEAN_SNR_DB, dial, 1, 2, 3)
    bb, acq = ota._detect(noisy)
    return ota, msg, meta, n, noisy, bb, acq


def test_the_probe_returns_exactly_what_the_shipped_resolver_returns():
    """The whole negative result is 'the shipped resolver is not the defect'. If the
    probe merely resembles it, that sentence is unsupported."""
    for dial in (0.0, 40.0, -40.0):
        ota, *_rest, bb, acq = _clean_frame(dial=dial)
        stock = MID.build_ota(CHEAP_SPREAD, False, CHEAP_M)
        ota.force_k = False
        mine, mine_res = ota._resolve_cfo_wrap(bb, acq)
        theirs, theirs_res = OTALink._resolve_cfo_wrap(stock, bb, acq)
        assert mine == theirs, f"probe {mine} != shipped {theirs} at dial {dial}"
        assert mine_res == theirs_res


def test_the_probe_records_every_candidate_it_scored():
    ota, *_rest, bb, acq = _clean_frame()
    ota.force_k = False
    ota._resolve_cfo_wrap(bb, acq)
    assert set(ota.probe["corr"]) == {str(k) for k in PROBE_K}
    # The shipped decision ranks only `cfo_wrap_candidates` of them.
    n = int(ota.cfg.cfo_wrap_candidates)
    assert abs(ota.probe["best_k"]) <= n


def test_forcing_the_branch_moves_the_answer_by_whole_alias_steps_only():
    """``genie_wrap`` must differ from ``shipped`` in the wrap index and in nothing
    else — otherwise 'fixing the wrap buys nothing' is comparing two different fixes."""
    ota, *_rest, bb, acq = _clean_frame()
    ota.force_k = False
    shipped, _ = ota._resolve_cfo_wrap(bb, acq)
    ota.force_k = True
    genie, _ = ota._resolve_cfo_wrap(bb, acq)
    ota.force_k = False
    step = 2.0 * ota._cfo_capture_hz()
    k = (genie - shipped) / step
    assert abs(k - round(k)) < 1e-9, "the two arms differ by a non-integer alias step"


@pytest.mark.parametrize("dial", [0.0, 40.0, -40.0])
def test_the_true_cfo_bookkeeping_lands_on_the_right_wrap_index(dial):
    """``correct_k`` is what the whole measurement is scored against. At the cheap
    geometry the capture range is wide enough that every dial here is k = 0; the
    ±125 Hz cases are exercised by the family geometry below."""
    ota, *_rest, bb, acq = _clean_frame(dial=dial)
    ota.force_k = False
    ota._resolve_cfo_wrap(bb, acq)
    step = 2.0 * ota._cfo_capture_hz()
    assert ota.probe["correct_k"] == round((dial - acq.cfo_hz) / step)
    # The branch-corrected estimate is the true offset to well inside the tolerance.
    resid = abs(acq.cfo_hz + ota.probe["correct_k"] * step - dial)
    assert resid < 1.0, f"branch-corrected residual {resid} Hz on a clean path"


def test_a_dial_past_the_capture_range_is_a_nonzero_wrap_at_the_family_geometry():
    """The family's ``ls=16`` at 2000 chips/s captures only ±62.5 Hz, so a +100 Hz dial
    aliases — which is the case ``cfo_wrap_candidates`` exists for, and the case whose
    bookkeeping a k = 0-only test would never exercise."""
    ota, *_rest, bb, acq = _clean_frame(spread=8, m=64, dial=100.0)
    assert abs(acq.cfo_hz) <= ota._cfo_capture_hz() + 1e-6
    ota.force_k = False
    resolved, _ = ota._resolve_cfo_wrap(bb, acq)
    assert ota.probe["correct_k"] == 1
    assert abs(resolved - 100.0) < 1.0


def test_the_predicted_frame_start_is_the_one_acquisition_recovers():
    ota, _msg, _meta, n, noisy, _bb, _acq = _clean_frame()
    _mf, info = ota.acquire(noisy, n)
    assert info.frame_start == true_frame_start(ota, int(LEAD_SILENCE_S * AUDIO_FS))


def test_the_flat_profile_has_no_delay_spread_and_the_static_one_no_doppler():
    """The H1/H2 discriminators are only discriminating if each really isolates one
    variable."""
    flat = flat_profile(0.5)
    assert flat.delay_spread_s == 0.0
    assert flat.max_doppler_spread_hz == 0.5
    sel = static_sel_profile(1.0)
    assert sel.delay_spread_s == pytest.approx(1e-3)
    assert sel.max_doppler_spread_hz == 0.0


def test_a_floor_needs_every_point_above_it_too():
    """A curve that dips below 0.55 and recovers must not report the deeper crossing —
    the ladder's rule is 'this point and every point above it'."""
    rows = [{"channel": "x", "n": 32, "snr4k_db": s, **{a: v for a in ARMS}}
            for s, v in ((0.0, 32), (-2.0, 10), (-4.0, 32), (-6.0, 0))]
    fl = floors(rows, "channel")["x"]
    for a in ARMS:
        assert fl[a] is not None and fl[a] > -2.0, \
            "the floor must be the FIRST crossing, not the deepest one"


def test_the_harness_runs_at_the_shipped_chip_rate():
    """The alias step is ``fs/(ls*sps)`` — a different chip rate is a different step,
    which is why this harness is in ``test_shipped_symbol_rate.FOLLOWS``."""
    assert CHIP_RATE == SHIPPED_SYMBOL_RATE
    ota = build_probe_ota(CHEAP_SPREAD, CHEAP_M)
    assert ota.pm.symbol_rate == SHIPPED_SYMBOL_RATE
    assert ota._cfo_capture_hz() == pytest.approx(
        ota.pm.audio_fs / (2.0 * ota.cfg.ls * ota.pm.sps))


def test_every_declared_arm_is_produced_by_a_frame():
    from scripts.run_cfo_wrap_margin import run_frame
    row = run_frame(CHEAP_SPREAD, CHEAP_M, None, CLEAN_SNR_DB, 0.0, 1, 2, 3)
    for arm in ARMS:
        assert row[arm] in (0, 1), f"arm {arm} missing or not a 0/1 outcome"
    assert all(row[arm] == 1 for arm in ARMS), "a clean frame must decode on every arm"
    assert row["wrapped"] == 0
