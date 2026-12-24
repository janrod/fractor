"""Numerical tests for the P-mid Step 0 harness (``scripts/run_p_mid_candidates.py``).

The harness injects rung-8-with-a-lower-rate-code candidates into the in-memory ladder. What
must hold: the floor read is the ladder's rule, the candidate codes are real codes at the stated
rate with rung 3's block size, and the injection never outlives the process that asked for it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arq import phy, rate_control  # noqa: E402
from scripts import run_p_mid_candidates as h  # noqa: E402


def test_floor_is_the_lowest_snr_from_which_fer_stays_under_the_gate():
    # A non-monotone curve: -2 clears but -1 does not, so the floor is 0, not -2.
    cells = {-3.0: 0.5, -2.0: 0.08, -1.0: 0.12, 0.0: 0.09, 1.0: 0.0}
    assert h.floor_db(cells) == 0.0
    assert h.floor_db({0.0: 0.2, 1.0: 0.11}) is None
    assert h.floor_db({0.0: 0.10}) == 0.0          # the gate is inclusive (FER <= 0.10)


@pytest.mark.slow
def test_candidates_are_rung_8_with_only_the_code_changed(monkeypatch):
    """k = 972 or 3x, transmitted rate exactly 1/3 or 1/4, H·Gᵀ = 0, same geometry."""
    for mod in (rate_control, phy, h.chainh):
        monkeypatch.setattr(mod, "DEFAULT_LADDER", rate_control.DEFAULT_LADDER)
    idx = h.inject()
    anchor = rate_control.DEFAULT_LADDER[h.ANCHOR]
    for name, rate in h.CANDIDATES.items():
        op = rate_control.DEFAULT_LADDER[idx[name]]
        code = h._code(name)
        frac, _, k = rate.removeprefix("nr-").partition("@")
        num, den = (int(x) for x in frac.split("/"))
        n_tx = code.n if getattr(code, "tx_idx", None) is None else code.tx_idx.size
        assert code.k == (int(k) if k else 972) and n_tx * num == code.k * den
        msgs = np.random.default_rng(1).integers(0, 2, (4, code.k))
        assert not np.any((code.encode(msgs).astype(int) @ code.H.T.astype(int)) % 2)
        # Only the code moves: every other field of the waveform is rung 3's.
        a, c = vars(anchor.turbo_config), vars(op.turbo_config)
        assert {f for f in a if a[f] != c[f]} == {"code_rate"}
        # Info rate: rung 3's 669.4 bps scaled by the block size and by its frame over the candidate's.
        link, link8 = phy.RungLink(idx[name]), phy.RungLink(h.ANCHOR)
        n, n8 = link._qam_link.frame_symbols(), link8._qam_link.frame_symbols()
        assert link.k * link.ota.pm.symbol_rate / n == pytest.approx(
            anchor.info_bps * (link.k / link8.k) * n8 / n, rel=1e-3)


def test_injection_does_not_reach_the_ladder_on_disk():
    """The candidates exist only in a process that called inject(); a fresh import is 23 rungs."""
    assert len(rate_control.DEFAULT_LADDER) == 16   # rungs 11/12/13 (N4), 14 (P9) and 15 (T-qam) are on disk
    assert not any(p.name in h.CANDIDATES for p in rate_control.DEFAULT_LADDER)
