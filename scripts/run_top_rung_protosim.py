#!/usr/bin/env python3
"""T-qam: the top-rung candidate priced as sessions (protosim, `sim`).

PRD `docs/reference/prd_top_rung_2026-10-14.md` §5, landing falsifier written there 2026-10-14
before this ran. The rung lands only if, with it on today's ladder:
* median goodput is >= 1.2x in at least two `good` 20 kB cells at +20...+30 dB@4k;
* no scenario falls below 0.95x median goodput;
* there are zero invariant violations.

Arms (16 paired seeds): ``without`` -- today's ladder and `arq.phy.session_rungs()`, untouched --
and ``with`` -- the candidate (`run_top_rung_step0.candidate`) appended at `rate_idx` 27 with its
own station-chain rows (`run_top_rung_rows.py`, arm C, 256 blocks) injected into
`arq.fer_surface_chain.FER_SURFACE_CHAIN` and its declared floor set to that row's `good` crossing,
as it would land. `fer_source = "chain"` on every scenario, so every coherent rung, the candidate
included, is replayed from its measured chain row. Scenarios: the standing matrix, the deep fades,
and the QAM cells -- `good` (Doppler known, 0.1 Hz) and `moderate` (0.5 Hz) at +16...+30 dB in
2 dB steps, 3 kB and 20 kB, burst cap 16 (the station's `TurnConfig.max_burst_frames`).

    JOBS=8 python scripts/run_top_rung_protosim.py 2/3@z324 \
        results/top_rung_2026-10-14/chain_rows.jsonl results/top_rung_2026-10-14/protosim.json

Two DIAGNOSTIC variants (PRD §6, reading rules written before they ran; neither can land the rung,
the landing falsifier above having fired as written on the default model):
* ``VARIANT=dack`` -- every scenario with ``ack_model = "protocol"``, the detected ACK the station
  ships by default since 2026-09-30, where protosim's default prices an ACK as a coded frame on
  the commanded rung;
* ``VARIANT=atfloor`` -- the ``with`` arm's selector may pick the candidate only where its own row
  reads FER <= 0.10 (`arq.rate_control.FLOOR_FER`), i.e. at or above its declared floor.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import statistics as st  # noqa: E402
import sys  # noqa: E402
from dataclasses import replace  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
ARMS = tuple(os.environ.get("ARMS", "without,with").split(","))
SEEDS = range(1, int(os.environ.get("SEEDS", "16")) + 1)
QAM_SNRS = (16.0, 18.0, 20.0, 22.0, 24.0, 26.0, 28.0, 30.0)
QAM_DOPPLER = {"good": 0.1, "moderate": 0.5}
TARGET = tuple(f"good{s:+.0f}-20k" for s in (20.0, 22.0, 24.0, 26.0, 28.0, 30.0))
BLOCKS = 256


def rows(path: Path) -> dict[str, tuple[float, ...]]:
    """The candidate's rows on the module grid, from the generator-format records (arm C)."""
    from arq.fer_surface_chain import SNR_GRID_DB

    recs = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    out = {}
    for ch in ("good", "moderate", "awgn"):
        cell = {float(r["snr"]): r for r in recs if r["arm"] == "C" and r["rung"] == 27
                and r["channel"] == ch and r["blocks"] == BLOCKS}
        missing = [s for s in SNR_GRID_DB if s not in cell]
        assert not missing, f"{ch}: no {BLOCKS}-block cell at {missing}"
        out[ch] = tuple(round(1.0 - cell[s]["decoded"] / cell[s]["blocks"], 4) for s in SNR_GRID_DB)
    return out


def patch(code_rate: str, rows_path: Path) -> int:
    """Append the candidate as it would land: its rows in the chain module, floor = `good` crossing."""
    import arq.fer_surface_chain as fsc
    import arq.rate_control as rc
    import run_top_rung_step0 as s0

    point = s0.candidate(code_rate)
    rr = rows(rows_path)
    floor, censor = rc.fer_crossing_db(fsc.SNR_GRID_DB, rr["good"])
    assert floor is not None, f"the candidate's `good` row never reaches FER 0.10: {rr['good']}"
    point = replace(point, snr_floor_db=round(floor, 1))
    fsc.FER_SURFACE_CHAIN[point.name] = rr
    idx = s0.inject(point)
    assert rc.measured_floor(rc.DEFAULT_LADDER[idx])[0] == floor
    return idx


def scenarios():
    from arq import protosim as ps

    out = list(ps.default_scenarios()) + list(ps.deep_fade_scenarios())
    for ch in ("good", "moderate"):
        for snr in QAM_SNRS:
            for pb in (3000, 20000):
                sc = ps.Scenario.static(f"{ch}{snr:+.0f}-{pb // 1000}k", snr, payload_bytes=pb)
                out.append(replace(sc, surface_channel=ch, doppler=QAM_DOPPLER[ch], max_burst=16))
    ack = os.environ.get("ACK", "protocol" if os.environ.get("VARIANT") == "dack" else "frame")
    return [replace(s, fer_source="chain", ack_model=ack) for s in out]


