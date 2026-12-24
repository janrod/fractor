#!/usr/bin/env python3
"""Golden vectors for the receive matched filter (`modem.passband.rx_convolve`: complex baseband against the real
481-tap RRC, overlap-add FFT above 4096 samples; unchanged since 2026-09-30). Tier 2 (`prd_rust_port.md` §5.2): an
FFT reorders the sum, so the gate is a relative tolerance. Recorded from a noisy rung-3 decode on the deployable path
(`RungLink(3, frac_spaced=True)`), each call sliced to 8192 samples (still the FFT path). Writes ``rust/vectors/fir/``.

    OMP_NUM_THREADS=1 ./.venv/bin/python rust/tools/dump_fir_vectors.py
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json, sys  # noqa: E401,E402
from pathlib import Path  # noqa: E402
import numpy as np  # noqa: E402
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
OUT = REPO / "rust" / "vectors" / "fir"


def main() -> int:
    import modem.otalink as ol
    import modem.passband as pbm
    from arq.phy import RungLink
    OUT.mkdir(parents=True, exist_ok=True)
    rec, orig = [], pbm.rx_convolve

    def wrap(a, b):
        rec.append((np.asarray(a).copy(), np.asarray(b).copy()))
        return orig(a, b)
    ol.rx_convolve = pbm.rx_convolve = wrap
    try:
        link = RungLink(3, frac_spaced=True)
        rng = np.random.default_rng(9)
        audio = link.transmit_burst([rng.integers(0, 2, link.k)])
        y = np.concatenate([np.zeros(8000), audio, np.zeros(8000)])
        link.receive_burst(y + 0.02 * rng.standard_normal(y.size), 1)
    finally:
        ol.rx_convolve = pbm.rx_convolve = orig
    man = {"layout": "a (complex128 n), taps (float64 m), out (complex128 n+m-1)", "cases": {}}
    for i, (a, b) in enumerate(rec[:3]):
        a = a[:8192].astype(complex)
        out = orig(a, b.astype(float))
        with open(OUT / f"case{i}.bin", "wb") as fh:
            fh.write(a.astype("<c16").tobytes()); fh.write(b.astype("<f8").tobytes())
            fh.write(np.asarray(out, "<c16").tobytes())
        man["cases"][f"case{i}"] = {"n": int(a.size), "m": int(b.size)}
    (OUT / "manifest.json").write_text(json.dumps(man, indent=1) + "\n")
    print("wrote", OUT, len(man["cases"]), "cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
