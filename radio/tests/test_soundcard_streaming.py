"""SoundCardStreamingCapture with the sounddevice layer mocked (PRD §3.2 sound-card backend).

Numerical checks: the stitched reads equal a single full-record ``resample_rational`` to 1e-12,
elapsed is the sample clock, the cursor resets at start(), an overflowed ring read is counted. The fake stream is
PortAudio's blocking path (BACKLOG 2t): audio queues in its ring until read, and the tests drive the capture's
reads and writes themselves (the I/O thread off) except where the thread itself is the point.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from radio.hardware import resample_rational
from radio.streaming import (
    CaptureStalled,
    SoundCardStreamingCapture,
    StreamingCapture,
    duplex_output_for,
    resolve_input_device,
)

# The live bench's CoreAudio table (2026-09-13): IC-7300 split codec, one duplex Digirig-style card.
BENCH = [
    {"name": "BobPhone16 Microphone", "max_input_channels": 1, "max_output_channels": 0},
    {"name": "USB Audio CODEC", "max_input_channels": 0, "max_output_channels": 2},
    {"name": "USB Audio CODEC", "max_input_channels": 2, "max_output_channels": 0},
    {"name": "USB Audio Device", "max_input_channels": 2, "max_output_channels": 2},
]


class _Flags:
    def __init__(self, **kw) -> None:
        for k in ("input_underflow", "input_overflow", "output_underflow",
                  "output_overflow", "priming_output"):
            setattr(self, k, kw.get(k, False))

    def __bool__(self) -> bool:
        return any(vars(self).values())


class _FakeStream:
    """A capture-only stream is PortAudio's blocking path: input queues until read (``read`` reports an overflow
    once, if one was marked). A duplex stream keeps the callback form (owner 2026-12-12, after C4): the test
    drives its 5-argument callback, and ``time`` is the stream clock (sounddevice ``Stream.time``)."""

    def __init__(self, out_ring=512, **kw) -> None:
        self.kw = kw
        self.callback = kw.get("callback")
        assert (self.callback is not None) == ("channels" in kw and isinstance(kw["channels"], tuple)), \
            "only a duplex stream calls back; a capture-only stream is blocking"
        self.time = 0.0
        self.started = self.closed = False
        self.latency = (0.0, 0.0)
        self._in: list[np.ndarray] = []
        self.overflow_next = False
        self.out_ring = out_ring
        self._out: list[np.ndarray] = []
        self.underflow_next = False

    def feed(self, x, overflow=False):
        self._in.append(np.asarray(x, dtype=np.float32).ravel())
        self.overflow_next |= bool(overflow)

    @property
    def read_available(self):
        return int(sum(a.size for a in self._in))

    def read(self, k):
        x = np.concatenate(self._in) if self._in else np.zeros(0, dtype=np.float32)
        out, rest = x[:k], x[k:]
        self._in = [rest] if rest.size else []
        ovf, self.overflow_next = self.overflow_next, False
        return out.reshape(-1, 1), ovf

    @property
    def write_available(self):
        return self.out_ring - int(sum(a.size for a in self._out))

    def write(self, x):
        x = np.asarray(x, dtype=np.float32).ravel()
        assert x.size <= self.write_available, "a blocking write past the ring would block"
        self._out.append(x)
        u, self.underflow_next = self.underflow_next, False
        return u

    def consume(self, n):
        """The card takes ``n`` output samples from the ring (silence if it runs dry)."""
        x = np.concatenate(self._out) if self._out else np.zeros(0, dtype=np.float32)
        out, rest = x[:n], x[n:]
        self._out = [rest] if rest.size else []
        return np.concatenate([out, np.zeros(n - out.size, dtype=np.float32)])

    def start(self):
        self.started = True

    def stop(self):
        self.started = False

    def close(self):
        self.closed = True


class _FakeSd:
    def __init__(self, devices=BENCH) -> None:
        self.devices = devices
        self.streams: list[_FakeStream] = []

    def query_devices(self):
        return self.devices

    def InputStream(self, **kw):  # noqa: N802 - mirrors sounddevice
        s = _FakeStream(**kw)
        self.streams.append(s)
        return s

    Stream = InputStream                     # full duplex: the same fake, 5-argument callback


def _push(cap, sd, x, overflow=False):
    """The card delivers one stretch of audio (mono, float32) into the live stream's ring."""
    sd.streams[-1].feed(x, overflow=overflow)


def _make(fs, device_fs, device=None):
    sd = _FakeSd()
    return SoundCardStreamingCapture(device, fs=fs, device_fs=device_fs, sd_module=sd,
                                     prealloc_s=0.01, _io_thread=False), sd


def test_satisfies_protocol_and_holds_one_persistent_stream():
    cap, sd = _make(8000.0, 48000.0, "USB Audio CODEC")
    assert isinstance(cap, StreamingCapture)
    assert len(sd.streams) == 1 and sd.streams[0].started
    kw = sd.streams[0].kw
    assert kw["samplerate"] == 48000 and kw["device"] == 2 and kw["dtype"] == "float32"
    for _ in range(3):                     # start/stop cycles never reopen the stream
        cap.start()
        _push(cap, sd, np.ones(480))
        cap.stop()
    assert len(sd.streams) == 1
    cap.close()
    assert sd.streams[0].closed


