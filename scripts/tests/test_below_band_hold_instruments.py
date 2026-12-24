"""The below-band hold instruments reproduce the table they were built on before measuring anything.

CLAUDE.md: never trust a harness that has not decoded a known-good input. The known input here is
step 2's `fade+6-to--18@10s` row; the sweep's 600 s member must reproduce it draw for draw, and
the per-run columns must be computed from the record, not assumed.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "scripts"))

import run_below_band_hold_instruments as bb  # noqa: E402
from arq import protosim as ps  # noqa: E402


@pytest.mark.parametrize("arm", ["A", "B"])
def test_sweep_600s_member_reproduces_the_standing_arm_draw_for_draw(arm):
    a = bb.run_cell(("fade+6-to--18@10s", arm, 0))
    b = bb.run_cell(("fade+6-to--18@10s-for600s", arm, 0))
    a.pop("scenario"), b.pop("scenario")
    assert a == b
    # Step 2's table for seed 0: shipped gives up inside the fade, full-frame control completes
    # after the lift.
    # The draw-for-draw equality above is the instrument's claim. Seed outcomes are pinned for the
    # shipped arm only: arms B-D are monkeypatches OVER shipped behaviour, and shipped moved with
    # A7 (a) (9a04fce), so their pre-(a) seed-0 trace (B: 881 B at 684.406 s, complete 862.285 s)
    # no longer describes them. Re-derive before re-pinning.
    # Re-derived 2026-10-12 for rung 13 (rung v4-7's 4x twin): the shipped seed-0 transfer (3 kB at
    # +6 dB) now flies rung 13 and is delivered whole at 11.9 s, before the fade bites; the session
    # still gives up afterwards, because its closing exchange falls inside the fade (delivery
    # complete, teardown lost). The fade's own behaviour is pinned on a 6 kB transfer in
    # `arq/tests/test_the_fade_descent_stops_at_the_block_boundary.py`.
    # Re-derived 2026-10-13 for T-fade (the arm now carries FADE_PAYLOAD_BYTES, 20 kB, which
    # straddles the fade): shipped seed 0 gives up INSIDE the fade again, at 376.0 s before the
    # 612 s lift with 51 key-downs -- Step 2's table claim, which the 3 kB transfer had hidden by
    # finishing at 11.9 s.
    # Re-derived 2026-11-09 for frame v7: shipped seed 0 now completes, delivered at 938.9 s after the
    # 612 s lift with 71 key-downs (d7ce8e1 gave up at 376 s), because the re-cut no longer waits for
    # an acknowledged safe point inside the fade (`prd_data_unit_2026-10-11.md` §6.9).
    if arm == "A":
        assert a["complete"] and not a["gave_up"]
        assert a["t_delivered_s"] > ps.fade_lift_s(
            next(x for x in ps.deep_fade_scenarios() if x.name == "fade+6-to--18@10s"))


def test_summarise_reads_lift_and_first_delivery_off_the_record():
    sc = ps.fade_duration_scenarios()[0]                     # lift at 312 s
    rec = {"scenario": sc.name, "seed": 3, "delivery_complete": True, "t_delivered_s": 500.0,
           "progress": [[2.0, 0, 0], [12.0, 880, 0], [300.0, 880, 1], [350.0, 900, 1],
                        [500.0, 946, 2]],
           "wire_bytes": 946, "wire_delivered_bytes": 946, "keydowns": 10,
           "elapsed_virtual_s": 520.0, "gave_up": False, "rungs_used": [8],
           "invariants": {"liveness": {"ok": True, "detail": ""}}, "exception": None}
    ev = lambda t, st, kind, **d: SimpleNamespace(t=t, station=st, kind=kind, detail=d)  # noqa
    tl = [ev(1.0, "initiator", "tx", airtime_s=2.0), ev(5.0, "responder", "tx", airtime_s=1.5),
          ev(510.0, "initiator", "session-done"), ev(520.0, "responder", "session-done")]
    s = bb.summarise(rec, tl, sc)
    assert s["lift_s"] == 312.0 and s["rx_at_lift"] == 880
    assert s["lift_to_first_delivery_s"] == pytest.approx(38.0)      # 350 - 312; 300 was an ack
    assert s["air_s"] == pytest.approx(3.5) and not s["during"]
    assert (s["initiator_done_s"], s["responder_done_s"]) == (510.0, 520.0)
    # A vanished peer has no lift, so nothing is "during" and there is no recovery time.
    v = bb.summarise(dict(rec, scenario="vanish@10s"), tl, ps.peer_vanishes_scenarios()[0])
    assert v["lift_s"] is None and v["lift_to_first_delivery_s"] is None and not v["during"]
