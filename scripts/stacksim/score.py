"""The one stack-sim scorer, validity built in (owner GO 2026-11-25, `docs/reference/prd_harnesses_2026-11-25.md` §7).

A run counts only when its summary says it is valid: no late block (the medium fell behind real time), no transmit
underrun, at least one key-down. The runner writes that verdict (`run.py`, `valid` and `void_reasons`); a summary written
before it is judged here from the same fields, never assumed valid. Two scratch scorers once scored void runs (the
2026-11-22 night), which is why validity lives with the run and one scorer reads it.

A grid is a directory of runs named ``<ARM>_<cell>_s<seed>``. Against a reference arm (main, usually ``N``) each cell
gives the paired goodput ratios (F3: geometric mean over pairs, per-cell median and minimum, bit-exactness), receive CPU
per second of audio (F5), the longest silent-window overrun past its ceiling, and every overlap over 1 s.

Usage: ``python scripts/stacksim/score.py <grid dir> <ARM> [<REF>=N]``.
"""
from __future__ import annotations

import collections
import json
import math
import statistics as st
import sys
from dataclasses import dataclass, field
from pathlib import Path

__all__ = ["run_validity", "load_run", "score_grid", "GridScore", "cell_args", "PHASE_C_CELLS"]

#: The phase C grid's cells in their registered order (`frame_driven_completion_plan_2026-11-23.md` phase C).
PHASE_C_CELLS = ("wgn20", "mpg10", "wgnm2", "wgn10", "mpg15", "mpg5", "mpm15", "mpm10", "mpp15", "mpp10", "wgn0")
#: Each cell's `run.py` channel arguments. A cell's name is its SNR in dB@3k (the incumbents' bandwidth, ``m`` for
#: minus) and its Watterson profile (wgn none, mpg good, mpm moderate, mpp poor); ``--snr`` is dB@4k, 1.25 dB lower
#: (10 log10(4/3)).
_PROFILES = {"wgn": None, "mpg": "good", "mpm": "moderate", "mpp": "poor"}


def cell_args(cell: str) -> list[str]:
    """``run.py`` arguments for a cell named as in `PHASE_C_CELLS` (``mpp10`` is +8.75 dB@4k on ``poor``)."""
    prof, snr = _PROFILES[cell[:3]], cell[3:]
    snr4k = (-float(snr[1:]) if snr.startswith("m") else float(snr)) - 1.25
    return ["--snr", f"{snr4k:g}", *(["--fading", prof] if prof else [])]


def run_validity(summary: dict) -> tuple[bool, list[str]]:
    """``(valid, reasons)`` for one run's summary: the runner's verdict if it wrote one, else derived from its fields."""
    if "valid" in summary and "void_reasons" in summary:
        return bool(summary["valid"]), list(summary["void_reasons"])
    reasons = []
    if summary.get("late_blocks"):
        reasons.append(f"late_blocks={summary['late_blocks']}")
    if summary.get("tx_underruns"):
        reasons.append(f"tx_underruns={summary['tx_underruns']}")
    if not summary.get("keydowns"):
        reasons.append("no key-down")
    return not reasons, reasons


@dataclass
class Run:
    tag: str
    summary: dict
    valid: bool
    void_reasons: list
    rx_cpu_s: float = 0.0
    rx_audio_s: float = 0.0
    worst_silent_overrun_s: float = 0.0


def load_run(path: Path) -> Run | None:
    """One run directory, or ``None`` if it has no summary (a run that never finished)."""
    p = Path(path) / "summary.json"
    if not p.exists():
        return None
    summary = json.loads(p.read_text())
    valid, reasons = run_validity(summary)
    run = Run(Path(path).name, summary, valid, reasons)
    for side in "AB":
        f = Path(path) / f"{side}.jsonl"
        if not f.exists():
            continue
        for line in f.read_text().splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("event") != "rx":
                continue
            dur = r["window_close_mono"] - r["window_open_mono"]
            if r.get("rx_cpu_s") is not None:
                run.rx_cpu_s += float(r["rx_cpu_s"])
                run.rx_audio_s += dur
            heard = r.get("heard")
            heard = len(heard) if isinstance(heard, list) else (heard or 0)
            if not heard and r.get("listen_s") is not None:
                run.worst_silent_overrun_s = max(run.worst_silent_overrun_s, dur - float(r["listen_s"]))
    return run


