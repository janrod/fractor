"""Golden vectors per selectable rung (BACKLOG P-vec; `scripts/make_golden_vectors.py`).

Each rung's seeded frame must key the stored audio within one int16 LSB of its peak, and every stored vector must
decode back to its bits, so the vectors are known-good references (CLAUDE.md: never trust a harness that has not
decoded a known-good input) and a waveform change cannot slip in unannounced. Regenerate the vectors deliberately
with the script when a waveform is meant to change."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

GOLDEN = Path(__file__).resolve().parent / "golden"
MANIFEST = json.loads((GOLDEN / "rungs.json").read_text())
ARR = np.load(GOLDEN / "rungs.npz")
RUNGS = sorted(int(r) for r in MANIFEST["rungs"])


def _gen():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "make_golden_vectors", Path(__file__).resolve().parents[2] / "scripts" / "make_golden_vectors.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_vectors_cover_the_shipped_ladder():
    from arq.phy import session_rungs
    assert RUNGS == sorted(session_rungs())


@pytest.mark.parametrize("rung", RUNGS)
def test_the_transmitter_keys_the_stored_audio(rung):
    gen = _gen()
    link, bits, audio = gen.golden_frame(rung)
    meta = MANIFEST["rungs"][str(rung)]
    assert np.array_equal(bits.astype(np.uint8), ARR[f"bits_{rung}"])
    assert hashlib.sha256(np.packbits(bits.astype(np.uint8)).tobytes()).hexdigest() == meta["bits_sha256"]
    assert audio.size == meta["samples"] and (link.k, float(link.fs)) == (meta["k"], meta["fs"])
    assert abs(float(np.max(np.abs(audio))) - meta["peak"]) <= 1e-6 * meta["peak"]
    q = np.round(audio / meta["peak"] * 32767.0).astype(np.int32)
    assert int(np.max(np.abs(q - ARR[f"audio_{rung}"].astype(np.int32)))) <= 1


@pytest.mark.parametrize("rung", RUNGS)
def test_every_stored_vector_decodes_to_its_bits(rung):
    from arq.phy import RungLink
    meta = MANIFEST["rungs"][str(rung)]
    audio = ARR[f"audio_{rung}"].astype(float) / 32767.0 * meta["peak"]
    link = RungLink(rung)
    pad = np.zeros(int(0.5 * link.fs))
    res, _ = link.receive_burst(np.concatenate([pad, audio, pad]), 1)
    assert res[0].bits is not None
    assert np.array_equal(np.asarray(res[0].bits, dtype=np.uint8), ARR[f"bits_{rung}"])
