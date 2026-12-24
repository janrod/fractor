"""Property-based fuzzing of every parser that consumes off-the-air bytes (WS-T T9).

Anything decoded off the air is hostile input: another station, a noise block that happens to
pass a 16-bit CRC (one in 65 536), or a deliberately shaped frame. Mercury ships five libFuzzer
targets for exactly this surface; this is Fractor's equivalent, in ``hypothesis``.

Targets, and the rejection each one documents:

* :meth:`arq.frame.Frame.from_bits` -- ``Frame | VersionMismatch | None``, never raises.
* :func:`arq.compression.decompress` -- ``bytes`` or :class:`DecompressionError`, bounded output.
* :class:`arq.turn.TurnSession` -- ``on_burst`` over arbitrary CRC-VALID frames (every header
  field at every value, CONNECT payloads included) never raises, and whatever it emits in
  reply still serialises. A CRC-valid frame is the adversary's cheapest input: a peer just
  sends it.

Properties: (1) arbitrary input -> a valid object or the documented rejection, nothing else;
(2) round trip on valid input; (3) mutation of a valid encoding (bit flips, truncation,
extension) is rejected where the design says the CRC protects it. Detail and findings:
``docs/bench_results/parser_fuzzing_2026-09-23.md``.

Profiles: the committed default is derandomized and small (runs in seconds, reproducible in
CI). ``FRACTOR_FUZZ=deep`` selects a long randomized run for local soak.
"""

from __future__ import annotations

import bz2
import lzma
import os
import tracemalloc
import zlib

import numpy as np
import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, example, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from arq.compression import (  # noqa: E402
    MAX_DECOMPRESSED_BYTES, DecompressionError, Method, compress, decompress)
from arq.frame import HEADER_BITS, Frame, FrameType, VersionMismatch  # noqa: E402
from arq.turn import TurnConfig, TurnRole, TurnSession  # noqa: E402

