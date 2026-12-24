#!/usr/bin/env python3
"""Validate the coarse-acquisition energy-gate fix before it ships -- every coherent rung,
five channels, impulsive noise, near-silent windows -- paired block for block against the
legacy detector, with the falsifiers written before the sweep ran.

Why
---
`chain_surface_aligned_2026-09-27.md` part B found that `modem.acquisition.estimate_cfo_timing`'s
energy gate flips to its max-relative branch (`0.5 * max(R)`) on any mostly-quiet listen window
from ~+12 dB@4k up, and that a fade dip then zeros the preamble and the argmax lands in the
payload: 20-40% of rung-8 frames grossly mis-acquired on `ccir_moderate` from +12 dB, none on
AWGN. Its counterfactual (`k * median(R)`, k 4..8) was measured on ONE rung, two channels, three
SNRs, 48 frames, and the owner approved the fix CONDITIONALLY on validation across the ladder,
`poor`/flutter, impulsive noise and a real capture (`docs/devlog.md` "Owner gates taken
2026-09-27").

The fix that ships is NOT that counterfactual. Written up in `energy_gate_bar`: a median-
relative bar assumes the window is mostly noise (a tightly-cut capture window, 95% signal, has
its median AT the signal level and `k >= 1` zeros the whole trace), and at the low end a
floor-level preamble is only `1 + SNR_mf` times the floor (2.5x at rung 3's own 0 dB@4k floor),
so `k = 4` gates the anchor where a session opens. The candidate this harness validated is
peak-relative, `ENERGY_GATE_FLOOR_FRAC * max(R)` (`acq_gate="peak"`); leg `eps` picked the
fraction and the other legs validated it. At 0.02 it did NOT land (two falsifiers fired on
three short-frame blocks of ~23 000; `acq_gate_validation_2026-09-27.md`); re-run at 0.05 on
the same falsifiers, grids and seeds (`--eps 0.05`, `acq_gate_validation_2026-09-28.md`) none
fired, and 0.05 is the shipped default since 2026-09-28.

Arms (all `RungLink` constructor arguments -- receiver-only, byte-identical audio per block)
------------------------------------------------------------------------------------------
  L   legacy receiver: `tap_lead_max=0, acq_gate="legacy"` -- the pre-2026-09-27 shipped
      receiver; reproduces the published chain column cell for cell (V0).
  G   the peak-relative energy gate ALONE: `tap_lead_max=0, acq_gate="peak"` (isolates the fix).
  F   the fallback alignment on the legacy gate (`acq_gate="legacy"` on the ladder default) --
      the receiver shipped between the two gates; reproduces `arq/fer_surface_chain_aligned.py`'s
      FER_SURFACE_CHAIN_ALIGNED (V0).
  C   `acq_gate="peak"` on the ladder default: gate fix + alignment -- the bare `RungLink`
      since 2026-09-28.
`--eps` / `--gate` re-point G and C (the candidate arms) for a re-run; `--arms` runs a subset
of a leg's arms against reference records already in `--out`; `--snr` / `--channels` subset
the grid (never a new point or seed). Leg `eps` adds G/C variants at several
`ENERGY_GATE_FLOOR_FRAC` values (set per arm in the worker).

Falsifiers, written before the sweep ran (any one firing = the gate fix does NOT land; the
alignment default lands alone)
--------------------------------------------------------------------------------------------
  V0  reproduction. Arm L at 256 blocks reproduces `FER_SURFACE_CHAIN_LEGACY` (the published
      chain column) to the emitter's 4-decimal rounding on every F0 cell; arm F at 256 blocks
      reproduces `FER_SURFACE_CHAIN_ALIGNED` the same way.
  V1  fading, no loss. Over rungs 0-8 x {good, moderate, poor, flutter} x the validation grid,
      G never loses to L in any cell at exact McNemar p < 0.05, and pooled per (rung, channel)
      G's losses <= its wins. The same for C against F.
  V2  AWGN untouched. G vs L on AWGN: ZERO blocks lost at any SNR >= +8 dB on every rung (above
      every coherent rung's AWGN knee the two must be block-identical), and no cell lost at
      p < 0.05 below it. The same for C against F.
  V3  the gain is there. C on rung 3 `moderate` reads FER <= 0.10 at every validation-grid SNR
      from +10 dB up (the counterfactual read 0.062/0.000/0.000 at +12/+20/+26 on 48 frames),
      and on every rung C's pooled +18..+26 `moderate` FER is <= F's.
  V4  impulsive noise -- the case the median branch was written for. Under QRN crashes (5 ms,
      3 per second, +30 dB over the noise floor, and +40 dB at rung 3) on {awgn, moderate}: no
      cell where G loses to L at p < 0.05, pooled losses <= wins; and the acquisition unit
      tests' static-crash cases pass with the new bar.
  V5  near-silent windows -- the case the max branch was written for. Rungs 0 and 3, a burst at
      a random offset in a window whose floor is -40/-60/-80 dB below the signal, and digital
      silence: G's coarse frame start lands on the preamble plateau on every block where L's
      does, and decodes on every block L decodes.
  V6  real captures (`redecode_coherent_captures.py`): zero frames lost by G against L and by
      C against F on the 2026-09-27 coherent sky sessions and the 2026-09-23 coherent sessions.

Evidence class: `passband-sim` for every leg here; V6 is `real-HF` and lives in the redecode.

    python scripts/run_acq_gate_validation.py --leg eps
    python scripts/run_acq_gate_validation.py --leg ladder --jobs 3
    python scripts/run_acq_gate_validation.py --leg qrn
    python scripts/run_acq_gate_validation.py --leg silence
    python scripts/run_acq_gate_validation.py --leg f0
    python scripts/run_acq_gate_validation.py --report
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import multiprocessing as mp
import os
import sys
import time
from functools import partial
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402

DEFAULT_OUT = _REPO / "results" / "acq_gate_validation.jsonl"
#: Since the 2026-09-28 landing the bare `RungLink` IS arm C (peak gate + fallback alignment),
#: so the reference arms name the legacy gate explicitly and keep their 2026-09-27 meaning.
#: Owner gate 11 the same day moved the bare rung again (the `opt3` front end,
#: `rung8_flutter_floor_2026-09-28.md`), so every arm here -- C included, which this document
#: validated BEFORE that gate -- names the pre-opt3 front end explicitly (`arq.phy.RX_BEFORE_OPT3`).
_PRE11 = {"tap_lead_fallback_all": False, "fine_timing_ref": "preamble"}
ARMS: dict[str, dict] = {
    "L": {"tap_lead_max": 0, "acq_gate": "legacy", **_PRE11},
    "G": {"tap_lead_max": 0, "acq_gate": "peak", **_PRE11},
    "F": {"acq_gate": "legacy", **_PRE11},
    "C": {"acq_gate": "peak", **_PRE11},
}
#: Leg `eps`: the peak-relative fraction swept, gate-only (G) and shipped (C) variants.
EPS_GRID: tuple[float, ...] = (0.005, 0.01, 0.02, 0.05)
LADDER_GRID: tuple[float, ...] = (-2.0, 2.0, 6.0, 10.0, 14.0, 18.0, 22.0, 26.0)
LADDER_CHANNELS: tuple[str, ...] = ("moderate", "good", "poor", "flutter", "awgn")
COHERENT_RUNGS: tuple[int, ...] = tuple(range(9))
#: Leg `qrn`: crash level over the NOISE floor (dB), crash length and density.
QRN_OVER_FLOOR_DB: tuple[float, ...] = (30.0,)
QRN_OVER_FLOOR_RUNG8_DB: tuple[float, ...] = (30.0, 40.0)
QRN_CRASH_S = 0.005
QRN_PER_S = 3.0
QRN_GRID: tuple[float, ...] = (0.0, 6.0, 12.0, 20.0, 26.0)
#: Leg `silence`: the floor below the signal, dB (None = digital silence).
SILENCE_FLOORS: tuple[float | None, ...] = (40.0, 60.0, 80.0, None)
#: Leg `f0`: the reproduction cells, at the published 256 blocks.
F0_CELLS: tuple[tuple[int, str, float], ...] = (
    (8, "moderate", 8.0), (8, "moderate", 20.0), (8, "moderate", 26.0),
    (0, "moderate", 20.0), (4, "moderate", 12.0), (4, "awgn", 4.0), (2, "awgn", 2.0),
    (8, "good", 20.0),
)

_MOD: dict = {}
_LINKS: dict = {}


def _load(name: str, rel: str):
    if name not in _MOD:
        spec = importlib.util.spec_from_file_location(name, _REPO / rel)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        _MOD[name] = mod
    return _MOD[name]


def chain_mod():
    return _load("_stc_v", "scripts/run_surface_through_chain.py")


def genie_mod():
    return _load("_genie_v", "scripts/run_shipped_genie_ladder.py")


CANDIDATE_ARMS: tuple[str, ...] = ("G", "C")


def link_for(arm: str, rung: int, gate: str | None = None):
    """The arm's `RungLink`; ``gate`` overrides the rule of the CANDIDATE arms only (G and C)
    so the reference arms L/F stay the legacy receiver whatever is under test."""
    from arq.phy import RungLink
    key = (arm, rung, gate)
    if key not in _LINKS:
        kw = dict(ARMS[arm])
        if gate is not None and arm in CANDIDATE_ARMS:
            kw["acq_gate"] = gate
        _LINKS[key] = RungLink(rung, **kw)
    return _LINKS[key]


class _floor_frac:
    """Run a decode at a specific `ENERGY_GATE_FLOOR_FRAC` (leg `eps` only)."""
    def __init__(self, eps: float | None):
        self.eps = eps

    def __enter__(self):
        import modem.acquisition as acq
        self._orig = acq.ENERGY_GATE_FLOOR_FRAC
        if self.eps is not None:
            acq.ENERGY_GATE_FLOOR_FRAC = float(self.eps)
        return self

    def __exit__(self, *a):
        import modem.acquisition as acq
        acq.ENERGY_GATE_FLOOR_FRAC = self._orig


def _rx(link, noisy: np.ndarray, bits: np.ndarray, true_start: int | None = None):
    """(decoded?, coarse-vs-true frame-start error in symbols or None, lead, fallback_used)."""
    rx, info = link.receive_burst(noisy, 1)
    r = rx[0] if rx else None
    ok = int(info is not None and r is not None and r.bits is not None
             and np.array_equal(np.asarray(r.bits, dtype=int)[:bits.size], bits))
    err = None
    if true_start is not None and info is not None:
        err = float((info.frame_start - true_start) / link.ota.pm.sps)
    turbo = link.ota.turbo
    return ok, err, int(getattr(turbo, "_tap_lead_chosen", 0)), int(bool(getattr(turbo, "_tap_lead_fallback_used", False)))


# ----------------------------------------------------------------------------------------- #
# Block builders: the chain harness's own, a QRN overlay on it, and a near-silent window
# ----------------------------------------------------------------------------------------- #
def chain_audio_qrn(link, channel: str, snr: float, b: int, over_floor_db: float):
    """`run_surface_through_chain.chain_audio` with a Poisson train of static crashes composed
    on the faded, dialled frame before the AWGN: `channel_sim.profiles.qrn_impulses`, 5 ms
    crashes at `QRN_PER_S`, each `over_floor_db` above the NOISE floor -- i.e. `c_over_s_db =
    over_floor_db - snr` relative to the signal, so the crash level is fixed against the floor
    across the SNR grid. Same seed scheme, so blocks pair with the plain chain blocks."""
    from channel_sim.profiles import compose, dial_offset_hz, make_profile, qrn_impulses
    stc = chain_mod()
    fs = float(link.fs)
    prof = stc.CHANNEL_PROFILE[channel]
    seed = stc._seed(snr, b)
    rng = np.random.default_rng(seed)
    bits = rng.integers(0, 2, link.k)
    tx = link.transmit_burst([bits])
    p_tx = tx_power(tx)
    overlays = [partial(dial_offset_hz, fs=fs, offset_hz=stc.CFO_HZ)]
    if prof is None:
        base = lambda x: x  # noqa: E731
    else:
        base = make_profile(prof, fs, snr4k_db=None, seed=seed, single_shot=True)
    faded = compose(base, *overlays)(tx)
    win_n = int(round(stc.WINDOW_X * tx.size))
    lo = int(stc.GUARD_S * fs)
    hi = max(lo + 1, win_n - faded.size - lo)
    off = int(rng.integers(lo, hi))
    window = np.zeros(win_n)
    window[off:off + faded.size] = faded
    # Crashes over the WHOLE window (the floor is everywhere), referenced to the frame's own
    # active power so the level is `over_floor_db - snr` dB relative to the signal.
    crash = qrn_impulses(lambda x: np.zeros_like(x), fs, crash_len_s=QRN_CRASH_S,
                         density_per_s=QRN_PER_S, c_over_s_db=float(over_floor_db - snr),
                         seed=seed + 7)
    window = window + crash(np.concatenate([tx, np.zeros(win_n - tx.size)]))
    noisy, _ = add_snr4k_noise(window, p_tx, float(snr), fs, rng=rng)
    return bits, noisy.astype(np.float32), off


def silent_audio(link, floor_db: float | None, b: int):
    """A burst at a random offset in a window whose only 'noise' is a white floor `floor_db`
    below the frame's active power (None = digital silence). The 8 Hz dial rides as usual."""
    from channel_sim.profiles import dial_offset_hz
    stc = chain_mod()
    fs = float(link.fs)
    rng = np.random.default_rng(stc._seed(99.0, b) + (0 if floor_db is None else int(floor_db)))
    bits = rng.integers(0, 2, link.k)
    tx = link.transmit_burst([bits])
    faded = partial(dial_offset_hz, fs=fs, offset_hz=stc.CFO_HZ)(lambda x: x)(tx)
    win_n = int(round(stc.WINDOW_X * tx.size))
    lo = int(stc.GUARD_S * fs)
    off = int(rng.integers(lo, max(lo + 1, win_n - faded.size - lo)))
    w = np.zeros(win_n)
    w[off:off + faded.size] = faded
    if floor_db is not None:
        w = w + math.sqrt(tx_power(tx)) * 10 ** (-floor_db / 20.0) * rng.standard_normal(win_n)
    return bits, w.astype(np.float32), off


