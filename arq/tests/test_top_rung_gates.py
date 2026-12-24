"""Rung 15, the 64-QAM top rung (owner gate 2026-10-18, "land, calibrated only"; BACKLOG T-qam).

Two selector gates carry the landing (`docs/bench_results/top_rung_landing_2026-10-18.md`, `sim`):
* the 1 dB step-up margin (T-qam step 4, `top_rung_margin_2026-10-18.md`): the rung is eligible only
  where its own chain row reads FER <= 0.10 at the reported SNR minus 1 dB;
* the calibrated-drive gate: at the default drive 64-QAM splattered to 2910 Hz on the FTX-1F
  (`p_emit_ftx1f_2026-10-18.md`), so nothing selects it unless the controller is told the drive is
  calibrated. Per direction (owner gate 2026-10-18, "make the newest rung selectable"): a station
  keying at a calibrated drive says so in its CONNECT (`CAP_CALIBRATED_DRIVE`), and both ends map a
  report to a rung with the TRANSMITTER's bit, so `AdaptiveLink._rung_for` stays one map at both ends."""
import numpy as np

from arq.link import AdaptiveLink
from arq.turn import CAP_CALIBRATED_DRIVE, TurnRole, TurnSession
from arq.phy import session_rungs
from arq.rate_control import DEFAULT_LADDER, FLOOR_FER, RateController, expected_fer

TOP = 15
GRID = np.arange(16.0, 30.01, 0.25)


def _ctl(calibrated):
    c = RateController(ladder=tuple(DEFAULT_LADDER[i] for i in sorted(session_rungs())),
                       criterion="goodput")
    c.drive_calibrated = calibrated
    return c


def _picks(c, doppler=0.05):
    return [DEFAULT_LADDER.index(c._select_corrected(float(s), False, doppler)) for s in GRID]


def test_rung_27_is_the_64qam_top_rung_with_both_gates():
    p = DEFAULT_LADDER[TOP]
    assert p.turbo_config.constellation == "64qam" and p.block_bits == 5184
    assert p.info_bps == 6750.0 and p.step_up_margin_db == 1.0 and p.needs_calibrated_drive
    assert TOP in session_rungs()
    assert not any(q.needs_calibrated_drive or q.step_up_margin_db for i, q in enumerate(DEFAULT_LADDER) if i != TOP)


def test_an_uncalibrated_controller_never_selects_it():
    assert TOP not in _picks(_ctl(False))


def test_the_deployable_link_ships_the_gate_closed():
    """Closed both ways until a calibrated drive is set and the peer's bit is heard."""
    link = AdaptiveLink()
    assert link.drive_calibrated is False and link.peer_drive_calibrated is False


def test_the_bit_rides_the_connect_and_is_read_only_once_heard():
    a = TurnSession(TurnRole.INITIATOR, data=b"x", session_id=7, callsign="JA1CALL")
    b = TurnSession(TurnRole.RESPONDER, session_id=7, callsign="JA1AAA")
    assert not a._connect_payload()[1] & CAP_CALIBRATED_DRIVE
    a.advertise_calibrated_drive(True)
    assert a._connect_payload()[1] & CAP_CALIBRATED_DRIVE
    assert b.peer_calibrated_drive is False          # nothing heard yet
    b._consume_connect(a._connect_payload())
    assert b.peer_calibrated_drive is True
    assert TurnSession(TurnRole.INITIATOR, data=b"x", calibrated_drive=True)._connect_payload()[1] \
        & CAP_CALIBRATED_DRIVE


def _pair(a_calibrated, b_calibrated):
    """Two links as they stand after the CONNECT exchange: each knows its own drive and the peer's."""
    a, b = AdaptiveLink(), AdaptiveLink()
    a.drive_calibrated, b.drive_calibrated = a_calibrated, b_calibrated
    a.peer_drive_calibrated, b.peer_drive_calibrated = b_calibrated, a_calibrated
    return a, b


def test_both_ends_hold_one_map_in_each_direction():
    """The sender's choice equals the receiver's prediction at every report, every pairing.

    This is what a station-local flag broke: a calibrated sender flying rung 15 to a receiver that
    predicts rung 0 and never decodes at 27."""
    for cal in ((True, False), (False, True), (True, True), (False, False)):
        a, b = _pair(*cal)
        for snr in GRID:
            for tx, rx in ((a, b), (b, a)):
                assert tx._rung_for(float(snr), 0.05) == rx._rung_for(float(snr), 0.05, keyer="peer")


def test_only_the_calibrated_direction_flies_rung_27():
    a, b = _pair(True, False)
    assert a._rung_for(28.0, 0.05) == TOP          # a keys 27 to b at +28 dB
    assert b._rung_for(28.0, 0.05) != TOP          # b never keys it to a
    assert b._rung_for(28.0, 0.05, keyer="peer") == TOP


def test_calibrated_it_steps_up_exactly_one_margin_above_its_rows_crossing():
    """Eligible where FER(snr - 1 dB) <= 0.10 on its own chain row, and the argmax there."""
    picks = _picks(_ctl(True))
    p = DEFAULT_LADDER[TOP]
    eligible = [expected_fer(p, s - 1.0, "good") <= FLOOR_FER for s in GRID]
    first = next(s for s, e in zip(GRID, eligible) if e)
    assert all(r == TOP for s, r in zip(GRID, picks) if s >= first)
    assert all(r != TOP for s, r in zip(GRID, picks) if s < first)
    # Without the margin it would already be eligible one dB lower: the margin is what moves it.
    assert expected_fer(p, first - 1.0, "good") <= FLOOR_FER < expected_fer(p, first - 1.25 - 1.0, "good")


def test_the_doppler_gate_still_holds_it():
    """Built on rung 0's base: unknown or fast Doppler keeps it locked, calibrated or not."""
    c = _ctl(True)
    assert TOP not in _picks(c, doppler=None) and TOP not in _picks(c, doppler=1.0)


def test_below_the_top_rung_the_calibrated_ladder_is_unchanged():
    """The gates touch only rung 15: calibrated or not, every pick below its threshold is identical."""
    off, on = _picks(_ctl(False)), _picks(_ctl(True))
    assert [a for a, b in zip(off, on) if b != TOP] == [b for b in on if b != TOP]
