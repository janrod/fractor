"""A8: the busy detector is actually WIRED to the station, not merely present (2026-09-26).

The FSM gate (`arq/tests/test_listen_before_talk.py`) and the sensor
(`modem/tests/test_channel_busy.py`) are each tested on their own, and for one release they
were each green while `--listen-before-talk` did nothing at all — the gate had no detector
behind it and the station printed INERT. That gap is what this file exists to close: it asserts
the BINDING, which is the part neither of the other two can see.

The same shape as the reachability register's own rule: green means called, never "works".
"""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("station_v0_03_lbt", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _args(st, **kw):
    """A Namespace carrying the station's OWN parser defaults, plus overrides.

    Built from the real parser rather than by hand so this file cannot drift as flags are
    added -- and so `--lbt`'s default (on since 2026-10-13) is the shipped one rather than one
    asserted here.
    """
    seen = {}
    real = argparse.ArgumentParser.parse_args

    def capture(self, argv=None, namespace=None):
        seen["ap"] = self
        raise SystemExit(0)                      # stop `main` before it opens any hardware

    argparse.ArgumentParser.parse_args = capture
    try:
        with pytest.raises(SystemExit):
            st.main([])
    finally:
        argparse.ArgumentParser.parse_args = real
    ns = seen["ap"].parse_args(["--role", "initiator", "--session-id", "7",
                                "--message", "hi"])
    for k, v in kw.items():
        setattr(ns, k, v)
    return ns


def test_lbt_is_on_by_default_and_no_lbt_wires_nothing(st):
    """Owner gate 2026-10-13: listen-before-talk is the default (CONNECT and its retries only).
    `--no-lbt` must leave a station identical to one built before LBT existed."""
    _link, sess = st.build(_args(st))
    assert sess.cfg.channel_busy is not None
    assert getattr(sess, "busy_detector", None) is not None
    _link, sess = st.build(_args(st, lbt=False))
    assert sess.cfg.channel_busy is None
    assert getattr(sess, "busy_detector", None) is None


def test_the_flag_builds_a_detector_and_the_session_reads_it(st):
    """`--lbt` binds a real sensor, and the FSM's callback is that sensor's verdict."""
    _link, sess = st.build(_args(st, lbt=True))
    det = sess.busy_detector
    assert det is not None, "--lbt built no detector"
    assert callable(sess.cfg.channel_busy)
    assert sess.cfg.channel_busy() is False, "a fresh detector must read CLEAR"

    # Drive the sensor and the FSM must follow it through the callback.
    rng = np.random.default_rng(0)
    det.update(rng.normal(0.0, 1.0, int(20.0 * det.fs)))
    det.update(rng.normal(0.0, 10.0 ** (12.0 / 20.0), int(2.0 * det.fs)))
    assert det.busy
    assert sess.cfg.channel_busy() is True
    assert sess.start().frames == [], "keyed the opening CONNECT into an occupied channel"
    assert sess.lbt_deferrals == 1


def test_the_band_watched_covers_our_own_emission(st):
    """Not a fixed audio passband: it must cover what we would actually key.

    Written as a coverage assertion because the first version of this binding did NOT cover it
    — a hardcoded 300 Hz low edge against an emission that starts at 150, so a neighbour sitting
    in the bottom of our own signal was outside the window. The low edge is deliberately clamped
    at 200 Hz (mains hum, not RRC skirt), so the assertion is against the -26 dB width the
    compliance work owns, not the nominal edges.
    """
    from modem.passband import PassbandModem

    link, sess = st.build(_args(st, lbt=True))
    det = sess.busy_detector
    lo, hi = det.band_hz
    assert det.fs == pytest.approx(float(link.link(link.anchor).fs))
    assert hi <= 0.5 * det.fs, "the watched band runs past Nyquist"

    pb = PassbandModem()
    pb_lo, pb_hi = pb.occupied_band_hz()
    assert lo <= 200.0 + 1e-9, f"low edge {lo} Hz leaves the bottom of our emission unwatched"
    assert hi >= pb_hi - 1e-9, f"high edge {hi} Hz leaves the top of our emission unwatched"
    # And it must straddle the carrier with at least the declared -26 dB occupied width.
    assert lo < pb.carrier_hz < hi
    assert (hi - lo) >= 2648.0 - 200.0, (
        f"the watched band is {hi - lo:.0f} Hz against a 2648 Hz -26 dB emission")


@pytest.mark.parametrize("rec", [
    None,
    np.zeros(0),
    lambda: None,
    lambda: (_ for _ in ()).throw(RuntimeError("capture already closed")),
])
def test_the_feed_never_raises_into_the_receive_loop(st, rec):
    """A sensor fault must not break receive. Fail-open, one layer out from the FSM's own."""
    from modem.channel_busy import ChannelBusyDetector

    det = ChannelBusyDetector(fs=8000.0, band_hz=(300.0, 2900.0))
    st._feed_busy_detector(det, rec, 8000.0)          # must not raise
    assert det.busy is False


def test_the_feed_accepts_both_receive_paths_shapes(st):
    """`rec` is an ndarray on the blocking path and a callable on the streaming one."""
    from modem.channel_busy import ChannelBusyDetector

    rng = np.random.default_rng(1)
    audio = rng.normal(0.0, 1.0, 8000)
    for form in (audio, lambda: audio):
        det = ChannelBusyDetector(fs=8000.0, band_hz=(300.0, 2900.0))
        st._feed_busy_detector(det, form, 8000.0)
        assert det.reading is not None, "the window was not billed to the sensor"


def test_a_capture_rate_change_rebinds_rather_than_comparing_two_statistics(st):
    """The floor and every threshold are per-band power figures; carrying them across a sample
    rate change would compare two different things."""
    from modem.channel_busy import ChannelBusyDetector

    det = ChannelBusyDetector(fs=8000.0, band_hz=(300.0, 2900.0))
    rng = np.random.default_rng(2)
    st._feed_busy_detector(det, rng.normal(0.0, 1.0, 16000), 8000.0)
    assert det.floor_db is not None
    st._feed_busy_detector(det, rng.normal(0.0, 1.0, 16000), 48000.0)
    assert det.fs == pytest.approx(48000.0)
