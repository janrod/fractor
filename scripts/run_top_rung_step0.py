#!/usr/bin/env python3
"""T-qam Step 0 (owner go 2026-10-14): a 4x-codeword 64-QAM top rung through the station chain.

PRD `docs/reference/prd_top_rung_2026-10-14.md` §4, falsifier written there before this ran.
Evidence class `passband-sim`.

Arms are rung 0's shipped frame and receiver (lean pilots 12 per 96, opt3, no long-delay DD fit:
`qam_top_2026-10-10.md` measured it 0.53-0.89 FER on dense constellations) with only the
constellation and code changed to 64-QAM at the 4x QC lift (n = 7776, `"<rate>@z324"`), injected
in-process exactly as the rung would land (`candidate`, `inject`; never on the wire):

    r0       rung 0 itself, the control (16-QAM r3/4, k = 1458)
    q64_r23  64-QAM r2/3 @ z324, k = 5184, 6750.0 bps info
    q64_r34  64-QAM r3/4 @ z324, k = 5832, 7593.8 bps
    q64_r56  64-QAM r5/6 @ z324, k = 6480, 8437.5 bps

Every block is built by the chain-surface generator's own `chain_audio` (RungLink.transmit_burst,
Watterson on the analytic passband, +8 Hz dial, the frame at a random offset in a 3x window,
noise referenced to tx_power) on the campaign's seeds, and decoded twice on the same audio:
``t2`` -- the station's receiver (`RungLink(..., frac_spaced=True)`, the falsifier's arm) -- and
``sym`` -- the bare `RungLink(idx)`, the receiver every row in `arq/fer_surface_chain.py` was
measured with (a diagnostic: is pricing on that module's convention fair to the candidate?).
Because the seeds are the generator's, rung 0's ``sym`` blocks 0..127 must reproduce the stored
chain records (`results/surface_through_chain_opt3.jsonl`) block for block: the known-good check
alongside 8/8 at +30 dB AWGN on every arm and both receivers, run first.

Delivered rate = k / (one frame's own measured airtime: a 2-frame burst's audio less a 1-frame
burst's) x (1 - FER); the 16-frame-burst airtime is recorded beside it.

    JOBS=8 BLOCKS=128 python scripts/run_top_rung_step0.py results/top_rung_2026-10-14/step0.jsonl
    python scripts/run_top_rung_step0.py --report results/top_rung_2026-10-14/step0.jsonl
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import json  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from dataclasses import replace  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

#: arm -> 64-QAM code rate at the 4x lift (None = rung 0 itself)
ARMS: dict[str, str | None] = {"r0": None, "q64_r23": "2/3@z324", "q64_r34": "3/4@z324",
                               "q64_r56": "5/6@z324"}
CHANNELS = ("good", "moderate")
SNRS = (16.0, 18.0, 20.0, 22.0, 24.0, 26.0, 28.0, 30.0)
BLOCKS = int(os.environ.get("BLOCKS", "128"))
KNOWN_GOOD_SNR, KNOWN_GOOD_BLOCKS = 30.0, 8
STORED = _REPO / "results" / "surface_through_chain_opt3.jsonl"
#: Step 0 falsifier (PRD §4): crossing on `good` at or below this, and ...
MAX_GOOD_CROSSING_DB = 26.0
#: ... delivered >= this x rung 0's somewhere at or below MAX_GAIN_SNR_DB on `good`.
MIN_GAIN, MAX_GAIN_SNR_DB = 1.15, 28.0


def candidate(code_rate: str):
    """The OperatingPoint a 64-QAM 4x top rung would land as: rung 0's frame and receiver with
    64-QAM and ``code_rate``, Doppler-gated like rung 0, chain-priced (``fer_key=None``)."""
    from arq import rate_control as rc
    from modem.turbo_qam import build_qam_link

    base = rc.DEFAULT_LADDER[0]
    cfg = replace(base.turbo_config, constellation="64qam", code_rate=code_rate, n_kept=None)
    link = build_qam_link(cfg)
    k = int(link.code.k)
    info = round(k / link.frame_symbols() * 2000.0, 1)
    tag = code_rate.split("@")[0].replace("/", "")
    return replace(base, name=f"turbo-good-64qam-r{tag}-lift4x-{info:.0f}bps", info_bps=info,
                   snr_floor_db=24.0, turbo_config=cfg, fer_key=None,
                   block_bits=k, note="T-qam candidate, in-process injection; never on the wire")


def inject(point) -> int:
    """Append ``point`` to the ladder every loaded module sees; return its index."""
    import arq.rate_control as rc

    lad = tuple(rc.DEFAULT_LADDER) + (point,)
    for mod in list(sys.modules.values()):
        if mod is not rc and getattr(mod, "DEFAULT_LADDER", None) is rc.DEFAULT_LADDER:
            mod.DEFAULT_LADDER = lad
    rc.DEFAULT_LADDER = lad
    return len(lad) - 1


def links_for(arm: str):
    """(t2 link, bare link) for ``arm``, injecting the candidate first."""
    import arq.phy  # noqa: F401  (bind every importer of DEFAULT_LADDER before the patch)
    import run_surface_through_chain  # noqa: F401
    from arq.phy import RungLink

    idx = 0 if ARMS[arm] is None else inject(candidate(ARMS[arm]))
    return RungLink(idx, frac_spaced=True), RungLink(idx)


def airtimes(link) -> dict:
    fs = float(link.fs)
    r = np.random.default_rng(1)
    n1 = link.transmit_burst([r.integers(0, 2, link.k)]).size
    n2 = link.transmit_burst([r.integers(0, 2, link.k) for _ in range(2)]).size
    n16 = link.transmit_burst([r.integers(0, 2, link.k) for _ in range(16)]).size
    return {"frame_air_s": round((n2 - n1) / fs, 5), "burst16_air_s": round(n16 / fs / 16, 5)}


def cell(task: tuple) -> dict:
    arm, channel, snr, blocks = task
    import run_surface_through_chain as rst

    t2, sym = links_for(arm)
    ok_t2, ok_sym = [], []
    t0 = time.process_time()
    for b in range(blocks):
        bits, noisy, _off = rst.chain_audio(t2, channel, snr, b)
        ok_t2.append(int(rst._decode_ok(t2, noisy, bits)))
        ok_sym.append(int(rst._decode_ok(sym, noisy, bits)))
    k = int(t2.k)
    air = airtimes(t2)
    fer = 1.0 - sum(ok_t2) / blocks
    return {"arm": arm, "channel": channel, "snr": snr, "n": blocks, "k": k, "rate_idx": t2.rate_idx,
            "name": t2.plan.name, "ok_t2": ok_t2, "ok_sym": ok_sym,
            "fer_t2": round(fer, 4), "fer_sym": round(1.0 - sum(ok_sym) / blocks, 4), **air,
            "rate_bps": round(k / air["frame_air_s"], 1),
            "delivered_bps": round(k / air["frame_air_s"] * (1.0 - fer), 1),
            "cpu_s": round(time.process_time() - t0, 1)}


def known_good(jobs: int) -> bool:
    """Every arm 8/8 at +30 dB AWGN on both receivers; rung 0's sym blocks match the store."""
    tasks = [(a, "awgn", KNOWN_GOOD_SNR, KNOWN_GOOD_BLOCKS) for a in ARMS]
    with Pool(jobs, maxtasksperchild=1) as pool:
        res = pool.map(cell, tasks, chunksize=1)
    ok = True
    for r in res:
        good = sum(r["ok_t2"]) == sum(r["ok_sym"]) == KNOWN_GOOD_BLOCKS
        ok &= good
        print(f"known-good {r['arm']:8s} {r['name']:38s} t2 {sum(r['ok_t2'])}/{r['n']} "
              f"sym {sum(r['ok_sym'])}/{r['n']}  {'PASS' if good else 'FAIL'}", flush=True)
    return ok


