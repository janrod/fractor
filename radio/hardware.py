"""The real-hardware layer — sound card + rig control (PTT/CAT).

The only code in the project that touches an audio device or a serial port. It is
deliberately thin and its heavy dependencies are imported lazily, so importing
:mod:`radio` on a machine without a sound card or Hamlib still works — the sim and
the tests never need this module. On the operator's machine, the two real backends
(:class:`SoundDeviceAudio`, :class:`RigctlRig`) drive an actual radio; the mocks
(:class:`MockAudio`, :class:`MockRig`) stand in for automated tests and dry runs.

The pieces are intentionally small interfaces:

- :class:`AudioDevice` — ``play(audio, fs)`` / ``record(seconds, fs)``.
- :class:`Rig` — ``ptt(on)`` / ``set_frequency(hz)`` / ``set_mode(mode)``.
- :func:`run_transaction` — the transmit half of a contact: key up, play the TX
  audio, key down; then (for a loopback/echo test) record and hand the audio back.

A full two-radio contact is two of these run back to back on the two ends; the
sequencing, timeouts and half-duplex turnaround belong to the (future) ARQ layer,
not here.
"""

from __future__ import annotations

import enum
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

__all__ = [
    "AudioDevice",
    "Rig",
    "SoundDeviceAudio",
    "RigctlRig",
    "HamlibRig",
    "RigError",
    "MockAudio",
    "MockRig",
    "PreflightReport",
    "is_data_mode",
    "parse_mode_list",
    "PttRelease",
    "PttNotReleased",
    "TxArmError",
    "PttWatchdog",
    "release_ptt",
    "ptt_hazard_fields",
    "resample_rational",
    "run_transaction",
    "cross_play_record",
    "TwoCardLink",
    "find_devices",
    "PTT_RELEASE_BUDGET_S",
    "WATCHDOG_JOIN_BUDGET_S",
    "RIG_CLOSE_BUDGET_S",
    "TEARDOWN_BUDGET_S",
]

# --------------------------------------------------------------------------- #
# Teardown budgets (engineering_review_2026-09-05 R2, todo 0.2 / D-4).
#
# An operator pressing Stop on a possibly-keyed transmitter must not wait a minute
# for an answer, and the GUI's own grace is derived from these — so they are
# constants with one home, not literals scattered over three files.
#
# ``PTT_RELEASE_BUDGET_S`` is the hard deadline on :func:`release_ptt`: <=3 attempts
# and no attempt started that cannot finish inside it. 12.0 s is two full Hamlib
# retry budgets on the slowest rig prd_hamlib_rig.md names (FT-991: 2000 ms timeout,
# 3 retries = 6.0 s), i.e. one attempt that exhausts the backend plus a reconnect and
# a second. ``RIG_CLOSE_BUDGET_S`` covers :meth:`HamlibRig.close` — one bounded
# ``T 0`` + readback, then <=3 s waiting on the daemon's SIGTERM.
#
# ``WATCHDOG_JOIN_BUDGET_S`` is the term the original sum omitted (P1 1.16). The
# station's teardown is ``release_ptt`` -> ``PttWatchdog.close()`` -> ``HamlibRig.
# close()``, and the middle step joins the watchdog thread. With a trip in flight that
# thread is inside its own release, so the join runs to its ceiling and the worst path
# is 12.0 + 5.0 + 3.0 + 3.0 = 23.0 s — over the old 20.0 budget, which made the station
# print "teardown overran ... PTT MAY STILL BE KEYED" on exactly the path where a real
# hazard is most likely, and made the GUI escalate to SIGTERM mid-teardown and report
# ``terminated`` instead of ``clean``. Folding the join in (and bounding the watchdog's
# own release at ``RIG_CLOSE_BUDGET_S``, :meth:`PttWatchdog._run`) makes the arithmetic
# exact again. ``test_teardown_budget_covers_every_bounded_step_the_teardown_takes``
# derives the inequality from the code, so a new step without its term fails.
# --------------------------------------------------------------------------- #
PTT_RELEASE_BUDGET_S = 12.0
WATCHDOG_JOIN_BUDGET_S = 5.0
RIG_CLOSE_BUDGET_S = 6.0
TEARDOWN_BUDGET_S = (PTT_RELEASE_BUDGET_S + WATCHDOG_JOIN_BUDGET_S
                     + RIG_CLOSE_BUDGET_S + 2.0)                      # 25.0