def test_identity_rate_cursor_elapsed_and_stop_are_sample_exact():
    cap, sd = _make(8000.0, 8000.0)
    rng = np.random.default_rng(0)
    _push(cap, sd, np.full(300, 9.0))      # before start(): discarded
    with pytest.raises(RuntimeError):
        cap.read_new()
    cap.start()
    assert cap.elapsed_s() == 0.0 and cap.read_new().size == 0
    blocks = [rng.standard_normal(n).astype(np.float32) for n in (256, 511, 1024)]
    _push(cap, sd, blocks[0])
    _push(cap, sd, blocks[1])
    assert cap.elapsed_s() == pytest.approx(767 / 8000.0, abs=0)
    r1 = cap.read_new()
    np.testing.assert_array_equal(r1, np.concatenate(blocks[:2]))
    assert cap.read_new().size == 0        # nothing new: empty, not a repeat
    _push(cap, sd, blocks[2])              # undrained at stop
    full = cap.stop()
    np.testing.assert_array_equal(full, np.concatenate(blocks))
    assert cap.elapsed_s() * 8000.0 == full.size


@pytest.mark.parametrize("device_fs,fs", [(48000.0, 8000.0), (48000.0, 4000.0),
                                          (44100.0, 8000.0), (8000.0, 48000.0)])
def test_resampled_reads_stitch_to_one_full_record_resample(device_fs, fs):
    """Reads at random boundaries must equal ONE resample of the whole device record."""
    cap, sd = _make(fs, device_fs)
    rng = np.random.default_rng(1)
    t = np.arange(int(device_fs * 1.3)) / device_fs
    x = (0.5 * np.sin(2 * np.pi * 1000.0 * t) + 0.05 * rng.standard_normal(t.size)).astype(np.float32)
    cap.start()
    reads, i = [], 0
    while i < x.size:
        n = int(rng.integers(64, 2048))
        _push(cap, sd, x[i:i + n])
        i += n
        if rng.random() < 0.6:
            reads.append(cap.read_new())
            got = sum(r.size for r in reads)
            assert got <= cap.elapsed_s() * fs + 1e-9        # causality: never ahead of the clock
    reads.append(cap.read_new())                             # drain everything settled so far
    before_stop = np.concatenate(reads)
    full = cap.stop()
    ref = resample_rational(x.astype(float), device_fs, fs)
    assert full.size == ref.size
    np.testing.assert_allclose(full, ref, rtol=0, atol=1e-12)
    np.testing.assert_array_equal(full[:before_stop.size], before_stop)
    # After a fresh read the drain lags the sample clock by one filter half-length plus the
    # input-sample granularity: (half_len + up) / down output samples.
    lag_out = (10 * max(cap._up, cap._down) + cap._up) / cap._down
    assert 0 <= cap.elapsed_s() * fs - before_stop.size <= lag_out + 1


def test_resampled_tone_keeps_amplitude_and_phase():
    """Closed form: a 1 kHz tone at 48k resampled to 8k is sin(2π·1000·n/8000) in the interior."""
    cap, sd = _make(8000.0, 48000.0)
    t = np.arange(48000) / 48000.0
    cap.start()
    x = np.sin(2 * np.pi * 1000.0 * t).astype(np.float32)
    for k in range(0, x.size, 512):
        _push(cap, sd, x[k:k + 512])
        cap.read_new()
    y = cap.stop()
    n = np.arange(y.size)
    interior = slice(200, y.size - 200)
    err = y[interior] - np.sin(2 * np.pi * 1000.0 * n[interior] / 8000.0)
    assert np.sqrt(np.mean(err ** 2)) < 1e-3


def test_start_resets_cursor_record_and_clock():
    cap, sd = _make(8000.0, 8000.0)
    cap.start()
    _push(cap, sd, np.ones(800))
    cap.read_new()
    cap.stop()
    _push(cap, sd, np.full(100, 5.0))      # between captures: discarded
    cap.start()
    assert cap.elapsed_s() == 0.0
    _push(cap, sd, np.full(400, 2.0))
    r = cap.read_new()
    np.testing.assert_array_equal(r, np.full(400, 2.0))
    np.testing.assert_array_equal(cap.stop(), np.full(400, 2.0))


def test_an_overflowed_ring_read_is_counted_flagged_and_reset_at_start():
    """A stall longer than the ring loses audio; the read after it carries PortAudio's overflow flag, counted per
    window (the station logs it as ``cap_overflows``), never silent."""
    cap, sd = _make(8000.0, 8000.0)
    cap.start()
    _push(cap, sd, np.zeros(64))
    cap.read_new()
    assert cap.overflow_summary() == (0, False) and cap.xruns == 0
    _push(cap, sd, np.zeros(64), overflow=True)
    cap.read_new()
    _push(cap, sd, np.zeros(64))
    cap.read_new()
    assert cap.overflow_summary() == (1, True) and cap.xruns == 1
    assert cap.status_dict() == {"input_overflow": True}
    cap.stop()
    cap.start()
    assert cap.overflow_summary() == (0, False) and cap.status_dict() == {}


