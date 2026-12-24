#!/usr/bin/env python3
"""Score ``run_poor_channel_ladder.py`` output: FER ≤ 0.10 threshold per rung per channel.

Threshold = the SNR@4k where FER crosses 0.10, linearly interpolated between the last grid
point above 0.10 and the first point from which every higher point is ≤ 0.10. That is the
criterion nearest Mercury's ≥89–90% delivery points (``prior_art_phy.md`` §1.3). Eb/N0 is
``SNR@4k + 10·log10(4000/R)``, the same arithmetic §1.3 applies to Mercury. % of Shannon is
over the rung's own −26 dB bandwidth (``run_ladder_profile.rung_bandwidth_hz``) and is left
blank where that bandwidth has not been measured. Rungs 4–6 are read from the shipped
``arq/fer_surface_crawl.py``, which already carries a ``poor`` column.

    python scripts/analyze_poor_channel_ladder.py results/poor_ladder
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

CRIT = 0.10
COHERENT_RUNG = {"wide-16qam-r34": 0, "wide-16qam-r35": 1, "wide-16qam-r12": 2,
                 "wide-8psk-r12": 3, "wide-qpsk-r12": 4, "safe-16qam-r12": 5,
                 "safe-8psk-r12": 6, "safe-qpsk-r12": 7, "safe-bpsk-r12": 8}


def threshold(curve: dict[float, float]) -> float | None:
    """FER=CRIT crossing, or None if the curve never settles at or below CRIT."""
    pts = sorted(curve.items())
    th = None
    for i in range(len(pts) - 1, -1, -1):
        s, f = pts[i]
        if f > CRIT:
            if th is None:
                return None
            s1, f1 = pts[i + 1]
            return s + (CRIT - f) * (s1 - s) / (f1 - f)
        th = s
    return th          # every measured point is already ≤ CRIT: a bound, not a crossing


def load_coherent(d: Path) -> dict:
    out: dict = {}
    for line in (d / "goodput_selection_points.jsonl").read_text().splitlines():
        r = json.loads(line)
        ok = r["ok"]
        out.setdefault((r["rung"], r["profile"]), {"bps": r["info_bps"], "c": {}})
        out[(r["rung"], r["profile"])]["c"][r["snr"]] = 1 - sum(ok) / len(ok)
    return out


def load_robust(d: Path) -> dict:
    from arq.rate_control import DEFAULT_LADDER
    out: dict = {}
    for f in sorted(d.glob("blocks_*_r*.json")):
        ch, r = f.stem.split("_")[1], int(f.stem.split("_r")[-1])
        have = json.loads(f.read_text())
        c = {float(k): 1 - sum(v) / len(v) for k, v in have.items() if k != "meta" and v}
        out[(r, ch)] = {"bps": DEFAULT_LADDER[r].info_bps, "c": c}
    return out


def load_crawl_surface() -> dict:
    from arq.fer_surface_crawl import FER_SURFACE, SNR_GRID_DB
    from arq.rate_control import DEFAULT_LADDER
    out = {}
    for r in (16, 17, 18):
        key = DEFAULT_LADDER[r].fer_key
        for ch in ("moderate", "poor"):
            c = {s: f for s, f in zip(SNR_GRID_DB, FER_SURFACE[key][ch]) if f is not None}
            out[(r, ch)] = {"bps": DEFAULT_LADDER[r].info_bps, "c": c}
    return out


def row(rung: int, bps: float, th: float | None) -> str:
    from run_ladder_profile import rung_bandwidth_hz
    if th is None:
        return f"| {rung} | {bps:.1f} | never ≤ {CRIT} | — | — |"
    ebn0 = th + 10 * math.log10(4000 / bps)
    try:
        bw = rung_bandwidth_hz(rung)
        snr_b = th + 10 * math.log10(4000 / bw)
        pct = f"{100 * bps / (bw * math.log2(1 + 10 ** (snr_b / 10))):.1f}%"
    except Exception:
        pct = "bw unmeasured"
    return f"| {rung} | {bps:.1f} | {th:+.2f} | {ebn0:.2f} | {pct} |"


def main(argv=None) -> int:
    root = Path((argv or sys.argv[1:] or ["results/poor_ladder"])[0])
    data: dict = {}
    if (root / "coherent" / "goodput_selection_points.jsonl").exists():
        for (name, ch), v in load_coherent(root / "coherent").items():
            data[(COHERENT_RUNG[name], ch)] = v
    if (root / "robust").exists():
        data.update(load_robust(root / "robust"))
    data.update(load_crawl_surface())
    rungs = sorted({r for r, _ in data})
    for ch in ("moderate", "poor"):
        print(f"\n### `ccir_{ch}` — FER ≤ {CRIT}\n")
        print("| rung | info bps | thr dB@4k | Eb/N0 dB | % Shannon |\n|---|---|---|---|---|")
        for r in rungs:
            if (r, ch) in data:
                v = data[(r, ch)]
                print(row(r, v["bps"], threshold(v["c"])))
    print("\n### Penalty, poor − moderate (dB)\n\n| rung | Δ |\n|---|---|")
    for r in rungs:
        a, b = data.get((r, "moderate")), data.get((r, "poor"))
        if a and b:
            ta, tb = threshold(a["c"]), threshold(b["c"])
            d = f"{tb - ta:+.2f}" if ta is not None and tb is not None else "n/a"
            print(f"| {r} | {d} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
