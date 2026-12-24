#!/usr/bin/env python3
"""Python side of the Stage 2 ratio: `equalize_time_varying_fs` per recorded call (`rust/vectors/eq/`), one thread,
BLAS pinned, `time.process_time`, median of 21. Prints `name microseconds`."""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json, sys, time  # noqa: E401,E402
from pathlib import Path  # noqa: E402
import numpy as np  # noqa: E402
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from modem.turbo_eq_fs import equalize_time_varying_fs  # noqa: E402
D = REPO / "rust" / "vectors" / "eq"
for name, m in json.loads((D / "manifest.json").read_text())["cases"].items():
    n, L = m["n"], m["l"]
    raw = (D / f"{name}.bin").read_bytes()
    c8 = np.frombuffer(raw, dtype="<c8", count=4 * n + 2 * n * L + n)
    y0, y1 = c8[:n].astype(complex), c8[n:2 * n].astype(complex)
    h0 = c8[2 * n:2 * n + n * L].reshape(n, L).astype(complex)
    h1 = c8[2 * n + n * L:2 * n + 2 * n * L].reshape(n, L).astype(complex)
    xb = c8[2 * n + 2 * n * L:3 * n + 2 * n * L].astype(complex)
    v = np.frombuffer(raw, dtype="<f4", count=n, offset=(3 * n + 2 * n * L) * 8).astype(float)
    ts = []
    for _ in range(21):
        t = time.process_time()
        equalize_time_varying_fs([y0, y1], [h0, h1], m["noise_var"], half_window=m["half_window"], block=m["block"],
                                 xbar_in=xb, v_in=v, return_estimate=True, tap_lead=m["tap_lead"])
        ts.append((time.process_time() - t) * 1e6)
    print(f"{name} {sorted(ts)[10]:.1f}")
