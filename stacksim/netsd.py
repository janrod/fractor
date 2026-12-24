"""A stand-in for the `sounddevice` module, speaking to the stack-sim medium over TCP.

`docs/reference/prd_stack_sim_2026-11-08.md` §2. The launcher installs it as ``sys.modules["sounddevice"]``
before the station imports anything, so `radio.hardware.SoundDeviceAudio` and
`radio.streaming.SoundCardStreamingCapture` run exactly as shipped: their ring reads, buffer, resampling and
overflow accounting see blocks from the medium instead of PortAudio. It holds only the subset the
deployable calls (`query_devices`, `default`, `play`, `rec`, `playrec`, `wait`, `InputStream`); the duplex
`Stream` and persistent `OutputStream` raise, since the station's non-duplex path never opens them and a silent
fake would hide it if it did.

Two devices: index 0 "stacksim in" (1 input) and index 1 "stacksim out" (1 output), at the medium's rate. PTT
is read from the station's own rigctld (`set_rigctld`) every 10 ms and reported to the medium, which radiates
only keyed audio.

Configured by ``STACKSIM_MEDIUM=host:port`` and ``STACKSIM_NAME`` (or :func:`configure`).
"""
from __future__ import annotations

import json
import os
import socket
import threading
import time
from types import SimpleNamespace

import numpy as np

from . import wire

#: The rigctld PTT poll period. A backstop only: the launcher reports each `HamlibRig.ptt` call at once, so this
#: catches only an un-key from elsewhere (the PTT guard). It was 10 ms, a Python thread taking the interpreter lock
#: 100 times a second that a real station does not run; it slowed the station's own decodes (2026-11-08).
PTT_POLL_S = 0.2
#: The output side's latency: the medium's jitter buffer (`stacksim.medium.PREBUFFER_S`) plus one block, as a sound
#: card's output latency. `wait` and the station's PTT release then follow the medium's real end of the play.
OUTPUT_LATENCY_S = 0.2 + 0.02
#: `play` frames its audio as chunks this long, joins them into one buffer and hands it to a single `sendall`, which
#: runs in the kernel with the interpreter lock released: the medium parses chunk by chunk, so it radiates from the
#: first, and nothing the station's Python does can starve the rest. A real `sd.play` hands the whole buffer to
#: PortAudio's C side for the same reason. Three earlier forms failed (2026-11-08): one message per play (an 84 s
#: CONNECT, 16 MB, took 2.2 s to cross the LAN, so the medium radiated it late and past PTT); chunks paced 0.3 s ahead
#: from a Python thread (a decode held the lock longer, and the medium radiated 50-110 ms of silence inside real
#: bursts); and chunks sent all at once from a Python thread (starved after the first ~100 ms by a C call holding
#: the lock, `test_a_play_survives_the_station_holding_the_interpreter_lock`). The `sendall` runs in the caller.
PLAY_CHUNK_S = 0.1


class PortAudioError(Exception):
    pass


class CallbackFlags:
    """PortAudio's per-callback status: the medium never over- or under-runs a station."""

    input_underflow = input_overflow = output_underflow = output_overflow = priming_output = False

    def __bool__(self) -> bool:
        return False


class DeviceList(list):
    def __str__(self) -> str:
        return "\n".join(f"{'>' if i == 0 else ' '} {i} {d['name']}, stack-sim ({d['max_input_channels']} in, "
                         f"{d['max_output_channels']} out)" for i, d in enumerate(self))


