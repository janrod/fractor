"""Protosim prices a robust CONTROL frame on its own measured curve when asked (`control_fer`)."""
from __future__ import annotations

import numpy as np

from arq import fer_surface_control as fsc
from arq.link import robust_ctl_preamble
from arq.phy import RungLink
from arq.protosim import FerModel, _control_curves


def test_the_generated_table_is_the_links_own_geometry():
    for (rung, block), row in fsc.CONTROL_FER_SURFACE.items():
        grid = fsc.SNR_GRID_DB[(rung, block)]
        assert len(row["moderate"]) == len(grid)
        assert row["moderate"][0] >= 0.9          # the bottom of each curve is measured dead
        assert row["moderate"][-1] <= 0.10        # and the top delivers
        link = RungLink(rung, message_len=block, preamble_len=robust_ctl_preamble(rung, block))
        assert link.k == block


def test_a_control_token_reads_its_curve_and_everything_else_its_rung():
    curves = _control_curves("moderate")
    with_ctl = FerModel("moderate", control_curves=curves)
    plain = FerModel("moderate")
    for (rung, block), (grid, fer) in curves.items():
        mid = float(np.median(grid))
        assert with_ctl.fer(rung, mid, block) == float(np.interp(mid, grid, fer))
        # a data frame on the same rung (its own k) is priced exactly as before
        assert with_ctl.fer(rung, mid, RungLink(rung).k) == plain.fer(rung, mid)
        assert with_ctl.fer(rung, mid) == plain.fer(rung, mid)

