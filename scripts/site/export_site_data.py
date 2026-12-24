"""Export the data the public site (``site/``) draws, from the shipped code itself.

Every number the site's simulator shows comes from here, so the page cannot drift from the
station: the rung table from :data:`arq.rate_control.DEFAULT_LADDER`, the measured FER rows the
selector prices on (``arq/fer_surface_chain.py``, ``arq/fer_surface_crawl.py``), the selector's
own choice over an SNR x Doppler x calibration grid (:meth:`RateController._select_corrected`,
called as :meth:`arq.link.AdaptiveLink` calls it), each rung's real transmitted audio
(:meth:`arq.phy.RungLink.transmit_burst`), and the KiwiSDR decode corpus from
``docs/reference/decode_map.html`` with callsigns stripped from receiver labels.

    python scripts/site/export_site_data.py            # writes site/data/
    python scripts/site/export_site_data.py --check    # exits 1 if site/data/ is stale

Evidence classes: the FER rows are `passband-sim` (coherent, the station chain) and `sim`
(robust, the crawl surface); the decodes are `real-HF`. The site labels them so.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
import wave
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from arq import fer_surface_chain as chain  # noqa: E402
from arq import fer_surface_crawl as crawl  # noqa: E402
from arq.phy import RungLink, resample_rational, selectable_rungs  # noqa: E402
from arq.rate_control import (  # noqa: E402
    DEFAULT_LADDER,
    RateController,
    _curve_channel,
)

OUT = REPO / "site" / "data"
AUDIO_FS = 8000                      # covers the coherent family's 567-2441 Hz with room
SNR_GRID = [round(-26.0 + 0.5 * i, 1) for i in range(int((32.0 + 26.0) / 0.5) + 1)]
#: Doppler spreads the simulator offers, Hz; None is "not yet measured" (the session's opening).
DOPPLERS = [None, 0.1, 0.4, 0.8, 2.0]
#: The transmitter's calibration states (A13, owner 2026-12-11): calibrated is the default;
#: an uncalibrated drive withholds rung 15; limp mode (CONNECT bit 3 cleared) withholds 0 and 15.
CAL_MODES = {"calibrated": (True, True), "uncalibrated": (False, True), "limp": (False, False)}
CHANNELS = ["awgn", "good", "moderate", "poor", "flutter"]

_MOD = {
    15: ("64-QAM", "2/3"), 0: ("16-QAM", "3/4"), 12: ("16-QAM", "1/2"), 2: ("8-PSK", "1/2"),
    11: ("QPSK", "1/2"), 13: ("QPSK", "1/2"), 3: ("BPSK", "1/2"), 10: ("BPSK", "1/4"),
}

#: Receiver labels in the decode corpus that carry an operator's callsign or grid locator;
#: the site shows a place name only (the public snapshot's rule).
_CALL = re.compile(r"(?i)^(?:[a-z]{1,2}\d[a-z]{1,4}|\d[a-z]\d[a-z]{1,3}|[a-z]{2}\d\d|rf\d\d|re\d\d|qg\d\d)$")


_NAMES = {"halfmoonbay": "Half Moon Bay", "pointreyes": "Point Reyes", "norcal": "Northern California",
          "ncarolina": "North Carolina", "chelan wa": "Chelan WA", "loganlake bc": "Logan Lake BC",
          "nz": "New Zealand", "newzealand": "New Zealand", "nvis": "Japan (NVIS)", "nsw": "New South Wales",
          "uk": "UK", "swiss": "Switzerland", "receiver": "Kanto"}


def _place(label: str) -> str:
    """A receiver's place, without callsigns, locators or survey numbers: 'nsw_vk2atz' -> 'New South Wales'."""
    raw = _place_raw(label).rstrip("0123456789").strip()
    return _NAMES.get(raw, raw.title() if raw.islower() else raw)


def _place_raw(label: str) -> str:
    parts = [p for p in label.split("_")
             if not _CALL.match(p) and not re.fullmatch(r"\d+(km)?|snr\d+|\d{5}", p)
             and p.lower() not in {"rogerh", "ecoh", "sdrbris", "mwrs", "ironstone", "gnss"}]
    return " ".join(parts) or "receiver"


