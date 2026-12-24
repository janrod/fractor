#!/usr/bin/env python3
"""Payload-aware selection, option C (Mercury's rule, no wire change): when the sender's remaining
data fits in one burst on the more robust of the two rungs the receiver is listening on, fly that
rung. (`prd_payload_aware_selection_2026-10-11.md` §3 option C; Mercury "never upgrades when the
backlog fits one frame", `arq_fsm.c`.) `sim`, protosim.

The receiver decodes at its last two commanded rungs (`AdaptiveLink.rx_rungs`), so a sender that
picks the more robust of them needs no new field: the receiver is already listening there. The rule
wraps `AdaptiveLink.tx_rung` in-process on both stations, so `tx_k`, the burst cap and the keyed
rung all follow it from one decision; it never overrides the S2 fade fallback and applies only
between coherent rungs.

Arms: `today` (shipped) and `optc`. Scenarios: `protosim_scenarios.scenarios()` (the standing
matrix + static `good` / `moderate`, known Doppler, 3 kB and 20 kB) plus the same static cells at
600 B; faithful channel, burst 16, 8 paired seeds.

Falsifier, written 2026-10-12 before the run: option C is a candidate only if it is >= 5% faster
(median goodput) on short transfers (600 B or 3 kB) in at least two scenarios and no scenario
(20 kB included) is >= 5% slower; even then a station default is an owner gate.

    JOBS=11 python scripts/run_option_c_protosim.py out.json
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json
import statistics as st
import sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
ARMS = ("today", "optc")


def scenarios():
    import protosim_scenarios as S
    from arq import protosim as ps
    out = list(S.scenarios())
    for ch, dop, snrs in (("good", 0.1, (4.0, 8.0, 14.0, 22.0)), ("moderate", 0.5, (2.0, 6.0, 10.0, 14.0))):
        for n in snrs:
            out.append(replace(ps.Scenario.static(f"{ch}{n:+.0f}-600B", n, payload_bytes=600),
                               surface_channel=ch, doppler=dop, fer_source="chain", max_burst=16))
    return out


def _install_option_c():
    from arq.frame import Frame
    from arq.link import AdaptiveLink
    from arq.rate_control import DEFAULT_LADDER
    orig = AdaptiveLink.tx_rung.fget

    def tx_rung(self):
        r = orig(self)
        sess = getattr(self, "_optc_sess", None)
        if sess is None or self.fade_fallback_rung is not None:
            return r
        pair = []
        for x in reversed(self._cmd_rungs):
            if x not in pair:
                pair.append(x)
            if len(pair) == 2:
                break
        coherent = [x for x in pair if DEFAULT_LADDER[x].mode == "turbo"]
        if r not in coherent or len(coherent) < 2:
            return r
        robust = min(coherent, key=lambda x: DEFAULT_LADDER[x].snr_floor_db)
        if robust == r:
            return r
        remaining = sum(len(c) for _i, c in getattr(sess, "_tx_queue", []))
        cap = Frame.max_payload_bytes(self.link(robust).k) * max(1, int(sess.cfg.max_burst_frames))
        return robust if 0 < remaining <= cap else r

    AdaptiveLink.tx_rung = property(tx_rung)


def one(args):
    name, seed, arm = args
    import arq.protosim as ps
    if arm == "optc":
        _install_option_c()
        real = ps._wcs.build_stations

        def build(*a_, **kw):
            a, b = real(*a_, **kw)
            for st_ in (a, b):
                st_.link._optc_sess = st_.sess
            return a, b
        ps._wcs.build_stations = build
    sc = next(s for s in scenarios() if s.name == name)
    r = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm,
            **{k: r.get(k) for k in ("goodput_bps", "delivery_complete", "rungs_used")}}


def main():
    jobs = [(s.name, sd, arm) for s in scenarios() for sd in range(1, 9) for arm in ARMS]
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    by = {}
    for r in rows:
        by.setdefault(r["scenario"], {}).setdefault(r["arm"], []).append(r)
    short_better, worse = [], []
    print(f"{'scenario':<22}{'today':>9}{'optc':>9}   ratio")
    for name, d in by.items():
        m = {a: st.median([r["goodput_bps"] or 0.0 for r in d[a]]) for a in ARMS}
        rat = m["optc"] / m["today"] if m["today"] else float("nan")
        print(f"{name:<22}{m['today']:>9.0f}{m['optc']:>9.0f}   {rat:.3f}")
        if rat == rat:
            if rat <= 0.95:
                worse.append(name)
            if rat >= 1.05 and ("600B" in name or "3000B" in name or "-3k" in name):
                short_better.append(name)
    ok = len(short_better) >= 2 and not worse
    print(f"\nshort transfers >= 5% faster: {short_better or '-'}\n>= 5% slower: {worse or '-'}\n"
          f"-> {'CANDIDATE (owner gate)' if ok else 'falsified'}")


if __name__ == "__main__":
    main()
