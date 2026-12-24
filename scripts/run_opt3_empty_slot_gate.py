"""Gate 11 (opt3) cost on EMPTY slots, and whether the first pass can tell a slot is empty (`passband-sim`).

`fallback_all` re-runs the full turbo decoder at every other lead when the P=0 pass fails. A
streaming receiver fails on empty slots by design (the slots past a burst's end, noise-only
windows), so each costs up to 1 + tap_lead_max decodes: a par_bench session went 24 s -> >35 min.
This instrument logs, for the P=0 pass of every slot, mean |channel_llr| (first-iteration channel
LLRs, before decoder feedback) and convergence, separating REAL frames (slot 0 of a one-frame
burst) from EMPTY slots (slots 1-3 of the same receive, nothing transmitted there).
Falsifier for an LLR-magnitude gate (written first): if any real frame that the full fallback
decodes has a P=0 statistic at or below the EMPTY-slot maximum, no threshold separates them.
usage: python scripts/run_opt3_empty_slot_gate.py OUT.jsonl [BLOCKS=48] [JOBS=6]"""
import os
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
import sys, json
from multiprocessing import Pool
import numpy as np
_R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _R); sys.path.insert(0, os.path.join(_R, "scripts"))


def task(t):
    import run_surface_through_chain as rs
    import modem.turbo_qam as tq
    from arq.phy import RungLink
    log = []
    orig = tq.QAMTurboLink._demodulate_at

    def rec(self, y, meta, noise_var, true_message, gds, ghs, lead):
        r = orig(self, y, meta, noise_var, true_message, gds, ghs, lead)
        llr = r.channel_llr
        log.append((int(lead), bool(r.converged),
                    float(np.mean(np.abs(llr))) if llr is not None else float("nan")))
        return r
    tq.QAMTurboLink._demodulate_at = rec
    link = RungLink(t["rung"])
    rows = []
    for b in range(t["blocks"]):
        bits, noisy, _off = rs.chain_audio(link, t["channel"], t["snr"], b)
        log.clear()
        rx, _info = link.receive_burst(noisy, 4)
        got0 = rx[0].bits if rx and rx[0].bits is not None else None
        ok0 = bool(got0 is not None and np.array_equal(np.asarray(got0, int)[:bits.size], bits))
        # split the log into slots: each slot starts with a lead-0 pass
        slots, cur = [], None
        for lead, conv, m in log:
            if lead == 0:
                cur = {"p0": m, "p0_conv": conv, "passes": 1, "conv_any": conv}
                slots.append(cur)
            elif cur is not None:
                cur["passes"] += 1
                cur["conv_any"] = cur["conv_any"] or conv
        for i, s in enumerate(slots):
            rows.append({"slot": i, "real": i == 0, "ok0": ok0 if i == 0 else None, **s})
    tq.QAMTurboLink._demodulate_at = orig
    return {**t, "rows": rows}


if __name__ == "__main__":
    out = sys.argv[1]; blocks = int(sys.argv[2]) if len(sys.argv) > 2 else 48
    jobs = int(sys.argv[3]) if len(sys.argv) > 3 else 6
    grid = {8: (-6, -2, 2, 6, 14), 4: (-2, 2, 6, 10, 18), 0: (6, 10, 14, 18, 26)}
    T = [dict(rung=r, channel=ch, snr=float(s), blocks=blocks)
         for r, ss in grid.items() for ch in ("moderate", "flutter") for s in ss]
    with Pool(jobs, maxtasksperchild=1) as p, open(out, "a") as fh:
        for r in p.imap_unordered(task, T):
            fh.write(json.dumps(r) + "\n"); fh.flush()
