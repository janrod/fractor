"""Payload compression — the effective-throughput lever (PACTOR-4's PMC analogue).

PACTOR-4's headline 10,500 bps on plain text is not a faster PHY — it is its raw
~5.5 kbps carrying **compressed** text (SCS calls it PMC, Pactor Message Compression).
The same lever applies here: compress the message before it is framed and sent, so a
given PHY throughput delivers more user bytes per second. Text over HF (Winlink email,
forms, weather) compresses ~2:1 or better, which is where PACTOR-4's ~2× effective gain
comes from.

This module is a small, self-describing lossless codec applied to the whole message
(not per frame — like PMC, so the model sees the entire stream). It is **best-effort**:
it tries several standard algorithms and keeps the smallest, tagging the result with a
one-byte method id, and falls back to STORED whenever compression would not shrink the
data (already-compressed blobs, tiny messages) — so a compressed message is never larger
than the raw one. Decompression reads the tag; the caller needs no side information.
"""

from __future__ import annotations

import bz2
import lzma
import zlib

__all__ = ["compress", "decompress", "Method", "compression_ratio", "DecompressionError",
           "MAX_DECOMPRESSED_BYTES", "STREAM_CRC_BYTES", "seal_stream", "open_stream",
           "StreamIntegrityError"]

# Hard ceiling on what :func:`decompress` will ever produce. The blob is reassembled off the
# air -- untrusted bytes -- and every codec here amplifies: measured 2026-09-23, 50 MiB of
# zeros compresses to 81 B under BZ2, and a BZ2 blob may be a concatenation of such streams,
# so one 110-byte frame payload expanded without a bound to ~60 MiB and a 1 kB message to
# gigabytes (docs/bench_results/parser_fuzzing_2026-09-23.md). 16 MiB is ~8 h of rung 0's
# 4.6 kbps, far above any message this link carries, so no legitimate transfer is affected.
MAX_DECOMPRESSED_BYTES = 16 * 1024 * 1024


class DecompressionError(ValueError):
    """The one documented rejection of :func:`decompress`: not a valid, complete stream, an
    unknown method tag, or an expansion past the output bound.

    A ``ValueError`` subclass, so a caller that caught ``ValueError`` (the old unknown-method
    path) is unaffected. The codecs' own ``zlib.error`` / ``lzma.LZMAError`` / ``OSError`` are
    folded into it, so untrusted input has exactly one failure type.
    """


class Method:
    STORED = 0      # no compression (raw bytes follow)
    DEFLATE = 1     # zlib/DEFLATE — small headers, good on short messages
    BZ2 = 2         # BWT — strong on natural-language text
    LZMA = 3        # LZMA — best ratio on longer text, larger header
    DEFLATE_DICT = 4  # DEFLATE primed with a shared ham/English dictionary (PMC-style)


# A small preset dictionary of common amateur-radio and English fragments, known to both
# ends (never transmitted — like PACTOR-4's PMC model). DEFLATE matches against it, which
# is what lets *short* messages compress well (a general compressor has nothing to point
# back to yet). Most-valuable / most-frequent fragments go last (nearest the data, where
# DEFLATE's back-references are cheapest).
_HAM_DICT = (
    b"altimeter barometer dewpoint pressure temperature conditions visibility "
    b"advisory forecast position course speed knots latitude longitude "
    b"Priority Routine Immediate Welfare Emergency request contact simplex repeater "
    b"Field Day check-in traffic message number Duluth Minnesota "
    b"0600 1800Z 2100Z 146.520 14.105 7.074 MHz falling rising steady "
    b"the and for you are with that this have from your will they "
    b"From: To: Subject: Subj: report all well aboard next sched "
    b"stop de QTH QSL QSO QRZ RST 599 579 73 88 CQ CQ CQ ")


def _deflate_dict(data: bytes) -> bytes:
    c = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, _HAM_DICT)
    return c.compress(data) + c.flush()


def _bomb(limit: int) -> DecompressionError:
    return DecompressionError(f"decompressed output exceeds the {limit}-byte bound")


def _deflate_d(blob: bytes, limit: int) -> bytes:
    """Bounded ``zlib.decompress``: below ``limit`` it accepts exactly the same set (a
    truncated stream raises; bytes after the end of stream are ignored)."""
    d = zlib.decompressobj()
    out = d.decompress(blob, limit + 1)
    if len(out) > limit:
        raise _bomb(limit)
    if not d.eof:
        raise DecompressionError("incomplete or truncated DEFLATE stream")
    return out


