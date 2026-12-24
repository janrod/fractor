"""Datagram tunnel — IP packet ↔ Fractor modem frame, validated offline (no OS/radio)."""
from __future__ import annotations

import numpy as np

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig
from net.tunnel import PacketCodec, pump_rx, pump_tx
from radio.tun import MockTun

FS = 48000.0


class _Wire:
    """A trivial in-order transport (a queue) — stands in for the radio link in the pump test."""

    def __init__(self):
        self.q = []

    def send(self, bits):
        self.q.append(np.asarray(bits).copy())

    def recv(self):
        return self.q.pop(0) if self.q else None


def test_codec_roundtrip_and_mtu():
    codec = PacketCodec()
    pkt = bytes(range(84))  # a ping-sized packet
    bits = codec.encode(pkt)
    assert bits is not None and bits.size == codec.k
    assert codec.decode(bits) == pkt
    # oversized -> None (the TUN MTU must be <= codec.mtu)
    assert codec.encode(bytes(codec.mtu + 1)) is None
    assert codec.mtu >= 84  # ping fits


def test_pump_moves_a_packet_between_interfaces():
    codec = PacketCodec()
    tx_tun, rx_tun, wire = MockTun(), MockTun(), _Wire()
    pkt = b"\x45\x00" + bytes(range(40))  # looks like an IPv4 header + payload
    tx_tun.inject(pkt)
    assert pump_tx(tx_tun, wire, codec) is True      # framed + queued
    assert pump_tx(tx_tun, wire, codec) is False     # nothing left to send
    assert pump_rx(rx_tun, wire, codec) is True       # unframed + delivered
    assert rx_tun.received() == [pkt]


def test_ip_packet_crosses_the_modem_loopback():
    """The real point: an IP packet survives encode -> PHY -> AWGN -> decode -> unframe, bit-exact."""
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=25, alpha=0.8)
    ota = OTALink(TurboLink(code, il, dec, TurboLinkConfig(n_taps=2, n_turbo=8, auto_taps=True)),
                  PassbandModem(), OTALinkConfig(ls=16, m=16))
    codec = PacketCodec(k=code.k)
    rng = np.random.default_rng(0)
    pkt = bytes(rng.integers(0, 256, 96).tolist())    # a 96-byte packet (< MTU)

    bits = codec.encode(pkt)
    audio, meta = ota.transmit(bits)
    audio = np.concatenate([np.zeros(2000), np.asarray(audio, float), np.zeros(2000)])
    s = np.mean(audio ** 2); n0 = s / 10 ** (18 / 10) * (FS / 2) / 4000.0
    audio = audio + np.sqrt(n0) * rng.standard_normal(audio.size)
    res, _ = ota.receive(audio, meta)
    assert codec.decode(res.message_bits) == pkt
