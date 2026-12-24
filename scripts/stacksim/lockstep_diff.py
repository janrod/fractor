"""Do two trees decide alike? Lockstep stack-sim over the grid, both trees under this tree's harness.

Real-time stack-sim cannot say whether a change altered a decision on a fading cell: a reply's latency shifts each
frame against the noise, so one seed is one draw (the daemon branch's mpp10 seeds read 423.9 to 1249.0 bps on the same
code, `docs/bench_results/station_daemon_2026-11-25.md` §10). Lockstep (`docs/reference/prd_harnesses_2026-11-25.md`
§8) repeats both the timing and the noise, so two trees that decide alike produce identical medium key-down logs,
identical rate decisions and identical delivery, and the first difference names the decision that changed.

Each revision is checked out into its own worktree with this tree's `stacksim/` and `scripts/stacksim/` laid over it
(the harness touches no station code, falsifier 4 of §8), so both run under one harness. The overlay comes from this
tree's committed HEAD; uncommitted harness edits are refused, so the comparison names a revision. A run is compared
only when the one scorer calls it valid (`score.run_validity`).

Usage::

    python scripts/stacksim/lockstep_diff.py <rev A> <rev B> [--cells wgn20 mpp10 ...] [--seeds 1 2 3] [--jobs N]

Exit 0 if every compared run is identical, 1 if any differs, 2 if a run failed or was void.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parents[1]
sys.path.insert(0, str(_HERE))
import score  # noqa: E402

HARNESS = ("stacksim", "scripts/stacksim")


def _git(*args: str, cwd: Path = _REPO) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def keydowns(run: Path) -> list[tuple]:
    """The medium's key-downs: who keyed, when (medium time, which lockstep repeats exactly) and how much audio."""
    out = []
    for line in open(run / "medium.jsonl"):
        e = json.loads(line)
        if e.get("event") == "keydown":
            out.append((e["station"], e["t_start"], e["t_end"], e.get("live_samples")))
    return out


def decisions(run: Path) -> list[dict]:
    """The rate decisions per received burst (`run.py` adaptation rows), without their time. The key-downs carry the
    timing exactly, in medium samples; a row's time is a station stamp rounded to 0.1 s, and one on a block boundary
    (65.05 s) rounded to 65.0 in one run and 65.1 in its identical twin (wgn0, 2026-11-26)."""
    p = run / "adaptation.jsonl"
    return [{k: v for k, v in json.loads(line).items() if k != "t"} for line in open(p)] if p.exists() else []


def compare(a: Path, b: Path) -> dict:
    """``{"identical": bool, "what": ..., "index": i, "a": ..., "b": ...}`` for two run directories: delivery first,
    then the first key-down and the first rate decision that differ."""
    sa, sb = (json.loads((r / "summary.json").read_text()) for r in (a, b))
    for key in ("delivered_bit_exact", "delivered_bytes", "goodput_to_delivery_bps"):
        if sa.get(key) != sb.get(key):
            return {"identical": False, "what": key, "a": sa.get(key), "b": sb.get(key)}
    for what, xa, xb in (("keydown", keydowns(a), keydowns(b)), ("decision", decisions(a), decisions(b))):
        for i, (ea, eb) in enumerate(zip(xa, xb)):
            if ea != eb:
                return {"identical": False, "what": what, "index": i, "a": ea, "b": eb}
        if len(xa) != len(xb):
            return {"identical": False, "what": f"{what} count", "a": len(xa), "b": len(xb)}
    return {"identical": True, "keydowns": len(keydowns(a)), "goodput": sa.get("goodput_to_delivery_bps")}


def worktree(rev: str, root: Path, harness_rev: str) -> Path:
    """``rev``'s tree with ``harness_rev``'s harness laid over it, under ``root`` (reused if already built)."""
    sha = _git("rev-parse", "--short=10", rev)
    wt = root / f"wt_{sha}"
    if not wt.exists():
        _git("worktree", "add", "--detach", str(wt), sha)
        _git("checkout", harness_rev, "--", *HARNESS, cwd=wt)
        env = _REPO / ".env"
        if env.exists():                  # the antenna interlock reads it; a worktree without it exits 2
            shutil.copy(env, wt / ".env")
        lib = _REPO / "results" / "stacksim" / "paths" / "library.json"
        if lib.exists():                  # git-ignored like .env: a trace cell (`trace:...`) needs it, or the medium exits
            (wt / lib.relative_to(_REPO)).parent.mkdir(parents=True, exist_ok=True)   # and the run is void (2026-11-28)
            shutil.copy(lib, wt / lib.relative_to(_REPO))
    return wt