def stored_ok(channel: str, snr: float) -> list[int] | None:
    if not STORED.exists():
        return None
    for line in STORED.read_text().splitlines():
        r = json.loads(line) if line.strip() else None
        if r and r["arm"] == "C" and r["rung"] == 0 and r["channel"] == channel \
                and float(r["snr"]) == snr:
            return r["ok"]
    return None


def report(path: Path) -> None:
    from arq.rate_control import fer_crossing_db

    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    by = {(r["arm"], r["channel"], r["snr"]): r for r in rows}
    print("FER (t2 / sym) and delivered bps (t2), per arm; ratio = delivered / rung 0's")
    verdict = {}
    for ch in CHANNELS:
        print(f"\n`{ch}`  " + "".join(f"{s:>+16.0f}" for s in SNRS) + "   crossing t2 / sym")
        for arm in ARMS:
            cells = [by.get((arm, ch, s)) for s in SNRS]
            if not all(cells):
                continue
            ft2 = [c["fer_t2"] for c in cells]
            fsy = [c["fer_sym"] for c in cells]
            xt2, ct2 = fer_crossing_db(SNRS, ft2)
            xsy, csy = fer_crossing_db(SNRS, fsy)
            fmt = lambda x, c: "never" if x is None else f"{c}{x:+.2f}"  # noqa: E731
            print(f"  {arm:8s}" + "".join(f"{a:>8.3f}/{b:<7.3f}" for a, b in zip(ft2, fsy))
                  + f"   {fmt(xt2, ct2)} / {fmt(xsy, csy)}")
            ratios = [c["delivered_bps"] / by[("r0", ch, c["snr"])]["delivered_bps"]
                      if by[("r0", ch, c["snr"])]["delivered_bps"] else float("inf") for c in cells]
            print(f"  {'':8s}" + "".join(f"{c['delivered_bps']:>8.0f} {r:>5.2f}x " for c, r in
                                         zip(cells, ratios)))
            if ch == "good" and arm != "r0":
                gain = max((r for s, r in zip(SNRS, ratios) if s <= MAX_GAIN_SNR_DB), default=0.0)
                passes = xt2 is not None and xt2 <= MAX_GOOD_CROSSING_DB and gain >= MIN_GAIN
                verdict[arm] = (xt2, gain, passes)
    print("\nStep 0 falsifier (PRD §4): crossing on `good` <= +26 dB AND >= 1.15x rung 0 at <= +28 dB")
    for arm, (x, g, p) in verdict.items():
        print(f"  {arm:8s} crossing {'never' if x is None else f'{x:+.2f}'}  best ratio {g:.2f}x"
              f"  -> {'proceeds' if p else 'falsified'}")
    # the known-good pairing: rung 0's sym blocks against the stored chain records
    same = diff = 0
    for (arm, ch, s), r in by.items():
        st = stored_ok(ch, s) if arm == "r0" else None
        if st is not None:
            m = sum(int(a == b) for a, b in zip(r["ok_sym"], st[:r["n"]]))
            same += m
            diff += r["n"] - m
    print(f"\nrung 0 sym vs stored chain records (blocks 0..{BLOCKS - 1}): {same} same, {diff} differ")


