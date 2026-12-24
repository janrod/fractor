#!/usr/bin/env python3
"""Grade `results/redecode_coherent_captures.json` — the real-HF leg of
`docs/bench_results/adaptive_alignment_2026-09-27.md` — mechanically.

Prints, from the per-frame records: the gate; each arm's frame and block totals; every
pairing that answers a question (each arm vs the shipped gate arm, and each adaptive arm vs
its OWN span's shipped arm, so the switch is not credited with what T/2 or the span bought);
exact McNemar on the discordant frames; the lead the selector chose on frames that actually
decoded (the histogram over every demodulated slot is dominated by noise slots, where a
flat energy profile makes any lead admissible); the fallback's fire/convert counts; and the
per-block table for every block with a decode in any arm.

Usage::

    python scripts/analyze_redecode_coherent_captures.py [--json results/redecode_coherent_captures.json]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scipy.stats import binomtest


def mcnemar_p(win: int, lose: int) -> float:
    n = win + lose
    return 1.0 if n == 0 else float(binomtest(min(win, lose), n, 0.5).pvalue)


#: (arm, reference) pairs. Each adaptive arm against the SAME-span shipped arm, and every
#: arm against the gate arm — so "what the switch buys" and "what T/2 / 12 taps buy" are
#: separate numbers.
PAIRS = [
    ("select", "shipped"), ("fallback", "shipped"),
    ("t2", "shipped"), ("t2_select", "shipped"), ("t2_fallback", "shipped"),
    ("t2_12", "shipped"), ("t2_12_select", "shipped"), ("t2_12_fallback", "shipped"),
    ("t2_select", "t2"), ("t2_fallback", "t2"),
    ("t2_12_select", "t2_12"), ("t2_12_fallback", "t2_12"),
    ("t2_12", "t2"),
    # The 2026-09-27 energy-gate candidate (`acq_gate_validation_2026-09-27.md` V6): the
    # peak-relative gate alone against the legacy receiver at the same span, and with the
    # alignment against today's shipped receiver (`current` == `fallback`, which the
    # ("current", "fallback") pair asserts at 0/0).
    ("gate", "shipped"), ("current", "fallback"), ("current", "shipped"), ("peak", "current"),
    ("t2_gate", "t2"), ("t2_current", "t2_fallback"), ("t2_current", "t2"), ("t2_peak", "t2_current"),
    ("t2_12_current", "t2_12_fallback"),
]


def attempted_blocks(rows):
    for u in rows:
        for b in u["blocks"]:
            if b.get("status") == "attempted":
                yield u, b


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="results/redecode_coherent_captures.json")
    args = ap.parse_args(argv)
    d = json.loads(Path(args.json).read_text())
    arms = list(d["arms"])
    rows = d["rows"]
    g = d["gate"]
    print(f"# {args.json} — evidence class {d['evidence_class']}\n")
    print(f"gate: shipped frame 0 vs decodes.json agree on {g['agree']}/{g['attempted']} attempted "
          f"(session, receiver, block); mismatches {g['mismatches']}\n")

    blocks = list(attempted_blocks(rows))
    n_frames = sum(b["repeats"] for _, b in blocks)
    demod = sum(1 for _, b in blocks for f in b["arms"]["shipped"]["frames"] if not f["skipped"])
    print(f"{len(blocks)} attempted blocks, {n_frames} frame slots, {demod} demodulated by the "
          f"shipped arm (the rest: no acquisition or slot past the recording)\n")

    print("## Per arm\n")
    print("| arm | frames bit-exact | blocks with ≥1 | lead P=0..4 on ITS decoded frames | fallback fired / converted |")
    print("|---|---|---|---|---|")
    for a in arms:
        dec = blocks_any = fired = conv = 0
        lh = [0] * 5
        for _, b in blocks:
            fr = b["arms"][a]["frames"]
            k = sum(f["ok"] for f in fr)
            dec += k
            blocks_any += int(k > 0)
            for f in fr:
                if f["ok"] and f["lead"] is not None:
                    lh[f["lead"]] += 1
                if f["fb"]:
                    fired += 1
                    conv += int(f["ok"])
        print(f"| {a} | {dec}/{n_frames} | {blocks_any} | {lh} | {fired} / {conv} |")

    print("\n## Pairings (exact McNemar on discordant frames)\n")
    print("| arm | vs | win | lose | p | wins' leads P=0..4 | losses' leads |")
    print("|---|---|---|---|---|---|---|")
    for a, ref in PAIRS:
        if a not in arms or ref not in arms:
            continue
        win = lose = 0
        wl, ll = [0] * 5, [0] * 5
        for _, b in blocks:
            for f, f0 in zip(b["arms"][a]["frames"], b["arms"][ref]["frames"]):
                if f["ok"] and not f0["ok"]:
                    win += 1
                    if f["lead"] is not None:
                        wl[f["lead"]] += 1
                if f0["ok"] and not f["ok"]:
                    lose += 1
                    if f["lead"] is not None:
                        ll[f["lead"]] += 1
        print(f"| {a} | {ref} | {win} | {lose} | {mcnemar_p(win, lose):.3g} | {wl} | {ll} |")

    print("\n## Blocks with a decode in any arm\n")
    print("| session | receiver | rung | frames | W | shipped | select | fallback | t2 | t2_select | t2_fallback | t2_12 | t2_12_select | t2_12_fallback | shipped slots |")
    print("|---|---|---|---|---|" + "---|" * len(arms) + "---|")
    for u, b in blocks:
        if not any(x["decoded"] for x in b["arms"].values()):
            continue
        cells = " | ".join(f"{b['arms'][a]['decoded']}/{b['arms'][a]['n']}" for a in arms)
        slots = [f["i"] for f in b["arms"]["shipped"]["frames"] if f["ok"]]
        print(f"| {u['session']} | {u['receiver']} | {b['rung']} | {b['repeats']} | "
              f"{b['watts_mean']} | {cells} | {slots} |")

    print("\n## Selector on the frames the SHIPPED arm decoded (is a real decoded frame late-anchored?)\n")
    for a in ("select", "t2_select", "t2_12_select"):
        if a not in arms:
            continue
        lh = [0] * 5
        for _, b in blocks:
            for f, f0 in zip(b["arms"][a]["frames"], b["arms"]["shipped"]["frames"]):
                if f0["ok"] and f["lead"] is not None:
                    lh[f["lead"]] += 1
        print(f"{a}: leads P=0..4 = {lh}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
