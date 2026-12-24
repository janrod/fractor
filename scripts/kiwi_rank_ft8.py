#!/usr/bin/env python3
"""Rank KiwiSDRs by how well they hear JAPAN right now, from other stations' FT8 (receive only).

Why (2026-10-08): on one FT8 CQ from JA1CALL the KiwiSDRs in Brisbane and New Zealand heard us
10-16 dB below the real stations beside them (PSKReporter), and the directory's own SNR column
is a band-noise figure that does not predict it (`results/sky_2026-10-07/bestkiwi`). The receiver
is the coherent rungs' bottleneck, so pick it by measurement: record every free KiwiSDR near the
grid squares that are hearing Japanese stations on this band NOW, decode their FT8 with `jt9`,
and score each by the Japanese signals it decodes. Nothing is keyed.

Steps: PSKReporter (receivers of PM9x senders, last 20 min) -> grid squares -> `kiwi_directory`
candidates within ``--within`` km (free, answering) -> parallel `kiwirecorder` USB recordings at
the FT8 dial for ``--slots`` slots -> `jt9 -8` per slot -> per receiver: decodes of messages whose
grid or call is Japanese, their median and best SNR.

    python scripts/kiwi_rank_ft8.py --dial-hz 28074000 --slots 4
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np
from scipy.io import wavfile

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "scripts"))
import kiwi_directory as kd  # noqa: E402

KIWIRECORDER = Path.home() / "Dev/kiwiclient/kiwirecorder.py"
JT9 = "/usr/local/bin/jt9"
#: A message is "Japanese" when it carries a JA grid (PM/QM/QN/PN fields over Japan) or a JA call.
JA_GRID = re.compile(r"\b(PM[5-9]\d|QM[0-1]\d|QN[0-2]\d|PN[89]\d)\b")
JA_CALL = re.compile(r"\b(J[A-SR]\d[A-Z]{1,3}|7[J-N]\d[A-Z]{1,3}|8[J-N]\d[A-Z]{1,3})\b")


def spot_grids(dial_hz: float, minutes: int = 20) -> list[str]:
    lo, hi = int(dial_hz) - 100_000, int(dial_hz) + 300_000
    url = (f"https://retrieve.pskreporter.info/query?flowStartSeconds=-{minutes * 60}"
           f"&senderLocator=PM9&frange={lo}-{hi}&rptlimit=500&noactive=1")
    raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "fractor"}),
                                 timeout=40).read().decode("utf-8", "ignore")
    grids = re.findall(r'receiverLocator="([A-R]{2}\d\d)', raw)
    return [g for g, _n in collections.Counter(grids).most_common()]


def candidates(grids: list[str], dial_hz: float, within_km: float, cap: int,
               per_grid: int = 2, max_grids: int = 12) -> list[dict]:
    """At most ``per_grid`` receivers per spot grid, one per site, across the top grids: the first
    run filled all 24 slots from one grid (FN20), mostly channels of the same few sites."""
    rxs = kd.fetch_mirror()
    picked: list[dict] = []
    hosts: set[str] = set()
    for g in grids[:max_grids]:
        home = kd.grid_to_latlon(g)
        near = []
        for rx in rxs:
            if not (kd.covers(rx, dial_hz) and kd.free_slot(rx)):
                continue
            try:  # the directory carries the position as a string, "(lat, lon)"
                lat, lon = (float(v) for v in str(rx.get("gps", "")).strip("() ").split(","))
                d = kd.great_circle_km(home, (lat, lon))
            except (ValueError, TypeError):
                continue
            ep = kd.endpoint(rx)
            if ep and d <= within_km and ep[0] not in hosts:
                near.append((d, {**rx, "_ep": ep, "_grid": g, "_km_from_spot": round(d)}))
        near.sort(key=lambda t: t[0])
        alive = kd.check_all([r for _d, r in near[:per_grid * 3]])
        for r in alive[:per_grid]:
            if r["_ep"][0] not in hosts:
                hosts.add(r["_ep"][0]); picked.append(r)
        if len(picked) >= cap:
            break
    return picked[:cap]


def record(rxs: list[dict], dial_hz: float, seconds: float, out: Path) -> list[tuple[dict, Path]]:
    jobs = []
    for i, rx in enumerate(rxs):
        h, p = rx["_ep"]
        d = out / f"{i:02d}_{h.replace(':', '_')}"
        d.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(KIWIRECORDER), "-s", h, "-p", str(p), "-f", f"{dial_hz / 1e3:.3f}",
               "-m", "usb", "-L", "100", "-H", "3000", "-r", "12000", "--ncomp",
               "--tlimit", str(int(seconds)), "-q", "-d", str(d)]
        jobs.append((rx, d, subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                             stderr=open(d / "err.txt", "w"))))
    t_end = time.time() + seconds + 25
    for _rx, _d, pr in jobs:
        try:
            pr.wait(timeout=max(1, t_end - time.time()))
        except subprocess.TimeoutExpired:
            pr.kill()
    return [(rx, d) for rx, d, _pr in jobs]


def score(d: Path) -> dict:
    ws = sorted(d.glob("*.wav"))
    if not ws or ws[0].stat().st_size < 50_000:
        return {"slots": 0, "ja": 0, "all": 0, "snrs": []}
    fs, x = wavfile.read(ws[0]); x = x.astype(np.float32); x = x if x.ndim == 1 else x[:, 0]
    t0 = dt.datetime.strptime(ws[0].name[:16], "%Y%m%dT%H%M%SZ")
    first = t0 + dt.timedelta(seconds=(15 - t0.second % 15) % 15 or 15)
    slots, ja, total, snrs = 0, 0, 0, []
    k = 0
    while True:
        ts = first + dt.timedelta(seconds=15 * k); k += 1
        a = int((ts - t0).total_seconds() * fs)
        if a + 15 * fs > x.size:
            break
        seg = x[a:a + 15 * fs]
        with tempfile.TemporaryDirectory() as td:
            fn = ts.strftime("%y%m%d_%H%M%S") + ".wav"
            wavfile.write(os.path.join(td, fn), fs,
                          (seg / max(1.0, float(np.max(np.abs(seg)))) * 20000).astype(np.int16))
            out = subprocess.run([JT9, "-8", "-d", "3", fn], cwd=td, capture_output=True,
                                 text=True).stdout
        slots += 1
        for line in out.splitlines():
            if not line[:1].isdigit():
                continue
            total += 1
            parts = line.split()
            msg = " ".join(parts[5:]) if len(parts) > 5 else ""
            if JA_GRID.search(msg) or JA_CALL.search(msg.split(" ")[-1] if " " in msg else msg) \
                    or any(JA_CALL.fullmatch(w) for w in msg.split()[1:2]):
                ja += 1
                try:
                    snrs.append(int(parts[1]))
                except ValueError:
                    pass
    return {"slots": slots, "ja": ja, "all": total, "snrs": snrs}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dial-hz", type=float, default=28074000.0)
    ap.add_argument("--slots", type=int, default=4)
    ap.add_argument("--within", type=float, default=400.0)
    ap.add_argument("--cap", type=int, default=24, help="receivers recorded in parallel")
    ap.add_argument("--out", type=Path, default=Path("results/kiwi_rank"))
    a = ap.parse_args(argv)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = a.out / stamp
    grids = spot_grids(a.dial_hz)
    print(f"PSKReporter: receivers of PM9x senders in the last 20 min, top grids: {grids[:15]}")
    rxs = candidates(grids, a.dial_hz, a.within, a.cap)
    print(f"{len(rxs)} free, answering KiwiSDRs near those grids; recording {a.slots} FT8 slots")
    done = record(rxs, a.dial_hz, 15 * a.slots + 20, out)
    rows = []
    for rx, d in done:
        s = score(d)
        h, p = rx["_ep"]
        rows.append({"host": h, "port": p, "near_grid": rx["_grid"], "km_from_spot": rx["_km_from_spot"],
                     "name": (rx.get("name") or "")[:50], **s,
                     "ja_median_snr": (float(np.median(s["snrs"])) if s["snrs"] else None),
                     "ja_best_snr": (max(s["snrs"]) if s["snrs"] else None)})
    rows.sort(key=lambda r: (-(r["ja"]), -(r["ja_best_snr"] if r["ja_best_snr"] is not None else -99)))
    (out / "rank.json").write_text(json.dumps(rows, indent=1))
    print(f"\n{'host':<34} {'grid':<5} {'slots':>5} {'JA dec':>6} {'all':>4} {'JA best':>7} {'JA med':>6}")
    for r in rows:
        print(f"{r['host'][:33]:<34} {r['near_grid']:<5} {r['slots']:>5} {r['ja']:>6} {r['all']:>4} "
              f"{str(r['ja_best_snr']):>7} {str(r['ja_median_snr']):>6}")
    print(f"\nrows -> {out / 'rank.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