def true_start(link, off: int) -> int:
    lead_n = int(round(link.LEAD_SILENCE_S * link.fs))
    return int(genie_mod().true_frame_start(link.ota, off + lead_n))


# ----------------------------------------------------------------------------------------- #
# Tasks (one cell, every arm on the same audio)
# ----------------------------------------------------------------------------------------- #
def _task(t: dict) -> list[dict]:
    leg, rung, channel, snr, blocks = t["leg"], t["rung"], t["channel"], t["snr"], t["blocks"]
    arms = [tuple(a) + (None,) * (4 - len(a)) for a in t["arms"]]  # (label, base, eps, gate)
    t0 = time.process_time()
    links = {(base, gate): link_for(base, rung, gate) for _, base, _, gate in arms}
    out = {lab: {"ok": [], "err": [], "lead": [], "fb": []} for lab, _, _, _ in arms}
    for b in range(blocks):
        link0 = links[(arms[0][1], arms[0][3])]
        if leg == "qrn":
            bits, noisy, off = chain_audio_qrn(link0, channel, snr, b, t["over_floor_db"])
        elif leg == "silence":
            bits, noisy, off = silent_audio(link0, t["floor_db"], b)
        else:
            bits, noisy, off = chain_mod().chain_audio(link0, channel, snr, b)
        ts = true_start(link0, off)
        for lab, base, eps, gate in arms:
            with _floor_frac(eps):
                ok, err, lead, fb = _rx(links[(base, gate)], noisy, bits, ts)
            out[lab]["ok"].append(ok); out[lab]["err"].append(err)
            out[lab]["lead"].append(lead); out[lab]["fb"].append(fb)
    cpu = time.process_time() - t0
    recs = []
    for lab, base, eps, gate in arms:
        ok = np.asarray(out[lab]["ok"], dtype=bool)
        recs.append({k: v for k, v in t.items() if k != "arms"} | {
            "arm": lab, "base": base, "eps": eps, "gate": gate, "decoded": int(ok.sum()),
            "fer": float(1.0 - ok.mean()), "ok": [int(v) for v in ok], "err_sym": out[lab]["err"],
            "lead": out[lab]["lead"], "fb": out[lab]["fb"], "cpu_s": round(cpu / len(arms), 2),
            "evidence": "passband-sim"})
    return recs