def test_the_io_thread_loses_nothing_while_the_main_thread_holds_the_interpreter():
    """C2 (`prd_capture_ring_2026-12-12.md` §5): the card keeps delivering while the main thread holds the interpreter
    in one C call for ~0.1-0.3 s at a time; every sample arrives, in order, whichever thread read it."""
    sd = _FakeSd()
    cap = SoundCardStreamingCapture(None, fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01)
    x = np.arange(48000 * 2, dtype=np.float32) / 1e5
    cap.start()
    done = threading.Event()

    def card():
        for i in range(0, x.size, 480):
            _push(cap, sd, x[i:i + 480])
            time.sleep(0.002)
        done.set()

    th = threading.Thread(target=card, daemon=True)
    th.start()
    while not done.is_set():
        sum(range(3_000_000))                    # one C call holding the interpreter lock
        cap.read_new()
    th.join(2.0)
    rec = cap.stop()
    cap.close()
    np.testing.assert_array_equal(rec, x.astype(float))
    assert cap.overflows == 0


@pytest.mark.parametrize("spec,want", [
    (None, None), (2, 2), ("2", 2), ([2, 1], 2), ((2, 1), 2), ("2,1", 2),
    ("USB Audio CODEC", 2), ("usb audio codec", 2), ("BobPhone", 0),
])
def test_device_spec_resolves_to_the_input_side(spec, want):
    assert resolve_input_device(spec, _FakeSd()) == want


@pytest.mark.parametrize("spec", ["Nonexistent", "USB Audio"])
def test_device_name_missing_or_ambiguous_fails_closed(spec):
    with pytest.raises(ValueError):
        resolve_input_device(spec, _FakeSd())


def test_device_name_matching_only_an_output_fails():
    devs = [{"name": "Speakers", "max_input_channels": 0, "max_output_channels": 2}]
    with pytest.raises(ValueError):
        resolve_input_device("Speakers", _FakeSd(devs))


def test_advance_paces_polls_to_the_sample_clock_and_bounds_a_stall():
    """The receiver's pacing contract on a real card: wait for the ring, never hang on it.

    ``StreamingReceiver`` calls ``advance(poll_s)`` after every poll and contains no sleep of its
    own. Three regimes, on an injected clock: (1) audio arriving — returns once the SAMPLE clock
    reaches the mark (0.100 s, 5 ms blocks); (2) processing overran — no sleep, no debt; (3) the
    card stops delivering — returns at the wall bound instead of blocking the station.
    """
    cap, sd = _make(48000.0, 48000.0)
    cap.start()
    t = {"now": 0.0}
    sleeps: list[float] = []

    def arriving(s):
        sleeps.append(s)
        t["now"] += s
        _push(cap, sd, np.zeros(240))            # 5 ms of audio per wait

    cap.advance(0.1, _sleep=arriving, _clock=lambda: t["now"])
    assert cap.elapsed_s() == pytest.approx(0.1, abs=1e-9)

    _push(cap, sd, np.zeros(48000))              # a 1 s decode: the clock ran ahead
    n = len(sleeps)
    cap.advance(0.1, _sleep=arriving, _clock=lambda: t["now"])
    assert len(sleeps) == n, "an overrun poll must not sleep"

    def stalled(s):
        t["now"] += s                            # wall time passes, no audio arrives

    t0, e0 = t["now"], cap.elapsed_s()
    cap.advance(0.1, _sleep=stalled, _clock=lambda: t["now"], stall_s=0.3)
    assert t["now"] - t0 == pytest.approx(0.3, abs=0.01)
    assert cap.elapsed_s() == e0


# ---- full duplex: one stream owns both directions of a combined codec ------------------------- #
def _make_duplex(fs=8000.0, device_fs=8000.0):
    sd = _FakeSd()
    cap = SoundCardStreamingCapture("USB Audio Device", fs=fs, device_fs=device_fs, sd_module=sd,
                                    prealloc_s=0.01, duplex_out_device=3)
    return cap, sd


def _dpush(sd, x, dac=None, status=None, adc=None):
    """Deliver one duplex block; return what the callback wrote to the output."""
    blk = np.asarray(x, dtype=np.float32).reshape(-1, 1)
    out = np.full((blk.shape[0], 1), np.nan, dtype=np.float32)
    ti = SimpleNamespace(outputBufferDacTime=dac, **({} if adc is None else {"inputBufferAdcTime": adc}))
    sd.streams[-1].callback(blk, out, blk.shape[0], ti, status or _Flags())
    return out[:, 0]


def _play_in_thread(cap, x, timeout_s=2.0):
    box: dict = {}

    def run():
        try:
            cap.play(x, timeout_s=timeout_s)
        except Exception as exc:  # noqa: BLE001 - surfaced by the asserting test
            box["exc"] = exc

    th = threading.Thread(target=run, daemon=True)
    th.start()
    t_end = time.monotonic() + 2.0
    while cap._play_buf is None and "exc" not in box and time.monotonic() < t_end:
        time.sleep(0.001)
    return th, box


@pytest.mark.parametrize("spec, want", [
    ("USB Audio Device", 3), ([3, 3], 3), ("3,3", 3),          # one combined codec -> duplex
    ("USB Audio CODEC", None), ([2, 1], None), (None, None),   # split codec / default -> separate
])
def test_duplex_only_when_capture_and_playback_share_one_device(spec, want):
    assert duplex_output_for(spec, _FakeSd()) == want


