#!/usr/bin/env python3
"""A CANDIDATE crawl FER surface with the robust DD retry's rows (rungs 4/7/8/9), for the owner's
call on re-declaring the robust floors (BACKLOG, 2026-10-12 night). Writes a file under `results/`;
never touches `arq/fer_surface_crawl.py`.

Input: every `results/dd_retry_surface/crawl_rows_*_*.json` (pooled per channel, so a deeper
extension run joins its base run) from
`run_dd_retry_surface.py --grid crawl --channel <channel>` (256 paired seeds per crawl grid point,
real DATA frames, own acquisition). For each rung and channel the `dd` arm's FER replaces the
committed row inside the measured range. Above it the committed value stays (both arms ~0 there).
Below it the deepest measured value is used, and the row is REFUSED unless the two deepest measured
points both read FER >= 0.99. That mirrors the surface file's own rule, so the clamp below the range
is a measurement, not an extrapolation. A refused row is listed and keeps its committed values.

The shipped arm of the same run is compared against the committed row as a fidelity check. The
committed rows were measured at 400 blocks with random bits, these at 256 with DATA frames, so a
crossing that differs by more than ~0.3 dB is printed for a look.

    python scripts/emit_dd_crawl_candidate.py
"""
from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO)]
OUT = _REPO / "results" / "dd_retry_surface" / "fer_surface_crawl_dd_candidate.py"
RUNGS = (4, 7, 8, 9)


def main() -> int:
    from arq.fer_surface_crawl import CHANNELS, FER_SURFACE, SNR_GRID_DB
    from arq.rate_control import DEFAULT_LADDER, fer_crossing_db
    grid = [float(g) for g in SNR_GRID_DB]
    surface = {k: dict(v) for k, v in FER_SURFACE.items()}
    refused, notes = [], []
    by_channel: dict[str, list] = {}
    for path in sorted(glob.glob(str(_REPO / "results/dd_retry_surface/crawl_rows_*_*.json"))):
        for d in json.loads(Path(path).read_text()):     # extensions pool with their base run
            by_channel.setdefault(d["channel"], []).append(d)
    for ch, data in sorted(by_channel.items()):
        for r in RUNGS:
            rr = [d for d in data if d["rung"] == r]
            if not rr:
                continue
            key = DEFAULT_LADDER[r].fer_key
            snrs = sorted({d["snr"] for d in rr})
            fer = {arm: {s: 1.0 - float(np.mean([d[arm] for d in rr if d["snr"] == s])) for s in snrs}
                   for arm in ("shipped", "dd")}
            if not (fer["dd"][snrs[0]] >= 0.99 and fer["dd"][snrs[1]] >= 0.99):
                refused.append(f"{key} {ch}: deepest dd FER {fer['dd'][snrs[0]]:.3f} / "
                               f"{fer['dd'][snrs[1]]:.3f} at {snrs[0]:+.1f} / {snrs[1]:+.1f} dB")
                continue
            committed = surface[key][ch]
            row = []
            for g, c in zip(grid, committed):
                if g < snrs[0] - 1e-9:
                    row.append(fer["dd"][snrs[0]])
                elif g > snrs[-1] + 1e-9:
                    row.append(float(c))
                else:
                    row.append(round(fer["dd"][min(snrs, key=lambda s: abs(s - g))], 4))
            ship_row = [fer["shipped"].get(g, c) for g, c in zip(grid, committed)]
            xc, _ = fer_crossing_db(SNR_GRID_DB, committed)
            xs, _ = fer_crossing_db(SNR_GRID_DB, ship_row)
            xd, _ = fer_crossing_db(SNR_GRID_DB, row)
            notes.append(f"{key:<26}{ch:<9} committed {xc:+6.2f}  shipped(this run) {xs:+6.2f}  "
                         f"dd {xd:+6.2f}  gain {xs - xd:+.2f} dB"
                         + ("   <- committed vs this run's shipped differ > 0.3 dB" if abs(xc - xs) > 0.3 else ""))
            surface[key][ch] = tuple(row)
    lines = ['"""CANDIDATE crawl FER surface: arq/fer_surface_crawl.py with the robust DD retry\'s rows for',
             'rungs 4/7/8/9 (scripts/emit_dd_crawl_candidate.py). NOT the shipped surface; for the',
             'owner gate on re-declaring the robust floors."""', "",
             f"SNR_GRID_DB = {tuple(grid)!r}", f"CHANNELS = {tuple(CHANNELS)!r}", "FER_SURFACE = {"]
    for k, chans in surface.items():
        lines.append(f"    {k!r}: {{")
        for ch in CHANNELS:
            if ch in chans:
                lines.append(f"        {ch!r}: {tuple(chans[ch])!r},")
        lines.append("    },")
    lines.append("}")
    OUT.write_text("\n".join(lines) + "\n")
    print("\n".join(notes))
    if refused:
        print("\nREFUSED (keep committed rows; measure deeper):\n  " + "\n  ".join(refused))
    print(f"\nwrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
