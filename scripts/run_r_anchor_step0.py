#!/usr/bin/env python3
"""BACKLOG R-anchor, Step 0: what the anchor pass costs a robust session, and what capping it would buy.

Measured 2026-10-16 (`wire_v5_step0s_2026-10-16.md`): in a robust session at -15 dB the rung-3 anchor
pass took 81 of 94 s of window-decode CPU. The mechanism: every pass is sized to its OWN rung's geometry
over the window (`AdaptiveLink.slots_for_span`; the streaming receiver since 2026-09-15), so over a 40 s
robust window the anchor pass decodes 27 rung-3 slots (3.8 s of CPU on an M2 Max, against 0.46 s for
one). The anchor is in every plan so a robust-engaged station still hears the peer's DISCONNECT and a
peer that went back to coherent, and both are single control frames.

This Step 0 changes no shipped code. The ``capped`` arm wraps `slots_for_span` in the harness: when the
newest commanded rung (`rx_rung`) is robust, the anchor's pass is sized at ``CAP`` slots (default 2, one
control burst); every other pass and every coherent window is untouched.

Legs:
* ``e2e``: real two-station sessions through the station's `StreamingReceiver` over real audio
  (`run_crawl_fidelity_e2e.one`, arm ``real``), the deployable's ladder, at -15 and -13 dB, seeds 1-2;
  the window-decode CPU and the session outcome, paired (`passband-sim`).
* ``protosim``: the standing matrix, the deep fades and robust 3 kB at -12 / -8 dB, 16 seeds, whose CPU
  model charges every decoded slot (`sim`).

Two forms, each with its falsifier written before its run (``CAP_MODE``):
* ``robust`` (the first): cap the anchor in windows whose newest commanded rung is robust. It cut
  window-decode CPU by only 6-19% (outcomes unchanged), short of the >= 50% asked: parked. A per-window
  breakdown at -15 dB found 62% of the anchor's CPU in establishment (control and idle windows while the
  commanded rung is still coherent) and 35% in robust-engaged control windows.
* ``control`` (the second, 2026-10-16): cap the anchor in every control and idle window, whatever the
  commanded rung. Those windows carry single-frame control bursts; data windows are untouched. Its
  e2e leg adds coherent sessions at +10 / +20 dB, whose outcomes must also be unchanged.

Falsifier, written 2026-10-16 before the run. A cap goes to the owner only if:
* on ``e2e`` it cuts window-decode CPU by >= 50% in every robust session, and every session's outcome
  (bit-exact, both done, key-downs) is unchanged;
* on ``protosim`` no scenario's median goodput falls below 0.98x, none completes fewer sessions, and
  there are zero invariant failures.
Otherwise it is parked with its numbers.

    LEG=e2e JOBS=4 python scripts/run_r_anchor_step0.py results/r_anchor/e2e.json
    LEG=protosim JOBS=6 python scripts/run_r_anchor_step0.py results/r_anchor/protosim.json

``CAP_MODE=flag`` (2026-10-21, the owner's C1) runs the built ``AdaptiveLink.anchor_slot_cap`` instead:

    CAP_MODE=flag LEG=protosim JOBS=8 python scripts/run_r_anchor_step0.py results/r_anchor/protosim_flag.json

The third form (``CAP_MODE=gate``, 2026-10-17, `prd_r_anchor_2026-10-17.md`): the incumbents decode
after sync (Mercury, FreeDV, ARDOP), so instead of a slot count the anchor pass in control and idle
windows is gated on the CFAR acquisition of the shared coherent preamble (``GATE_K``, default 30, the
recommended k). A gated pass reads as a pass that heard nothing, so the plan's later passes still run.
Its own leg, ``LEG=detect``, counts the real rung-8 frames the gate would lose on fading:

    CAP_MODE=gate LEG=e2e JOBS=3 python scripts/run_r_anchor_step0.py results/r_anchor/e2e_gate.json
    LEG=detect JOBS=2 python scripts/run_r_anchor_step0.py results/r_anchor/detect.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import json  # noqa: E402
import statistics as st  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
ARMS = ("shipped", "capped")
CAP = int(os.environ.get("CAP", "2"))


CAP_MODE = os.environ.get("CAP_MODE", "control")
GATE_K = float(os.environ.get("GATE_K", "30"))
#: fresh seeds for the detect leg: `chain_audio`'s block index starts here
BLOCK_OFFSET = int(os.environ.get("BLOCK_OFFSET", "70000"))
DETECT_SNRS = (-2.0, 0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0)


def install(arm: str) -> None:
    import arq.link as L
    if arm != "capped":
        # The uncapped reference: the cap has been the link's default since 2026-10-21 (owner C1).
        L.AdaptiveLink.anchor_slot_cap = None
        return
    from arq.rate_control import DEFAULT_LADDER
    if CAP_MODE == "gate":
        orig_recv, orig_dec = L.AdaptiveLink.receive, L.AdaptiveLink._decode_at

        def receive(self, audio, n_frames, idle=False, expect_control=False, **kw):
            self._ra_gate = bool(idle or expect_control)
            try:
                return orig_recv(self, audio, n_frames, idle=idle, expect_control=expect_control, **kw)
            finally:
                self._ra_gate = False

        def _decode_at(self, rung, audio, n_frames, gate_k=None, feed_chase=True):
            if gate_k is None and rung == self.anchor and getattr(self, "_ra_gate", False):
                heard, snr, used, info = orig_dec(self, rung, audio, n_frames, gate_k=GATE_K,
                                                  feed_chase=feed_chase)
                if info is not None and getattr(info, "gated", False):
                    return heard, snr, used, None        # a pass that heard nothing; the plan goes on
                return heard, snr, used, info
            return orig_dec(self, rung, audio, n_frames, gate_k=gate_k, feed_chase=feed_chase)
        L.AdaptiveLink.receive = receive
        L.AdaptiveLink._decode_at = _decode_at
        return
    if CAP_MODE == "flag":
        # The built deployable path (owner GO 2026-10-21, C1): the station's --anchor-slot-cap, not this harness's
        # own patch; the C1 protosim leg runs it before default-on.
        L.AdaptiveLink.anchor_slot_cap = CAP
        return
    if CAP_MODE == "control":
        orig_recv = L.AdaptiveLink.receive

        def receive(self, audio, n_frames, idle=False, expect_control=False, fs=None, slots_at=None):
            if slots_at is not None and (idle or expect_control):
                inner = slots_at

                def slots_at(rung, inner=inner, anchor=self.anchor):
                    n = inner(rung)
                    return min(n, CAP) if rung == anchor else n
            return orig_recv(self, audio, n_frames, idle=idle, expect_control=expect_control, fs=fs,
                             slots_at=slots_at)
        L.AdaptiveLink.receive = receive
        return
    orig = L.AdaptiveLink.slots_for_span

    def capped(self, span_s):
        inner = orig(self, span_s)
        robust_window = DEFAULT_LADDER[self.rx_rung].mode == "robust"

        def at(rung):
            n = inner(rung)
            return min(n, CAP) if (robust_window and rung == self.anchor) else n
        return at
    L.AdaptiveLink.slots_for_span = capped


def e2e_job(job):
    arm, snr, seed = job
    install(arm)
    import arq.link as L
    import run_crawl_fidelity_e2e as e2e
    cpu = {"t": 0.0}
    orig = L.AdaptiveLink.receive

    def recv(self, *a, **k):
        t0 = time.process_time()
        try:
            return orig(self, *a, **k)
        finally:
            cpu["t"] += time.process_time() - t0
    L.AdaptiveLink.receive = recv
    row = e2e.one(("real", seed, snr, 3000.0, "full", "det"))
    return {"arm": arm, "snr": snr, "seed": seed, "window_cpu_s": round(cpu["t"], 2),
            **{k: row[k] for k in ("bit_exact", "both_done", "keydowns", "virtual_s", "error")}}


def detect_job(job):
    """One rung-3 cell through the station chain: the frames the ungated T/2 receiver decodes, and
    which of them the CFAR gate at GATE_K would have skipped (`OTALink.would_gate`, the gate's full
    decision). The gate never changes a decode it lets through, so gated = ungated and not skipped."""
    channel, snr, blocks = job
    import numpy as np
    import run_surface_through_chain as rst
    from arq.phy import RungLink
    link = RungLink(3, frac_spaced=True)
    ok, skipped, lost = 0, 0, 0
    for b in range(BLOCK_OFFSET, BLOCK_OFFSET + blocks):
        bits, noisy, _off = rst.chain_audio(link, channel, snr, b)
        good = rst._decode_ok(link, noisy, bits)
        gate = bool(link.ota.would_gate(np.asarray(noisy), GATE_K))
        ok += good; skipped += gate; lost += good and gate
    return {"channel": channel, "snr": snr, "n": blocks, "ok_ungated": ok, "gated": skipped,
            "lost_by_gate": lost}


def scenarios():
    from arq import protosim as ps
    out = list(ps.default_scenarios()) + list(ps.deep_fade_scenarios())
    for snr in (-12.0, -8.0):
        out.append(ps.Scenario.static(f"static{snr:+.0f}-robust-3k", snr, robust_control=True,
                                      payload_bytes=3000, max_virtual_s=7200.0, progress_window_s=1800.0))
    return out


def proto_job(job):
    name, seed, arm = job
    install(arm)
    import arq.protosim as ps
    r = ps.run_one(next(s for s in scenarios() if s.name == name), int(seed))
    return {"scenario": name, "seed": seed, "arm": arm, "goodput_bps": r.get("goodput_bps"),
            "complete": r.get("delivery_complete"), "bit_exact": r.get("bit_exact"),
            "invariants_ok": all(v["ok"] for v in r["invariants"].values())}


def main() -> int:
    leg = os.environ.get("LEG", "e2e")
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    jobs_n = int(os.environ.get("JOBS", "4"))
    if leg == "detect":
        from arq.rate_control import DEFAULT_LADDER
        jobs = [(ch, s, 256) for ch in ("good", "moderate") for s in DETECT_SNRS]
        with get_context("spawn").Pool(jobs_n, maxtasksperchild=1) as pool:
            rows = pool.map(detect_job, jobs, chunksize=1)
        out.write_text(json.dumps(rows, indent=1))
        floor = DEFAULT_LADDER[3].snr_floor_db
        worst = 0.0
        for r in rows:
            frac = r["lost_by_gate"] / r["ok_ungated"] if r["ok_ungated"] else 0.0
            if r["snr"] >= floor:
                worst = max(worst, frac)
            print(f"rung 3 {r['channel']:<8} {r['snr']:+5.1f} dB: ungated decodes {r['ok_ungated']}/{r['n']}, "
                  f"gate skips {r['gated']}, real frames lost {r['lost_by_gate']} ({frac:.1%})")
        tot = sum(r["lost_by_gate"] for r in rows) / max(1, sum(r["ok_ungated"] for r in rows))
        print(f"worst cell at or above the floor ({floor:+.1f} dB): {worst:.1%} (bar 1%); overall {tot:.1%} "
              f"(bar 2%) -> detect leg {'holds' if worst <= 0.01 and tot <= 0.02 else 'FAILS'}")
        return 0
    if leg == "e2e":
        snrs = tuple(float(x) for x in os.environ["SNRS"].split(",")) if os.environ.get("SNRS") else (
            (-15.0, -13.0, 10.0, 20.0) if CAP_MODE in ("control", "gate") else (-15.0, -13.0))
        seeds = tuple(int(x) for x in os.environ.get("SEEDS", "1,2").split(","))
        jobs = [(a, s, sd) for s in snrs for sd in seeds for a in ARMS]
        with get_context("spawn").Pool(jobs_n, maxtasksperchild=1) as pool:
            rows = pool.map(e2e_job, jobs, chunksize=1)
        out.write_text(json.dumps(rows, indent=1))
        for snr in snrs:
            for sd in seeds:
                d = {r["arm"]: r for r in rows if r["snr"] == snr and r["seed"] == sd}
                s, c = d["shipped"], d["capped"]
                same = all(s[k] == c[k] for k in ("bit_exact", "both_done", "keydowns"))
                print(f"{snr:+.0f} dB seed {sd}: window CPU {s['window_cpu_s']:.1f} -> {c['window_cpu_s']:.1f} s "
                      f"({1 - c['window_cpu_s'] / s['window_cpu_s']:.0%} less); outcome same={same} "
                      f"(shipped {s['bit_exact']}/{s['both_done']}/{s['keydowns']} kd/{s['virtual_s']} s, "
                      f"capped {c['bit_exact']}/{c['both_done']}/{c['keydowns']} kd/{c['virtual_s']} s)")
        return 0
    names = [s.name for s in scenarios()]
    jobs = [(n, sd, a) for n in names for sd in range(1, 17) for a in ARMS]
    with get_context("spawn").Pool(jobs_n, maxtasksperchild=1) as pool:
        rows = pool.map(proto_job, jobs, chunksize=1)
    out.write_text(json.dumps(rows, indent=1))
    worst, fewer = [], []
    for n in names:
        d = {a: [r for r in rows if r["scenario"] == n and r["arm"] == a] for a in ARMS}
        m = {a: st.median([r["goodput_bps"] or 0.0 for r in d[a]]) for a in ARMS}
        c = {a: sum(bool(r["complete"]) for r in d[a]) for a in ARMS}
        rat = m["capped"] / m["shipped"] if m["shipped"] else 1.0
        print(f"{n:<28}{m['shipped']:>10.1f}{m['capped']:>10.1f}{rat:>8.3f}{c['shipped']:>5}/{c['capped']}")
        worst += [n] if rat < 0.98 else []
        fewer += [n] if c["capped"] < c["shipped"] else []
    bad = sum(not r["invariants_ok"] or (r["bit_exact"] is False and r["complete"]) for r in rows)
    print(f"below 0.98x: {worst or '-'}; fewer completions: {fewer or '-'}; failures: {bad}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