def _key(r: dict) -> tuple:
    return (r["leg"], r["arm"], int(r["rung"]), r["channel"], float(r["snr"]), int(r["blocks"]),
            r.get("over_floor_db"), r.get("floor_db"))


def load(path: Path) -> dict[tuple, dict]:
    out: dict[tuple, dict] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                out[_key(r)] = r
    return out


def plan(leg: str, blocks: int | None, rungs: list[int] | None, *, eps: float | None = None,
         gate: str | None = None, arms_only: list[str] | None = None,
         snrs: list[float] | None = None, channels: list[str] | None = None) -> list[dict]:
    """The leg's tasks. ``eps`` / ``gate`` re-point the CANDIDATE arms (G and C) at another
    `ENERGY_GATE_FLOOR_FRAC` / `acq_gate` rule for a re-run of the same falsifiers on the same
    grid and seeds (the 2026-09-28 re-run at eps 0.05 and with the ``cs`` metric); L and F are
    never touched. ``arms_only`` / ``snrs`` / ``channels`` SUBSET the plan (a re-run that
    reuses the reference arms' records, or the cells around a lost block first) and never
    change a cell's seed or grid point."""
    rungs = list(rungs or COHERENT_RUNGS)
    tasks = []
    cand = lambda lab: (lab, lab, eps, gate)  # noqa: E731  -- a candidate arm at the CLI rule
    ref = lambda lab: (lab, lab, None, None)  # noqa: E731  -- a reference arm, never re-pointed
    if leg == "eps":
        arms = [ref("L")] + [(f"G{e:g}", "G", e, gate) for e in EPS_GRID] + [(f"C{e:g}", "C", e, gate) for e in EPS_GRID]
        cells = [("moderate", 20.0), ("moderate", 26.0), ("moderate", 12.0), ("good", 26.0),
                 ("poor", 26.0), ("awgn", 26.0), ("awgn", 32.0), ("awgn", 40.0)]
        for r in (rungs if rungs != list(COHERENT_RUNGS) else [0, 4, 8]):
            for ch, s in cells:
                tasks.append({"leg": leg, "rung": r, "channel": ch, "snr": s, "blocks": blocks or 48, "arms": arms})
    elif leg == "ladder":
        arms = [ref("L"), cand("G"), ref("F"), cand("C")]
        for ch in LADDER_CHANNELS:
            for r in rungs:
                for s in LADDER_GRID:
                    tasks.append({"leg": leg, "rung": r, "channel": ch, "snr": s, "blocks": blocks or 64, "arms": arms})
    elif leg == "qrn":
        arms = [ref("L"), cand("G"), ref("F"), cand("C")]
        for r in (rungs if rungs != list(COHERENT_RUNGS) else [0, 4, 8]):
            for lvl in (QRN_OVER_FLOOR_RUNG8_DB if r == 8 else QRN_OVER_FLOOR_DB):
                for ch in ("awgn", "moderate"):
                    for s in QRN_GRID:
                        tasks.append({"leg": leg, "rung": r, "channel": ch, "snr": s, "blocks": blocks or 64,
                                      "over_floor_db": lvl, "arms": arms})
    elif leg == "silence":
        # The eps variants ride here too: the near-silent window is where the fraction's
        # margin over the keying-edge cell is decided (leg `eps` covers the fading side).
        arms = [ref("L"), cand("G"), cand("C")] + \
               [(f"G{e:g}", "G", e, gate) for e in (0.01, 0.03, 0.05)]
        for r in (rungs if rungs != list(COHERENT_RUNGS) else [0, 8]):
            for fl in SILENCE_FLOORS:
                tasks.append({"leg": leg, "rung": r, "channel": "silence", "snr": 99.0, "blocks": blocks or 24,
                              "floor_db": fl, "arms": arms})
    elif leg == "f0":
        arms = [ref("L"), ref("F")]
        for r, ch, s in F0_CELLS:
            tasks.append({"leg": leg, "rung": r, "channel": ch, "snr": s, "blocks": blocks or 256, "arms": arms})
    else:
        raise ValueError(leg)
    if snrs is not None:
        tasks = [t for t in tasks if float(t["snr"]) in {float(s) for s in snrs}]
    if channels is not None:
        tasks = [t for t in tasks if t["channel"] in set(channels)]
    if arms_only is not None:
        keep = set(arms_only)
        for t in tasks:
            t["arms"] = [a for a in t["arms"] if a[0] in keep]
        tasks = [t for t in tasks if t["arms"]]
    return tasks


