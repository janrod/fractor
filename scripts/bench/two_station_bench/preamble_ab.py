#!/usr/bin/env python3
"""WS-P on the bench: does a candidate acquisition preamble acquire through a REAL receiver?

The staged preamble gates -- P11's `7-L96`/`8-L48`/`9-L48` and P9's `p9-L384` rung-6 candidate
(`pre-r18air-L384-m8-R2`, −22.5 dB@4k against rung 6's −20.0 in `passband-sim`) -- all carry the
same caveat in their own write-ups: *the acquirer's behaviour on a real receiver's AGC at deep SNR
is unmeasured* (`p9_constant_airtime_2026-09-28.md` cost 1, `per_rung_preamble_2026-09-28.md`).
Simulation cannot supply that term; the bench can. This keys each (shipped, candidate) pair
through the IC-7300 into the FTX-1F under HackRF band noise, alternating the order every repeat,
stepping the drive in software, and decodes every capture bit-exact against its known payload.

It is an instrument (ungated): it changes no rung and no default. The waveforms are exactly what
flies -- `active_sounding_plan.link_for` builds every key (`"7-L96"`, `"p9-L384"`, `"6"`), and
the payload is `run_active_sounding.frame_bits(key, k, index)`.

Two-machine topology (the FTX-1F on the Mac Mini): the transmitter keys HERE through
`bench_rigs.keyed_remote_capture` -- power cap, read-back dial through the band plan and the
antenna interlock, PTT verified down -- and the receiver records THERE inside its tmux session.

Env:
  PAIRS            "base:cand,..."  default "6:p9-L384,7:7-L96,8:8-L48,9:9-L48"
  DRIVE_STEPS_DB   software drive steps relative to PEAK, default "0,-3,-6"
  REPEATS          captures per arm per step, default 4
  PEAK             burst peak before the step (default TX_PEAK_IC7300, else 0.0585)
  TX / RX          rigs, default ic7300 / ftx1f (RX must be REMOTE_<RX>)
  HACKRF=1         run the HackRF band-noise interferer for the whole run (gain HACKRF_GAIN, 12)
  OUTDIR           default ~/fractor-bench-data/preamble_ab_<date>
  DRY=1 (default)  build every burst, print airtime and the schedule, touch NO hardware
Evidence class of anything it produces: `RF-bench`.
"""
from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = next(p for p in HERE.parents if (p / "pyproject.toml").exists())
sys.path.insert(0, str(REPO)); sys.path.insert(0, str(REPO / "scripts")); sys.path.insert(0, str(HERE))

from arq.phy import resample_rational  # noqa: E402

FS = 48000.0


def parse_pairs(s: str) -> list[tuple[str, str]]:
    out = []
    for item in s.split(","):
        base, _, cand = item.strip().partition(":")
        if not base or not cand:
            raise SystemExit(f"PAIRS item {item!r}: expected base:candidate")
        out.append((base, cand))
    return out


def spec_of(key: str):
    """A ladder rung index stays an int (the sounding plan's convention); anything else is a key."""
    return int(key) if key.lstrip("-").isdigit() else key


def schedule(pairs, steps, repeats) -> list[tuple[int, float, int, str]]:
    """(step_index, step_db, repeat, key) in keying order.

    Within a repeat each pair is keyed back to back, and the order inside a pair ALTERNATES
    repeat by repeat, so neither arm always sees the channel first -- the bench drifts (8 dB over
    2.5 h on 2026-09-30), and a fixed order would turn drift into an arm effect."""
    out = []
    for si, db in enumerate(steps):
        for rep in range(repeats):
            for base, cand in pairs:
                for key in ((base, cand) if rep % 2 == 0 else (cand, base)):
                    out.append((si, db, rep, key))
    return out


def render(key: str, index: int):
    """(48 kHz burst, bits, link) for one keyed frame of `key`."""
    from active_sounding_plan import link_for
    from run_active_sounding import frame_bits
    spec = spec_of(key)
    link = link_for(spec)
    bits = frame_bits(spec, link.k, index)
    x = np.asarray(link.transmit_burst([bits]), dtype=float)
    return resample_rational(x, float(link.fs), FS), bits, link


def decode(link, rx48: np.ndarray, bits: np.ndarray, timing_search: bool = False) -> dict:
    """Decode a capture at the link's own rate; bit-exact against the known payload.

    ``timing_search`` decodes with ``SplitBaudConfig.payload_timing_search`` on (robust links
    only); the shipped receiver is ``False``."""
    if timing_search and getattr(link, "is_robust", False):
        from dataclasses import replace
        from modem.split_baud import SplitBaudLink
        link.ota = SplitBaudLink(replace(link.ota.cfg, payload_timing_search=True))
    a = resample_rational(np.asarray(rx48, dtype=float), FS, float(link.fs))
    res, _info = link.receive_burst(a, 1)
    r = res[0] if res else None
    got = None if r is None or r.bits is None else np.asarray(r.bits, dtype=int)[:bits.size]
    ok = bool(got is not None and got.size == bits.size and np.array_equal(got, bits))
    snr = float(getattr(r, "snr4k_inburst_db", float("nan"))) if ok else float("nan")
    return {"ok": ok, "snr4k_inburst_db": snr,
            "snr4k_db": float(getattr(r, "snr4k_db", float("nan"))) if r is not None else float("nan")}


