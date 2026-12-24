"""The coherent rungs' in-burst SNR (prd_coherent_inburst_snr_2026-11-23.md; owner GO 2026-11-23).

A converged frame's data-aided Es/N0 (:func:`modem.turbo_qam.inburst_esn0_db`), moved to dB@4k by the gap method's
band rule in ``arq.phy.RungLink._decode_coherent``, must read the gap method's scale where a gap exists (falsifier 1's
law: the offline prototype read AWGN medians within +-0.12 dB on nine rungs, `inburst_snr_proto_2026-11-23.md`),
report where the gap rule withholds a value (the frame-driven receiver's window edge), never change a decode, and
be NaN on a frame that did not decode.
"""
from __future__ import annotations

import numpy as np
import pytest

from arq.phy import RungLink
from radio.tnc import make_hf_channel


def _frame(rl: RungLink, snr4k_db: float, seed: int, gap_s: float | None = None):
    rng = np.random.default_rng(seed)
    msg = rng.integers(0, 2, rl.k)
    tx = rl.transmit_burst([msg])
    if gap_s is not None:                               # a capture that opened gap_s before the burst
        active = tx[np.flatnonzero(tx)[0]:]
        tx = np.concatenate([np.zeros(int(round(gap_s * rl.fs))), active])
    y = make_hf_channel(rl.fs, cfo_hz=8.0, snr4k_db=snr4k_db, seed=seed)(np.concatenate([tx, np.zeros(int(0.3 * rl.fs))]))
    return y, msg


@pytest.mark.parametrize("frac", [False, True])
@pytest.mark.parametrize("rung", [3, 12])
def test_the_in_burst_snr_reads_the_gap_scale_on_awgn(rung, frac):
    rl = RungLink(rung, frac_spaced=frac)
    diffs = []
    for seed in (1, 2, 3):
        y, msg = _frame(rl, 16.0, seed)
        rx, _info = rl.receive_burst(y, 1)
        assert rx[0].bits is not None and np.array_equal(rx[0].bits, msg), "the frame must decode"
        assert np.isfinite(rx[0].snr4k_db) and np.isfinite(rx[0].inburst_snr4k()), rx[0]
        diffs.append(rx[0].inburst_snr4k() - rx[0].snr4k_db)
    assert abs(float(np.median(diffs))) <= 0.3, f"rung {rung} T/2={frac}: in-burst - gap {np.round(diffs, 2)}"


@pytest.mark.parametrize("frac", [False, True])
def test_a_frame_with_no_gap_still_reports_in_burst(frac):
    """The frame-driven window edge: 10 ms of audio before the preamble, below the 151 ms the gap rule needs."""
    rl = RungLink(3, frac_spaced=frac)
    y, msg = _frame(rl, 12.0, 4, gap_s=0.010)
    rx, _info = rl.receive_burst(y, 1)
    assert rx[0].bits is not None and np.array_equal(rx[0].bits, msg)
    assert np.isnan(rx[0].snr4k_db), "the gap rule withholds the report on a 10 ms gap"
    assert abs(rx[0].inburst_snr4k() - 12.0) <= 1.0, rx[0].inburst_snr4k()


def test_a_frame_that_did_not_decode_reports_no_in_burst_value():
    rl = RungLink(12)
    y, _msg = _frame(rl, -6.0, 5)
    rx, _info = rl.receive_burst(y, 1)
    assert rx[0].bits is None or not rx[0].converged or np.isnan(rx[0].inburst_snr4k())
    assert all(np.isnan(r.inburst_snr4k()) for r in rx if not r.converged)


@pytest.mark.parametrize("frac", [False, True])
def test_the_estimate_never_changes_a_decode(frac, monkeypatch):
    import modem.turbo_qam as tq
    rl = RungLink(3, frac_spaced=frac)
    y, _msg = _frame(rl, 10.0, 6)
    on, _ = rl.receive_burst(y, 1)
    monkeypatch.setattr(tq.QAMTurboLink, "inburst_snr", False)
    off, _ = rl.receive_burst(y, 1)
    assert np.array_equal(on[0].bits, off[0].bits) and on[0].converged == off[0].converged
    assert np.isnan(off[0].inburst_snr4k()) and np.isfinite(on[0].inburst_snr4k())


def test_the_window_snr_takes_the_gap_first_and_the_coherent_in_burst_only_without_one():
    """Owner 2026-11-23 (PRD section 4.2): the gap estimate wherever it exists (the better measurement against each
    frame's true SNR), the coherent in-burst value only where the gap rule withheld it; a robust frame's in-burst value
    stays its family's primary; an unparsed frame reports nothing."""
    from arq.link import AdaptiveLink
    from arq.phy import RungRx
    coh = lambda gap: [RungRx(bits=np.zeros(8, dtype=int), converged=True, snr4k_db=gap, inburst_fn=lambda: 11.5)]
    assert AdaptiveLink._window_snr(coh(9.0), [object()]) == pytest.approx(9.0), "the gap estimate first"
    assert AdaptiveLink._window_snr(coh(float("nan")), [object()]) == pytest.approx(11.5), "the fallback"
    assert np.isnan(AdaptiveLink._window_snr(coh(float("nan")), [None])), "an unparsed frame's value is not reported"
    robust = [RungRx(bits=np.zeros(8, dtype=int), converged=True, snr4k_db=9.0, snr4k_inburst_db=7.5)]
    assert AdaptiveLink._window_snr(robust, [object()]) == pytest.approx(7.5), "the robust in-burst value first"
    calls = []
    lazy = [RungRx(bits=np.zeros(8, dtype=int), converged=True, snr4k_db=9.0,
                   inburst_fn=lambda: calls.append(1) or 11.5)]
    AdaptiveLink._window_snr(lazy, [object()])
    assert not calls, "with a gap estimate the coherent in-burst value is never computed"
