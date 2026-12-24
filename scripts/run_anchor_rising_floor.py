#!/usr/bin/env python3
"""Why does rung 3's chain FER RISE with SNR, and which receiver stage removes it?

The question
------------
Through the station chain on `ccir_moderate` the anchor (rung 3, `turbo-bpsk-803bps`,
BPSK r1/2, the rung every session opens on) reads FER 0.20 at +10 dB@4k and **0.42-0.49 at
+16..+26** (`honest_pricing_2026-09-27.md`). A fixed channel-estimate lead of 2 and the
adaptive alignment both take it to ~0.02-0.03 at +8/+10 and then it **climbs back** to
0.19-0.35 above (`chain_surface_aligned_2026-09-27.md`, F3). So there are two mechanisms on
the anchor: the two-symbol late anchor the alignment fixes, and a second one that gets worse
as the noise falls. This harness attributes the second by removing one receiver stage at a
time with a genie, on the chain's OWN frames (same seeds, same window, same 8 Hz dial as
`run_surface_through_chain.py`), so every arm decodes the identical audio and the
counterfactual that flattens the rise names the stage.

Arms (all on one received array per frame; `passband-sim`)
----------------------------------------------------------
Cumulative, in the order the receiver runs, after `run_shipped_genie_ladder.py`:

==================  ================================================================
``shipped``         ``RungLink(8).receive_burst`` -- the deployable's own call.
``mirror``          the same per-frame loop reconstructed from the OTALink stages with
                    nothing changed (selftest: must agree with ``shipped`` frame for frame).
``noise_var``       + the TRUE noise variance handed to the equalizer instead of the
                    gap-SNR estimate's.
``no_tracker``      + the per-frame drift tracker (``_track_timing``) off.
``genie_timing``    + the TRUE frame start (the receiver's CFO estimate kept).
``genie_cfo``       + the TRUE dial offset (8 Hz) instead of the estimate.
``genie_channel``   + per-symbol channel taps fitted to the NOISELESS faded frame
                    (``demodulate(genie_hser=)``): the decision-directed estimate removed.
==================  ================================================================

Single-stage (non-cumulative) counterfactuals, so each stage is also seen alone:

==================  ================================================================
``cfo_only``        shipped timing and tracker, TRUE CFO, true noise variance.
``timing_only``     TRUE frame start with the SHIPPED noise variance (is genie_timing's
                    gain the timing or the variance it was handed alongside?).
``select4`` / ``fallback4``    ``tap_lead_max=4`` (the alignment doc's arms).
``select5`` / ``fallback5``    ``tap_lead_max=5``, the largest lead 6 taps allow.
==================  ================================================================

Per frame the harness also records the acquisition's timing error in symbols against the
true start, the CFO error in Hz, the reported gap SNR against the true SNR, the CFAR ratio,
whether the tracker's slope was adopted and what it was, the lead the selector chose, and
the turbo pass's convergence -- so the failing frames can be conditioned on what the
receiver measured, not just counted.

Expectations, written before it ran (`chain_surface_aligned_2026-09-27.md` records which
held)
--------------------------------------------------------------------------------------
Define an arm's RISE as its FER pooled over +20/+26 dB minus its FER at +8 dB. The shipped
arm's rise is ~+0.25 (0.22 -> 0.47). The mechanism is the FIRST cumulative arm whose rise
falls below 0.05 while its predecessor's is above 0.10, cross-checked by the single-stage
arm for that stage:

* H-timing: the late-anchor fraction grows with SNR, or the anchor lands late by MORE than
  the lead window (> 2, so the fixed lead of 2 cannot hold it; > 4 so the adaptive arm
  cannot either). Prediction if true: the timing-error histogram shifts to +3/+4 symbols as
  SNR rises, `genie_timing` is flat, and `select5` beats `select4` above +16 dB.
* H-cfo: the fine-CFO estimate degrades or wraps at high SNR on the two-path channel (the
  known-symbol periodogram's lobe is sharpened by the fade's phase structure, not by noise).
  Prediction: |cfo_err| grows with SNR on failing frames and `cfo_only` is flat while
  `genie_timing` is not.
* H-noise-var: the gap-SNR estimator feeds the equalizer a variance that shrinks with SNR
  while the un-modelled first path's ISI does not, so the equalizer's LLRs grow overconfident
  and the turbo loop diverges. Prediction: `noise_var` alone flattens the rise.
* H-tracker: `_track_timing` adopts a slope on the two-path channel that slides the sampling
  grid off the anchored path across the frame, and does so more often as SNR rises because
  the adoption is a score comparison the noise used to randomise. Prediction: `no_tracker`
  flattens the rise and `track_adopted` rises with SNR on failing frames.
* H-channel: the decision-directed channel refinement diverges at high SNR (error
  propagation on a dispersive channel). Prediction: only `genie_channel` is flat.

Written prediction (so the outcome is graded rather than rationalised): H-noise-var, on the
honest-pricing doc's own candidate list, with H-tracker second. If NO arm short of
`genie_channel` is flat the loss is inside the turbo equalizer's own estimate and the fix is
a design gate, not a defect.

Usage::

    python scripts/run_anchor_rising_floor.py --selftest
    python scripts/run_anchor_rising_floor.py --frames 96 --snr 4,8,12,16,20,26 --jobs 1
    python scripts/run_anchor_rising_floor.py --report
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

RUNG = 3
CHANNEL = "moderate"
SNR_GRID: tuple[float, ...] = (4.0, 8.0, 12.0, 16.0, 20.0, 26.0)
#: The +8 point is the aligned arms' minimum; the rise is measured from there to the top.
RISE_LOW, RISE_HIGH = 8.0, (20.0, 26.0)
CUMULATIVE: tuple[str, ...] = ("shipped", "mirror", "noise_var", "no_tracker", "genie_timing",
                               "genie_cfo", "genie_channel")
SINGLE: tuple[str, ...] = ("cfo_only", "timing_only", "select4", "fallback4",
                           "select5", "fallback5")
ARMS: tuple[str, ...] = CUMULATIVE + SINGLE
#: Every arm here is the receiver the document was measured with -- the pre-2026-09-27 one:
#: causal fit on the (still shipped) legacy energy gate. Since the 2026-09-27 owner gate the
#: bare `RungLink(8)` carries the fallback alignment, so "shipped" is spelled out explicitly
#: rather than left as `{}`; the cumulative arms reconstruct the pipeline from
#: `link_for("shipped")` and inherit it (`acq_gate_validation_2026-09-27.md`).
#: ... and since owner gate 11 (2026-09-28) the `opt3` front end, so the PN-preamble timing
#: every arm here was measured with is named explicitly too (`rung8_flutter_floor_2026-09-28.md`).
_PRE11 = {"fine_timing_ref": "preamble", "tap_lead_fallback_all": False}
LEGACY_RX: dict = {"tap_lead_max": 0, **_PRE11}
LINK_KW: dict[str, dict] = {
    "shipped": dict(LEGACY_RX),
    "select4": {"tap_lead_max": 4, **_PRE11},
    "fallback4": {"tap_lead_max": 4, "tap_lead_fallback": True, **_PRE11},
    "select5": {"tap_lead_max": 5, **_PRE11},
    "fallback5": {"tap_lead_max": 5, "tap_lead_fallback": True, **_PRE11},
}
DEFAULT_OUT = _REPO / "results" / "anchor_rising_floor.jsonl"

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
    return _load("_stc", "scripts/run_surface_through_chain.py")


def genie_mod():
    return _load("_genie", "scripts/run_shipped_genie_ladder.py")


def link_for(arm: str, rung: int = RUNG):
    from arq.phy import RungLink
    key = (rung, arm)
    if key not in _LINKS:
        _LINKS[key] = RungLink(rung, **LINK_KW.get(arm, LEGACY_RX))
    return _LINKS[key]


def chain_frame(link, channel: str, snr: float, b: int):
    """The chain harness's block, with its NOISELESS faded window kept for the genies.

    Byte-identical to `run_surface_through_chain.chain_audio` on the noisy array (asserted by
    `selftest`); the only addition is that the faded window before the noise is returned too.
    """
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    stc = chain_mod()
    fs = float(link.fs)
    prof = stc.CHANNEL_PROFILE[channel]
    seed = stc._seed(snr, b)
    rng = np.random.default_rng(seed)
    bits = rng.integers(0, 2, link.k)
    tx = link.transmit_burst([bits])
    p_tx = tx_power(tx)
    if prof is None:
        fading = partial(dial_offset_hz, fs=fs, offset_hz=stc.CFO_HZ)(lambda x: x)
    else:
        fading = compose(make_profile(prof, fs, snr4k_db=None, seed=seed, single_shot=True),
                         partial(dial_offset_hz, fs=fs, offset_hz=stc.CFO_HZ))
    faded = fading(tx)
    win_n = int(round(stc.WINDOW_X * tx.size))
    lo = int(stc.GUARD_S * fs)
    hi = max(lo + 1, win_n - faded.size - lo)
    off = int(rng.integers(lo, hi))
    clean = np.zeros(win_n)
    clean[off:off + faded.size] = faded
    noisy, _ = add_snr4k_noise(clean, p_tx, float(snr), fs, rng=rng)
    return bits, noisy.astype(np.float32), clean, off


class AcquisitionMiss(Exception):
    """The one expected failure (the shipped front end did not find the frame)."""


def run_frame(snr: float, b: int, arms: tuple[str, ...] = ARMS, channel: str = CHANNEL,
              rung: int = RUNG) -> dict:
    """Every arm on one received array; returns per-arm decode flags and the diagnostics."""
    g = genie_mod()
    link = link_for("shipped", rung)
    ota, pm, turbo = link.ota, link.ota.pm, link.ota.turbo
    cfg, meta = turbo.cfg, link._meta
    n, sps = int(meta["n"]), int(pm.sps)
    bits, noisy, clean, off = chain_frame(link, channel, snr, b)
    lead_n = int(round(link.LEAD_SILENCE_S * link.fs))
    cfo_true = float(chain_mod().CFO_HZ)
    out: dict = {"snr": snr, "block": b, "rung": rung, "channel": channel, "arms": {}, "diag": {}}

    def _ok(res) -> int:
        return int(not np.any(np.asarray(res.message_bits, dtype=int)[:bits.size] != bits))

    # --- the genie grid: true start, true CFO, true noise variance --------------------- #
    start_true = g.true_frame_start(ota, off + lead_n)
    pos_true = start_true + sps * np.arange(n)
    audio64 = np.asarray(noisy, dtype=float)
    bb_noisy = g.downconvert(ota, audio64)
    y_g = ota._interp(g.matched_filter_at_cfo(ota, bb_noisy, cfo_true), pos_true)
    y_clean = ota._interp(g.matched_filter_at_cfo(ota, g.downconvert(ota, clean), cfo_true), pos_true)
    noise_var_true = float(np.mean(np.abs(y_g - y_clean) ** 2))
    out["diag"]["noise_var_true"] = noise_var_true

    # --- the shipped front end, shared by the cumulative arms ------------------------- #
    mf_s, info = ota._gate_and_acquire(audio64, meta, n, None, n)
    acq_failed = mf_s is None
    if not acq_failed:
        d = out["diag"]
        d["timing_err_sym"] = (info.frame_start - start_true) / sps
        d["cfo_err_hz"] = float(info.cfo_hz - cfo_true)
        d["cfo_wrap_resolved"] = bool(info.cfo_wrap_resolved)
        d["snr4k_report_db"] = float(info.snr4k_db)
        d["snr_demod_db"] = float(info.snr_demod_db)
        d["cfar_ratio"] = float(info.cfar_ratio)
        # The tracker's slope and whether the shipped loop would adopt it.
        pos0 = info.frame_start + sps * np.arange(n)
        a, bslope = ota._track_timing(mf_s, info.frame_start, meta)
        tracked = pos0 + (a + bslope * np.arange(n))
        d["track_a"] = float(a); d["track_b_sym"] = float(bslope / sps)
        d["track_adopted"] = bool(ota._timing_score(mf_s, tracked, meta) > ota._timing_score(mf_s, pos0, meta))
        # Where the equalizer's variance comes from on the shipped path, for the record.
        y0 = ota._interp(mf_s, pos0)
        nv0 = ota._noise_var_for(y0, info, None)
        d["noise_var_shipped"] = None if nv0 is None else float(nv0)

    def _mirror(noise_var, track: bool, pos_override=None, mf=None) -> int:
        if acq_failed:
            raise AcquisitionMiss
        mf = mf_s if mf is None else mf
        pos = info.frame_start + sps * np.arange(n)
        if track:
            a, bs = ota._track_timing(mf_s, info.frame_start, meta)
            tr = pos + (a + bs * np.arange(n))
            if ota._timing_score(mf_s, tr, meta) > ota._timing_score(mf_s, pos, meta):
                pos = tr
        if pos_override is not None:
            pos = pos_override
        if pos[-1] >= mf.size - 1:
            raise AcquisitionMiss
        y = ota._interp(mf, pos)
        nv = ota._noise_var_for(y, info, noise_var)
        res = turbo.demodulate(y, meta, noise_var=nv)
        return _ok(res)

    def _decode(arm: str) -> int:
        if arm == "shipped":
            rx, rx_info = link.receive_burst(noisy, 1)
            r = rx[0]
            out["diag"]["shipped_converged"] = bool(r is not None and r.converged)
            if rx_info is None or r is None or r.bits is None:
                raise AcquisitionMiss
            return int(np.array_equal(np.asarray(r.bits, dtype=int)[:bits.size], bits))
        if arm == "mirror":
            return _mirror(None, track=True)
        if arm == "noise_var":
            return _mirror(noise_var_true, track=True)
        if arm == "no_tracker":
            return _mirror(noise_var_true, track=False)
        if arm == "genie_timing":
            if acq_failed:
                raise AcquisitionMiss
            mf = g.matched_filter_at_cfo(ota, bb_noisy, float(info.cfo_hz))
            return _ok(turbo.demodulate(ota._interp(mf, pos_true), meta, noise_var=noise_var_true))
        if arm == "genie_cfo":
            return _ok(turbo.demodulate(y_g, meta, noise_var=noise_var_true))
        if arm == "genie_channel":
            stream, _ = turbo.modulate(bits)
            x_full = np.concatenate([ota._preamble, np.asarray(stream, dtype=complex)])
            hser, resid = g.genie_taps(y_clean, x_full, ota.preamble_symbols, n, cfg.n_taps)
            out["diag"]["genie_resid_db"] = float(resid)
            return _ok(turbo.demodulate(y_g, meta, noise_var=noise_var_true, genie_hser=hser))
        if arm == "cfo_only":
            if acq_failed:
                raise AcquisitionMiss
            mf = g.matched_filter_at_cfo(ota, bb_noisy, cfo_true)
            return _mirror(noise_var_true, track=True, mf=mf)
        if arm == "timing_only":
            if acq_failed:
                raise AcquisitionMiss
            mf = g.matched_filter_at_cfo(ota, bb_noisy, float(info.cfo_hz))
            y = ota._interp(mf, pos_true)
            return _ok(turbo.demodulate(y, meta, noise_var=ota._noise_var_for(y, info, None)))
        if arm in LINK_KW:
            lk = link_for(arm, rung)
            rx, rx_info = lk.receive_burst(noisy, 1)
            r = rx[0]
            tq = lk.ota.turbo
            out["diag"][f"{arm}_lead"] = int(getattr(tq, "_tap_lead_chosen", 0))
            out["diag"][f"{arm}_fb"] = bool(getattr(tq, "_tap_lead_fallback_used", False))
            if rx_info is None or r is None or r.bits is None:
                raise AcquisitionMiss
            return int(np.array_equal(np.asarray(r.bits, dtype=int)[:bits.size], bits))
        raise ValueError(arm)

    for arm in arms:
        try:
            out["arms"][arm] = _decode(arm)
        except AcquisitionMiss:
            out["arms"][arm] = 0
    return out


def _task(t: dict) -> list[dict]:
    snr, lo, hi, arms = t["snr"], t["lo"], t["hi"], tuple(t["arms"])
    return [run_frame(snr, b, arms) for b in range(lo, hi)]


# ----------------------------------------------------------------------------------------- #
# Leg `gate`: the coarse detector's ENERGY GATE, written after the main sweep and before
# this leg ran. The main sweep found the failing frames are not late by an echo but
# mis-acquired by hundreds to thousands of symbols (the coarse Schmidl-Cox stage), from
# +12 dB up and never at +8, and never on AWGN. `estimate_cfo_timing` zeros the timing
# metric wherever the sliding energy R is below `bar`, and `bar` switches from
# 0.5*median(R) to 0.5*max(R) when median(R) < 0.02*max(R) -- a branch written for a
# DIGITALLY SILENT recording (its docstring: "median ~ 0"). A listen window that is mostly
# noise floor at high SNR also satisfies it: median(R) IS the floor, and the floor drops
# below 2% of the frame's peak energy near +15 dB@4k. On a fading frame the acquisition
# preamble then only has to sit >3 dB below the frame's own energy peak to be gated out,
# and the argmax lands inside the payload. Prediction: (1) every grossly mis-acquired
# frame is one where the max-relative branch was taken AND the preamble's sliding energy
# fell below 0.5*max(R); (2) no frame on the median branch is grossly mis-acquired; (3)
# holding the bar median-relative (`gate_med`) removes the gross errors and takes the
# +20/+26 dB FER down to the +8 dB level, and with the fallback alignment on top
# (`gate_med_fb4`) rung 3 reads <= 0.05 at every SNR from +8 up; (4) AWGN is untouched
# (the preamble is never >3 dB below the frame's peak without a fade).
# ----------------------------------------------------------------------------------------- #
GATE_ARMS: tuple[str, ...] = ("shipped", "gate_med", "fallback4", "gate_med_fb4", "genie_cfo")


GATE_K_DEFAULT = 0.5
_GATE_K = {"k": GATE_K_DEFAULT}


def _estimate_cfo_timing_median_bar(rx, ls: int, m: int, fs: float, search_start: int = 0, *,
                                    gate: str | None = None):
    """`modem.acquisition.estimate_cfo_timing` with the energy gate's bar held at
    k*median(R) whenever the window has a noise floor at all (median(R) > 0), i.e. the
    max-relative branch reserved for a digitally silent recording is never taken; k is
    `_GATE_K["k"]` (0.5 = the LEGACY median branch's own factor). A DIAGNOSTIC copy of the
    legacy detector, not a change to the modem; the rest of the function is line for line
    the legacy one. ``gate`` is accepted and ignored so the copy can stand in for the shipped
    function at `OTALink._detect_bb`'s call site (which passes `gate=cfg.acq_gate`)."""
    from modem.acquisition import AcquisitionResult, _sliding_sum
    rx = np.asarray(rx, dtype=complex)
    n = rx.shape[0]
    span = (m - 1) * ls
    if n < m * ls + search_start:
        raise ValueError("rx too short for the preamble")
    c = np.conj(rx[: n - ls]) * rx[ls:]
    energy = np.abs(rx[ls:]) ** 2
    P = _sliding_sum(c, span)
    R = _sliding_sum(energy, span)
    metric = np.abs(P) ** 2 / (R**2 + 1e-12)
    metric[:search_start] = 0.0
    rmax = float(R.max())
    if rmax > 0.0:
        rmed = float(np.median(R))
        bar = _GATE_K["k"] * rmed if rmed > 0.0 else 0.5 * rmax   # the ONE line that differs
        metric[R < bar] = 0.0
    d = int(np.argmax(metric))
    peak = float(metric[d])
    cfo = float(np.angle(P[d]) / (2 * np.pi * ls / fs))
    lo, hi = max(0, d - span), min(metric.size, d + span)
    keep = np.ones(metric.size, dtype=bool)
    keep[lo:hi] = False
    keep[:search_start] = False
    survivors = keep & (metric > 0.0)
    med = float(np.median(metric[survivors])) if int(np.count_nonzero(survivors)) >= span else peak
    return AcquisitionResult(timing=d, cfo_hz=cfo, metric=peak, metric_median=med)


class _median_bar:
    """Context: the receiver's coarse detector uses the median-relative bar, k*median(R)."""
    def __init__(self, k: float = GATE_K_DEFAULT):
        self.k = float(k)

    def __enter__(self):
        import modem.otalink as ol
        self._orig = ol.estimate_cfo_timing
        self._k0 = _GATE_K["k"]
        _GATE_K["k"] = self.k
        ol.estimate_cfo_timing = _estimate_cfo_timing_median_bar
        return self

    def __exit__(self, *a):
        import modem.otalink as ol
        ol.estimate_cfo_timing = self._orig
        _GATE_K["k"] = self._k0


#: Leg `gatek`: the bar multiplier swept, max branch removed. Written after the gate leg:
#: k = 0.5 removed the gross errors at +12..+20 and NOT at +26, and on AWGN at +26 it
#: mis-acquired 22/48 frames the shipped bar got right -- the 0/0 edge-peak case the
#: max-relative branch was written for comes back when the noise floor is that low. So
#: neither factor is right and the question is whether any single k*median(R) is: a k that
#: reads 0 gross on `moderate` at every SNR AND 0 on AWGN at +26 is a one-line defect fix;
#: none is a design gate on the gate itself. Prediction: the edge peak needs k >= ~4 (the
#: RRC ramp's partial-window energy is a few times the floor) and the faded preamble
#: survives up to k ~ 8-16 (a deep fade at +26 is still far above the floor), so a k in
#: 4..16 should clear both; if the two ranges do not overlap the answer is "no single k".
GATE_KS: tuple[float, ...] = (0.5, 2.0, 4.0, 8.0, 16.0, 32.0)


def run_frame_gatek(snr: float, b: int, channel: str = CHANNEL, rung: int = RUNG,
                    ks: tuple[float, ...] = GATE_KS) -> dict:
    link = link_for("shipped", rung)
    fb = link_for("fallback4", rung)
    bits, noisy, clean, off = chain_frame(link, channel, snr, b)
    out = {"snr": snr, "block": b, "rung": rung, "channel": channel, "arms": {}, "diag": {}}
    out["diag"].update(gate_diag(link, noisy, off))
    lead_n = int(round(link.LEAD_SILENCE_S * link.fs))
    start_true = genie_mod().true_frame_start(link.ota, off + lead_n)

    def _rx(lk):
        rx, info = lk.receive_burst(noisy, 1)
        r = rx[0]
        ok = int(info is not None and r is not None and r.bits is not None
                 and np.array_equal(np.asarray(r.bits, dtype=int)[:bits.size], bits))
        err = None if info is None else (info.frame_start - start_true) / link.ota.pm.sps
        return ok, err

    out["arms"]["shipped"], out["diag"]["timing_err_sym"] = _rx(link)
    out["arms"]["fallback4"], _ = _rx(fb)
    for k in ks:
        with _median_bar(k):
            out["arms"][f"k{k:g}"], out["diag"][f"timing_err_sym_k{k:g}"] = _rx(link)
            out["arms"][f"k{k:g}_fb4"], _ = _rx(fb)
    return out


def _task_gatek(t: dict) -> list[dict]:
    return [run_frame_gatek(t["snr"], b, t.get("channel", CHANNEL)) for b in range(t["lo"], t["hi"])]


def report_gatek(rows: list[dict]) -> None:
    ks = [k for k in GATE_KS if all(f"k{k:g}" in r["arms"] for r in rows)]
    for ch in sorted({r["channel"] for r in rows}):
        print(f"\n=== gate-k leg: rung {RUNG} {ch} -- FER (gross mis-acquisitions > 10 symbols) per arm ===")
        print(f"{'SNR':>5} {'n':>4} {'shipped':>12} {'fallback4':>12} " + " ".join(
            f"{'k=' + format(k, 'g'):>12} {'k' + format(k, 'g') + '+fb4':>12}" for k in ks))
        for s in sorted({r["snr"] for r in rows if r["channel"] == ch}):
            rs = [r for r in rows if r["channel"] == ch and r["snr"] == s]
            n = len(rs)

            def cell(arm, key):
                f = sum(1 - r["arms"][arm] for r in rs)
                g = sum(1 for r in rs if r["diag"][key] is None or abs(r["diag"][key]) > 10)
                return f"{f/n:.3f}({g:>2})"
            row = [cell("shipped", "timing_err_sym"), f"{sum(1 - r['arms']['fallback4'] for r in rs)/n:.3f}    "]
            for k in ks:
                row.append(cell(f"k{k:g}", f"timing_err_sym_k{k:g}"))
                row.append(f"{sum(1 - r['arms'][f'k{k:g}_fb4'] for r in rs)/n:.3f}    ")
            print(f"{s:>+5.0f} {n:>4} " + " ".join(f"{c:>12}" for c in row))


def gate_diag(link, noisy: np.ndarray, off: int) -> dict:
    """What the energy gate saw on this window: median/max energy ratio, the branch, and
    the acquisition preamble's own minimum sliding energy against the bar it was held to."""
    from modem.acquisition import _sliding_sum
    ota, pm = link.ota, link.ota.pm
    bb = genie_mod().downconvert(ota, np.asarray(noisy, dtype=float))
    mf0 = np.convolve(bb, pm.rrc)
    ls, m = ota.cfg.ls * pm.sps, ota.cfg.m
    span = (m - 1) * ls
    R = _sliding_sum(np.abs(mf0[ls:]) ** 2, span)
    rmax, rmed = float(R.max()), float(np.median(R))
    max_branch = not (rmed > 0.02 * rmax)
    bar = 0.5 * rmax if max_branch else 0.5 * rmed
    lead_n = int(round(link.LEAD_SILENCE_S * link.fs))
    # The coarse timing the detector reports for a frame at `off` is its preamble start in
    # mf0 coordinates: the frame's first keyed sample plus the TX RRC group delay.
    pre0 = off + lead_n + pm.span * pm.sps
    seg = R[max(0, pre0 - ls):pre0 + span]         # the cells the detector scores at the preamble
    r_pre_min = float(seg.min()) if seg.size else float("nan")
    r_pre_at = float(R[pre0]) if pre0 < R.size else float("nan")
    return {"rmed_over_rmax": rmed / rmax if rmax > 0 else float("nan"),
            "max_branch": bool(max_branch), "bar_over_rmax": bar / rmax if rmax > 0 else float("nan"),
            "r_pre_min_over_rmax": r_pre_min / rmax if rmax > 0 else float("nan"),
            "r_pre_at_over_rmax": r_pre_at / rmax if rmax > 0 else float("nan"),
            "preamble_gated": bool(r_pre_at < bar)}


def run_frame_gate(snr: float, b: int, channel: str = CHANNEL, rung: int = RUNG) -> dict:
    link = link_for("shipped", rung)
    bits, noisy, clean, off = chain_frame(link, channel, snr, b)
    out = {"snr": snr, "block": b, "rung": rung, "channel": channel, "arms": {}, "diag": {}}
    out["diag"].update(gate_diag(link, noisy, off))

    def _rx(lk) -> tuple[int, float | None]:
        rx, info = lk.receive_burst(noisy, 1)
        r = rx[0]
        ok = int(info is not None and r is not None and r.bits is not None
                 and np.array_equal(np.asarray(r.bits, dtype=int)[:bits.size], bits))
        err = None
        if info is not None:
            lead_n = int(round(link.LEAD_SILENCE_S * link.fs))
            err = (info.frame_start - genie_mod().true_frame_start(link.ota, off + lead_n)) / link.ota.pm.sps
        return ok, err

    out["arms"]["shipped"], out["diag"]["timing_err_sym"] = _rx(link)
    out["arms"]["fallback4"], _ = _rx(link_for("fallback4", rung))
    with _median_bar():
        out["arms"]["gate_med"], out["diag"]["timing_err_sym_med"] = _rx(link)
        out["arms"]["gate_med_fb4"], _ = _rx(link_for("fallback4", rung))
    # The ceiling: true start and true CFO (as in the main sweep).
    g = genie_mod()
    ota, pm, turbo = link.ota, link.ota.pm, link.ota.turbo
    meta = link._meta
    n, sps = int(meta["n"]), int(pm.sps)
    lead_n = int(round(link.LEAD_SILENCE_S * link.fs))
    pos_true = g.true_frame_start(ota, off + lead_n) + sps * np.arange(n)
    cfo_true = float(chain_mod().CFO_HZ)
    y_g = ota._interp(g.matched_filter_at_cfo(ota, g.downconvert(ota, np.asarray(noisy, dtype=float)), cfo_true), pos_true)
    y_c = ota._interp(g.matched_filter_at_cfo(ota, g.downconvert(ota, clean), cfo_true), pos_true)
    res = turbo.demodulate(y_g, meta, noise_var=float(np.mean(np.abs(y_g - y_c) ** 2)))
    out["arms"]["genie_cfo"] = int(not np.any(np.asarray(res.message_bits, dtype=int)[:bits.size] != bits))
    return out


def _task_gate(t: dict) -> list[dict]:
    return [run_frame_gate(t["snr"], b, t.get("channel", CHANNEL)) for b in range(t["lo"], t["hi"])]


def report_gate(rows: list[dict]) -> None:
    snrs = sorted({r["snr"] for r in rows})
    chans = sorted({r["channel"] for r in rows})
    for ch in chans:
        print(f"\n=== gate leg: rung {RUNG} {ch} ===")
        print(f"{'SNR':>5} {'n':>4} " + " ".join(f"{a:>13}" for a in GATE_ARMS)
              + f" {'max-branch':>10} {'pre gated':>9} {'gross(>10sym)':>13} {'gross&gated':>11} {'gross&!gated':>12} {'gated&!gross':>12} {'med gross':>9}")
        for s in snrs:
            rs = [r for r in rows if r["snr"] == s and r["channel"] == ch]
            if not rs:
                continue
            n = len(rs)
            fer = " ".join(f"{sum(1 - r['arms'][a] for r in rs) / n:>8.3f}({sum(1 - r['arms'][a] for r in rs):>2})"
                           for a in GATE_ARMS)
            gross = [r for r in rs if r["diag"]["timing_err_sym"] is None or abs(r["diag"]["timing_err_sym"]) > 10]
            gated = [r for r in rs if r["diag"]["preamble_gated"]]
            mb = sum(r["diag"]["max_branch"] for r in rs)
            gg = sum(1 for r in gross if r["diag"]["preamble_gated"])
            gng = len(gross) - gg
            ngg = sum(1 for r in gated if r not in gross)
            med_gross = sum(1 for r in rs if r["diag"]["timing_err_sym_med"] is None
                            or abs(r["diag"]["timing_err_sym_med"]) > 10)
            print(f"{s:>+5.0f} {n:>4} {fer} {mb:>10} {len(gated):>9} {len(gross):>13} {gg:>11} {gng:>12} {ngg:>12} {med_gross:>9}")
        print("  rmed/rmax median by SNR: " + "  ".join(
            f"{s:+.0f}: {np.median([r['diag']['rmed_over_rmax'] for r in rows if r['snr'] == s and r['channel'] == ch]):.4f}"
            for s in snrs if any(r["snr"] == s and r["channel"] == ch for r in rows)))


# ----------------------------------------------------------------------------------------- #
# Report
# ----------------------------------------------------------------------------------------- #
def load(path: Path) -> list[dict]:
    rows = []
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def mcnemar_p(win: int, lose: int) -> float:
    from scipy.stats import binomtest
    n = win + lose
    return 1.0 if n == 0 else float(binomtest(min(win, lose), n, 0.5).pvalue)


def report(rows: list[dict]) -> dict:
    snrs = sorted({r["snr"] for r in rows})
    arms = [a for a in ARMS if all(a in r["arms"] for r in rows)]
    by = {s: [r for r in rows if r["snr"] == s] for s in snrs}
    print(f"rung {RUNG} {CHANNEL}, {len(rows)} frames total, "
          f"{', '.join(f'{s:+.0f}: {len(by[s])}' for s in snrs)}")
    print(f"\nFER per arm (fails/N); RISE = pooled({RISE_HIGH}) - FER({RISE_LOW:+.0f})")
    print(f"{'arm':>14} " + " ".join(f"{s:>+9.0f}" for s in snrs) + f" {'rise':>7} {'vs shipped w/l':>15}")
    rise: dict[str, float] = {}
    for a in arms:
        cells = []
        for s in snrs:
            n = len(by[s]); f = sum(1 - r["arms"][a] for r in by[s])
            cells.append(f"{f/n:.3f}({f})" if n else "--")
        hi_rows = [r for s in RISE_HIGH for r in by.get(s, [])]
        lo_rows = by.get(RISE_LOW, [])
        rz = float("nan")
        if hi_rows and lo_rows:
            rz = (sum(1 - r["arms"][a] for r in hi_rows) / len(hi_rows)
                  - sum(1 - r["arms"][a] for r in lo_rows) / len(lo_rows))
        rise[a] = rz
        w = sum(int(r["arms"][a] and not r["arms"]["shipped"]) for r in rows)
        l = sum(int((not r["arms"][a]) and r["arms"]["shipped"]) for r in rows)
        print(f"{a:>14} " + " ".join(f"{c:>9}" for c in cells) + f" {rz:>+7.3f} {f'{w}/{l} p={mcnemar_p(w, l):.2g}':>15}")
    # Timing-error histogram by SNR (symbols, rounded), all frames and failing shipped frames.
    print("\ntiming error of the shipped acquisition (symbols, rounded to 0.5): all frames / shipped FAILS")
    bins = [-3, -2, -1, -0.5, 0, 0.5, 1, 1.5, 2, 2.5, 3, 4]
    for s in snrs:
        errs = [r["diag"].get("timing_err_sym") for r in by[s]]
        fails = [r["diag"].get("timing_err_sym") for r in by[s] if not r["arms"]["shipped"]]
        def _h(v):
            v = [x for x in v if x is not None]
            h = {}
            for x in v:
                k = round(x * 2) / 2
                k = max(min(k, 4.0), -3.0)
                h[k] = h.get(k, 0) + 1
            return " ".join(f"{k:+.1f}:{h[k]}" for k in sorted(h))
        miss = sum(1 for e in errs if e is None)
        print(f"  {s:>+4.0f}  all: {_h(errs)}  (acq miss {miss})\n        fails: {_h(fails)}")
    print("\nCFO error (Hz) and tracker adoption, by SNR: median|cfo_err| all / fails; P(track adopted) all / fails; "
          "median track slope (sym/frame) on adopted; reported-true SNR (dB) median")
    for s in snrs:
        ok_rows = [r for r in by[s] if "cfo_err_hz" in r["diag"]]
        fl = [r for r in ok_rows if not r["arms"]["shipped"]]
        def _med(rs, key, f=abs):
            v = [f(r["diag"][key]) for r in rs if r["diag"].get(key) is not None]
            return float(np.median(v)) if v else float("nan")
        def _p(rs, key):
            return float(np.mean([bool(r["diag"][key]) for r in rs])) if rs else float("nan")
        slope = [r["diag"]["track_b_sym"] * n_sym(r) for r in ok_rows if r["diag"].get("track_adopted")]
        print(f"  {s:>+4.0f}  |cfo| {_med(ok_rows, 'cfo_err_hz'):.3f} / {_med(fl, 'cfo_err_hz'):.3f}   "
              f"P(adopt) {_p(ok_rows, 'track_adopted'):.2f} / {_p(fl, 'track_adopted'):.2f}   "
              f"slope {np.median(slope) if slope else float('nan'):+.2f}   "
              f"snr_rep-true {_med(ok_rows, 'snr4k_report_db', lambda v: v) - s:+.2f}")
    # Selector leads on failing frames of the adaptive arms.
    for a in ("select4", "select5"):
        if a in arms:
            print(f"\n{a}: lead chosen, all / {a} FAILS, by SNR")
            for s in snrs:
                def _h2(rs):
                    h = {}
                    for r in rs:
                        k = r["diag"].get(f"{a}_lead")
                        if k is not None:
                            h[k] = h.get(k, 0) + 1
                    return " ".join(f"{k}:{h[k]}" for k in sorted(h))
                print(f"  {s:>+4.0f}  all: {_h2(by[s])}   fails: {_h2([r for r in by[s] if not r['arms'][a]])}")
    # P(fail | timing error bucket) for shipped and select4 at each SNR.
    print("\nP(shipped fails | timing error in {<=+0.5, +1..+1.5, +2, >=+2.5}) by SNR, and the same for select4/select5")
    for s in snrs:
        parts = []
        for a in ("shipped", "select4", "select5"):
            if a not in arms:
                continue
            bk = {"<=+.5": [], "+1..1.5": [], "+2": [], ">=+2.5": []}
            for r in by[s]:
                e = r["diag"].get("timing_err_sym")
                if e is None:
                    continue
                k = "<=+.5" if e <= 0.5 else ("+1..1.5" if e < 1.75 else ("+2" if e < 2.25 else ">=+2.5"))
                bk[k].append(1 - r["arms"][a])
            parts.append(f"{a}: " + " ".join(
                f"{k}={np.mean(v):.2f}(n{len(v)})" if v else f"{k}=--" for k, v in bk.items()))
        print(f"  {s:>+4.0f}  " + " | ".join(parts))
    return rise


def n_sym(r: dict) -> int:
    return 1  # slope is already per symbol; the report multiplies by 1 (kept for clarity)


def selftest(frames: int = 4) -> int:
    """Harness checks that must pass before any number above is read.

    1. `chain_frame`'s noisy array is byte-identical to the chain harness's `chain_audio`.
    2. On AWGN at +24 dB (CFO 8 Hz) the shipped acquisition's frame start equals the
       predicted true start to 0 samples, on every frame.
    3. `mirror` agrees with `shipped` frame for frame on `moderate` at +12 dB.
    4. Every arm decodes on AWGN at +24 dB.
    """
    stc = chain_mod()
    link = link_for("shipped")
    bad = 0
    for b in range(frames):
        bits_a, noisy_a, _off = stc.chain_audio(link, CHANNEL, 12.0, b)
        bits_b, noisy_b, _clean, _off2 = chain_frame(link, CHANNEL, 12.0, b)
        same = np.array_equal(bits_a, bits_b) and np.array_equal(noisy_a, noisy_b)
        bad += int(not same)
    print(f"1. chain_frame == chain_audio on {frames} blocks: {'OK' if not bad else f'MISMATCH {bad}'}")
    errs = []
    dec = []
    for b in range(frames):
        r = run_frame(24.0, b, ARMS, channel="awgn")
        errs.append(r["diag"].get("timing_err_sym"))
        dec.append(all(r["arms"].values()))
    print(f"2. AWGN +24 dB, 8 Hz: shipped timing error (symbols) per frame {errs} -> "
          f"{'OK' if all(e == 0 for e in errs) else 'NOT ZERO'}")
    print(f"4. AWGN +24 dB: every arm decodes on every frame: {'OK' if all(dec) else 'FAIL'}")
    mism = 0
    for b in range(frames):
        r = run_frame(12.0, b, ("shipped", "mirror"))
        mism += int(r["arms"]["shipped"] != r["arms"]["mirror"])
    print(f"3. mirror vs shipped on moderate +12 dB, {frames} frames: {mism} mismatches -> "
          f"{'OK' if mism == 0 else 'MIRROR DEFECT'}")
    ok = (bad == 0 and all(e == 0 for e in errs) and all(dec) and mism == 0)
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--frames", type=int, default=96)
    ap.add_argument("--snr", default=",".join(f"{s:g}" for s in SNR_GRID))
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--jobs", type=int, default=1, help="worker processes (hard cap 3)")
    ap.add_argument("--chunk", type=int, default=8)
    ap.add_argument("--out", default=None, help="default results/anchor_rising_floor[_gate].jsonl")
    ap.add_argument("--leg", default="main", choices=("main", "gate", "gatek"),
                    help="main = the genie ladder; gate = the energy-gate diagnostic (GATE_ARMS); "
                         "gatek = the bar multiplier swept (GATE_KS)")
    ap.add_argument("--channel", default=CHANNEL, help="gate leg only: moderate, good or awgn (control)")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    out = Path(args.out) if args.out else (
        DEFAULT_OUT if args.leg == "main" else DEFAULT_OUT.with_name(f"anchor_rising_floor_{args.leg}.jsonl"))
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.report:
        {"main": report, "gate": report_gate, "gatek": report_gatek}[args.leg](load(out))
        return 0
    have = {(r["snr"], r["block"], r.get("channel", CHANNEL)) for r in load(out)}
    arms = tuple(a.strip() for a in args.arms.split(","))
    snrs = [float(x) for x in args.snr.split(",")]
    tasks = []
    for s in snrs:
        todo = [b for b in range(args.frames) if (s, b, args.channel) not in have]
        for i in range(0, len(todo), args.chunk):
            chunk = todo[i:i + args.chunk]
            tasks.append({"snr": s, "lo": chunk[0], "hi": chunk[-1] + 1, "arms": list(arms),
                          "channel": args.channel})
    fn = {"main": _task, "gate": _task_gate, "gatek": _task_gatek}[args.leg]
    shown = {"main": arms, "gate": GATE_ARMS,
             "gatek": ("shipped", "fallback4") + tuple(f"k{k:g}_fb4" for k in GATE_KS)}[args.leg]
    print(f"leg {args.leg}: {len(tasks)} chunks, {len(have)} frames already in {out}; jobs={min(args.jobs, 3)}")
    t0 = time.time()
    with mp.Pool(min(args.jobs, 3)) as pool, open(out, "a") as fh:
        for i, rs in enumerate(pool.imap_unordered(fn, tasks), 1):
            for r in rs:
                fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"[{i}/{len(tasks)} {time.time()-t0:5.0f}s] {rs[0]['snr']:+.0f} dB blocks "
                  f"{rs[0]['block']}..{rs[-1]['block']}  " + "  ".join(
                      f"{a}={sum(r['arms'][a] for r in rs)}" for a in shown), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
