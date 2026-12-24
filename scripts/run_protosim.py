#!/usr/bin/env python3
"""T6 protocol simulator — N seeds x M scenarios, and branch / baseline comparison.

A thin entry point for :mod:`arq.protosim` (see its docstring for what is modelled and what is
not). Evidence class of every number it prints: ``sim``.

    python scripts/run_protosim.py run --seeds 8 --out base.json
    python scripts/run_protosim.py run --seeds 8 --out branch.json      # on the branch
    python scripts/run_protosim.py compare base.json branch.json
"""

from __future__ import annotations

import os
import sys

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from arq.protosim import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