class _Client:
    def __init__(self, host: str, port: int, name: str):
        self.name = name
        self.sock = socket.create_connection((host, port))
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.send_lock = threading.Lock()
        with self.send_lock:
            wire.send_json(self.sock, wire.HELLO, {"name": name})
        kind, payload = wire.recv(self.sock)
        hello = json.loads(payload)
        self.fs = float(hello["fs"])
        self.block = int(hello["block"])
        # Lockstep (`stacksim.vclock`): the medium's sample count is this process's clock, and the main thread's waits
        # are reported to the medium (`send_wait`).
        self.lockstep = bool(hello.get("lockstep", False))
        self.cv = threading.Condition()
        self.vindex = int(hello.get("index", 0))
        self.closed = False
        self.lock = threading.Lock()
        self.streams: list[InputStream] = []
        self.recs: list[dict] = []
        self.play_end = 0.0
        self.last_index = None
        self.gaps = 0
        self.ptt_reported: bool | None = None
        threading.Thread(target=self._reader, name="stacksim-rx", daemon=True).start()

    def _reader(self) -> None:
        while True:
            try:
                kind, payload = wire.recv(self.sock)
            except (ConnectionError, OSError):
                with self.cv:
                    self.closed = True
                    self.cv.notify_all()
                return
            if kind != wire.RX:
                continue
            index, blk = wire.decode_rx(payload)
            if self.last_index is not None and index != self.last_index + blk.size:
                self.gaps += 1
            self.last_index = index
            with self.lock:
                streams = list(self.streams)
                for r in self.recs:
                    if r["start"] is None:
                        r["start"] = index
                    k = min(blk.size, r["buf"].shape[0] - r["n"])
                    r["buf"][r["n"]:r["n"] + k, 0] = blk[:k]
                    r["n"] += k
                    if r["n"] >= r["buf"].shape[0]:
                        r["done"].set()
                self.recs = [r for r in self.recs if not r["done"].is_set()]
            for s in streams:
                s._feed(index, blk)
            with self.cv:
                self.vindex = index + blk.size
                self.cv.notify_all()

    def send(self, kind: int, payload: bytes) -> None:
        with self.send_lock:
            wire.send(self.sock, kind, payload)

    def send_wait(self, until: int) -> None:
        """Lockstep: this station's main thread waits for the medium's sample ``until``."""
        if self.lockstep:
            if os.environ.get("STACKSIM_DEBUG_WAIT"):
                import sys as _sys, traceback as _tb
                _sys.stderr.write(f"WAIT until={until} vindex={self.vindex} from {_tb.extract_stack()[-3].name}\n")
            with self.send_lock:
                wire.send_json(self.sock, wire.WAIT, {"until": int(until)})

    def send_clock(self, base_index: int, base_wall: float) -> None:
        """Lockstep: where this process's clock went live (`stacksim.vclock`), for the scorer."""
        with self.send_lock:
            wire.send_json(self.sock, wire.CLOCK, {"base_index": int(base_index), "base_wall": float(base_wall)})

    def ptt(self, on: bool) -> None:
        if on != self.ptt_reported:
            self.ptt_reported = on
            self.send(wire.PTT, bytes([1 if on else 0]))


_client: _Client | None = None
_client_lock = threading.Lock()
#: The process clock `stacksim.vclock.install` put in place (lockstep only; set by the station shim).
VCLOCK = None


def configure(host: str, port: int, name: str) -> _Client:
    global _client
    with _client_lock:
        _client = _Client(host, int(port), name)
    return _client


def client() -> _Client:
    global _client
    with _client_lock:
        if _client is None:
            spec = os.environ.get("STACKSIM_MEDIUM")
            if not spec:
                raise PortAudioError("stack-sim: STACKSIM_MEDIUM (host:port) is not set")
            host, port = spec.rsplit(":", 1)
            _client = _Client(host, int(port), os.environ.get("STACKSIM_NAME", socket.gethostname()))
        return _client


def set_rigctld(port: int, host: str = "127.0.0.1") -> None:
    """Report this station's PTT to the medium from its own rigctld (Hamlib's ``t``), every 10 ms."""
    c = client()
    if c.lockstep:
        # Lockstep: the station's own PTT calls report at once (the shim's hook), and this backstop raced them: it read
        # rigctld keyed just before the station's unkey reached it, reported keyed after the station reported off, and
        # its 0.2 s sleeps on the medium's clock held the transmitter keyed into the peer's reply (2026-11-26, +1.0-1.4 s
        # on a key-down). An un-key from elsewhere (the PTT guard) means the station died, which ends the run anyway.
        return

    def poll() -> None:
        s = None
        while True:
            try:
                if s is None:
                    s = socket.create_connection((host, int(port)), timeout=1.0)
                    f = s.makefile("rwb")
                f.write(b"t\n")
                f.flush()
                line = f.readline().strip()
                if line in (b"0", b"1"):
                    c.ptt(line == b"1")
            except OSError:
                s = None
                time.sleep(0.2)
                continue
            time.sleep(PTT_POLL_S)

    threading.Thread(target=poll, name="stacksim-ptt", daemon=True).start()


# ---- the sounddevice surface ---------------------------------------------------------------------------- #
default = SimpleNamespace(device=[0, 1], samplerate=None, channels=None, dtype=None, latency=None)


