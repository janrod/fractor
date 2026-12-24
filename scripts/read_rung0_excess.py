#!/usr/bin/env python3
"""FER <= 0.10 crossings for rung 0's fading-excess arms (``rung0_fading_excess_2026-10-22.md``).

Reads the genie ladder's JSON (``run_shipped_genie_ladder.py --channels good,awgn``) and the chain
harness's JSONL (``run_g1_chain_diversity.py`` with the ``q64r12_*`` arms) and reports each arm's
sustained, log-interpolated crossing through ``arq.rate_control.fer_crossing_db`` -- the function
G1, the scorecard and every declared floor read.

    python scripts/read_rung0_excess.py results/rung0_excess/genie_good.json \
        results/rung0_excess/chain_q64r12.jsonl
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arq.rate_control import fer_crossing_db  # noqa: E402


def _crossing(points: dict[float, tuple[int, int]]):
    grid = sorted(points)
    fer = [1 - points[s][0] / points[s][1] for s in grid]
    return fer_crossing_db(grid, fer), grid, fer


def _fmt(c):
    s, cen = c
    return "never" if s is None else ("≤ " if cen == "<=" else "") + f"{s:+.2f}"


def genie(path: str) -> dict:
    d = json.loads(Path(path).read_text())
    rows = d["legs"]["ladder"]["rung0"]["rows"]
    pts = defaultdict(dict)
    for r in rows:
        for arm, v in r["arms"].items():
            pts[(r["channel"], arm)][float(r["snr4k_db"])] = (v["decoded"], r["n"])
    out = {}
    print(f"arm A, genie ladder ({d['frames_per_point']} paired frames/point)")
    for (ch, arm), p in sorted(pts.items()):
        c, grid, fer = _crossing(p)
        out[ch, arm] = c[0]
        print(f"  {ch:5s} {arm:14s} FER<=0.10 at {_fmt(c):>8s}   "
              + " ".join(f"{s:+.0f}:{f:.3f}" for s, f in zip(grid, fer)))
    return out


def chain(path: str) -> dict:
    pts = defaultdict(dict)
    for line in Path(path).read_text().splitlines():
        r = json.loads(line)
        pts[(r["channel"], r["arm"])][float(r["snr"])] = (r["ok"], r["n"])
    out = {}
    print("arm B, station chain (T/2 receiver)")
    for (ch, arm), p in sorted(pts.items()):
        c, grid, fer = _crossing(p)
        out[ch, arm] = c[0]
        out[ch, arm, "censor"] = c[1]
        print(f"  {ch:5s} {arm:14s} FER<=0.10 at {_fmt(c):>8s}   "
              + " ".join(f"{s:+.0f}:{f:.3f}" for s, f in zip(grid, fer)))
    return out


def main(argv=None) -> int:
    a = (argv or sys.argv[1:])
    g = genie(a[0]) if len(a) > 0 and Path(a[0]).exists() else {}
    c = chain(a[1]) if len(a) > 1 and Path(a[1]).exists() else {}
    if g:
        ship, full = g.get(("good", "shipped_rx")), g.get(("good", "genie_channel"))
        if None not in (ship, full):
            print(f"\nA: R = shipped_rx - genie_channel on good = {ship - full:+.2f} dB "
                  f"(>= 3.0 receiver; <= 1.5 structural)")
    if c:
        for lo, hi in (("r0_ship", "q64r12_ship"), ("r0_q7776", "q64r12_q7776")):
            gf = (c.get(("good", lo)), c.get(("good", hi)))
            ga = (c.get(("awgn", lo)), c.get(("awgn", hi)))
            if None not in gf + ga:
                fade_gain, awgn_gain = gf[0] - gf[1], ga[0] - ga[1]
                # A censored "<= x" crossing on the 16-QAM side makes the AWGN gain an upper
                # bound and the fading-specific term a lower bound; on the 64-QAM side, the reverse.
                lo_c, hi_c = c.get(("awgn", lo, "censor")) == "<=", c.get(("awgn", hi, "censor")) == "<="
                a_b, f_b = ("≤ ", "≥ ") if lo_c and not hi_c else ("≥ ", "≤ ") if hi_c and not lo_c \
                    else ("? ", "? ") if lo_c else ("", "")
                print(f"B: {hi} vs {lo}: good gain {fade_gain:+.2f} dB, AWGN gain {a_b}{awgn_gain:+.2f} dB, "
                      f"fading-specific {f_b}{fade_gain - awgn_gain:+.2f} dB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
