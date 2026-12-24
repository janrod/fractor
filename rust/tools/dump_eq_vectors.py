#!/usr/bin/env python3
"""Golden vectors for the port's Stage 2, the T/2 MMSE soft-IC equalizer (`modem.turbo_eq_fs.equalize_time_varying_fs`).

The deployable path: every coherent rung decodes through `modem.turbo_qam_fs`, which calls the equalizer with the
soft-symbol priors (`xbar_in`, `v_in`) and `return_estimate=True`, once per turbo iteration. This records REAL call
arguments from noisy multipath decodes (`RungLink(r, frac_spaced=True)`, rungs 3 / 10 / 12 / 15, the first turbo
iteration and a later one), slices each to its first 600 symbols (the equalizer is block-local, so a slice is a valid
input), stores the inputs as complex64 / float32, and recomputes the reference output on exactly those widened inputs.

Tier 2 of `prd_rust_port.md` §5.2: the MMSE design is a LAPACK solve and BLAS products, which reassociate sums, so the
gate is a relative tolerance on the estimate plus identical hard decisions on the bits it implies, not bit equality.

Writes ``rust/vectors/eq/`` (one ``<case>.bin`` of little-endian arrays and ``manifest.json`` describing the layout).

    OMP_NUM_THREADS=1 ./.venv/bin/python rust/tools/dump_eq_vectors.py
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
OUT = REPO / "rust" / "vectors" / "eq"
RUNGS = (3, 10, 12, 15)
N_SYM = 600


def capture(rung: int, seed: int):
    """Run one noisy two-path decode and return the equalizer calls it made (args, kwargs)."""
    import modem.turbo_qam_fs as tq
    from arq.phy import RungLink
    calls = []
    orig = tq.equalize_time_varying_fs

    def rec(*a, **k):
        calls.append((a, k))
        return orig(*a, **k)
    tq.equalize_time_varying_fs = rec
    try:
        link = RungLink(rung, frac_spaced=True)
        rng = np.random.default_rng(seed)
        bits = rng.integers(0, 2, link.k)
        audio = link.transmit_burst([bits])
        d = int(round(0.0011 * link.fs))                  # a 1.1 ms second path at 0.5
        x = audio.copy()
        x[d:] += 0.5 * audio[:-d]
        snr_db = {3: 2.0, 10: 1.0, 12: 14.0, 15: 24.0}[rung]
        ps = np.mean(audio ** 2)
        sigma = np.sqrt(ps / 10 ** (snr_db / 10) * (link.fs / 2 / 4000))
        y = np.concatenate([np.zeros(4000), x, np.zeros(4000)]) + sigma * rng.standard_normal(x.size + 8000)
        link.receive_burst(y, 1)
    finally:
        tq.equalize_time_varying_fs = orig
    return calls


def main() -> int:
    from modem.turbo_eq_fs import equalize_time_varying_fs
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {"layout": "per case, little-endian, in order: y0, y1 (complex64, N); h0, h1 (complex64, N x L, "
                          "row-major); xbar (complex64, N); v (float32, N); then the reference xhat (complex128, N) "
                          "and mu (float64, N)", "cases": {}}
    for rung in RUNGS:
        calls = capture(rung, 1000 + rung)
        picks = sorted({0, len(calls) - 1})
        for j in picks:
            a, k = calls[j]
            (y0, y1), (h0, h1), nv = a[0], a[1], float(a[2])
            s = slice(0, min(N_SYM, len(y0)))
            y0c, y1c = (np.asarray(v[s]).astype(np.complex64) for v in (y0, y1))
            h0c, h1c = (np.asarray(v[s]).astype(np.complex64) for v in (h0, h1))
            xb = np.asarray(k["xbar_in"])[s].astype(np.complex64)
            vv = np.asarray(k["v_in"])[s].astype(np.float32)
            hw, blk, lead0 = int(k["half_window"]), int(k["block"]), int(k.get("tap_lead", 0))
            # The recorded lead, plus leads 1 and 2 on two rungs so the lead path is covered too.
            for lead in ((lead0, 1, 2) if rung in (3, 12) and j == 0 else (lead0,)):
                _one(rung, j, len(calls), y0c, y1c, h0c, h1c, xb, vv, nv, hw, blk, lead, manifest)
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print("wrote", OUT)
    return 0


def _one(rung, j, ncalls, y0c, y1c, h0c, h1c, xb, vv, nv, hw, blk, lead, manifest):
            from modem.turbo_eq_fs import equalize_time_varying_fs
            xhat, mu = equalize_time_varying_fs(
                [y0c.astype(complex), y1c.astype(complex)], [h0c.astype(complex), h1c.astype(complex)], nv,
                half_window=hw, block=blk, xbar_in=xb.astype(complex), v_in=vv.astype(float),
                return_estimate=True, tap_lead=lead)
            name = f"r{rung}_call{j}" + (f"_lead{lead}" if lead else "")
            with open(OUT / f"{name}.bin", "wb") as fh:
                for arr in (y0c, y1c, h0c, h1c, xb):
                    fh.write(np.ascontiguousarray(arr).astype("<c8").tobytes())
                fh.write(vv.astype("<f4").tobytes())
                fh.write(np.asarray(xhat, dtype="<c16").tobytes())
                fh.write(np.asarray(mu, dtype="<f8").tobytes())
            manifest["cases"][name] = {"rung": rung, "n": int(y0c.size), "l": int(h0c.shape[1]),
                                       "noise_var": nv, "half_window": hw, "block": blk, "tap_lead": lead,
                                       "calls_in_decode": ncalls}
            print(f"{name}: N {y0c.size} L {h0c.shape[1]} hw {hw} block {blk} lead {lead} nv {nv:.3g} "
                  f"({ncalls} calls in the decode)")


if __name__ == "__main__":
    raise SystemExit(main())