def _devices(fs: float) -> DeviceList:
    common = {"hostapi": 0, "default_samplerate": fs, "default_low_input_latency": 0.01,
              "default_low_output_latency": 0.01, "default_high_input_latency": 0.02,
              "default_high_output_latency": 0.02}
    return DeviceList([{"name": "stacksim in", "index": 0, "max_input_channels": 1, "max_output_channels": 0,
                        **common},
                       {"name": "stacksim out", "index": 1, "max_input_channels": 0, "max_output_channels": 1,
                        **common}])


def query_devices(device=None, kind=None):
    devs = _devices(client().fs)
    if kind == "input":
        return devs[0]
    if kind == "output":
        return devs[1]
    if device is None:
        return devs
    if isinstance(device, str):
        hits = [d for d in devs if device.lower() in d["name"].lower()]
        if len(hits) != 1:
            raise ValueError(f"stack-sim: no unique device {device!r}")
        return hits[0]
    return devs[int(device)]


def _check_rate(samplerate) -> None:
    if samplerate is not None and abs(float(samplerate) - client().fs) > 1e-6:
        raise PortAudioError(f"stack-sim: the medium runs at {client().fs:g} Hz, not {samplerate}")


def play(data, samplerate=None, device=None, blocking=False, **_kw) -> None:
    c = client()
    _check_rate(samplerate)
    x = np.asarray(data, dtype=np.float32).reshape(-1)
    now = time.monotonic()
    with c.lock:
        start = max(now, c.play_end) + (OUTPUT_LATENCY_S if c.play_end <= now else 0.0)
        c.play_end = start + x.size / c.fs
    live = np.abs(x) > 1e-9
    power = float(np.mean(x[live].astype(np.float64) ** 2)) if live.any() else None
    n = int(PLAY_CHUNK_S * c.fs)
    raw = x.astype("<f4")
    hdr = {"samples": int(x.size), "power": power}
    if c.lockstep and VCLOCK is not None and VCLOCK.live:
        hdr["start"] = VCLOCK.index_at(start)   # lockstep: the card's output latency, in the medium's samples
    else:
        # Real time: the same latency, as a delay the medium counts from the header's arrival. Before 2026-11-26 the
        # medium radiated a play as soon as its prebuffer filled, about 0.21 s before the card said it would, and the
        # station held PTT that long past its audio (`prd_harnesses_2026-11-25.md` §9 item 1).
        hdr["delay_s"] = max(0.0, start - now)
    buf = wire.pack(wire.TXHDR, json.dumps(hdr).encode()) + b"".join(
        wire.pack(wire.TX, raw[i:i + n].tobytes()) for i in range(0, x.size, n))

    # In the caller, before returning: a thread would need the interpreter lock to start, and a station's decode can
    # hold it. The call returns once the kernel has taken the buffer (milliseconds locally, ~2 s for an 84 s frame
    # over the LAN, well inside its own airtime); the medium radiates from the first chunk on.
    with c.send_lock:
        c.sock.sendall(buf)
    if blocking:
        wait()


def rec(frames, samplerate=None, channels=1, dtype="float32", device=None, blocking=False, **_kw):
    c = client()
    _check_rate(samplerate)
    buf = np.zeros((int(frames), int(channels)), dtype=np.float32)
    r = {"buf": buf, "n": 0, "start": None, "done": threading.Event()}
    with c.lock:
        c.recs.append(r)
    if blocking:
        wait()
    return buf


def playrec(data, samplerate=None, channels=1, dtype="float32", device=None, blocking=False, **_kw):
    x = np.asarray(data, dtype=np.float32)
    out = rec(x.shape[0], samplerate=samplerate, channels=channels, dtype=dtype)
    play(x, samplerate=samplerate)
    if blocking:
        wait()
    return out


def wait(ignore_errors=True):
    c = client()
    while True:
        with c.lock:
            pending = [r["done"] for r in c.recs]
            left = c.play_end - time.monotonic()
        if left > 0:
            time.sleep(min(left, 0.05))
            continue
        if pending:
            for ev in pending:
                ev.wait(1.0)
            continue
        return None


def stop(ignore_errors=True):
    c = client()
    with c.lock:
        c.play_end = time.monotonic()
        for r in c.recs:
            r["done"].set()
        c.recs = []


