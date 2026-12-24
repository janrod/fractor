"""`frame_airtime_s` is the ladder's PRICE for a rung. It is not the emitted length.

This caught a sweep on 2026-09-23. A pilot-diet study varied `QAMTurboConfig.pilot_len` and
`data_block` on rung 3 and computed the rate as ``link.k / link.frame_airtime_s``. That
reported **615 bps for every variant**, because `frame_airtime_s` comes from `CostModel`'s
pricing of the rung and does not move when the waveform's geometry does. The emitted rates
actually spanned 488.4 to 571.1 bps, so the study measured only FER with the entire benefit
of the change invisible.

Two separate facts, and both matter:

* **For the coherent rungs the two differ by the keying bracket** — `frame_airtime_s` is the
  un-bracketed frame while the emitter keys the 0.41 s lead/tail as well (WS-H D1/H1). Rung 3
  is 1.580 s declared against 1.990 s emitted, a 26% gap, so even for the SHIPPED config
  dividing by the declared value overstates the rate.
* **For the robust rungs they agree exactly**, because those rungs declare the emitter-truth
  `SplitBaudLink.total_airtime_s` (the FD1 cross-assert). That asymmetry is the trap: a sweep
  validated on a robust rung will look correct and then silently mislead on a coherent one.

So: anything varying waveform geometry must divide by ``audio.size / fs``.
"""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import dataclasses

import numpy as np
import pytest

from arq.phy import RungLink
from arq.rate_control import DEFAULT_LADDER


@pytest.mark.parametrize("rung", [4, 5, 6, 7])
def test_the_robust_rungs_declare_the_emitter_truth(rung: int):
    """Where the ladder promises emitter-truth, it must hold exactly (FD1)."""
    link = RungLink(rung)
    audio = link.transmit_burst([np.zeros(link.k, dtype=int)])
    assert audio.size / link.fs == pytest.approx(link.frame_airtime_s, abs=5e-3)


@pytest.mark.parametrize("rung", [0, 11, 3])
def test_the_coherent_rungs_declare_LESS_than_they_key(rung: int):
    """The gap is the keying bracket, and it is big enough to matter.

    Asserted as a property rather than a constant so it documents the direction: the declared
    value is always the SHORTER one, so dividing by it always OVERSTATES the rate.
    """
    link = RungLink(rung)
    audio = link.transmit_burst([np.zeros(link.k, dtype=int)])
    emitted = audio.size / link.fs
    assert emitted > link.frame_airtime_s, (
        f"rung {rung}: emitted {emitted:.3f}s is not longer than the declared "
        f"{link.frame_airtime_s:.3f}s — if the bracket is now charged, this file's premise "
        f"changed and its docstring is stale"
    )
    assert emitted - link.frame_airtime_s == pytest.approx(0.41, abs=0.02), (
        f"rung {rung}: the declared/emitted gap is {emitted - link.frame_airtime_s:.3f}s, "
        f"not the 0.41 s keying bracket"
    )


def test_frame_airtime_s_does_not_track_a_geometry_change():
    """The trap itself, demonstrated: change the waveform, the price does not move.

    This is not a defect to fix — `frame_airtime_s` is a ladder price and pricing a
    hypothetical geometry is not its job. It is a fact any sweep must know.
    """
    import arq.phy as phy
    import arq.rate_control as rc

    base = rc.DEFAULT_LADDER[3]
    shipped = RungLink(3)
    shipped_emitted = shipped.transmit_burst(
        [np.zeros(shipped.k, dtype=int)]).size / shipped.fs

    tc = dataclasses.replace(base.turbo_config, pilot_len=12, data_block=96)
    ladder = list(rc.DEFAULT_LADDER)
    ladder[3] = dataclasses.replace(base, turbo_config=tc)
    saved = rc.DEFAULT_LADDER
    try:
        rc.DEFAULT_LADDER = tuple(ladder)
        phy.DEFAULT_LADDER = rc.DEFAULT_LADDER
        lean = phy.RungLink(3)
        lean_emitted = lean.transmit_burst([np.zeros(lean.k, dtype=int)]).size / lean.fs
        # The waveform genuinely changed...
        assert lean_emitted < shipped_emitted - 0.1, (
            "a 29.4% -> 11.1% pilot cut did not shorten the burst; the override did not take"
        )
        # ...and the declared price did not notice.
        assert lean.frame_airtime_s == pytest.approx(shipped.frame_airtime_s, abs=1e-9), (
            "frame_airtime_s now tracks geometry — good, but this test's warning is obsolete "
            "and the sweeps that divide by audio.size/fs can be simplified"
        )
    finally:
        rc.DEFAULT_LADDER = saved
        phy.DEFAULT_LADDER = saved
