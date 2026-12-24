#!/usr/bin/env python3
"""T-qam step 4's reading (`prd_top_rung_2026-10-14.md` §7, rule written 2026-10-18 before the run).

    python scripts/report_top_rung_margin.py without.json with_m0.json with_m1.json ...

Each ``with_m*.json`` is `run_top_rung_protosim.py` with ``VARIANT=margin MARGIN_DB=M ARMS=with``; the
``without`` arm is shared. A margin qualifies if no scenario's median goodput falls below 0.95x and no session
breaks an invariant; step 4's margin is the qualifying M with the largest minimum ratio over the six `good`
20 kB cells at +20...+30 dB@4k. No qualifying M: step 4 fails.
"""
from __future__ import annotations

import json
import re
import statistics as st
import sys
from pathlib import Path

TARGET = tuple(f"good{s:+.0f}-20k" for s in (20.0, 22.0, 24.0, 26.0, 28.0, 30.0))


def medians(rows, arm):
    by: dict[str, list[float]] = {}
    for r in rows:
        if r["arm"] == arm:
            by.setdefault(r["scenario"], []).append(r["goodput_bps"] or 0.0)
    return {k: st.median(v) for k, v in by.items()}


def main() -> int:
    base = medians(json.loads(Path(sys.argv[1]).read_text()), "without")
    best = None
    print(f"{'M dB':>5} {'worst ratio (scenario)':>36} {'min target':>11} {'violations':>10}  qualifies")
    for path in sys.argv[2:]:
        m = float(re.search(r"m([0-9.]+)\.json$", path).group(1))
        rows = json.loads(Path(path).read_text())
        withm = medians(rows, "with")
        ratios = {n: (withm[n] / base[n] if base.get(n) else (float("inf") if withm[n] else 1.0))
                  for n in withm if n in base}
        worst = min(ratios, key=ratios.get)
        tmin = min(ratios[n] for n in TARGET if n in ratios)
        bad = sum(not r["invariants_ok"] for r in rows)
        ok = ratios[worst] >= 0.95 and bad == 0
        print(f"{m:>5.1f} {ratios[worst]:>8.3f} ({worst:<25}) {tmin:>11.3f} {bad:>10}  {'yes' if ok else 'no'}")
        print("       targets: " + "  ".join(f"{n.split('-')[0]} {ratios.get(n, float('nan')):.3f}" for n in TARGET))
        if ok and (best is None or tmin > best[1]):
            best = (m, tmin)
    print("\nstep 4: " + (f"margin M = {best[0]:.1f} dB (minimum target ratio {best[1]:.3f})" if best
                          else "no margin qualifies -> step 4 fails on this instrument"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
