#!/usr/bin/env python3
"""Golden vectors for every selectable rung: information bits -> keyed audio (BACKLOG P-vec).

One seeded frame per rung of the shipped ladder, keyed through `arq.phy.RungLink.transmit_burst` exactly as the
station keys it (natural drive: `arq.phy.cap_natural_drive`), stored as int16 relative to the burst's own peak plus a
JSON manifest. `arq/tests/test_golden_vectors.py` regenerates each rung and asserts the stored audio within one int16
LSB, and decodes every stored vector back to its bits. A waveform change therefore becomes a deliberate act: change
the code, re-run this script, and say so in the commit. The vectors are also the bit-exact reference a port
(`docs/reference/prd_rust_port.md`) is tested against.

int16 rather than a float hash: two machines with different FFT/BLAS builds round the same float differently in the
last bits, so an exact hash would flake across the bench Macs; one LSB at 16 bits is far below anything a receiver
or an emission mask can see (-96 dB re peak).

    python scripts/make_golden_vectors.py            # rewrite arq/tests/golden/
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import hashlib  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
OUT = REPO / "arq" / "tests" / "golden"
SEED_BASE = 20261020


def golden_frame(rung: int):
    """The rung's link, its seeded information bits and its keyed audio (natural drive)."""
    from arq.phy import RungLink, cap_natural_drive
    link = RungLink(rung)
    # Seeded by the v5 index since the W-v5 B5 re-cut (2026-10-22): a third party needs no v4 table.
    bits = np.random.default_rng(SEED_BASE + int(rung)).integers(0, 2, link.k)
    audio = cap_natural_drive(link.transmit_burst([bits]))
    return link, bits, np.asarray(audio, dtype=float)


def quantize(audio: np.ndarray) -> tuple[np.ndarray, float]:
    peak = float(np.max(np.abs(audio)))
    return np.round(audio / peak * 32767.0).astype(np.int16), peak


def selectable_rungs() -> list[int]:
    from arq.phy import session_rungs
    return sorted(session_rungs())


def main() -> int:
    from arq.rate_control import DEFAULT_LADDER
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {"seed_base": SEED_BASE, "quantization": "int16 relative to the burst peak", "rungs": {}}
    arrays = {}
    for r in selectable_rungs():
        link, bits, audio = golden_frame(r)
        q, peak = quantize(audio)
        arrays[f"bits_{r}"] = bits.astype(np.uint8)
        arrays[f"audio_{r}"] = q
        manifest["rungs"][str(r)] = {
            "name": DEFAULT_LADDER[r].name, "k": int(link.k), "fs": float(link.fs),
            "robust": bool(link.is_robust), "samples": int(audio.size), "peak": peak,
            "rms": float(np.sqrt(np.mean(audio ** 2))),
            "bits_sha256": hashlib.sha256(np.packbits(bits.astype(np.uint8)).tobytes()).hexdigest()}
        print(f"rung {r:2d} {DEFAULT_LADDER[r].name:<38} {audio.size / link.fs:6.1f} s  peak {peak:.4f}")
    np.savez_compressed(OUT / "rungs.npz", **arrays)
    (OUT / "rungs.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(f"wrote {OUT}/rungs.npz ({(OUT / 'rungs.npz').stat().st_size / 1e6:.2f} MB) and rungs.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
