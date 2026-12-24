"""Rung 0 (16-QAM r3/4) residual timing loss vs the adaptive alignment's tap_lead_tol (`passband-sim`).

`genie_ladder_shipped_rx_2026-10-04.md`: today's receiver still loses 1.4 dB to genie timing on
rung 0 on ccir_moderate, against <= 0.2 dB on rungs 3/v4-4. `QAMTurboConfig.tap_lead_tol` (0.02)
prefers the smaller lead whenever its captured channel energy is within 2 % of the best -- and
its own comment notes a weak first path that the causal fit cannot model "is still fatal to
16-QAM r3/4". Instrument only: the receiver is not changed; each arm rebuilds rung 0 with a
different tolerance and decodes the SAME station-chain audio (paired McNemar).

Falsifier (written before the run): if tolerances 0.005 and 0.001 move no paired decodes at
+10..+16 dB on moderate, the residual is not in lead selection.
usage: python scripts/run_rung0_tap_lead_tol.py OUT.jsonl [BLOCKS=96] [JOBS=6]"""
import os
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
import sys, json
from dataclasses import replace
from multiprocessing import Pool
_R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _R); sys.path.insert(0, os.path.join(_R, "scripts"))

TOLS = (0.02, 0.005, 0.001)


def link_with_tol(rung: int, tol: float):
    import arq.phy as phy
    orig = phy.RungLink._build_coherent

    def build(self):
        self.plan = replace(self.plan, turbo_config=replace(self.plan.turbo_config, tap_lead_tol=tol))
        return orig(self)
    phy.RungLink._build_coherent = build
    try:
        return phy.RungLink(rung)
    finally:
        phy.RungLink._build_coherent = orig


def task(t):
    import run_surface_through_chain as rs
    links = {tol: link_with_tol(t["rung"], tol) for tol in TOLS}
    ok = {tol: [] for tol in TOLS}
    for b in range(t["blocks"]):
        bits, noisy, _off = rs.chain_audio(links[0.02], t["channel"], t["snr"], b)
        for tol, L in links.items():
            ok[tol].append(bool(rs._decode_ok(L, noisy, bits)))
    return {**t, "ok": {str(k): v for k, v in ok.items()}}


if __name__ == "__main__":
    out = sys.argv[1]
    blocks = int(sys.argv[2]) if len(sys.argv) > 2 else 96
    jobs = int(sys.argv[3]) if len(sys.argv) > 3 else 6
    T = [dict(rung=0, channel=ch, snr=s, blocks=blocks)
         for ch in ("moderate", "good") for s in (10.0, 12.0, 14.0, 16.0, 18.0)]
    with Pool(jobs, maxtasksperchild=1) as p, open(out, "a") as fh:
        for r in p.imap_unordered(task, T):
            fh.write(json.dumps(r) + "\n"); fh.flush()
            print(r["channel"], r["snr"], {k: sum(v) for k, v in r["ok"].items()}, flush=True)
