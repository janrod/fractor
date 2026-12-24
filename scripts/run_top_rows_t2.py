#!/usr/bin/env python3
"""T-qam path step 5: true coherent rows at the top, on the bare and the station's T/2 receiver.

PRD `docs/reference/prd_top_rung_2026-10-14.md` section 7 (reading rules written before the run).
`passband-sim`. The selectable coherent rungs 0, 1, 2, 3, 10, 11, 12, 13 and the rung-15 candidate
(`run_top_rung_step0.candidate`, injected only for its own cells), on `good` / `moderate` / AWGN, the
chain generator's grid extended to +30 dB@4k, 256 blocks on the campaign seeds. Each cell is
`run_surface_through_chain._task` with arms C (the bare `RungLink`, every emitted row's receiver)
and Z (`frac_spaced=True`, the station's T/2), decoded on the SAME audio, so the two pair block for
block. Records are the generator's own format.

    JOBS=8 python scripts/run_top_rows_t2.py results/top_rung_2026-10-14/rows_t2.jsonl
    python scripts/run_top_rows_t2.py --report results/top_rung_2026-10-14/rows_t2.jsonl
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import json  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

RUNGS = (0, 1, 2, 3, 10, 11, 12, 13, 15)
CHANNELS = ("good", "moderate", "awgn")
BLOCKS = 256
ARMS = ["C", "Z"]
SPREAD_DB = 0.5


def grid() -> tuple[float, ...]:
    import run_surface_through_chain as rst
    return tuple(rst.GRID_DB) + (28.0, 30.0)


def task(job: tuple) -> list[dict]:
    rung, channel, snr = job
    import arq.phy  # noqa: F401  (bind every importer of DEFAULT_LADDER before any patch)
    import run_surface_through_chain as rst

    return rst._task({"arms": list(ARMS), "rung": rung, "channel": channel, "snr": snr,
                      "blocks": BLOCKS})


def report(path: Path) -> None:
    import arq.fer_surface_chain as fsc
    from arq.rate_control import DEFAULT_LADDER, fer_crossing_db, own_regime

    g = grid()
    recs = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    by = {(r["arm"], r["rung"], r["channel"], float(r["snr"])): r for r in recs}
    shifts = {}
    print("rung  channel   bare(C) crossing  T/2(Z) crossing  shift   emitted-row crossing  "
          "C/Z FER at +28 +30   paired Z-won/Z-lost")
    for rung in RUNGS:
        name = DEFAULT_LADDER[rung].name if rung < len(DEFAULT_LADDER) else f"candidate {rung}"
        regime = own_regime(DEFAULT_LADDER[rung]) if rung < len(DEFAULT_LADDER) else "good"
        for ch in CHANNELS:
            rows = {a: [by.get((a, rung, ch, s)) for s in g] for a in ARMS}
            if not all(all(rows[a]) for a in ARMS):
                continue
            fer = {a: [round(1 - r["decoded"] / r["blocks"], 4) for r in rows[a]] for a in ARMS}
            xc, cc = fer_crossing_db(g, fer["C"])
            xz, cz = fer_crossing_db(g, fer["Z"])
            emitted = fsc.FER_SURFACE_CHAIN.get(name, {}).get(ch)
            xe = fer_crossing_db(fsc.SNR_GRID_DB, emitted)[0] if emitted else None
            won = sum(z and not c for rc, rz in zip(rows["C"], rows["Z"]) for c, z in zip(rc["ok"], rz["ok"]))
            lost = sum(c and not z for rc, rz in zip(rows["C"], rows["Z"]) for c, z in zip(rc["ok"], rz["ok"]))
            sh = (xz - xc) if (xc is not None and xz is not None) else None
            if ch == regime and sh is not None:
                shifts[rung] = sh
            fmt = lambda x: "  never " if x is None else f"{x:+8.2f}"  # noqa: E731
            print(f"{rung:>4}  {ch:<8} {fmt(xc)}{cc:>2}        {fmt(xz)}{cz:>2}   "
                  f"{('   n/a' if sh is None else f'{sh:+6.2f}')}   {fmt(xe)}"
                  f"             {fer['C'][-2]:.3f}/{fer['Z'][-2]:.3f} {fer['C'][-1]:.3f}/{fer['Z'][-1]:.3f}"
                  f"   {won:>5}/{lost:<5}{'  <- own regime' if ch == regime else ''}")
    if shifts:
        spread = max(shifts.values()) - min(shifts.values())
        print(f"\nown-regime T/2 shift: min {min(shifts.values()):+.2f}, max {max(shifts.values()):+.2f}, "
              f"spread {spread:.2f} dB -> "
              + ("the T/2 surface goes to the owner as a pricing change" if spread >= SPREAD_DB
                 else "ranking stands; propose only the +28/+30 extension"))


def main() -> int:
    if sys.argv[1] == "--report":
        report(Path(sys.argv[2]))
        return 0
    import run_surface_through_chain as rst

    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set(rst.load(out))
    jobs = [(r, c, float(s)) for r in RUNGS for c in CHANNELS for s in grid()
            if not all((a, r, c, float(s), BLOCKS) in done for a in ARMS)]
    # the slowest first: dense constellations and low SNR (more failing, longer decodes)
    jobs.sort(key=lambda j: (j[0] not in (27, 0, 24), j[1] == "awgn", j[2]))
    t0 = time.time()
    with Pool(int(os.environ.get("JOBS", "8")), maxtasksperchild=1) as pool, open(out, "a") as fh:
        for i, rs in enumerate(pool.imap_unordered(task, jobs), 1):
            for r in rs:
                fh.write(json.dumps(r) + "\n")
            fh.flush()
            r = rs[0]
            print(f"[{i}/{len(jobs)} {time.time() - t0:6.0f}s] rung {r['rung']:>2} {r['channel']:8s} "
                  f"{r['snr']:+5.0f} dB  " + "  ".join(f"{x['arm']} {x['fer']:.4f}" for x in rs)
                  + f"  cpu {sum(x['cpu_s'] for x in rs):.0f}s", flush=True)
    report(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
