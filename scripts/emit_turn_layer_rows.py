#!/usr/bin/env python3
"""Emit the FER rows of the turn layer's new blocks (rungs 4 / 5 at 448 / 560 bits) for protosim's FER model
(`prd_turn_layer_2026-11-09.md` §7 step 3). `sim`.

Input: :mod:`run_turn_blocks_f2` result files (paired against today's 96-bit arm, on every channel of the crawl
surface). Each row is on the crawl surface's grid (:data:`arq.fer_surface_crawl.SNR_GRID_DB`): inside the measured
range the block's measured FER, interpolated; outside it today's measured 96-bit row moved by the paired shift (the
block's FER-0.10 crossing less today's on that channel, or at FER 0.5 where the 0.10 crossing lies beyond the grid),
so nothing outside the measurement is invented. Writes ``arq/fer_surface_turn_layer.py``.

    python scripts/emit_turn_layer_rows.py f2_good.json f2_static.json ... [--out arq/fer_surface_turn_layer.py]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

KEYS = {4: "turn-layer-r4-448", 5: "turn-layer-r5-560"}
TODAY_KEY = {4: "robust-crawl-establish", 5: "robust-crawl-deep"}


def _level(snrs, fer, level: float) -> float | None:
    """The SNR where a monotone-ish FER curve crosses ``level``, by linear interpolation; ``None`` if it does not."""
    for (s0, f0), (s1, f1) in zip(zip(snrs, fer), zip(snrs[1:], fer[1:])):
        if (f0 - level) * (f1 - level) <= 0 and f0 != f1:
            return s0 + (level - f0) * (s1 - s0) / (f1 - f0)
    return None


def rows(paths: list[str]) -> tuple[dict, dict]:
    from arq.fer_surface_crawl import CHANNELS, FER_SURFACE, SNR_GRID_DB
    data: list[dict] = []
    for p in paths:
        data += json.loads(Path(p).read_text())["rows"]
    grid = np.asarray(SNR_GRID_DB, dtype=float)
    out, meta = {k: {} for k in KEYS.values()}, {}
    for rung, key in KEYS.items():
        for ch in CHANNELS:
            rr = [r for r in data if r["rung"] == rung and r["channel"] == ch]
            if not rr:
                continue
            snrs = sorted({r["snr"] for r in rr})
            blk = [1.0 - float(np.mean([r["block"] for r in rr if r["snr"] == s])) for s in snrs]
            tod = [1.0 - float(np.mean([r["today"] for r in rr if r["snr"] == s])) for s in snrs]
            shift = None
            for level in (0.10, 0.5, 0.3, 0.05):
                a, b = _level(snrs, tod, level), _level(snrs, blk, level)
                if a is not None and b is not None:
                    shift, at = b - a, level
                    break
            shift = 0.0 if shift is None else float(shift)
            today = np.asarray(FER_SURFACE[TODAY_KEY[rung]][ch], dtype=float)
            moved = np.interp(grid - shift, grid, today)
            row = np.where((grid >= snrs[0]) & (grid <= snrs[-1]), np.interp(grid, snrs, blk), moved)
            out[key][ch] = tuple(round(float(v), 4) for v in row)
            meta[f"{key}/{ch}"] = {"shift_db": round(shift, 2), "measured_db": [snrs[0], snrs[-1]],
                                   "seeds": len(rr) // len(snrs)}
    return out, meta


def crawl_rows(dir_block: str, dir_k96: str) -> tuple[dict, dict]:
    """Rung 4's row from the crawl-surface harness (`run_crawl_fer_surface.py`), the harness every other robust row is
    measured on, paired with the same harness's 96-bit arm on the same seeds (`v8_flip_2026-11-11.md`, "The paired
    run decides it"). Inside the measured range the measured FER; outside it today's 96-bit row moved by the paired
    shift, as :func:`rows` does."""
    from arq.fer_surface_crawl import FER_SURFACE, SNR_GRID_DB
    from run_crawl_fer_surface import load
    blk, k96 = load(Path(dir_block), 10 ** 9), load(Path(dir_k96), 10 ** 9)
    grid = np.asarray(SNR_GRID_DB, dtype=float)
    out, meta = {}, {}
    for (ch, rung), pts in sorted(blk.items()):
        if rung != 4:
            continue
        snrs = sorted(s for s in pts if s != "_git")
        fer = [1.0 - float(np.mean(pts[s])) for s in snrs]
        paired = k96[(ch, 4)]
        tod = [1.0 - float(np.mean(paired[s])) for s in snrs]
        shift = None
        for level in (0.10, 0.5, 0.3, 0.05):
            a, b = _level(snrs, tod, level), _level(snrs, fer, level)
            if a is not None and b is not None:
                shift = b - a
                break
        shift = 0.0 if shift is None else float(shift)
        today = np.asarray(FER_SURFACE[TODAY_KEY[4]][ch], dtype=float)
        moved = np.interp(grid - shift, grid, today)
        row = np.where((grid >= snrs[0]) & (grid <= snrs[-1]), np.interp(grid, snrs, fer), moved)
        out[ch] = tuple(round(float(v), 4) for v in row)
        meta[f"{KEYS[4]}/{ch}"] = {"shift_db": round(shift, 2), "measured_db": [snrs[0], snrs[-1]],
                                   "seeds": max(len(pts[s]) for s in snrs), "harness": "run_crawl_fer_surface",
                                   "git": pts["_git"]}
    return out, meta


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("--out", default=str(_REPO / "arq" / "fer_surface_turn_layer.py"))
    ap.add_argument("--r4-crawl", nargs=2, metavar=("BLOCK_DIR", "K96_DIR"), default=None,
                    help="take rung 4's row from the crawl-surface harness, paired with its 96-bit arm")
    a = ap.parse_args()
    table, meta = rows(a.inputs)
    if a.r4_crawl:
        r4, r4_meta = crawl_rows(*a.r4_crawl)
        table[KEYS[4]] = {ch: r4[ch] for ch in table[KEYS[4]] if ch in r4} | {ch: r for ch, r in r4.items()}
        meta = {k: v for k, v in meta.items() if not k.startswith(KEYS[4] + "/")} | r4_meta
    lines = ['"""FER rows of the turn layer\'s new DATA blocks (rungs 4 / 5 at 448 / 560 bits), on the crawl surface\'s grid.',
             "",
             "GENERATED by ``scripts/emit_turn_layer_rows.py`` from the paired F2 runs (`prd_turn_layer_2026-11-09.md` §6 F2,",
             "`scripts/run_turn_blocks_f2.py`); do not edit by hand. Inside each channel's measured range the block's measured",
             "FER; outside it today's 96-bit row moved by the paired shift. `sim`.",
             *(["",
                "Rung 4's row is from the crawl-surface harness, paired with its 96-bit arm on the same seeds",
                "(``--r4-crawl``, `docs/bench_results/v8_flip_2026-11-11.md`): F2's 448-bit shifts did not reproduce there."]
               if a.r4_crawl else []),
             '"""', "", "#: Per key and channel: the paired shift (dB, the block's crossing less today's) and the measured range.",
             f"PROVENANCE: dict[str, dict] = {json.dumps(meta, indent=1)}", "",
             "FER_SURFACE: dict[str, dict[str, tuple[float, ...]]] = {"]
    for key, chans in table.items():
        lines.append(f"    {key!r}: {{")
        for ch, row in chans.items():
            lines.append(f"        {ch!r}: {row!r},")
        lines.append("    },")
    lines.append("}")
    Path(a.out).write_text("\n".join(lines) + "\n")
    for k, v in meta.items():
        print(k, v)
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
