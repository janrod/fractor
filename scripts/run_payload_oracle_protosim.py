#!/usr/bin/env python3
"""Payload-aware selection, Step 1: an ORACLE upper bound in protosim (2026-10-11).

`docs/reference/prd_payload_aware_selection_2026-10-11.md` §4. The goodput selector prices
asymptotic throughput; a short transfer is decided by completion time. This arm tells BOTH stations'
selectors the sender's true remaining wire bits (read live from the two sessions, never on the wire)
and prices each coherent rung by expected completion time for them:

    turns of min(frames left, burst cap) frames, each charged the cost model's own `cycle_s`
    (preambles, turnarounds, acknowledgement); the frames left shrink by the expected survivors,
    (1 - FER)**3 per frame (the slot, the end-of-turn handoff and the acknowledgement, as
    `CostModel.turn_goodput_bps` charges them); price = remaining bits / expected time.

For a long remainder this converges to the throughput price. Both stations get the same hint, so
the shared rate rule still agrees on the rung. Robust (one-frame-per-key-down) rungs keep today's
price. It is an upper bound: a real design must carry the remaining size on the wire (PRD §3).

Arms: `ladder` / `oracle` on the shipped ladder; `ladder+q64` / `oracle+q64` with the 4x 64-QAM r2/3
rung appended as in `run_qam_rung_protosim.py` (its measured chain rows). Faithful channel
(`fer_source = "chain"`), burst cap 16, 8 paired seeds.

Falsifier (PRD §4, written before the run): the oracle must make median completion >= 10% faster
on short transfers (600 B and 3 kB) in at least two scenarios and leave none (20 kB included)
>= 10% worse; otherwise no wire change is proposed.

    JOBS=11 python scripts/run_payload_oracle_protosim.py out.json
"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json, math, statistics as st, sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO)); sys.path.insert(0, str(_REPO / "scripts"))
ARMS = ("ladder", "oracle", "ladder+q64", "oracle+q64")


def completion_bps(ctl, p, snr, channel, remaining_bits: int) -> float:
    """Expected delivered bps for ``remaining_bits`` on coherent rung ``p`` (see module doc)."""
    fer = ctl._fer(p, snr, channel)
    if fer is None:
        fer = 0.0 if snr >= p.snr_floor_db + ctl.margin_db else 1.0
    if fer >= 0.999:
        return 0.0
    k = p.block_bits or ctl.cost.k
    left = math.ceil(remaining_bits / k)
    t = 0.0
    for _ in range(200):
        send = min(max(1, math.ceil(left)), int(ctl.burst_frames))
        t += ctl.cost.cycle_s(p.info_bps, send, k)
        left -= send * (1.0 - fer) ** 3
        if left <= 0.05:
            break
    return remaining_bits / t if t > 0 else 0.0


def _install_oracle(a, b) -> None:
    def remaining() -> int:
        sent = len(a.sess._stream)
        got = len(b"".join(b.sess._rx_buf))
        return 8 * max(0, sent - got)
    for st_ in (a, b):
        ctl = st_.link._ctl
        orig = ctl.goodput_bps

        def priced(p, snr, channel, _ctl=ctl, _orig=orig):
            r = remaining()
            if r > 0 and p.mode == "turbo" and p.frame_airtime_s is None:
                return completion_bps(_ctl, p, snr, channel, r)
            return _orig(p, snr, channel)
        ctl.goodput_bps = priced


def scenarios():
    from arq import protosim as ps
    out = []
    for ch, snrs in (("moderate", (2.0, 6.0, 10.0, 14.0)), ("good", (4.0, 8.0, 20.0, 24.0, 28.0))):
        for n in snrs:
            for pb in (600, 3000, 20000):
                out.append(replace(ps.Scenario.static(f"{ch}{n:+.0f}-{pb}B", n, payload_bytes=pb),
                                   surface_channel=ch, doppler=(0.1 if ch == "good" else 0.5),   # known: curves only price with a known Doppler
                                   fer_source="chain", max_burst=16))
    return out


def one(args):
    name, seed, arm = args
    import arq.protosim as ps
    import arq.link, arq.phy  # noqa: F401
    if arm.endswith("+q64"):
        import run_qam_rung_protosim as Q
        Q._patch("q64x4")
    if arm.startswith("oracle"):
        real = ps._wcs.build_stations

        def build(*a_, **kw):
            a, b = real(*a_, **kw)
            _install_oracle(a, b)
            return a, b
        ps._wcs.build_stations = build
    sc = next(s for s in scenarios() if s.name == name)
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm,
            **{k: rec.get(k) for k in ("goodput_bps", "t_delivered_s", "elapsed_virtual_s",
                                       "delivery_complete", "bit_exact", "rungs_used")}}


def main():
    out = sys.argv[1]
    jobs = [(s.name, sd, arm) for s in scenarios() for sd in range(1, 9) for arm in ARMS
            if not (arm.endswith("+q64") and not s.name.startswith("good"))]
    with Pool(int(os.environ.get("JOBS", "11")), maxtasksperchild=1) as pool:
        rows = pool.map(one, jobs, chunksize=1)
    Path(out).write_text(json.dumps(rows, indent=1))
    by = {}
    for r in rows:
        by.setdefault(r["scenario"], {}).setdefault(r["arm"], []).append(r)
    print(f"{'scenario':<20}{'ladder':>9}{'oracle':>9}  ratio   {'+q64':>9}{'oracle':>9}  ratio  (median goodput)")
    for name, d in by.items():
        med = {x: st.median([r["goodput_bps"] or 0.0 for r in d[x]]) for x in d}
        line = f"{name:<20}{med['ladder']:>9.0f}{med['oracle']:>9.0f}  {med['oracle'] / med['ladder']:.2f}"
        if "ladder+q64" in med:
            line += (f"   {med['ladder+q64']:>9.0f}{med['oracle+q64']:>9.0f}"
                     f"  {med['oracle+q64'] / med['ladder+q64']:.2f}")
        print(line)


if __name__ == "__main__":
    main()
