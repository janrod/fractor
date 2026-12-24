#!/usr/bin/env python3
"""Per-rung decode cost on this machine: an instrument for the real-time budget (BACKLOG 4c). `passband-sim`.

`docs/reference/prd_realtime_budget_2026-11-25.md` §2 item 2 (every rung's decode has a stated worst case) and §2a
item 3 (a per-rung cost table per machine). For each rung of the station's ladder, built through the one wiring
(`arq.stack.build_stack` with the station's settings):

1. **known-good first**: one frame at ``--snr`` (default +20 dB@4k) decodes bit-exact, or the rung is reported
   ``REFUSED`` and no number is written for it (CLAUDE.md: never trust a harness that has not decoded a known-good
   input);
2. the process CPU of decoding that frame (`RungLink.receive_burst`, one slot), the median of ``--repeat`` runs;
3. the worst case: the largest of the decodes of the same span holding noise alone and holding the frame at each SNR
   of ``WORST_GRID_DB`` (down past every rung's floor): noise alone is not every rung's worst case, since a rung whose
   acquisition finds no preamble runs no decoder at all (rungs 0, 11 and 13 spend nothing on noise), while a frame
   below its floor acquires and then fails every pass; the median of ``--repeat`` runs at each point. The coherent
   rungs also report the worst case's work in symbol-iterations (`modem.decode_budget`), a count no machine changes.

Each is divided by the frame's own airtime (``audio.size / fs``, a measurement, not the ladder's price), so a figure
above 1.0 is a frame this machine cannot decode in the time it took to send. Process time, one thread: BLAS is pinned
before NumPy loads. Run it on an idle machine and quote the machine with the table.

    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 python scripts/rung_cost_table.py --json out.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import platform  # noqa: E402
import statistics  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arq.stack import StackSettings, build_stack  # noqa: E402
from arq.turn import TurnRole  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402

PAD_S = 0.5
#: The frame's SNRs the worst case is taken over, dB@4k, from decodable to below the deepest rung's floor.
WORST_GRID_DB = (10.0, 5.0, 0.0, -3.0, -6.0, -10.0, -14.0, -18.0)


def _cpu(fn, repeat: int) -> float:
    out = []
    for _ in range(repeat):
        t = time.process_time()
        fn()
        out.append(time.process_time() - t)
    return statistics.median(out)


def _units(rl, y) -> float | None:
    """Symbol-iterations one decode of ``y`` spends (coherent rungs; ``None`` where no turbo loop charges)."""
    import modem.decode_budget as db
    with db.window(1e18) as b:
        rl.receive_burst(y, 1)
    return None if b is None else float(b.spent)


def measure(rung: int, link, *, snr_db: float, repeat: int, seed: int) -> dict:
    rl = link.link(rung)
    fs = float(rl.fs)
    rng = np.random.default_rng([seed, rung])
    bits = rng.integers(0, 2, rl.k).astype(np.int8)
    burst = np.asarray(rl.transmit_burst([bits]), dtype=float)
    pad = np.zeros(int(PAD_S * fs))
    x = np.concatenate([pad, burst, pad])
    p = tx_power(burst)

    def at(db_, salt):
        return add_snr4k_noise(x, p, db_, fs, rng=np.random.default_rng([seed, rung, salt]))[0]
    good = at(snr_db, 1)
    airtime = burst.size / fs
    res, _info = rl.receive_burst(good, 1)
    got = res[0].bits if res else None
    exact = got is not None and np.array_equal(np.asarray(got, dtype=np.int8), bits)
    row = {"rung": rung, "family": "robust" if rl.is_robust else "coherent", "fs": fs, "k": int(rl.k),
           "airtime_s": round(airtime, 3), "known_good": bool(exact)}
    if not exact:
        row["status"] = "REFUSED: the known-good frame did not decode bit-exact"
        return row
    good_s = _cpu(lambda: rl.receive_burst(good, 1), repeat)
    noise = add_snr4k_noise(np.zeros_like(x), p, snr_db, fs, rng=np.random.default_rng([seed, rung, 2]))[0]
    cases = [("noise", noise)] + [(f"{g:+.0f}", at(g, 10 + i)) for i, g in enumerate(WORST_GRID_DB)]
    cpu = {name: _cpu(lambda y=y: rl.receive_burst(y, 1), repeat) for name, y in cases}
    worst = max(cpu, key=cpu.get)
    units = None if rl.is_robust else {name: _units(rl, y) for name, y in cases}
    row.update(status="ok", good_cpu_s=round(good_s, 4), good_rt=round(good_s / airtime, 3),
               worst_case=worst, worst_cpu_s=round(cpu[worst], 4), worst_rt=round(cpu[worst] / airtime, 3),
               cpu_by_case={k: round(v, 4) for k, v in cpu.items()},
               worst_units=(max(units.values()) if units else None), units_by_case=units)
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rungs", type=int, nargs="*", default=None, help="default: the station's ladder")
    ap.add_argument("--snr", type=float, default=20.0, help="the known-good frame's and the noise's level, dB@4k")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    link, _sess = build_stack(StackSettings(), role=TurnRole.RESPONDER, session_id=1)
    rungs = a.rungs if a.rungs else list(link.rungs)
    machine = f"{platform.node()} {platform.machine()} {platform.processor() or ''}".strip()
    print(f"rung cost table on {machine}, python {platform.python_version()}, process time, BLAS pinned to "
          f"{os.environ.get('OPENBLAS_NUM_THREADS')} thread(s), known-good at {a.snr:+.1f} dB@4k, median of {a.repeat}")
    print(f"{'rung':>4} {'family':8} {'airtime s':>9} {'good cpu s':>10} {'good x rt':>9} {'worst at':>8} "
          f"{'worst cpu s':>11} {'worst x rt':>10} {'worst units':>11}")
    rows = []
    for r in rungs:
        row = measure(r, link, snr_db=a.snr, repeat=a.repeat, seed=a.seed)
        rows.append(row)
        if row["status"] != "ok":
            print(f"{r:>4} {row['family']:8} {row['airtime_s']:9.3f}  {row['status']}", flush=True)
            continue
        u = row["worst_units"]
        print(f"{r:>4} {row['family']:8} {row['airtime_s']:9.3f} {row['good_cpu_s']:10.3f} {row['good_rt']:9.3f} "
              f"{row['worst_case']:>8} {row['worst_cpu_s']:11.3f} {row['worst_rt']:10.3f} "
              f"{'' if u is None else f'{u:.0f}':>11}", flush=True)
    if a.json:
        Path(a.json).write_text(json.dumps({"machine": machine, "python": platform.python_version(),
                                            "snr_db": a.snr, "repeat": a.repeat, "rows": rows}, indent=1))
    return 0 if all(r["status"] == "ok" for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
