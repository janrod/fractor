"""The link half of the detected ACK: keying a code, hearing it, and never mistaking a frame for one."""
import numpy as np
import pytest

from channel_sim.awgn import add_snr4k_noise, tx_power
from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.turn import DetectedAckRx

FS = 48000.0


def _armed_link():
    link = AdaptiveLink()
    link.detected_ack_armed_fn = lambda: True
    return link


def _window(tx, snr, rng, off_s=0.5, tail_s=1.5):
    x = np.zeros(int((off_s + tail_s) * FS) + tx.size)
    off = int(off_s * FS)
    x[off: off + tx.size] = tx
    y, _ = add_snr4k_noise(x, tx_power(tx), snr, FS, rng=rng)
    return y


def test_a_keyed_code_is_heard_as_that_code():
    tx_link, rx_link = _armed_link(), _armed_link()
    f = Frame(type=FrameType.KEEPALIVE, rate_idx=3, session_id=9, ack_seq=4, end_of_turn=True)
    f.detected_ack = 4
    audio, rung = tx_link.transmit([f])
    assert rung == tx_link.anchor and tx_link.detected_ack_txs == 1
    heard, meas, _ = rx_link.receive(_window(audio, 10.0, np.random.default_rng(1)), 1, fs=FS)
    assert heard == [DetectedAckRx(4)]
    assert np.isnan(meas)


@pytest.mark.parametrize("seed", range(6))
def test_a_strong_full_keepalive_is_decoded_not_detected(seed):
    # Rung 3 is +-1 chips at our own chip rate and still clears the bare detector ~10% of the time
    # at +20 dB, so the link must DECODE first: a real acknowledgement always wins.
    rng = np.random.default_rng(seed)
    link = _armed_link()
    f = Frame(type=FrameType.KEEPALIVE, rate_idx=3, session_id=9,
              ack_seq=int(rng.integers(0, 255)), end_of_turn=True)
    tx, _ = AdaptiveLink().transmit([f])
    heard, _, _ = link.receive(_window(tx, 20.0, rng), 1, fs=FS)
    assert heard and isinstance(heard[0], Frame) and heard[0].ack_seq == f.ack_seq


def test_unarmed_link_never_runs_the_detector():
    tx_link, rx_link = _armed_link(), AdaptiveLink()
    f = Frame(type=FrameType.KEEPALIVE, rate_idx=3, session_id=9, ack_seq=4, end_of_turn=True)
    f.detected_ack = 1
    audio, _ = tx_link.transmit([f])
    heard, _, _ = rx_link.receive(_window(audio, 10.0, np.random.default_rng(2)), 1, fs=FS)
    assert not any(isinstance(h, DetectedAckRx) for h in heard)
    assert rx_link.detected_ack_rxs == 0


def test_the_marker_survives_receive_loops_that_print_frame_types():
    # The live station's `after_decode` prints and logs `f.type.name` for every heard item and
    # crashed on the first detected ACK on the bench (2026-09-29). The marker must read as a type.
    from arq.frame import FrameType
    m = DetectedAckRx(3)
    assert m.type.name == "DETECTED_ACK"
    assert m.type is not FrameType.DATA and m.type is not FrameType.KEEPALIVE
    assert ", ".join(f.type.name for f in [m]) == "DETECTED_ACK"


def test_a_late_reply_is_still_heard():
    # Bench run 7: two ACKs from the FTX-1F (12 taps, CAT keying) started 1.53 s into the window
    # and a 1.5 s search missed both, each costing an 8-frame resend.
    tx_link, rx_link = _armed_link(), _armed_link()
    f = Frame(type=FrameType.KEEPALIVE, rate_idx=3, session_id=9, ack_seq=4, end_of_turn=True)
    f.detected_ack = 2
    audio, _ = tx_link.transmit([f])
    heard, _, _ = rx_link.receive(_window(audio, 15.0, np.random.default_rng(3), off_s=1.6), 1,
                                  fs=FS)
    assert heard == [DetectedAckRx(2)]


def _shift(x, hz):
    """A real signal moved by ``hz`` through its analytic signal (no image)."""
    from scipy.signal import hilbert
    return np.real(hilbert(x) * np.exp(2j * np.pi * hz * np.arange(x.size) / FS))


@pytest.mark.parametrize("cfo", [-24.0, 24.0, 35.0])
def test_a_code_with_the_peers_carrier_offset_is_heard(cfo):
    """The detector correlates 32 ms segments, so past ~20 Hz of carrier offset it hears nothing (`sim`: 256 chips
    20/20 at 18 Hz, 0/20 at 24 Hz). On 6 m the rigs sit 23-24 Hz apart and 0 of 8 detected ACKs were heard, each
    miss a re-sent burst and ~33 s (`RF-bench` 2026-11-21, s211/s212/s217). The link knows the peer's offset from
    its last coherent decode (`last_cfo_hz`, the same 1500 Hz carrier), so it takes it out before detecting."""
    tx_link, rx_link = _armed_link(), _armed_link()
    f = Frame(type=FrameType.KEEPALIVE, rate_idx=3, session_id=9, ack_seq=4, end_of_turn=True)
    f.detected_ack = 5
    audio, _ = tx_link.transmit([f])
    win = _shift(_window(audio, 18.0, np.random.default_rng(7)), cfo)
    rx_link.last_cfo_hz = cfo
    heard, _, _ = rx_link.receive(win, 1, fs=FS)
    assert heard == [DetectedAckRx(5)]


