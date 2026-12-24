#!/usr/bin/env python3
"""Grade `docs/bench_results/adaptive_alignment_2026-09-27.md`'s falsifiers from the sweep JSON.

The falsifiers were written before the sweep ran; this reads `results/adaptive_alignment.json`
(and the repro file) and prints each one's verdict plus the markdown tables the doc carries,
so the grading is mechanical rather than read off a table by eye.

Usage::

    python scripts/analyze_adaptive_alignment.py
    python scripts/analyze_adaptive_alignment.py --ladder results/adaptive_alignment.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.stats import binomtest


def mcnemar_p(win: int, lose: int) -> float:
    n = win + lose
    return 1.0 if n == 0 else float(binomtest(min(win, lose), n, 0.5).pvalue)


def paired(cells, a: str, b: str):
    """win/lose of arm ``a`` over arm ``b`` across the given cells, from per-frame outcomes."""
    win = lose = 0
    for c in cells:
        oa = np.asarray(c["arms"][a]["outcomes"], bool)
        ob = np.asarray(c["arms"][b]["outcomes"], bool)
        win += int(np.sum(oa & ~ob))
        lose += int(np.sum(~oa & ob))
    return win, lose


def fer(cells, a: str) -> float:
    n = sum(c["n"] for c in cells)
    return 1.0 - sum(c["arms"][a]["decoded"] for c in cells) / n


def table(cells, arms) -> str:
    lines = ["| rung | channel | SNR@4k | n | " + " | ".join(arms) + " | select leads P=0..4 |",
             "|---|---|---|---|" + "---|" * len(arms) + "---|"]
    for c in cells:
        row = []
        for a in arms:
            s = c["arms"][a]
            if a == "shipped":
                row.append(f"{s['decoded']}/{c['n']} ({s['fer']:.3f})")
            else:
                flag = "**" if (s["p"] < 0.05) else ""
                row.append(f"{flag}{s['decoded']}/{c['n']} ({s['fer']:.3f}) {s['win']}/{s['lose']} p={s['p']:.2g}{flag}")
        lh = c["arms"]["select"]["lead_hist"]
        lines.append(f"| {c['rung']} | {c['chan']} | {c['snr']:+.0f} | {c['n']} | " + " | ".join(row) + f" | {lh} |")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ladder", default="results/adaptive_alignment.json")
    ap.add_argument("--repro", default="results/adaptive_alignment_repro.json")
    ap.add_argument("--key", default="ladder",
                    help="which leg's cells to grade: ladder (default), t2, t2_taps12")
    args = ap.parse_args(argv)
    lad = json.loads(Path(args.ladder).read_text())
    cells = lad[args.key]
    print(f"# {args.ladder} [{args.key}] — evidence class {lad.get('evidence_class')}, "
          f"taps {lad.get('taps') or 'shipped'}\n")
    arms = tuple(lad["arms"])
    rungs = sorted({c["rung"] for c in cells}, reverse=True)
    chans = ["awgn", "good", "moderate", "poor"]

    print("## Per-cell table\n")
    print(table(cells, arms))

    print("\n## Pooled per (rung, channel) — paired vs shipped, and select vs fixed2\n")
    print("| rung | channel | n | shipped | fixed2 | select | fallback | select vs shipped | fallback vs shipped | select vs fixed2 |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in rungs:
        for ch in chans:
            cs = [c for c in cells if c["rung"] == r and c["chan"] == ch]
            if not cs:
                continue
            n = sum(c["n"] for c in cs)
            ws, ls = paired(cs, "select", "shipped")
            wf, lf = paired(cs, "fallback", "shipped")
            wx, lx = paired(cs, "select", "fixed2")
            print(f"| {r} | {ch} | {n} | {fer(cs,'shipped'):.3f} | {fer(cs,'fixed2'):.3f} | {fer(cs,'select'):.3f} | "
                  f"{fer(cs,'fallback'):.3f} | {ws}/{ls} p={mcnemar_p(ws,ls):.2g} | {wf}/{lf} p={mcnemar_p(wf,lf):.2g} | "
                  f"{wx}/{lx} p={mcnemar_p(wx,lx):.2g} |")

    print("\n## Falsifiers\n")
    # F1: no cell where select (or fallback) loses significantly vs shipped.
    fired = []
    for a in ("select", "fallback"):
        for c in cells:
            s = c["arms"][a]
            if s["lose"] > s["win"] and s["p"] < 0.05:
                fired.append((a, c["rung"], c["chan"], c["snr"], s["win"], s["lose"], s["p"]))
    print(f"F1 (no significant loss in any cell): {'FIRES ' + str(fired) if fired else 'does not fire'}")
    worst = []
    for a in ("select", "fallback"):
        for c in cells:
            s = c["arms"][a]
            if s["lose"] > s["win"]:
                worst.append((a, c["rung"], c["chan"], c["snr"], s["win"], s["lose"], s["p"]))
    print(f"    cells where {'/'.join(('select','fallback'))} lose > win at all (any p): {worst if worst else 'none'}")
    # F2: rung 3 moderate pooled +8/+12, select FER <= 0.15 (midpoint of shipped 0.24 and genie 0.056)
    cs = [c for c in cells if c["rung"] == 8 and c["chan"] == "moderate" and c["snr"] in (8.0, 12.0)]
    if cs:
        f_s, f_sel = fer(cs, "shipped"), fer(cs, "select")
        genie = 0.056
        rec = (f_s - f_sel) / (f_s - genie) if f_s > genie else float("nan")
        print(f"F2 (rung 3 moderate +8/+12, n={sum(c['n'] for c in cs)}): shipped {f_s:.3f}, select {f_sel:.3f}, "
              f"fallback {fer(cs,'fallback'):.3f}, genie-timing (repro, 0 Hz) {genie}; "
              f"recovered {100*rec:.0f}% of the gap; threshold <= 0.15: "
              f"{'does not fire' if f_sel <= 0.15 else 'FIRES'}")
    # F3: poor — select not significantly worse than shipped, and significantly better than fixed2 pooled.
    for r in rungs:
        cs = [c for c in cells if c["rung"] == r and c["chan"] == "poor"]
        if not cs:
            continue
        ws, ls = paired(cs, "select", "shipped")
        wx, lx = paired(cs, "select", "fixed2")
        ok = not (ls > ws and mcnemar_p(ws, ls) < 0.05) and (wx > lx and mcnemar_p(wx, lx) < 0.05)
        print(f"F3 (poor, rung {r}): select vs shipped {ws}/{ls} p={mcnemar_p(ws,ls):.2g}; select vs fixed2 {wx}/{lx} "
              f"p={mcnemar_p(wx,lx):.2g} -> {'does not fire' if ok else 'FIRES'}")
    # F4: awgn above the waterfall, select picks 0 on >= 95% of frames.
    for r in rungs:
        cs = [c for c in cells if c["rung"] == r and c["chan"] == "awgn" and c["arms"]["shipped"]["fer"] <= 0.10]
        if not cs:
            continue
        n = sum(c["n"] for c in cs)
        p0 = sum(c["arms"]["select"]["lead_hist"][0] for c in cs) / n
        print(f"F4 (awgn, rung {r}, cells with shipped FER <= 0.10, n={n}): lead 0 on {100*p0:.1f}% -> "
              f"{'does not fire' if p0 >= 0.95 else 'FIRES'}")

    # fallback usage and lead histograms pooled per channel
    print("\n## Selector behaviour per channel (all rungs, all SNRs)\n")
    print("| channel | n | select leads P=0..4 | fallback second passes | of which decoded |")
    print("|---|---|---|---|---|")
    for ch in chans:
        cs = [c for c in cells if c["chan"] == ch]
        n = sum(c["n"] for c in cs)
        lh = np.sum([c["arms"]["select"]["lead_hist"] for c in cs], axis=0)
        fbu = sum(c["arms"]["fallback"]["fallback_used"] for c in cs)
        w = sum(c["arms"]["fallback"]["win"] for c in cs)
        print(f"| {ch} | {n} | {[int(v) for v in lh]} | {fbu} | {w} |")

    if Path(args.repro).exists():
        rep = json.loads(Path(args.repro).read_text())["repro"][0]
        print("\n## Repro leg (rung 3, ccir_moderate, +8…+16, 0 Hz CFO, genie harness's frames)\n")
        p = rep["pooled"]
        print("| arm | FER (n=%d) | win/lose vs shipped | p |" % p["n"])
        print("|---|---|---|---|")
        for a, s in p["arms"].items():
            print(f"| {a} | {s['fer']:.3f} | {s['win']}/{s['lose']} | {s['p']:.2g} |")
        print(f"\nshipped vs genie-harness passband mismatches: {rep['mismatches']}")
    if "cpu" in lad:
        print("\n## CPU\n")
        c = lad["cpu"]
        print(f"platform: {c['platform']} ({c['machine']})\n")
        print("| rung | channel | SNR | n | shipped median | select ×  [IQR] | fallback × [IQR] | sum ratio select / fallback | decoded s/sel/fb |")
        print("|---|---|---|---|---|---|---|---|---|")
        for pt in c["points"]:
            rm, ri = pt["ratio_median"], pt["ratio_iqr"]
            print(f"| {pt['rung']} | {pt['chan']} | {pt['snr']:+.0f} | {pt['n']} | {pt['median_s']['shipped']*1e3:.0f} ms | "
                  f"{rm['select']:.2f} [{ri['select'][0]:.2f}, {ri['select'][1]:.2f}] | "
                  f"{rm['fallback']:.2f} [{ri['fallback'][0]:.2f}, {ri['fallback'][1]:.2f}] | "
                  f"{pt['ratio_mean']['select']:.2f} / {pt['ratio_mean']['fallback']:.2f} | "
                  f"{pt['decoded']['shipped']}/{pt['decoded']['select']}/{pt['decoded']['fallback']} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
