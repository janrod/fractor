"""TUN network interface — the OS side of the IP-over-radio tunnel (net/tunnel.py).

A TUN device is a virtual network interface: the kernel routes IP packets to it, we read them as
raw bytes, frame them onto the radio, and write received packets back so they re-enter the stack.
``MockTun`` is an in-memory stand-in (unit-tested, no OS/root); ``Utun`` is the real macOS interface
(both field machines are Macs) — it needs **sudo** to create the interface, so it is exercised on the
hardware, not in CI.
"""
from __future__ import annotations

import subprocess
from collections import deque

# Derive the default MTU from the frame format rather than hardcoding it, so a
# header change (e.g. v2 -> v3) cannot silently leave the TUN device oversized.
from arq.frame import Frame as _Frame
_DEFAULT_MTU = _Frame.max_payload_bytes(972)

__all__ = ["MockTun", "Utun"]


class MockTun:
    """In-memory TUN stand-in. ``inject`` a packet as if the OS sent it; ``received`` are the packets
    the tunnel delivered back to the OS. Lets the tunnel be tested with no interface or root."""

    def __init__(self, mtu: int = _DEFAULT_MTU):
        self.mtu = mtu
        self._to_send: deque[bytes] = deque()
        self._delivered: deque[bytes] = deque()

    # tunnel-facing API (matches Utun) ------------------------------------ #
    def read(self) -> bytes | None:
        return self._to_send.popleft() if self._to_send else None

    def write(self, packet: bytes) -> None:
        self._delivered.append(bytes(packet))

    # test-facing helpers ------------------------------------------------- #
    def inject(self, packet: bytes) -> None:
        self._to_send.append(bytes(packet))

    def received(self) -> list[bytes]:
        return list(self._delivered)


class Utun:  # pragma: no cover - needs root + a real interface
    """macOS ``utun`` interface. Packets carry a 4-byte address-family header (AF_INET) which is
    stripped on read / prepended on write. Requires sudo to create; set the point-to-point IPs and
    MTU with ``configure``. Untested in CI — run on the field Macs."""

    AF_INET = 2
    CTLIOCGINFO = 0xC0644E03
    UTUN_CONTROL_NAME = b"com.apple.net.utun_control"

    def __init__(self, unit: int = 5, mtu: int = _DEFAULT_MTU):
        import fcntl
        import socket
        import struct
        self._socket = socket
        self.mtu = mtu
        s = socket.socket(socket.PF_SYSTEM, socket.SOCK_DGRAM, socket.SYSPROTO_CONTROL)
        info = struct.pack("I96s", 0, self.UTUN_CONTROL_NAME)
        info = fcntl.ioctl(s, self.CTLIOCGINFO, info)
        ctl_id = struct.unpack("I96s", info)[0]
        s.connect((ctl_id, unit + 1))  # sc_unit = unit+1  → interface utun<unit>
        s.setblocking(False)
        self.sock = s
        self.name = f"utun{unit}"

    def configure(self, local_ip: str, peer_ip: str) -> None:
        subprocess.run(["sudo", "ifconfig", self.name, local_ip, peer_ip,
                        "mtu", str(self.mtu), "up"], check=True)

    def read(self) -> bytes | None:
        try:
            data = self.sock.recv(self.mtu + 4)
        except BlockingIOError:
            return None
        return data[4:] if len(data) > 4 else None  # strip the AF header

    def write(self, packet: bytes) -> None:
        import struct
        self.sock.send(struct.pack("!I", self.AF_INET) + bytes(packet))

    def close(self) -> None:
        self.sock.close()
