"""H-ramp (defect, 2026-10-18): a dead burst in an IDLE window must not blind it to the CONNECT that follows.

Measured on the bench (`docs/bench_results/cap_bit6_sessions_2026-10-18.md`, `RF-bench`): the peer's
drive-calibration ramp (rung-3 bursts of random bits) sat in front of CONNECT 1, the responder's idle window
decoded the whole buffer, its coherent pass acquired on the ramp and read every slot from there, and two
CONNECTs were lost in every calibrated session. This drives the station's own receive path
(`RxTurn.receive_streaming` over `MockStreamingCapture`, real defaults) with one dead burst and a CONNECT
one second after it: the CONNECT is heard and the window resolves on it. The fix was a dead-burst skip; the
frame-driven receiver (`prd_frame_driven_receiver_2026-11-22.md`) decodes each detected frame over its own span, so
the ramp's burst is one failed span decode and never shares a span with the CONNECT. The second test holds the same
under a decode stall that lets the CONNECT air while the loop is busy.
"""
from __future__ import annotations

import argparse
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from radio.streaming import MockStreamingCapture, ScriptedEmission  # noqa: E402

station = pytest.importorskip("scripts.stations.station_v0_03")

GAIN = 0.132          # CONNECT peak at the receiver: about +22 dB@4k over NOISE_STD, the bench's link
NOISE_STD = 0.01


def _args(argv):
    """The station's own defaults: `main`'s parser, stopped before it opens anything."""
    class _Got(Exception):
        pass
    orig = argparse.ArgumentParser.parse_args

    def grab(self, a=None, ns=None):
        raise _Got(orig(self, a, ns))
    argparse.ArgumentParser.parse_args = grab
    try:
        station.main(argv)
    except _Got as g:
        return g.args[0]
    finally:
        argparse.ArgumentParser.parse_args = orig
    raise AssertionError("main did not parse")


def _window(tmp_path):
    a_link, A = station.build(_args(["--role", "initiator", "--session-id", "7", "--message", "x" * 300,
                                     "--callsign", "JA1CALL"]))
    b_link, B = station.build(_args(["--role", "responder", "--session-id", "7", "--callsign", "JA1CALL"]))
    fs = b_link.capture_fs
    act = A.start()
    con, rung = a_link.transmit(act.frames, built_k=act.built_k)
    con = np.asarray(con, float)
    if abs(a_link.rung_fs(rung) - fs) > 1.0:
        # The call is robust since 4b (rung 7, the 4 kHz family): the station resamples to the card's rate before it
        # keys (`station_v0_03._tx`), so the scripted emission is resampled the same way.
        from radio.hardware import resample_rational
        con = resample_rational(con, a_link.rung_fs(rung), fs)
    con = con / np.abs(con).max() * GAIN
    lk = a_link.link(a_link.anchor)
    rng = np.random.default_rng(0xD71)
    dead = np.asarray(lk.transmit_burst([rng.integers(0, 2, lk.k) for _ in range(2)]), float)
    dead = dead / np.abs(dead).max() * GAIN * 1.5     # the loudest ramp step, above the CONNECT
    t_con = 3.0 + dead.size / fs + 1.0
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(3.0, dead), ScriptedEmission(t_con, con)],
                               duration_s=t_con + 160.0, noise_std=NOISE_STD, seed=3)   # past the idle ceiling
    turn = station.RxTurn(b_link, B, station.SessionLog(str(tmp_path / "b.jsonl"), {}), verbose=False)
    _nxt, burst, _t, _end = turn.receive_streaming(cap, B.start(), n=1, cap_fs=fs)
    return ([f.type.name for f in burst.heard if f is not None], burst.burst_end_reason, t_con + con.size / fs,
            burst.elapsed_at_stop_s)


@pytest.mark.slow
def test_a_dead_burst_does_not_blind_the_idle_window(tmp_path):
    heard, reason, t_end, stop = _window(tmp_path)
    assert heard == ["CONNECT"] and reason == "end_of_turn", (heard, reason)
    # Within a second of the CONNECT's own end (a 2.0 s coherent frame before 4b's robust call, 6.5 s since).
    assert stop < t_end + 1.0, f"resolved {stop - t_end:.1f} s after the CONNECT ended"


class _StallCapture(MockStreamingCapture):
    """A decode stall, deterministically: once past ``stall_at``, one advance jumps the clock ``stall_s`` ahead,
    as a live sound card's clock does while a slow whole-buffer decode holds the poll loop."""
    stall_at: float = 0.0
    stall_s: float = 0.0

    def advance(self, dt_s):
        if self.stall_s and self.elapsed_s() >= self.stall_at:
            dt_s, self.stall_s = dt_s + self.stall_s, 0.0
        super().advance(dt_s)


def _stalled_window(tmp_path):
    a_link, A = station.build(_args(["--role", "initiator", "--session-id", "7", "--message", "x" * 300,
                                     "--callsign", "JA1CALL"]))
    b_link, B = station.build(_args(["--role", "responder", "--session-id", "7", "--callsign", "JA1CALL"]))
    fs = b_link.capture_fs
    act = A.start()
    con, rung = a_link.transmit(act.frames, built_k=act.built_k)
    con = np.asarray(con, float)
    if abs(a_link.rung_fs(rung) - fs) > 1.0:
        # The call is robust since 4b (rung 7, the 4 kHz family): the station resamples to the card's rate before it
        # keys (`station_v0_03._tx`), so the scripted emission is resampled the same way.
        from radio.hardware import resample_rational
        con = resample_rational(con, a_link.rung_fs(rung), fs)
    con = con / np.abs(con).max() * GAIN
    lk = a_link.link(a_link.anchor)
    rng = np.random.default_rng(0xD71)
    dead = np.asarray(lk.transmit_burst([rng.integers(0, 2, lk.k) for _ in range(2)]), float)
    dead = dead / np.abs(dead).max() * GAIN * 1.5     # above the CONNECT, so a merged span acquires on it
    dead_end = 3.0 + dead.size / fs
    t_con = dead_end + 0.8                    # the bench's gap after the ramp's last burst
    cap = _StallCapture(fs=fs, emissions=[ScriptedEmission(3.0, dead), ScriptedEmission(t_con, con)],
                        duration_s=t_con + 160.0, noise_std=NOISE_STD, seed=3)
    cap.stall_at, cap.stall_s = dead_end + 0.3, con.size / fs + 2.0   # CONNECT 1 airs inside the stall
    turn = station.RxTurn(b_link, B, station.SessionLog(str(tmp_path / "s.jsonl"), {}), verbose=False)
    _nxt, burst, _t, _end = turn.receive_streaming(cap, B.start(), n=1, cap_fs=fs)
    return [f.type.name for f in burst.heard if f is not None], burst.burst_end_reason


@pytest.mark.slow
def test_a_decode_stall_does_not_hide_the_connect(tmp_path):
    """H-ramp on hardware (2026-10-19): a slow decode held the loop while the CONNECT aired; the detectors walk the
    audio it held back sub-window by sub-window, so the CONNECT is found in the backlog."""
    heard, reason = _stalled_window(tmp_path)
    assert heard == ["CONNECT"] and reason == "end_of_turn", (heard, reason)


