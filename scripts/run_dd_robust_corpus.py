#!/usr/bin/env python3
"""The decision-directed robust receiver (B(ii) prototype) replayed on the real-HF sounding corpus.

`genie_phase_robust_2026-10-12.md` measured, in `sim`, a decision-directed coherent receiver for
the split-baud M-FSK payloads: decode, re-encode, fit the channel across the tone set as a few
delay taps over a sliding window, re-detect coherently. This replays it on every KiwiSDR capture
of a robust block of rungs 4/7/8/9 in `results/active_sounding/` (rungs 5/6 gained nothing in
`sim`). Evidence class `real-HF` (captures), decoded offline with today's sounding decoder
(`decode_sounding_session.decode_block`: rig passband, blanking, per-frame window union).

Arms, paired per block: ``shipped`` (`decode_block` as committed) and ``dd`` (the same call with
`SplitBaudLink.decode_soft` replaced by shipped decode -> 3 DD passes, `SplitBaudLink.dd_candidates`). Never writes a session's `decodes.json`.

Falsifier, written 2026-10-12 before the run: as a drop-in decode, ``dd`` must lose no frame that
``shipped`` finds; if it loses any, it can only ship as a CRC-arbitrated fallback (the station's
`_receive_robust_retiming` shape), and its value is the gained frames alone. If it gains no frame
on real captures, the `sim` gain has not transferred and a station default is not proposed.

    JOBS=10 python scripts/run_dd_robust_corpus.py results/dd_robust_corpus/rows.json
    SESSIONS=20261013,sky_2026-10-13 JOBS=10 python scripts/run_dd_robust_corpus.py out.json   # one day

Sounding blocks key known random payloads, not CRC frames, so the station's CRC-gated retry cannot
accept anything offline; a bit-exact match against the known payload is the judge here, and
``shipped U dd`` is what the CRC-gated station retry would deliver.
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import json  # noqa: E402
import sys  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]
CORPUS = _REPO / "results" / "active_sounding"
RUNGS = {4, 7, 8, 9}
_DD = {"on": False}


def base_rung(raw) -> int | None:
    s = str(raw)
    head = s.split("-")[0]
    return int(head) if head.isdigit() else None


def _install() -> None:
    """Wrap `SplitBaudLink.decode_soft`: the shipped decode followed by the DD passes
    (`SplitBaudLink.dd_candidates`, the implementation the station runs), returning the last."""
    from modem.split_baud import SplitBaudLink
    if getattr(SplitBaudLink, "_dd_installed", False):
        return
    orig_ds = SplitBaudLink.decode_soft

    def decode_soft(self, soft, known=None):
        message, info = orig_ds(self, soft, known)
        if not _DD["on"]:
            return message, info
        *_, dec = self.dd_candidates(soft, message, known=known)
        return dec, info

    SplitBaudLink.decode_soft = decode_soft
    SplitBaudLink._dd_installed = True


def work(job: tuple) -> list[dict]:
    session, receiver = job
    import decode_sounding_session as D
    from extract_sounding_channel import resample_to_work_rate
    from radio.sdr_rx import read_iq_wav
    _install()
    sdir = CORPUS / session
    manifest = _load_manifest(sdir / "manifest.json")
    blocks = [b for b in manifest.get("blocks", []) if base_rung(b.get("rung")) in RUNGS]
    path = D.capture_for(sdir, receiver)
    if not blocks or path is None:
        return []
    iq, fs = read_iq_wav(path)
    iq = resample_to_work_rate(np.asarray(iq), fs)
    t0 = D.recording_start(path)
    others = D.keyings(manifest)
    out = []
    for i, b in enumerate(blocks):
        rows = {}
        for arm in ("shipped", "dd"):
            _DD["on"] = arm == "dd"
            try:
                row = D.decode_block(iq, t0, b, others)
            finally:
                _DD["on"] = False
            rows[arm] = row
        if rows["shipped"].get("status") == D.STATUS_TRUNCATED:
            continue
        fs_, fd_ = (set(rows[a].get("frames_decoded") or []) if rows[a].get("bit_exact") else set()
                    for a in ("shipped", "dd"))
        out.append({"session": session, "receiver": receiver, "block": i, "rung": str(b["rung"]),
                    "frames_total": rows["shipped"].get("frames_total"),
                    "shipped": sorted(fs_), "dd": sorted(fd_),
                    "snr4k_inburst_db": rows["shipped"].get("snr4k_inburst_db")})
    return out


def jobs() -> list[tuple[str, str]]:
    """Every (session, receiver) with a robust block; ``SESSIONS=<prefix>[,<prefix>...]`` narrows it
    (sounding sessions are named by UTC stamp, sky flights `sky_<date>_<id>`)."""
    prefixes = [p for p in os.environ.get("SESSIONS", "").split(",") if p]
    out = []
    for sdir in sorted(CORPUS.iterdir()):
        if prefixes and not any(sdir.name.startswith(p) or sdir.name.startswith("sky_" + p)
                                for p in prefixes):
            continue
        mf = sdir / "manifest.json"
        if not mf.exists():
            continue
        manifest = _load_manifest(mf)
        if not any(base_rung(b.get("rung")) in RUNGS for b in manifest.get("blocks", [])):
            continue
        for rx in sorted(p.name for p in sdir.iterdir() if p.is_dir() and not p.name.startswith("_")):
            out.append((sdir.name, rx))
    return out


def main() -> None:
    js = jobs()
    print(f"{len(js)} (session, receiver) captures with robust blocks", flush=True)
    with Pool(int(os.environ.get("JOBS", "10")), maxtasksperchild=4) as pool:
        rows = []
        for i, part in enumerate(pool.imap_unordered(work, js, chunksize=1), 1):
            rows += part
            if i % 25 == 0 or i == len(js):
                g = sum(len(set(r["dd"]) - set(r["shipped"])) for r in rows)
                lo = sum(len(set(r["shipped"]) - set(r["dd"])) for r in rows)
                print(f"progress {i}/{len(js)}: gained {g}, lost {lo}", flush=True)
    out = Path(sys.argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    by: dict = {}
    for r in rows:
        k = base_rung(r["rung"])
        d = by.setdefault(k, {"blocks": 0, "shipped": 0, "dd": 0, "gained": 0, "lost": 0})
        s, dd = set(r["shipped"]), set(r["dd"])
        d["blocks"] += 1
        d["shipped"] += len(s)
        d["dd"] += len(dd)
        d["gained"] += len(dd - s)
        d["lost"] += len(s - dd)
    print(f"\n{'rung':>5}{'blocks':>8}{'shipped':>9}{'dd':>6}{'gained':>8}{'lost':>6}")
    for k in sorted(by):
        d = by[k]
        print(f"{k:>5}{d['blocks']:>8}{d['shipped']:>9}{d['dd']:>6}{d['gained']:>8}{d['lost']:>6}")
    lost = sum(d["lost"] for d in by.values())
    gained = sum(d["gained"] for d in by.values())
    print(f"\ndrop-in: {'no frame lost' if not lost else f'{lost} frames LOST -> CRC-arbitrated fallback only'}; "
          f"gained {gained} -> {'transfers' if gained else 'did not transfer'}")


def _load_manifest(path):
    """The manifest with its rungs in v5 numbering (`active_sounding_plan.load_manifest`)."""
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parent))
    from active_sounding_plan import load_manifest
    return load_manifest(path)


if __name__ == "__main__":
    main()
