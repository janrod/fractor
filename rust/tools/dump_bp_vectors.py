#!/usr/bin/env python3
"""Golden vectors for the port's Stage 1, the BP decoder (`fec/bp_decoder.py`, normalized min-sum).

`docs/reference/prd_rust_port.md` §6 Stage 1: "bit-exact hard bits and iteration counts across the corpus", with the
posteriors compared too. Normalized min-sum is all comparisons, sign flips, one multiply by alpha and sums, and NumPy's
`bincount` adds each variable's edge messages sequentially in edge order from 0.0 before the channel LLR is added; a
port that keeps that order reproduces the float64 posteriors bit for bit, so the posterior is checked by SHA-256 of its
little-endian bytes. (Sum-product's tanh / atanh / log path goes through libm, which may round differently in the last
bit, so it belongs to the tolerance tier and is not dumped here.)

One vector set per distinct code of the shipped coherent ladder, each decoded at the decoder settings every coherent
rung uses (min-sum, alpha 0.8, at most 25 iterations): a random codeword through BPSK + AWGN at several SNRs, from
clean to failing, so the iteration cap and the failure path are covered, plus one input with exact zeros (a punctured
bit's LLR). Inputs are stored as float32 and widened to float64 on both sides, which is exact.

Writes ``rust/vectors/bp/`` (``<code>_edges.u32``: check and variable index per edge, row-major as `np.nonzero(H)`;
``<code>_<case>_llr.f32``; ``manifest.json``). Reads the repo, modifies nothing else.

    OMP_NUM_THREADS=1 ./.venv/bin/python rust/tools/dump_bp_vectors.py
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

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
OUT = REPO / "rust" / "vectors" / "bp"
COHERENT = (3, 10, 13, 11, 2, 1, 12, 0, 15)
EBN0_DB = (6.0, 2.5, 1.5, 0.5, -1.0)     # per coded bit, BPSK: clean, near threshold, failing


def codes():
    """Distinct (H, decoder) pairs on the shipped coherent ladder, keyed by shape."""
    from arq.phy import RungLink
    out = {}
    for r in COHERENT:
        t = RungLink(r).ota.turbo
        key = f"c{t.code.m}x{t.code.n}"
        if key not in out:
            out[key] = (t.code, t.dec, r)
    return out


def main() -> int:
    from fec.bp_decoder import BPDecoder
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {"decoder": "normalized min-sum, flooding", "codes": {}}
    for key, (code, dec, rung) in codes().items():
        assert dec.method == "minsum" and dec._fast
        chk, var = np.nonzero((code.H & 1).astype(np.uint8))
        np.stack([chk, var], axis=1).astype("<u4").tofile(OUT / f"{key}_edges.u32")
        ref = BPDecoder(code.H, max_iter=dec.max_iter, alpha=dec.alpha)
        rng = np.random.default_rng(20261020 + code.n)
        cases = {}
        for i, ebn0 in enumerate(EBN0_DB + ("zeros",)):
            cw = np.asarray(code.encode(rng.integers(0, 2, code.k))).astype(np.int64)   # uint8 would wrap 1 - 2*cw
            assert code.is_codeword(cw)
            if ebn0 == "zeros":
                sigma2 = 1.0 / (2 * code.rate * 10 ** (2.5 / 10))
                y = (1 - 2 * cw) + np.sqrt(sigma2) * rng.standard_normal(code.n)
                llr = 2 * y / sigma2
                llr[rng.choice(code.n, code.n // 10, replace=False)] = 0.0
            else:
                sigma2 = 1.0 / (2 * code.rate * 10 ** (ebn0 / 10))
                y = (1 - 2 * cw) + np.sqrt(sigma2) * rng.standard_normal(code.n)
                llr = 2 * y / sigma2
            llr32 = llr.astype("<f4")
            name = f"case{i}"
            llr32.tofile(OUT / f"{key}_{name}_llr.f32")
            o = ref.decode(llr32.astype(np.float64))
            cases[name] = {
                "ebn0_db": ebn0, "iterations": int(o.iterations), "success": bool(o.success),
                "bits_sha256": hashlib.sha256(o.bits.astype(np.uint8).tobytes()).hexdigest(),
                "post_sha256": hashlib.sha256(np.asarray(o.llr, dtype="<f8").tobytes()).hexdigest(),
                "post_head": [float(v) for v in o.llr[:4]],
                "bit_errors_vs_codeword": int(np.sum(o.bits != cw))}
            print(f"{key} (rung {rung}) {name} Eb/N0 {ebn0}: it {o.iterations:2d} success {o.success} "
                  f"errors {cases[name]['bit_errors_vs_codeword']}")
        manifest["codes"][key] = {"m": int(code.m), "n": int(code.n), "edges": int(chk.size), "rung": rung,
                                  "max_iter": int(dec.max_iter), "alpha": float(dec.alpha), "cases": cases}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