# ----------------------------------------------------------------------------------------- #
# Report and the falsifier verdicts
# ----------------------------------------------------------------------------------------- #
def mcnemar_p(win: int, lose: int) -> float:
    from scipy.stats import binomtest
    n = win + lose
    return 1.0 if n == 0 else float(binomtest(min(win, lose), n, 0.5).pvalue)


def paired(a: dict | None, b: dict | None) -> tuple[int, int]:
    if a is None or b is None:
        return (0, 0)
    oa, ob = np.asarray(a["ok"], dtype=bool), np.asarray(b["ok"], dtype=bool)
    return int(np.sum(oa & ~ob)), int(np.sum(~oa & ob))


def _cells(recs, leg):
    cells = {(k[2], k[3], k[4], k[5], k[6], k[7]) for k in recs if k[0] == leg}
    # A None level (digital silence, or no QRN) sorts first.
    return sorted(cells, key=lambda c: (c[0], c[1], c[2], c[3],
                                        -1.0 if c[4] is None else c[4],
                                        -1.0 if c[5] is None else c[5]))


def _get(recs, leg, arm, cell):
    rung, ch, snr, blocks, ofl, fl = cell
    return recs.get((leg, arm, rung, ch, snr, blocks, ofl, fl))


def report_pairs(recs, leg, arm, ref, title, awgn_zero_from: float | None = None) -> dict:
    """Per-cell FER for `arm` vs `ref`, paired win/lose and McNemar, pooled per (rung, channel);
    returns the falsifier facts: cells lost at p<0.05, pooled (rung, channel) with lose > win,
    and blocks lost on AWGN at/above `awgn_zero_from`."""
    cells = _cells(recs, leg)
    print(f"\n=== {title}: {arm} vs {ref} ===")
    print(f"{'rung':>4} {'chan':>8} {'SNR':>5} {'lvl':>5} {'n':>4} {ref:>7} {arm:>7} {'w/l':>7} {'p':>8}")
    lost_cells, pooled, awgn_lost = [], {}, 0
    for cell in cells:
        ra, rr = _get(recs, leg, arm, cell), _get(recs, leg, ref, cell)
        if ra is None or rr is None:
            continue
        w, l = paired(ra, rr)
        p = mcnemar_p(w, l)
        rung, ch, snr, blocks, ofl, fl = cell
        lvl = ofl if ofl is not None else (fl if fl is not None else "")
        flag = ""
        if l > w and p < 0.05:
            lost_cells.append(cell); flag = "  <-- LOSES"
        if ch == "awgn" and awgn_zero_from is not None and snr >= awgn_zero_from and l > 0:
            awgn_lost += l; flag += "  <-- AWGN block lost"
        key = (rung, ch)
        pw, pl = pooled.get(key, (0, 0)); pooled[key] = (pw + w, pl + l)
        print(f"{rung:>4} {ch:>8} {snr:>+5.0f} {str(lvl):>5} {blocks:>4} {rr['fer']:>7.3f} {ra['fer']:>7.3f} "
              f"{f'{w}/{l}':>7} {p:>8.2g}{flag}")
    print(f"  pooled per (rung, channel) {arm} vs {ref} win/lose: " + "  ".join(
        f"r{k[0]}/{k[1][:3]} {v[0]}/{v[1]}{'!' if v[1] > v[0] else ''}" for k, v in sorted(pooled.items())))
    bad_pooled = [k for k, v in pooled.items() if v[1] > v[0]]
    return {"lost_cells": lost_cells, "bad_pooled": bad_pooled, "awgn_blocks_lost": awgn_lost,
            "pooled": {f"{k[0]}/{k[1]}": v for k, v in pooled.items()}}