def resample_rational(x: np.ndarray, fs_in: float, fs_out: float) -> np.ndarray:
    """Rational resample ``fs_in`` -> ``fs_out`` (reduced integer up/down).

    Identity when the two rates round to the same integer, so the common
    "card runs at the modem rate" case copies rather than filters. ``arq.phy``
    carries a byte-identical twin (``arq`` must not import ``radio`` — CLAUDE.md
    dependency direction); ``test_resample_rational_matches_the_hardware_resampler``
    pins the duplication.
    """
    if int(round(fs_in)) == int(round(fs_out)):
        return np.asarray(x, dtype=float)
    from math import gcd  # noqa: PLC0415
    from scipy.signal import resample_poly  # noqa: PLC0415

    a, b = int(round(fs_out)), int(round(fs_in))
    g = gcd(a, b)
    return resample_poly(np.asarray(x, dtype=float), a // g, b // g)


class AudioDevice:
    """Play/record real audio. Subclasses talk to hardware or a mock."""

    def play(self, audio: np.ndarray, fs: float) -> None:
        raise NotImplementedError

    def record(self, seconds: float, fs: float) -> np.ndarray:
        raise NotImplementedError


class Rig:
    """Rig control: PTT and (optionally) CAT frequency/mode."""

    def ptt(self, on: bool) -> None:
        raise NotImplementedError

    def set_frequency(self, hz: float) -> None:  # pragma: no cover - optional
        pass

    def set_mode(self, mode: str) -> None:  # pragma: no cover - optional
        pass


# --------------------------------------------------------------------------- #
# Real backends (lazy imports; only instantiated on the operator's machine).
# --------------------------------------------------------------------------- #
# PortAudio's CallbackFlags fields. The first four are real over/underruns; the fifth
# (priming_output) is normal stream start-up and must not count as one.
_XRUN_FLAGS = ("input_underflow", "input_overflow",
               "output_underflow", "output_overflow")
_STATUS_FLAGS = _XRUN_FLAGS + ("priming_output",)


#: How long past its audio a blocking ``sd.play`` / ``sd.rec`` may take before the card counts as stopped: the duplex
#: path's bound (``SoundCardStreamingCapture.play(timeout_s=audio_s + 5.0)``). sounddevice's ``wait()`` waits on the
#: stream's finished callback with no timeout, so a card that stops calling back (s450: a screen lock, AUHAL err 35)
#: blocked the station for ever after the PTT watchdog dropped the key (BACKLOG 2af, `prd_output_stall_2026-12-11.md`).
PLAY_STALL_MARGIN_S = 5.0


def _bounded_sd_wait(sd, audio_s: float, what: str, exc_type, *, clock=time.monotonic):
    """``sd.wait()`` with a bound of ``audio_s + PLAY_STALL_MARGIN_S``; raises ``exc_type`` past it.

    sounddevice's ``wait()`` is ``_last_callback.event.wait()`` with no timeout (0.5.6); this polls that event against
    the bound, then calls ``wait()`` to collect the status and close the stream as before. On a stall the stream is
    aborted from a daemon thread, never joined: an abort on a dead AUHAL stream may block as the wait did, and the
    caller's ``finally`` (the PTT release) must not wait on it. A stand-in without PortAudio's callback context
    (stack-sim's :mod:`stacksim.netsd`, a test stub) has no card to die and keeps its own ``wait()``, so a lockstep
    run, whose clock is not the wall's, is untouched (`prd_output_stall_2026-12-11.md` S4)."""
    ctx = getattr(sd, "_last_callback", None)
    event = getattr(ctx, "event", None)
    if event is None or not hasattr(event, "wait"):
        return sd.wait()
    bound = float(audio_s) + float(PLAY_STALL_MARGIN_S)
    deadline = clock() + bound
    while not event.wait(0.05):
        if clock() >= deadline:
            stream = getattr(ctx, "stream", None)

            def _abort():
                try:
                    stream.abort(ignore_errors=True)
                    stream.close(ignore_errors=True)
                except Exception:                # noqa: BLE001 -- best effort on a dead card
                    pass
            if stream is not None:
                threading.Thread(target=_abort, name="sd-abort", daemon=True).start()
            raise exc_type(f"{what} did not finish within {bound:.1f} s ({audio_s:.1f} s of audio): the sound card "
                           f"stopped calling back")
    return sd.wait()


@dataclass
class SoundDeviceAudio(AudioDevice):
    """A live sound card via the ``sounddevice`` (PortAudio) library.

    ``device`` selects the card (index or name substring); leave ``None`` for the
    system default. Blocking play/record keep the transmit and receive phases
    ordered against the PTT — a real contact is half-duplex.

    ``device_fs`` is the rate the *card* runs at. USB codecs (a Digirig's CM108,
    most cheap dongles) run 44.1/48 kHz and often will not open at the modem's
    8 kHz, so leave this at 48000 and the modem audio is resampled to/from it around
    each play/record (rational :func:`scipy.signal.resample_poly`, an integer ratio
    for 48k↔8k/4k). Set it to ``None`` to open the card at the modem rate directly
    (only if you know the card supports it). The resampling is transparent to the
    rest of the stack — the modem still speaks its own rate.
    """

    device: int | str | None = None
    device_fs: float | None = 48000.0
    last_status: object | None = field(default=None, init=False, repr=False)
    xruns: int = field(default=0, init=False, repr=False)
    # The open full-duplex streaming capture, when this card is one combined codec: play() must
    # transmit through it (streaming.duplex_output_for says why).
    _duplex: object | None = field(default=None, init=False, repr=False)
    # Timing of the most recent play (turnaround instrument): the duplex capture's own stamps, or
    # call/return instants around sd.play. Read by the station's `turn_timing` record.
    last_play: dict | None = field(default=None, init=False, repr=False)

    def _note(self, status: object | None) -> None:
        """Record what ``sd.wait()`` said about the call that just finished (todo 0.5).

        PortAudio hands the stream's accumulated ``CallbackFlags`` back from
        ``sd.wait()``; the code used to discard it, so a capture that dropped samples
        looked exactly like a clean one and a failed decode had no attributable cause
        (engineering_review_2026-09-05). ``xruns`` counts the *calls* that flagged."""
        self.last_status = status
        if any(bool(getattr(status, n, False)) for n in _XRUN_FLAGS):
            self.xruns += 1

    def status_dict(self) -> dict[str, bool]:
        """The flags PortAudio raised during the last play/record — ``{}`` when clean.

        Read the contract narrowly: a set flag means **at least one over/underrun of
        kind K somewhere in this call — never a count and never a position**.
        PortAudio OR-accumulates the per-callback flags over the whole stream, so one
        dropped block and four hundred are indistinguishable here. It is a
        cause-attribution hint for a failed decode, not a quality metric.

        Uses ``getattr`` on the flag names rather than importing ``CallbackFlags``, so
        it is testable with a stub on a host that has no PortAudio."""
        st = self.last_status
        if not st:
            return {}
        return {n: True for n in _STATUS_FLAGS if bool(getattr(st, n, False))}

    def _sd(self):
        try:
            import sounddevice as sd  # noqa: PLC0415 - optional heavy dep
        except Exception as exc:  # pragma: no cover - hardware-only path
            raise RuntimeError(
                "sounddevice is not installed; `pip install sounddevice` on the "
                "radio host (needs PortAudio)"
            ) from exc
        if self.device is not None:
            sd.default.device = self.device
        return sd

    @staticmethod
    def _resample(x: np.ndarray, fs_in: float, fs_out: float) -> np.ndarray:
        """Rational resample fs_in -> fs_out. Delegates to :func:`resample_rational`,
        which is the module-level home now that the mocks need it too."""
        return resample_rational(x, fs_in, fs_out)

    @staticmethod
    def list_devices() -> str:  # pragma: no cover - hardware-only path
        """Human-readable table of audio devices (to find the Digirig's index)."""
        import sounddevice as sd  # noqa: PLC0415

        return str(sd.query_devices())

    def streaming_capture(self, fs: float):  # pragma: no cover - hardware-only path
        """The persistent ring capture on THIS card's input — the station's streaming receive.

        Same device spec (index, ``[in, out]`` pair or name) and the same card rate as
        :meth:`record`, so ``--legacy-rx`` A/Bs capture the identical input; one mono channel,
        as :meth:`record` opens. The caller owns it for the session and must ``close()`` it.

        A combined codec (input and output one device) gets a full-duplex capture, and
        :meth:`play` then transmits through it: a second PortAudio stream on that device stops
        the capture after one block (``streaming.duplex_output_for``).
        """
        import sounddevice as sd  # noqa: PLC0415

        from .streaming import SoundCardStreamingCapture, duplex_output_for  # noqa: PLC0415

        out = duplex_output_for(self.device, sd)
        cap = SoundCardStreamingCapture(self.device, fs=fs, device_fs=self.device_fs, channels=1,
                                        sd_module=sd, duplex_out_device=out)
        self._duplex = cap if out is not None else None
        return cap

    def play(self, audio: np.ndarray, fs: float) -> None:
        rate = self.device_fs or fs
        out = self._resample(audio, fs, rate)
        cap = self._duplex
        if cap is not None and not getattr(cap, "closed", False):
            cap.play(out, timeout_s=out.size / rate + 5.0)
            self.last_play = dict(getattr(cap, "last_play", None) or {}, path="duplex")
            flags = cap.play_status()
            if flags:
                from types import SimpleNamespace  # noqa: PLC0415
                self._note(SimpleNamespace(**flags))
            else:
                self._note(None)
            return
        sd = self._sd()  # pragma: no cover - hardware-only path
        t_call = time.monotonic()
        sd.play(np.asarray(out, dtype=np.float32), int(round(rate)))
        from .streaming import PlaybackStalled  # noqa: PLC0415
        st = _bounded_sd_wait(sd, out.size / rate, "sd.play", PlaybackStalled)
        self._note(st)
        # The output underrun flag, as the duplex path's ``out_xruns`` (BACKLOG 2t: the IC-7300's playback, on this path,
        # was uncounted, so a slip could not be placed on the sending or the receiving side). A flag, not a count.
        self.last_play = {"path": "sd.play", "call_mono": round(t_call, 4),
                          "returned_mono": round(time.monotonic(), 4),
                          "audio_s": round(out.size / rate, 4),
                          "out_xruns": int(bool(getattr(st, "output_underflow", False)))}

    def record(self, seconds: float, fs: float) -> np.ndarray:  # pragma: no cover
        sd = self._sd()
        rate = self.device_fs or fs
        n = int(round(seconds * rate))
        rec = sd.rec(n, samplerate=int(round(rate)), channels=1, dtype="float32")
        from .streaming import SoundCardDead  # noqa: PLC0415
        self._note(_bounded_sd_wait(sd, n / rate, "sd.rec", SoundCardDead))
        return self._resample(np.asarray(rec, dtype=float).ravel(), rate, fs)

    def play_record(self, audio: np.ndarray, fs: float) -> np.ndarray:  # pragma: no cover
        """Play and record on this device *simultaneously* (PortAudio ``playrec``).

        For the single-Digirig self-loop tone check: the tone goes out RIG_AFOUT and
        comes back in RIG_AFIN on the same card at the same instant. Returns the
        recording (same length as ``audio``), resampled back to the modem rate.
        """
        sd = self._sd()
        rate = self.device_fs or fs
        out = self._resample(audio, fs, rate)
        rec = sd.playrec(np.asarray(out, dtype=np.float32).reshape(-1, 1),
                         samplerate=int(round(rate)), channels=1, dtype="float32")
        from .streaming import PlaybackStalled  # noqa: PLC0415
        self._note(_bounded_sd_wait(sd, out.size / rate, "sd.playrec", PlaybackStalled))
        return self._resample(np.asarray(rec, dtype=float).ravel(), rate, fs)


@dataclass
class RigctlRig(Rig):
    """Rig control by shelling out to Hamlib's ``rigctl``.

    ``model`` is the Hamlib rig id (e.g. FTX-1F / a Yaesu CAT id; the TX-500 via a
    Digirig is a Kenwood-like id), ``device`` the serial port. PTT is ``T 1/0``;
    frequency ``F <hz>``; mode ``M <mode> <passband>``. If the radio has no CAT PTT,
    point ``ptt_device``/hardware PTT at the Digirig instead — same interface.
    """

    model: str
    device: str
    passband_hz: int = 0
    rigctl: str = "rigctl"

    def _run(self, *args: str) -> str:  # pragma: no cover - hardware-only path
        cmd = [self.rigctl, "-m", self.model, "-r", self.device, *args]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        if out.returncode != 0:
            raise RuntimeError(f"rigctl failed: {' '.join(cmd)}\n{out.stderr}")
        return out.stdout

    def ptt(self, on: bool) -> None:  # pragma: no cover - hardware-only path
        self._run("T", "1" if on else "0")

    def set_frequency(self, hz: float) -> None:  # pragma: no cover
        self._run("F", str(int(round(hz))))

    def set_mode(self, mode: str) -> None:  # pragma: no cover
        self._run("M", mode, str(self.passband_hz))


# --------------------------------------------------------------------------- #
# The unified Hamlib rig: one class for all 312 models, over a station-owned
# rigctld daemon (docs/design.md §5.1, docs/reference/prd_hamlib_rig.md).
# --------------------------------------------------------------------------- #
class RigError(RuntimeError):
    """A rig-control command failed — rigctld returned a nonzero RPRT, the daemon
    would not start, or the transport died mid-session. Callers fail *closed*:
    the station stops transmitting and surfaces this rather than keying blind."""


class HamlibTooOld(RigError):
    """The installed Hamlib predates the configured rig model (:data:`MIN_HAMLIB`): refused before rigctld starts or
    the radio's port opens, so a station reports it as a start refusal (``*** REFUSED``, exit 2), never a traceback
    (A6 on linux-box, 2026-12-16: Ubuntu 24.04's 4.5.5 reached the operator as a 24-line traceback)."""


class PttRelease(enum.Enum):
    """How much the code actually knows about the state of the transmitter.

    The distinction R2 says the old code could not make: ``ptt(False)`` returning
    without an exception is not evidence the rig un-keyed, and a rig with no PTT
    readback can never supply that evidence at all. Three verdicts, three different
    operator consequences:

    - ``CONFIRMED`` — the rig's own ``get_ptt`` read back an explicit *off*.
    - ``ASSUMED``  — the un-key command completed cleanly but nothing could read the
      state back (``SerialPttRig``/``VoxRig``/``CatRig`` have no readback). The honest
      verdict for a wiring that cannot produce evidence; not a failure.
    - ``UNVERIFIED`` — the command failed, or the rig answered and said *still keyed*.
      This is a hazard: the transmitter may be latched.
    """

    CONFIRMED = "confirmed"
    ASSUMED = "assumed"
    UNVERIFIED = "unverified"


class PttNotReleased(RuntimeError):
    """PTT release came back ``UNVERIFIED`` — the transmitter may still be keyed.

    Raised by :func:`run_transaction` *after* the hazard banner, so the station stops
    rather than looping into another key-down over a possibly-latched transmitter
    (todo 0.2; exit code 3 at the station)."""


class TxArmError(RuntimeError):
    """A key-up was refused because the PTT watchdog has tripped and latched.

    The latch is deliberate: a watchdog trip means a key-down ran past its bound with
    the main thread unable to stop it, and the next thing to do is *not* transmit again
    (todo 0.4; exit code 4 at the station). Cleared only by
    :meth:`PttWatchdog.rearm`."""


_RPRT = re.compile(rb"RPRT (-?\d+)\n")


def _recv_until_rprt(sock, timeout_s: float, *, max_bytes: int = 0) -> bytes:
    """Read one extended-protocol reply off ``sock``, up to and including its ``RPRT n``.

    Extended mode always terminates with ``RPRT n``, so the read is deterministic —
    completion never depends on a timing guess. Factored out because the same loop had
    three copies (:meth:`HamlibRig._send`, :meth:`HamlibRig._mode_list` and, as of P1
    1.14, the out-of-band path); a fourth was how a divergence would arrive on the one
    transport the un-key path depends on.

    ``sock`` is passed in and never read off ``self``: that is the property 1.14 is
    about. A command must not be able to send on one socket and read from another,
    which is exactly what happened when the watchdog thread reconnected
    :attr:`HamlibRig._sock` while the main thread was mid-``_send``.

    ``max_bytes`` (0 = unbounded) caps a reply that never terminates — ``\\dump_caps``
    is ~10 kB and a runaway one must not be read forever.
    """
    sock.settimeout(timeout_s)
    buf = b""
    while not _RPRT.search(buf):
        if max_bytes and len(buf) >= max_bytes:
            break
        chunk = sock.recv(4096)
        if not chunk:
            raise RigError("rigctld closed the connection")
        buf += chunk
    return buf


def _read_rprt(sock, timeout_s: float) -> tuple[int, dict[str, str]]:
    """One extended-protocol reply -> (RPRT code, labelled fields).

    The labelled fields are rigctld's ``Key: value`` lines (``Frequency``, ``Mode``,
    ``PTT``, …); the ``RPRT`` line itself is the frame terminator, not a field."""
    buf = _recv_until_rprt(sock, timeout_s)
    code = int(_RPRT.search(buf).group(1))          # type: ignore[union-attr]
    fields: dict[str, str] = {}
    for line in buf.decode(errors="replace").splitlines():
        if line.startswith("RPRT"):
            continue
        if ": " in line:
            k, v = line.split(": ", 1)
            fields[k.strip()] = v.strip()
        elif line.strip():
            # A bare value line. `l SWR` answers with the echo `get_level: SWR`
            # and then the reading on its own line, so a labelled-fields-only
            # parser returns nothing for every meter on the rig. Kept under a
            # reserved key so no real field name can collide with it.
            fields["_value"] = line.strip()
    return code, fields


# --------------------------------------------------------------------------- #
# Preflight — what the station checks before it is allowed to key (todo 0.8).
#
# The 2026-08-28 field day is the finding: an IC-7300 left in voice USB modulates
# from the MIC jack, so 17 s of USB audio keyed 17 s of silence and the station
# reported a healthy session. The old check was a *warning* on a substring test,
# and a warning nobody is standing next to is not a check. These three functions
# and :class:`PreflightReport` are the classifier; the station owns the policy
# (which problems block, which flags excuse them).
# --------------------------------------------------------------------------- #
def is_data_mode(mode: str | None) -> bool:
    """Is ``mode`` one in which USB/line audio reaches the modulator?

    Three defects in the rule this replaces (``any(k in mode for k in ("PKT",
    "RTTY", "DATA"))``), measured against ``rigctl -m {3073,1035,2014,1} --dump-caps``:

    - ``"DATA"`` is dead — no Hamlib canonical mode string contains it, so that
      third of the test could never fire.
    - ``FM-D`` / ``AM-D`` failed it and were reported as voice modes. The ``-D``
      suffix *is* the data variant. (The IC-7300's front-panel "USB-D" is Hamlib's
      ``PKTUSB``; no rig advertises a literal ``USB-D``.)
    - ``RTTY`` / ``RTTYR`` were accepted. They are **rig-generated FSK** — line
      audio does not reach the modulator in them — so a rig sitting in RTTY would
      pass this gate and key an unmodulated carrier, the exact 17-s-of-silence
      class the gate exists to catch. And because every rig above advertises
      RTTY, counting it made the "this rig has no data mode" branch (the TX-500 /
      TS-2000 false-positive guard) unreachable, and made the advice line name
      RTTY as the mode to set. Final review of the 2026-09-05 P0 batch, must-fix 1.

    Substring matching is also wrong in the other direction (``"PKT" in mode``
    would accept anything containing it anywhere), so the test is anchored.
    """
    if not mode:
        return False
    m = mode.strip().upper()
    return m.startswith(("PKT", "DIGI")) or m.endswith("-D")


def parse_mode_list(dump_caps_text: str) -> tuple[str, ...]:
    """The rig's advertised modes, out of a Hamlib ``\\dump_caps`` dump.

    The dump repeats ``Mode list:`` once per VFO/passband block, so the tokens are
    unioned in first-seen order. An empty result means the dump carried no mode
    list at all — the caller treats that as "caps unreadable", not as "no modes".
    """
    seen: list[str] = []
    for line in dump_caps_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("Mode list:"):
            continue
        for tok in stripped.split(":", 1)[1].split():
            if tok not in seen:
                seen.append(tok)
    return tuple(seen)


@dataclass(frozen=True)
class PreflightReport:
    """What one bring-up check found — the facts, plus a verdict per problem code.

    Returned by every ``preflight()`` in the project (``HamlibRig``, the station's
    ``CatRig``, ``MockRig``) *in addition to* the lines it prints, so the station can
    gate on it and write it to the forensic log. Nothing here decides whether to
    transmit: ``problems`` is a list of codes and the station's ``_preflight_block``
    maps them to policy (todo 0.8).

    The five codes, in the order they are tested — order matters because a dead CAT
    link masquerades as a voice mode (``mode`` reads ``"?"``):

    ``cat-dead``      the transport itself failed (exception, nonzero ``rigctl``,
                      empty readback). Every later check is meaningless.
    ``no-freq``       the transport answered but the rig did not.
    ``already-keyed`` PTT read *on* before the station keyed anything, and one
                      un-key attempt did not clear it — an orphaned daemon or a
                      latched transmitter.
    ``mode-mismatch`` ``--set-mode`` was asked for and the readback disagrees after
                      one retry, i.e. the set silently failed.
    ``voice-mode``    the rig is not in a data mode *and* it advertises data modes
                      to switch to (or its caps could not be read at all).

    ``notes`` carry the same facts when they are not faults — a rig with no data
    mode at all (TX-500, TS-2000) is a note, not a problem, and that distinction is
    the whole false-positive guard the capability step exists for.
    """

    freq_hz: int | None = None
    mode: str | None = None
    ptt_on: bool | None = None
    data_modes: tuple[str, ...] | None = None
    problems: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


#: Hamlib's AGC enum value for SLOW (``RIG_AGC_SLOW``; 0 off, 1 superfast, 2 fast, 3 slow, 5 medium, 6 auto).
HAMLIB_AGC_SLOW = 3


def _agc_note(report: "PreflightReport", agc: float | None) -> "PreflightReport":
    """Note (never block) a receiver left on slow AGC (S-agc, owner 2026-10-19, `s_agc_2026-10-19.md`).

    Measured on the IC-7300: with SLOW AGC the coherent SNR report runs 4-10 dB high on a burst that follows a
    loud one (the gap before it sits under the recovering AGC), and it selected rung 15 where the path did not
    carry it; with FAST it was right to within 0.4 dB. MEDIUM was not measured, so it is not noted.
    """
    if agc is None or int(round(float(agc))) != HAMLIB_AGC_SLOW:
        return report
    print("  !! AGC is SLOW: the SNR this station reports can run 4-10 dB high right after a loud burst "
          "(s_agc_2026-10-19.md). Set the rig's AGC to FAST for data modes.", flush=True)
    from dataclasses import replace as _replace  # noqa: PLC0415
    return _replace(report, notes=tuple(report.notes) + ("agc-slow",))


def _classify_preflight(*, cat_error: str | None = None,
                        freq_hz: int | None = None,
                        mode: str | None = None,
                        ptt_first: bool | None = None,
                        ptt_after_clear: bool | None = None,
                        want_mode: str | None = None,
                        data_modes: tuple[str, ...] | None = None,
                        echo: bool = True,
                        freq_hint: str = "--rig-port/--rig-baud") -> PreflightReport:
    """Turn the facts one preflight read off a rig into a :class:`PreflightReport`.

    Shared by ``HamlibRig.preflight``, the station's ``CatRig.preflight`` and
    ``MockRig.preflight`` so the ordering (and the operator-facing wording) cannot
    drift between the three paths — the drift is what let a dead CAT link report
    itself as a voice mode. The caller gathers the facts, including the one un-key
    attempt and the one ``set_mode`` retry; this decides what they mean and prints
    exactly the lines the station printed before, plus the new detail.
    """
    def say(text: str) -> None:
        if echo:
            print(text, flush=True)

    if cat_error is not None:
        say(f"*** CAT preflight failed: {cat_error} ***")
        return PreflightReport(problems=("cat-dead",))
    if freq_hz is None:
        say(f"*** CAT preflight: no frequency readback — check {freq_hint} ***")
        return PreflightReport(mode=mode, ptt_on=ptt_first, data_modes=data_modes,
                               problems=("no-freq",))

    say(f"CAT preflight: {freq_hz / 1e6:.4f} MHz, mode {mode}")
    problems: list[str] = []
    notes: list[str] = []

    if ptt_first:
        if ptt_after_clear:
            problems.append("already-keyed")
            say("*** PTT reads KEYED before this station transmitted, and one un-key "
                "attempt did not clear it — another process (an orphaned rigctld?) or "
                "a latched transmitter. Un-key the radio before starting. ***")
        else:
            notes.append("ptt-was-keyed")
            say("*** NOTE: PTT read keyed at bring-up; one un-key attempt cleared it "
                "(an orphaned daemon or a previous run's teardown). ***")

    if want_mode and mode and mode.strip().upper() != want_mode.strip().upper():
        problems.append("mode-mismatch")
        say(f"*** --set-mode {want_mode} did not take: the rig reads {mode} after a "
            f"retry. The set failed silently — check the CAT link and the model. ***")

    if not is_data_mode(mode):
        if data_modes is None:
            problems.append("voice-mode")
            say(f"*** WARNING: mode {mode} is a VOICE mode — USB/line audio may not "
                f"reach the modulator (IC-7300 needs USB-D = PKTUSB), and this rig's "
                f"capabilities could not be read to check whether it has a data mode. "
                f"Fix it on the front panel, or pass --allow-voice-mode. ***")
        elif data_modes:
            problems.append("voice-mode")
            say(f"*** WARNING: mode {mode} is a VOICE mode — USB/line audio may not "
                f"reach the modulator (IC-7300 needs USB-D = PKTUSB). This rig offers "
                f"{' '.join(data_modes)}: pass --set-mode {data_modes[0]} or fix it on "
                f"the front panel. ***")
        else:
            notes.append("no-data-mode")
            say(f"*** NOTE: mode {mode} is not a data mode, but this rig advertises no "
                f"data mode at all (TX-500/TS-2000 class) — audio routing is the "
                f"operator's to verify. ***")

    ptt_on = ptt_after_clear if ptt_after_clear is not None else ptt_first
    return PreflightReport(freq_hz=freq_hz, mode=mode, ptt_on=ptt_on,
                           data_modes=data_modes, problems=tuple(problems),
                           notes=tuple(notes))


# Caps are a property of the backend, not of the session, and ``serve()`` re-runs
# preflight every session by design — so the ~10 kB dump is read once per process.
# Only successful reads are cached: a failure is itself a fault signal and is worth
# re-testing on the next bring-up.
_MODE_LIST_CACHE: dict[str, tuple[str, ...]] = {}

#: Models whose Hamlib number belonged to another radio before a release: the first release that has the model under
#: that number. 1051 was the Guohe Q900 through 4.6.x and is the FTX-1 from 4.7.0 (``HamlibRig._check_hamlib_has_model``).
MIN_HAMLIB: dict[str, tuple[int, ...]] = {"1051": (4, 7)}
_HAMLIB_VERSIONS: dict[str, tuple[int, ...] | None] = {}


def _hamlib_version_of(rigctld: str) -> tuple[int, ...] | None:
    """(4, 6, 5) from ``rigctld --version`` ("rigctld Hamlib 4.6.5 ..."), cached per binary; ``None`` if unreadable."""
    if rigctld in _HAMLIB_VERSIONS:
        return _HAMLIB_VERSIONS[rigctld]
    ver = None
    try:
        out = subprocess.run([rigctld, "--version"], capture_output=True, text=True, timeout=5).stdout
        m = re.search(r"Hamlib\s+(\d+(?:\.\d+)+)", out or "")
        if m:
            ver = tuple(int(x) for x in m.group(1).split("."))
    except Exception:  # noqa: BLE001 -- unreadable is "unknown", never a failure
        ver = None
    _HAMLIB_VERSIONS[rigctld] = ver
    return ver


#: The preflight's AGC read waits this long for Hamlib's own verdict (``HamlibRig._read_agc``): past rigctld's retries
#: on a rig that ignores the read (4 tries ~2.1 s apart under Hamlib 4.6.5's IC-7300 backend, 2026-12-14).
AGC_READ_BOUND_S = 12.0
#: How long :meth:`HamlibRig.start` waits for the PTT guard's ready line: a packaged app's guard is the frozen binary
#: starting again (~1 s on the bench machines), a plain ``python -m`` one ~0.1 s.
GUARD_READY_S = 10.0
#: Rig models whose AGC read went unanswered in this process: the note is skipped for them from then on.
_AGC_SILENT: set[str] = set()


# Per-model rigctld `--set-conf` defaults (Hamlib model number -> "PARM=VAL[,...]"). A HamlibRig
# with `set_conf=None` uses its model's entry; `set_conf=""` runs rigctld with none; any other value
# replaces the entry. Each entry must name its evidence.
#
# 1051 (Yaesu FTX-1): post_write_delay=0. Hamlib's FTX-1 backend ships a 50 ms delay after every
# command, and that delay was most of the FTX-1F's CAT latency. Owner-approved keyed soak,
# 2026-09-14: FTX-1F at 5 W (the radio's maximum is 6 W) into a dummy load, through the station's
# production path (HamlibRig with the cache off, PttWatchdog, duplex audio).
#   - post_write_delay=0: 200/200 cycles clean. Every key read back ON from the radio, every release
#     CONFIRMED, every readback after release OFF; no CAT error, no watchdog trip.
#   - default delay: 50/50 clean.
#   - `T 1` 162 -> 61 ms; release (`T 0` + verified readback) 269 -> 122 ms.
#   - ~/fractor-bench-data/2026-09-14_ftx1f_keyed_cat_soak/, docs/bench_results/ws2_on_air_2026-09-14.md
RIGCTLD_CONF_DEFAULTS: dict[str, str] = {
    "1051": "post_write_delay=0",
}


@dataclass
class HamlibRig(Rig):
    """Unified rig control over a station-owned ``rigctld`` — every major radio,
    every PTT wiring, one interface.

    Why a class and not the per-command :class:`RigctlRig`: "copy what the
    incumbents do" (CLAUDE.md) — WSJT-X/fldigi/Pat/JS8Call all hold the CAT port
    open through a persistent handle. Per-command ``rigctl`` re-opens the serial
    port on every key (~50–100 ms), twice per half-duplex cycle, and CI-V radios
    dislike constant re-opens. ``design.md`` §5.1 already names this path.

    PTT wirings, selected by ``ptt_type`` — this is the axis that varies across the
    incumbents' radios:

    - ``"RIG"``  — CAT PTT (IC-7300, FT-991, …), the field-proven default.
    - ``"RTS"`` / ``"DTR"`` — hardware PTT on a modem line **with CAT freq/mode
      readback still live on the same port**: the common Digirig config (FT-891,
      IC-705) that neither :class:`RigctlRig`/``CatRig`` (readback, no hw PTT) nor
      the raw-serial ``SerialPttRig`` (hw PTT, no readback) could express.
    - ``"CM108"`` — PTT on the sound-chip GPIO.

    ``civaddr`` sets an Icom CI-V address (Icom-only; needed off-default or with two
    Icoms). ``set_mode_on_start`` puts the rig in a data mode (e.g. ``"PKTUSB"``) at
    bring-up so USB/line audio reaches the modulator — the load-bearing IC-7300
    USB-D lesson (``field_campaign_v03.md``) the station previously could not set,
    leaving it as front-panel procedure at both ends.

    **Safety contract (T2/E1 invariant — the transmitter must never latch keyed).**
    The daemon runs in its own session (``start_new_session=True``) so a terminal
    Ctrl-C does not race it: the station's signal/atexit handler drops PTT over the
    live socket *first* and only then stops the daemon (:meth:`close`). Every
    *catchable* exit therefore un-keys before teardown.

    Hard death — **guarded since 2026-10-18**: an uncatchable ``kill -9`` of the station orphans
    the daemon, which kept the port open and the rig keyed (measured on two Icoms,
    ``o1_kill9_ptt_latch_2026-10-17.md``). With ``ptt_guard=True`` a separate process
    (``radio/ptt_guard.py``) sends ``T 0`` and stops the daemon when the station dies; the
    text below is the reasoning that held before it. Because
    the *daemon* (not the station) now holds the serial port, this latches PTT for
    RTS/DTR too, not just CAT — a persistent daemon removes the "the line drops when
    the station dies" property that raw-serial :class:`SerialPttRig` has. So for an
    unattended CAT-dead radio where hard-kill safety dominates, prefer
    ``SerialPttRig``. Mitigations here: the runbook rule ("never ``kill -9`` a keyed
    station"), the rig's own TX timeout, and — future — a PTT watchdog
    (``prd_hamlib_rig.md`` §3.2)."""

    model: str
    device: str
    baud: int | None = None
    ptt_type: str = "RIG"
    ptt_device: str | None = None
    civaddr: int | None = None
    set_mode_on_start: str | None = None
    passband_hz: int = 0
    rigctld: str = "rigctld"
    connect_timeout_s: float = 6.0
    op_timeout_s: float = 3.0
    unkey_timeout_s: float = 6.0
    # rigctld `--set-conf`: None = the model's RIGCTLD_CONF_DEFAULTS entry, "" = none, else this value.
    set_conf: str | None = None
    # The PTT guard (`radio/ptt_guard.py`, owner gate 2026-10-18): a process beside rigctld that sends
    # `T 0` and stops the daemon if this station dies without closing the rig (a `kill -9` latched
    # CAT PTT on two Icoms, `o1_kill9_ptt_latch_2026-10-17.md`). Its log: `guard_log_path`.
    ptt_guard: bool = True
    _guard: subprocess.Popen | None = field(default=None, init=False, repr=False)
    guard_log_path: str | None = field(default=None, init=False, repr=False)
    _proc: subprocess.Popen | None = field(default=None, init=False, repr=False)
    _sock: socket.socket | None = field(default=None, init=False, repr=False)
    _tcp_port: int = field(default=0, init=False, repr=False)
    _stderr: object = field(default=None, init=False, repr=False)
    _poisoned: bool = field(default=False, init=False, repr=False)
    unkey_verified: bool | None = field(default=None, init=False, repr=False)
    # Last KNOWN transmitter state, from this rig's own commands and readbacks: "keyed" once any
    # `T 1` has been sent (even one that failed -- it may have reached the radio), and
    # "unkeyed_verified" only when a readback said PTT off. `closed` is set by close(), after
    # which no command from this process can reach the radio. Together they are the evidence
    # release_ptt uses on a closed rig instead of retrying over a dead transport.
    closed: bool = field(default=False, init=False, repr=False)
    _key_state: str = field(default="unknown", init=False, repr=False)
    # Whether a PTT readback reaches the RADIO. rigctld (Hamlib 4.x) caches get_ptt for 500 ms
    # by default, and it stores what set_ptt just wrote, so a readback taken right after `T 0`
    # echoes the daemon's own memory without touching the serial port. Traced 2026-09-14 on
    # Hamlib 4.7.2: with the default cache, `t` answered in 0.1 ms on both radios. After a
    # runtime `\set_cache 0` it wrote `TX;` (FTX-1F, 50-60 ms) and CI-V `1C 00` (IC-7300, ~3 ms).
    # The `-C cache_timeout=0` start option did NOT disable it. False until `_disable_cache()`
    # succeeds; while False a readback is not evidence (release_ptt reports ASSUMED).
    ptt_readback_fresh: bool = field(default=False, init=False, repr=False)
    _cache_code: int | None = field(default=None, init=False, repr=False)   # the start handshake's RPRT

    def __post_init__(self) -> None:
        self.rigctld = shutil.which("rigctld") or self.rigctld

    # -- the announced daemon address (the operator's manual recovery route) -- #
    @property
    def daemon_pid(self) -> int | None:
        """PID of the rigctld this rig owns, or ``None``. Announced by the station so
        a supervisor that had to force-kill it can reap the orphan, and so the printed
        ``rigctl -m 2 -r 127.0.0.1:<port> T 0`` recovery command is runnable (D-3)."""
        proc = self._proc
        return None if proc is None else proc.pid

    @property
    def daemon_port(self) -> int | None:
        """The loopback TCP port rigctld is listening on, or ``None``."""
        return self._tcp_port or None

    # -- daemon lifecycle ---------------------------------------------------- #
    def _spawn_argv(self, tcp_port: int) -> list[str]:
        argv = [self.rigctld, "-m", str(self.model), "-r", self.device,
                "-t", str(tcp_port), "-T", self.LISTEN_ADDR]   # loopback only: no LAN host can key the rig
        if self.baud:
            argv += ["-s", str(self.baud)]
        if self.ptt_type and self.ptt_type.upper() != "RIG":
            argv += ["-P", self.ptt_type.upper(), "-p", self.ptt_device or self.device]
        if self.civaddr is not None:
            argv += ["-c", str(self.civaddr)]
        conf = self.effective_conf
        if conf:
            argv += ["-C", conf]
        return argv

    @property
    def effective_conf(self) -> str | None:
        """The rigctld ``--set-conf`` this rig runs with (``None`` = none); see RIGCTLD_CONF_DEFAULTS."""
        if self.set_conf is None:
            return RIGCTLD_CONF_DEFAULTS.get(str(self.model))
        return self.set_conf or None

    #: rigctld launches per start(): a launch whose port another app took first exits rc=1 at once.
    START_ATTEMPTS = 3

    #: The one address the station's rigctld listens on and every client connects to: the IPv4 loopback.
    LISTEN_ADDR = "127.0.0.1"

    @staticmethod
    def _free_tcp_port() -> int:
        """A TCP port rigctld can listen on, probed on :attr:`LISTEN_ADDR`, the address rigctld binds (``-T``).

        rigctld binds the address it is given and nothing wider, so the bind and every connect name the same
        socket address. Before 2026-12-14 it bound its default, the IPv6 wildcard: reachable from the LAN (any
        host could send it ``T 1``), and beside another app's listener on ``127.0.0.1`` at the same port the
        station's connect reached that app, which closed it (1 of 1500 Dummy starts on the laptop, a VS Code
        helper's and Claude Code's listeners; one stack-sim session lost). Now such a port makes rigctld's own
        bind fail and :meth:`start` retries on a fresh port, as it does for a port another app took between this
        probe and the bind (2ae, 4 of 960 on the Mac mini, 2026-12-10)."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((HamlibRig.LISTEN_ADDR, 0))
            return probe.getsockname()[1]

    def start(self) -> None:
        """Spawn and own rigctld, connect, and (if asked) set the data mode.

        Raises :class:`RigError` on any failure and leaves no daemon behind — a
        half-started rig must not linger holding the port for the next session."""
        import tempfile

        self._check_hamlib_has_model()
        for attempt in range(1, self.START_ATTEMPTS + 1):
            self._tcp_port = self._free_tcp_port()   # a free port so serve()'s re-entry never collides
            self._stderr = tempfile.TemporaryFile()   # diagnostics without a fillable pipe
            try:
                self._proc = subprocess.Popen(
                    self._spawn_argv(self._tcp_port), start_new_session=True,
                    stdout=subprocess.DEVNULL, stderr=self._stderr)
            except OSError as e:
                raise RigError(f"could not launch rigctld ({self.rigctld!r}): {e}") from e
            deadline = time.monotonic() + self.connect_timeout_s
            exited = False
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
                    exited = True
                    break
                try:
                    self._sock = socket.create_connection((self.LISTEN_ADDR, self._tcp_port),
                                                          timeout=0.5)
                    break
                except OSError:
                    time.sleep(0.1)
            if not exited:
                if self._sock is None:
                    break                            # never accepted: raised below
                self._cache_code = self._handshake()
                if self._cache_code is not None and self._proc.poll() is None:
                    break
                # The connect reached a listener that is not this rigctld: another app's on the same
                # loopback port, accepted before rigctld's own bind failed (2026-12-14). Stop the launch
                # and try a fresh port, as for a launch that exited.
                self._drop_socket()
                self._end_launch()
            # The port can still be taken between the probe and rigctld's own bind (another
            # app's outgoing connection draws it as its ephemeral port, or listens on it); a fresh
            # port is the cure. A misconfiguration exits every time and raises after the last attempt.
            if attempt == self.START_ATTEMPTS:
                err = self._read_stderr()
                raise RigError(f"rigctld exited on start (rc={self._proc.returncode}, "
                               f"{attempt} attempts): {err}{self._unknown_model_hint(err)}")
        if self._sock is None:
            self._kill_daemon()
            raise RigError(f"rigctld did not accept a connection within "
                           f"{self.connect_timeout_s:.0f}s: {self._read_stderr()}")
        # One value stopped doing two jobs (R2): 0.5 s is a sane *connect* poll while
        # the daemon is still starting, and a hopeless *operation* timeout afterwards
        # — a CI-V un-key at 9600 baud, a loaded Pi or a rig mid-retry overruns it and
        # the RigError propagated out of run_transaction's finally with the rig keyed.
        self._sock.settimeout(self.op_timeout_s)
        self._poisoned = False
        self.unkey_verified = None
        self.closed = False
        self._key_state = "unknown"          # a radio can come up keyed from a previous session
        self.ptt_readback_fresh = self._cache_code == 0   # the handshake was _disable_cache's command
        if self.ptt_guard:
            self._start_guard()
        if self.set_mode_on_start:
            try:
                self.set_mode(self.set_mode_on_start)
            except Exception:
                # A half-started rig must leave nothing behind. close() rather than
                # _kill_daemon() — the rig may have come up keyed from a previous
                # session, and un-keying needs the daemon that still holds the port.
                self.close()
                raise

    def _check_hamlib_has_model(self) -> None:
        """Refuse, before anything reaches the radio's port, a model the installed Hamlib numbers as another radio.

        Hamlib reuses model numbers across releases: Ubuntu 26.04's Hamlib 4.6.5 lists 1051 as the Guohe Q900, which
        4.7.0 moved to make 1051 the FTX-1 (A6, 2026-12-14, ``packaging_a6_hamlib465_gatekeeper_2026-12-14.md``). Started
        there for an FTX-1F, rigctld comes up without complaint and drives the radio with another radio's backend, so
        :meth:`_unknown_model_hint` never fires. :data:`MIN_HAMLIB` names the release each such model needs; a
        version that cannot be read proceeds (the check is a guard, never a second failure)."""
        need = MIN_HAMLIB.get(str(self.model))
        if need is None:
            return
        ver = _hamlib_version_of(self.rigctld)
        if ver and ver < need:
            have, want = ".".join(map(str, ver)), ".".join(map(str, need))
            # "or none": 4.6.5 numbers 1051 as the Guohe Q900, Ubuntu 24.04's 4.5.5 has no 1051 (A6, 2026-12-16).
            raise HamlibTooOld(f"rig model {self.model} needs Hamlib {want} or later; the installed rigctld is "
                               f"Hamlib {have}, which has another radio or none at model {self.model}. Install a "
                               f"newer Hamlib (`rigctld --version` names the one on PATH)")

    def _unknown_model_hint(self, err: str) -> str:
        """Name the installed Hamlib when rigctld does not know the model: a distribution's Hamlib can predate a radio
        (the FTX-1, model 1051, arrived in 4.7.0; a model in :data:`MIN_HAMLIB` is refused before this by
        :meth:`_check_hamlib_has_model`; BACKLOG A6), and rigctld's own "Unknown rig num" does not say the cure is a
        newer Hamlib."""
        if "Unknown rig num" not in (err or ""):
            return ""
        try:
            ver = subprocess.run([self.rigctld, "--version"], capture_output=True, text=True,
                                 timeout=5).stdout.strip().splitlines()[0]
        except Exception:  # noqa: BLE001 - a hint, never a second failure
            ver = "this Hamlib"
        return (f" -- {ver} has no rig model {self.model}; a radio newer than the installed Hamlib needs a newer "
                f"Hamlib (`rigctl -l` lists the models it has)")

    def _read_stderr(self) -> str:
        try:
            self._stderr.seek(0)          # type: ignore[union-attr]
            return self._stderr.read().decode(errors="replace").strip()  # type: ignore[union-attr]
        except Exception:
            return "(no stderr)"

    # -- the extended-protocol transport ------------------------------------ #
    def _handshake(self) -> int | None:
        """The first exchange on a fresh connection: ``\\set_cache 0`` (:meth:`_disable_cache`'s command), answered
        by rigctld itself, no CAT traffic. Returns its RPRT code, or ``None`` when no RPRT came back: then the
        connection did not reach a rigctld (another app's listener, which closes or says something else).
        A rejection (an older Hamlib without the command) is still an RPRT, so still this daemon."""
        sock = self._sock
        try:
            sock.settimeout(self.op_timeout_s)
            sock.sendall(b"+\\set_cache 0\n")
            code, _ = _read_rprt(sock, self.op_timeout_s)
            return code
        except (OSError, RigError):
            return None

    def _end_launch(self) -> None:
        """Stop a launch that did not come up, keeping ``_proc`` so its return code can be reported."""
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                proc.wait(timeout=3)
            except (ProcessLookupError, PermissionError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    pass

    def _drop_socket(self) -> None:
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _reconnect(self) -> None:
        """Open a fresh connection to the daemon, discarding the old stream.

        rigctld is multi-client (measured), so a new connection is a clean, empty
        reply stream — which is the whole point after a timeout: the stalled reply is
        still in flight on the old socket and must never be read as the answer to the
        *next* command.

        It is **not** how :class:`PttWatchdog` un-keys from its own thread any more (P1
        1.14): this mutates shared state, so calling it from the watchdog while the main
        thread is inside :meth:`_send` moves the two-threads-one-socket race one step
        later rather than closing it. The watchdog uses :meth:`_send_oob`."""
        self._drop_socket()
        if not self._tcp_port:
            raise RigError("rigctld transport was never started")
        if self._proc is not None and self._proc.poll() is not None:
            raise RigError(f"rigctld is not running (rc={self._proc.returncode})")
        try:
            sock = socket.create_connection(("127.0.0.1", self._tcp_port),
                                            timeout=self.op_timeout_s)
        except OSError as e:
            raise RigError(f"could not reconnect to rigctld on port "
                           f"{self._tcp_port}: {e}") from e
        sock.settimeout(self.op_timeout_s)
        self._sock = sock
        self._poisoned = False

    def _send(self, cmd: str, timeout_s: float | None = None) -> tuple[int, dict[str, str]]:
        """One extended-protocol ('+') command → (RPRT code, labelled fields).

        Extended mode always terminates with ``RPRT n``, so the read is
        deterministic — completion never depends on a timing guess.

        ``timeout_s`` bounds *this* command (default :attr:`op_timeout_s`). On a
        timeout the socket is closed and dropped and the rig is marked poisoned,
        because the stalled reply is still in flight: leaving the stream open let the
        *next* command read someone else's ``RPRT 0`` and report success on evidence
        from a different command — reproduced with ``ptt(False)`` succeeding on a
        pending ``get_frequency`` while the rig stayed keyed (R2).

        The socket is bound to a **local** once, right after the ``None`` check (P1
        1.14). ``self._sock`` is shared mutable state — another thread's
        :meth:`_reconnect` replaces it — and re-reading it per operation let one command
        send on one socket and read the answer off another, or dereference ``None`` and
        escape as an ``AttributeError`` no caller catches. One command, one socket."""
        sock = self._sock
        if sock is None:
            raise RigError("rigctld transport dropped after a timed-out command; "
                           "reconnect first" if self._poisoned
                           else "rigctld transport not started")
        tmo = self.op_timeout_s if timeout_s is None else max(0.05, float(timeout_s))
        try:
            sock.settimeout(tmo)
            sock.sendall(("+" + cmd + "\n").encode())
            return _read_rprt(sock, tmo)
        except TimeoutError as e:
            self._drop_socket()
            self._poisoned = True
            raise RigError(f"rigctld '{cmd}' did not answer within {tmo:.1f}s "
                           f"(socket dropped so the stale reply cannot be "
                           f"mistaken for the next command's)") from e
        except OSError as e:
            raise RigError(f"rigctld transport error: {e}") from e

    # -- the out-of-band transport: the watchdog's own wire (P1 1.14) -------- #
    def _send_oob(self, cmd: str, timeout_s: float) -> tuple[int, dict[str, str]]:
        """One extended-protocol command over a **private**, short-lived connection.

        Copied from :meth:`_mode_list`'s own documented pattern: rigctld is multi-client
        (measured), so a fresh connection is a clean, empty reply stream that cannot
        leave state on the transport the rest of the station is using.

        This exists because :class:`PttWatchdog` un-keys from its own thread while the
        main thread is *blocked inside* :meth:`_send` on :attr:`_sock`. Sharing that
        socket rotated the replies by one command in 11 of 20 measured trials — the
        watchdog read the main thread's ``RPRT 0`` as its own ``T 0`` succeeding and
        returned an ``ASSUMED`` (no hazard banner) on a rig that was answering
        ``PTT: 1``. A false all-clear on the one path whose whole job is to un-key a
        transmitter nothing else can reach.

        Never reads or writes :attr:`_sock` or :attr:`_poisoned` — an out-of-band
        timeout must leave the main transport exactly as it found it. The socket is
        closed in a ``finally``; the connect is bounded separately so a stalled connect
        plus a stalled read cannot together exceed roughly one ``timeout_s``.
        """
        port = self._tcp_port
        if not port:
            raise RigError("rigctld transport was never started")
        connect_tmo = max(0.05, min(float(timeout_s), 1.0))
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=connect_tmo)
        except OSError as e:
            raise RigError(f"could not open an out-of-band connection to rigctld on "
                           f"port {port}: {e}") from e
        try:
            sock.settimeout(timeout_s)
            sock.sendall(("+" + cmd + "\n").encode())
            return _read_rprt(sock, timeout_s)
        except TimeoutError as e:
            raise RigError(f"rigctld '{cmd}' (out of band) did not answer within "
                           f"{float(timeout_s):.1f}s") from e
        except OSError as e:
            raise RigError(f"rigctld out-of-band transport error: {e}") from e
        finally:
            try:
                sock.close()
            except OSError:                      # pragma: no cover - close never fails here
                pass

    def ptt_off_oob(self, timeout_s: float) -> None:
        """Un-key over a private connection — :func:`release_ptt`'s ``out_of_band`` hook."""
        code, _ = self._send_oob("T 0", timeout_s)
        if code != 0:
            raise RigError(f"rigctld 'T 0' (out of band) failed (RPRT {code})")

    def get_ptt_oob(self, timeout_s: float) -> bool | None:
        """PTT readback over a private connection (see :meth:`ptt_off_oob`)."""
        code, fields = self._send_oob("t", timeout_s)
        if code != 0:
            raise RigError(f"rigctld 't' (out of band) failed (RPRT {code})")
        return self._note_ptt(fields.get("PTT"))

    def _disable_cache(self) -> None:
        """Turn rigctld's state cache off so a PTT readback queries the radio (see ``ptt_readback_fresh``).

        Sent as the runtime ``\\set_cache 0`` command, the form measured to work on Hamlib 4.7.2.
        A daemon that rejects it (an older Hamlib, a backend without the command) leaves
        ``ptt_readback_fresh`` False. Every PTT verdict from this rig is then ASSUMED, never
        CONFIRMED: a transmitter reported down on cached evidence is exactly the unverified release
        this module exists to prevent."""
        try:
            code, _ = self._send("\\set_cache 0")
        except RigError:
            code = -1
        self.ptt_readback_fresh = code == 0

    def _note_ptt(self, v: str | None) -> bool | None:
        """Parse a PTT readback and record it as the last known transmitter state.

        Only a FRESH readback (``ptt_readback_fresh``) can record ``unkeyed_verified``; a cached
        one proves nothing about the radio, so it leaves the state as it was."""
        if v is None:
            return None
        on = v.strip() in ("1", "ON", "TX")
        if on:
            self._key_state = "keyed"
        elif self.ptt_readback_fresh:
            self._key_state = "unkeyed_verified"
        return on

    def _require(self, cmd: str, timeout_s: float | None = None) -> dict[str, str]:
        code, fields = self._send(cmd, timeout_s=timeout_s)
        if code != 0:
            raise RigError(f"rigctld '{cmd}' failed (RPRT {code})")
        return fields

    # -- Rig interface ------------------------------------------------------- #
    def ptt(self, on: bool, timeout_s: float | None = None) -> None:
        if on:
            self._key_state = "keyed"        # before sending: a failed `T 1` may still have keyed
        self._require(f"T {1 if on else 0}", timeout_s=timeout_s)

    def ptt_off_bounded(self, timeout_s: float) -> None:
        """Un-key with an explicit per-call deadline — the hook :func:`release_ptt`
        uses so it can spend its budget as it likes (a short first attempt, a longer
        retry) without every ``Rig`` having to grow a timeout argument."""
        self._require("T 0", timeout_s=timeout_s)

    def get_ptt_bounded(self, timeout_s: float) -> bool | None:
        """PTT readback with an explicit per-call deadline (see
        :meth:`ptt_off_bounded`)."""
        return self._note_ptt(self._require("t", timeout_s=timeout_s).get("PTT"))

    def set_frequency(self, hz: float) -> None:
        self._require(f"F {int(round(hz))}")

    def tune(self, timeout_s: float = 30.0) -> None:
        """Run the rig's antenna tuner on the current dial (Hamlib vfo op ``TUNE``).

        The tune emits a low-power carrier on the dial, so callers clear the read-back dial
        through the band plan first; :class:`radio.antenna.AntennaGuard` calls this before the
        first key-down on each band when the antenna is declared ``multiband``. A rig without
        a tuner answers with a non-zero RPRT and this raises, which the guard turns into a
        refusal to key. The long timeout is the tuner's own search time (seconds on an
        IC-7300), not a transport budget."""
        self._require("G TUNE", timeout_s=timeout_s)

    def set_mode(self, mode: str, passband: int | None = None) -> None:
        self._require(f"M {mode} {self.passband_hz if passband is None else passband}")

    def get_frequency(self) -> int | None:
        v = self._require("f").get("Frequency")
        return int(v) if v and v.lstrip("-").isdigit() else None

    def get_mode(self) -> str | None:
        return self._require("m").get("Mode")

    def get_ptt(self) -> bool | None:
        return self._note_ptt(self._require("t").get("PTT"))

    def set_level(self, name: str, value: float,
                  timeout_s: float | None = None) -> None:
        """Set one Hamlib level (``RFPOWER`` is 0..1 of the rig's rated output).

        Power is a transmit parameter, so it belongs under CAT with a readback
        rather than in a front-panel step nobody can verify afterwards — the
        same reason the dial is commanded and read back (see
        ``run_active_sounding.tune_and_verify``).
        """
        self._require(f"L {name} {value:.6f}", timeout_s=timeout_s)

    def get_level(self, name: str, timeout_s: float | None = None) -> float | None:
        """One rig meter by Hamlib level name (``SWR``, ``ALC``, ``RFPOWER_METER``…).

        Why this exists: on 2026-09-21 the station keyed correctly, drove correct
        ALC, showed forward power on an in-line meter, and **no receiver at any
        distance heard it**. Every link in the chain had been verified except the
        one between the PA and the ionosphere, and the rig already measures it.
        Reading SWR under key tells an antenna from a mismatch without adding a
        single new way to assert PTT.

        Returns ``None`` rather than raising when the rig has no such meter — not
        every radio reports every level, and a missing meter is not a fault.
        Meters are only meaningful **while keyed**; unkeyed they read stale or zero.

        Sent over its own short-lived connection (:meth:`_send_oob`, the :meth:`_mode_list` pattern), never the main
        socket, and a read that does not answer is ``None`` too (A6, 2026-12-14, ``test_level_read_oob.py``). Two
        reasons. A rig that ignores a read it does not know (Hamlib's own IC-7300 simulator under Ubuntu 26.04's
        Hamlib 4.6.5) timed the read out, the timeout dropped the main socket, and the next ``T 1`` failed: the
        preflight's AGC note failed the bring-up. And the drive calibration reads its meters from a second thread
        while the main thread keys: on the main socket the two shared one reply stream.
        """
        tmo = self.op_timeout_s if timeout_s is None else max(0.05, float(timeout_s))
        try:
            code, fields = self._send_oob(f"l {name}", tmo)
        except RigError:
            return None
        if code != 0:
            return None
        for key in ("Level Value", "Value", name, "_value"):
            if key in fields:
                try:
                    return float(fields[key])
                except ValueError:
                    return None
        return None

    def _mode_list(self) -> tuple[str, ...] | None:
        """The rig's advertised modes from ``\\dump_caps``, or ``None`` on any failure.

        Deliberately **not** through :meth:`_send`/:attr:`_sock`: this opens its own
        short-lived connection (rigctld is multi-client, measured) with its own 2 s
        bound, so a ~10 kB dump cannot leave state on the transport the un-key path
        depends on, and a caps read that stalls cannot cost more than 2 s of a
        bring-up. Every failure returns ``None``, which the classifier reads as
        "capabilities unreadable" — a fault signal that blocks with
        ``--allow-voice-mode`` named, never as silence (D-7).

        Cached per process (``_MODE_LIST_CACHE``) because ``serve()`` re-runs the
        preflight every session and a backend's caps do not change.
        """
        key = str(self.model)
        hit = _MODE_LIST_CACHE.get(key)
        if hit:
            return hit
        port = self._tcp_port
        if not port:
            return None
        buf = b""
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=2.0)
            try:
                sock.settimeout(2.0)
                sock.sendall(b"+\\dump_caps\n")
                buf = _recv_until_rprt(sock, 2.0, max_bytes=1 << 18)
            finally:
                sock.close()
        except Exception:                         # noqa: BLE001 — any failure is "unknown"
            return None
        modes = parse_mode_list(buf.decode(errors="replace"))
        if not modes:
            return None
        _MODE_LIST_CACHE[key] = modes
        return modes

    def preflight(self) -> PreflightReport:
        """Read the rig back, NAME what it found, and report it (todo 0.8).

        Prints exactly what it printed before — the 2026-08-28 USB-D lesson (an
        IC-7300 in a voice mode modulates from MIC, so USB audio keys silence) — and
        now also *returns* the finding so the station can refuse to transmit on it
        rather than printing a warning nobody is standing next to.

        Two checks are new here. PTT is read back before anything is keyed, so an
        orphaned daemon holding a latched transmitter is caught at bring-up instead
        of on air; one un-key attempt is made and only a second *on* is a problem.
        And ``set_mode_on_start`` is *re-verified* rather than re-applied blind —
        writing to the operator's radio is opt-in and logged (``prd_hamlib_rig.md``
        §7), so a mismatch gets one retry and then reports that the set failed
        silently.
        """
        try:
            f, mode = self.get_frequency(), (self.get_mode() or "?")
        except RigError as e:
            return _classify_preflight(cat_error=str(e))
        if f is None:
            return _classify_preflight(mode=mode,
                                       freq_hint="--rig-port/--rig-baud/--ptt-type")

        ptt_first = ptt_after = None
        try:
            ptt_first = self.get_ptt()
            if ptt_first:
                self.ptt(False)
                ptt_after = self.get_ptt()
        except RigError:
            # The readback path failed after freq/mode answered: report what we have
            # rather than losing the whole preflight to it.
            ptt_after = ptt_first

        want = self.set_mode_on_start
        if want and mode.strip().upper() != want.strip().upper():
            try:
                self.set_mode(want)
                mode = self.get_mode() or mode
            except RigError:
                pass

        data_modes = None
        if not is_data_mode(mode):
            modes = self._mode_list()
            data_modes = (None if modes is None
                          else tuple(m for m in modes if is_data_mode(m)))
        report = _classify_preflight(freq_hz=f, mode=mode, ptt_first=ptt_first,
                                     ptt_after_clear=ptt_after, want_mode=want,
                                     data_modes=data_modes,
                                     freq_hint="--rig-port/--rig-baud/--ptt-type")
        return _agc_note(report, self._read_agc())

    def _read_agc(self) -> float | None:
        """The rig's AGC setting as Hamlib reports it, or ``None`` if it will not say.

        Bounded by :data:`AGC_READ_BOUND_S`, past Hamlib's own retries, not by the operation timeout: a read abandoned
        mid-flight leaves rigctld retrying it, and the bring-up's next command then waits behind those retries and
        times out in turn (A6, 2026-12-14: Ubuntu 26.04's Hamlib 4.6.5 on an IC-7300 stand-in that ignores the read,
        four tries 2.1 s apart). Waiting for Hamlib's own verdict leaves the daemon free. A rig that did not answer is
        remembered per process (:data:`_AGC_SILENT`), so a held station's per-session preflight pays it once."""
        key = str(self.model)
        if key in _AGC_SILENT:
            return None
        t0 = time.monotonic()
        try:
            v = self.get_level("AGC", timeout_s=AGC_READ_BOUND_S)
        except Exception:  # noqa: BLE001 -- a preflight note must never fail the bring-up
            v = None
        if v is None and time.monotonic() - t0 > self.op_timeout_s:
            _AGC_SILENT.add(key)
        return v

    # -- teardown: PTT-off, THEN stop the daemon (the safety ordering) ------- #
    def close(self) -> None:
        """Un-key PTT over the live socket, verify it, then stop the daemon.

        Idempotent; never raises. The ordering is the T2/E1 invariant — drop PTT while
        the daemon still holds the port, only then tear the daemon down.

        Two changes from the version R2 faulted. The un-key is a **framed, RPRT-parsed
        command with a readback**, not a ``sendall`` + ``recv(256)`` whose reply was
        discarded — the old code could not tell "un-keyed" from "failed to un-key" and
        recorded neither. And the outcome lands in :attr:`unkey_verified` for the
        station's teardown log and exit code.

        This does **not** re-run :func:`release_ptt`'s ladder: by the time ``close()``
        runs the station has already spent ``PTT_RELEASE_BUDGET_S`` on that, and an
        operator waiting on Stop must not pay for it twice (D-4). One bounded attempt,
        then the daemon dies **regardless of the verdict** (D-3 rule 3): stopping it
        closes the serial fd, which drops RTS/DTR hardware PTT outright and frees the
        port for the operator's own ``rigctl ... T 0`` — which an orphan holding the
        port makes impossible. Whole call bounded by ``RIG_CLOSE_BUDGET_S``.

        The guard is on whether an un-key is *possible* — the daemon — and not on
        whether :attr:`_sock` happens to be live (P1 1.15). A socket dropped by a
        timed-out command is the state a rig is in precisely when it is most likely to
        be latched keyed, and skipping the un-key there inverted the rule: the un-key
        was attempted only when it was least needed. :func:`release_ptt` repairs a
        poisoned transport before its first attempt, so this single attempt is a real
        one rather than a ``RigError`` raised before anything reaches the wire."""
        if (self.unkey_verified is not True
                and self._proc is not None and self._proc.poll() is None):
            verdict = release_ptt(self, deadline_s=RIG_CLOSE_BUDGET_S - 3.0,
                                  attempts=1)
            self.unkey_verified = verdict is PttRelease.CONFIRMED
        self._drop_socket()
        self._kill_daemon()
        self.closed = True

    def _start_guard(self) -> None:
        """Spawn the PTT guard in its own session (a terminal Ctrl-C must not reach it either).

        It watches this process, so it must outlive it; its log is a file, not a pipe, so nothing
        blocks when the station is gone. A guard that cannot start is reported, not fatal: the rig's
        own TX timer remains the backstop, as it was before the guard existed."""
        import sys
        import tempfile
        proc = self._proc
        if proc is None:
            return
        self.guard_log_path = os.path.join(tempfile.gettempdir(),
                                           f"fractor_ptt_guard_{os.getpid()}_{self._tcp_port}.log")
        try:
            log = open(self.guard_log_path, "ab")
            offset = log.tell()
            self._guard = subprocess.Popen(
                [sys.executable, "-m", "radio.ptt_guard", "--station-pid", str(os.getpid()),
                 "--rigctld-pid", str(proc.pid), "--port", str(self._tcp_port)],
                start_new_session=True, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            log.close()
        except OSError as e:
            self._guard = None
            print(f"WARNING: PTT guard did not start ({e}); a hard kill can latch PTT", file=sys.stderr)
            return
        self._await_guard(offset)

    def _await_guard(self, offset: int, bound_s: float | None = None) -> None:
        """Wait, bounded, for the guard's ready line (:data:`radio.ptt_guard.READY`) in its log past ``offset``.

        A spawned process is not a running guard: in the packaged app ``sys.executable`` is the ``fractor`` binary,
        whose entry point had no ``-m``, so the guard exited 2 at once while the station printed its pid (A6 on
        linux-box, 2026-12-16, ``RF-bench``). A guard that exits before it is ready is dropped and named, so
        :attr:`guard_pid` is ``None`` and the station says the guard is not running; one still starting at the
        bound is kept and named (a slow machine, not a dead guard)."""
        from radio.ptt_guard import READY
        bound = GUARD_READY_S if bound_s is None else bound_s
        end = time.monotonic() + bound

        def text() -> str:
            try:
                with open(self.guard_log_path, "rb") as f:
                    f.seek(offset)
                    return f.read().decode(errors="replace")
            except OSError:
                return ""
        while time.monotonic() < end:
            if READY in text():
                return
            code = self._guard.poll()
            if code is not None:
                tail = " | ".join(text().strip().splitlines()[-2:]) or "no output"
                print(f"WARNING: PTT guard exited at start (code {code}: {tail}); a hard kill can latch PTT "
                      f"(the rig's TX timer is the backstop)", file=sys.stderr, flush=True)
                self._guard = None
                return
            time.sleep(0.02)
        print(f"WARNING: PTT guard pid {self._guard.pid} not ready after {bound:.0f} s; kept, unconfirmed",
              file=sys.stderr, flush=True)

    def _stop_guard(self) -> None:
        guard, self._guard = self._guard, None
        if guard is not None and guard.poll() is None:
            try:
                guard.terminate()
                guard.wait(timeout=3)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    guard.kill()
                except ProcessLookupError:
                    pass

    @property
    def guard_pid(self) -> int | None:
        """PID of the PTT guard, or ``None``."""
        g = self._guard
        return None if g is None else g.pid

    def _kill_daemon(self) -> None:
        self._stop_guard()
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            try:
                pgid = os.getpgid(proc.pid)     # own session ⇒ pgid==pid; reaps grandchildren too
                os.killpg(pgid, signal.SIGTERM)
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        stderr, self._stderr = self._stderr, None
        if stderr is not None:
            try:
                stderr.close()                   # type: ignore[union-attr]
            except Exception:
                pass

    def __del__(self) -> None:                   # last-ditch: a dropped ref must not leak a daemon
        try:
            self.close()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# PTT release — the one place that decides whether the transmitter is down.
# (engineering_review_2026-09-05 R2, todo 0.2; policy in build_spec D-3/D-4.)
# --------------------------------------------------------------------------- #
def ptt_hazard_fields(rig: Rig) -> dict[str, object]:
    """The five facts an operator needs to un-key a rig by hand, from any ``Rig``.

    ``getattr``-based on purpose: it is called on the hazard path, where the rig may
    be a :class:`HamlibRig`, the station's ``SerialPttRig``/``VoxRig``/``CatRig``, or a
    :class:`PttWatchdog` wrapping one of those. Nothing here may raise. ``attempts``
    and ``last_error`` are stamped on the rig by :func:`release_ptt`."""
    return {
        "model": getattr(rig, "model", None),
        "device": getattr(rig, "device", None),
        "ptt_type": getattr(rig, "ptt_type", None),
        "attempts": getattr(rig, "last_ptt_release_attempts", 0),
        "last_error": getattr(rig, "last_ptt_release_error", None),
    }


def _ptt_hazard_banner(rig: Rig) -> None:
    """Print the un-key hazard to **both** stdout and stderr.

    Both streams because the station's stdout is the GUI feed and its stderr is what
    survives a redirect to a log file; an operator must not be able to miss this.
    Names both recovery routes (D-3 rule 4) — through the station's own daemon, and
    directly at the serial port once that daemon is gone — plus the front panel, which
    is the only route that works when the CAT link itself is dead."""
    f = ptt_hazard_fields(rig)
    port = getattr(rig, "daemon_port", None)
    lines = [
        "*** PTT MAY STILL BE KEYED — un-key the radio now ***",
        f"    rig: model={f['model']} device={f['device']} ptt_type={f['ptt_type']}",
        f"    release attempts: {f['attempts']}, last error: {f['last_error']}",
        f"    try:  rigctl -m 2 -r 127.0.0.1:{port if port else '<port>'} T 0",
        f"    or:   rigctl -m {f['model']} -r {f['device']} T 0",
        "    or the front panel / power switch — do that first if the CAT link is dead.",
    ]
    text = "\n".join(lines)
    for stream in (sys.stdout, sys.stderr):
        try:
            print(text, file=stream, flush=True)
        except Exception:                      # pragma: no cover - shutdown races
            pass


def release_ptt(rig: Rig, *, out_of_band: bool = False,
                deadline_s: float = PTT_RELEASE_BUDGET_S,
                attempts: int = 3,
                log: Callable[[str, dict], None] | None = None) -> PttRelease:
    """Un-key ``rig`` inside a hard deadline and report what is actually known.

    The defect this replaces (R2): one ``ptt(False)`` on an inherited 0.5 s timeout,
    whose ``RigError`` propagated out of :func:`run_transaction`'s ``finally`` with the
    rig keyed, and whose only recovery swallowed the retry silently. The code could
    not distinguish "un-keyed" from "failed to un-key", so it reported neither.

    Contract:

    - **Never raises.** It is called from ``finally`` blocks, teardown handlers and a
      watchdog thread; a release path that can throw is not a release path.
    - **Hard deadline**, not an attempt count (D-4). Up to ``attempts`` tries, each
      clamped so it cannot run past ``deadline_s`` — that is what makes the GUI's
      SIGINT grace exact arithmetic instead of a guess.
    - Attempt 1 gets ``op_timeout_s``, later attempts ``unkey_timeout_s`` (6.0 s = one
      full Hamlib retry budget on the slowest rig the PRD names; waiting past a
      backend's own exhausted retries is waiting on a rig that is not answering, and a
      keyed transmitter costs every second of it).
    - After a failed attempt it calls ``rig._reconnect()`` where available: the stale
      reply from the timed-out command is still in flight, so the retry needs a clean
      stream to be evidence of anything.
    - **Only an explicit ``get_ptt() is False`` is CONFIRMED.** A rig with no readback
      returns ``ASSUMED`` on a clean command — the contract degrades honestly rather
      than claiming evidence the wiring cannot produce.

    ``out_of_band`` — run each command on its **own private connection**
    (:meth:`HamlibRig.ptt_off_oob` / :meth:`HamlibRig.get_ptt_oob`) instead of the rig's
    shared transport, and skip the inter-attempt reconnect (there is nothing to
    reconnect; every attempt already has a fresh stream). This is what
    :class:`PttWatchdog` uses: it releases from its own thread while the main thread is
    blocked inside :meth:`HamlibRig._send`, and sharing that socket rotated the replies
    by one command in 11 of 20 measured trials (P1 1.14). A rig with no ``_oob`` hooks —
    ``MockRig``, the station's ``SerialPttRig``/``VoxRig``/``CatRig`` — **falls back to
    the ordinary bounded hooks**: a serial TNC has no multi-client equivalent, so the
    flag is honoured where it can be and documented, not silently equivalent, where it
    cannot.

    Before the *first* attempt, a rig whose main transport is already known broken
    (``_poisoned``, or ``_sock is None`` after a timed-out command dropped it) is
    reconnected. Without that, attempt 0 is spent on a ``_send`` that raises before
    anything reaches the wire — which is what made :meth:`HamlibRig.close`'s single
    attempt inert on exactly the rig most likely to be latched keyed. It runs in both
    modes: the out-of-band path does not need the main socket, but the caller that owns
    it does, and a repaired transport is what the multi-client watchdog regression pins.

    ``log(event, fields)`` receives ``"ptt_release"`` with the verdict and the attempt
    count, for the station's JSONL.

    **A rig that is already closed** (``closed``, set by :meth:`HamlibRig.close`) cannot be
    reached: its daemon and serial port are gone. If its last readback said PTT off
    (``_key_state == "unkeyed_verified"``, which any later ``T 1`` would have overwritten),
    that readback is the evidence, and the verdict is ``CONFIRMED`` with zero attempts and no
    banner. Retrying over the dead transport could only produce ``UNVERIFIED`` and a false
    hazard banner. That is what happened on 2026-09-13 (x3) and 2026-09-14 (legacy_s1): a
    SIGTERM landed mid-transmit, the signal teardown verified the un-key and closed the rig,
    and ``sys.exit`` then unwound through ``run_transaction``'s ``finally``. A closed rig in any
    other state still takes the ladder below and still banners.
    """
    if getattr(rig, "closed", False) is True and getattr(rig, "_key_state", None) == "unkeyed_verified":
        disarm = getattr(rig, "_disarm", None)         # a PttWatchdog wrapper must not stay armed
        if callable(disarm):
            try:
                disarm()
            except Exception:                      # pragma: no cover - exotic wrapper
                pass
        try:
            rig.last_ptt_release_attempts = 0          # type: ignore[attr-defined]
            rig.last_ptt_release_error = None          # type: ignore[attr-defined]
        except Exception:                          # pragma: no cover - exotic Rig
            pass
        if log is not None:
            try:
                log("ptt_release", {"verdict": PttRelease.CONFIRMED.value, "attempts": 0,
                                    "elapsed_s": 0.0, "last_error": None,
                                    "evidence": "rig closed after a readback of PTT off"})
            except Exception:                      # pragma: no cover - logging must not throw
                pass
        return PttRelease.CONFIRMED
    t0 = time.monotonic()
    deadline = t0 + max(0.0, float(deadline_s))
    op = _pos_float(getattr(rig, "op_timeout_s", None), 3.0)
    unkey = _pos_float(getattr(rig, "unkey_timeout_s", None), op)
    # A readback is evidence only if it reaches the radio. A rig that declares its readback stale
    # (HamlibRig with rigctld's cache still on) is treated as having none: ASSUMED, never CONFIRMED.
    can_read = (getattr(rig, "get_ptt", None) is not None
                and getattr(rig, "ptt_readback_fresh", True) is not False)
    verdict, last_error, tried = PttRelease.UNVERIFIED, None, 0

    if getattr(rig, "_poisoned", False) or getattr(rig, "_sock", 1) is None:
        _try_reconnect(rig)                    # so attempt 0 is a real attempt

    for i in range(max(1, int(attempts))):
        remaining = deadline - time.monotonic()
        if remaining <= 0.0 and i:
            break
        want = op if i == 0 else unkey
        tmo = max(0.05, min(want, remaining)) if remaining > 0.0 else 0.05
        tried += 1
        try:
            _ptt_off(rig, tmo, out_of_band=out_of_band)
            clean = True
        except Exception as e:                 # any backend, any failure mode
            last_error = f"{type(e).__name__}: {e}"
            clean = False
        if clean and not can_read:
            verdict = PttRelease.ASSUMED       # nothing can read it back; say so
            break
        if clean:
            left = deadline - time.monotonic()
            state: bool | None = None
            if left > 0.05:
                try:
                    state = _get_ptt(rig, min(op, left), out_of_band=out_of_band)
                except Exception as e:
                    last_error = f"{type(e).__name__}: {e}"
                    state = None
            if state is False:
                verdict = PttRelease.CONFIRMED
                break
            if state is None:
                # The command completed cleanly; only the *readback* is missing. Same
                # evidence as a rig with no readback at all, so the same verdict.
                verdict = PttRelease.ASSUMED
                if left <= 0.05:
                    break
            else:
                last_error = "rig still reports PTT on"
        if i + 1 < max(1, int(attempts)) and deadline - time.monotonic() > 0.25:
            if not out_of_band:
                _try_reconnect(rig)            # OOB: every attempt is already fresh
            time.sleep(0.2)

    try:                                       # for ptt_hazard_fields / the JSONL
        rig.last_ptt_release_attempts = tried   # type: ignore[attr-defined]
        rig.last_ptt_release_error = last_error  # type: ignore[attr-defined]
    except Exception:                          # pragma: no cover - exotic Rig
        pass
    if verdict is PttRelease.UNVERIFIED:
        # Printed here, not at the call sites, so *every* route out — the transaction,
        # close(), the watchdog thread — reports the hazard exactly once (D-3 rule 4).
        # Only UNVERIFIED: ASSUMED is the normal verdict for a hardware-PTT wiring with
        # no readback, and bannering every one of those key-downs would be noise that
        # trains the operator to ignore the one that matters.
        _ptt_hazard_banner(rig)
    if log is not None:
        try:
            log("ptt_release", {"verdict": verdict.value, "attempts": tried,
                                "elapsed_s": round(time.monotonic() - t0, 3),
                                "last_error": last_error})
        except Exception:                      # pragma: no cover - logging must not throw
            pass
    return verdict


def _pos_float(v: object, default: float) -> float:
    try:
        f = float(v)                            # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return f if f > 0.0 else default


def _ptt_off(rig: Rig, timeout_s: float, *, out_of_band: bool = False) -> None:
    """Un-key ``rig`` inside ``timeout_s``, preferring the most isolated hook it has.

    ``out_of_band`` asks for a private connection; a rig without one (every non-Hamlib
    backend) falls back to the ordinary bounded hook rather than failing, because there
    is no multi-client equivalent on a serial port."""
    if out_of_band:
        oob = getattr(rig, "ptt_off_oob", None)
        if oob is not None:
            oob(timeout_s)
            return
    bounded = getattr(rig, "ptt_off_bounded", None)
    if bounded is not None:
        bounded(timeout_s)
    else:
        rig.ptt(False)


def _get_ptt(rig: Rig, timeout_s: float, *, out_of_band: bool = False) -> bool | None:
    """Read PTT back inside ``timeout_s`` (see :func:`_ptt_off` for ``out_of_band``)."""
    if out_of_band:
        oob = getattr(rig, "get_ptt_oob", None)
        if oob is not None:
            return oob(timeout_s)
    bounded = getattr(rig, "get_ptt_bounded", None)
    if bounded is not None:
        return bounded(timeout_s)
    getter = getattr(rig, "get_ptt", None)
    return None if getter is None else getter()


def _try_reconnect(rig: Rig) -> None:
    reconnect = getattr(rig, "_reconnect", None)
    if reconnect is None:
        return
    try:
        reconnect()
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# PTT watchdog (todo 0.4) — the only thing that can un-key a wedged main thread.
# --------------------------------------------------------------------------- #
@dataclass
class PttWatchdog:
    """Wraps any :class:`Rig` and drops PTT if a key-down runs past ``max_key_s``.

    Why a thread and not a deadline checked in the station loop: the hazard is a main
    thread *blocked* — inside ``dev.play()`` (PortAudio, no timeout) or inside
    ``HamlibRig._send`` (measured 13.44 s against a mute rig). A check in the loop
    cannot fire in either case, so the thread is the only mechanism that addresses the
    stated failure (D-8). What makes it work at all is that rigctld is multi-client:
    the thread's :func:`release_ptt` runs ``out_of_band``, opening a **private**
    connection per command (:meth:`HamlibRig._send_oob`), so it un-keys while the main
    thread is still stuck on the shared one and neither thread can read the other's
    reply. A serial TNC has no equivalent, and on those rigs the release falls back to
    the ordinary bounded hooks (see :func:`release_ptt`).

    The trip **latches**: a key-down that ran past its bound with the main thread
    unable to stop it means the next thing to do is not transmit again, so every later
    ``ptt(True)`` raises :class:`TxArmError` until :meth:`rearm`.

    ``max_key_s`` is a *bound*, not a measurement — it is derived from the longest
    thing the configured ladder can key (``1.5 * max(cfg.max_burst_s, worst_frame_s)
    + 5.0``: 27.5 s on the default coherent-only ladder, 73.7 s with
    ``--allow-cross-fs``, 147.1 s adding ``--robust-establish``), and the
    no-false-trip soak is what justifies the margin. Deliberately **not** a cumulative
    duty-cycle budget: the P0 hazard is a latched transmitter, not lifetime duty cycle
    (D-8). :attr:`tx_total_s` is kept as telemetry only.
    """

    rig: Rig
    max_key_s: float = 90.0
    on_trip: Callable[[str], None] | None = None
    _cv: threading.Condition = field(default_factory=threading.Condition,
                                     init=False, repr=False)
    _thread: threading.Thread | None = field(default=None, init=False, repr=False)
    _deadline: float | None = field(default=None, init=False, repr=False)
    _keyed_at: float | None = field(default=None, init=False, repr=False)
    _expect_s: float | None = field(default=None, init=False, repr=False)
    _tripped: bool = field(default=False, init=False, repr=False)
    #: The bound the last key-down armed with (``max_key_s``, or tighter after `expect_key`): what a trip names.
    _bound_s: float | None = field(default=None, init=False, repr=False)
    _tx_total_s: float = field(default=0.0, init=False, repr=False)
    _stop: bool = field(default=False, init=False, repr=False)

    # -- attribute delegation ------------------------------------------------ #
    def __getattr__(self, name: str):
        """Forward everything else to the wrapped rig — ``model``, ``device``,
        ``get_ptt``, ``preflight``, ``close``…

        ``rig`` is rejected first and explicitly: ``__getattr__`` runs whenever normal
        lookup fails, including *before* ``__init__`` has set ``self.rig``, and
        ``self.rig`` inside this method would then recurse until the stack died. The
        other half of the contract is that a lookup the wrapped rig cannot satisfy
        must still raise, so ``hasattr(wrapper, "preflight")`` stays truthful — a
        wrapper that answered every ``hasattr`` would silently arm the station's
        preflight gate on a rig that has no preflight."""
        if name == "rig" or name.startswith("__"):
            raise AttributeError(name)
        return getattr(self.__dict__["rig"], name)

    # -- key accounting ------------------------------------------------------ #
    def ptt(self, on: bool) -> None:
        """Key/un-key, arming the watchdog around the key-down.

        Arms *before* the underlying ``ptt(True)``, so a rig call that itself hangs is
        covered — that is one of the two measured blocking sites."""
        if on:
            if self._tripped:
                raise TxArmError(
                    f"PTT watchdog tripped (a key-down exceeded its "
                    f"{(self._bound_s if self._bound_s is not None else self.max_key_s):.1f} s bound); "
                    f"refusing to key. Check the transmitter, then rearm().")
            self._arm()
            try:
                self.rig.ptt(True)
            except Exception:
                self._disarm()
                raise
        else:
            try:
                self.rig.ptt(False)
            finally:
                self._disarm()

    def ptt_off_bounded(self, timeout_s: float) -> None:
        """The bounded un-key hook, wrapped so :func:`release_ptt` called *on the
        wrapper* still disarms the watchdog. Without this the delegated lookup would
        reach the inner rig directly and leave the watchdog armed on a key-down that
        had already ended — a false trip a few seconds later."""
        try:
            _ptt_off(self.rig, timeout_s)
        finally:
            self._disarm()

    def expect_key(self, seconds: float) -> None:
        """Declare the length of the *next* key-down, so the bound can be tightened.

        The deadline becomes ``min(max_key_s, 1.5 * seconds + 5.0)`` — never longer
        than ``max_key_s``, so a caller that passes a wrong number can only make the
        watchdog stricter, not laxer. The 1.5x + 5 s shape is D-8's: PTT settle, card
        start latency and host load, none of which are measured on the deployment
        target."""
        self._expect_s = max(0.0, float(seconds))

    def rearm(self) -> None:
        """Clear a latched trip. An explicit operator/station action, never automatic."""
        with self._cv:
            self._tripped = False
            self._cv.notify_all()

    @property
    def tripped(self) -> bool:
        return self._tripped

    @property
    def tx_total_s(self) -> float:
        """Cumulative keyed seconds this session — telemetry, not a budget (D-8)."""
        with self._cv:
            extra = (time.monotonic() - self._keyed_at) if self._keyed_at else 0.0
            return self._tx_total_s + extra

    def close(self) -> None:
        """Stop the watchdog thread, then close the wrapped rig if it can be closed.

        The join is bounded by ``WATCHDOG_JOIN_BUDGET_S`` and that bound is a **term of
        ``TEARDOWN_BUDGET_S``** (P1 1.16): a parked thread wakes on ``_stop`` at once,
        but a thread with a trip in flight is inside its own release and runs to its
        own deadline, so this step is not free on the one path where it matters."""
        with self._cv:
            self._stop = True
            self._deadline = None
            self._cv.notify_all()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=WATCHDOG_JOIN_BUDGET_S)
        closer = getattr(self.rig, "close", None)
        if closer is not None:
            closer()

    # -- internals ----------------------------------------------------------- #
    def _arm(self) -> None:
        bound = self.max_key_s
        if self._expect_s is not None:
            bound = min(bound, 1.5 * self._expect_s + 5.0)
        self._expect_s = None
        now = time.monotonic()
        with self._cv:
            self._keyed_at = now
            self._bound_s = max(0.05, bound)
            self._deadline = now + self._bound_s
            self._stop = False
            self._cv.notify_all()
        self._ensure_thread()

    def _disarm(self) -> None:
        with self._cv:
            if self._keyed_at is not None:
                self._tx_total_s += time.monotonic() - self._keyed_at
            self._keyed_at = None
            self._deadline = None
            self._cv.notify_all()

    def _ensure_thread(self) -> None:
        # Lazy: a wrapper that is constructed and never used starts no thread. Daemon,
        # so an abandoned station cannot be held open by it.
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="ptt-watchdog",
                                            daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while True:
            with self._cv:
                while not self._stop and self._deadline is None:
                    self._cv.wait()
                if self._stop:
                    return
                left = self._deadline - time.monotonic()   # type: ignore[operator]
                if left > 0:
                    self._cv.wait(left)
                    continue                     # re-read: it may have been disarmed
                keyed_s = (time.monotonic() - self._keyed_at) if self._keyed_at else 0.0
                self._deadline = None
                self._keyed_at = None
                self._tx_total_s += keyed_s
                self._tripped = True
            # The bound in force, not ``max_key_s``: `expect_key` tightens it per key-down (bench 2026-12-06: a
            # 1.99 s burst held 8.0 s tripped at its 8 s bound and the message named the 139.6 s ceiling).
            bound_s = self._bound_s if self._bound_s is not None else self.max_key_s
            reason = (f"PTT keyed {keyed_s:.1f} s, past the {bound_s:.1f} s "
                      f"bound — dropping PTT from the watchdog thread")
            # Never raises. `out_of_band` so this never touches the socket the main
            # thread is blocked on (P1 1.14), and bounded by RIG_CLOSE_BUDGET_S rather
            # than the full release budget so a trip that cannot un-key stops at 6 s —
            # the join in close() then usually returns well inside its own ceiling.
            release_ptt(self.rig, out_of_band=True, deadline_s=RIG_CLOSE_BUDGET_S)
            if self.on_trip is not None:
                try:
                    self.on_trip(reason)
                except Exception:                # pragma: no cover - caller's logger
                    pass


# --------------------------------------------------------------------------- #
# Mocks (tested; used for dry runs and the loopback).
# --------------------------------------------------------------------------- #
@dataclass
class MockRig(Rig):
    """Records the PTT/CAT calls instead of driving hardware.

    The optional CAT state (``mode``/``freq_hz``/``ptt_on``/``data_modes``) exists so
    the station's preflight gate can be tested end to end without a radio (todo 0.8).
    It is **off by default**: with ``mode`` unset :meth:`preflight` returns ``None``,
    which the gate reads as "nothing to check", so the dry run — which never wanted a
    preflight — is unaffected either way.

    ``ptt_stuck`` models the one case the gate exists to catch: a transmitter that
    reads keyed and does *not* clear when asked, i.e. an orphaned daemon or a latched
    rig, as against one that clears on the first attempt (a note, not a problem).
    """

    events: list[tuple[str, object]] = field(default_factory=list)
    mode: str | None = None
    freq_hz: int | None = None
    ptt_on: bool = False
    data_modes: tuple[str, ...] | None = None
    ptt_stuck: bool = False
    set_mode_on_start: str | None = None       # same name as HamlibRig's, same meaning

    def ptt(self, on: bool) -> None:
        self.events.append(("ptt", on))
        if not self.ptt_stuck:
            self.ptt_on = bool(on)

    def get_ptt(self) -> bool | None:
        return self.ptt_on

    def set_frequency(self, hz: float) -> None:
        self.events.append(("freq", hz))

    def set_mode(self, mode: str) -> None:
        self.events.append(("mode", mode))
        self.mode = mode

    def preflight(self, want_mode: str | None = None) -> PreflightReport | None:
        """The same classification a real rig gets, off the mock's declared state.

        ``None`` when ``mode`` was never set — a mock with no CAT state has nothing
        to report, and the station's gate skips a ``None`` report."""
        if self.mode is None:
            return None
        ptt_first = self.ptt_on
        ptt_after = None
        if ptt_first:
            self.ptt(False)
            ptt_after = self.ptt_on
        return _classify_preflight(freq_hz=self.freq_hz, mode=self.mode,
                                   ptt_first=ptt_first, ptt_after_clear=ptt_after,
                                   want_mode=want_mode or self.set_mode_on_start,
                                   data_modes=self.data_modes)


@dataclass
class MockAudio(AudioDevice):
    """In-memory audio device that **models the card**, not just the buffer (todo 0.9).

    ``play`` stores the last transmitted audio; ``record`` returns ``response`` if set
    (else the played audio through ``channel``) — enough to exercise the whole
    transmit→record→decode flow with no hardware.

    Two properties of :class:`SoundDeviceAudio` it now reproduces, because the station
    dry run is the only pre-flight check the wiring gets and a mock that is easier than
    the card hides exactly the bugs the dry run exists to catch:

    - **The card has its own rate.** ``device_fs`` is the mock card's rate: ``play``
      resamples the declared rate up to it and ``record`` resamples back down to the
      requested one. With ``device_fs=48000`` a 4 kHz crawl rung and a 48 kHz coherent
      rung meet the channel at the same rate, which is what a real 48 kHz codec does —
      and without it a dry-run channel built at one rate mis-scales the noise (10.8 dB)
      and the CFO (12x) for the other family. ``None`` (the default) means "whatever
      ``play`` declared", the identity, which keeps every existing 8 kHz test on the
      path it was written for.
    - **A recording is exactly as long as you asked for.** ``record(seconds, fs)``
      returns ``round(seconds*fs)`` samples, truncating or zero-padding. The old mock
      returned the whole played burst whatever the caller asked, so a caller that asked
      for a window too short for its own frame still decoded here and would have
      truncated on air.

    Note what this is **not**: a cross-rate *detector*. Playing a burst at the wrong
    declared rate is caught on the producer side (``RungLink.receive_burst(..., fs=)``);
    this is a length rule and a faithful card, nothing stronger (D-9).
    """

    response: np.ndarray | None = None
    channel: Callable[[np.ndarray], np.ndarray] | None = None
    last_played: np.ndarray | None = None          # at the mock's device rate
    device_fs: float | None = None                 # None = identity
    last_played_fs: float | None = field(default=None, init=False)
    xruns: int = 0
    last_status: object | None = field(default=None, init=False, repr=False)

    def status_dict(self) -> dict[str, bool]:
        """Same contract as :meth:`SoundDeviceAudio.status_dict`; a mock never
        over/underruns, so always ``{}``."""
        return {}

    def _dev_fs(self, fs: float) -> float:
        return self.device_fs if self.device_fs else float(fs)

    def play(self, audio: np.ndarray, fs: float) -> None:
        self.last_played_fs = float(fs)
        self.last_played = resample_rational(np.asarray(audio, dtype=float),
                                             fs, self._dev_fs(fs))

    def record(self, seconds: float, fs: float) -> np.ndarray:
        n = int(round(seconds * fs))
        if self.response is not None:
            return np.asarray(self.response, dtype=float)   # explicit override, verbatim
        if self.last_played is None:
            return np.zeros(n)
        out = self.last_played
        out = self.channel(out) if self.channel is not None else out
        out = resample_rational(out, self._dev_fs(self.last_played_fs), fs)
        return out[:n] if out.size >= n else np.concatenate([out, np.zeros(n - out.size)])

    def play_record(self, audio: np.ndarray, fs: float) -> np.ndarray:
        """Simultaneous play+record mock: returns the played audio through ``channel``
        (a stand-in for the self-loop cable), for tone-check dry runs."""
        self.play(audio, fs)
        out = (self.channel(self.last_played) if self.channel is not None
               else self.last_played)
        return resample_rational(out, self._dev_fs(fs), fs)


# --------------------------------------------------------------------------- #
def find_devices(name: str = "digirig") -> list[tuple[int, str]]:  # pragma: no cover
    """(index, name) of input-capable audio devices whose name matches ``name``.

    The Digirig's CM108 codec may enumerate as "Digirig", "USB Audio CODEC", or
    similar depending on OS; pass a substring that matches yours (case-insensitive).
    Only devices with an input channel are returned (we need to record).
    """
    import sounddevice as sd  # noqa: PLC0415

    out = []
    for i, d in enumerate(sd.query_devices()):
        if d.get("max_input_channels", 0) >= 1 and name.lower() in d["name"].lower():
            out.append((i, d["name"]))
    return out


def cross_play_record(  # pragma: no cover - hardware-only path
    play_dev: int | str,
    rec_dev: int | str,
    audio: np.ndarray,
    fs: float,
    *,
    device_fs: float = 48000.0,
    tail_s: float = 0.5,
    settle_s: float = 0.15,
) -> np.ndarray:
    """Play ``audio`` on ``play_dev`` while recording on ``rec_dev`` — two *different*
    devices, concurrently. This is the one-computer / two-Digirig transport: a burst
    goes out card A's RIG_AFOUT, across the crossover cable, into card B's RIG_AFIN.

    Uses separate PortAudio input/output streams (the two cards free-run on their own
    clocks — exactly the two-clock condition we want to test). Playback runs in a
    thread while the main thread reads the input for the burst length plus ``tail_s``.
    Returns the recording resampled back to the modem rate ``fs``.

    ``settle_s`` is a short quiet pause after the streams close, before returning.
    Bus-powered USB codecs (a Digirig's CM108) can stall their output PLL when hammered
    with back-to-back stream open/close cycles — observed on the two-Digirig bench, where
    a card's *output* went dead after ~20 rapid tones and needed a physical re-plug to
    recover. The pause lets the codec re-settle between calls. NOTE: this is a mitigation,
    not a cure — the robust fix is to hold one input/output stream pair open for the whole
    session instead of re-opening per burst; do that if a full bench still stalls a card.
    """
    import threading  # noqa: PLC0415
    import time  # noqa: PLC0415

    import sounddevice as sd  # noqa: PLC0415

    rate = int(round(device_fs or fs))
    out = SoundDeviceAudio._resample(audio, fs, rate).astype(np.float32).reshape(-1, 1)
    n_rec = out.shape[0] + int(round(tail_s * rate))
    rec = np.zeros((n_rec, 1), dtype=np.float32)

    with sd.InputStream(device=rec_dev, samplerate=rate, channels=1, dtype="float32") as istream, \
         sd.OutputStream(device=play_dev, samplerate=rate, channels=1, dtype="float32") as ostream:
        player = threading.Thread(target=ostream.write, args=(out,))
        player.start()
        got = 0
        while got < n_rec:
            block, _ = istream.read(min(1024, n_rec - got))
            m = block.shape[0]
            rec[got:got + m] = block
            got += m
        player.join()
    if settle_s > 0:
        time.sleep(settle_s)
    return SoundDeviceAudio._resample(rec.ravel(), rate, fs)


class TwoCardLink:  # pragma: no cover - hardware-only path
    """Persistent, drop-free full-duplex transport for a two-Digirig bench.

    Solves BOTH hardware failure modes seen on the bench, which together stopped any
    modem frame from decoding over two real sound cards:

    - **Codec output stall.** Streams are opened **once** and reused — never the
      open/close-per-burst churn of :func:`cross_play_record`, which stalled a
      bus-powered USB codec's output after ~20 rapid bursts / one long playback (needing
      a re-plug or ``killall coreaudiod``). The persistent streams also keep the codec
      continuously active, which avoids the stall entirely.
    - **Sample slips.** Capture is **callback-driven**, not a blocking Python read loop.
      The old loop silently overran the input ring buffer under load and dropped samples,
      slipping the frame mid-stream: a continuous tone survives that (still a tone) so the
      level bench passed, but a modem frame does **not** — every symbol after the slip is
      misaligned and the decode collapses to BER ~0.5 (diagnosed on this bench: preamble
      correlates 0.92, pilots later in the frame are noise). PortAudio's callback copies
      every block in its own high-priority thread, so no samples are lost. With this,
      BPSK-turbo frames decode **bit-exact** over the real cable down to their SNR floor.

    Both cards free-run on their own clocks (the real two-clock condition). Each card has a
    persistent input+output callback stream; per burst, an arming flag routes the TX buffer
    to the playing card and the capture buffer from the recording card, and a completion
    event fires when the capture buffer is full. ``tail_s`` pads the capture past the burst
    for the (USB, ~0.4 s) round-trip latency. Use as a context manager so the streams are
    always closed.
    """

    def __init__(self, dev_a: int | str, dev_b: int | str, *, fs: float,
                 device_fs: float = 48000.0, tail_s: float = 1.0) -> None:
        import sounddevice as sd  # noqa: PLC0415
        import threading  # noqa: PLC0415

        self.fs = fs
        self.rate = int(round(device_fs or fs))
        self.tail_s = tail_s
        # Per-burst capture state (one burst is in flight at a time). The callbacks are
        # inactive (output silence, input discarded) unless this link's key matches.
        self._play_key: str | None = None
        self._rec_key: str | None = None
        self._out_buf = np.zeros((0, 1), np.float32)
        self._oi = 0
        self._rec_buf: np.ndarray | None = None
        self._ri = 0
        self._overflow = 0
        self._done = threading.Event()
        self._out: dict[str, object] = {}
        self._in: dict[str, object] = {}
        try:
            for key, dev in (("a", dev_a), ("b", dev_b)):
                o = sd.OutputStream(device=dev, samplerate=self.rate, channels=1,
                                    dtype="float32", callback=self._make_out_cb(key))
                i = sd.InputStream(device=dev, samplerate=self.rate, channels=1,
                                   dtype="float32", callback=self._make_in_cb(key))
                o.start()
                i.start()
                self._out[key] = o
                self._in[key] = i
        except Exception:
            self.close()
            raise

    def _make_out_cb(self, key: str):
        def cb(outdata, frames, time_info, status):
            if self._play_key == key:
                buf = self._out_buf
                n = min(frames, len(buf) - self._oi)
                if n > 0:
                    outdata[:n] = buf[self._oi:self._oi + n]
                    self._oi += n
                else:
                    n = 0
                outdata[n:] = 0.0
            else:
                outdata[:] = 0.0
        return cb

    def _make_in_cb(self, key: str):
        def cb(indata, frames, time_info, status):
            if self._rec_key == key and self._rec_buf is not None:
                if status:  # overflow/underflow flagged by PortAudio
                    self._overflow += 1
                rec = self._rec_buf
                n = min(frames, len(rec) - self._ri)
                if n > 0:
                    rec[self._ri:self._ri + n] = indata[:n]
                    self._ri += n
                if self._ri >= len(rec):
                    self._done.set()
        return cb

    def _capture(self, out_key: str | None, in_key: str, audio, extra_s: float) -> np.ndarray:
        out = (SoundDeviceAudio._resample(audio, self.fs, self.rate).astype(np.float32).reshape(-1, 1)
               if audio is not None else np.zeros((0, 1), np.float32))
        n_rec = out.shape[0] + int(round(extra_s * self.rate))
        rec = np.zeros((n_rec, 1), np.float32)
        # Arm: set buffers/indices, THEN activate the keys (so a callback never sees a
        # half-set state — keys gate everything and are written last).
        self._out_buf = out
        self._oi = 0
        self._rec_buf = rec
        self._ri = 0
        self._overflow = 0
        self._done.clear()
        self._rec_key = in_key
        self._play_key = out_key
        self._done.wait(timeout=n_rec / self.rate + 2.0)
        self._play_key = None
        self._rec_key = None
        self._rec_buf = None
        return SoundDeviceAudio._resample(rec.ravel(), self.rate, self.fs)

    def play_record(self, audio: np.ndarray, a_to_b: bool = True) -> np.ndarray:
        """Play ``audio`` on card A and record card B (``a_to_b``), or the reverse."""
        return (self._capture("a", "b", audio, self.tail_s) if a_to_b
                else self._capture("b", "a", audio, self.tail_s))

    def record_silence(self, a_to_b: bool, seconds: float) -> np.ndarray:
        """Record the far input with **no** output — for the noise-floor stage."""
        return self._capture(None, "b" if a_to_b else "a", None, seconds)

    @property
    def last_overflow(self) -> int:
        """PortAudio overflow/underflow callbacks during the last capture (0 = clean)."""
        return self._overflow

    def close(self) -> None:
        self._play_key = None
        self._rec_key = None
        for s in list(self._out.values()) + list(self._in.values()):
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        self._out.clear()
        self._in.clear()

    def __enter__(self) -> "TwoCardLink":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def run_transaction(
    audio: np.ndarray,
    fs: float,
    rig: Rig,
    dev: AudioDevice,
    *,
    record_seconds: float | None = None,
    record_fs: float | None = None,
    stamps: dict | None = None,
) -> np.ndarray | None:
    """Key up → play ``audio`` → key down, then optionally record and return audio.

    The PTT always drops in a ``finally`` so a play error never leaves the radio keyed
    — and the drop now goes through :func:`release_ptt`, which retries inside a
    deadline, reconnects around a timed-out command and *verifies*. If the verdict is
    ``UNVERIFIED`` this **fails closed**: it prints the hazard banner and raises
    :class:`PttNotReleased` rather than returning to a loop that would key again over
    a possibly-latched transmitter (R2, todo 0.2).

    ``record_fs`` is the rate to record *at*, defaulting to the transmit rate ``fs``.
    They differ once the ladder spans two sample rates: a burst is played at the rung's
    rate while the capture is taken at the widest rate on the ladder, because a 4 kHz
    capture would irreversibly destroy the top half of a coherent burst (R1/D-2).

    ``stamps`` (optional dict) receives monotonic instants for the turnaround instrument:
    ``ptt_on_start`` / ``ptt_on_done`` around the key command, ``play_done`` when the device
    returned from play, ``release_done`` when :func:`release_ptt` returned, plus
    ``release_verdict`` and ``release_attempts``. Measurement only; nothing reads them back.
    """
    clock = time.monotonic
    if stamps is not None:
        stamps["ptt_on_start"] = clock()
    rig.ptt(True)
    if stamps is not None:
        stamps["ptt_on_done"] = clock()
    try:
        dev.play(audio, fs)
        if stamps is not None:
            stamps["play_done"] = clock()
    finally:
        verdict = release_ptt(rig)          # never raises
        if stamps is not None:
            stamps["release_done"] = clock()
            stamps["release_verdict"] = verdict.value
            stamps["release_attempts"] = getattr(rig, "last_ptt_release_attempts", None)
    if verdict is PttRelease.UNVERIFIED:
        f = ptt_hazard_fields(rig)              # release_ptt already printed the banner
        raise PttNotReleased(
            f"PTT release unverified after {f['attempts']} attempt(s) "
            f"(model={f['model']} device={f['device']} ptt_type={f['ptt_type']}); "
            f"last error: {f['last_error']}")
    if record_seconds is not None:
        return dev.record(record_seconds, fs if record_fs is None else record_fs)
    return None