def test_duplex_opens_one_stream_owning_both_directions():
    cap, sd = _make_duplex()
    assert len(sd.streams) == 1 and sd.streams[0].started
    kw = sd.streams[0].kw
    assert kw["device"] == (3, 3) and kw["channels"] == (1, 1) and kw["samplerate"] == 8000
    cap.start()
    idle = _dpush(sd, np.ones(256))
    assert np.array_equal(idle, np.zeros(256, dtype=np.float32))      # silence while not sending
    assert np.array_equal(cap.stop(), np.ones(256))
    cap.close()
    assert sd.streams[0].closed and cap.closed


def test_duplex_play_emits_the_burst_sample_exact_while_capture_keeps_flowing():
    cap, sd = _make_duplex()
    rng = np.random.default_rng(3)
    burst = rng.standard_normal(1000).astype(np.float32)
    mic = rng.standard_normal(256 * 6).astype(np.float32)
    cap.start()
    th, box = _play_in_thread(cap, burst)
    outs = [_dpush(sd, mic[k * 256:(k + 1) * 256], dac=10.0 + k * 256 / 8000) for k in range(6)]
    sd.streams[0].time = 1e9                                          # DAC has emitted it all
    th.join(2.0)
    assert not th.is_alive() and "exc" not in box
    out = np.concatenate(outs)
    assert np.array_equal(out[:1000], burst)
    assert np.array_equal(out[1000:], np.zeros(536, dtype=np.float32))
    assert np.array_equal(cap.stop(), mic.astype(float))


def test_duplex_play_holds_until_the_dac_has_emitted_the_tail():
    cap, sd = _make_duplex()
    th, box = _play_in_thread(cap, np.ones(300, dtype=np.float32))
    _dpush(sd, np.zeros(256), dac=5.0)
    _dpush(sd, np.zeros(256), dac=5.032)                              # last 44 samples here
    assert cap._play_end_dac == pytest.approx(5.032 + 44 / 8000)
    sd.streams[0].time = 5.03
    th.join(0.1)
    assert th.is_alive()                                              # handed over, not yet out
    sd.streams[0].time = 5.1
    th.join(2.0)
    assert not th.is_alive() and "exc" not in box


def test_duplex_play_fails_loud_and_clears_the_queue_when_the_card_stops():
    cap, sd = _make_duplex()
    with pytest.raises(RuntimeError, match="did not drain"):
        cap.play(np.ones(500, dtype=np.float32), timeout_s=0.05)
    assert cap._play_buf is None
    assert np.array_equal(_dpush(sd, np.zeros(64)), np.zeros(64, dtype=np.float32))  # no stale TX


def test_close_releases_a_blocked_player():
    cap, sd = _make_duplex()
    th, box = _play_in_thread(cap, np.ones(500, dtype=np.float32), timeout_s=30.0)
    cap.close()
    th.join(2.0)
    assert not th.is_alive() and isinstance(box.get("exc"), RuntimeError)


def test_play_is_refused_on_a_capture_only_stream():
    cap, _ = _make(8000.0, 48000.0, "USB Audio CODEC")
    with pytest.raises(RuntimeError, match="capture-only"):
        cap.play(np.ones(10), timeout_s=1.0)


def test_duplex_output_xruns_during_play_are_reported():
    cap, sd = _make_duplex()
    th, _ = _play_in_thread(cap, np.ones(200, dtype=np.float32))
    _dpush(sd, np.zeros(256), dac=1.0, status=_Flags(output_underflow=True))
    sd.streams[0].time = 1e9
    th.join(2.0)
    assert not th.is_alive()
    assert cap.out_xruns == 1 and cap.play_status() == {"output_underflow": True}


def test_sound_device_audio_transmits_through_its_duplex_capture():
    from radio.hardware import SoundDeviceAudio

    calls = []

    class _Cap:
        closed = False

        def play(self, audio, *, timeout_s):
            calls.append((np.asarray(audio), timeout_s))

        def play_status(self):
            return {}

    dev = SoundDeviceAudio(device="USB Audio Device", device_fs=48000.0)
    dev._duplex = _Cap()
    dev.play(np.zeros(800), 8000.0)                                    # 0.1 s at 8 k -> 4800 at 48 k
    (audio, timeout_s), = calls
    assert audio.size == 4800 and timeout_s == pytest.approx(0.1 + 5.0)


def _stalled_clock(cap):
    t = {"now": 0.0}

    def stalled(s):
        t["now"] += s                            # wall time passes, no audio arrives

    def adv():
        cap.advance(0.1, _sleep=stalled, _clock=lambda: t["now"], stall_s=0.5)
    return adv


def test_advance_reopens_after_dead_s_and_fails_loud_only_if_the_reopened_stream_is_dead_too():
    """A dead card is detected in ~dead_s of wall time, not after the poll budget; the first stall
    reopens the stream (RF-bench 2026-12-03 s365: a transient CoreAudio stall ended a session),
    and a reopened stream that also delivers nothing for dead_s ends the capture."""
    cap, sd = _make(48000.0, 48000.0)
    cap.start()
    adv = _stalled_clock(cap)
    for _ in range(3):                           # 1.5 s dead: inside the 2 s bound
        adv()
    _push(cap, sd, np.zeros(480))                # one block arrives between polls
    for _ in range(5):                           # the block resets it, then 2.0 s dead: the reopen
        adv()
    assert len(sd.streams) == 2 and sd.streams[0].closed and sd.streams[1].started
    assert cap.stall_reopens == 1
    for _ in range(3):                           # the reopened stream is dead as well
        adv()
    with pytest.raises(CaptureStalled, match="none after reopening its stream"):
        adv()


