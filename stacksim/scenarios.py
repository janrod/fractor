"""SNR schedules for the stack-sim medium: static, scripted, replayed from real paths, or a matched wander.

`docs/reference/prd_stack_sim_2026-11-08.md` §4. A spec string becomes ``f(t_s) -> SNR@4k dB``:

* ``"12"`` — static.
* ``"0:12,120:-6,600:-6,620:12"`` — scripted knots, linear between them, held flat outside.
* ``"trace:newzealand_9212km@2026-11-07"`` (``:offset=600``, ``:speed=1``, ``:shift=0``) — a real path replayed
  from `scripts/stacksim/path_dynamics.py`'s library (`real-HF` readings, decoded in-burst SNR at 100 W),
  linear between readings. ``speed`` > 1 compresses time (a run that says so is not a real-time replay).
* ``"ou:mean=4,sigma=4,tau=210,seed=1"`` — an Ornstein–Uhlenbeck wander, the shape the corpus measured on
  2026-11-08 (σ ≈ 4 dB, decorrelating in ≈ 3–4 min), on a 1 s grid, reproducible by its seed.

Between real readings the wander's ≈ 1 dB jitter (the estimator plus fast fading, same-rung repeats under a
minute apart) is not replayed: the medium schedules the path, and the station's own estimate adds its own.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import numpy as np

_REPO = Path(__file__).resolve().parents[1]
LIBRARY = _REPO / "results" / "stacksim" / "paths" / "library.json"
#: The wander's grid and horizon: long enough for any session cap the master allows.
OU_STEP_S = 1.0
OU_HORIZON_S = 6 * 3600.0


def _kv(parts: list[str]) -> dict[str, str]:
    return dict(p.split("=", 1) for p in parts if "=" in p)


def knots(spec: str) -> Callable[[float], float]:
    pts = [(0.0, float(spec))] if ":" not in spec else [
        (float(a), float(b)) for a, b in (p.split(":") for p in spec.split(","))]
    ts, vs = np.array([p[0] for p in pts]), np.array([p[1] for p in pts])
    return lambda t: float(np.interp(float(t), ts, vs))


def trace(name: str, *, offset: float = 0.0, speed: float = 1.0, shift: float = 0.0,
          library: Path = LIBRARY) -> Callable[[float], float]:
    receiver, _, day = name.partition("@")
    lib = json.loads(Path(library).read_text())
    hits = [e for e in lib if e["receiver"] == receiver and (not day or e["day"] == day)]
    if len(hits) != 1:
        raise ValueError(f"trace {name!r}: {len(hits)} library entries match; name receiver@day")
    tr = np.asarray(hits[0]["trace"], dtype=float)
    ts, vs = tr[:, 0], tr[:, 1] + float(shift)
    return lambda t: float(np.interp(float(offset) + float(speed) * float(t), ts, vs))


def ou(mean: float, sigma: float, tau: float, seed: int = 0) -> Callable[[float], float]:
    """Exact discretisation: x[n+1] = mean + (x[n] - mean)·a + sigma·sqrt(1 - a²)·N(0, 1), a = exp(-step/tau)."""
    rng = np.random.default_rng(seed)
    n = int(OU_HORIZON_S / OU_STEP_S) + 1
    a = float(np.exp(-OU_STEP_S / float(tau)))
    x = np.empty(n)
    x[0] = mean + sigma * rng.standard_normal()
    noise = sigma * np.sqrt(1.0 - a * a) * rng.standard_normal(n - 1)
    for i in range(1, n):
        x[i] = mean + (x[i - 1] - mean) * a + noise[i - 1]
    grid = np.arange(n) * OU_STEP_S
    return lambda t: float(np.interp(float(t), grid, x))


def parse(spec: str) -> Callable[[float], float]:
    kind, _, rest = spec.partition(":")
    if kind == "trace":
        parts = rest.split(":")
        kw = _kv(parts[1:])
        return trace(parts[0], offset=float(kw.get("offset", 0)), speed=float(kw.get("speed", 1)),
                     shift=float(kw.get("shift", 0)))
    if kind == "ou":
        kw = _kv(rest.split(","))
        return ou(float(kw.get("mean", 0)), float(kw.get("sigma", 4)), float(kw.get("tau", 210)),
                  int(kw.get("seed", 0)))
    return knots(spec)
