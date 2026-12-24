"""The differential harness (``scripts/fd_diff.py``, instrument 2026-11-23) against a known-good window.

A harness that has not decoded a known-good input is not trusted (CLAUDE.md): one rung-8 DATA frame keyed by an
initiator built as the station builds it, in noise, starting 0.07 s into the window (the edge the 2026-11-23 grid's
wgnm2 s2 frame sat at), dumped through the station's own snapshot and window writers, must come back from the offline
reference decode, and the classes must follow from the live record beside it."""
from __future__ import annotations

import argparse
import json

import numpy as np
import pytest
from scipy.signal import resample_poly

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
import scripts.fd_diff as fd
import scripts.stations.station_v0_03 as station


def _args(role: str) -> argparse.Namespace:
    return argparse.Namespace(role=role, message="", pinned=False, no_chase=False, t2=True, acq_gate=None,
                              acq_gate_audit=0, robust_establish=True, allow_cross_fs=True, session_id=42,
                              callsign="JA1CALL", max_burst=1, doppler=None)


@pytest.fixture(scope="module")
def known_good(tmp_path_factory):
    """A dumped window holding one rung-8 DATA frame 0.07 s in, and its stem."""
    mp = pytest.MonkeyPatch()
    tx, _ = station.build(_args("initiator"))
    mp.setattr(AdaptiveLink, "tx_rung", property(lambda self: 8))       # key rung 8 for this one burst
    k = tx.link(8).k
    frame = Frame(type=FrameType.DATA, seq=0, payload=bytes(range(256))[:Frame.max_payload_bytes(k)])
    audio, rung = tx.transmit([frame], built_k=k)
    fs_tx = tx.link(rung).fs
    mp.undo()
    assert rung == 8
    x = resample_poly(audio, 48000, int(fs_tx)) if fs_tx != 48000 else np.asarray(audio)
    rng = np.random.default_rng(7)
    sig_p = float(np.mean(x[np.abs(x) > 1e-9] ** 2))
    lead = int(0.07 * 48000)
    buf = rng.standard_normal(lead + x.size + 2 * 48000) * np.sqrt(sig_p / 10.0)
    buf[lead:lead + x.size] += x

    rx, sess = station.build(_args("responder"))
    rx._report_rungs.append(8)                                          # the rung our report commanded
    pre = (rx.detected_ack_armed_fn, rx.pre_receive)
    d = tmp_path_factory.mktemp("fdrun")
    snap = station._snapshot_link(rx, sess, str(d / "B"))
    assert snap[0] is not None, snap[1]
    assert (rx.detected_ack_armed_fn, rx.pre_receive) == pre, "the snapshot must leave the live link's closures"
    assert list(d.glob("B_const_*.npy")), "the large arrays must be saved by reference"
    assert len(snap[0]) < 20 * 1024 * 1024, f"a window's pickle should be small with the arrays by reference: {len(snap[0])}"
    stem = station._dump_window(buf, snap, str(d / "B"), 1, 48000.0)
    assert stem is not None
    return d, stem


def _write_log(d, stem, frames, snr):
    (d / "B.jsonl").write_text(json.dumps({"event": "rx", "win_dump": stem, "frames": frames, "snr4k_db": snr}) + "\n")


def test_the_reference_decodes_a_known_good_window_the_live_record_missed(known_good):
    d, stem = known_good
    _write_log(d, stem, [], None)
    rows = fd.diff_run(d)
    assert len(rows) == 1 and rows[0]["ref_frames"] == ["DATA"], rows
    assert rows[0]["cls"] == "ref_more"


def test_a_window_both_receivers_heard_is_same_or_an_snr_class(known_good):
    d, stem = known_good
    ref = fd.reference_decode(stem)
    assert ref["frames"] == ["DATA"]
    _write_log(d, stem, ["DATA"], ref["snr"])
    assert fd.diff_run(d)[0]["cls"] == "same"
    _write_log(d, stem, ["DATA"], None)
    assert fd.diff_run(d)[0]["cls"] == ("snr_missing" if ref["snr"] is not None else "same")


def test_classify_names_each_difference():
    ref = dict(frames=["DATA", "DATA"], snr=5.0)
    assert fd.classify(dict(frames=["DATA"], snr4k_db=5.0), ref) == "ref_more"
    assert fd.classify(dict(frames=["DATA", "DATA", "ACK"], snr4k_db=5.0), ref) == "live_more"
    assert fd.classify(dict(frames=["DATA", "DATA"], snr4k_db=None), ref) == "snr_missing"
    assert fd.classify(dict(frames=["DATA", "DATA"], snr4k_db=3.5), ref) == "snr_diff"
    assert fd.classify(dict(frames=["DATA", "DATA"], snr4k_db=4.5), ref) == "same"
    assert fd.classify(dict(frames=[], snr4k_db=None), dict(frames=[], snr=None)) == "same"


def test_live_lateness_is_read_from_the_records_stamps():
    rec = dict(elapsed_at_stop_s=9.66, burst_end_mono=1000.0 + 6.42, window_open_mono=1000.0)
    assert fd.live_late_s(rec) == pytest.approx(3.24, abs=1e-3)
    assert fd.live_late_s(dict(elapsed_at_stop_s=2.0)) is None