def test_a_reopen_zero_fills_the_dead_time_so_the_clock_stays_on_the_wall():
    """The dead seconds enter the window and the history ring as zeros: a reply window still ends on
    time, a later lookback still points where it should, and the new stream's audio follows on."""
    cap, sd = _make(48000.0, 48000.0)
    cap.start()
    _push(cap, sd, np.ones(4800))                # 0.1 s of audio, then the card stops
    adv = _stalled_clock(cap)
    for _ in range(5):                           # the first poll is met by that audio, then 2.0 s dead
        adv()
    assert cap.stall_reopens == 1
    assert cap.elapsed_s() == pytest.approx(0.1 + 2.0, abs=0.05)   # the measured dead wall time
    filled = cap.elapsed_s() - 0.1
    _push(cap, sd, np.full(4800, 0.5))           # the reopened stream delivers
    rec = cap.stop()
    assert rec.size == round(48000 * (filled + 0.2))
    assert np.all(rec[:4800] == 1.0) and not np.any(rec[4800:-4800]) and np.all(rec[-4800:] == 0.5)
    cap.start(lookback_s=filled + 0.2)           # the ring holds the same timeline
    seed = cap.stop()
    assert np.array_equal(seed, rec)


def test_audio_after_a_reopen_rearms_it_for_the_next_stall_and_start_resets_the_count():
    cap, sd = _make(48000.0, 48000.0)
    cap.start()
    adv = _stalled_clock(cap)
    for _ in range(4):
        adv()                                    # stall 1: reopen
    _push(cap, sd, np.zeros(480))                # the reopened stream delivers
    adv()
    for _ in range(4):
        adv()                                    # stall 2, after audio: a second reopen, not a raise
    assert len(sd.streams) == 3 and cap.stall_reopens == 2
    cap.start()
    assert cap.stall_reopens == 0


def test_duplex_adc_gap_summary_counts_lost_blocks_and_ignores_a_new_time_base():
    """BACKLOG 2t: s334's lost rung-14 frames had 0 capture xruns; on the duplex station's callback stream a block the
    card never delivered shows as a jump in the blocks' ADC timestamps. The window's summary counts jumps of 5 ms to
    1 s; a reopened stream's new time base is not a lost block. The blocking capture-only ring has no timestamps."""
    cap, sd = _make_duplex(8000.0, 48000.0)
    cap.start()
    adc, blk = 100.0, 1024
    for k in range(8):
        if k == 3:
            adc += blk / 48000.0                 # one 1024-sample block (21.3 ms) never delivered
        if k == 6:
            adc += 37.0                          # a reopened stream: a new time base
        _dpush(sd, np.zeros(blk), adc=adc)
        adc += blk / 48000.0
    g = cap.adc_gaps()
    assert g.size == 7 and g[2] == pytest.approx(blk / 48000.0, abs=1e-9)
    assert cap.adc_gap_summary() == (1, pytest.approx(blk / 48000.0, abs=1e-9))
    cap.stop()
    cap.start()
    assert cap.adc_gap_summary() == (0, 0.0)
    solo, sd1 = _make(8000.0, 48000.0)
    solo.start()
    _push(solo, sd1, np.zeros(blk))
    _push(solo, sd1, np.zeros(blk))
    assert solo.adc_gaps().size == 0


def test_a_duplex_capture_reopens_as_one_full_duplex_stream():
    sd = _FakeSd()
    cap = SoundCardStreamingCapture("USB Audio Device", fs=8000.0, device_fs=8000.0, sd_module=sd,
                                    prealloc_s=0.01, duplex_out_device=3)
    cap.start()
    adv = _stalled_clock(cap)
    for _ in range(4):
        adv()
    assert len(sd.streams) == 2
    assert sd.streams[1].kw["device"] == sd.streams[0].kw["device"]
    assert sd.streams[1].callback == cap._duplex_callback


def test_duplex_play_records_when_its_audio_was_fed_and_left_the_dac():
    """Turnaround instrument: first-feed delay and DAC wait are measured, not assumed."""
    cap, sd = _make_duplex()
    th, box = _play_in_thread(cap, np.ones(300, dtype=np.float32))
    _dpush(sd, np.zeros(256), dac=5.0)
    _dpush(sd, np.zeros(256), dac=5.032)
    sd.streams[0].time = 5.1
    th.join(2.0)
    assert not th.is_alive() and "exc" not in box
    lp = cap.last_play
    assert lp is not None
    assert lp["call_mono"] <= lp["first_feed_mono"] <= lp["drained_mono"] <= lp["dac_done_mono"]
    assert lp["first_feed_delay_s"] >= 0 and lp["dac_wait_s"] >= 0
    assert lp["audio_s"] == pytest.approx(300 / 8000)


