#!/usr/bin/env python3
"""How fast real HF paths move: the corpus's SNR traces, their statistics, and a replay library. `real-HF`.

`docs/reference/prd_stack_sim_2026-11-08.md` §4 (scenarios). Every KiwiSDR capture under
`results/active_sounding/` is one receiver on one path; each of its decoded blocks gives an in-burst SNR@4k at
its key-on time (`snr_method == "inburst"`; a noise-gap estimate is not used). Readings are normalised to 100 W
by the block's measured mean power, and one receiver's readings on one band in one UTC day form a path trace,
across sessions. For every pair of readings on a trace the change |ΔSNR| is binned by the time between them,
the structure function the medium's scenarios are drawn from. The traces with enough readings are written as a
library the medium replays (`stacksim.medium --snr-trace`).

    python scripts/stacksim/path_dynamics.py --out results/stacksim/paths
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

_REPO = Path(__file__).resolve().parents[2]
CORPUS = _REPO / "results" / "active_sounding"
#: Time-lag bins (minutes) for the structure function.
LAG_BINS_MIN = ((0.0, 2.0), (2.0, 5.0), (5.0, 15.0), (15.0, 30.0), (30.0, 60.0), (60.0, 120.0), (120.0, 240.0))
#: A trace enters the replay library with at least this many readings over at least this span.
LIB_MIN_POINTS = 6
LIB_MIN_SPAN_MIN = 20.0


def _t(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def readings() -> dict[tuple[str, float, str], list[tuple[dt.datetime, float, str]]]:
    """(receiver, band MHz, UTC day) -> [(key-on, SNR@4k at 100 W, session)], sorted."""
    paths: dict = defaultdict(list)
    for f in sorted(CORPUS.glob("*/decodes.json")):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        band = round(float(d.get("freq_hz") or 0.0) / 1e6, 1)
        for rx in d.get("receivers", []):
            for b in rx.get("blocks", []):
                snr = b.get("snr4k_inburst_db")
                if b.get("snr_method") != "inburst" or snr is None or not math.isfinite(float(snr)):
                    continue
                if not b.get("utc_key_on"):
                    continue
                w = float(b.get("watts_mean") or 0.0)
                norm = float(snr) - (10.0 * math.log10(w / 100.0) if w > 0 else 0.0)
                t = _t(b["utc_key_on"])
                paths[(rx["receiver"], band, t.date().isoformat())].append((t, norm, d.get("session", f.parent.name)))
    return {k: sorted(v) for k, v in paths.items()}


def structure(paths: dict) -> list[dict]:
    """|ΔSNR| over every pair of readings on a trace, by time lag."""
    pairs: dict = defaultdict(list)
    for pts in paths.values():
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                lag = (pts[j][0] - pts[i][0]).total_seconds() / 60.0
                for lo, hi in LAG_BINS_MIN:
                    if lo <= lag < hi:
                        pairs[(lo, hi)].append(pts[j][1] - pts[i][1])
    out = []
    for lo, hi in LAG_BINS_MIN:
        x = np.abs(np.asarray(pairs[(lo, hi)]))
        if x.size:
            out.append({"lag_min": [lo, hi], "pairs": int(x.size), "median_db": round(float(np.median(x)), 2),
                        "p90_db": round(float(np.percentile(x, 90)), 2), "max_db": round(float(x.max()), 2)})
    return out


def library(paths: dict) -> list[dict]:
    lib = []
    for (rx, band, day), pts in paths.items():
        span = (pts[-1][0] - pts[0][0]).total_seconds() / 60.0
        if len(pts) >= LIB_MIN_POINTS and span >= LIB_MIN_SPAN_MIN:
            t0 = pts[0][0]
            lib.append({"receiver": rx, "band_mhz": band, "day": day, "points": len(pts), "span_min": round(span, 1),
                        "sessions": sorted({p[2] for p in pts}),
                        "snr_range_db": [round(min(p[1] for p in pts), 1), round(max(p[1] for p in pts), 1)],
                        "trace": [[round((p[0] - t0).total_seconds(), 1), round(p[1], 2)] for p in pts]})
    return sorted(lib, key=lambda e: -e["span_min"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=str(_REPO / "results" / "stacksim" / "paths"))
    a = ap.parse_args(argv)
    paths = readings()
    n = sum(len(v) for v in paths.values())
    sf = structure(paths)
    lib = library(paths)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "structure.json").write_text(json.dumps(sf, indent=1))
    (out / "library.json").write_text(json.dumps(lib, indent=1))
    print(f"{n} in-burst readings on {len(paths)} path-days; {len(lib)} traces in the library")
    print(f"{'lag (min)':>12}{'pairs':>8}{'median |Δ|':>12}{'p90':>8}{'max':>8}  dB@4k")
    for r in sf:
        print(f"{r['lag_min'][0]:>5g}-{r['lag_min'][1]:<6g}{r['pairs']:>8}{r['median_db']:>12.2f}{r['p90_db']:>8.2f}"
              f"{r['max_db']:>8.2f}")
    print("\nlongest traces:")
    for e in lib[:12]:
        print(f"  {e['receiver']:<26}{e['band_mhz']:>6.1f} MHz {e['day']}  {e['points']:>4} pts over {e['span_min']:>6.1f} min, "
              f"{e['snr_range_db'][0]:+.1f}..{e['snr_range_db'][1]:+.1f} dB@4k")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