settings.register_profile(
    "fractor-ci", max_examples=150, derandomize=True, deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
settings.register_profile(
    "fractor-deep", max_examples=int(os.environ.get("FRACTOR_FUZZ_EXAMPLES", "20000")),
    derandomize=False, deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
settings.load_profile("fractor-deep" if os.environ.get("FRACTOR_FUZZ") == "deep"
                      else "fractor-ci")

K = 972  # the anchor block: every coherent rung's information block
MAX_PAYLOAD = Frame.max_payload_bytes(K)

bit_arrays = st.lists(st.integers(0, 1), min_size=0, max_size=1200).map(
    lambda b: np.asarray(b, dtype=int))


@st.composite
def frames(draw, session_id=None, max_payload=MAX_PAYLOAD):
    """Any frame the v9 emitter can produce -- every field at every legal value."""
    return Frame(
        type=draw(st.sampled_from(list(FrameType))),
        seq=draw(st.integers(0, 255)),
        ack_seq=draw(st.integers(0, 255)),
        rate_idx=draw(st.integers(0, 15)),          # 4 bits since v9
        snr_q=draw(st.integers(-63, 63)) & 0xFF,    # the 7-bit field since v9's one decider
        cmd_rung=draw(st.integers(0, 15)),
        cmd_count=draw(st.integers(0, 7)),
        cmd_tier=draw(st.integers(0, 3)),
        session_id=draw(st.integers(0, 255)) if session_id is None else session_id,
        more_fragments=draw(st.booleans()),
        compressed=draw(st.booleans()),
        end_of_turn=draw(st.booleans()),
        more_queued=draw(st.booleans()),
        stream_complete=draw(st.booleans()),
        burst_len=draw(st.integers(0, 63)),         # 6 bits since v9
        payload=draw(st.binary(max_size=max_payload)),
    )


def _same_wire(a: Frame, b: Frame) -> bool:
    """Equality over the serialized fields (``robust`` is Python-side only)."""
    return a.to_bytes() == b.to_bytes()


# --------------------------------------------------------------------------------------------- #
# Frame v4
# --------------------------------------------------------------------------------------------- #
@given(bit_arrays)
@example(np.zeros(0, dtype=int))
@example(np.ones(K, dtype=int))           # nibble 15: reserved, v3-layout CRC path
@example(np.zeros(K, dtype=int))          # nibble 0: unattributable
def test_frame_from_bits_never_raises_and_accepts_only_what_it_would_emit(bits):
    got = Frame.from_bits(bits)
    assert got is None or isinstance(got, (Frame, VersionMismatch))
    if isinstance(got, Frame):
        # An accepted frame is exactly the bytes on the wire: re-serialising it reproduces the
        # received prefix, so no field was silently masked, clamped or defaulted.
        wire = got.to_bytes()
        raw = np.packbits(bits[: (bits.size // 8) * 8].astype(np.uint8)).tobytes()
        assert raw[: len(wire)] == wire
    if isinstance(got, VersionMismatch):
        assert got.seen != 4 and got.seen not in (12, 13, 14, 15)


@given(frames(), st.integers(0, 256))
def test_frame_round_trip(f, slack):
    k = f.frame_bits + slack
    back = Frame.from_bits(f.to_bits(k))
    assert isinstance(back, Frame) and _same_wire(back, f)


@given(frames(), st.data())
def test_frame_bit_flips_outside_the_length_field_are_always_rejected(f, data):
    """CRC-16/CCITT has Hamming distance 4 at these lengths, so 1..3 flips inside the CRC'd
    span are always detected -- PROVIDED the flips leave the length field alone (the length
    field decides where the CRC is read from; see the next test)."""
    bits = f.to_bits(f.frame_bits)
    length_bits = range(HEADER_BITS - 10, HEADER_BITS)
    candidates = [i for i in range(f.frame_bits) if i not in length_bits]
    idx = data.draw(st.lists(st.sampled_from(candidates), min_size=1, max_size=3, unique=True))
    bits = bits.copy()
    bits[idx] ^= 1
    got = Frame.from_bits(bits)
    assert not isinstance(got, Frame), f"corrupted frame accepted: flips at {idx}"


@given(frames(), st.data())
def test_frame_length_field_flips_never_raise(f, data):
    """A flipped length bit moves the CRC window. Rejection is then probabilistic (~2^-16,
    like any CRC framing), so the property is only 'no crash, and anything accepted is
    self-consistent' -- the ordinary residual of a CRC-16, not a parser defect."""
    bits = f.to_bits(K)
    idx = data.draw(st.lists(st.integers(HEADER_BITS - 10, HEADER_BITS - 1),
                             min_size=1, max_size=3, unique=True))
    bits = bits.copy()
    bits[idx] ^= 1
    got = Frame.from_bits(bits)
    assert got is None or isinstance(got, (Frame, VersionMismatch))


@given(frames(), st.data())
def test_frame_truncation_is_rejected_and_extension_is_ignored(f, data):
    bits = f.to_bits(f.frame_bits)
    cut = data.draw(st.integers(0, f.frame_bits - 1))
    assert not isinstance(Frame.from_bits(bits[:cut]), Frame)
    tail = np.asarray(data.draw(st.lists(st.integers(0, 1), max_size=200)), dtype=int)
    back = Frame.from_bits(np.concatenate([bits, tail]))
    assert isinstance(back, Frame) and _same_wire(back, f)


# --------------------------------------------------------------------------------------------- #
# Decompression -- the one parser here whose output size an attacker chooses
# --------------------------------------------------------------------------------------------- #
_LZMA_FILT = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME}]


def _reference_decompress(blob: bytes) -> bytes:
    """The pre-2026-09-23 unbounded implementation, kept as the differential oracle."""
    method, body = blob[0], blob[1:]
    if method == Method.STORED:
        return body
    if method == Method.DEFLATE:
        return zlib.decompress(body)
    if method == Method.DEFLATE_DICT:
        from arq.compression import _HAM_DICT
        d = zlib.decompressobj(-15, _HAM_DICT)
        return d.decompress(body) + d.flush()
    if method == Method.BZ2:
        return bz2.decompress(body)
    if method == Method.LZMA:
        return lzma.decompress(body, format=lzma.FORMAT_RAW, filters=_LZMA_FILT)
    raise ValueError(method)


def _valid_blob(method: int, data: bytes) -> bytes:
    if method == Method.DEFLATE:
        body = zlib.compress(data, 9)
    elif method == Method.DEFLATE_DICT:
        from arq.compression import _deflate_dict
        body = _deflate_dict(data)
    elif method == Method.BZ2:
        body = bz2.compress(data, 9)
    elif method == Method.LZMA:
        body = lzma.compress(data, format=lzma.FORMAT_RAW, filters=_LZMA_FILT)
    else:
        body = data
    return bytes([method]) + body


# A 1 MiB-of-zeros BZ2 stream is ~40 B; concatenated streams are one valid BZ2 blob.
_BZ2_MIB = bz2.compress(b"\0" * (1 << 20), 9)


@given(st.binary(max_size=600), st.integers(1, 1 << 16))
# The four minimal escapes the generator shrank to on the pre-fix code (2026-09-23):
@example(b"\x01", 1)                       # zlib.error (-5, truncated stream)
@example(b"\x02\x00", 1)                   # OSError "Invalid data stream" from bz2
@example(b"\x03", 1)                       # lzma.LZMAError, ended before end-of-stream
@example(b"\x03\x02", 1)                   # lzma.LZMAError "Corrupt input data"
@example(b"\x05", 1)                       # unknown method tag (was already ValueError)
@example(bytes([Method.BZ2]) + _BZ2_MIB, 4096)          # bomb, single stream
def test_decompress_rejects_cleanly_and_is_bounded(blob, cap):
    try:
        out = decompress(blob, max_output=cap)
    except DecompressionError:
        return
    if blob and blob[0] != Method.STORED:
        assert len(out) <= cap


@given(st.sampled_from([Method.DEFLATE, Method.DEFLATE_DICT, Method.BZ2, Method.LZMA]),
       st.binary(max_size=400), st.data())
def test_decompress_agrees_with_the_unbounded_stdlib_below_the_bound(method, data, draw):
    """The fix must not change what is ACCEPTED: on valid, mutated, truncated and extended
    streams alike, the bounded decoder returns what the stdlib did, or rejects where it did."""
    blob = _valid_blob(method, data)
    op = draw.draw(st.sampled_from(["asis", "flip", "truncate", "extend"]))
    if op == "flip" and len(blob) > 1:
        i = draw.draw(st.integers(1, len(blob) - 1))
        blob = blob[:i] + bytes([blob[i] ^ (1 << draw.draw(st.integers(0, 7)))]) + blob[i + 1:]
    elif op == "truncate" and len(blob) > 1:
        blob = blob[: draw.draw(st.integers(1, len(blob) - 1))]
    elif op == "extend":
        blob = blob + draw.draw(st.binary(min_size=1, max_size=40))
    try:
        ref = _reference_decompress(blob)
    except Exception:  # noqa: BLE001 -- the oracle's failure set is the stdlib's, any type
        with pytest.raises(DecompressionError):
            decompress(blob)
        return
    assert decompress(blob) == ref


@given(st.binary(max_size=2000))
def test_compress_round_trip(data):
    assert decompress(compress(data)) == data


def test_bz2_bomb_is_refused_without_allocating_it():
    """Regression for the defect this file found (2026-09-23). 32 concatenated 1-MiB BZ2
    streams are ~1.3 kB on the wire -- twelve v4 frames -- and expand to 32 MiB; at 81 B per
    50 MiB (measured) the same payload reaches gigabytes. The bound refuses it, and the peak
    Python allocation stays near the 16 MiB bound rather than tracking the expansion."""
    blob = bytes([Method.BZ2]) + _BZ2_MIB * 32
    assert len(blob) < 2000
    tracemalloc.start()
    try:
        with pytest.raises(DecompressionError):
            decompress(blob)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 3 * MAX_DECOMPRESSED_BYTES


def test_session_received_data_survives_a_bomb():
    """End to end: a peer that marks its stream compressed and sends a bomb gets ``b""``."""
    rx = TurnSession(TurnRole.RESPONDER, session_id=9)
    rx._rx_compressed = True
    rx._rx_buf = [bytes([Method.BZ2]) + _BZ2_MIB * 32]
    assert rx.received_data() == b""


# --------------------------------------------------------------------------------------------- #
# The turn protocol consuming arbitrary CRC-valid frames
# --------------------------------------------------------------------------------------------- #
# A 22-rung stand-in ladder: rungs 10..31 are off-ladder and raise IndexError, exactly as the
# stack's `arq.stack.k_of_rate` / `rung_worst_frame_airtime_s` signal an unknown rung.
_LADDER_K = [972] * 16 + [96] * 6
_LADDER_AIRTIME = [1.6] * 16 + [45.8] * 6


def _cfg() -> TurnConfig:
    return TurnConfig(k_of_rate=lambda r: _LADDER_K[r],
                      airtime_of_rate=lambda r: _LADDER_AIRTIME[r])


def _assert_action_is_emittable(sess: TurnSession, act) -> None:
    for fr in act.frames:
        fr.to_bytes()                      # every 5-bit field in range, payload <= 1023
    sess.received_data()


@given(st.lists(st.lists(st.one_of(st.none(), frames()), max_size=6), min_size=1,
                max_size=8),
       # The local SNR measurement, not air input: NaN/±inf (the station's documented
       # contract) plus any physical value. A finite |snr| > ~4.5e307 overflows quantize_snr
       # (round(x*2) -> inf); that is a local-estimator edge, reported in the T9 note, not
       # an untrusted-input path, so it is out of this property's domain.
       st.one_of(st.floats(-1e6, 1e6), st.sampled_from([float("nan"), float("inf"),
                                                         float("-inf")])))
def test_idle_responder_survives_arbitrary_frames(windows, snr):
    rx = TurnSession(TurnRole.RESPONDER, session_id=0, config=_cfg(), callsign="JA1CALL")
    rx.start()
    for heard in windows:
        _assert_action_is_emittable(rx, rx.on_burst(heard, snr, None))


@given(st.lists(st.lists(st.one_of(st.none(), frames(session_id=7)), max_size=6),
                min_size=1, max_size=8),
       st.booleans())
def test_established_pair_survives_arbitrary_own_session_frames(windows, hit_initiator):
    """Establish a real session, then hand one end frames that pass the session-id filter and
    carry every header value -- including rate_idx off the ladder, burst_len 0..31, SACK
    bitmaps in ``seq``, stream_complete on any frame and arbitrary CONNECT payloads."""
    cfg = _cfg()
    a = TurnSession(TurnRole.INITIATOR, data=b"FUZZ " * 60, session_id=7, config=cfg,
                    compress=False)
    b = TurnSession(TurnRole.RESPONDER, session_id=7, config=cfg)
    act = a.start()
    act = b.on_burst(act.frames, 10.0, 0.2)
    a.on_burst(act.frames, 10.0, 0.2)
    target = a if hit_initiator else b
    for heard in windows:
        _assert_action_is_emittable(target, target.on_burst(heard, 5.0, 0.3))