def _scorecard_rows() -> dict[int, dict]:
    """On-air columns per rung from the generated scorecard (`real-HF`, KiwiSDR corpus)."""
    rows: dict[int, dict] = {}
    text = (REPO / "docs" / "reference" / "ladder_scorecard.md").read_text()
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 17 or not cells[1].isdigit():
            continue
        idx = int(cells[1])
        rrl = int(cells[0].strip("*")) if cells[0].strip("*").isdigit() else None
        m = re.match(r"(\d+)/(\d+)", cells[13])
        km = re.match(r"(\d+)", cells[15])
        deep = re.match(r"([+-]?\d+(?:\.\d+)?)", cells[14])
        rows[idx] = {
            "rrl": rrl, "bw_hz": float(cells[7]) if cells[7].replace(".", "").isdigit() else None,
            "shannon_gap_db": float(cells[10]) if re.fullmatch(r"[\d.]+", cells[10]) else None,
            "frames_ok": int(m.group(1)) if m else 0, "frames_att": int(m.group(2)) if m else 0,
            "furthest_km": int(km.group(1)) if km else None,
            "deepest_db": float(deep.group(1)) if deep else None,
        }
    return rows


def ladder() -> list[dict]:
    """The selectable rungs, fastest first within each family."""
    sc = _scorecard_rows()
    out = []
    for r in selectable_rungs():
        p = DEFAULT_LADDER[r]
        robust = p.mode == "robust"
        cfg = p.robust_config
        m = (cfg.payload_m or cfg.m) if robust else None
        mod, rate = _MOD.get(r, (f"{m}-FSK", "1/3") if robust else ("?", "?"))
        out.append({
            "rung": r, "name": p.name, "family": "robust" if robust else "coherent",
            "info_bps": round(float(p.info_bps), 1),
            "floor_db": round(float(p.snr_floor_db), 1),        # the scorecard's floor column
            "fsk": None if not robust else {
                "m": int(m), "f0_hz": round(float(cfg.payload_f0 or cfg.f0), 2),
                "spacing_hz": round(float(cfg.payload_tone_spacing or cfg.tone_spacing), 2),
                "baud": round(float(cfg.payload_baud), 3),
                "preamble": {"m": int(cfg.m), "f0_hz": float(cfg.f0), "spacing_hz": float(cfg.tone_spacing),
                             "baud": float(cfg.pre_baud), "symbols": int(cfg.preamble_len)}},
            "modulation": mod, "code_rate": rate,
            "max_doppler_hz": p.max_doppler_hz,
            "needs_calibrated_drive": bool(p.needs_calibrated_drive),
            "needs_calibrated_family": bool(p.needs_calibrated_family),
            "frame_s": round(float(RungLink(r).frame_airtime_s), 2),
            **sc.get(r, {}),
        })
    out.sort(key=lambda d: (d["family"] != "coherent", -d["info_bps"]))
    return out


def fer_rows() -> dict:
    """The measured FER rows, raw, on their own grids: the simulator interpolates as the selector does."""
    rows: dict[str, dict] = {}
    for r in selectable_rungs():
        p = DEFAULT_LADDER[r]
        if p.mode == "robust":
            src = crawl.FER_SURFACE.get(p.fer_key, {})
            grid = list(crawl.SNR_GRID_DB)
            chans = {("awgn" if c == "static" else c): v for c, v in src.items()}
        else:
            src = chain.FER_SURFACE_CHAIN.get(p.name, {})
            grid = list(chain.SNR_GRID_DB)
            chans = dict(src)
        clean = {c: [None if v is None else round(float(v), 4) for v in row]
                 for c, row in chans.items() if c in CHANNELS and row and not all(v is None for v in row)}
        rows[str(r)] = {"grid": grid, "rows": clean,
                        "evidence": "sim" if p.mode == "robust" else "passband-sim"}
    return rows


def selector() -> dict:
    """The shipped selector's choice and each rung's priced goodput over the grid."""
    rungs = selectable_rungs()
    ctl = RateController(ladder=tuple(DEFAULT_LADDER[i] for i in rungs), criterion="goodput", pricing="block")
    index = {DEFAULT_LADDER[i].name: i for i in rungs}
    table: dict[str, dict] = {}
    for mode, (drive, family) in CAL_MODES.items():
        for dop in DOPPLERS:
            choice, goodput = [], {str(r): [] for r in rungs}
            for snr in SNR_GRID:
                p = ctl._select_corrected(snr, False, dop, drive_calibrated=drive, family_calibrated=family)
                choice.append(index[p.name])
                elig = {q.name for q in ctl._eligible(snr, False, dop, drive_calibrated=drive,
                                                      family_calibrated=family)}
                for r in rungs:
                    q = DEFAULT_LADDER[r]
                    g = ctl.goodput_bps(q, snr, _curve_channel(q, dop)) if q.name in elig else 0.0
                    goodput[str(r)].append(round(float(g), 1))
            table[f"{mode}|{'unknown' if dop is None else format(dop, 'g')}"] = {"choice": choice, "goodput": goodput}
    return {"snr": SNR_GRID, "dopplers": ["unknown" if d is None else d for d in DOPPLERS],
            "modes": list(CAL_MODES), "table": table,
            "note": "RateController._select_corrected as AdaptiveLink calls it (slow regime, goodput, "
                    "block pricing); the receiver's report, no outer-loop offset"}


