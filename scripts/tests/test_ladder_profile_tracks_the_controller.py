"""The shape table must describe the station the repo actually ships.

`scripts/run_ladder_profile.py` is the source of the delivered-rate-vs-SNR table in
CLAUDE.md, and its rung column claims to be "the rung the station would select". That claim
was false at the depths the table exists to describe: it re-derived its own selection rule
(a hard floor gate, ranked on ``info_bps x (1 - FER)``) and at −12/−13 dB@4k reported rung 5
at 5.1 bps where the deployable selects rung 4 at 15.4 — a 3x understatement.

Two guards, for the two ways this went wrong:

1. **It must agree with a controller built the way `arq.link.AdaptiveLink` builds one.**
   Not the one the profile holds — an independently constructed one, so the test fails if
   the profile's construction drifts from the deployable's.
2. **No row may exceed Shannon.** The first attempt at the fix ranked on
   ``RateController.goodput_bps`` alone, missing `_priced_on_curve`'s grid-awareness: below
   +4 dB `expected_fer` CLAMPS to the grid-bottom value instead of returning None, so rung v4-4
   read FER 0.13 at −26 dB and the table reported 1434 bps at 9908% of Shannon. A row above
   100% is a physical impossibility and the cheapest possible detector for that whole class.
"""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arq.phy import session_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER, RateController  # noqa: E402

from run_ladder_profile import (  # noqa: E402
    CHANNEL_DOPPLER_HZ, SNR_GRID, best_at, rows,
)


def _deployable_controller() -> RateController:
    """Constructed the way `arq.link.AdaptiveLink.__init__` constructs it, independently."""
    return RateController(
        ladder=tuple(DEFAULT_LADDER[i] for i in sorted(session_rungs())),
        criterion="goodput")


@pytest.mark.parametrize("channel", sorted(CHANNEL_DOPPLER_HZ))
def test_profile_selects_what_the_deployable_selects(channel: str):
    """Every row's rung is the rung `AdaptiveLink`'s controller returns at that SNR."""
    ctl = _deployable_controller()
    doppler = CHANNEL_DOPPLER_HZ[channel]
    for snr in SNR_GRID:
        got = best_at(float(snr), channel)
        want = ctl.select_stateless(float(snr), fast_fading=False, doppler_hz=doppler)
        if want is None:
            assert got is None, f"{channel} {snr:+} dB: profile picked {got}, station picks none"
            continue
        assert got is not None, f"{channel} {snr:+} dB: station picks {want.name}, profile none"
        assert got[1].name == want.name, (
            f"{channel} {snr:+} dB@4k: profile says {got[1].name}, the deployable selects "
            f"{want.name} — the table is describing a station this repo does not ship"
        )


@pytest.mark.parametrize("channel", sorted(CHANNEL_DOPPLER_HZ))
def test_no_row_beats_shannon(channel: str):
    """A row above 100% of capacity is impossible; it means the FER clamp leaked through.

    Below the surface's +4 dB grid bottom `expected_fer` clamps rather than returning None,
    so a rung priced off that clamp reports its full rate at any depth. That produced 9908%
    of Shannon once. Capacity is the cheapest detector for the entire class.
    """
    for row in rows(channel):
        if row.get("rung") is None:
            continue
        assert row["pct_shannon"] <= 100.0, (
            f"{channel} {row['snr']:+} dB@4k: rung {row['rung']} reported at "
            f"{row['pct_shannon']:.1f}% of Shannon in {row['bw_hz']:.0f} Hz — above capacity, "
            f"so the number is an artefact, not a result"
        )
