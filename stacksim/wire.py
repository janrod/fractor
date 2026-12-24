"""The medium's TCP framing: one byte of type, four of length, then the payload.

Kept tiny on purpose: the medium and every station's stand-in `sounddevice` speak it, possibly across machines
(`prd_stack_sim_2026-11-08.md` §2), and anything clever here is a place for the two ends to drift.
"""
from __future__ import annotations

import json
import socket
import struct

import numpy as np

HELLO = 1      # station -> medium: {"name": ...}; medium -> station: {"fs": ..., "block": ...}
TX = 2         # station -> medium: float32 samples to key out from the next block
PTT = 3        # station -> medium: one byte, 0 or 1
RX = 4         # medium -> station: uint64 first-sample index, then float32 samples
BYE = 5
TXHDR = 6      # station -> medium: {"samples": n, "power": p} for the play() whose audio follows as TX chunks
WAIT = 7       # station -> medium (lockstep): {"until": sample index} its main thread waits for (`stacksim.vclock`)
CLOCK = 8      # station -> medium (lockstep): {"base_index", "base_wall"}, where its clock went live, for the scorer

_HEAD = struct.Struct("!BI")
_INDEX = struct.Struct("!Q")


def pack(kind: int, payload: bytes) -> bytes:
    return _HEAD.pack(kind, len(payload)) + payload


def send(sock: socket.socket, kind: int, payload: bytes) -> None:
    sock.sendall(pack(kind, payload))


def send_json(sock: socket.socket, kind: int, obj: dict) -> None:
    send(sock, kind, json.dumps(obj).encode())


def send_rx(sock: socket.socket, index: int, block: np.ndarray) -> None:
    send(sock, RX, _INDEX.pack(int(index)) + np.asarray(block, dtype="<f4").tobytes())


def _read_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            raise ConnectionError("medium connection closed")
        buf += part
    return bytes(buf)


def recv(sock: socket.socket) -> tuple[int, bytes]:
    kind, n = _HEAD.unpack(_read_exact(sock, _HEAD.size))
    return kind, _read_exact(sock, n)


def decode_rx(payload: bytes) -> tuple[int, np.ndarray]:
    (index,) = _INDEX.unpack(payload[:_INDEX.size])
    return index, np.frombuffer(payload[_INDEX.size:], dtype="<f4").astype(np.float32)


def decode_samples(payload: bytes) -> np.ndarray:
    return np.frombuffer(payload, dtype="<f4").astype(np.float32)
