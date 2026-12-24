"""The 72-bit chunk-index layout frame v4 and v5 shared, for tests that replay a burst those versions flew.

Frame v7 (`docs/reference/prd_data_unit_2026-10-11.md` §6.7) cannot emit this layout and reports a CRC-valid one as an
un-upgraded peer rather than parsing it. A test whose subject is the receive pipeline on a traced or recorded v4 burst
(not the wire format) parses it as the build that flew it: :func:`parse_as_flown` stands in for ``Frame.from_bits``.
"""
from __future__ import annotations

import numpy as np

from arq.frame import Frame, FrameType, _crc16

_LEGACY_HEADER_BYTES = 9


def legacy_bytes(f: Frame, version: int = 4) -> bytes:
    """``f`` in the 72-bit layout under ``version``: header, payload, CRC-16."""
    val = (version & 0xF) << 68 | (int(f.type) & 7) << 65 | (f.seq & 0xFF) << 57 | (f.ack_seq & 0xFF) << 49
    val |= (f.rate_idx & 0x1F) << 44 | (f.snr_q & 0xFF) << 36
    val |= (f.session_id & 0xFF) << 20 | f._flag_bits() << 15 | (f.burst_len & 0x1F) << 10 | len(f.payload)
    body = val.to_bytes(_LEGACY_HEADER_BYTES, "big") + f.payload
    return body + _crc16(body).to_bytes(2, "big")


def legacy_bits(f: Frame, k: int, version: int = 4) -> np.ndarray:
    """``f`` in the 72-bit layout, zero-padded to a ``k``-bit block."""
    raw = np.unpackbits(np.frombuffer(legacy_bytes(f, version), dtype=np.uint8))
    if raw.size > k:
        raise ValueError(f"frame ({raw.size} bits) exceeds PHY block ({k} bits)")
    out = np.zeros(int(k), dtype=np.uint8)
    out[:raw.size] = raw
    return out


def parse_as_flown(original):
    """A ``Frame.from_bits`` that parses the 72-bit layout (nibbles 4 and 5) and defers everything else to
    ``original``. Install with ``monkeypatch.setattr(Frame, "from_bits", classmethod(parse_as_flown(...)))``."""
    def from_bits(cls, bits, session_id=None, frontier=None):
        b = np.asarray(bits, dtype=np.uint8)
        raw = np.packbits(b[: (b.size // 8) * 8]).tobytes()
        if len(raw) >= _LEGACY_HEADER_BYTES + 2 and (raw[0] >> 4) in (4, 5):
            val = int.from_bytes(raw[:_LEGACY_HEADER_BYTES], "big")
            n = val & 0x3FF
            end = _LEGACY_HEADER_BYTES + n
            if end + 2 <= len(raw) and _crc16(raw[:end]) == int.from_bytes(raw[end:end + 2], "big"):
                flags = (val >> 15) & 0x1F
                return cls(type=FrameType((val >> 65) & 7), seq=(val >> 57) & 0xFF, ack_seq=(val >> 49) & 0xFF,
                           rate_idx=(val >> 44) & 0x1F, snr_q=(val >> 36) & 0xFF,
                           session_id=(val >> 20) & 0xFF, stream_complete=bool(flags & 16),
                           more_queued=bool(flags & 8), end_of_turn=bool(flags & 4), compressed=bool(flags & 2),
                           more_fragments=bool(flags & 1), burst_len=(val >> 10) & 0x1F,
                           payload=raw[_LEGACY_HEADER_BYTES:end])
        return original(bits, session_id=session_id, frontier=frontier)
    return from_bits
