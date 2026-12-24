"""Streaming (ring-buffer) capture — the WS2 receive contract that supersedes the
blocking full-window record.

The 2026-08-29 adversarial review's finding T1 (``docs/reference/adversarial_review_2026-08-29.md``,
``docs/reference/prd_streaming_receive.md`` §1): the live loop records its *full* derived
window before it decodes or replies (``radio/hardware.py`` ``SoundDeviceAudio.record`` =
``sd.rec(n); sd.wait()`` — fixed length, no early exit), so the sender's short listen window
structurally cannot contain the peer's reply. Every incumbent (ARDOP, VARA) avoids this by
receiving *continuously* into a ring buffer, running a leader detector over the new audio, and
replying when the burst *ends* — never by recording a blind fixed window. WS2 copies that
structure (PRD §3.1).

This module defines the audio backend contract for that rebuild — :class:`StreamingCapture` —
and the deterministic **mock** backend the unit tests drive. It deliberately ships **only** the
contract and the mock here; the two live backends land elsewhere (PRD §3.2, adjudicated by the
review's OQ5 and adopted):

* the **wall-clock-sim backend** lives in :mod:`arq.wallclock_sim` (it needs the sim's virtual
  clock and :class:`~arq.wallclock_sim.RadioChannel` emission timeline), where the cycle
  acceptance is measured — so it exists and is exercised before anything else;
* the **sound-card backend** is **out of WS2**, moved to a hardware-integration task that must
  land before the field campaign (WS7.3). Its merge gate is a drop-free callback-ring hardware
  smoke test (a slipped sample collapses every symbol after it to BER ~0.5,
  ``radio/hardware.py`` :class:`TwoCardLink`) — hardware-measurable, not wallclock-measurable,
  so it cannot meet WS2's own "nothing merges unproven on the sim" bar. Its spec is recorded in
  the PRD §3.2 for that task: one persistent ``InputStream`` whose callback appends to a
  lock-free ring, ``read_new`` drains it, PTT gates playback — the callback-driven,
  persistent-stream capture :class:`TwoCardLink` already proved drop-free on the two-Digirig
  bench.

**Sound-card backend (2026-09-13):** :class:`SoundCardStreamingCapture` below is the backend
the hardware-integration task delivered, with its hardware smoke in
``scripts/smoke_soundcard_streaming.py``. Since WS2 step 3 the deployable station opens one per
session (``SoundDeviceAudio.streaming_capture``) and receives every turn through
:meth:`arq.streaming_rx.StreamingReceiver.capture_burst` — reachability row
``streaming_receive`` is `required`. ``--legacy-rx`` keeps the blocking record for bench A/B.

**The contract, in one line:** :meth:`~StreamingCapture.start` opens the ring the instant PTT
drops; :meth:`~StreamingCapture.read_new` returns the audio captured since the last read (which
may be empty); :meth:`~StreamingCapture.elapsed_s` reports wall/virtual seconds since ``start``;
:meth:`~StreamingCapture.stop` ends the capture and returns the full contiguous recording. The
streaming receiver polls ``read_new`` after PTT drops, slides ``_detect`` over the accumulated
audio, and stops when the burst ends (PRD §3.3–§3.4).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

import threading

import numpy as np

__all__ = [
    "StreamingCapture",
    "ScriptedEmission",
    "MockStreamingCapture",
    "SoundCardStreamingCapture",
    "resolve_input_device",
]


@runtime_checkable
class StreamingCapture(Protocol):
    """Ring-buffer capture: fill continuously, drain incrementally, stop with the whole record.

    The contract WS2's streaming receiver is written against (PRD §3.2). All four methods speak
    the *same* clock — ``elapsed_s`` and the length of what ``read_new`` has returned since
    ``start`` advance together at the sample rate ``fs``. A backend may compute that clock from
    real wall time (the sound-card backend), from a virtual timeline (the sim backend), or from a
    deterministic script (the mock) — the receiver above it cannot tell which.

    Invariants a backend must honour (asserted by the shared contract tests,
    ``arq/tests/test_streaming_capture.py``):

    * ``read_new`` returns **only new** audio — concatenating every ``read_new`` from ``start`` to
      just before ``stop`` reproduces exactly what a full-window record of the same span would
      hold, in order, with no sample repeated or dropped.
    * ``read_new`` **may return an empty array** — a poll that finds no audio yet arrived is
      normal (the ring has not filled to a new sample boundary), and the receiver must tolerate it
      (PRD §3.3, "may be empty").
    * ``elapsed_s`` is monotone non-decreasing from ``0.0`` at ``start``.
    * ``stop`` returns the **full contiguous** capture ``[start, stop)`` — every sample, in order,
      equal to the concatenation of the ``read_new`` chunks plus whatever remained undrained. It
      is the migration path for a caller that still wants the whole record (the loopback
      self-tests, PRD §3.2).

    **Causality bar (the WS0.1 review's rule, PRD §3.2):** a read at elapsed time ``t`` sees
    exactly the audio whose transmit events happened before ``t`` — the same bar the sim's
    event-driven scheduler enforces on its full-window captures. A backend must never let a
    ``read_new`` at time ``t`` return audio an emitter placed after ``t``.
    """

    fs: float

    def start(self, lookback_s: float = 0.0) -> None:
        """Begin filling the ring buffer — called the instant PTT drops.

        ``lookback_s`` (continuous receive, 2026-10-06): begin the window with up to this many
        seconds of audio from BEFORE the call, so a frame that began before the window opened is
        still whole in it -- the incumbents receive continuously and never lose a frame at a
        window edge. ``elapsed_s()`` then starts at the lookback actually granted (``lookback_s``
        attribute), so buffer position and clock stay one and the same, and ``stop()`` returns
        ``[start - lookback, stop)``. 0 is the old behaviour exactly.
        """
        ...

    def read_new(self) -> np.ndarray:
        """Audio captured since the previous read (``float`` samples; **may be empty**)."""
        ...

    def elapsed_s(self) -> float:
        """Wall/virtual seconds since :meth:`start`."""
        ...

    def stop(self) -> np.ndarray:
        """Stop capturing; return the full contiguous ``[start, stop)`` recording."""
        ...


#: Seconds of recent device audio a sound-card capture keeps between windows for
#: ``start(lookback_s)`` (continuous receive, 2026-10-06). Covers the longest robust preamble
#: (rung 6's L384, ~16 s) with a wide margin; at 48 kHz float32 it is ~23 MB.
HISTORY_S = 120.0

#: The sound-card captures open in this process, newest last: the station API's audio tap reads the live one, so the
#: operator's band display follows the station's own capture during a contact (PRD ui_design_system §2.10a step 4)
#: rather than opening the card a second time (a second stream on a combined codec stops the capture).
_LIVE_CAPTURES: list = []


def live_capture():
    """The newest open :class:`SoundCardStreamingCapture` in this process, else None."""
    for cap in reversed(_LIVE_CAPTURES):
        if not cap.closed:
            return cap
    return None
#: The wall-time bound on closing a stalled stream before its replacement opens (`_recover_stall`).
STALL_CLOSE_BUDGET_S = 1.0
#: How long a reopen keeps retrying after PortAudio is re-initialised (`_recover_stall`): a coreaudiod restart lists the
#: USB codec again ~1-10 s later (RF-bench 2026-12-04 probe: not listed on the first try, opened on the second, ~10 s
#: after the stall), and the station's reply windows are tens of seconds, so 10 s costs one window at most.
STALL_REINIT_RETRY_S = 10.0
STALL_REINIT_POLL_S = 0.5
#: Every stream object a recovery retired, held for the life of the process (BACKLOG 2ab, RF-bench 2026-12-05 s390). After
#: a coreaudiod restart CoreAudio's IO thread for the dead daemon can still call PortAudio's start/stop listener, which
#: calls the stream's cffi callback; a stream object collected after its close freed that callback, and s390 died on
#: SIGSEGV in ``startStopCallback`` (libffi, 3 s after the restart). Holding the objects keeps the callbacks valid.
_RETIRED_STREAMS: list = []
#: The exact-zero fraction over a ``dead_s`` span at which a stream that still calls back is dead (`advance`; BACKLOG 2ab,
#: RF-bench 2026-12-04 s385): after a coreaudiod restart the held stream kept calling back with audio ~97% exact zeros
#: at ~-106 dBFS, so no stall fired and the station sat deaf. Real receiver noise on a 16-bit codec is ~100 LSB rms at
#: -50 dBFS and is exactly zero ~0.4% of the time. Measured on the bench dumps: the dead stream's 2 s spans read
#: 0.51-1.0 exact zeros, every live 2 s span of the evening's K2 windows on both rigs at most 0.015 (a rig's muted
#: lead-in after its own key-down is 0.06-0.15 s, under 8% of a span).
DEAD_CONTENT_FRAC = 0.5
#: The capture's requested latency (BACKLOG 2t, `prd_capture_ring_2026-12-12.md` §3): PortAudio's blocking path keeps
#: its own ring, filled by its native callback, so a stalled interpreter loses nothing until the ring is full. CoreAudio
#: reported 0.2-1.5 s for this request on the laptop, against the 0.1 s holds the bench's stations logged.
CAPTURE_LATENCY_S = 0.5
#: How often the I/O thread polls the ring. It reads only what is there, so it never blocks holding a lock; a stall of
#: the interpreter longer than this costs nothing while the native ring holds it.
IO_POLL_S = 0.005


@dataclass
class ScriptedEmission:
    """One block of audio the mock backend places on its timeline at a fixed offset.

    ``t_start`` is the seconds-since-``start`` at which the audio begins; ``audio`` are the
    passband samples. The mock overlays every scripted emission onto a zero (band-silent) base at
    its true offset, so a test can script "burst at 0.4 s, silence, second burst at 3.0 s" and
    assert the detect→decode→reply pipeline resolves each burst — with no hardware and no channel
    randomness (PRD §3.2 mock backend). Overlapping emissions **sum**, mirroring the RF channel's
    single analog sum (``arq.wallclock_sim.RadioChannel``), so a collision can be scripted too.
    """

    t_start: float
    audio: np.ndarray

    @property
    def n(self) -> int:
        return int(np.asarray(self.audio).size)


@dataclass
class MockStreamingCapture(StreamingCapture):
    """Deterministic in-memory ring seeded with a scripted emission timeline.

    The unit/property backend (PRD §3.2, item 2): no hardware, no channel randomness, a clock the
    test advances explicitly. The ring is a single contiguous buffer built once from the
    :class:`ScriptedEmission` list (emissions summed at their offsets over a band-silent base);
    :meth:`elapsed_s` is driven by :meth:`advance` (or by an explicit ``elapsed`` the test sets),
    and :meth:`read_new` returns the slice of the buffer between the last drained sample and the
    sample index the current ``elapsed_s`` has reached — never a sample past ``elapsed_s`` (the
    causality bar).

    This is the streaming analogue of :class:`radio.hardware.MockAudio`: that one answers a
    *blocking* ``record(seconds)`` from a stored response; this one answers the *streaming*
    ``read_new`` / ``elapsed_s`` / ``stop`` from a scripted timeline, so the streaming
    detect→decode→reply loop is testable exactly as ``MockAudio`` made the blocking loop testable.

    Parameters
    ----------
    fs:
        Sample rate of the scripted audio (Hz).
    emissions:
        The timeline: each :class:`ScriptedEmission` is summed onto the buffer at its offset.
    duration_s:
        Total capture length. Defaults to just past the last emission's end so the whole timeline
        fits; set it longer to script trailing silence (the leader-search / ceiling regime).
    noise_std:
        Optional band-noise floor added to the whole buffer (deterministic under ``seed``), so a
        silent stretch carries the noise the CFAR gate runs against rather than dead zeros — the
        same concern ``RadioChannel`` handles for full-window captures. Default 0.0 (clean).
    seed:
        RNG seed for the noise floor, so a run is reproducible (CLAUDE.md: an irreproducible
        result is a hypothesis).
    """

    fs: float
    emissions: list[ScriptedEmission] = field(default_factory=list)
    duration_s: float | None = None
    noise_std: float = 0.0
    seed: int = 0

    def __post_init__(self) -> None:
        self.fs = float(self.fs)
        # Total length: caller-set, else just past the last emission (a hair of guard so the
        # final sample is inside the buffer under rounding).
        if self.duration_s is not None:
            total = float(self.duration_s)
        else:
            end = max((e.t_start + e.n / self.fs for e in self.emissions), default=0.0)
            total = end + 1.0 / self.fs
        self._n_total = max(0, int(round(total * self.fs)))
        buf = np.zeros(self._n_total, dtype=float)
        for e in self.emissions:
            off = int(round(e.t_start * self.fs))
            a = np.asarray(e.audio, dtype=float)
            lo = max(0, off)
            src_lo = max(0, -off)
            span = min(a.size - src_lo, self._n_total - lo)
            if span > 0:
                buf[lo:lo + span] += a[src_lo:src_lo + span]
        if self.noise_std > 0.0 and self._n_total:
            rng = np.random.default_rng(self.seed)
            buf = buf + self.noise_std * rng.standard_normal(self._n_total)
        self._buf = buf
        self._elapsed = 0.0          # seconds since start()
        self.lookback_s = 0.0        # history granted by the last start(lookback_s)
        self._drained = 0           # samples already returned by read_new
        self._started = False
        self._stopped = False

    # ---- the contract ------------------------------------------------------ #
    def start(self, lookback_s: float = 0.0) -> None:
        """Open the ring at t=0 (PTT just dropped). Resets the read cursor and clock.

        ``lookback_s`` > 0 treats the first ``lookback_s`` seconds of the scripted timeline as
        history captured before the window opened: the clock starts there, so the first read
        returns them at once (the contract's lookback, clamped to the timeline)."""
        self._started = True
        self._stopped = False
        self.lookback_s = min(max(0.0, float(lookback_s)), self._n_total / self.fs)
        self._elapsed = self.lookback_s
        self._drained = 0

    def read_new(self) -> np.ndarray:
        """Return the audio between the last drain and the sample ``elapsed_s`` has reached.

        Empty (``shape (0,)``) when no new sample has become available since the last read — a
        normal poll result (PRD §3.3). Never returns a sample the clock has not yet reached (the
        causality bar): the ceiling is ``round(elapsed_s * fs)``, clamped to the buffer length.
        """
        if not self._started:
            raise RuntimeError("read_new() before start()")
        avail = min(self._n_total, int(round(self._elapsed * self.fs)))
        if avail <= self._drained:
            return np.zeros(0, dtype=float)
        chunk = self._buf[self._drained:avail]
        self._drained = avail
        return chunk

    def elapsed_s(self) -> float:
        """Virtual seconds since :meth:`start` (advanced by :meth:`advance` or set directly)."""
        return float(self._elapsed)

    def stop(self) -> np.ndarray:
        """Stop; return the full contiguous ``[start, min(elapsed, end))`` recording.

        The whole capture up to the current clock — the concatenation of every ``read_new`` chunk
        plus whatever remained undrained. A caller that never advanced the clock to the end (a
        burst finished early) gets exactly what was on air up to ``stop``, which is the point:
        the streaming receiver stops the instant the burst ends, not after a worst-case window.
        """
        self._stopped = True
        avail = min(self._n_total, int(round(self._elapsed * self.fs)))
        return self._buf[:avail].copy()

    # ---- test driver (not part of the contract) ---------------------------- #
    def advance(self, dt_s: float) -> None:
        """Advance the virtual clock by ``dt_s`` seconds (the test's stand-in for time passing)."""
        self._elapsed = min(self._n_total / self.fs, self._elapsed + max(0.0, float(dt_s)))

    def advance_to(self, t_s: float) -> None:
        """Set the virtual clock to ``t_s`` seconds since start (monotone; clamps to the buffer)."""
        self._elapsed = max(self._elapsed, min(self._n_total / self.fs, float(t_s)))

    @property
    def total_s(self) -> float:
        """Full scripted length in seconds (the most ``elapsed_s`` can reach)."""
        return self._n_total / self.fs


# --------------------------------------------------------------------------- #
# The sound-card backend (the WS7.3 hardware-integration task, PRD §3.2).
# --------------------------------------------------------------------------- #
class CaptureStalled(RuntimeError):
    """The sound card stopped delivering audio while a capture was running."""


class SoundCardDead(RuntimeError):
    """The sound card stopped answering and will not come back by itself: a screen lock or a coreaudiod fault leaves
    every stream on it raising (AUHAL err 35, PortAudio -9986) until coreaudiod restarts or the codec is replugged
    (BACKLOG 2af, `prd_output_stall_2026-12-11.md`). The station ends on exit 5 rather than re-listening."""


class PlaybackStalled(SoundCardDead):
    """A key-down's playback did not drain within its bound: the card stopped calling back (s450's CW ID)."""


def resolve_input_device(spec, sd) -> int | None:
    """Resolve the station's ``device`` spec to one **input** device index.

    Accepts the same forms the station passes to ``SoundDeviceAudio`` / ``pick_audio``: ``None``
    (system default), an ``int`` index, an ``[in, out]`` pair (list/tuple), an ``"in,out"`` string,
    a digit string, or a name substring. For a pair the input (first) element is used — this
    backend is capture-only. A name must match exactly one device that **has inputs**
    (case-insensitive): the IC-7300 enumerates "USB Audio CODEC" twice (0-in and 2-in), and the
    input side is the one we want; two input-capable matches (the TX-500 and FTX-1F are both "USB
    Audio Device") is ambiguous and raises rather than guessing, since CoreAudio indices drift.
    """
    if spec is None:
        return None
    if isinstance(spec, (list, tuple)):
        if not spec:
            raise ValueError("empty device pair")
        return resolve_input_device(spec[0], sd)
    if isinstance(spec, (int, np.integer)):
        return int(spec)
    s = str(spec).strip()
    if "," in s:
        return resolve_input_device(s.split(",")[0], sd)
    if s.lstrip("-").isdigit():
        return int(s)
    devs = list(enumerate(sd.query_devices()))
    named = [(i, d) for i, d in devs if s.lower() in str(d["name"]).lower()]
    ins = [(i, d) for i, d in named if int(d["max_input_channels"]) > 0]
    if len(ins) != 1:
        raise ValueError(
            f"input device {s!r}: need exactly one input-capable match, found "
            f"{[(i, d['name'], d['max_input_channels']) for i, d in ins]} "
            f"(all name matches: {[(i, d['name']) for i, d in named]})")
    return int(ins[0][0])


def resolve_output_device(spec, sd) -> int | None:
    """Resolve the station's ``device`` spec to one **output** device index.

    The mirror of :func:`resolve_input_device`: a pair or ``"in,out"`` string uses its last
    element, and a name must match exactly one output-capable device (case-insensitive)."""
    if spec is None:
        return None
    if isinstance(spec, (list, tuple)):
        if not spec:
            raise ValueError("empty device pair")
        return resolve_output_device(spec[-1], sd)
    if isinstance(spec, (int, np.integer)):
        return int(spec)
    s = str(spec).strip()
    if "," in s:
        return resolve_output_device(s.split(",")[-1], sd)
    if s.lstrip("-").isdigit():
        return int(s)
    devs = list(enumerate(sd.query_devices()))
    named = [(i, d) for i, d in devs if s.lower() in str(d["name"]).lower()]
    outs = [(i, d) for i, d in named if int(d["max_output_channels"]) > 0]
    if len(outs) != 1:
        raise ValueError(
            f"output device {s!r}: need exactly one output-capable match, found "
            f"{[(i, d['name'], d['max_output_channels']) for i, d in outs]} "
            f"(all name matches: {[(i, d['name']) for i, d in named]})")
    return int(outs[0][0])


def duplex_output_for(spec, sd) -> int | None:
    """The output index to open full-duplex with, or ``None`` to keep separate streams.

    Full duplex iff the spec's input and output resolve to the **same** device: one combined
    codec (FTX-1F, TX-500, a Digirig). On macOS a second PortAudio stream on such a device, per
    burst ``sd.play`` or a persistent ``OutputStream`` alike, stops the capture's callbacks after
    one block (AUHAL err -10863; FTX-1F smoke and on-air session, 2026-09-14). Capture and
    playback must share one stream there. A split codec (the IC-7300's two "USB Audio CODEC"
    entries) keeps the separate streams its hardware smoke proved.
    """
    i = resolve_input_device(spec, sd)
    if i is None:
        return None
    o = resolve_output_device(spec, sd)
    return o if o == i else None


class SoundCardStreamingCapture(StreamingCapture):
    """Live sound-card ring capture: one persistent stream; capture-only, a blocking ring drained by its own I/O thread.

    The stream is opened **once** at construction and held until :meth:`close` (PRD §3.2). It runs in
    PortAudio's blocking mode (BACKLOG 2t, `prd_capture_ring_2026-12-12.md`): PortAudio's native callback
    fills its own ring of :data:`CAPTURE_LATENCY_S`, and an I/O thread polls it every :data:`IO_POLL_S`,
    reading only what is there, into a doubling buffer and the history ring. Until 2026-12-12 a Python
    callback copied each block, and needed the interpreter and this capture's lock within one 10.7 ms
    block or the block was lost: on the bench the Mac mini lost 1-7 blocks a session, each slipping every
    later symbol of its frame, while the main thread held the interpreter for up to 86 ms (`RF-bench`,
    2026-12-12 s480). The baseline is ARDOP's capture (a native ring read by polling, an overrun detected);
    the reader is a thread of its own, so the decode loop never sets its deadline. The main thread also
    drains the ring at every :meth:`read_new`, :meth:`advance`, :meth:`start` and :meth:`stop`, so what a
    decision sees is what the card delivered, whichever thread copied it. :meth:`start` (PTT drop) resets
    the cursor and begins appending.

    **A duplex station keeps the callback form** (owner 2026-12-12, after C4, `capture_ring_c4_2026-12-12.md`): on the
    FTX-1F's combined codec the blocking form's output cut the coherent singles after their first 0.4-1.2 s on the air,
    the mechanism not yet traced. Its :meth:`_duplex_callback` ingests each input block (and stamps its ADC time, so
    :meth:`adc_gap_summary` still counts a block the card never delivered) and fills each output block (:meth:`_feed`);
    :meth:`play` waits on the stream clock for the tail's DAC time. No I/O thread runs for it.

    **One clock.** :meth:`elapsed_s` is *captured device samples / device_fs*, never wall time, so
    it advances in lockstep with what :meth:`read_new` can return. A read whose ring overflowed (a stall
    longer than the ring) is counted (``overflows``, ``xruns`` its alias), so a loss is logged in the window
    where it happens and never silent.

    **Resampling without seams.** ``device_fs -> fs`` uses :func:`radio.hardware.resample_rational`
    (identity when equal). Resampling each chunk separately would put a filter edge transient at
    every read boundary, exactly the discontinuity this backend exists to avoid. Instead each read
    resamples a window that starts on the decimation grid (a multiple of ``down``) at least one
    filter half-length before the first undelivered output. It returns only outputs whose whole
    filter support has arrived. Those outputs equal a single ``resample_rational`` over the whole
    record (the unit tests assert it to 1e-12). The price is a latency of one half filter length:
    ``10*max(up, down)/up`` device samples (60 samples = 1.25 ms at 48k -> 8k). :meth:`stop` flushes
    the right-edge tail, so ``stop()`` is exactly the concatenation of every read plus that tail.

    Parameters
    ----------
    device:
        The station's device spec (see :func:`resolve_input_device`); input side only.
    fs:
        The capture rate the receiver wants (``StreamingCapture.fs``).
    device_fs:
        The rate the card runs at (48000 default, like ``SoundDeviceAudio``); ``None`` = ``fs``.
    channels:
        Channels opened on the card; channel 0 is captured (the IC-7300 codec is 2-in).
    blocksize:
        PortAudio block size (0 = host's choice, as ``TwoCardLink`` uses).
    prealloc_s:
        Initial buffer length in seconds; it doubles if a capture runs longer.
    sd_module:
        Injected ``sounddevice`` stand-in for tests; default imports the real one (import-guarded).
    duplex_out_device:
        ``None`` (default) opens a capture-only ``InputStream``. An output index opens ONE
        full-duplex ``Stream`` on ``(device, duplex_out_device)`` instead, and the station
        transmits through :meth:`play`. A combined codec needs this: a second stream on it stops
        the capture (see :func:`duplex_output_for`, which decides).
    """

    #: Its clock is the card's sample clock, running on its own: `advance` only waits for it. A capture without this
    #: (the mock and sim backends, whose `advance` moves a virtual clock) is driven by the poll loop, and the receiver
    #: then runs its decodes inline (`StreamingReceiver`, the real-time budget's decode worker, BACKLOG 4c).
    self_clocked = True

    def __init__(self, device=None, *, fs: float = 8000.0, device_fs: float | None = 48000.0,
                 channels: int = 1, blocksize: int = 0, prealloc_s: float = 60.0,
                 sd_module=None, duplex_out_device: int | None = None,
                 history_s: float = HISTORY_S, _io_thread: bool = True) -> None:
        import threading  # noqa: PLC0415
        from math import ceil, gcd  # noqa: PLC0415

        if sd_module is None:
            try:
                import sounddevice as sd_module  # noqa: PLC0415 - optional heavy dep
            except Exception as exc:  # pragma: no cover - hardware-only path
                raise RuntimeError("sounddevice is not installed; `pip install sounddevice` on "
                                   "the radio host (needs PortAudio)") from exc
        self._sd = sd_module
        self.fs = float(fs)
        self.device_fs = float(device_fs or fs)
        self.rate = int(round(self.device_fs))
        a, b = int(round(self.fs)), self.rate
        g = gcd(a, b)
        self._up, self._down = a // g, b // g
        self._identity = self._up == self._down
        # scipy.signal.resample_poly's default filter half-length at the upsampled rate.
        self._half_len = 10 * max(self._up, self._down)
        self._guard_in = ceil(self._half_len / self._up)
        self._device_spec = device          # the name, kept: a re-initialised PortAudio renumbers the devices
        self.device = resolve_input_device(device, sd_module)

        self._lock = threading.Lock()
        self._buf = np.zeros(max(1, int(prealloc_s * self.rate)), dtype=np.float32)
        # Continuous receive (2026-10-06): a ring of the most recent device audio, written by every
        # callback whether or not a window is open, so `start(lookback_s)` can open a window with
        # audio from before it -- the end of the previous window and the gap after it, which the
        # capture used to discard. ARDOP and VARA demodulate continuously; this is that property.
        self._hist = np.zeros(max(1, int(round(float(history_s) * self.rate))), dtype=np.float32)
        self._hist_w = 0                  # next write position in the history ring
        self._hist_fill = 0               # valid samples in the ring (<= its size)
        self._hist_total = 0              # device samples ever written to the ring (the audio tap's cursor)
        self.lookback_s = 0.0             # history granted by the last start(lookback_s)
        self._n = 0                       # device samples captured since start()
        self._pace_mark = 0.0             # elapsed_s the last advance() paced to
        self._dead_wall = 0.0             # consecutive wall seconds advance() saw no new audio
        self._dead_seen_n = 0             # sample count at the end of the previous advance()
        self._active = False
        self._started = False
        self._emitted = 0                 # output (fs) samples returned by read_new
        self._chunks: list[np.ndarray] = []
        self.overflows = 0                # reads whose ring had overflowed since start() (each a lost stretch)
        self.reads = 0                    # ring reads that returned audio since start()
        self._rd_lock = threading.Lock()  # one reader of the ring at a time (the I/O thread or a main-thread drain)
        self._flags: dict[str, bool] = {}
        self._closed = False
        _LIVE_CAPTURES.append(self)
        del _LIVE_CAPTURES[:-4]
        # Transmit side (duplex only): the queued burst, the callback's cursor into it, and the
        # stream time at which its last sample reaches the DAC.
        self.out_device = None if duplex_out_device is None else int(duplex_out_device)
        self._play_buf: np.ndarray | None = None
        self._play_i = 0
        self._play_end_dac: float | None = None     # stream time the burst's last sample reaches the DAC
        self._adc: list[tuple[float, int]] = []     # duplex: (inputBufferAdcTime, frames) per block, this window
        self._play_done = threading.Event()
        self._play_done.set()
        self.out_xruns = 0
        self._out_flags: dict[str, bool] = {}
        self.last_play: dict | None = None          # timing of the most recent play() (instrument)
        self._first_feed_mono: float | None = None  # when the callback fed that play's first block
        self._channels, self._blocksize = int(channels), int(blocksize)
        self.stall_reopens = 0            # streams reopened after a stall, this window (`advance`)
        self.portaudio_reinits = 0        # of those, reopens that needed PortAudio re-initialised (a daemon restart)
        self._clock_fn = None             # injectable for tests (`_recover_stall`); time.monotonic / time.sleep
        self._sleep_fn = None
        self._reopened_since_audio = False
        # Dead content (2ab, s385): exact zeros ingested into the window, and the span `advance` is judging.
        self._zeros = 0                   # exact-zero samples ingested since start()
        self._content_n = 0               # device samples in the current dead-content span
        self._content_z = 0               # of them, exact zeros
        self._content_seen = (0, 0)       # (_n, _zeros) at the previous advance()
        self.dead_content_reopens = 0     # streams re-initialised this window because they delivered only zeros
        self._content_reopened = False    # re-initialised and no live span since: the next dead span raises
        if self.out_device is not None and self.device is None:
            raise ValueError("a duplex capture needs an explicit input device")
        self._stream = self._open_stream()
        self._io_stop = threading.Event()
        self._io = threading.Thread(target=self._io_loop, name="capture-io", daemon=True)
        # Capture-only stations read the blocking ring on this thread. A duplex station keeps `main`'s callback stream
        # (owner 2026-12-12, after C4: the blocking duplex output cut the FTX-1F's coherent frames on the air).
        if _io_thread and self.out_device is None:   # off in unit tests, which drive `_pump` themselves
            self._io.start()

    def _open_stream(self):
        """Open and start the one persistent blocking stream: capture-only, or full duplex on a combined codec."""
        if self.out_device is None:
            stream = self._sd.InputStream(
                device=self.device, samplerate=self.rate, channels=self._channels,
                dtype="float32", blocksize=self._blocksize, latency=CAPTURE_LATENCY_S)
        else:
            # Duplex: `main`'s callback stream, its output fed block by block (:meth:`_feed`). The blocking form's output
            # lost the FTX-1F's coherent singles after their first 0.4-1.2 s on the air (RF-bench 2026-12-12, C4,
            # `capture_ring_c4_2026-12-12.md`); the capture ring serves capture-only stations until that is traced.
            stream = self._sd.Stream(
                device=(self.device, self.out_device), samplerate=self.rate,
                channels=(self._channels, 1), dtype="float32", blocksize=self._blocksize,
                callback=self._duplex_callback)
        stream.start()
        return stream

    @staticmethod
    def _bounded(fn, name: str) -> bool:
        """Run ``fn`` on a daemon thread for at most ``STALL_CLOSE_BUDGET_S``; True if it finished.

        PortAudio can block on a wedged device, so a teardown never runs unbounded on the station's thread."""
        import threading  # noqa: PLC0415

        th = threading.Thread(target=fn, name=name, daemon=True)
        th.start()
        th.join(STALL_CLOSE_BUDGET_S)
        return not th.is_alive()

    def _close_retired(self, old, name: str) -> bool:
        """Stop and close ``old`` within the budget, keeping the object for the process's life; True if it closed."""
        _RETIRED_STREAMS.append(old)

        def _shut() -> None:
            for op in ("stop", "close"):
                try:
                    getattr(old, op)()
                except Exception:  # noqa: BLE001 - a wedged stream's teardown is best-effort
                    pass

        return self._bounded(_shut, name)

    def _release_playback(self) -> bool:
        """Close the module's own playback stream (``sd.play``'s, left open after it finished) within the budget.

        PortAudio's re-initialisation closes every stream it still holds; one it closes under a dead daemon is the
        s390 hazard, so the station's playback stream is closed first and kept. True if nothing is left open."""
        last = getattr(self._sd, "_last_callback", None)
        if last is not None:
            _RETIRED_STREAMS.append(last)
        stop = getattr(self._sd, "stop", None)
        if stop is None or self.out_device is not None:   # a duplex capture plays on its own stream, closed above
            return True

        def _stop() -> None:
            try:
                stop()
            except Exception:  # noqa: BLE001 - best-effort, as the capture's teardown
                pass

        return self._bounded(_stop, "playback-close")

    def _recover_stall(self) -> None:
        """The card stopped calling back for ``dead_s``: reopen the stream once and zero-fill the dead time.

        RF-bench 2026-12-03 s365 (`yr_refly_2026-12-03.md`): the IC-7300 codec's input stream on the Mac mini
        delivered no callback for 2 s at the start of a reply window, and the session died on
        :class:`CaptureStalled` mid-transfer; a capture opened minutes later recorded normally. A transient
        CoreAudio stall must cost the window's audio, not the session. The gap is filled with zeros, in the
        window and in the history ring, so the sample clock stays on the wall clock: a reply window still ends
        when it should and a later lookback still lands where it points. Zeros decode as nothing; the receiver
        sees a silent stretch, which the turn layer already handles. The old stream's stop/close runs on a
        thread with a bounded wait, since PortAudio can block on a wedged device."""
        with self._rd_lock:                   # no read of the new stream before the dead time is filled
            self._recover_stall_locked()

    def _recover_stall_locked(self) -> None:
        import time as _time  # noqa: PLC0415

        old, dead = self._stream, float(self._dead_wall)
        closed = self._close_retired(old, "capture-stall-close")
        clock = self._clock_fn or _time.monotonic
        t0 = clock()
        try:
            self._stream = self._open_stream()
        except Exception as exc:  # noqa: BLE001
            self._stream = self._reopen_after_reinit(exc, dead, closed)
        dead += max(0.0, clock() - t0)      # the retries' wall time is dead time too
        fill = np.zeros(int(round(dead * self.rate)), dtype=np.float32)
        with self._lock:
            self._remember(fill)
            if self._active and fill.size:
                if self._n + fill.size > self._buf.size:
                    grown = np.zeros(max(2 * self._buf.size, self._n + fill.size), dtype=np.float32)
                    grown[:self._n] = self._buf[:self._n]
                    self._buf = grown
                self._buf[self._n:self._n + fill.size] = fill
                self._n += fill.size
            self._content_seen = (self._n, self._zeros)   # the fill is neither live audio nor dead content
        self.stall_reopens += 1
        self._reopened_since_audio = True
        self._dead_wall = 0.0

    def _reopen_after_reinit(self, first_exc: Exception, dead: float, closed: bool):
        """The same device would not reopen: re-initialise PortAudio, look the card up again by its name, retry.

        RF-bench 2026-12-04 s381 (`dack_cfo_coreaudiod_2026-12-04.md`): coreaudiod restarted under a session, and the
        reopen on the same index failed inside PortAudio (-9986, its device list stale since the process started); the
        session died on :class:`CaptureStalled`. Re-initialised and looked up by name, the codec opened on the second
        try, ~10 s after the stall (the probe). Playback needs nothing more: it names the device, so ``sd.play``
        resolves it against the re-initialised list. Retries every ``STALL_REINIT_POLL_S`` for ``STALL_REINIT_RETRY_S``;
        a card still absent then raises, as before.

        Never under a live stream (RF-bench 2026-12-05 s390: a re-initialisation after a bounded close that may not have
        finished killed the process on SIGSEGV inside PortAudio's start/stop listener, which no Python handler can
        catch): PortAudio is re-initialised only once the old capture (``closed``) and the playback stream have both
        closed within their budget; otherwise the station ends on :class:`CaptureStalled`, a clean exit."""
        import time as _time  # noqa: PLC0415

        if not closed or not self._release_playback():
            raise CaptureStalled(
                f"sound card delivered no audio for {dead:.1f}s of wall time ({first_exc!r}) and a stream would not "
                f"close within {STALL_CLOSE_BUDGET_S:.1f}s, so PortAudio was not re-initialised under it "
                f"(device {self._device_spec!r})") from first_exc
        clock = self._clock_fn or _time.monotonic
        sleep = self._sleep_fn or _time.sleep
        deadline = clock() + STALL_REINIT_RETRY_S
        last: Exception = first_exc
        while True:
            try:
                term, init = getattr(self._sd, "_terminate", None), getattr(self._sd, "_initialize", None)
                if term is not None and init is not None:
                    term()
                    init()
                self.device = resolve_input_device(self._device_spec, self._sd) if self._device_spec is not None \
                    else self.device
                if self.out_device is not None:
                    self.out_device = resolve_output_device(self._device_spec, self._sd)
                stream = self._open_stream()
                self.portaudio_reinits += 1
                return stream
            except Exception as exc:  # noqa: BLE001 - the card may not be listed yet
                last = exc
            if clock() >= deadline:
                raise CaptureStalled(
                    f"sound card delivered no audio for {dead:.1f}s of wall time and the stream could not be "
                    f"reopened (device {self._device_spec!r}), not even with PortAudio re-initialised for "
                    f"{STALL_REINIT_RETRY_S:.0f}s: first {first_exc!r}, last {last!r}") from last
            sleep(STALL_REINIT_POLL_S)

    def _recover_dead_content(self, frac: float) -> None:
        """Close the stream that delivers only zeros, re-initialise PortAudio, reopen the card by name (2ab, s385).

        As :meth:`_recover_stall` after a failed same-index reopen, but straight to the re-initialisation: the stream
        never stopped, so a same-index reopen inside the same stale PortAudio state is the one thing not to trust. The
        reopen's wall time is zero-filled, so the sample clock stays on the wall; the zeros already delivered stay in
        the record as the silence they were."""
        with self._rd_lock:
            self._recover_dead_content_locked(frac)

    def _recover_dead_content_locked(self, frac: float) -> None:
        import time as _time  # noqa: PLC0415

        closed = self._close_retired(self._stream, "capture-dead-close")
        clock = self._clock_fn or _time.monotonic
        t0 = clock()
        self._stream = self._reopen_after_reinit(RuntimeError(f"stream delivered {frac:.0%} exact zeros"), 0.0, closed)
        fill = np.zeros(int(round(max(0.0, clock() - t0) * self.rate)), dtype=np.float32)
        with self._lock:
            self._remember(fill)
            if self._active and fill.size:
                if self._n + fill.size > self._buf.size:
                    grown = np.zeros(max(2 * self._buf.size, self._n + fill.size), dtype=np.float32)
                    grown[:self._n] = self._buf[:self._n]
                    self._buf = grown
                self._buf[self._n:self._n + fill.size] = fill
                self._n += fill.size
            self._content_seen = (self._n, self._zeros)
        self.dead_content_reopens += 1
        self._content_reopened = True

    # ---- the I/O thread ------------------------------------------------------ #
    def _io_loop(self) -> None:
        """Capture-only: drain the input ring every :data:`IO_POLL_S` until closed."""
        import time as _time  # noqa: PLC0415

        while not self._io_stop.is_set():
            self._pump()
            _time.sleep(IO_POLL_S)

    def _pump(self) -> None:
        """Read whatever the input ring holds into the history ring and the open window. Never blocks waiting for
        audio, so neither the I/O thread nor a main-thread drain holds a lock across a wait. A stream being closed or
        reopened under a stall raises here; the stall detector (:meth:`advance`) owns that, so it is skipped. A duplex
        stream's callback (:meth:`_duplex_callback`) ingests its own blocks, so there is nothing to read."""
        if self.out_device is not None:
            return
        with self._rd_lock:
            st = self._stream
            try:
                k = int(st.read_available)
                if k <= 0:
                    return
                data, overflowed = st.read(k)
            except Exception:  # noqa: BLE001 - a closed or wedged stream: advance()'s stall path decides
                return
            x = np.asarray(data, dtype=np.float32)
            x = x[:, 0] if x.ndim == 2 else x.ravel()
            with self._lock:
                self._ingest(x, bool(overflowed))

    def _ingest(self, x: np.ndarray, overflowed: bool) -> None:
        """Append one read to the history ring always, and to the window while it is open (caller holds the
        lock). An overflowed read lost audio before it: counted and flagged, never silent."""
        self._remember(x)
        if not self._active:
            return
        self.reads += 1
        if overflowed:
            self.overflows += 1
            self._flags["input_overflow"] = True
        n = int(x.size)
        if self._n + n > self._buf.size:
            grown = np.zeros(max(2 * self._buf.size, self._n + n), dtype=np.float32)
            grown[:self._n] = self._buf[:self._n]
            self._buf = grown
        self._buf[self._n:self._n + n] = x
        self._zeros += int(np.count_nonzero(x == 0.0))
        self._n += n

    @property
    def xruns(self) -> int:
        """The window's overflowed reads (the station logs it as ``cap_xruns``)."""
        return self.overflows

    def _remember(self, x: np.ndarray) -> None:
        """Write one block into the history ring (caller holds the lock)."""
        h = self._hist
        n = int(x.size)
        if n >= h.size:
            h[:] = x[-h.size:]
            self._hist_w, self._hist_fill = 0, h.size
            self._hist_total += n
            return
        end = self._hist_w + n
        if end <= h.size:
            h[self._hist_w:end] = x
        else:
            k = h.size - self._hist_w
            h[self._hist_w:] = x[:k]
            h[:n - k] = x[k:]
        self._hist_w = end % h.size
        self._hist_fill = min(h.size, self._hist_fill + n)
        self._hist_total += n

    def history_since(self, cursor: int, max_n: int) -> tuple[np.ndarray, int]:
        """The device audio written to the history ring since ``cursor`` (a value this method returned; 0 at first),
        at most the newest ``max_n`` samples, and the new cursor. A read for the operator's display: it copies under
        the lock and never touches the receive window."""
        self._pump()
        with self._lock:
            total = self._hist_total
            new = min(max(0, total - int(cursor)), int(max_n), self._hist_fill)
            return self._history_tail(new), total

    def _history_tail(self, n: int) -> np.ndarray:
        """The most recent ``n`` ring samples, oldest first (caller holds the lock)."""
        n = min(int(n), self._hist_fill)
        if n <= 0:
            return np.zeros(0, dtype=np.float32)
        h, w = self._hist, self._hist_w
        if n <= w:
            return h[w - n:w].copy()
        return np.concatenate([h[h.size - (n - w):], h[:w]])

    def _duplex_callback(self, indata, outdata, frames, time_info, status) -> None:
        """Duplex (`main`'s form): ingest one input block and fill one output block, under the lock."""
        n = int(frames)
        with self._lock:
            if self._active:
                adc = getattr(time_info, "inputBufferAdcTime", None)
                if adc is not None:
                    self._adc.append((float(adc), n))
            self._ingest(np.array(indata[:n, 0], dtype=np.float32),
                         bool(status and getattr(status, "input_overflow", False)))
            self._feed(outdata, frames, time_info, status)

    def _feed(self, outdata, frames, time_info, status) -> None:
        """Fill one output block from the queued burst, silence when idle (caller holds the lock)."""
        from .hardware import _STATUS_FLAGS  # noqa: PLC0415

        n = int(frames)
        p = self._play_buf
        if p is None:
            outdata[:n] = 0.0
            return
        if status:
            if any(bool(getattr(status, k, False)) for k in ("output_underflow", "output_overflow")):
                self.out_xruns += 1
            for k in _STATUS_FLAGS:
                if bool(getattr(status, k, False)):
                    self._out_flags[k] = True
        i = self._play_i
        if i == 0 and self._first_feed_mono is None:
            import time as _time  # noqa: PLC0415
            self._first_feed_mono = _time.monotonic()
        m = max(0, min(n, p.size - i))
        outdata[:m, 0] = p[i:i + m]
        outdata[m:n] = 0.0
        self._play_i = i + m
        if self._play_i >= p.size:
            dac = getattr(time_info, "outputBufferDacTime", None)
            self._play_end_dac = (float(dac) + m / self.device_fs) if dac else None
            self._play_buf = None
            self._play_done.set()

    def play(self, audio: np.ndarray, *, timeout_s: float) -> None:
        """Transmit ``audio`` (mono, at ``device_fs``) through the duplex stream; block until its
        last sample has reached the DAC.

        Returning at hand-off would drop PTT up to one block plus the output latency early (85 ms
        at the 4096-sample blocks CoreAudio chose on the FTX-1F) and clip the burst's tail, so the
        wait runs on the stream clock to the tail's ``outputBufferDacTime``. Two bounds keep a dead
        card from holding a keyed transmitter (the PTT watchdog is the backstop, not the plan):
        the hand-off must finish inside ``timeout_s`` or this raises with the queue cleared, and
        the DAC wait is capped at one second of wall time.
        """
        import time as _time  # noqa: PLC0415

        if self.out_device is None:
            raise RuntimeError("play() needs a duplex capture (duplex_out_device); "
                               "this one is capture-only")
        if self._closed:
            raise RuntimeError("play() on a closed capture")
        t_call = _time.monotonic()
        x = np.asarray(audio, dtype=np.float32).ravel()
        with self._lock:
            if self._play_buf is not None:
                raise RuntimeError("play() while a burst is still playing")
            self.out_xruns = 0
            self._out_flags = {}
            self._play_end_dac = None
            if x.size == 0:
                return
            self._play_i = 0
            self._first_feed_mono = None
            self._play_buf = x
            self._play_done.clear()
        if not self._play_done.wait(float(timeout_s)) or self._closed:
            with self._lock:
                handed = self._play_i
                self._play_buf = None
                self._play_done.set()
            # A card that stopped calling back is dead until coreaudiod restarts (2af); a closed capture is a stop.
            raise (RuntimeError if self._closed else PlaybackStalled)(
                f"duplex play did not drain within {timeout_s:.1f}s ({handed}/{x.size} samples "
                f"handed to the card): the card stopped calling back, or the capture was closed")
        t_drained = _time.monotonic()
        end = self._play_end_dac
        if end is not None:
            deadline = _time.monotonic() + 1.0
            while float(getattr(self._stream, "time", end)) < end and _time.monotonic() < deadline:
                _time.sleep(0.002)
        else:
            lat = getattr(self._stream, "latency", 0.0)
            out_lat = lat[-1] if isinstance(lat, (tuple, list)) else lat
            _time.sleep(min(1.0, float(out_lat or 0.0)))
        t_done = _time.monotonic()
        first = self._first_feed_mono
        self.last_play = {
            "call_mono": round(t_call, 4),
            "first_feed_mono": None if first is None else round(first, 4),
            "drained_mono": round(t_drained, 4), "dac_done_mono": round(t_done, 4),
            "first_feed_delay_s": None if first is None else round(first - t_call, 4),
            "dac_wait_s": round(t_done - t_drained, 4),
            "audio_s": round(x.size / self.device_fs, 4),
            # PortAudio's output under/overflows during this burst: a late callback CoreAudio covers with silence
            "out_xruns": int(self.out_xruns)}

    def play_status(self) -> dict[str, bool]:
        """Output-side flags PortAudio raised during the last :meth:`play` (``{}`` when clean)."""
        return dict(self._out_flags)

    @property
    def closed(self) -> bool:
        return self._closed

    # ---- the contract ------------------------------------------------------- #
    def start(self, lookback_s: float = 0.0) -> None:
        """PTT just dropped: reset the cursor, the record and the diagnostics; begin appending.

        ``lookback_s`` seeds the record with that much of the history ring (the most recent
        audio, clamped to what the ring holds), so the window begins in the past -- the
        contract's lookback. The clock counts those samples, so it starts at ``lookback_s``."""
        self._pump()                              # the history ring holds everything the card has delivered
        with self._lock:
            seed = self._history_tail(int(round(max(0.0, float(lookback_s)) * self.rate)))
            if seed.size > self._buf.size:
                self._buf = np.zeros(2 * seed.size, dtype=np.float32)
            self._buf[:seed.size] = seed
            self.lookback_s = seed.size / self.device_fs
            self._n = seed.size
            self._emitted = 0
            self._chunks = []
            self.overflows = 0
            self.reads = 0
            self._adc = []
            self._flags = {}
            self._pace_mark = self.lookback_s     # the clock already stands at the lookback
            self._dead_wall = 0.0
            self._dead_seen_n = self._n
            self.stall_reopens = 0
            self.portaudio_reinits = 0
            self._content_seen = (self._n, self._zeros)
            self._content_n = self._content_z = 0
            self.dead_content_reopens = 0
            self._content_reopened = False
            self._active = True
            self._started = True

    def _window(self, final: bool) -> np.ndarray:
        """Drain the next seamless slice (``final`` also flushes the right-edge tail)."""
        with self._lock:
            e, buf = self._n, self._buf           # samples below e are never rewritten, even when buf grows
            if self._identity:
                first = self._emitted
                self._emitted = e
            else:
                first = None
        if first is not None:
            return buf[first:e].astype(float)     # copied outside the lock (2t: the copy held it for the ingest)
        with self._lock:
            up, down, hl = self._up, self._down, self._half_len
            total = -(-e * up // down)                       # ceil(e*up/down)
            if final:
                ready = total
            else:
                # output n is settled once its support top (n*down + hl)/up <= e-1
                ready = 0 if (e - 1) * up < hl else min(total, ((e - 1) * up - hl) // down + 1)
            if ready <= self._emitted:
                return np.zeros(0, dtype=float)
            s = max(0, (self._emitted * down - hl) // up)
            s -= s % down                                    # on the decimation grid
            first = self._emitted
            self._emitted = ready
        seg = buf[s:e].astype(float)
        from .hardware import resample_rational  # noqa: PLC0415

        y = resample_rational(seg, self.rate, self.fs)
        off = s * up // down
        return y[first - off:ready - off]

    def read_new(self) -> np.ndarray:
        """Audio at ``fs`` captured since the previous read. May be empty."""
        if not self._started:
            raise RuntimeError("read_new() before start()")
        self._pump()
        chunk = self._window(final=False)
        if chunk.size:
            self._chunks.append(chunk)
        return chunk

    def elapsed_s(self) -> float:
        """Captured device samples / device_fs since :meth:`start` (the sample clock, not wall), the ring drained first
        so the clock counts everything the card has delivered."""
        self._pump()
        return self._n / self.device_fs

    def advance(self, dt_s: float, *, stall_s: float | None = None, dead_s: float = 2.0,
                _sleep=None, _clock=None) -> None:
        """Pace one poll: block until the SAMPLE clock is ``dt_s`` past the previous pace mark.

        The streaming receiver's poll loop contains no sleep; its pacing contract requires a
        self-clocked backend to pace it, or the loop busy-polls one real detect pass per
        iteration and exhausts its poll budget in milliseconds (``StreamingReceiver.
        receive_window``). The receiver calls ``advance(poll_s)`` after every poll, so this is
        where a real card waits for the ring to fill. A poll whose processing already outran
        ``dt_s`` does not sleep and does not accumulate debt (the mark jumps to the clock).

        ``stall_s`` bounds the WALL wait of one call (default ``max(0.5, 4 dt)``) so a card that
        stops delivering callbacks cannot hang a poll. ``dead_s`` bounds the whole outage: once
        consecutive calls have seen no new audio for that much wall time, the stream is reopened
        and the dead time zero-filled (:meth:`_recover_stall`, once per stall); if the reopened
        stream delivers nothing for another ``dead_s``, this raises :class:`CaptureStalled` (PTT
        is already down while listening). The poll budget would
        also end it, but only after 4x the window at up to ``stall_s`` per poll: 65 s and 450 s
        of dead bench time on 2026-09-14, against a card that delivers a block every ~85 ms.
        """
        import time as _time  # noqa: PLC0415

        sleep = _sleep or _time.sleep
        clock = _clock or _time.monotonic
        dt = max(0.0, float(dt_s))
        target = self._pace_mark + dt
        w0 = clock()
        deadline = w0 + (max(0.5, 4.0 * dt) if stall_s is None else float(stall_s))
        self._pump()
        while self.elapsed_s() < target and clock() < deadline:
            sleep(min(0.005, max(0.0, target - self.elapsed_s())))
            self._pump()
        if self._n != self._dead_seen_n or self.elapsed_s() >= target:
            if self._n != self._dead_seen_n:
                self._reopened_since_audio = False      # the card (or its reopened stream) is delivering
            self._dead_wall = 0.0
        else:
            self._dead_wall += clock() - w0
            if self._dead_wall >= float(dead_s):
                if not self._reopened_since_audio:
                    self._recover_stall()               # once per stall: reopen, zero-fill, carry on
                else:
                    raise CaptureStalled(
                        f"sound card delivered no audio for {self._dead_wall:.1f}s of wall time "
                        f"(capture at {self.elapsed_s():.3f}s, {self.reads} reads since start, "
                        f"device {self.device}), and none after reopening its stream: the card stopped "
                        f"calling back, e.g. a CoreAudio device change or a second stream on a combined codec")
        self._dead_seen_n = self._n
        self._judge_content(float(dead_s))
        self._pace_mark = max(target, self.elapsed_s())

    def _judge_content(self, dead_s: float) -> None:
        """A stream that still calls back but delivers only zeros is as dead as one that stopped (BACKLOG 2ab).

        RF-bench 2026-12-04 s385: coreaudiod restarted 40 s into a session and the mini's held capture kept calling back
        with ~97% exact zeros at ~-106 dBFS (the codec read -49.7 dBFS before), so :meth:`advance`'s stall (no callback
        for ``dead_s``) never fired and the station listened to nothing for the rest of the session. The window's
        ingested samples are judged in tumbling spans of ``dead_s``: a span at least :data:`DEAD_CONTENT_FRAC` exact
        zeros re-initialises PortAudio and reopens the card by name (:meth:`_recover_dead_content`, the daemon restart
        being the known cause; a fresh process recorded live audio after it); a second dead span with no live span
        between raises :class:`CaptureStalled`, as a second stall does. Zero-filled dead time never counts: it enters the
        record without passing through :meth:`_ingest`."""
        with self._lock:
            n0, z0 = self._content_seen
            dn, dz = self._n - n0, self._zeros - z0
            self._content_seen = (self._n, self._zeros)
        if dn <= 0:
            return
        self._content_n += dn
        self._content_z += min(dz, dn)
        if self._content_n < dead_s * self.rate:
            return
        dead = self._content_z >= DEAD_CONTENT_FRAC * self._content_n
        frac = self._content_z / self._content_n
        self._content_n = self._content_z = 0
        if not dead:
            self._content_reopened = False
            return
        if self._content_reopened:
            raise CaptureStalled(
                f"sound card delivered {frac:.0%} exact zeros over {dead_s:.1f}s (device {self._device_spec!r}), and "
                f"again after PortAudio was re-initialised and the card reopened: no live audio reaches the station")
        self._recover_dead_content(frac)

    def stop(self) -> np.ndarray:
        """Stop appending; return the whole ``[start, stop)`` record at ``fs``.

        The stream stays open (persistent) for the next :meth:`start`."""
        if not self._started:
            return np.zeros(0, dtype=float)
        self._pump()
        with self._lock:
            self._active = False
        tail = self._window(final=True)
        parts = self._chunks + ([tail] if tail.size else [])
        self._chunks = list(parts)
        return np.concatenate(parts) if parts else np.zeros(0, dtype=float)

    # ---- diagnostics -------------------------------------------------------- #
    def status_dict(self) -> dict[str, bool]:
        """Flags PortAudio raised since :meth:`start` (``{}`` when clean; a hint, not a count)."""
        return dict(self._flags)

    def overflow_summary(self) -> tuple[int, bool]:
        """``(count, flagged)``: this window's reads whose ring had overflowed (BACKLOG 2t). A blocking read carries no
        ADC timestamps, so the ring's own flag is the loss signal; each overflow is a stretch of audio the card
        delivered and nobody read in time."""
        return int(self.overflows), bool(self._flags.get("input_overflow", False))

    def adc_gaps(self) -> np.ndarray:
        """Duplex (callback) only: per-block ADC-timestamp discontinuity (seconds) since :meth:`start`.

        ``gap[k] = adc[k+1] - (adc[k] + frames[k]/device_fs)``. Zero for a contiguous stream; a
        dropped block shows as ``+frames/device_fs``. Empty on the blocking ring, which has no timestamps."""
        with self._lock:
            adc = list(self._adc)
        if len(adc) < 2:
            return np.zeros(0)
        t = np.array([a for a, _ in adc])
        n = np.array([m for _, m in adc], dtype=float)
        return t[1:] - (t[:-1] + n[:-1] / self.device_fs)

    def adc_gap_summary(self, min_s: float = 0.005, max_s: float = 1.0) -> tuple[int, float]:
        """``(count, largest)`` of this window's ADC-timestamp jumps between ``min_s`` and ``max_s`` (BACKLOG 2t), on a
        duplex station's callback stream: a block the card never delivered, flagged or not (s334). Jumps past ``max_s``
        are a reopened stream's new time base, not a lost block."""
        g = self.adc_gaps()
        g = g[(g >= min_s) & (g <= max_s)]
        return int(g.size), (float(g.max()) if g.size else 0.0)

    def close(self) -> None:
        with self._lock:
            self._active = False
            self._closed = True
            self._play_buf = None
        self._play_done.set()                 # release a player blocked on a stream being closed
        self._io_stop.set()
        if self._io.is_alive() and self._io is not threading.current_thread():
            self._io.join(STALL_CLOSE_BUDGET_S)
        for op in ("stop", "close"):
            try:
                getattr(self._stream, op)()
            except Exception:  # pragma: no cover - teardown best-effort
                pass

    def __enter__(self) -> "SoundCardStreamingCapture":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
