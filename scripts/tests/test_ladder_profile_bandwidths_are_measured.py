"""The shape table's bandwidths must be the emitter's, not a stale literal.

``scripts/run_ladder_profile.py`` prices every row's ``pct_shannon`` — the GOAL G1 metric —
against a per-rung −26 dB bandwidth held in a module constant. That constant has already
drifted twice in one direction:

* it carried SINGLE-BURST readings, which `modem.spectrum.occupied_bandwidth` documents as
  biased NARROW (rung 4: 595.0 stated, 850.1 measured over 20 frames — a 43% under-report,
  and a narrow bandwidth flatters the percentage-of-Shannon it feeds); and
* it looked the rung up with ``.get(idx, BW_COHERENT_HZ)``, so a split-baud rung missing from
  the table silently priced at the COHERENT family's 2648 Hz. Rung 7 hit exactly that on the
  day it was appended.

This is the CLAUDE.md model-vs-emitter cross-assert applied to bandwidth: the width the
profile declares is the width the modulator emits. It is the same class of defect as the
airtime drift, which survived for months because two codebases described one burst with no
test between them.

Slow by construction — it renders 20 frames of each split-baud rung (rung 6 alone is 15
minutes of audio) — so it is marked ``slow``.
"""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arq.phy import RungLink  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from modem.spectrum import occupied_bandwidth  # noqa: E402

from run_ladder_profile import (  # noqa: E402
    BW_COHERENT_HZ, BW_SPLIT_BAUD_HZ, rung_bandwidth_hz,
)

#: Averaging that makes the estimate stable. Below this the width reads narrow.
_FRAMES = 20
_NPERSEG = 8192
#: Payload seeds the declared means are defined over. Rung 5's width is data-dependent
#: (8.1% across seeds, 600.1..649.9), so the table declares a mean over a FIXED seed set and
#: this test must reproduce that same set — a single seed there is not a reproducible number.
_SEEDS = range(100, 108)


def test_every_selectable_split_baud_rung_has_a_measured_bandwidth():
    """No split-baud rung may reach the profile without its own measured width.

    The failure this pins is not a wrong number, it is a MISSING one silently answered with
    the coherent family's. `rung_bandwidth_hz` must raise for an unlisted robust rung.
    """
    from arq.phy import selectable_rungs

    robust = [i for i in selectable_rungs() if DEFAULT_LADDER[i].mode == "robust"]
    assert robust, "the ladder has no selectable split-baud rung — has the family moved?"
    for idx in robust:
        assert idx in BW_SPLIT_BAUD_HZ, (
            f"rung {idx} is split-baud and selectable but has no measured bandwidth; "
            f"it would have priced at the coherent {BW_COHERENT_HZ} Hz"
        )

    missing = max(BW_SPLIT_BAUD_HZ) + 1
    if missing < len(DEFAULT_LADDER) and DEFAULT_LADDER[missing].mode == "robust":
        with pytest.raises(KeyError):
            rung_bandwidth_hz(missing)


@pytest.mark.slow
@pytest.mark.parametrize("idx", sorted(BW_SPLIT_BAUD_HZ))
def test_declared_bandwidth_matches_the_emitter(idx: int):
    """The declared −26 dB width is what the modulator actually emits, within 2%.

    Measured the way CLAUDE.md requires — over tens of thousands of symbols rather than one
    burst — because a short record biases the answer narrow and narrow flatters G1.
    """
    link = RungLink(idx)
    widths = []
    for seed in _SEEDS:
        rng = np.random.default_rng(seed)
        audio = np.concatenate(
            [link.transmit_burst([rng.integers(0, 2, link.k)]) for _ in range(_FRAMES)]
        )
        widths.append(occupied_bandwidth(audio, link.fs, nperseg=_NPERSEG)["bw26_hz"])
    got = float(np.mean(widths))
    want = BW_SPLIT_BAUD_HZ[idx]
    assert got == pytest.approx(want, rel=0.02), (
        f"rung {idx}: profile declares {want:.1f} Hz at −26 dB, emitter measures {got:.1f} Hz "
        f"(mean of {len(list(_SEEDS))} seeds x {_FRAMES} frames)"
    )


@pytest.mark.slow
def test_a_single_burst_reads_narrow_which_is_why_the_table_was_wrong():
    """The control for the 2026-09-22 correction: one burst under-reports rung 4.

    Keeping this executable stops the table being 'corrected' back to a single-burst reading
    by a future session that measures it the quick way and finds a different number.
    """
    # The case the correction was made on: rung 4 at the L192 preamble it keyed until owner
    # gate 9 (2026-09-28), whose 20-frame average is 850.1 Hz. At L48 the frame is 8.6 s and the
    # single-burst reading happens to sit just inside 0.8x (500 against 618.8), so the bias is
    # pinned where it was measured rather than on a threshold the new geometry grazes.
    link = RungLink(4, preamble_len=192)
    averaged_l192 = 850.1
    rng = np.random.default_rng(7)
    one = occupied_bandwidth(link.transmit_burst([rng.integers(0, 2, link.k)]),
                             link.fs, nperseg=4096)["bw26_hz"]
    assert one < 0.8 * averaged_l192, (
        f"a single rung-4 (L192) burst read {one:.1f} Hz against the averaged "
        f"{averaged_l192:.1f} — the narrow bias this test documents has gone, so the "
        f"averaging requirement may no longer be needed"
    )
