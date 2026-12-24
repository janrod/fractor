"""Test helper: hand a link the peer's report the frame-v9 way (`arq.link.AdaptiveLink.on_peer_report`).

Frame v9 carries the receiver's command, not the Doppler v8's sender mapped the report with, so a test that used to say
``link.on_peer_report(snr, doppler)`` now hands the link the report and the command its peer's receiver maps it to:
the same one map (`AdaptiveLink._rung_for`) at the same operands, the transmitter's own drive, and the count the
rung's full turn rounded up to the wire code (`AdaptiveLink.command_for`).
"""
from arq.frame import count_code


def report(link, snr_db, doppler_hz=None) -> None:
    """``link`` reads a peer report of ``snr_db`` (None keeps the last) commanding what v8's sender mapped it to."""
    if snr_db is None:
        link.on_peer_report(None, None)
        return
    link._path_doppler = doppler_hz
    rung = link._rung_for(float(snr_db), doppler_hz, keyer="self")
    link.on_peer_report(float(snr_db), (rung, count_code(link._full_turn_frames(rung))))