def run_one(wt: Path, cell: str, seed: int, out: Path, payload_bytes: int, cap_s: float,
            station_args: tuple[str, ...] = ()) -> Path:
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
               FRACTOR_ANTENNA_BAND="dummy")
    cmd = [sys.executable, "scripts/stacksim/run.py", *score.cell_args(cell), "--payload-bytes", str(payload_bytes),
           "--seed", str(seed), "--cap-s", str(cap_s), "--lockstep", "--out", str(out)]
    if station_args:
        cmd += ["--", *station_args]      # to both stations (e.g. `--target JA1CALL`: a named call, as Pat's)
    with open(f"{out}.log", "w") as log:
        subprocess.run(cmd, cwd=wt, env=env, stdout=log, stderr=subprocess.STDOUT, check=False)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("rev_a")
    ap.add_argument("rev_b")
    ap.add_argument("--cells", nargs="+", default=list(score.PHASE_C_CELLS))
    ap.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3])
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 3),
                    help="runs at once; each is a medium and two stations (default: cores / 3)")
    ap.add_argument("--payload-bytes", type=int, default=3000)
    ap.add_argument("--cap-s", type=float, default=1800.0)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--keep-worktrees", action="store_true")
    ap.add_argument("--station-arg", action="append", default=[], metavar="ARG",
                    help="passed to both stations of every run, repeatable (`--station-arg=--target --station-arg=JA1CALL`)")
    a = ap.parse_args(argv)
    if _git("status", "--porcelain", "--", *HARNESS):
        ap.error("the harness (stacksim/, scripts/stacksim/) has uncommitted changes; commit them so the overlay is a "
                 "revision")
    harness_rev = _git("rev-parse", "--short=10", "HEAD")
    out = (a.out or _REPO / "results" / "lockstep_diff" / time.strftime("%Y%m%dT%H%M%S")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    wts = {"A": worktree(a.rev_a, out, harness_rev), "B": worktree(a.rev_b, out, harness_rev)}
    jobs = [(arm, cell, seed) for cell in a.cells for seed in a.seeds for arm in ("A", "B")]
    try:
        with cf.ThreadPoolExecutor(a.jobs) as pool:
            list(pool.map(lambda j: run_one(wts[j[0]], j[1], j[2], out / f"{j[0]}_{j[1]}_s{j[2]}", a.payload_bytes,
                                            a.cap_s, tuple(a.station_arg)), jobs))
    finally:
        if not a.keep_worktrees:
            for wt in set(wts.values()):      # one worktree when both sides name the same revision (a control)
                _git("worktree", "remove", "--force", str(wt))
    rows, worst = [], 0
    for cell in a.cells:
        for seed in a.seeds:
            ra, rb = out / f"A_{cell}_s{seed}", out / f"B_{cell}_s{seed}"
            runs = [score.load_run(r) for r in (ra, rb)]
            if any(r is None or not r.valid for r in runs):
                why = ["no summary" if r is None else ",".join(r.void_reasons) for r in runs]
                rows.append({"cell": cell, "seed": seed, "identical": None, "void": why})
                worst = 2
                continue
            c = compare(ra, rb)
            rows.append({"cell": cell, "seed": seed, **c})
            worst = max(worst, 0 if c["identical"] else 1)
    report = {"rev_a": _git("rev-parse", "--short=10", a.rev_a), "rev_b": _git("rev-parse", "--short=10", a.rev_b),
              "harness": harness_rev, "payload_bytes": a.payload_bytes, "rows": rows}
    (out / "diff.json").write_text(json.dumps(report, indent=1))
    print(f"A {report['rev_a']}  B {report['rev_b']}  harness {harness_rev}  ({out})")
    for r in rows:
        if r["identical"] is None:
            print(f"  {r['cell']:6} s{r['seed']}  VOID {r['void']}")
        elif r["identical"]:
            print(f"  {r['cell']:6} s{r['seed']}  identical  {r['keydowns']} key-downs, {r['goodput']} bps")
        else:
            print(f"  {r['cell']:6} s{r['seed']}  DIFFERS at {r['what']} {r.get('index', '')}: A {r['a']}  B {r['b']}")
    return worst


if __name__ == "__main__":
    sys.exit(main())