class _RestartingSd(_FakeSd):
    """A coreaudiod restart (RF-bench 2026-12-04 s381): after :meth:`restart` an open on any index fails inside
    PortAudio (-9986) until PortAudio is re-initialised, and the codec is listed again, renumbered, only after
    ``listed_after`` re-initialisations (the probe: not listed on the first try, opened on the second)."""

    def __init__(self, listed_after=2, renumbered=None):
        super().__init__()
        self.stale = False
        self.inits = 0
        self.listed_after = listed_after
        self.renumbered = renumbered or [BENCH[0], BENCH[3], {"name": "Teams Audio", "max_input_channels": 2,
                                                             "max_output_channels": 2}, BENCH[1], BENCH[2]]
        self.absent = [BENCH[0], BENCH[3]]

    def restart(self):
        self.stale = True

    def _terminate(self):
        pass

    def _initialize(self):
        self.inits += 1
        self.stale = False
        self.devices = self.renumbered if self.inits >= self.listed_after else self.absent

    def InputStream(self, **kw):  # noqa: N802
        if self.stale:
            raise RuntimeError("Error opening InputStream: Internal PortAudio error [PaErrorCode -9986]")
        dev = kw["device"]
        idx = dev[0] if isinstance(dev, tuple) else dev
        if not (0 <= idx < len(self.devices)):
            raise RuntimeError(f"Error querying device {idx}")
        return super().InputStream(**kw)

    Stream = InputStream


def _wall(cap):
    """One fake wall clock for `advance` and `_recover_stall`'s retries."""
    t = {"now": 0.0}
    cap._clock_fn = lambda: t["now"]
    cap._sleep_fn = lambda s: t.__setitem__("now", t["now"] + s)

    def adv():
        cap.advance(0.1, _sleep=lambda s: t.__setitem__("now", t["now"] + s), _clock=lambda: t["now"], stall_s=0.5)
    return adv, t


def test_a_daemon_restart_reopens_the_card_by_name_after_reinitialising_portaudio():
    """2ab, RF-bench 2026-12-04 s381: the same-index reopen fails after a coreaudiod restart; the capture re-initialises
    PortAudio, finds the codec again by name at its new index, and zero-fills the whole dead time, retries included."""
    sd = _RestartingSd()
    cap = SoundCardStreamingCapture("USB Audio CODEC", fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01, _io_thread=False)
    assert sd.streams[0].kw["device"] == 2
    cap.start()
    _push(cap, sd, np.ones(4800))
    sd.restart()
    adv, t = _wall(cap)
    for _ in range(5):                           # 2.0 s dead: the reopen, then one failed re-init, then the card
        adv()
    assert cap.stall_reopens == 1 and cap.portaudio_reinits == 1 and sd.inits == 2
    assert sd.streams[-1].kw["device"] == 4 and sd.streams[-1].started and cap.device == 4
    assert cap.elapsed_s() == pytest.approx(0.1 + 2.0 + 0.5, abs=0.05)   # the retry's 0.5 s is dead time too
    _push(cap, sd, np.full(480, 0.5))
    rec = cap.stop()
    assert np.all(rec[:4800] == 1.0) and not np.any(rec[4800:-480]) and np.all(rec[-480:] == 0.5)


def test_a_card_that_never_returns_still_fails_loud_after_the_retry_bound():
    from radio.streaming import STALL_REINIT_RETRY_S
    sd = _RestartingSd(listed_after=10 ** 6)
    cap = SoundCardStreamingCapture("USB Audio CODEC", fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01, _io_thread=False)
    cap.start()
    sd.restart()
    adv, t = _wall(cap)
    with pytest.raises(CaptureStalled, match="not even with PortAudio re-initialised"):
        for _ in range(5):
            adv()
    assert t["now"] >= 2.0 + STALL_REINIT_RETRY_S


def test_a_duplex_codec_reopens_both_directions_at_the_new_index():
    sd = _RestartingSd(listed_after=1)
    cap = SoundCardStreamingCapture("USB Audio Device", fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01,
                                    duplex_out_device=3)
    cap.start()
    sd.restart()
    adv, _ = _wall(cap)
    for _ in range(5):
        adv()
    assert cap.portaudio_reinits == 1 and sd.streams[-1].kw["device"] == (1, 1)


# ---- 2ab's second mode: a stream that keeps calling back with only zeros (RF-bench 2026-12-04 s385) ---------------- #

class _ReinitSd(_FakeSd):
    """PortAudio that re-initialises cleanly: opens never fail, re-initialisations are counted (a coreaudiod restart
    that left the held stream calling back with zeros, s385, where a fresh process then recorded live audio)."""

    def __init__(self):
        super().__init__()
        self.inits = 0

    def _terminate(self):
        pass

    def _initialize(self):
        self.inits += 1


def _quantised(rng, n, dbfs):
    """Receiver noise as a 16-bit codec delivers it: Gaussian at ``dbfs`` rms, rounded to the LSB."""
    x = rng.normal(0.0, 10 ** (dbfs / 20), n)
    return np.round(x * 32768.0) / 32768.0


def _wall_min(cap):
    """As :func:`_wall`, but each fake sleep moves the clock at least 1 ms: the poll target accumulates 0.1 s steps
    with float error, so after an exact 4800-sample push the remaining wait can be ~1e-16 s, which a fake clock adding
    it unchanged would never cross (a real sleep always advances)."""
    t = {"now": 0.0}
    step = lambda s: t.__setitem__("now", t["now"] + max(float(s), 1e-3))   # noqa: E731
    cap._clock_fn = lambda: t["now"]
    cap._sleep_fn = step

    def adv():
        cap.advance(0.1, _sleep=step, _clock=lambda: t["now"], stall_s=0.5)
    return adv, t


def _feed_polls(cap, sd, adv, blocks):
    """One 0.1 s block (48 kHz) delivered into the live stream's ring before each poll."""
    for b in blocks:
        _push(cap, sd, b)
        adv()


