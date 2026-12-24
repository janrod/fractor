#!/usr/bin/env python3
"""W-v5 item 1 (P-hdr) Step 0: how much session-window decode CPU goes on wrong length guesses. `passband-sim`.

`prd_wire_v5_2026-10-13.md` §2: one robust preamble pattern names several frame lengths, so the receiver
decodes each candidate geometry in turn and a wrong guess costs a whole decode. A frame-type field after
the preamble (P-hdr) would name the geometry. The falsifier, written 2026-10-13: the chosen carrier must cut
session-window decode CPU by at least 30% with no loss in P(detect) at each rung's floor.

This Step 0 measures the most P-hdr could save, before anything is built. A real two-station session on the
deployable's own ladder (`run_crawl_fidelity_e2e.one`, arm `real`: the station's `StreamingReceiver` over
real audio, the crawl detector on every window) runs with `AdaptiveLink.receive` and
`AdaptiveLink._receive_robust` timed (`time.process_time`, one thread). Every robust candidate is
grouped by its preamble (`preamble_len`, `pre_baud`). The upper bound on what a header saves is the CPU
spent on every candidate in a window beyond the first of its preamble group. A header still needs one
acquisition per preamble pattern, and when the preamble is found it decodes the one geometry it names.

Reading rule, written 2026-10-16 before the run: if that upper bound is below 30% of all session-window
decode CPU at every SNR measured, no carrier can pass item 1's falsifier and item 1 leaves the bundle
(as item 2 did). Otherwise the carriers are priced next.

    JOBS=3 python scripts/run_v5_item1_step0.py results/v5_item1/step0.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import json  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
SNRS = tuple(float(x) for x in os.environ.get("SNRS", "-9,-13,-15").split(","))
SEEDS = tuple(int(x) for x in os.environ.get("SEEDS", "1,2").split(","))
MAX_VIRTUAL_S = float(os.environ.get("MAX_VIRTUAL_S", "4000"))


def job(args):
    snr, seed = args
    import arq.link as L
    import run_crawl_fidelity_e2e as e2e

    log = {"windows": [], "cands": []}
    state = {"win": -1}
    orig_recv, orig_rob = L.AdaptiveLink.receive, L.AdaptiveLink._receive_robust

    def recv(self, *a, **k):
        state["win"] += 1
        w = state["win"]
        t0 = time.process_time()
        out = orig_recv(self, *a, **k)
        log["windows"].append({"w": w, "link": id(self), "cpu": time.process_time() - t0})
        return out

    def rob(self, link, audio, n_frames=1):
        t0 = time.process_time()
        out = orig_rob(self, link, audio, n_frames)
        cfg = link.plan.robust_config
        results = out[0] if out else []
        ok = bool(results) and results[0] is not None and getattr(results[0], "bits", None) is not None
        log["cands"].append({"w": state["win"], "cpu": time.process_time() - t0, "rung": link.rate_idx,
                             "pre": (cfg.preamble_len, cfg.pre_baud), "len": cfg.message_len, "ok": ok})
        return out

    orig_dec = L.AdaptiveLink._decode_at

    def dec(self, rung, *a, **k):
        t0 = time.process_time()
        out = orig_dec(self, rung, *a, **k)
        log.setdefault("coherent", []).append({"w": state["win"], "cpu": time.process_time() - t0,
                                               "rung": int(rung)})
        return out

    L.AdaptiveLink.receive = recv
    L.AdaptiveLink._receive_robust = rob
    L.AdaptiveLink._decode_at = dec
    row = e2e.one(("real", seed, snr, MAX_VIRTUAL_S, "full", "det"))
    return {"snr": snr, "seed": seed, "session": {k: row[k] for k in
            ("bit_exact", "both_done", "keydowns", "virtual_s", "cpu_s", "error")}, **log}


def bound(rec) -> dict:
    """Upper bound on what a frame-type header saves, from one session's timings."""
    total = sum(w["cpu"] for w in rec["windows"])
    rob = sum(c["cpu"] for c in rec["cands"])
    by_win: dict[int, list] = {}
    for c in rec["cands"]:
        by_win.setdefault(c["w"], []).append(c)
    saved = saved_decoded = 0.0
    n_dec = 0
    for cands in by_win.values():
        decoded = any(c["ok"] for c in cands)
        n_dec += decoded
        groups: dict = {}
        for c in cands:
            groups.setdefault(tuple(c["pre"]), []).append(c)
        for g in groups.values():
            if decoded:
                hit = [c for c in g if c["ok"]]
                # With a header the window costs the decode that hit; the group's misses are saved.
                extra = sum(c["cpu"] for c in g) - (hit[0]["cpu"] if hit else min(c["cpu"] for c in g))
                saved_decoded += extra
            else:
                # Nothing there: one acquisition per preamble group is still needed.
                extra = sum(c["cpu"] for c in g) - min(c["cpu"] for c in g)
            saved += extra
    coh = sum(c["cpu"] for c in rec.get("coherent", []))
    return {"total_cpu_s": round(total, 2), "robust_cpu_s": round(rob, 2),
            "coherent_share": round(coh / total, 3) if total else 0.0,
            "robust_share": round(rob / total, 3) if total else 0.0,
            "bound_share": round(saved / total, 3) if total else 0.0,
            "bound_share_decoded_windows": round(saved_decoded / total, 3) if total else 0.0,
            "windows": len(rec["windows"]), "robust_windows": len(by_win), "decoded_windows": n_dec,
            "cands_per_robust_window": round(len(rec["cands"]) / max(1, len(by_win)), 2)}


def main() -> int:
    if sys.argv[1] == "--report":
        rows = json.loads(Path(sys.argv[2]).read_text())
    else:
        jobs = [(s, sd) for s in SNRS for sd in SEEDS]
        with get_context("spawn").Pool(int(os.environ.get("JOBS", "3")), maxtasksperchild=1) as pool:
            rows = pool.map(job, jobs, chunksize=1)
        out = Path(sys.argv[1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rows))
    print(f"{'snr':>5} {'seed':>4}  {'session':<34} {'total s':>8} {'robust':>7} {'bound':>7} "
          f"{'bound|dec':>9} {'win':>5} {'rwin':>5} {'dec':>4} {'c/rwin':>6}")
    for r in rows:
        b = bound(r)
        s = r["session"]
        sess = f"exact={s['bit_exact']} done={s['both_done']} kd={s['keydowns']} v={s['virtual_s']}"
        print(f"{r['snr']:>5.0f} {r['seed']:>4}  {sess:<34} {b['total_cpu_s']:>8.1f} {b['robust_share']:>7.1%} "
              f"{b['bound_share']:>7.1%} {b['bound_share_decoded_windows']:>9.1%} {b['windows']:>5} "
              f"{b['robust_windows']:>5} {b['decoded_windows']:>4} {b['cands_per_robust_window']:>6}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
