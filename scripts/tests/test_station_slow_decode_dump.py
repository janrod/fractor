"""A window whose decode ran long is saved even though it decoded (owner 2026-10-19; BACKLOG Q-reply).

`decode_cost_2026-10-19.md`: the slow 64-QAM decode that made a reply late could not be replayed because only
decode MISSES were dumped. `RxTurn.after_decode` now also dumps a decoded window whose `decode_s` reached
`SLOW_DECODE_DUMP_S`, bounded by `SLOW_DECODE_DUMP_CAP`, and logs `slow_decode_dump`.
"""
from __future__ import annotations

import json
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

station = pytest.importorskip("scripts.stations.station_v0_03")
from arq.frame import Frame, FrameType  # noqa: E402
from scripts.tests.test_idle_dead_burst import _args  # noqa: E402


def _turn(tmp_path):
    link, sess = station.build(_args(["--role", "responder", "--session-id", "9", "--callsign", "JA1CALL"]))
    log_path = tmp_path / "r.jsonl"
    turn = station.RxTurn(link, sess, station.SessionLog(str(log_path), {}), verbose=False)
    act = sess.start()
    return turn, act, log_path


def _connect():
    return Frame(type=FrameType.CONNECT, session_id=9, end_of_turn=True)


@pytest.mark.parametrize("decode_s, dumped", [(2.0, True), (0.4, False)])
def test_a_slow_decoded_window_is_dumped_and_a_fast_one_is_not(tmp_path, decode_s, dumped):
    turn, act, log_path = _turn(tmp_path)
    rec = np.zeros(48000, dtype=np.float32)
    stem = str(tmp_path / "w")
    turn.after_decode([_connect()], 22.0, 8, keyed=False, n=1, slots=1, listen_s=act.listen_s,
                      rec=rec, cap_fs=48000.0, dump_stem=stem, decode_s=decode_s)
    assert os.path.exists(f"{stem}_slow_1.npy") is dumped
    events = [json.loads(line)["event"] for line in log_path.read_text().splitlines() if line]
    assert ("slow_decode_dump" in events) is dumped


def test_slow_dumps_are_bounded_per_session(tmp_path):
    turn, act, _log = _turn(tmp_path)
    stem = str(tmp_path / "w")
    for i in range(station.SLOW_DECODE_DUMP_CAP + 2):
        turn.after_decode([_connect()], 22.0, 8, keyed=False, n=i + 1, slots=1, listen_s=act.listen_s,
                          rec=np.zeros(4800, np.float32), cap_fs=48000.0, dump_stem=stem, decode_s=3.0)
    assert turn.slow_decode_dumps == station.SLOW_DECODE_DUMP_CAP
    assert not os.path.exists(f"{stem}_slow_{station.SLOW_DECODE_DUMP_CAP + 1}.npy")


@pytest.mark.parametrize("stop_s, dumped", [(140.25, True), (63.0, False)])
def test_a_window_resolved_long_after_its_burst_ended_is_dumped(tmp_path, stop_s, dumped):
    """Stack-sim 2026-11-11: idle CONNECTs resolved 24-78 s after their decoded end and no harness reproduced it, so
    such a window is saved for replay (`LATE_RESOLVE_DUMP_S`), and the `rx` record carries the detector's counters."""
    turn, act, log_path = _turn(tmp_path)
    stem = str(tmp_path / "w")
    window = {"window_open_mono": 1000.0, "burst_end_mono": 1062.3, "elapsed_at_stop_s": stop_s}
    turn.after_decode([_connect()], 22.0, 8, keyed=False, n=1, slots=1, listen_s=act.listen_s, window=window,
                      rec=np.zeros(48000, dtype=np.float32), cap_fs=48000.0, dump_stem=stem, decode_s=0.2)
    assert os.path.exists(f"{stem}_late_1.npy") is dumped
    recs = [json.loads(line) for line in log_path.read_text().splitlines() if line]
    assert ("late_resolve_dump" in [r["event"] for r in recs]) is dumped
    assert "crawl" in next(r for r in recs if r["event"] == "rx")


@pytest.mark.parametrize("stop_s, dumped", [(35.2, True), (3.5, False)])
def test_a_detected_ack_window_resolved_past_its_ceiling_is_dumped(tmp_path, stop_s, dumped):
    """A detected ACK carries no burst-end stamp; one whose window resolved well past its ceiling lost the time
    (stack-sim 2026-11-11: 35.2 s on a 19.9 s window against ~3.5 s, untraced), so it is saved for replay."""
    from arq.turn import DetectedAckRx
    turn, act, log_path = _turn(tmp_path)
    stem = str(tmp_path / "w")
    turn.after_decode([DetectedAckRx(0)], float("nan"), 3, keyed=True, n=1, slots=1, listen_s=19.9,
                      window={"window_open_mono": 1000.0, "elapsed_at_stop_s": stop_s},
                      rec=np.zeros(48000, dtype=np.float32), cap_fs=48000.0, dump_stem=stem, decode_s=0.2)
    assert os.path.exists(f"{stem}_late_1.npy") is dumped


@pytest.mark.parametrize("stop_s, dumped", [(27.6, True), (4.0, False)])
def test_a_long_window_that_decoded_a_connect_is_dumped_once(tmp_path, stop_s, dumped):
    """Stack-sim 2026-11-11, -2 dB@4k: an idle window heard only the fourth of four CONNECTs, 22.7 s after the first,
    and its decoded CONNECT was on time, so the late-resolve dump never fired; the window is saved once a session."""
    turn, act, log_path = _turn(tmp_path)
    stem = str(tmp_path / "w")
    for n in (1, 2):
        turn.after_decode([_connect()], 22.0, 8, keyed=False, n=n, slots=1, listen_s=act.listen_s,
                          window={"window_open_mono": 1000.0, "elapsed_at_stop_s": stop_s},
                          rec=np.zeros(48000, dtype=np.float32), cap_fs=48000.0, dump_stem=stem, decode_s=0.2)
    assert os.path.exists(f"{stem}_connect_1.npy") is dumped
    recs = [json.loads(line)["event"] for line in log_path.read_text().splitlines() if line]
    assert recs.count("connect_window_dump") == (1 if dumped else 0)
