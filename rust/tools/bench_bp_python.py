#!/usr/bin/env python3
"""The Python side of the Stage 1 speed ratio: per-case `BPDecoder.decode` time over `rust/vectors/bp/` (one
thread, BLAS pinned, `time.process_time`, median of 21). Prints `key case microseconds`."""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json, sys, time  # noqa: E401,E402
from pathlib import Path  # noqa: E402
import numpy as np  # noqa: E402
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from fec.bp_decoder import BPDecoder  # noqa: E402
D = REPO / "rust" / "vectors" / "bp"
man = json.loads((D / "manifest.json").read_text())
for key, meta in man["codes"].items():
    e = np.fromfile(D / f"{key}_edges.u32", dtype="<u4").reshape(-1, 2)
    H = np.zeros((meta["m"], meta["n"]), dtype=np.uint8)
    H[e[:, 0], e[:, 1]] = 1
    dec = BPDecoder(H, max_iter=meta["max_iter"], alpha=meta["alpha"])
    for case in meta["cases"]:
        llr = np.fromfile(D / f"{key}_{case}_llr.f32", dtype="<f4").astype(np.float64)
        ts = []
        for _ in range(21):
            t = time.process_time()
            dec.decode(llr)
            ts.append((time.process_time() - t) * 1e6)
        print(f"{key} {case} {sorted(ts)[10]:.1f}")