def test_a_stream_that_calls_back_with_only_zeros_is_reinitialised_by_name():
    """s385: after the restart the capture kept calling back, ~97% exact zeros; no stall fired and the station stayed
    deaf. Here such content re-initialises PortAudio and reopens the codec by name within 4 s (two tumbling 2 s spans,
    the worst alignment); live audio then follows."""
    rng = np.random.default_rng(1)
    sd = _ReinitSd()
    cap = SoundCardStreamingCapture("USB Audio CODEC", fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01, _io_thread=False)
    cap.start()
    adv, _ = _wall_min(cap)
    _feed_polls(cap, sd, adv, [_quantised(rng, 4800, -50.0) for _ in range(10)])        # 1 s of band noise
    assert len(sd.streams) == 1
    polls = 0
    while len(sd.streams) == 1 and polls < 60:                                          # 97% exact zeros
        b = np.zeros(4800)
        b[rng.choice(4800, 144, replace=False)] = 1e-5
        _feed_polls(cap, sd, adv, [b])
        polls += 1
    assert polls <= 40                           # within two tumbling dead_s spans (4 s) of the stream going dead
    assert len(sd.streams) == 2 and sd.streams[0].closed and sd.streams[1].started
    assert cap.dead_content_reopens == 1 and cap.portaudio_reinits == 1 and sd.inits == 1
    assert sd.streams[1].kw["device"] == 2 and cap.stall_reopens == 0
    _feed_polls(cap, sd, adv, [_quantised(rng, 4800, -50.0) for _ in range(30)])        # live again: no raise
    assert len(sd.streams) == 2


def test_dead_content_again_after_the_reinit_fails_loud():
    sd = _ReinitSd()
    cap = SoundCardStreamingCapture("USB Audio CODEC", fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01, _io_thread=False)
    cap.start()
    adv, _ = _wall_min(cap)
    _feed_polls(cap, sd, adv, [np.zeros(4800)] * 20)
    assert cap.dead_content_reopens == 1
    with pytest.raises(CaptureStalled, match="again after PortAudio was re-initialised"):
        _feed_polls(cap, sd, adv, [np.zeros(4800)] * 20)


def test_s385s_intermittent_dead_stream_still_trips():
    """The s385 dump at 0.1 s: most blocks 0.94-1.0 exact zeros, a few far fewer (5th percentile 0.22); its 2 s spans
    never fell below 0.51. A span of 16 near-silent blocks and 4 nearly live ones (0.8 x 0.97 + 0.2 x 0.1 = 0.80) trips."""
    rng = np.random.default_rng(2)
    sd = _ReinitSd()
    cap = SoundCardStreamingCapture("USB Audio CODEC", fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01, _io_thread=False)
    cap.start()
    adv, _ = _wall_min(cap)
    blocks = []
    for k in range(20):
        b = _quantised(rng, 4800, -60.0)
        b[rng.random(4800) < (0.97 if k % 5 else 0.1)] = 0.0
        blocks.append(b)
    _feed_polls(cap, sd, adv, blocks)
    assert cap.dead_content_reopens == 1


@pytest.mark.parametrize("dbfs", [-50.0, -86.0])
def test_live_receiver_noise_never_reads_as_dead(dbfs):
    """Band noise at -50 dBFS (~0.4% exact zeros on a 16-bit codec) and the rig's near-silent -86 dBFS (~24%), each for
    20 s after a 0.15 s exact-zero lead-in (a window opening on the station's own mute), never re-initialise."""
    rng = np.random.default_rng(3)
    sd = _ReinitSd()
    cap = SoundCardStreamingCapture("USB Audio CODEC", fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01, _io_thread=False)
    cap.start()
    adv, _ = _wall_min(cap)
    first = _quantised(rng, 4800, dbfs)
    first[:int(0.15 * 48000) if 0.15 * 48000 <= 4800 else 4800] = 0.0
    _feed_polls(cap, sd, adv, [first, *[_quantised(rng, 4800, dbfs) for _ in range(199)]])
    assert cap.dead_content_reopens == 0 and len(sd.streams) == 1 and sd.inits == 0


def test_a_stall_fill_is_not_judged_as_dead_content():
    """The stall recovery's zero fill enters the record without passing through a ring read: it must not count
    toward a dead span, or every stall would be followed by a re-initialisation."""
    sd = _ReinitSd()
    cap = SoundCardStreamingCapture("USB Audio CODEC", fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01, _io_thread=False)
    cap.start()
    adv, _ = _wall_min(cap)
    rng = np.random.default_rng(4)
    _feed_polls(cap, sd, adv, [_quantised(rng, 4800, -50.0)])
    for _ in range(5):
        adv()                                        # 2 s with no audio: the stall reopen, 2 s zero-filled
    assert cap.stall_reopens == 1
    _feed_polls(cap, sd, adv, [_quantised(rng, 4800, -50.0) for _ in range(25)])
    assert cap.dead_content_reopens == 0


# ---- 2ab: PortAudio is never re-initialised under a live stream (RF-bench 2026-12-05 s390) ------------------------- #

