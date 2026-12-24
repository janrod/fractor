"""Property-based fuzzing of the KiwiSDR capture parsers (WS-T T9).

``read_iq_wav`` and ``gps_timestamps`` parse files that ``kiwirecorder`` writes from a stream a
REMOTE, third-party KiwiSDR sends over the internet -- 63 sounding sessions' worth of decodes
pass through them (``scripts/decode_sounding_session.py``). A hung or misbehaving receiver
writes truncated and malformed chunk structure (A2b: 8 of 24 receivers wrote zero bytes), so
these are untrusted-input parsers. Documented rejection: ``ValueError``. Nothing else may
escape -- in particular not ``struct.error`` from a short chunk.

Profiles as in ``arq/tests/test_parser_fuzz.py`` (``FRACTOR_FUZZ=deep`` for a long run).
"""

from __future__ import annotations

import os
import struct
import tempfile
from pathlib import Path

import numpy as np
import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, example, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from radio.sdr_rx import (  # noqa: E402
    capture_continuity, contiguous_runs, gps_timestamps, read_iq_wav)

settings.register_profile(
    "fractor-ci", max_examples=150, derandomize=True, deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
settings.register_profile(
    "fractor-deep", max_examples=int(os.environ.get("FRACTOR_FUZZ_EXAMPLES", "20000")),
    derandomize=False, deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
settings.load_profile("fractor-deep" if os.environ.get("FRACTOR_FUZZ") == "deep"
                      else "fractor-ci")

_TMP = Path(tempfile.mkdtemp(prefix="fractor-capture-fuzz-"))


def _write(raw: bytes) -> Path:
    p = _TMP / "capture.wav"
    p.write_bytes(raw)
    return p


def _chunk(cid: bytes, body: bytes, declared: int | None = None) -> bytes:
    size = len(body) if declared is None else declared
    return cid + struct.pack("<I", size) + body + (b"\0" if len(body) & 1 else b"")


chunks = st.lists(
    st.tuples(st.sampled_from([b"fmt ", b"data", b"kiwi", b"LIST", b"junk"]),
              st.binary(max_size=40),
              st.one_of(st.none(), st.integers(0, 2**32 - 1))),
    max_size=6)


@st.composite
def riff_files(draw):
    """A RIFF/WAVE container with arbitrary, possibly lying, chunk structure -- plus an
    arbitrary truncation, which is what a recorder killed mid-write leaves."""
    body = b"".join(_chunk(c, b, d) for c, b, d in draw(chunks))
    raw = b"RIFF" + struct.pack("<I", len(body) + 4) + b"WAVE" + body
    return raw[: draw(st.integers(0, len(raw)))] if draw(st.booleans()) else raw


def _good_capture(n_blocks: int = 3) -> bytes:
    fmt = struct.pack("<HHIIHH", 1, 2, 12000, 12000 * 4, 4, 16)
    body = _chunk(b"fmt ", fmt)
    for i in range(n_blocks):
        body += _chunk(b"kiwi", struct.pack("<BBII", 1, 0, 1000 + i, 0))
        body += _chunk(b"data", np.arange(8, dtype="<i2").tobytes())
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WAVE" + body


@given(st.one_of(riff_files(), st.binary(max_size=200)))
@example(b"RIFF\x0c\x00\x00\x00WAVEfmt \x00\x00\x00\x00")               # shrunk: empty fmt
@example(b"RIFF\0\0\0\0WAVE" + _chunk(b"fmt ", b"\x01\x00"))          # short fmt chunk
@example(b"RIFF\0\0\0\0WAVE" + b"kiwi" + struct.pack("<I", 10) + b"\x01")  # truncated kiwi
def test_capture_parsers_reject_cleanly(raw):
    path = _write(raw)
    try:
        iq, fs = read_iq_wav(path)
        assert iq.dtype == np.complex128 and np.isfinite(fs)
    except ValueError:
        pass
    stamps = gps_timestamps(path)
    assert all(len(s) == 3 for s in stamps)
    contiguous_runs(path, 12000.0)
    capture_continuity(path, 12000.0, 4096)


def test_good_capture_still_parses():
    path = _write(_good_capture())
    iq, fs = read_iq_wav(path)
    assert fs == 12000.0 and iq.size == 12
    assert gps_timestamps(path) == [(1, 1000, 0), (1, 1001, 0), (1, 1002, 0)]
