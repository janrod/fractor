#!/usr/bin/env python3
"""T-qam: the top-rung candidate's station-chain rows, in `arq/fer_surface_chain.py`'s convention.

PRD `docs/reference/prd_top_rung_2026-10-14.md` §5. The candidate (`run_top_rung_step0.candidate`)
is appended in-process at `rate_idx` 27, exactly as it would land, and each cell runs through
`run_surface_through_chain._task` with arm C (the bare `RungLink`, the receiver every row in the
module was measured with), 256 blocks, the module's grid -2...+26 dB@4k, on `good` / `moderate` /
`awgn`. Records are the generator's own format, keyed by `rate_idx`, so after the rung lands
`run_surface_through_chain.py --emit arq/fer_surface_chain.py --out <this file>` adds them
unchanged (the generator caps itself at 3 workers; this driver is the same task at JOBS).
Evidence class `passband-sim`.

    JOBS=8 python scripts/run_top_rung_rows.py 2/3@z324 results/top_rung_2026-10-14/chain_rows.jsonl
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import json  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

CHANNELS = ("good", "moderate", "awgn")
BLOCKS = 256


def task(job: tuple) -> list[dict]:
    code_rate, channel, snr = job
    import arq.phy  # noqa: F401  (bind every importer of DEFAULT_LADDER before the patch)
    import run_surface_through_chain as rst
    import run_top_rung_step0 as s0

    n = len(arq.phy.DEFAULT_LADDER)
    idx = s0.inject(s0.candidate(code_rate))
    assert idx == n, (idx, n)
    return rst._task({"arms": ["C"], "rung": idx, "channel": channel, "snr": snr, "blocks": BLOCKS})


def main() -> int:
    code_rate, out = sys.argv[1], Path(sys.argv[2])
    import run_surface_through_chain as rst

    out.parent.mkdir(parents=True, exist_ok=True)
    done = set(rst.load(out))
    jobs = [(code_rate, c, float(s)) for c in CHANNELS for s in rst.GRID_DB
            if ("C", 27, c, float(s), BLOCKS) not in done]
    jobs.sort(key=lambda j: (j[1] == "awgn", j[2]))         # the slow faded low-SNR cells first
    t0 = time.time()
    with Pool(int(os.environ.get("JOBS", "8")), maxtasksperchild=1) as pool, open(out, "a") as fh:
        for i, rs in enumerate(pool.imap_unordered(task, jobs), 1):
            for r in rs:
                fh.write(json.dumps(r) + "\n")
            fh.flush()
            r = rs[0]
            print(f"[{i}/{len(jobs)} {time.time() - t0:6.0f}s] rung 15 {r['channel']:8s} "
                  f"{r['snr']:+5.0f} dB  C {r['fer']:.4f}  cpu {r['cpu_s']:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