def _deflate_dict_d(blob: bytes, limit: int = MAX_DECOMPRESSED_BYTES) -> bytes:
    """Bounded dictionary-primed raw DEFLATE. Below ``limit`` it returns exactly what the
    unbounded ``decompress(blob) + flush()`` did -- including for a TRUNCATED stream, which
    that returns as a silent prefix. That is reported, not changed here (it is session
    behaviour): docs/bench_results/parser_fuzzing_2026-09-23.md."""
    d = zlib.decompressobj(-15, _HAM_DICT)
    out = d.decompress(blob, limit + 1)
    if len(out) > limit:
        raise _bomb(limit)
    out += d.flush()
    if len(out) > limit:
        raise _bomb(limit)
    return out


def _bz2_d(blob: bytes, limit: int) -> bytes:
    """Bounded ``bz2.decompress``, mirroring CPython's multi-stream loop: every concatenated
    stream is decoded, non-bzip2 bytes after the first stream are ignored, and a stream that
    ends before its end-of-stream marker raises."""
    results: list[bytes] = []
    total = 0
    data = blob
    while data:
        dec = bz2.BZ2Decompressor()
        try:
            res = dec.decompress(data, max_length=limit - total + 1)
        except OSError:
            if results:
                break
            raise
        total += len(res)
        if total > limit:
            raise _bomb(limit)
        results.append(res)
        if not dec.eof:
            raise DecompressionError(
                "Compressed data ended before the end-of-stream marker was reached")
        data = dec.unused_data
    return b"".join(results)


def _lzma_raw(data: bytes) -> bytes:
    # LZMA with no container header (raw stream) to avoid the ~13-byte .xz overhead.
    filt = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME}]
    return lzma.compress(data, format=lzma.FORMAT_RAW, filters=filt)


def _lzma_raw_d(blob: bytes, limit: int = MAX_DECOMPRESSED_BYTES) -> bytes:
    """Bounded ``lzma.decompress(format=FORMAT_RAW)``, mirroring CPython's stream loop."""
    filt = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME}]
    results: list[bytes] = []
    total = 0
    data = blob
    while True:
        dec = lzma.LZMADecompressor(lzma.FORMAT_RAW, None, filt)
        try:
            res = dec.decompress(data, max_length=limit - total + 1)
        except lzma.LZMAError:
            if results:
                break
            raise
        total += len(res)
        if total > limit:
            raise _bomb(limit)
        results.append(res)
        if not dec.eof:
            raise DecompressionError(
                "Compressed data ended before the end-of-stream marker was reached")
        data = dec.unused_data
        if not data:
            break
    return b"".join(results)


def compress(data: bytes) -> bytes:
    """Compress ``data`` to a self-describing blob (1-byte method tag + body).

    Tries DEFLATE / BZ2 / LZMA and keeps whichever is smallest; if none beats the raw
    size, stores the data uncompressed (so the output never exceeds ``len(data)+1``).
    """
    candidates = [
        (Method.DEFLATE, zlib.compress(data, 9)),
        (Method.DEFLATE_DICT, _deflate_dict(data)),
        (Method.BZ2, bz2.compress(data, 9)),
        (Method.LZMA, _lzma_raw(data)),
    ]
    method, body = min(candidates, key=lambda mb: len(mb[1]))
    if len(body) >= len(data):  # compression didn't help -> store raw
        method, body = Method.STORED, data
    return bytes([method]) + body


def decompress(blob: bytes, max_output: int = MAX_DECOMPRESSED_BYTES) -> bytes:
    """Inverse of :func:`compress`. Reads the method tag and restores the bytes.

    ``blob`` is untrusted -- it is reassembled off the air -- so this never produces more than
    ``max_output`` bytes of expansion and never raises anything but
    :class:`DecompressionError`. Below the bound it accepts and returns exactly what the
    stdlib one-shot decoders did. STORED is not amplifying (output is the input) and is
    passed through unchanged.
    """
    if not blob:
        return b""
    method, body = blob[0], blob[1:]
    if method == Method.STORED:
        return body
    try:
        if method == Method.DEFLATE:
            return _deflate_d(body, max_output)
        if method == Method.DEFLATE_DICT:
            return _deflate_dict_d(body, max_output)
        if method == Method.BZ2:
            return _bz2_d(body, max_output)
        if method == Method.LZMA:
            return _lzma_raw_d(body, max_output)
    except DecompressionError:
        raise
    except (zlib.error, lzma.LZMAError, OSError, EOFError, ValueError) as exc:
        raise DecompressionError(f"corrupt method-{method} stream: {exc}") from exc
    raise DecompressionError(f"unknown compression method {method}")