@dataclass
class GridScore:
    arm: str
    ref: str
    ratios: dict = field(default_factory=lambda: collections.defaultdict(list))
    cpu: dict = field(default_factory=lambda: collections.defaultdict(list))
    overrun: dict = field(default_factory=lambda: collections.defaultdict(list))
    overlaps: list = field(default_factory=list)
    not_exact: list = field(default_factory=list)
    voids: dict = field(default_factory=lambda: collections.defaultdict(list))
    missing: list = field(default_factory=list)
    #: Void tries a driver re-ran and renamed (``<tag>.void<k>``), per arm: not scored, counted so a grid that needed many
    #: retries says so.
    void_retries: dict = field(default_factory=lambda: collections.defaultdict(int))

    @property
    def pairs(self) -> int:
        return sum(len(v) for v in self.ratios.values())

    def geomean(self) -> float:
        v = [x for xs in self.ratios.values() for x in xs]
        return math.exp(sum(map(math.log, v)) / len(v)) if v else float("nan")

    def cpu_geomean(self) -> float:
        v = [x for xs in self.cpu.values() for x in xs]
        return math.exp(sum(map(math.log, v)) / len(v)) if v else float("nan")

    def cells_below(self, bar: float = 0.95) -> list:
        return [c for c in self.ratios if self.ratios[c] and st.median(self.ratios[c]) < bar]


def score_grid(grid: Path, arm: str, ref: str = "N") -> GridScore:
    """Every ``<arm>_<cell>_s<seed>`` run paired with ``<ref>_<cell>_s<seed>``; void runs listed, never scored."""
    grid = Path(grid)
    out = GridScore(arm, ref)
    for prefix in (arm, ref):
        for d in sorted(grid.glob(f"{prefix}_*_s*")):
            if d.is_dir() and ".void" in d.name:
                out.void_retries[prefix] += 1
            if d.is_dir() and ".void" not in d.name:
                r = load_run(d)
                if r is not None and not r.valid:
                    out.voids[prefix].append((d.name, r.void_reasons))
    for d in sorted(grid.glob(f"{arm}_*_s*")):
        if not d.is_dir() or ".void" in d.name:
            continue
        tag = d.name[len(arm) + 1:]
        cell = tag.rsplit("_s", 1)[0]
        a, n = load_run(d), load_run(grid / f"{ref}_{tag}")
        if a is None or n is None or not a.valid or not n.valid:
            out.missing.append((tag, a is None or not a.valid, n is None or not n.valid))
            continue
        sa, sn = a.summary, n.summary
        if not sa.get("delivered_bit_exact"):
            out.not_exact.append(tag)
        if sa.get("goodput_to_delivery_bps") and sn.get("goodput_to_delivery_bps"):
            out.ratios[cell].append(round(sa["goodput_to_delivery_bps"] / sn["goodput_to_delivery_bps"], 3))
        if a.rx_audio_s and n.rx_audio_s and n.rx_cpu_s:
            out.cpu[cell].append((a.rx_cpu_s / a.rx_audio_s) / (n.rx_cpu_s / n.rx_audio_s))
        out.overrun[cell].append(round(a.worst_silent_overrun_s, 1))
        out.overlaps += [(tag, round(c["overlap_s"], 2)) for c in sa.get("collisions", []) if c.get("overlap_s", 0) > 1.0]
    return out


def report(g: GridScore, cells=PHASE_C_CELLS) -> str:
    lines = [f"arm {g.arm} against {g.ref}: {g.pairs} pairs",
             f"{'cell':7} {'n':>2} {'F3 med':>7} {'min':>6} {'F5 med':>7} {'overrun s':>9}"]
    for c in list(cells) + [c for c in g.ratios if c not in cells]:
        v = g.ratios.get(c)
        if not v:
            continue
        cpu = st.median(g.cpu[c]) if g.cpu.get(c) else float("nan")
        lines.append(f"{c:7} {len(v):2d} {st.median(v):7.3f} {min(v):6.3f} {cpu:7.3f} {max(g.overrun[c]):9.1f}")
    lines += [f"F3: geomean {g.geomean():.3f}; cells median < 0.95: {g.cells_below()}; not bit-exact: {g.not_exact}",
              f"F5: geomean {g.cpu_geomean():.3f}; cells median > 1.00: "
              f"{[c for c in g.cpu if g.cpu[c] and st.median(g.cpu[c]) > 1.0]}",
              f"overlaps > 1 s: {g.overlaps}",
              f"void runs (listed, not scored): {dict(g.voids)}; void retries re-run by the driver: {dict(g.void_retries)}",
              f"pairs missing a valid run (tag, arm void/missing, ref void/missing): {g.missing}"]
    return "\n".join(lines)


def main(argv=None) -> int:
    a = sys.argv[1:] if argv is None else argv
    if len(a) not in (2, 3):
        print(__doc__.split("Usage:")[1].strip())
        return 2
    print(report(score_grid(Path(a[0]), a[1], a[2] if len(a) == 3 else "N")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
