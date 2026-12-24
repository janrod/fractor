#!/usr/bin/env python3
"""C-turn: price the acknowledgement at what the session flies (protosim, 2026-10-11).

`CostModel.cycle_s` charges each turn's acknowledgement as one block of the DATA rung plus its
preamble ("the conservative price of a coded acknowledgement"). In the session the acknowledgement
rides the anchor: a 1.99 s rung-3 key-down whatever rung carried the data. So the price under-charges
short-frame rungs (rung 0 0.85 s, rung 1 0.94, rung v4-7 1.30) and over-charges long-frame ones (rung 11
2.76). Two pricing changes that lean harder on the turn model (C-burst, the payload oracle) both
selected worse in whole sessions, consistent with this bias
(`prd_payload_aware_selection_2026-10-11.md` §5).

Arms (in-process, `CostModel.cycle_s` patched; nothing on disk changes), faithful channel
(`fer_source = "chain"`), burst 16, 8 paired seeds:
  today        the shipped selector;
  ack          the ACK priced at the anchor's one-frame key-down (`RungLink(8).keydown_airtime_s(1)`);
  oracle+ack   the payload oracle of `run_payload_oracle_protosim.py` on the corrected price.

Falsifiers, written 2026-10-11 before the run: `ack` must be >= 10% better than `today` in at least
one scenario and never >= 10% worse (else the price stays); `oracle+ack` must meet the payload PRD's
own falsifier against `ack` (>= 10% faster on 600 B / 3 kB in at least two scenarios, none >= 10%
worse).

    JOBS=11 python scripts/run_ack_price_protosim.py out.json
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json, statistics as st, sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO)); sys.path.insert(0, str(_REPO / "scripts"))
ARMS = ("today", "ack", "oracle+ack")


def _patch_ack() -> None:
    from arq import airtime
    from arq.phy import RungLink
    ack_s = float(RungLink(3).keydown_airtime_s(1))

    def cycle_s(self, info_bps, n_frames, k=None):
        return self.burst_bps_s(info_bps, n_frames, k) + ack_s + 2 * self.turnaround_s
    airtime.CostModel.cycle_s = cycle_s


def scenarios():
    from arq import protosim as ps
    import run_cdisp_protosim as cd
    out = [replace(s, fer_source="chain", max_burst=16) for s in cd.scenarios()]
    for ch, dop, snrs in (("good", 0.1, (2.0, 6.0, 10.0, 14.0, 20.0, 26.0)),
                          ("moderate", 0.5, (2.0, 6.0, 10.0, 14.0))):
        for n in snrs:
            for pb in (600, 3000, 20000):
                out.append(replace(ps.Scenario.static(f"{ch}{n:+.0f}-{pb}B", n, payload_bytes=pb),
                                   surface_channel=ch, doppler=dop, fer_source="chain", max_burst=16))
    return out


def one(args):
    name, seed, arm = args
    import arq.protosim as ps
    import arq.link, arq.phy  # noqa: F401
    if arm != "today":
        _patch_ack()
    if arm.startswith("oracle"):
        import run_payload_oracle_protosim as P
        real = ps._wcs.build_stations

        def build(*a_, **kw):
            a, b = real(*a_, **kw)
            P._install_oracle(a, b)
            return a, b
        ps._wcs.build_stations = build
    sc = next(s for s in scenarios() if s.name == name)
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm,
            **{k: rec.get(k) for k in ("goodput_bps", "t_delivered_s", "delivery_complete",
                                       "bit_exact", "rungs_used")}}


def main():
    jobs = [(s.name, sd, arm) for s in scenarios() for sd in range(1, 9) for arm in ARMS]
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(sys.argv[1]).write_text(json.dumps(rows, indent=1))
    by = {}
    for r in rows:
        by.setdefault(r["scenario"], {}).setdefault(r["arm"], []).append(r)
    worse, better, o_worse, o_better = [], [], [], []
    print(f"{'scenario':<30}{'today':>9}{'ack':>9}{'oracle+ack':>11}   ack/today  oracle/ack")
    for name, d in by.items():
        m = {x: st.median([r["goodput_bps"] or 0.0 for r in d[x]]) for x in ARMS}
        r1 = m["ack"] / m["today"] if m["today"] else float("nan")
        r2 = m["oracle+ack"] / m["ack"] if m["ack"] else float("nan")
        print(f"{name:<30}{m['today']:>9.0f}{m['ack']:>9.0f}{m['oracle+ack']:>11.0f}   {r1:>8.2f}  {r2:>9.2f}")
        if r1 == r1:
            (worse if r1 < 0.9 else better if r1 > 1.1 else []).append(name)
        if r2 == r2:
            (o_worse if r2 < 0.9 else o_better if r2 > 1.1 else []).append(name)
    print("\nack >=10% worse:", worse or "none"); print("ack >=10% better:", better or "none")
    print("oracle+ack >=10% worse:", o_worse or "none"); print("oracle+ack >=10% better:", o_better or "none")


if __name__ == "__main__":
    main()
