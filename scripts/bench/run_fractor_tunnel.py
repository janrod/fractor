#!/usr/bin/env python3
"""Fractor IP tunnel — carry IP packets over the radio (SSH/IP-over-radio piece #1).

`--loopback` sends a **real ICMP echo request (ping)** through the Fractor PHY + AWGN in-process
(no root, no radio) and verifies it arrives bit-exact — the "hello world" of IP-over-Fractor.
The real path (a macOS `utun` interface bridged to the radio) is stubbed below; it needs sudo and
the half-duplex pump — the turn protocol, docs/reference/prd_turn_protocol.md. See docs/archive/ssh_over_radio.md.

    python scripts/bench/run_fractor_tunnel.py --loopback
"""
from __future__ import annotations

import argparse
import socket
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fec.bp_decoder import BPDecoder  # noqa: E402
from fec.interleaver import Interleaver  # noqa: E402
from fec.ldpc import LDPCCode  # noqa: E402
from modem.otalink import OTALink, OTALinkConfig  # noqa: E402
from modem.passband import PassbandModem  # noqa: E402
from modem.turbo_link import TurboLink, TurboLinkConfig  # noqa: E402
from net.tunnel import PacketCodec, pump_rx, pump_tx  # noqa: E402
from radio.tun import MockTun  # noqa: E402

FS = 48000.0


def _cksum(b: bytes) -> int:
    if len(b) % 2:
        b += b"\x00"
    s = sum(int.from_bytes(b[i:i + 2], "big") for i in range(0, len(b), 2))
    s = (s >> 16) + (s & 0xFFFF)
    return (~(s + (s >> 16))) & 0xFFFF


def make_ping(src="10.73.0.1", dst="10.73.0.2", ident=0x1234, seq=1, payload=b"FRACTOR-PING") -> bytes:
    """A real IPv4 + ICMP echo-request packet (correct checksums)."""
    icmp = struct.pack("!BBHHH", 8, 0, 0, ident, seq) + payload
    icmp = struct.pack("!BBHHH", 8, 0, _cksum(icmp), ident, seq) + payload
    total = 20 + len(icmp)
    hdr = (0x45, 0, total, 0, 0, 64, 1, 0, socket.inet_aton(src), socket.inet_aton(dst))
    ip = struct.pack("!BBHHHBBH4s4s", *hdr)
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, total, 0, 0, 64, 1, _cksum(ip),
                     socket.inet_aton(src), socket.inet_aton(dst))
    return ip + icmp


class _ModemWire:
    """A datagram transport over the Fractor PHY + AWGN (stands in for the radio, loopback)."""

    def __init__(self, snr_db=18.0, seed=0):
        code = LDPCCode.from_802_11n("1/2")
        il = Interleaver(code.n, seed=1)
        dec = BPDecoder(code.H, max_iter=25, alpha=0.8)
        self.ota = OTALink(TurboLink(code, il, dec, TurboLinkConfig(n_taps=2, n_turbo=8, auto_taps=True)),
                           PassbandModem(), OTALinkConfig(ls=16, m=16))
        _a, self.meta = self.ota.transmit(np.zeros(code.k, int))
        self.snr, self.rng, self.q = snr_db, np.random.default_rng(seed), []

    def send(self, bits):
        audio, _ = self.ota.transmit(bits)
        a = np.concatenate([np.zeros(2000), np.asarray(audio, float), np.zeros(2000)])
        n0 = np.mean(a ** 2) / 10 ** (self.snr / 10) * (FS / 2) / 4000.0
        self.q.append(a + np.sqrt(n0) * self.rng.standard_normal(a.size))

    def recv(self):
        if not self.q:
            return None
        res, _ = self.ota.receive(self.q.pop(0), self.meta)
        return res.message_bits


def loopback(snr_db: float) -> int:
    print(f"=== Fractor IP tunnel — LOOPBACK (PHY + AWGN @ {snr_db:.0f} dB, no radio/root) ===")
    codec = PacketCodec()
    tx, rx, wire = MockTun(mtu=codec.mtu), MockTun(mtu=codec.mtu), _ModemWire(snr_db)
    ping = make_ping(seq=1)
    print(f"host A: ping 10.73.0.2  ({len(ping)} B ICMP echo) → tunnel  (MTU {codec.mtu})")
    tx.inject(ping)
    pump_tx(tx, wire, codec)        # A: packet → frame → PHY
    pump_rx(rx, wire, codec)        # B: PHY → frame → packet → interface
    got = rx.received()
    ok = got == [ping]
    if ok:
        typ, _c, _ck, ident, seq = struct.unpack("!BBHHH", got[0][20:28])
        print(f"host B: received ICMP type={typ} id=0x{ident:04x} seq={seq}  "
              f"src={socket.inet_ntoa(got[0][12:16])} dst={socket.inet_ntoa(got[0][16:20])}")
    print(f"=== {'*** IP PACKET CROSSED THE FRACTOR LINK (bit-exact) ***' if ok else 'FAILED'} ===")
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--loopback", action="store_true", help="offline: ping across PHY+AWGN (no hardware)")
    ap.add_argument("--snr", type=float, default=18.0)
    args = ap.parse_args(argv)
    if args.loopback:
        return loopback(args.snr)
    print("Real tunnel (utun ↔ radio) is piece #2 (needs sudo + the half-duplex pump). "
          "Use --loopback to validate the packet path now. See docs/archive/ssh_over_radio.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
