"""The stack-sim medium: one process owns the RF timeline, the clock and the noise.

`docs/reference/prd_stack_sim_2026-11-08.md` §2. Real time at 48 kHz in 10 ms blocks, paced by
`time.monotonic`: each block, every station receives the sum of the other stations' *keyed* audio plus AWGN set
by the scenario's SNR schedule for that direction; a keyed station's own receive is muted (half-duplex), and two
keyed stations overlap on the medium, so a collision is a real one. Audio a station plays with PTT off never
reaches the medium (a radio does not radiate it) and is counted.

**The SNR convention** is the project's (`channel_sim.awgn.tx_power`, `snr4k_noise_var` with ``band="real"``):
SNR@4k against the transmitted signal's mean power over its non-silent samples. Each receiver has a constant
noise floor, `snr4k_noise_var(P_REF, 0 dB)`, that never moves when a station keys. Each `play()` arrives as one
message, so the medium knows its exact mean power on arrival: it normalises the message to ``P_REF`` and applies
the schedule's SNR as path gain, so every key-down lands at exactly its scheduled SNR@4k and a schedule moves
the signal, as propagation does, not the noise. (The first build referenced the noise to each transmitter's
running power instead; before a station's first key-down that reference was a guess, and the first CONNECT read
+5.2 dB@4k against a scheduled +12, `passband-sim` offline, 2026-11-08.)

**Modelled drive** (``drive="keyed"``, BACKLOG 2aa, 2026-12-03): normalising each ``play()`` puts every waveform at
the schedule's SNR whatever the station keyed it at, so the robust family's +6.6 dB over the coherent one and the
detected ACK keyed like the anchor never reach a receiver (`docs/bench_results/dack_drive_gap_2026-12-03.md`). With
``keyed`` every play of a station passes one fixed gain, as a rig keys its audio linearly, and the schedule's SNR is
the SNR a named family arrives at (``snr_ref``: ``anchor``, the coherent rung 3 as keyed with no drive set, or
``robust``; `arq.phy.KEYED_POWER_REFERENCES`); every other waveform lands at its keyed power's offset from it.
``normalised`` (the default) is the convention above.

Ground truth goes to a JSONL log: every key-down (station, start, end, mean power), audio without PTT, the
schedule's SNR once a second, and late blocks (the medium's own clock falling behind wall time).

    python -m stacksim.medium --port 8765 --snr 12 --log results/stacksim/medium.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import socket
import threading
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from channel_sim.awgn import snr4k_noise_var

from . import wire

FS = 48000.0
BLOCK = 480
#: The power every key-down is normalised to: rung 3's mean power at the bench's calibrated 0.066 peak
#: (measured through the medium, 2026-11-08), so a station's input sits at a bench-like level. Only a scale.
P_REF = 9.74e-4
#: A block this late against wall time is logged; the stations' clocks are the medium's sample count, so
#: lateness is delivery jitter, never drift.
LATE_S = 0.05
SILENCE = 1e-9
#: A play starts radiating only once this much of it (or all of it, if shorter) has arrived: a jitter buffer, as a
#: sound card's output buffer is. Without it a relay hiccup over the remote responder's ssh tunnel starved the queue
#: 0.13 s into a reply (2026-11-08). The stand-in reports it as output latency (`netsd.OUTPUT_LATENCY_S`), so a
#: station holds PTT until the buffered tail has gone out.
PREBUFFER_S = 0.2

Schedule = Callable[[str, str, float], float]


def piecewise(knots: list[tuple[float, float]]) -> Callable[[float], float]:
    """SNR(t) by linear interpolation between ``(t_s, snr_db)`` knots, held flat outside them."""
    ts = [float(t) for t, _ in knots]
    vs = [float(v) for _, v in knots]
    return lambda t: float(np.interp(float(t), ts, vs))


def parse_knots(spec: str) -> list[tuple[float, float]]:
    """``"12"`` (static) or ``"0:12,60:-6,300:-6,320:12"``."""
    if ":" not in spec:
        return [(0.0, float(spec))]
    return [(float(a), float(b)) for a, b in (p.split(":") for p in spec.split(","))]


@dataclass
class _Station:
    name: str
    sock: socket.socket
    out: "queue.Queue[tuple[int, np.ndarray] | None]" = field(default_factory=queue.Queue)
    tx: list[np.ndarray] = field(default_factory=list)
    tx_lock: threading.Lock = field(default_factory=threading.Lock)
    ptt_wanted: bool = False
    ptt: bool = False
    kd_start: int | None = None
    kd_count: int = 0                    # key-downs so far (the erasure instrument's index)
    erase_logged: bool = False
    kd_sum: float = 0.0
    kd_n: int = 0
    unkeyed_audio_blocks: int = 0
    play_left: int = 0
    play_started: bool = False
    underruns: int = 0
    #: Lockstep: the sample index the station's card would start this play at (its output latency, which real time
    #: pays in wall time); the medium holds the play until then. ``None`` in real time.
    tx_start: int | None = None

    gain: float = 1.0

    def queue_tx(self, x: np.ndarray, p_ref: float, power: float | None = None) -> float | None:
        """Queue audio normalised to ``p_ref``; returns the mean power it was normalised from (the station's drive).

        ``power`` is the whole ``play()``'s mean power from its header, so a play streamed in chunks is scaled as
        one key-down; without it the chunk is its own reference (one ``play()`` sent whole)."""
        if power is None:
            live = np.abs(x) > SILENCE
            power = float(np.mean(x[live].astype(np.float64) ** 2)) if live.any() else None
        self.gain = float(np.sqrt(p_ref / power)) if power else 1.0
        return self.extend_tx(x, power)

    def extend_tx(self, x: np.ndarray, power: float | None = None) -> float | None:
        with self.tx_lock:
            self.tx.append((x * self.gain).astype(np.float32))
        return power

    def take(self, n: int, prebuffer: int = 0, index: int | None = None) -> np.ndarray:
        """The next ``n`` transmit samples (zeros once the queue runs dry, or while a new play fills its buffer)."""
        out = np.zeros(n, dtype=np.float32)
        got = 0
        with self.tx_lock:
            if self.play_left and not self.play_started:
                if self.tx_start is not None and index is not None and index + n <= self.tx_start:
                    return out                      # the card has not started this play yet (both modes)
                queued = sum(c.size for c in self.tx)
                if queued < min(self.play_left, prebuffer):
                    return out
            while got < n and self.tx:
                head = self.tx[0]
                k = min(n - got, head.size)
                out[got:got + k] = head[:k]
                got += k
                if k == head.size:
                    self.tx.pop(0)
                else:
                    self.tx[0] = head[k:]
            # A play that has started radiating announced more audio than has arrived: the medium would radiate
            # silence inside a burst. (Its header arrives just ahead of its first chunk; that wait is not one.)
            short = self.play_started and self.play_left > got and got < n
            self.play_started = (self.play_started or got > 0) and self.play_left - got > 0
            self.play_left = max(0, self.play_left - got)
        if short:
            self.underruns += 1
        return out


class Medium:
    """The shared timeline. ``schedule(tx, rx, t)`` gives the SNR@4k from station ``tx`` to ``rx`` at ``t`` s."""

    def __init__(self, schedule: Schedule, *, fs: float = FS, block: int = BLOCK, seed: int = 0,
                 log_path: str | Path | None = None, p_ref: float = P_REF,
                 fading: dict[tuple[str, str], str] | None = None,
                 drift_hz_s: float = 0.0, drift_cfo_hz: float = 0.0, lockstep_stations: int = 0,
                 erase_after: tuple[str, int, float] | None = None, drive: str = "normalised",
                 snr_ref: str = "anchor"):
        self.schedule = schedule
        if drive not in ("normalised", "keyed"):
            raise ValueError(f"drive must be 'normalised' or 'keyed', got {drive!r}")
        from arq.phy import KEYED_POWER_REFERENCES
        if snr_ref not in KEYED_POWER_REFERENCES:
            raise ValueError(f"snr_ref must be one of {sorted(KEYED_POWER_REFERENCES)}, got {snr_ref!r}")
        # Modelled drive (module docstring): one gain for every play, so the label is ``snr_ref``'s arrival SNR.
        self.drive, self.snr_ref = drive, snr_ref
        self.drive_mismatches = 0
        self.label_power = float(KEYED_POWER_REFERENCES[snr_ref])
        # A transmitter's carrier during a key-down (`stacksim.drift`, BACKLOG 2p): A starts each key-down at
        # +drift_cfo_hz and B at -drift_cfo_hz (two rigs sit opposite each other), each moving drift_hz_s while keyed.
        # Off (0, 0) unless asked for: the audio passes untouched, as before.
        self.drift_rate, self.drift_cfo = float(drift_hz_s), float(drift_cfo_hz)
        # A lost frame with its preamble heard (instrument, BACKLOG 2u D4): station ``erase_after[0]``'s key-down number
        # ``erase_after[1]`` (from 1) reaches no receiver from ``erase_after[2]`` s into it, as the bench's mid-frame
        # capture slips left a located preamble and an undecodable payload. ``None``: the audio passes untouched.
        self.erase_after = None if erase_after is None else (str(erase_after[0]), int(erase_after[1]),
                                                             float(erase_after[2]))
        self._drifts: dict[str, object] = {}
        # Watterson fading per directed path (`stacksim.fading`): (tx, rx) -> a `channel_sim` profile name. A path
        # not named stays AWGN. Each path's fade is built here and advances from the first block both its stations are on.
        self.fading = {k: v for k, v in (fading or {}).items() if v and v != "none"}
        self._fades: dict[tuple[str, str], object] = {}
        self._fade_logged: set[tuple[str, str]] = set()
        self.seed = int(seed)
        self.fs = float(fs)
        self.block = int(block)
        # One noise stream per receiving station (`_noise`), drawn on every block whether or not it is keyed: a
        # station's noise is then a function of the seed, its name and the block alone. One shared stream drawn in
        # station order let a peer's departure, a wall-clock event lockstep does not sequence, shift the remaining
        # station's noise by a block (2t C3, MPM 10 seed 2, 2026-12-12).
        self._noise_rngs: dict[str, np.random.Generator] = {}
        self.p_ref = float(p_ref)
        self.noise_var = snr4k_noise_var(self.p_ref, 0.0, self.fs, band="real")
        self.stations: dict[str, _Station] = {}
        self._lock = threading.Lock()
        # Lockstep (`prd_harnesses_2026-11-25.md` §8): with N > 0 the clock steps only while every connected station's
        # main thread waits past the current sample (`WAIT`), once N stations have each waited once; a computing station
        # holds the medium still, so a decode costs no medium time. 0 is real time, the default.
        self.lockstep_stations = int(lockstep_stations)
        self._waits: dict[str, int] = {}
        self._cv = threading.Condition()
        self._lockstep_started = False
        self._stop = threading.Event()
        self.index = 0
        self.late_blocks = 0
        self._log_f = open(log_path, "a") if log_path else None
        self.keydowns: list[dict] = []
        if self.fading:
            # Built and warmed here, never inside the clock: on `flutter` a lazy build stalled the clock 0.1 s.
            from .fading import StreamingFade, path_seed
            for key, prof in self.fading.items():
                self._fades[key] = StreamingFade(prof, self.fs, path_seed(self.seed, *key))
                self._fades[key].warm()

    # ---- logging -------------------------------------------------------------------------------------- #
    def log(self, event: str, **kw) -> None:
        rec = {"event": event, "t": round(self.index / self.fs, 4), "wall": round(time.time(), 3), **kw}
        if event == "keydown":
            self.keydowns.append(rec)
        if self._log_f:
            self._log_f.write(json.dumps(rec) + "\n")
            self._log_f.flush()

    # ---- connections ---------------------------------------------------------------------------------- #
    def serve(self, host: str = "0.0.0.0", port: int = 8765) -> int:
        """Listen and start the clock; returns the bound port (``port=0`` picks one)."""
        self._srv = socket.create_server((host, port), reuse_port=False)
        self._srv.settimeout(0.2)
        threading.Thread(target=self._accept, name="medium-accept", daemon=True).start()
        threading.Thread(target=self._clock, name="medium-clock", daemon=True).start()
        bound = self._srv.getsockname()[1]
        self.log("serve", host=host, port=bound, fs=self.fs, block=self.block)
        return bound

    def stop(self) -> None:
        self._stop.set()
        for st in list(self.stations.values()):
            st.out.put(None)
        if self._log_f:
            self._log_f.flush()

    def _accept(self) -> None:
        while not self._stop.is_set():
            try:
                sock, addr = self._srv.accept()
            except socket.timeout:
                continue
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            threading.Thread(target=self._reader, args=(sock, addr), daemon=True).start()

    def _reader(self, sock: socket.socket, addr) -> None:
        try:
            kind, payload = wire.recv(sock)
            if kind != wire.HELLO:
                raise ConnectionError(f"expected HELLO, got {kind}")
            name = json.loads(payload)["name"]
            st = _Station(name=name, sock=sock)
            with self._lock:
                self.stations[name] = st
            wire.send_json(sock, wire.HELLO, {"fs": self.fs, "block": self.block, "index": self.index,
                                              "lockstep": self.lockstep_stations > 0})
            threading.Thread(target=self._sender, args=(st,), daemon=True).start()
            self.log("connect", station=name, addr=str(addr[0]))
            while not self._stop.is_set():
                kind, payload = wire.recv(sock)
                if kind == wire.TXHDR:
                    self._on_txhdr(st, json.loads(payload))
                elif kind == wire.TX:
                    st.extend_tx(wire.decode_samples(payload))
                elif kind == wire.PTT:
                    st.ptt_wanted = bool(payload[0])
                elif kind == wire.WAIT:
                    with self._cv:
                        self._waits[name] = int(json.loads(payload)["until"])
                        if os.environ.get("STACKSIM_DEBUG_WAIT"):
                            print(f"medium WAIT {name} until={self._waits[name]} index={self.index}", flush=True)
                        self._cv.notify_all()
                elif kind == wire.CLOCK:
                    clk = json.loads(payload)
                    self.log("clock", station=name, base_index=int(clk["base_index"]), base_wall=float(clk["base_wall"]))
                elif kind == wire.BYE:
                    break
        except (ConnectionError, OSError):
            pass
        finally:
            for nm, s in list(self.stations.items()):
                if s.sock is sock:
                    with self._lock:
                        self.stations.pop(nm, None)
                    s.out.put(None)
                    self.log("disconnect", station=nm)
                    with self._cv:
                        self._waits.pop(nm, None)
                        self._cv.notify_all()

    def _sender(self, st: _Station) -> None:
        """Per-station send queue: a stalled station never blocks the clock or the other station."""
        while True:
            item = st.out.get()
            if item is None:
                return
            try:
                wire.send_rx(st.sock, item[0], item[1])
            except OSError:
                return

    # ---- the clock ------------------------------------------------------------------------------------ #
    def _lockstep_ready(self) -> bool:
        """Every connected station waits past the current sample (and, before the first step, N of them have)."""
        with self._lock:
            names = list(self.stations)
        if not names:
            return False
        if not self._lockstep_started:
            if len(names) < self.lockstep_stations or any(n not in self._waits for n in names):
                return False
            self._lockstep_started = True
            self.log("lockstep", stations=sorted(names))
        return all(self._waits.get(n, -1) > self.index for n in names)

    def _clock_lockstep(self) -> None:
        next_log = 0.0
        while not self._stop.is_set():
            with self._cv:
                while not self._stop.is_set() and not self._lockstep_ready():
                    self._cv.wait(0.5)
            if self._stop.is_set():
                return
            self.step()
            t = self.index / self.fs
            if t >= next_log:
                next_log = t + 1.0
                names = sorted(self.stations)
                self.log("snr", pairs={f"{a}>{b}": round(self.schedule(a, b, t), 2)
                                       for a in names for b in names if a != b})

    def _clock(self) -> None:
        if self.lockstep_stations > 0:
            return self._clock_lockstep()
        t0 = time.monotonic()
        next_log = 0.0
        while not self._stop.is_set():
            due = t0 + (self.index + self.block) / self.fs
            lag = time.monotonic() - due
            if lag < 0:
                time.sleep(-lag)
            elif lag > LATE_S:
                self.late_blocks += 1
                self.log("late", lag_s=round(lag, 3))
            self.step()
            t = self.index / self.fs
            if t >= next_log:
                next_log = t + 1.0
                names = sorted(self.stations)
                self.log("snr", pairs={f"{a}>{b}": round(self.schedule(a, b, t), 2)
                                       for a in names for b in names if a != b})

    def _on_txhdr(self, st: _Station, hdr: dict) -> None:
        """A play's header: its drive, its length, and when the card starts it. Lockstep names the sample (``start``);
        real time names the card's latency from the header's arrival (``delay_s``, 2026-11-26), so both modes key the
        audio when the stand-in card says they do (`prd_harnesses_2026-11-25.md` §9 item 1)."""
        st.gain = self.play_gain(hdr.get("power"))
        with st.tx_lock:
            st.play_left += int(hdr["samples"])
            if "start" in hdr:
                st.tx_start = int(hdr["start"])
            elif "delay_s" in hdr:
                st.tx_start = self.index + int(round(float(hdr["delay_s"]) * self.fs))
        self.log("tx", station=st.name, samples=int(hdr["samples"]), drive_power=hdr.get("power"),
                 **({"arrival_offset_db": round(10.0 * np.log10(float(hdr["power"]) / self.label_power), 2)}
                    if self.drive == "keyed" and hdr.get("power") else {}))
        if self.drive == "keyed" and hdr.get("power"):
            # The keyed model's premise is that a station keys the shipped drive, whose families sit at
            # `KEYED_POWER_REFERENCES`. A play far from both (a station run with `--tx-peak`, which put every play 16.7 dB
            # under the label on 2026-12-03) is logged, so a run on the wrong drive cannot read as a valid one.
            from arq.phy import KEYED_POWER_REFERENCES
            near = min(abs(10.0 * np.log10(float(hdr["power"]) / p)) for p in KEYED_POWER_REFERENCES.values())
            if near > 1.5:
                self.drive_mismatches += 1
                self.log("drive_off_reference", station=st.name, power=float(hdr["power"]), off_db=round(near, 2))

    def play_gain(self, power: float | None) -> float:
        """The gain one play reaches the medium with: to ``P_REF`` from its own power (``normalised``), or the one
        fixed gain that puts ``snr_ref``'s keyed power at ``P_REF`` (``keyed``), so a play keyed ``d`` dB above that
        family arrives ``d`` dB above the schedule's SNR."""
        if self.drive == "keyed":
            return float(np.sqrt(self.p_ref / self.label_power))
        return float(np.sqrt(self.p_ref / power)) if power else 1.0

    def step(self) -> dict[str, np.ndarray]:
        """Advance one block: radiate keyed audio, mix, add noise, deliver. Returns what each station received."""
        n, i0 = self.block, self.index
        t = i0 / self.fs
        with self._lock:
            sts = list(self.stations.values())
        radiated: dict[str, np.ndarray] = {}
        for st in sts:
            before = st.underruns
            blk = st.take(n, prebuffer=int(PREBUFFER_S * self.fs), index=i0)
            if st.underruns != before and (st.underruns == 1 or st.underruns % 50 == 0):
                self.log("tx_underrun", station=st.name, count=st.underruns)
            if st.ptt_wanted != st.ptt:
                self._edge(st, st.ptt_wanted, i0)
            if st.ptt and (self.drift_rate or self.drift_cfo):
                blk = self._drift(st.name).process(blk).astype(np.float32)
            if st.ptt and self.erase_after is not None and st.name == self.erase_after[0] \
                    and st.kd_count == self.erase_after[1] and st.kd_start is not None \
                    and (i0 - st.kd_start) / self.fs >= self.erase_after[2]:
                if not st.erase_logged:
                    st.erase_logged = True
                    self.log("erased", station=st.name, keydown=st.kd_count, t_from=round(t, 4))
                blk = np.zeros_like(blk)
            if st.ptt:
                live = np.abs(blk) > SILENCE
                if live.any():
                    st.kd_sum += float(np.sum(blk[live].astype(np.float64) ** 2))
                    st.kd_n += int(live.sum())
                radiated[st.name] = blk
            elif np.any(np.abs(blk) > SILENCE):
                st.unkeyed_audio_blocks += 1
                if st.unkeyed_audio_blocks == 1 or st.unkeyed_audio_blocks % 100 == 0:
                    self.log("audio_without_ptt", station=st.name, blocks=st.unkeyed_audio_blocks)
        faded: dict[tuple[str, str], np.ndarray] = {}
        if self.fading:
            silent = np.zeros(n, dtype=np.float32)
            for s in sts:
                for rx in sts:
                    key = (s.name, rx.name)
                    if s is rx or key not in self.fading:
                        continue
                    fade = self._fades[key]
                    if key not in self._fade_logged:
                        self._fade_logged.add(key)
                        self.log("fading", tx=s.name, rx=rx.name, profile=self.fading[key])
                    # Every block, keyed or not: the path fades in real time and the filter's tail drains.
                    faded[key] = fade.process(radiated.get(s.name, silent))
        got = {}
        for rx in sts:
            noise = self._noise(rx.name, n)
            if rx.ptt:
                y = np.zeros(n, dtype=np.float32)
            else:
                y = np.sqrt(self.noise_var) * noise
                for s in sts:
                    if s is not rx and (s.name in radiated or (s.name, rx.name) in faded):
                        # Normalised to P_REF on arrival against a 0 dB noise floor, so the path gain is the SNR.
                        sig = faded.get((s.name, rx.name))
                        if sig is None:
                            sig = radiated[s.name]
                        y += sig * 10.0 ** (self.schedule(s.name, rx.name, t) / 20.0)
                y = y.astype(np.float32)
            got[rx.name] = y
            rx.out.put((i0, y))
        self.index += n
        return got

    def _noise(self, name: str, n: int) -> np.ndarray:
        """The next ``n`` unit-variance noise samples of ``name``'s own stream, seeded by the medium's seed and the
        station's name, so no other station's presence, departure or key-down moves it."""
        g = self._noise_rngs.get(name)
        if g is None:
            g = self._noise_rngs[name] = np.random.default_rng([self.seed, zlib.crc32(name.encode())])
        return g.standard_normal(n)

    def _drift(self, name: str):
        d = self._drifts.get(name)
        if d is None:
            from .drift import KeydownDrift
            sign = -1.0 if name == "B" else 1.0
            d = self._drifts[name] = KeydownDrift(self.fs, self.drift_rate, sign * self.drift_cfo)
        return d

    def _edge(self, st: _Station, on: bool, index: int) -> None:
        st.ptt = on
        if self.drift_rate or self.drift_cfo:
            (self._drift(st.name).key_on if on else self._drift(st.name).key_off)()
        if on:
            st.kd_start, st.kd_sum, st.kd_n = index, 0.0, 0
            st.kd_count += 1
            return
        mean_p = st.kd_sum / st.kd_n if st.kd_n else None
        start = st.kd_start if st.kd_start is not None else index
        self.log("keydown", station=st.name, t_start=round(start / self.fs, 4), t_end=round(index / self.fs, 4),
                 mean_power=mean_p, live_samples=st.kd_n)
        st.kd_start, st.kd_sum, st.kd_n = None, 0.0, 0


def collisions(keydowns: list[dict]) -> list[dict]:
    """Every pair of key-downs from different stations that overlap in time."""
    out = []
    for i, a in enumerate(keydowns):
        for b in keydowns[i + 1:]:
            if a["station"] != b["station"]:
                ov = min(a["t_end"], b["t_end"]) - max(a["t_start"], b["t_start"])
                if ov > 0:
                    out.append({"a": a["station"], "b": b["station"], "t": max(a["t_start"], b["t_start"]),
                                "overlap_s": round(ov, 3)})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--snr", default="12", help="SNR@4k schedule, both directions (a `stacksim.scenarios` spec)")
    ap.add_argument("--snr-ab", default=None, help="station A to B only (overrides --snr for that direction)")
    ap.add_argument("--snr-ba", default=None, help="station B to A only")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--fading", default=None, help="Watterson profile on both paths (good, moderate, poor, flutter, ...)")
    ap.add_argument("--fading-ab", default=None, help="station A to B only (overrides --fading; 'none' for AWGN)")
    ap.add_argument("--fading-ba", default=None, help="station B to A only")
    ap.add_argument("--drift-hz-s", type=float, default=0.0, help="each transmitter's carrier drift while keyed (Hz/s)")
    ap.add_argument("--drift-cfo-hz", type=float, default=0.0, help="A's carrier offset at key-on (B gets the negative)")
    ap.add_argument("--erase-after", default=None, metavar="STATION:K:S",
                    help="instrument: station's K-th key-down (from 1) reaches no receiver from S s into it")
    ap.add_argument("--drive", choices=("normalised", "keyed"), default="normalised",
                    help="keyed: every play of a station passes one gain, so families arrive at their keyed power's offset")
    ap.add_argument("--snr-ref", choices=("anchor", "robust"), default="anchor",
                    help="with --drive keyed: the family whose arrival SNR the schedule names")
    ap.add_argument("--log", default=None)
    ap.add_argument("--duration", type=float, default=None, help="stop after this many seconds")
    ap.add_argument("--lockstep-stations", type=int, default=0,
                    help="lockstep: step only while every station waits, once this many have (0: real time)")
    a = ap.parse_args(argv)
    from .scenarios import parse
    both = parse(a.snr)
    per = {("A", "B"): parse(a.snr_ab) if a.snr_ab else both, ("B", "A"): parse(a.snr_ba) if a.snr_ba else both}
    if a.log:
        Path(a.log).parent.mkdir(parents=True, exist_ok=True)
    fading = {("A", "B"): a.fading_ab or a.fading, ("B", "A"): a.fading_ba or a.fading}
    m = Medium(lambda tx, rx, t: per.get((tx, rx), both)(t), seed=a.seed, log_path=a.log, fading=fading,
               drift_hz_s=a.drift_hz_s, drift_cfo_hz=a.drift_cfo_hz, lockstep_stations=a.lockstep_stations,
               erase_after=(lambda p: (p[0], int(p[1]), float(p[2])))(a.erase_after.split(":")) if a.erase_after else None,
               drive=a.drive, snr_ref=a.snr_ref)
    m.log("scenario", erase_after=a.erase_after, snr=a.snr, snr_ab=a.snr_ab, snr_ba=a.snr_ba, fading=a.fading, fading_ab=a.fading_ab,
          fading_ba=a.fading_ba, drift_hz_s=a.drift_hz_s, drift_cfo_hz=a.drift_cfo_hz,
          lockstep_stations=a.lockstep_stations, drive=a.drive, snr_ref=a.snr_ref)
    port = m.serve(a.host, a.port)
    print(f"stacksim medium on {a.host}:{port}, {m.fs:g} Hz, {m.block}-sample blocks, SNR {a.snr} dB@4k", flush=True)
    try:
        t0 = time.monotonic()
        while a.duration is None or time.monotonic() - t0 < a.duration:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    m.stop()
    print(json.dumps({"keydowns": len(m.keydowns), "collisions": collisions(m.keydowns),
                      "late_blocks": m.late_blocks}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
