"""Datagram tunnel — carry IP packets over a Fractor radio frame (the IP-over-radio "hello world").

Piece #1 of the SSH/IP-over-radio stretch goal (docs/archive/ssh_over_radio.md). A TUN interface hands us
raw **IP packets**; this frames each one into a Fractor **modem frame** (an ``arq.frame.Frame`` DATA
payload → the LDPC block the PHY sends), and unframes the other way. The frame's CRC-16 means a
corrupted packet is *dropped*, not written to the interface as garbage — exactly what a datagram
tunnel wants (ping tolerates the odd loss; reliability/streaming is piece #2).

MTU: one packet per frame keeps it simple, so the tunnel MTU = the frame payload capacity
(``Frame.max_payload_bytes(k)`` — 110 B at k=972 with the v4 header). Set the TUN device MTU to this so the OS never
hands us an oversized packet (ping/interactive shell packets are well under it). Fragmentation of
larger packets is a later refinement.

Pure logic (Frame pack/unpack) — no OS/radio here, so it is unit-tested against an AWGN modem
loopback. The TUN device (`radio/tun.py`) and the radio transport are wired by the runner. Two-way
operation over the air waits on the turn protocol (docs/reference/prd_turn_protocol.md).

PARKED: this module, and the whole ``net/`` package with it, is reached by nothing the
station runs (reachability register ``ip_tunnel``, added by the 2026-09-21 audit). The only
callers in the repo are ``net/tests/test_tunnel.py`` and the archived one-off
``scripts/bench/run_fractor_tunnel.py``; no script and no module on
``scripts/stations/station_v0_03.py``'s import closure names it. It went unregistered for the
whole life of the register, which is the orphan class the register exists to catch — the
2026-09-05 review counted thirteen inside `arq/` and `modem/` and never looked at `net/`.

Parked rather than deleted, and the difference matters here. The codec is pure
:mod:`arq.frame` logic with no wire format of its own, it still round-trips under test, and
the blocker its own paragraph above records — "two-way operation over the air waits on the
turn protocol" — has since been REMOVED: :mod:`arq.turn` ships and flies. So this is a
resumable stretch goal whose prerequisite arrived, not a dead end. What it is NOT is
evidence: nothing here has carried an IP packet over a radio, and the MTU arithmetic
(110 B at k=972) has never been checked against a real path's frame-loss rate.
"""
from __future__ import annotations

import numpy as np

from arq.frame import Frame, FrameType

__all__ = ["PacketCodec", "pump_tx", "pump_rx"]


class PacketCodec:
    """IP packet bytes ↔ modem-frame bits (an ``arq.frame.Frame`` DATA block)."""

    def __init__(self, k: int = 972):
        self.k = k
        self.mtu = Frame.max_payload_bytes(k)

    def encode(self, ip_packet: bytes) -> np.ndarray | None:
        """IP packet -> k message bits for the PHY (None if it exceeds the MTU)."""
        if len(ip_packet) > self.mtu:
            return None  # oversized — set the TUN MTU <= self.mtu (fragmentation is future work)
        return Frame(type=FrameType.DATA, payload=bytes(ip_packet)).to_bits(self.k)

    def decode(self, bits: np.ndarray) -> bytes | None:
        """Decoded k bits -> IP packet, or None if CRC-invalid / not a DATA frame.

        ``from_bits`` may return a Frame, a ``VersionMismatch`` (a foreign-version frame,
        frame v4 §3.2), or None; only a real DATA Frame yields a packet.
        """
        f = Frame.from_bits(bits)
        if not isinstance(f, Frame) or f.type is not FrameType.DATA:
            return None
        return f.payload


def pump_tx(tun, transport, codec: PacketCodec) -> bool:
    """Read one packet from ``tun``, frame it, send via ``transport``. False if nothing to send.

    ``tun``: object with ``read()->bytes|None``. ``transport``: object with ``send(bits)``.
    """
    pkt = tun.read()
    if not pkt:
        return False
    bits = codec.encode(pkt)
    if bits is None:
        return False  # dropped oversized packet
    transport.send(bits)
    return True


def pump_rx(tun, transport, codec: PacketCodec) -> bool:
    """Receive one frame from ``transport``, unframe, write the packet to ``tun``. False if none."""
    bits = transport.recv()
    if bits is None:
        return False
    pkt = codec.decode(bits)
    if pkt is None:
        return False  # CRC-dropped — the point of the tunnel (don't inject garbage)
    tun.write(pkt)
    return True