def report(recs: dict[tuple, dict]) -> dict:
    verdict: dict = {}
    legs = {k[0] for k in recs}
    if "eps" in legs:
        cells = _cells(recs, "eps")
        arms = sorted({k[1] for k in recs if k[0] == "eps"}, key=lambda a: (a[0], float(a[1:] or 0)))
        print("\n=== leg eps: FER per arm (gross mis-acquisitions |err| > 20 sym in brackets) ===")
        print(f"{'rung':>4} {'chan':>8} {'SNR':>5} {'n':>4} " + " ".join(f"{a:>11}" for a in arms))
        for cell in cells:
            row = []
            for a in arms:
                r = _get(recs, "eps", a, cell)
                if r is None:
                    row.append(f"{'--':>11}"); continue
                gross = sum(1 for e in r["err_sym"] if e is None or abs(e) > 20)
                row.append(f"{r['fer']:.3f}({gross:>2})".rjust(11))
            print(f"{cell[0]:>4} {cell[1]:>8} {cell[2]:>+5.0f} {cell[3]:>4} " + " ".join(row))
        # paired vs L per eps, pooled over all cells
        print("  pooled over all eps cells, arm vs L win/lose (p):")
        for a in arms:
            if a == "L":
                continue
            w = l = 0
            for cell in cells:
                cw, cl = paired(_get(recs, "eps", a, cell), _get(recs, "eps", "L", cell)); w += cw; l += cl
            print(f"    {a:>7}: {w}/{l}  p={mcnemar_p(w, l):.2g}")
    if "ladder" in legs:
        v1 = report_pairs(recs, "ladder", "G", "L", "V1/V2 ladder: gate alone", awgn_zero_from=8.0)
        v1c = report_pairs(recs, "ladder", "C", "F", "V1/V2 ladder: shipped vs aligned-legacy", awgn_zero_from=8.0)
        fading = lambda cells: [c for c in cells if c[1] != "awgn"]  # noqa: E731
        awgn_sig = lambda cells: [c for c in cells if c[1] == "awgn"]  # noqa: E731
        verdict["V1"] = {"G_vs_L_lost_cells_fading": fading(v1["lost_cells"]),
                         "G_vs_L_bad_pooled": [k for k in v1["bad_pooled"] if k[1] != "awgn"],
                         "C_vs_F_lost_cells_fading": fading(v1c["lost_cells"]),
                         "C_vs_F_bad_pooled": [k for k in v1c["bad_pooled"] if k[1] != "awgn"]}
        verdict["V2"] = {"G_vs_L_awgn_blocks_lost_ge8": v1["awgn_blocks_lost"],
                         "G_vs_L_awgn_lost_cells": awgn_sig(v1["lost_cells"]),
                         "C_vs_F_awgn_blocks_lost_ge8": v1c["awgn_blocks_lost"],
                         "C_vs_F_awgn_lost_cells": awgn_sig(v1c["lost_cells"])}
        # V3: rung 3 moderate C <= 0.10 from +10 up; per-rung pooled +18..+26 moderate C <= F.
        r8 = [(c, _get(recs, "ladder", "C", c)) for c in _cells(recs, "ladder")
              if c[0] == 8 and c[1] == "moderate" and c[2] >= 10.0]
        above = [(c[2], r["fer"]) for c, r in r8 if r is not None and r["fer"] > 0.10]
        worse = []
        for rung in COHERENT_RUNGS:
            cf = [_get(recs, "ladder", "C", c) for c in _cells(recs, "ladder") if c[0] == rung and c[1] == "moderate" and c[2] >= 18.0]
            ff = [_get(recs, "ladder", "F", c) for c in _cells(recs, "ladder") if c[0] == rung and c[1] == "moderate" and c[2] >= 18.0]
            if cf and all(cf) and all(ff):
                fc = sum(r["blocks"] - r["decoded"] for r in cf) / sum(r["blocks"] for r in cf)
                fff = sum(r["blocks"] - r["decoded"] for r in ff) / sum(r["blocks"] for r in ff)
                if fc > fff:
                    worse.append((rung, round(fc, 4), round(fff, 4)))
        verdict["V3"] = {"rung8_moderate_C_above_0.10_from_+10": above, "rungs_C_worse_than_F_pooled_18_26": worse}
        # The headline table: first FER <= 0.10 per rung per channel per arm.
        print("\n=== ladder: first validation-grid SNR with FER <= 0.10, per arm (L / G / F / C) ===")
        for ch in LADDER_CHANNELS:
            line = f"  {ch:>8}: "
            for rung in COHERENT_RUNGS:
                parts = []
                for a in ("L", "G", "F", "C"):
                    first = None
                    for s in LADDER_GRID:
                        r = _get(recs, "ladder", a, (rung, ch, s, 64, None, None))
                        if r is not None and r["fer"] <= 0.10:
                            first = s; break
                    parts.append("nev" if first is None else f"{first:+.0f}")
                line += f"r{rung}[{'/'.join(parts)}] "
            print(line)
    if "qrn" in legs:
        v4 = report_pairs(recs, "qrn", "G", "L", "V4 impulsive: gate alone")
        v4c = report_pairs(recs, "qrn", "C", "F", "V4 impulsive: shipped vs aligned-legacy")
        verdict["V4"] = {"G_vs_L_lost_cells": v4["lost_cells"], "G_vs_L_bad_pooled": v4["bad_pooled"],
                         "C_vs_F_lost_cells": v4c["lost_cells"], "C_vs_F_bad_pooled": v4c["bad_pooled"]}
    if "silence" in legs:
        print("\n=== V5 near-silent windows: decodes and coarse frame-start error (symbols) per arm ===")
        bad = []
        for cell in _cells(recs, "silence"):
            rl, rg, rc = (_get(recs, "silence", a, cell) for a in ("L", "G", "C"))
            if rl is None or rg is None:
                continue
            def stat(r):
                errs = [e for e in r["err_sym"] if e is not None]
                on = sum(1 for e in errs if -1.0 <= e <= 17.0)   # the ls=16-symbol plateau
                return f"dec {r['decoded']}/{r['blocks']} plateau {on}/{len(errs)} err med {np.median(errs) if errs else float('nan'):+.1f}"
            fl = "silence" if cell[5] is None else f"-{cell[5]:.0f} dB"
            print(f"  rung {cell[0]} floor {fl:>8}: L {stat(rl)} | G {stat(rg)}" + (f" | C {stat(rc)}" if rc else ""))
            for i, (el, eg) in enumerate(zip(rl["err_sym"], rg["err_sym"])):
                l_on = el is not None and -1.0 <= el <= 17.0
                g_on = eg is not None and -1.0 <= eg <= 17.0
                if l_on and not g_on:
                    bad.append((cell[0], cell[5], i, el, eg))
            lost = sum(1 for a, b in zip(rl["ok"], rg["ok"]) if a and not b)
            if lost:
                bad.append((cell[0], cell[5], "decodes lost", lost))
        verdict["V5"] = {"G_off_plateau_where_L_on_or_decodes_lost": bad}
    if "f0" in legs:
        stc = chain_mod()
        print("\n=== V0 reproduction at 256 blocks ===")
        bad = []
        try:
            import arq.fer_surface_chain_aligned as al
        except ImportError:
            al = None
        for cell in _cells(recs, "f0"):
            rung, ch, snr = cell[0], cell[1], cell[2]
            rl, rf = _get(recs, "f0", "L", cell), _get(recs, "f0", "F", cell)
            e_l = stc.emitted_chain_fer(rung, ch, snr, "legacy")
            name = stc.DEFAULT_LADDER[rung].name
            e_f = None
            if al is not None and name in al.FER_SURFACE_CHAIN_ALIGNED and ch in al.FER_SURFACE_CHAIN_ALIGNED[name]:
                e_f = float(al.FER_SURFACE_CHAIN_ALIGNED[name][ch][al.SNR_GRID_DB.index(snr)])
            okl = e_l is not None and rl is not None and abs(round(rl["fer"], 4) - e_l) <= 5e-5
            okf = e_f is not None and rf is not None and abs(round(rf["fer"], 4) - e_f) <= 5e-5
            print(f"  rung {rung} {ch:>8} {snr:+.0f}: L {rl['fer'] if rl else None} vs published {e_l} {'OK' if okl else 'BAD'}"
                  f" | F {rf['fer'] if rf else None} vs published {e_f} {'OK' if okf else ('n/a' if e_f is None else 'BAD')}")
            if not okl or (e_f is not None and not okf):
                bad.append(cell)
        verdict["V0"] = {"cells_not_reproduced": bad}
    print("\n=== FALSIFIER VERDICTS ===")
    fired = False
    for k, v in verdict.items():
        empties = all((not x) if not isinstance(x, (int, float)) else x == 0 for x in v.values())
        print(f"  {k}: {'holds' if empties else 'FIRES'}  {v}")
        fired |= not empties
    print("  ==> " + ("at least one falsifier FIRED: the gate fix does not land" if fired
                      else "no falsifier fired"))
    return verdict


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--leg", default="ladder", choices=("eps", "ladder", "qrn", "silence", "f0"))
    ap.add_argument("--rungs", default=None, help="comma list; default = the leg's own set")
    ap.add_argument("--blocks", type=int, default=None, help="default = the leg's own count")
    ap.add_argument("--jobs", type=int, default=3, help="worker processes (hard cap 4)")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--eps", type=float, default=None,
                    help="ENERGY_GATE_FLOOR_FRAC for the candidate arms G/C (default: the module's)")
    ap.add_argument("--gate", default=None, choices=("peak", "cs"),
                    help="acq_gate rule for the candidate arms G/C (default: ARMS', i.e. peak)")
    ap.add_argument("--arms", default=None, help="comma list of arm labels to run (default: the leg's)")
    ap.add_argument("--snr", default=None, help="comma list; subset of the leg's grid (never a new point)")
    ap.add_argument("--channels", default=None, help="comma list; subset of the leg's channels")
    ap.add_argument("--report", action="store_true", help="print the tables and verdicts from --out and exit")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    recs = load(out)
    if args.report:
        report(recs)
        return 0
    rungs = None if args.rungs is None else [int(x) for x in args.rungs.split(",")]
    tasks = plan(args.leg, args.blocks, rungs, eps=args.eps, gate=args.gate,
                 arms_only=None if args.arms is None else args.arms.split(","),
                 snrs=None if args.snr is None else [float(x) for x in args.snr.split(",")],
                 channels=None if args.channels is None else args.channels.split(","))
    tasks = [t for t in tasks if any(
        (t["leg"], lab, t["rung"], t["channel"], float(t["snr"]), t["blocks"], t.get("over_floor_db"), t.get("floor_db")) not in recs
        for lab, *_ in t["arms"])]
    # Slow cells first (long frames, many blocks) so the pool's tail is short.
    tasks.sort(key=lambda t: (-t["blocks"], -(t["rung"] in (4, 7, 8)), t["channel"]))
    jobs = min(args.jobs, 4)
    print(f"leg {args.leg}: {len(tasks)} tasks, {len(recs)} cells already in {out}; jobs={jobs}"
          f"; candidate eps={args.eps} gate={args.gate}")
    t0 = time.time()
    with mp.Pool(jobs) as pool, open(out, "a") as fh:
        for i, rs in enumerate(pool.imap_unordered(_task, tasks), 1):
            for r in rs:
                fh.write(json.dumps(r) + "\n")
            fh.flush()
            lvl = rs[0].get("over_floor_db") or rs[0].get("floor_db")
            print(f"[{i}/{len(tasks)} {time.time()-t0:6.0f}s] rung {rs[0]['rung']} {rs[0]['channel']:8s} "
                  f"{rs[0]['snr']:+5.0f} dB {'' if lvl is None else f'lvl {lvl:g} '} "
                  + "  ".join(f"{r['arm']} {r['fer']:.3f}" for r in rs) + f"  cpu {sum(r['cpu_s'] for r in rs):.0f}s",
                  flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
