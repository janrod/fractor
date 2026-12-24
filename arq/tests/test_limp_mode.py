"""Limp mode withholds rungs 0 and 15 on CONNECT bit 3 (A13 Step 2, owner 2026-12-11).

`docs/reference/prd_calibrated_default_2026-12-11.md` §3 item 4: a station with no calibration on its band (no stored
drive, no ramp this session, no `--tx-peak`) is in limp mode. It keys the safe peak, and its transmissions fly neither
rung 0 (the coherent top below rung 15) nor rung 15. The receiver commands the rung, so the peer must learn it: the
reserved bit 3 became CAP_CALIBRATED_FAMILY, read per direction as bit 6 is (`test_top_rung_gates.py`), so both ends
hold one map. A session advertises it by default (the simulators' stations are calibrated); the station clears it.
"""
import numpy as np

from arq.link import AdaptiveLink, absorb_window
from arq.phy import session_rungs
from arq.rate_control import DEFAULT_LADDER, RateController
from arq.turn import CAP_CALIBRATED_DRIVE, CAP_CALIBRATED_FAMILY, TurnRole, TurnSession

R0, R15 = 0, 15
GRID = np.arange(10.0, 32.01, 0.25)


def _ctl(family, drive=True):
    c = RateController(ladder=tuple(DEFAULT_LADDER[i] for i in sorted(session_rungs())), criterion="goodput")
    c.drive_calibrated, c.family_calibrated = drive, family
    return c


def _picks(c, doppler=0.05):
    return {DEFAULT_LADDER.index(c._select_corrected(float(s), False, doppler)) for s in GRID}


def test_bit_3_is_the_calibrated_family_and_only_rungs_0_and_15_need_it():
    assert CAP_CALIBRATED_FAMILY == 1 << 3
    assert {i for i, p in enumerate(DEFAULT_LADDER) if p.needs_calibrated_family} == {R0, R15}


def test_a_calibrated_controller_still_selects_rung_0_and_a_limp_one_selects_neither_top():
    assert R0 in _picks(_ctl(True)) and R15 in _picks(_ctl(True))
    limp = _picks(_ctl(False))
    assert R0 not in limp and R15 not in limp
    assert max(limp, key=lambda i: DEFAULT_LADDER[i].info_bps) == 12     # capped at rung 12, the owner's answer


def test_a_session_sets_the_bit_by_default_and_the_station_can_clear_it():
    a = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign="JA1CALL")
    assert a._connect_payload()[1] & CAP_CALIBRATED_FAMILY
    a.advertise_calibrated_family(False)
    caps = a._connect_payload()[1]
    assert not caps & CAP_CALIBRATED_FAMILY and not caps & CAP_CALIBRATED_DRIVE
    assert not TurnSession(TurnRole.INITIATOR, data=b"x", calibrated_family=False)._connect_payload()[1] \
        & CAP_CALIBRATED_FAMILY


def test_the_peer_reads_the_bit_only_once_heard():
    a = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign="JA1CALL")
    b = TurnSession(TurnRole.RESPONDER, session_id=7, callsign="JA1AAA")
    assert b.peer_calibrated_family is False
    a.advertise_calibrated_family(False)
    b._consume_connect(a._connect_payload())
    assert b.peer_calibrated_family is False
    c = TurnSession(TurnRole.RESPONDER, session_id=7, callsign="JA1AAA")
    c._consume_connect(TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign="JA1CALL")._connect_payload())
    assert c.peer_calibrated_family is True


def _pair(a_family, b_family):
    """Two links after the CONNECT exchange, both drives calibrated for rung 15, each family as given."""
    a, b = AdaptiveLink(), AdaptiveLink()
    for x in (a, b):
        x.drive_calibrated = True
        x.peer_drive_calibrated = True
    a.family_calibrated, b.family_calibrated = a_family, b_family
    a.peer_family_calibrated, b.peer_family_calibrated = b_family, a_family
    return a, b


def test_both_ends_hold_one_map_and_a_limp_transmitter_gets_neither_top():
    for fam in ((True, False), (False, True), (True, True), (False, False)):
        a, b = _pair(*fam)
        for snr in GRID:
            for tx, rx, limp in ((a, b, not fam[0]), (b, a, not fam[1])):
                sent = tx._rung_for(float(snr), 0.05, keyer="self")
                assert sent == rx._rung_for(float(snr), 0.05, keyer="peer"), (fam, snr)
                if limp:
                    assert sent not in (R0, R15), (fam, snr, sent)


def test_the_window_bridges_the_peers_bit_once_its_connect_is_heard():
    """`absorb_window` copies the peer's bit 3 onto the link each window, as it does bit 6; before the CONNECT is heard
    the peer keys no data, and the link keeps its default."""
    link = AdaptiveLink()
    sess = TurnSession(TurnRole.RESPONDER, session_id=7, callsign="JA1AAA")
    absorb_window(link, sess, [], float("nan"), None, None)
    assert link.peer_family_calibrated is True
    limp = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign="JA1CALL")
    limp.advertise_calibrated_family(False)
    sess._consume_connect(limp._connect_payload())
    absorb_window(link, sess, [], float("nan"), None, None)
    assert link.peer_family_calibrated is False
