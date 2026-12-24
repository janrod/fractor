#!/usr/bin/env python3
"""Golden vectors for the port's Stage 2b, the constellation's soft symbol and max-log demapper
(`modem.constellation.Constellation.soft_symbol` / `.demap`, unchanged since 2026-09-08).

Recorded from real noisy two-path decodes on the deployable path (`modem.turbo_qam_fs`), one rung per alphabet of
the shipped ladder: BPSK (8), QPSK (25), 8-PSK (6), 16-QAM (24), 64-QAM (27). Each alphabet's exact points and Gray
labels are stored too, so a port reads the mapping rather than re-deriving it. Tier 2 (`prd_rust_port.md` §5.2):
the priors go through `logaddexp` / `exp` (libm), so the gate is a relative tolerance plus identical LLR signs.

Writes ``rust/vectors/cst/`` and ``manifest.json``.

    OMP_NUM_THREADS=1 ./.venv/bin/python rust/tools/dump_cst_vectors.py
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
OUT = REPO / "rust" / "vectors" / "cst"
RUNGS = {3: "bpsk", 13: "qpsk", 2: "psk8", 12: "qam16", 15: "qam64"}
SNR = {3: 2.0, 13: 4.0, 2: 9.0, 12: 14.0, 15: 24.0}
N_MAX = 512


def main() -> int:
    import modem.constellation as C
    from arq.phy import RungLink
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {"layout": "points (complex128 M), labels (u8 M x b); soft cases: la (f32 n*b), xbar (c16 n), "
                          "v (f64 n); demap cases: z (c16 n), n0 (f64 n), la (f32 n*b, or absent), out (f64 n*b)",
                "alphabets": {}, "soft": {}, "demap": {}}
    for rung, name in RUNGS.items():
        rec_soft, rec_dem = [], []
        o_soft, o_dem = C.Constellation.soft_symbol, C.Constellation.demap

        def soft(self, la, _r=rec_soft):
            _r.append(np.asarray(la, float).copy())
            return o_soft(self, la)

        def dem(self, z, n0, la=None, _r=rec_dem):
            _r.append((np.asarray(z).copy(), np.broadcast_to(np.asarray(n0, float).reshape(-1),
                                                             (np.asarray(z).size,)).copy(),
                       None if la is None else np.asarray(la, float).copy()))
            return o_dem(self, z, n0, la)
        C.Constellation.soft_symbol, C.Constellation.demap = soft, dem
        try:
            link = RungLink(rung, frac_spaced=True)
            cst = link.ota.turbo.cst
            rng = np.random.default_rng(3000 + rung)
            audio = link.transmit_burst([rng.integers(0, 2, link.k)])
            d = int(round(0.0011 * link.fs))
            x = audio.copy()
            x[d:] += 0.5 * audio[:-d]
            sigma = np.sqrt(np.mean(audio ** 2) / 10 ** (SNR[rung] / 10) * (link.fs / 2 / 4000))
            y = np.concatenate([np.zeros(4000), x, np.zeros(4000)])
            link.receive_burst(y + sigma * rng.standard_normal(y.size), 1)
        finally:
            C.Constellation.soft_symbol, C.Constellation.demap = o_soft, o_dem
        b = cst.b
        with open(OUT / f"{name}_alphabet.bin", "wb") as fh:
            fh.write(np.asarray(cst.points, dtype="<c16").tobytes())
            fh.write(np.asarray(cst.labels, dtype=np.uint8).tobytes())
        manifest["alphabets"][name] = {"m": int(cst.M), "b": int(b), "rung": rung}
        for i, la in enumerate(rec_soft[:2]):
            la = la.reshape(-1, b)[:N_MAX].reshape(-1).astype("<f4")
            xbar, v = o_soft(cst, la.astype(float))
            key = f"{name}_soft{i}"
            with open(OUT / f"{key}.bin", "wb") as fh:
                fh.write(la.tobytes()); fh.write(np.asarray(xbar, "<c16").tobytes()); fh.write(np.asarray(v, "<f8").tobytes())
            manifest["soft"][key] = {"alphabet": name, "n": int(la.size // b)}
        for i, (z, n0, la) in enumerate(rec_dem[:2]):
            z, n0 = z[:N_MAX].astype("<c16"), n0[:N_MAX].astype("<f8")
            la32 = None if la is None else la.reshape(-1, b)[:N_MAX].reshape(-1).astype("<f4")
            out = o_dem(cst, z, n0, None if la32 is None else la32.astype(float))
            key = f"{name}_demap{i}"
            with open(OUT / f"{key}.bin", "wb") as fh:
                fh.write(z.tobytes()); fh.write(n0.tobytes())
                if la32 is not None:
                    fh.write(la32.tobytes())
                fh.write(np.asarray(out, "<f8").tobytes())
            manifest["demap"][key] = {"alphabet": name, "n": int(z.size), "has_la": la32 is not None}
        # Derived variants: the recorded observation with random N(0, 4^2) priors, so every alphabet exercises the
        # prior path (first-iteration priors are all zero) -- the distribution soft_symbol's docstring measures on.
        prng = np.random.default_rng(4000 + rung)
        z, n0, _ = rec_dem[0]
        z, n0 = z[:N_MAX].astype("<c16"), n0[:N_MAX].astype("<f8")
        la32 = (4.0 * prng.standard_normal(z.size * b)).astype("<f4")
        out = o_dem(cst, z, n0, la32.astype(float))
        key = f"{name}_demap_prior"
        with open(OUT / f"{key}.bin", "wb") as fh:
            fh.write(z.tobytes()); fh.write(n0.tobytes()); fh.write(la32.tobytes()); fh.write(np.asarray(out, "<f8").tobytes())
        manifest["demap"][key] = {"alphabet": name, "n": int(z.size), "has_la": True}
        xbar, v = o_soft(cst, la32.astype(float))
        key = f"{name}_soft_prior"
        with open(OUT / f"{key}.bin", "wb") as fh:
            fh.write(la32.tobytes()); fh.write(np.asarray(xbar, "<c16").tobytes()); fh.write(np.asarray(v, "<f8").tobytes())
        manifest["soft"][key] = {"alphabet": name, "n": int(z.size)}
        print(f"{name} (rung {rung}): {len(rec_soft)} soft-symbol and {len(rec_dem)} demap calls recorded")
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