def test_an_unknown_offset_detects_as_before():
    """No measured offset (no coherent decode yet): the window is searched as it arrives."""
    tx_link, rx_link = _armed_link(), _armed_link()
    f = Frame(type=FrameType.KEEPALIVE, rate_idx=3, session_id=9, ack_seq=4, end_of_turn=True)
    f.detected_ack = 2
    audio, _ = tx_link.transmit([f])
    assert rx_link.last_cfo_hz is None
    heard, _, _ = rx_link.receive(_window(audio, 18.0, np.random.default_rng(8)), 1, fs=FS)
    assert heard == [DetectedAckRx(2)]


def test_a_growing_window_searched_incrementally_hears_what_a_fresh_search_hears():
    """Defect fixed 2026-11-25 (`RF-bench` s298, `modem.detected_ack.DetectedAck.detect`'s ``resume``): the
    speculative detected-ACK searches of one window reuse the lags earlier calls searched. On a window's growing
    prefixes a link that searched every earlier prefix answers as a fresh link does, and the state never carries into
    the next window (a new window's own code is heard, not the last one's)."""
    tx_link = _armed_link()
    rng = np.random.default_rng(5)
    windows = []
    for code in (4, 1):
        f = Frame(type=FrameType.KEEPALIVE, rate_idx=3, session_id=9, ack_seq=2, end_of_turn=True)
        f.detected_ack = code
        audio, _ = tx_link.transmit([f])
        windows.append((code, _window(audio, 6.0, rng, off_s=1.2, tail_s=1.0)))
    inc = _armed_link()
    for code, y in windows:
        for hi in np.linspace(0.8, y.size / FS, 7):
            x = y[: int(hi * FS)]
            got = inc.receive(x, 1, fs=FS, dack_only=True)[0]
            ref = _armed_link().receive(x, 1, fs=FS, dack_only=True)[0]
            assert got == ref, (code, hi, got, ref)
        assert got == [DetectedAckRx(code)]


def _robust_link():
    link = AdaptiveLink(rungs=[5, 6], robust_control=True)
    link._robust_engaged = True
    link.detected_ack_armed_fn = lambda: True
    return link


@pytest.mark.parametrize("cfo", [-30.0, 30.0])
def test_an_end_hearing_only_robust_control_takes_the_offset_out(cfo):
    """BACKLOG 2ac (defect fixed 2026-12-03): only DATA decodes recorded `last_cfo_hz`, so an end that hears only robust
    control -- every initiator at depth -- never measured the offset, and the peer's detected ACK was searched at the
    raw rig offset (`RF-bench` s366: 26 windows, none measured, 12.5 Hz apart). Here the end decodes one robust
    KEEPALIVE at ``cfo``, then must hear the peer's code at the same offset, which past ~20 Hz it cannot unrotated."""
    peer = AdaptiveLink(rungs=[5, 6], robust_control=True)
    peer._robust_engaged = True
    ka, rung = peer.transmit([Frame(type=FrameType.KEEPALIVE, session_id=9, ack_seq=3, end_of_turn=True)])
    fs = peer.link(rung).fs
    pad = np.zeros(int(0.5 * fs))
    x = np.r_[pad, ka, pad]
    rx = _robust_link()
    y = np.real(__import__("scipy.signal", fromlist=["hilbert"]).hilbert(x)
                * np.exp(2j * np.pi * cfo * np.arange(x.size) / fs))
    y = y + np.random.default_rng(11).standard_normal(x.size) * 0.01
    heard, _, _ = rx.receive(y, 1, expect_control=True)
    assert heard and heard[0].type is FrameType.KEEPALIVE
    assert rx.last_cfo_hz == pytest.approx(cfo, abs=1.0)
    tx_link = _armed_link()
    f = Frame(type=FrameType.KEEPALIVE, rate_idx=3, session_id=9, ack_seq=4, end_of_turn=True)
    f.detected_ack = 5
    audio, _ = tx_link.transmit([f])
    heard, _, _ = rx.receive(_shift(_window(audio, 18.0, np.random.default_rng(12)), cfo), 1, fs=FS, dack_only=True)
    assert heard == [DetectedAckRx(5)]


def test_a_decode_without_an_estimate_keeps_the_last_offset():
    """The offset is the rigs' dial difference: a decode whose receiver gives no estimate leaves the last one."""
    from types import SimpleNamespace
    link = AdaptiveLink()
    link._note_cfo(SimpleNamespace(cfo_hz=12.5))
    link._note_cfo(SimpleNamespace(cfo_hz=None))
    link._note_cfo(SimpleNamespace(cfo_hz=float("nan")))
    link._note_cfo(SimpleNamespace())
    assert link.last_cfo_hz == 12.5
    link._note_cfo(SimpleNamespace(cfo_hz=-3.0))
    assert link.last_cfo_hz == -3.0