class InputStream:
    """A blocking input stream on "stacksim in": the medium's blocks queue here, as PortAudio's blocking path queues
    its native callback's audio in its own ring, and `read` takes them (BACKLOG 2t, `prd_capture_ring_2026-12-12.md`).

    A block is queued before the client advances its sample count (`_Client._recv`), so in lockstep a station's main
    thread, woken at that count, finds the block already readable whichever thread then reads it. The medium never
    overruns a station: `read` reports no overflow.

    A callback stream is served too, as it was before 2t: every revision before 2026-12-12 opens one, and
    `scripts/stacksim/lockstep_diff.py` runs both revisions under this one harness. Its blocks are re-cut to
    ``blocksize`` and handed to the callback on the client's receive thread, before the sample count advances."""

    def __init__(self, device=None, samplerate=None, channels=1, dtype="float32", blocksize=0,
                 callback=None, latency=None, **_kw):
        self._c = client()
        _check_rate(samplerate)
        self.samplerate = self._c.fs
        self.channels = int(channels)
        self.blocksize = int(blocksize) or self._c.block
        self.callback = callback
        self.device = device
        self.latency = 0.01
        self.active = False
        self.closed = False
        self._pend = np.zeros(0, dtype=np.float32)
        self._pend_index = 0
        self._cv = threading.Condition()
        self._q: list[np.ndarray] = []
        self._avail = 0
        self.time = 0.0

    def _feed(self, index: int, blk: np.ndarray) -> None:
        if not self.active:
            return
        if self.callback is not None:
            self._feed_callback(index, blk)
            return
        with self._cv:
            self._q.append(np.asarray(blk, dtype=np.float32))
            self._avail += int(blk.size)
            self.time = (index + blk.size) / self._c.fs
            self._cv.notify_all()

    def _feed_callback(self, index: int, blk: np.ndarray) -> None:
        if self._pend.size == 0:
            self._pend_index = index
        self._pend = np.concatenate([self._pend, blk])
        while self._pend.size >= self.blocksize:
            out = self._pend[:self.blocksize].reshape(-1, 1)
            if self.channels > 1:
                out = np.repeat(out, self.channels, axis=1)
            t = self._pend_index / self._c.fs
            self.time = t
            ti = SimpleNamespace(inputBufferAdcTime=t, currentTime=t + self.blocksize / self._c.fs,
                                 outputBufferDacTime=0.0)
            self.callback(out, self.blocksize, ti, CallbackFlags())
            self._pend = self._pend[self.blocksize:]
            self._pend_index += self.blocksize

    @property
    def read_available(self) -> int:
        with self._cv:
            return self._avail

    def read(self, frames: int):
        """``(data, overflowed)``: ``frames`` samples, shape ``(frames, channels)``, blocking until they are queued."""
        if self.callback is not None:
            raise PortAudioError("stack-sim: read on a callback stream")
        n = int(frames)
        with self._cv:
            while self._avail < n and not self.closed:
                self._cv.wait(0.5)
            if self._avail < n:
                raise PortAudioError("stack-sim: read on a closed stream")
            parts, need = [], n
            while need:
                head = self._q[0]
                if head.size <= need:
                    parts.append(head)
                    self._q.pop(0)
                    need -= head.size
                else:
                    parts.append(head[:need])
                    self._q[0] = head[need:]
                    need = 0
            self._avail -= n
        out = (np.concatenate(parts) if len(parts) > 1 else parts[0]).reshape(-1, 1)
        if self.channels > 1:
            out = np.repeat(out, self.channels, axis=1)
        return out, False

    def start(self) -> None:
        self.active = True
        with self._c.lock:
            if self not in self._c.streams:
                self._c.streams.append(self)
        if self._c.lockstep and VCLOCK is not None:
            VCLOCK.go_live()          # the capture is open: the bring-up is done, the medium's clock is this process's

    def stop(self, ignore_errors=True) -> None:
        self.active = False

    def abort(self, ignore_errors=True) -> None:
        self.stop()

    def close(self, ignore_errors=True) -> None:
        self.stop()
        with self._cv:
            self.closed = True
            self._cv.notify_all()
        with self._c.lock:
            if self in self._c.streams:
                self._c.streams.remove(self)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class OutputStream:
    def __init__(self, *a, **kw):
        raise PortAudioError("stack-sim: a persistent OutputStream is not modelled (the station plays with play())")


class Stream:
    def __init__(self, *a, **kw):
        raise PortAudioError("stack-sim: a duplex Stream is not modelled; the medium exposes separate in and out "
                             "devices, so the station's non-duplex path applies")
