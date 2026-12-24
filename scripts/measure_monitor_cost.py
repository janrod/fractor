#!/usr/bin/env python3
"""The band display's CPU cost per second of real time (UI review A7). Evidence class: ``sim`` on named hardware.

The operator's band card (``scripts/gui/monitor.py``) follows the station's own capture through the station API: the
station publishes ``audio`` events (48 kHz mono PCM16, base64, :data:`station_api.AUDIO_TAP_PERIOD_S` apart) and the UI
process decodes them and draws everything itself (PRD ui_design_system §2.10a step 4). This script runs the same calls
on the same cadences as the card's timers, without a browser, over synthetic band audio:

* station side, per event: :func:`station_api.audio_event` on 0.2 s of capture;
* UI side, per event: the JSON line parsed, base64 and PCM decoded, :meth:`AudioMonitor._take`;
* UI ``render_tick`` 12 a second: drain into the spectrogram, auto levels, the waterfall image and its JPEG, the
  spectrum series;
* UI ``iq_tick`` 5 a second: the modem's receive front end over 0.5 s (:meth:`AudioMonitor.symbols`), the
  constellation image and its JPEG;
* UI ``analysis_tick`` 2 a second: BW99 over 1 s (:meth:`AudioMonitor.measured_bw_hz`).

It reports CPU seconds per second of real time for each side (``time.process_time``, one BLAS thread, the median of
``--repeats``): 1.0 would be one core fully spent. Timing is a ratio, quoted with its platform (CLAUDE.md).

    python scripts/measure_monitor_cost.py --seconds 30 --repeats 3
"""

from __future__ import annotations

import os
import sys

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import platform  # noqa: E402
import time  # noqa: E402
import types  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_REPO), str(_REPO / "scripts" / "gui"), str(_REPO / "scripts" / "stations")]
try:
    import nicegui  # noqa: F401,E402  -- monitor.py imports ``ui`` at module level; only its builders use it
except ImportError:  # a headless machine without the UI's dependencies: the measured calls never touch ``ui``
    sys.modules["nicegui"] = types.SimpleNamespace(ui=None)

import monitor as mon_mod  # noqa: E402
import spectro as sp  # noqa: E402
from station_api import AUDIO_TAP_PERIOD_S, audio_event  # noqa: E402

FS = mon_mod.FS


def band_audio(seconds: float, seed: int = 1) -> np.ndarray:
    """Receiver noise at about -40 dBFS with a 1500 Hz carrier 20 dB above it: the waterfall has something to draw."""
    rng = np.random.default_rng(seed)
    n = int(seconds * FS)
    t = np.arange(n) / FS
    return (0.01 * rng.standard_normal(n) + 0.1 * np.sin(2 * np.pi * 1500.0 * t)).astype(np.float32)


def one_run(seconds: float, constellation: bool = True) -> tuple[float, float, dict]:
    """(station CPU s, UI CPU s, what was drawn) for ``seconds`` of real time on the card's cadences; without
    ``constellation`` the iq timer draws nothing, as the card does by default since UI review U6."""
    mon = mon_mod.AudioMonitor()
    lut = sp.colormap_lut(mon_mod.WATERFALL_PALETTE)
    audio = band_audio(seconds + 1.0)
    per_event = int(AUDIO_TAP_PERIOD_S * FS)
    # the timers' periods, in seconds: the events, render 1/12, iq 0.2, analysis 0.5
    ticks = sorted([(k * AUDIO_TAP_PERIOD_S, "event") for k in range(int(seconds / AUDIO_TAP_PERIOD_S))]
                   + [(k / 12.0, "render") for k in range(int(seconds * 12))]
                   + ([(k * 0.2, "iq") for k in range(int(seconds / 0.2))] if constellation else [])
                   + [(k * 0.5, "analysis") for k in range(int(seconds / 0.5))])
    station_s = ui_s = 0.0
    ev_i = 0
    drawn = {"waterfalls": 0, "constellations": 0, "bw99": 0}
    for _t, what in ticks:
        if what == "event":
            x = audio[ev_i * per_event:(ev_i + 1) * per_event]
            ev_i += 1
            c0 = time.process_time()
            line = json.dumps({"type": "event", "rec": audio_event(x, FS)}).encode()
            c1 = time.process_time()
            rec = json.loads(line).get("rec") or {}
            import base64  # noqa: PLC0415
            y = np.frombuffer(base64.b64decode(rec["pcm16"]), dtype="<i2").astype(np.float32) / 32768.0
            mon._take(y)
            c2 = time.process_time()
            station_s += c1 - c0
            ui_s += c2 - c1
            continue
        c0 = time.process_time()
        if what == "render":
            if mon.drain() > 0:
                ref, span = sp.auto_levels(mon.sg.buf)
                mon_mod._jpeg_uri(sp.waterfall_image(mon.sg.buf, ref, span, lut))
                drawn["waterfalls"] += 1
                col = mon.sg.last_column
                _ = [[float(f), float(v)] for f, v in zip(mon.sg.freqs[::2], col[::2])]
        elif what == "iq":
            sym = mon.symbols()
            if sym.size:
                mon_mod._jpeg_uri(sp.constellation_image(sym, size=200, lut=lut))
                drawn["constellations"] += 1
        elif what == "analysis":
            drawn["bw99"] += mon.measured_bw_hz() is not None
        ui_s += time.process_time() - c0
    return station_s, ui_s, drawn


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seconds", type=float, default=30.0, help="real time simulated per run")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--json", default=None, help="write the result here")
    ap.add_argument("--no-constellation", action="store_true",
                    help="the card's default since UI review U6: the constellation hidden, its timer idle")
    a = ap.parse_args(argv)
    one_run(2.0)                                   # warm the imports, the FFT plans and the JPEG encoder
    runs = [one_run(a.seconds, not a.no_constellation) for _ in range(a.repeats)]
    st = float(np.median([r[0] for r in runs])) / a.seconds
    ui = float(np.median([r[1] for r in runs])) / a.seconds
    out = {"host": platform.node(), "machine": platform.machine(), "python": platform.python_version(),
           "seconds": a.seconds, "repeats": a.repeats, "constellation": not a.no_constellation, "station_cpu_per_s": round(st, 4), "ui_cpu_per_s": round(ui, 4),
           "runs": [[round(r[0], 3), round(r[1], 3)] for r in runs], "drawn_last_run": runs[-1][2]}
    print(f"{out['host']} ({out['machine']}, Python {out['python']}): station {st:.4f} CPU s per s, "
          f"UI {ui:.4f} CPU s per s ({a.repeats} x {a.seconds:.0f} s, median"
          f"{', constellation hidden' if a.no_constellation else ''}); drawn in one run: {runs[-1][2]}")
    d = runs[-1][2]
    if not (d["waterfalls"] and (d["constellations"] or a.no_constellation) and d["bw99"]):
        print("NOT VALID: a timer drew nothing, so its cost was not measured")
        return 1
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
