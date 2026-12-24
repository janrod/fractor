"""C3 remedy U1c (`docs/bench_results/c3_session_cost_2026-10-04.md`): the ceiling upshift steps the
OLLA offset up on a clean decode ONLY on a robust rung reporting near its estimator ceiling, and is
byte-identical to the controller without it when off."""
from arq.link import AdaptiveLink
from arq.rate_control import DEFAULT_LADDER, ESTIMATOR_CEILING_DB, RateController


def _point(name):
    return next(p for p in DEFAULT_LADDER if p.name == name)


def test_the_link_ships_d5_and_the_bare_controller_stays_off():
    """The station has defaulted to D = 5 since 2026-10-06; the link (what the station and the
    simulators build) since the owner gate of 2026-10-13. A bare `RateController` stays off."""
    assert RateController.__dataclass_fields__["ceiling_upshift_db"].default == 0.0
    assert AdaptiveLink()._ctl.ceiling_upshift_db == 5.0
    assert AdaptiveLink(ceiling_upshift_db=0.0)._ctl.ceiling_upshift_db == 0.0


def test_a_clean_decode_near_the_ceiling_steps_up_only_when_enabled():
    rung20 = _point("robust-mid-198bps")
    ceil = ESTIMATOR_CEILING_DB[rung20.name]
    snr = ceil - 1.0                       # reported within 5 dB of the ceiling, FER curve flat
    off, on = RateController(), RateController(ceiling_upshift_db=5.0)
    for c in (off, on):
        for _ in range(10):
            c.observe(True, point=rung20, snr=snr, doppler=0.1)
    assert on.snr_offset_db > off.snr_offset_db + 1.0


def test_far_from_the_ceiling_or_coherent_it_does_nothing():
    rung20 = _point("robust-mid-198bps")
    deep = ESTIMATOR_CEILING_DB[rung20.name] - 20.0     # a deep link: nowhere near the ceiling
    coherent = next(p for p in DEFAULT_LADDER if p.mode == "turbo")
    for point, snr in ((rung20, deep), (coherent, 30.0)):
        off, on = RateController(), RateController(ceiling_upshift_db=5.0)
        for _ in range(10):
            off.observe(True, point=point, snr=snr, doppler=0.1)
            on.observe(True, point=point, snr=snr, doppler=0.1)
        assert on.snr_offset_db == off.snr_offset_db