def compression_ratio(data: bytes) -> float:
    """Ratio ``len(raw) / len(compressed)`` for ``data`` (>1 means it shrank)."""
    if not data:
        return 1.0
    return len(data) / len(compress(data))



# ---- end-to-end message integrity (owner gate 2026-09-28, item 3) -------------------------- #
#
# The frame layer checks each frame with CRC-16, and nothing above it checked the MESSAGE. A
# below-floor decode whose header survived and whose payload did not passes that CRC at 2^-16
# and its bytes entered the delivered stream every time it did
# (docs/bench_results/false_accept_2026-09-27.md, session leg). The end-to-end argument
# (Saltzer, Reed & Clark 1984) says the check belongs at the end points, and the incumbents put
# one there: STANAG 5066 carries a CRC-32 over the data of every D_PDU, and Winlink's B2F
# carries a checksum per message above ARDOP / VARA / PACTOR, whose own CRCs are per frame
# (docs/reference/prior_art_arq.md, "End-to-end integrity").
#
# The check rides INSIDE the payload stream, as a 4-byte trailer after the (possibly
# compressed) message and before chunking, so the frame header and every frame's layout are
# unchanged. Its presence is negotiated by `CAP_STREAM_CRC32` in the CONNECT capability byte
# (arq/turn.py): a peer that does not advertise it gets the old stream, byte for byte.
#
# The CRC is over the DELIVERED message -- the bytes after decompression -- not over the wire
# stream. Measured 2026-09-28 (`scripts/run_integrity_session.py`): a CRC over the compressed
# stream refused 40 transfers of 4800 tampered text sessions whose corruption the decompressor
# never saw (a flipped bit DEFLATE does not read), each of which the unchecked receiver
# delivered bit-exact. The user's bytes are what the check exists to protect, so they are what
# it covers; a stream that fails to decompress fails the check too, which also closes the
# silent truncated-prefix decode of `DEFLATE_DICT` that fuzzing reported
# (docs/bench_results/parser_fuzzing_2026-09-23.md).

#: Width of the end-to-end check, bytes. CRC-32/ISO-HDLC (``zlib.crc32``, IEEE 802.3), big-endian.
STREAM_CRC_BYTES = 4


class StreamIntegrityError(ValueError):
    """The reassembled message's CRC-32 does not match its trailer, or the stream does not
    decode: the message is corrupt and must not be delivered."""


def seal_stream(stream: bytes, message: bytes | None = None) -> bytes:
    """``stream`` + the CRC-32 of ``message`` -- what the sender chunks when the check is agreed.

    ``stream`` is what goes on the wire (the compressed blob, or the message itself when it is
    sent stored); ``message`` is what the receiver will deliver, and defaults to ``stream``.
    An empty stream stays empty: no message, nothing to seal, and no completion marker will
    ever ride it (``TurnSession`` sends no DATA for it).
    """
    if not stream:
        return b""
    plain = stream if message is None else message
    return stream + (zlib.crc32(plain) & 0xFFFFFFFF).to_bytes(STREAM_CRC_BYTES, "big")


def open_stream(sealed: bytes, decode=None) -> bytes:
    """Strip the trailer, decode the rest (``decode(body)``, identity when ``None``), verify the
    CRC-32 over the decoded message and return it; raise :class:`StreamIntegrityError` on a
    mismatch, a decode failure, or a stream too short to carry a trailer.

    Detection: every burst of <= 32 bits in the message at any length; every error pattern of
    weight <= 3 up to ~91 600 message bits (~11 KB; Koopman's Hamming-distance tables for
    0x04C11DB7); anything else passes with probability ~2^-32. It runs only on frames CRC-16
    already accepted, so a corrupt frame must defeat both.
    """
    if len(sealed) < STREAM_CRC_BYTES:
        raise StreamIntegrityError(
            f"stream of {len(sealed)} B is shorter than its {STREAM_CRC_BYTES}-byte check")
    body, trailer = sealed[:-STREAM_CRC_BYTES], sealed[-STREAM_CRC_BYTES:]
    if decode is not None:
        try:
            body = decode(body)
        except DecompressionError as exc:
            raise StreamIntegrityError(f"stream does not decode: {exc}") from exc
    want = int.from_bytes(trailer, "big")
    got = zlib.crc32(body) & 0xFFFFFFFF
    if got != want:
        raise StreamIntegrityError(
            f"end-to-end CRC-32 mismatch over {len(body)} B: computed {got:08x}, "
            f"trailer {want:08x}")
    return body