def _wav(x: np.ndarray, fs: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(fs)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def audio(seed: int = 1224) -> dict:
    """One real frame per rung, keyed by the station's modulator, at 8 kHz.

    A robust frame runs 13-46 s; the clip keeps 3 s of its acquisition preamble and up to 6 s of
    its payload, with the cut recorded, so a listener hears both halves without a minute of audio.
    """
    rng = np.random.default_rng(seed)
    meta = {}
    for r in selectable_rungs():
        link = RungLink(r)
        x = np.asarray(link.transmit_burst([rng.integers(0, 2, link.k)]), dtype=float)
        y = resample_rational(x, float(link.fs), float(AUDIO_FS))
        segs = None
        if link.is_robust:
            cfg = link.ota.cfg
            lead = int(round(cfg.lead_silence_s * AUDIO_FS))
            pre = int(round(link.ota.preamble_samples * AUDIO_FS / float(link.fs)))
            a = y[lead:lead + 3 * AUDIO_FS]
            b = y[lead + pre:lead + pre + 6 * AUDIO_FS]
            gap = np.zeros(int(0.25 * AUDIO_FS))
            y = np.concatenate([a, gap, b])
            segs = {"preamble_s": [0.0, round(a.size / AUDIO_FS, 3)],
                    "payload_s": [round((a.size + gap.size) / AUDIO_FS, 3), round(y.size / AUDIO_FS, 3)],
                    "frame_s": round(x.size / float(link.fs), 2)}
        else:
            nz = np.flatnonzero(np.abs(y) > 1e-6)
            y = y[max(nz[0] - 400, 0):nz[-1] + 400]
        y = y / (np.max(np.abs(y)) + 1e-12) * 0.89
        (OUT / "audio" / f"rung{r}.wav").write_bytes(_wav(y, AUDIO_FS))
        meta[str(r)] = {"file": f"audio/rung{r}.wav", "seconds": round(y.size / AUDIO_FS, 3), "segments": segs}
    return {"fs": AUDIO_FS, "clips": meta,
            "note": "arq.phy.RungLink.transmit_burst, one random frame, resampled to 8 kHz, peak-normalised"}


def decodes() -> dict:
    """The KiwiSDR decode corpus (`real-HF`): receiver places, distances, per-rung frame counts."""
    html = (REPO / "docs" / "reference" / "decode_map.html").read_text()
    data = json.loads(re.search(r"const DATA = (\{.*?\});\n", html, re.S).group(1))
    rx = {}
    for label, v in data["receivers"].items():
        rx[label] = {"place": _place(label), "lat": round(float(v["lat"]), 1), "lon": round(float(v["lon"]), 1),
                     "km": int(round(float(v["km"]), -1))}   # to 10 km: no trilaterating the home station
    ids = {label: i for i, label in enumerate(sorted(rx))}
    rows = [[ids[row["rx"]], str(row["rung"]), row["band"], row["date"], int(row["fr"]), int(row["frok"]),
             None if row.get("best") is None else round(float(row["best"]), 1)]
            for row in data["rows"]]
    return {"home": [35.7, 139.6],                       # Tokyo, to a tenth of a degree
            "receivers": [rx[label] for label in sorted(rx)],
            "rows": rows, "columns": ["rx", "rung", "band", "date", "frames", "frames_ok", "best_db"],
            "rungs": {k: {"bps": v["bps"], "family": v["family"]} for k, v in data["rungs"].items()},
            "land": [[[[round(float(x), 1), round(float(y), 1)] for x, y in ring] for ring in poly]
                     for poly in data["land"]],
            "evidence": "real-HF"}


def build() -> dict[str, str]:
    """Every JSON file the site reads, as text, keyed by name."""
    return {name: json.dumps(fn(), separators=(",", ":"), allow_nan=False)
            for name, fn in (("ladder.json", ladder), ("fer.json", fer_rows),
                             ("selector.json", selector), ("decodes.json", decodes))}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if site/data/*.json differs from the code")
    ap.add_argument("--no-audio", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "audio").mkdir(exist_ok=True)
    files = build()
    if args.check:
        stale = [n for n, t in files.items() if not (OUT / n).exists() or (OUT / n).read_text() != t]
        print("stale: " + ", ".join(stale) if stale else "site/data is current")
        return 1 if stale else 0
    for name, text in files.items():
        (OUT / name).write_text(text)
    if not args.no_audio:
        (OUT / "audio.json").write_text(json.dumps(audio(), separators=(",", ":")))
    for f in sorted(OUT.rglob("*")):
        if f.is_file():
            print(f"{f.relative_to(REPO)}  {f.stat().st_size / 1024:.0f} kB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