class HackRF:
    """The band-noise interferer, re-invoked every 290 s (the tool caps one run at 300 s)."""

    def __init__(self, gain: int, log: Path):
        self.gain, self.log, self._stop = gain, log, threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        with open(self.log, "a") as f:
            while not self._stop.is_set():
                self.p = subprocess.Popen([sys.executable, "-u", "hackrf_interferer.py", "--mode", "noise",
                                           "--duration", "290", "--tx-gain", str(self.gain)],
                                          cwd=HERE, stdout=f, stderr=subprocess.STDOUT)
                self.p.wait()

    def __enter__(self):
        self._t.start()
        # Refuse to measure without the noise: the interferer refuses some requests outright
        # (e.g. a gain above its cap) and a run that carries on records a noise-free bench as if
        # it were the weak path (2026-10-01, the gain-24/36 calibrations).
        for _ in range(40):
            if self.alive():
                return self
            time.sleep(0.5)
        self.__exit__(None, None, None)
        raise SystemExit("HackRF interferer is not transmitting -- refusing to measure without "
                         f"its noise; see {self.log}")

    @staticmethod
    def alive() -> bool:
        return subprocess.run(["pgrep", "-x", "hackrf_transfer"], capture_output=True).returncode == 0

    def __exit__(self, *exc):
        self._stop.set()
        p = getattr(self, "p", None)
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
        subprocess.run(["pkill", "-TERM", "-x", "hackrf_transfer"], capture_output=True)


def main(env=os.environ) -> int:
    pairs = parse_pairs(env.get("PAIRS", "6:p9-L384,7:7-L96,8:8-L48,9:9-L48"))
    steps = [float(s) for s in env.get("DRIVE_STEPS_DB", "0,-3,-6").split(",")]
    repeats = int(env.get("REPEATS", "4"))
    peak0 = float(env.get("PEAK") or env.get("TX_PEAK_IC7300") or 0.0585)
    dry = env.get("DRY", "1") == "1"
    out = Path(env.get("OUTDIR") or Path.home() / "fractor-bench-data" /
               f"preamble_ab_{datetime.date.today():%Y-%m-%d}")
    sched = schedule(pairs, steps, repeats)
    keys = sorted({k for p in pairs for k in p})
    air = {k: render(k, 0)[0].size / FS for k in keys}
    total = sum(air[k] + 8.0 for *_, k in sched)          # + recorder start, pads, rsync
    print(f"{len(sched)} captures, ~{total / 60:.0f} min keyed+overhead; airtime per key: "
          + ", ".join(f"{k} {air[k]:.1f}s" for k in keys))
    if dry:
        print("DRY=1 -- nothing keyed. Set DRY=0 to run.")
        return 0

    from bench_rigs import Rig, keyed_remote_capture
    tx, rx = Rig(env.get("TX", "ic7300")), Rig(env.get("RX", "ftx1f"))
    if not rx.remote:
        raise SystemExit(f"RX {rx.name} must be REMOTE_{rx.name.upper()} (keyed_remote_capture)")
    out.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO,
                            capture_output=True, text=True).stdout.strip()
    rows = []
    ctx = HackRF(int(env.get("HACKRF_GAIN", "12")), out / "hackrf.log") if env.get("HACKRF") == "1" else None
    try:
        if ctx:
            ctx.__enter__()
        for n, (si, db, rep, key) in enumerate(sched):
            if ctx and not ctx.alive():
                raise SystemExit("HackRF interferer stopped mid-run -- aborting")
            idx = 1000 * si + rep
            sig, bits, link = render(key, idx)
            peak = peak0 * 10 ** (db / 20.0)
            sig = sig / max(np.max(np.abs(sig)), 1e-12) * peak
            stem = str(out / f"{key}_s{si}_r{rep}")
            t0 = time.time()
            cap = keyed_remote_capture(tx, rx, sig, stem)
            d = decode(link, cap, bits)
            d_ts = decode(render(key, idx)[2], cap, bits, timing_search=True)
            row = {"n": n, "key": key, "step_db": db, "repeat": rep, "index": idx, "peak": peak,
                   "airtime_s": sig.size / FS, "t": t0, "commit": commit, **d,
                   "ok_timing_search": d_ts["ok"], "snr4k_inburst_ts": d_ts["snr4k_inburst_db"]}
            rows.append(row)
            (Path(stem + ".json")).write_text(json.dumps(row))
            print(f"[{n + 1}/{len(sched)}] {key:>9} step {db:+.0f} dB rep {rep}: "
                  f"{'OK ' if d['ok'] else 'miss'} (timing search {'OK' if d_ts['ok'] else 'miss'})  "
                  f"in-burst {np.nanmax([d['snr4k_inburst_db'], d_ts['snr4k_inburst_db']]):+.1f} dB", flush=True)
    finally:
        if ctx:
            ctx.__exit__(None, None, None)
        (out / "summary.json").write_text(json.dumps(rows))
    print("\nkey        step   decoded  (timing search)   median in-burst SNR@4k")
    for db in steps:
        for key in keys:
            rr = [r for r in rows if r["key"] == key and r["step_db"] == db]
            if rr:
                s = [np.nanmax([r["snr4k_inburst_db"], r["snr4k_inburst_ts"]]) for r in rr
                     if r["ok"] or r["ok_timing_search"]]
                print(f"{key:>9} {db:+5.0f}   {sum(r['ok'] for r in rr)}/{len(rr)}   "
                      f"({sum(r['ok_timing_search'] for r in rr)}/{len(rr)})   "
                      f"{np.median(s) if s else float('nan'):+.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