def main() -> int:
    if sys.argv[1] == "--report":
        report(Path(sys.argv[2]))
        return 0
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    jobs = int(os.environ.get("JOBS", "8"))
    if not known_good(jobs):
        print("known-good check FAILED: the harness is not trusted; nothing swept")
        return 1
    done = set()
    if out.exists():
        done = {(r["arm"], r["channel"], r["snr"]) for r in
                map(json.loads, filter(str.strip, out.read_text().splitlines()))}
    tasks = [(a, c, s, BLOCKS) for c in CHANNELS for a in ARMS for s in SNRS
             if (a, c, s) not in done]
    tasks.sort(key=lambda t: (t[0] == "r0", t[2]))          # slow (low-SNR 64-QAM) cells first
    t0 = time.time()
    with Pool(jobs, maxtasksperchild=1) as pool, open(out, "a") as fh:
        for i, r in enumerate(pool.imap_unordered(cell, tasks), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"[{i}/{len(tasks)} {time.time() - t0:6.0f}s] {r['arm']:8s} {r['channel']:8s} "
                  f"{r['snr']:+5.0f} dB  t2 {r['fer_t2']:.3f} sym {r['fer_sym']:.3f}  "
                  f"{r['delivered_bps']:7.0f} bps  cpu {r['cpu_s']:.0f}s", flush=True)
    report(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