class _OrderedSd(_ReinitSd):
    """Records the order of teardown and re-initialisation; ``hang`` names the first stream whose stop blocks (a wedged
    device after a daemon restart) and ``play_hang`` makes the module's own playback stop block."""

    def __init__(self, hang=None, play_hang=False):
        super().__init__()
        self.log: list[str] = []
        self.gate = threading.Event()
        self.hang, self.play_hang = hang, play_hang
        self._last_callback = object()           # sounddevice's finished sd.play context, left open

    def InputStream(self, **kw):  # noqa: N802
        s = super().InputStream(**kw)
        if self.hang is not None and len(self.streams) - 1 == self.hang:
            gate, log = self.gate, self.log

            def stop():
                log.append("capture-stop-blocked")
                gate.wait()
            s.stop = stop
        return s

    Stream = InputStream

    def stop(self):
        self.log.append("playback-stop")
        if self.play_hang:
            self.gate.wait()

    def _terminate(self):
        self.log.append("terminate")


def _dead(cap, sd, adv, n=20):
    _feed_polls(cap, sd, adv, [np.zeros(4800)] * n)


def test_reinit_only_after_the_capture_and_the_playback_closed_and_both_are_kept(monkeypatch):
    """s390: the process died on SIGSEGV in PortAudio's start/stop listener ~3 s after a coreaudiod restart, after a
    re-initialisation that followed a bounded close; here the playback stream is closed first, then PortAudio is
    re-initialised, and the retired capture and playback objects stay referenced (their callbacks never freed)."""
    import radio.streaming as rs
    monkeypatch.setattr(rs, "_RETIRED_STREAMS", [], raising=False)
    sd = _OrderedSd()
    cap = SoundCardStreamingCapture("USB Audio CODEC", fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01, _io_thread=False)
    cap.start()
    adv, _ = _wall_min(cap)
    old = sd.streams[0]
    _dead(cap, sd, adv)
    assert cap.dead_content_reopens == 1 and sd.inits == 1
    assert sd.log == ["playback-stop", "terminate"]
    assert old.closed and old in rs._RETIRED_STREAMS and sd._last_callback in rs._RETIRED_STREAMS


@pytest.mark.parametrize("hang, play_hang", [(0, False), (None, True)])
def test_a_stream_that_will_not_close_ends_the_station_without_reinitialising(monkeypatch, hang, play_hang):
    """The capture's or the playback's close outlives its budget: PortAudio is not re-initialised under it (the s390
    crash, which no handler can catch); the station ends on CaptureStalled, a clean exit."""
    import radio.streaming as rs
    monkeypatch.setattr(rs, "STALL_CLOSE_BUDGET_S", 0.05)
    monkeypatch.setattr(rs, "_RETIRED_STREAMS", [], raising=False)
    sd = _OrderedSd(hang=hang, play_hang=play_hang)
    cap = SoundCardStreamingCapture("USB Audio CODEC", fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01, _io_thread=False)
    cap.start()
    adv, _ = _wall_min(cap)
    try:
        with pytest.raises(CaptureStalled, match="would not close"):
            _dead(cap, sd, adv)
        assert "terminate" not in sd.log and sd.inits == 0
        assert sd.streams[0] in rs._RETIRED_STREAMS
    finally:
        sd.gate.set()


def test_a_stalled_stream_that_will_not_close_is_not_reinitialised_either(monkeypatch):
    """The no-callback path (s381's mode): the same-index reopen fails after the restart, and with the old stream still
    closing PortAudio is not re-initialised; the station ends cleanly."""
    import radio.streaming as rs
    monkeypatch.setattr(rs, "STALL_CLOSE_BUDGET_S", 0.05)
    monkeypatch.setattr(rs, "_RETIRED_STREAMS", [], raising=False)
    sd = _RestartingSd(listed_after=1)
    gate = threading.Event()
    terms: list[int] = []
    sd._terminate = lambda: terms.append(1)
    cap = SoundCardStreamingCapture("USB Audio CODEC", fs=48000.0, device_fs=48000.0, sd_module=sd, prealloc_s=0.01, _io_thread=False)
    sd.streams[0].stop = gate.wait
    cap.start()
    sd.restart()
    adv, _ = _wall(cap)
    try:
        with pytest.raises(CaptureStalled, match="would not close"):
            for _ in range(5):
                adv()
        assert not terms and sd.inits == 0
    finally:
        gate.set()


def test_history_since_returns_every_ring_sample_once_in_order():
    """The audio tap's read (PRD ui_design_system §2.10a step 4): successive reads from the returned cursor
    concatenate to exactly what the card delivered, window open or not, with no gap and no overlap."""
    from radio.streaming import live_capture
    cap, sd = _make(48000.0, 48000.0, "USB Audio CODEC")
    assert live_capture() is cap
    x = np.arange(4800, dtype=np.float32) / 4800.0
    got, cur = [], 0
    for i in range(0, 4800, 480):
        _push(cap, sd, x[i:i + 480])
        if i % 960 == 0:                     # reads at a different cadence from the card's deliveries
            y, cur = cap.history_since(cur, 48000)
            got.append(y)
    y, cur = cap.history_since(cur, 48000)
    got.append(y)
    np.testing.assert_array_equal(np.concatenate(got), x)
    assert cur == 4800
    y, cur2 = cap.history_since(cur, 48000)
    assert y.size == 0 and cur2 == cur
    _push(cap, sd, np.ones(1000, dtype=np.float32))
    y, _ = cap.history_since(cur, 300)       # a capped read is the newest samples
    assert y.size == 300 and np.all(y == 1.0)
    cap.close()
    assert live_capture() is not cap          # a closed capture is never the live one