def select_at_floor(name: str) -> None:
    """VARIANT=atfloor: the candidate is dead to the selector wherever its row reads FER > 0.10."""
    import arq.rate_control as rc

    orig = rc.RateController._measured_dead

    def dead(self, p, doppler_hz, snr4k_db):
        if p.name == name:
            ch = rc._channel_for(doppler_hz)
            f = rc.expected_fer(p, snr4k_db, ch) if ch is not None else None
            if f is None or f > rc.FLOOR_FER:
                return True
        return orig(self, p, doppler_hz, snr4k_db)

    rc.RateController._measured_dead = dead


def select_with_margin(name: str, margin_db: float) -> None:
    """VARIANT=margin (T-qam step 4): the candidate is eligible only where its own row reads FER <= 0.10
    at the measured SNR minus ``margin_db``. ``margin_db = 0`` is ``atfloor``."""
    import arq.rate_control as rc

    orig = rc.RateController._measured_dead

    def dead(self, p, doppler_hz, snr4k_db):
        if p.name == name:
            ch = rc._channel_for(doppler_hz)
            f = rc.expected_fer(p, snr4k_db - margin_db, ch) if ch is not None else None
            if f is None or f > rc.FLOOR_FER:
                return True
        return orig(self, p, doppler_hz, snr4k_db)

    rc.RateController._measured_dead = dead


def one(job):
    name, seed, arm, code_rate, rows_path = job
    import arq.link  # noqa: F401  (bind every importer of DEFAULT_LADDER before the patch)
    import arq.protosim as ps
    import arq.turn  # noqa: F401
    import arq.wallclock_sim  # noqa: F401

    if arm == "with":
        idx = patch(code_rate, Path(rows_path))
        if os.environ.get("VARIANT") == "atfloor":
            import arq.rate_control as rc
            select_at_floor(rc.DEFAULT_LADDER[idx].name)
        elif os.environ.get("VARIANT") == "margin":
            import arq.rate_control as rc
            select_with_margin(rc.DEFAULT_LADDER[idx].name, float(os.environ["MARGIN_DB"]))
    sc = next(s for s in scenarios() if s.name == name)
    rec = ps.run_one(sc, int(seed))
    return {"scenario": name, "seed": seed, "arm": arm, "goodput_bps": rec.get("goodput_bps"),
            "complete": rec.get("delivery_complete"), "t_delivered_s": rec.get("t_delivered_s"),
            "invariants_ok": all(v["ok"] for v in rec["invariants"].values()),
            "rungs_used": rec.get("rungs_used"), "fer_sources": rec.get("fer_sources")}


def summarize(rows_out: list[dict], names: list[str]) -> bool:
    print(f"{'scenario':<26}{'without':>10}{'with':>10}{'ratio':>8}{'done':>9}  rung 15 used")
    faster, worse = [], []
    for n in names:
        d = {a: [r for r in rows_out if r["scenario"] == n and r["arm"] == a] for a in ARMS}
        m = {a: st.median([r["goodput_bps"] or 0.0 for r in d[a]]) for a in ARMS}
        rat = m["with"] / m["without"] if m["without"] else (float("inf") if m["with"] else 1.0)
        done = "/".join(str(sum(bool(r["complete"]) for r in d[a])) for a in ARMS)
        used = sum(27 in (r["rungs_used"] or []) for r in d["with"])
        print(f"{n:<26}{m['without']:>10.1f}{m['with']:>10.1f}{rat:>8.3f}{done:>9}  {used}/{len(d['with'])}")
        if rat < 0.95:
            worse.append(n)
        if n in TARGET and rat >= 1.2:
            faster.append(n)
    bad = sum(not r["invariants_ok"] for r in rows_out)
    ok = len(faster) >= 2 and not worse and bad == 0
    print(f"\n>= 1.2x in `good` 20 kB +20..+30: {faster or '-'}; < 0.95x: {worse or '-'}; "
          f"violations {bad} -> rung 15 {'LANDS' if ok else 'does not land (falsified)'}")
    return ok


def main():
    if sys.argv[1] == "--report":
        out = json.loads(Path(sys.argv[2]).read_text())
        summarize(out, list(dict.fromkeys(r["scenario"] for r in out)))
        return
    code_rate, rows_path, dst = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    names = [s.name for s in scenarios()]
    assert len(set(names)) == len(names)
    jobs = [(n, sd, a, code_rate, rows_path) for n in names for sd in SEEDS for a in ARMS]
    with Pool(int(os.environ.get("JOBS", "8")), maxtasksperchild=1) as pool:
        out = pool.map(one, jobs, chunksize=1)
    dst.write_text(json.dumps(out, indent=1))
    summarize(out, names)


if __name__ == "__main__":
    main()
