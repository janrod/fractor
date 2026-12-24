"""Tests for the payload compression layer (arq.compression); the turn layer carries it (`arq/turn.py`)."""

from __future__ import annotations

import os

from arq.compression import Method, compress, compression_ratio, decompress

TEXT = (b"From: KJ7ABC\nTo: W1XYZ\nSubject: net\n\nConditions clear, winds NW 15kt, "
        b"pressure 1013 steady, temp 18C. Check in 1800Z on 14.105. 73 de KJ7ABC\n") * 4


def test_roundtrip_text_and_shrinks():
    blob = compress(TEXT)
    assert decompress(blob) == TEXT
    assert len(blob) < len(TEXT)               # text compresses
    assert compression_ratio(TEXT) > 2.0       # ham text ~2x+


def test_never_expands_incompressible():
    r = os.urandom(300)
    blob = compress(r)
    assert blob[0] == Method.STORED            # falls back to raw
    assert len(blob) == len(r) + 1             # +1 method tag only
    assert decompress(blob) == r


def test_empty_roundtrip():
    assert decompress(compress(b"")) == b""


