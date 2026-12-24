"""The station process's clock in lockstep stack-sim (`docs/reference/prd_harnesses_2026-11-25.md` §8).

In lockstep the medium advances only while every station's main thread waits, so a station's time is the medium's
sample count, not the wall. This module puts `time.monotonic`, `time.time` and `time.sleep` on that clock for the
whole station process once its capture has opened (its bring-up done): `monotonic` reads the last sample index the
stand-in `sounddevice` received; `sleep` on the main thread tells the medium what it waits for (`WAIT`) and blocks until
the medium's blocks reach it; `sleep` on any other thread waits on the same clock and tells the medium nothing, since
only the main thread's waits may hold the medium. Before the capture opens, all three stay real: the bring-up's waits
on rigctld are real processes on wall time, and nothing on the medium happens until both stations have waited once.

The station's code is not touched (the shim installs this before it imports the station), and library code that took
its own reference to `time.monotonic` at import (`subprocess`, `threading`) keeps wall time.
"""
from __future__ import annotations

import math
import threading
import time as _real

_monotonic, _time, _sleep = _real.monotonic, _real.time, _real.sleep

#: What the station process's `time.monotonic` reads when the clock is installed, whatever the host's uptime. The
#: station does float arithmetic on monotonic stamps (a play's end minus now, ceil'd to samples), and the float grid
#: under ``base + elapsed`` doubles at each power of two of the base: on a host past 2**19 s of uptime (6.07 days) a
#: wait landed one sample later at a 10 ms block's edge, a key-down ended 10 ms later, and a WGN 15 dB@3k session read
#: 2659.8 bps where the same tree read 3211.6 below it (2026-12-10, `stack-sim`; the base set into each binade on one
#: machine reproduced both). Mid-binade [2**18, 2**19), so 36 h of bring-up either side keeps the grid.
MONO_ORIGIN_S = 3.0 * 2 ** 17


class VirtualClock:
    """``get_client`` returns the stand-in's medium client, or ``None`` before the station has made one."""

    def __init__(self, get_client):
        self.get = get_client
        self.live = False
        self.base_mono = 0.0
        self.base_wall = 0.0
        self.base_index = 0
        self.wake_index = 0
        #: Added to the host's monotonic time before and after the switch (`pin_origin`), so the clock is continuous.
        self.mono_offset = 0.0
        #: Lockstep's hold for a decode worker (the seam, harness PRD §9): while it returns true the main thread sends
        #: no wait, so the medium stands still while a worker computes. Set by the shim.
        self.hold = None
        #: Lockstep's cap for a decode worker: the earliest sample a pending decode finishes at (``None``: none). The
        #: main thread waits no further than it, so it sees the result at exactly that sample, whatever the threads'
        #: scheduling. Set by the shim.
        self.cap = None

    def pin_origin(self) -> None:
        """Start this process's monotonic time at `MONO_ORIGIN_S`, so its float grid is the same on every host."""
        self.mono_offset = MONO_ORIGIN_S - _monotonic()

    def go_live(self) -> None:
        """Switch to the medium's clock, continuously: monotonic time does not jump at the switch."""
        c = self.get()
        if self.live or c is None:
            return
        with c.cv:
            self.base_index = int(c.vindex)
        self.base_mono, self.base_wall = _monotonic() + self.mono_offset, _time()
        self.wake_index = self.base_index
        self.live = True
        # The station's logs stamp `time.time()`, which from here is base_wall + (index - base_index) / fs, on no clock
        # the medium's own wall stamps share; the medium logs this pair so the scorer maps a station's stamps onto the
        # medium's sample time exactly (an interpolation through the medium's real wall stamps read up to 3.3 s off
        # between two identical runs, 2026-11-26).
        c.send_clock(self.base_index, self.base_wall)

    def _elapsed(self) -> float:
        c = self.get()
        return (c.vindex - self.base_index) / c.fs

    def index_at(self, t_mono: float) -> int:
        """The medium's sample index at this process's monotonic time ``t_mono``."""
        return self.base_index + int(round((float(t_mono) - self.base_mono) * self.get().fs))

    def monotonic(self) -> float:
        return self.base_mono + self._elapsed() if self.live else _monotonic() + self.mono_offset

    def time(self) -> float:
        return self.base_wall + self._elapsed() if self.live else _time()

    def sleep(self, dt: float) -> None:
        if not self.live:
            return _sleep(dt)
        c = self.get()
        # From the sample count itself, at least one sample on: a caller pacing on its own sample clock asks for a few
        # microseconds, which through a float round trip asked for the sample it already had; the medium does not count
        # that as a wait, so the caller returned at once and asked again, a livelock (2026-11-26, the first runs).
        self._wait_index(int(c.vindex) + max(1, int(math.ceil(max(0.0, float(dt)) * c.fs))))

    def wait_until(self, t_mono: float) -> None:
        """Block until the medium's clock reaches ``t_mono`` (at least the next sample); the main thread tells the
        medium first."""
        c = self.get()
        until = self.base_index + int(math.ceil((float(t_mono) - self.base_mono) * c.fs))
        self._wait_index(max(until, int(c.vindex) + 1))

    def _wait_index(self, until: int) -> None:
        c = self.get()
        if threading.current_thread() is threading.main_thread():
            # What a station's computation costs is the compute model's (`stacksim.compute_model`, harness PRD §9):
            # waits the shim adds after a decode and before a key-down. A CPU charge here (until 2026-11-26) only
            # lengthened a later sleep and never moved a play keyed straight after a decode; deleted.
            while self.hold is not None and self.hold():
                _sleep(0.0005)
            limit = self.cap() if self.cap is not None else None
            if limit is not None and limit > int(c.vindex):
                until = min(until, int(limit))
            c.send_wait(until)
        with c.cv:
            while c.vindex < until and not c.closed:
                c.cv.wait(0.5)
            if threading.current_thread() is threading.main_thread():
                self.wake_index = int(c.vindex)


def install(get_client) -> VirtualClock:
    """Put the process's `time.monotonic`, `time.time` and `time.sleep` on the medium's clock (live once the
    station's capture opens; wall time until then); returns the clock."""
    vc = VirtualClock(get_client)
    vc.pin_origin()
    _real.monotonic, _real.time, _real.sleep = vc.monotonic, vc.time, vc.sleep
    return vc
