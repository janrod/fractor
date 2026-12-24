#!/usr/bin/env python3
"""Decompose the anchor's flat FER floor on `flutter` through the station chain.

The question (`repricing_package_2026-09-28.md` §1, left undiagnosed there): rung 3 — the
coherent BPSK anchor, the safe family with no Doppler gate — sits on a flat **0.06–0.09 FER
floor from +4 to +26 dB@4k on `flutter`** (0.5 ms / 10 Hz) through the shipped receiver, where
the genie-timed baseband arm reads 0.000 from +2 dB and `moderate`/`good`/`poor` go to ~0. Same
audio, same equalizer, same code: whatever the floor is, it lives between the recording and
the turbo loop — acquisition, fine timing, fine CFO, the alignment selector, the timing
tracker, the noise-variance estimate — or in the chain's own channel/resampling path.

Every arm here is a RECEIVER-ONLY variant of the deployable's `RungLink(rung)` decoding the
SAME audio per block (`run_surface_through_chain.chain_audio`, the campaign's seeds), so every
comparison is an exact McNemar over paired blocks. Arms:

  C        the shipped receiver (peak gate 0.05, fallback alignment, fine CFO, tracker).
  noFC     fine residual-CFO stage off (Schmidl-Cox CFO only).
  gCFO     GENIE CFO: the exact dial offset handed in, fine stage and wrap scan off.
  gT       GENIE TIMING: the true frame start handed to the decode loop (everything else
           shipped, the fine-CFO stage included, so it still reads its own residual).
  gT+gCFO  both genies: what remains is the equalizer, the tracker, the noise variance and
           the chain's channel path.
  noTrack  the per-frame timing tracker off.
  noAlign  the adaptive alignment off (`tap_lead_max=0`).
  legacy   the legacy acquisition gate.
  segT     OPTION: fine timing's 120-symbol PN correlation split into segments of
           `SEG_SYMBOLS` and summed non-coherently (bounded by the coherence time, the
           shape `_refine_cfo`'s own baseline bound and `_timing_score` already use).
  fcb      OPTION: `fine_cfo_baseline_s` = `FCB_S` (0.05 s) instead of the shipped 0.75 s.
  fbAll    OPTION: on a failed P=0 pass, try EVERY lead 1..tap_lead_max (list decoding over
           the alignment hypotheses) instead of only the lead the selector picked.
  opt      the three options together.
  wideT    OPTION (added after the first decompose run found the class): the fine-timing
           search window's upper edge at `coarse + 256 + 8 + WIDE_SYMBOLS` instead of
           `+ 8`, so a coarse (Schmidl-Cox) timing that lands EARLY by more than 8 symbols
           still has the true start inside the PN search.
  pilotT   OPTION: frame timing from EVERY known symbol of the frame — the per-run
           non-coherent score `_timing_score` already uses to gate the tracker — over the
           wide window, instead of the front-loaded 120-symbol preamble correlation; a
           preamble in a fade then no longer decides the frame (prior_art_phy §11, "sync
           spread through the frame, not front-loaded").
  opt2     pilotT + fcb + fbAll.
  opt3     pilotT + fbAll (no fixed CFO baseline; added after the cost leg priced `fcb`).

The options are diagnostic implementations in THIS harness (monkeypatched onto one link);
they exist to price the design choices.

**Re-cut around owner gate 11 (2026-09-28).** `opt3` (`pilotT` + `fbAll`) SHIPPED as the
coherent receiver's default — `OTALinkConfig.fine_timing_ref = "known"` and
`QAMTurboConfig.tap_lead_fallback_all = True` on every coherent rung — so the bare
`RungLink(rung)` that arm C names is now the opt3 receiver, and the receiver every table in
`rung8_flutter_floor_2026-09-28.md` calls C is the arm `pre11` here (`arq.phy.RX_BEFORE_OPT3`:
the selector-lead fallback and PN-preamble timing). Every option and diagnostic arm above is
built ON `pre11`, so the arms keep the meaning the document measured them with, and two
comparisons validate the shipped implementation against the harness that designed it:
`C` must equal `opt3` block for block (the same design, once in `modem/` and once as a patch;
the only admitted difference is the windowed matched filter, which the shipped receiver
widens by `fine_timing_extra_symbols` and the patch could not), and `C` against `pre11` is
D6 with the shipped receiver as the option (`--report`, "gate 11" section).

Mechanism hypothesis, stated before the sweep: `flutter`'s 10 Hz is a 2σ Doppler width, so
σ_f = 5 Hz and the Gaussian autocorrelation falls to 0.5 at ~37 ms ≈ 75 symbols at 2000 Bd.
Three front-end stages integrate coherently over longer than that — `_fine_timing` over the
120-symbol (60 ms) PN preamble, `_refine_cfo` over a 0.75 s baseline (sized for 1 Hz), and
`select_tap_lead`'s LS fit over the same 120-symbol run — and each was sized on a slow channel.
The floor is predicted to be their sum, dominated by fine timing.

Falsifiers, written before any leg ran (the doc carries the outcomes):

  D1  TIMING. If genie timing removes < 80% of C's pooled rung-3 `flutter` FER at +14…+26,
      timing is not the dominant mechanism.
  D2  CFO. If genie CFO alone removes ≥ 50% of that floor, the fine-CFO stage is co-dominant
      rather than a minority contributor.
  D3  PAST THE FRONT END. If gT+gCFO pools > 0.02 at +14…+26 (the genie baseband arm is
      0.000 over 768 blocks), something after synchronisation — pilot spacing, the DD
      window, the noise variance, the chain's fading path — contributes and needs its own
      decomposition.
  D4  TRACKER. If noTrack differs from C by > 10 discordant blocks pooled, the tracker is a
      mechanism in its own right.
  D5  FAMILY. Rungs v4-5/2/v4-7 (same framing, no Doppler gate) are predicted to carry the same
      floor with the same cure: if any rung's gT floor stays > 20% of its C floor pooled
      +20…+26, the mechanism is constellation-dependent.
  D6  COST OF THE OPTIONS. On `awgn`/`moderate`/`good`/`poor` at every coherent rung's knee,
      an option arm must not lose to C at exact McNemar p < 0.05 in any cell, and pooled per
      (option, channel) losses ≤ wins. A loss on AWGN at the knee is the non-coherent
      combining price of `segT` and prices the option; it does not disqualify the finding.
  D7  POSITION. If the C failures that are correctly synchronised (|timing error| < 0.5 sym,
      |CFO error| < 2 Hz) are > 20% of all C failures, the within-frame error profile
      matters. Prediction: < 20%, the profile is a footnote.

Evidence class: `passband-sim` for every number (the chain at 48 kHz, +8 Hz dial, the frame
at a random offset in a 3× window, AWGN to `tx_power`).

    python scripts/run_rung8_flutter_floor.py repro
    python scripts/run_rung8_flutter_floor.py decompose --blocks 256 --jobs 3
    python scripts/run_rung8_flutter_floor.py family --blocks 128 --jobs 3
    python scripts/run_rung8_flutter_floor.py cost --blocks 64 --jobs 3
    python scripts/run_rung8_flutter_floor.py profile
    python scripts/run_rung8_flutter_floor.py --report
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import multiprocessing as mp
import os
import sys
import time
from dataclasses import replace
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, _REPO / rel)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


stc = _load("_stc_flutter", "scripts/run_surface_through_chain.py")
genie = _load("_genie_flutter", "scripts/run_shipped_genie_ladder.py")

CFO_HZ = float(stc.CFO_HZ)
DEFAULT_OUT = _REPO / "results" / "rung8_flutter_floor.jsonl"
#: Segment length for the option `segT`: 24 symbols = 12 ms at 2000 Bd, a third of
#: `flutter`'s ~37 ms 0.5-correlation time, five segments over the 120-symbol preamble.
SEG_SYMBOLS = 24
#: Fine-CFO baseline for the option `fcb`: 50 ms, again inside the coherence time.
FCB_S = 0.05
#: Fine-timing error (symbols) beyond which a block is a GROSS mis-acquisition.
GROSS_SYM = 2.0
#: Fine-CFO error (Hz) beyond which a block is classed as the fade read as a carrier offset.
CFO_BAD_HZ = 2.0

ARMS: dict[str, dict] = {
    "C":       {},
    #: The receiver before gate 11 (the document's arm C): every other arm builds on it.
    "pre11":   {},
    "noFC":    {"cfg": {"fine_cfo": False}},
    "gCFO":    {"cfg": {"fine_cfo": False, "cfo_wrap_candidates": 0}, "genie_cfo": True},
    "gT":      {"genie_timing": True},
    "gT+gCFO": {"cfg": {"fine_cfo": False, "cfo_wrap_candidates": 0}, "genie_cfo": True,
                "genie_timing": True},
    "noTrack": {"cfg": {"track_timing": False}},
    "noAlign": {"link": {"tap_lead_max": 0}},
    "legacy":  {"link": {"acq_gate": "legacy"}},
    "segT":    {"seg_timing": True},
    "fcb":     {"cfg": {"fine_cfo_baseline_s": FCB_S}},
    "fbAll":   {"fb_all": True},
    "opt":     {"seg_timing": True, "cfg": {"fine_cfo_baseline_s": FCB_S}, "fb_all": True},
    "wideT":   {"wide_timing": True},
    "pilotT":  {"pilot_timing": True},
    "opt2":    {"pilot_timing": True, "cfg": {"fine_cfo_baseline_s": FCB_S}, "fb_all": True},
    #: The combination without the fixed CFO baseline, added after the cost leg showed `fcb`
    #: losing on `good` (7/36): the two arms that never lose a cell, together.
    "opt3":    {"pilot_timing": True, "fb_all": True},
}
#: Extra symbols on the fine-timing window's upper edge for `wideT`/`pilotT`: the coarse
#: timing measured 47-84 symbols EARLY on the class-A blocks (the Schmidl-Cox plateau of a
#: 16x16 repeated preamble is 256 symbols long and fading inside it moves the argmax).
WIDE_SYMBOLS = 136
DECOMPOSE_ARMS = tuple(ARMS)
FAMILY_ARMS = ("C", "pre11", "gT", "gCFO", "gT+gCFO", "segT", "fcb", "fbAll", "opt")
COST_ARMS = ("C", "pre11", "segT", "fcb", "fbAll", "opt", "wideT", "pilotT", "opt2", "opt3")
#: The arms the gate-11 validation runs: the shipped receiver, the one before it, and the
#: harness's own opt3 patch on the one before it.
GATE11_ARMS = ("C", "pre11", "opt3")
#: The knee SNRs per coherent rung (`repricing_package_2026-09-28.md` §2, chain crossings on
#: `moderate`, rounded to the 2 dB grid and bracketed by one point either side).
KNEE_SNR: dict[int, tuple[float, ...]] = {
    0: (16.0, 18.0, 20.0), 1: (14.0, 16.0, 18.0), 2: (10.0, 12.0, 14.0), 3: (6.0, 8.0, 10.0),
    4: (2.0, 4.0, 6.0), 5: (10.0, 12.0, 14.0), 6: (6.0, 8.0, 10.0), 7: (2.0, 4.0, 6.0),
    8: (-2.0, 0.0, 2.0),
}
COST_CHANNELS = ("awgn", "moderate", "good", "poor")
#: Published rung-3 chain rows (`repricing_package_2026-09-28.md` §1, arm C, 256 blocks) the
#: `repro` leg must reproduce before any other leg's number is trusted.
PUBLISHED_C = {("awgn", 20.0): 0.0, ("moderate", 20.0): 0.008, ("moderate", 8.0): 0.004,
               ("flutter", 20.0): 0.062, ("flutter", 8.0): 0.082, ("good", 20.0): 0.0,
               ("poor", 20.0): 0.012}


# ----------------------------------------------------------------------------------------- #
# Receiver arms
# ----------------------------------------------------------------------------------------- #
def true_start(link, off: int) -> int:
    """Matched-filter index of turbo symbol 0 for a frame keyed at window offset ``off``."""
    lead_n = int(round(link.LEAD_SILENCE_S * link.fs))
    return int(genie.true_frame_start(link.ota, off + lead_n))


def segmented_fine_timing(ota, mf: np.ndarray, coarse: int, seg: int = SEG_SYMBOLS):
    """`OTALink._fine_timing` with the PN correlation summed non-coherently over segments.

    Same candidate set, same gather, same first-maximum tie rule; the only change is that
    ``|Σ_k mf·pn*|`` over 120 symbols becomes ``Σ_s |Σ_{k∈s} mf·pn*|`` over ``seg``-symbol
    pieces, so a channel whose phase turns within the preamble no longer cancels its own
    correlation peak. On a static channel the two agree in argmax up to the non-coherent
    combining loss near the noise floor, which D6 prices.
    """
    pm, cfg = ota.pm, ota.turbo.cfg
    sps = pm.sps
    tpre = ota.turbo._pn(cfg.preamble_len, 0).astype(complex)
    centre = coarse + ota.preamble_symbols * sps
    lo = max(0, coarse - 4 * sps)
    hi = centre + 8 * sps
    stride = sps * np.arange(cfg.preamble_len)
    n_s = min(int(hi), int(mf.size) - int(stride[-1])) - int(lo)
    if n_s <= 0:
        return lo, -1.0
    idx = (lo + np.arange(n_s))[:, None] + stride[None, :]
    g = mf[idx]
    c = np.zeros(n_s)
    for s0 in range(0, cfg.preamble_len, seg):
        sl = slice(s0, min(s0 + seg, cfg.preamble_len))
        c += np.abs(g[:, sl] @ tpre[sl].conj())
    k = int(np.argmax(c))
    return lo + k, float(c[k])


def wide_fine_timing(ota, mf: np.ndarray, coarse: int, extra: int = WIDE_SYMBOLS):
    """`OTALink._fine_timing` with the search window's upper edge ``extra`` symbols later."""
    pm, cfg = ota.pm, ota.turbo.cfg
    sps = pm.sps
    tpre = ota.turbo._pn(cfg.preamble_len, 0).astype(complex)
    centre = coarse + ota.preamble_symbols * sps
    lo = max(0, coarse - 4 * sps)
    hi = centre + (8 + extra) * sps
    stride = sps * np.arange(cfg.preamble_len)
    n_s = min(int(hi), int(mf.size) - int(stride[-1])) - int(lo)
    if n_s <= 0:
        return lo, -1.0
    idx = (lo + np.arange(n_s))[:, None] + stride[None, :]
    c = np.abs(mf[idx] @ tpre.conj())
    k = int(np.argmax(c))
    return lo + k, float(c[k])


def pilot_timing(ota, meta: dict, mf: np.ndarray, coarse: int, extra: int = WIDE_SYMBOLS):
    """Frame start from every known symbol of the frame, non-coherently across runs.

    Score(s) = Σ_runs |Σ_{k∈run} kval_k · mf[s + sps·k]| — `_timing_score`'s own per-run
    coherent / across-run non-coherent sum, evaluated on a symbol grid over the wide window
    and then refined to the sample around the best. The preamble is one run among 48, so a
    preamble in a fade cannot decide the frame on its own; the pilots 34 ms apart see the
    channel at 48 independent instants. Falls back to the wide PN correlation when the
    frame cannot fit inside the filter handed in.
    """
    pm = ota.pm
    sps = pm.sps
    known = np.asarray(meta["known"], dtype=bool)
    kval = np.asarray(meta["kval"], dtype=complex)
    jk = np.where(known)[0]
    runs = np.split(jk, np.where(np.diff(jk) != 1)[0] + 1)
    starts = np.cumsum([0] + [r.size for r in runs[:-1]])
    kv = np.conj(kval[jk])
    n = int(meta["n"])
    centre = coarse + ota.preamble_symbols * sps
    lo = max(0, coarse - 4 * sps)
    hi = min(centre + (8 + extra) * sps, mf.size - 2 - sps * (n - 1))
    if hi <= lo:
        return wide_fine_timing(ota, mf, coarse, extra)

    def score(cands: np.ndarray) -> np.ndarray:
        idx = cands[:, None] + sps * jk[None, :]
        per_run = np.add.reduceat(mf[idx] * kv[None, :], starts, axis=1)
        return np.abs(per_run).sum(axis=1)

    grid = np.arange(lo, hi, sps)
    sc = score(grid)
    s0 = int(grid[int(np.argmax(sc))])
    fine = np.arange(max(lo, s0 - sps), min(hi, s0 + sps) + 1)
    sf = score(fine)
    k = int(np.argmax(sf))
    return int(fine[k]), float(sf[k])


def _fb_all_demodulate(turbo, y, meta, noise_var=None, true_message=None,
                       genie_data_syms=None, genie_hser=None):
    """`QAMTurboLink.demodulate` with the fallback trying every lead, not the selected one."""
    cfg = turbo.cfg
    y = np.asarray(y, dtype=complex)
    turbo._tap_lead_chosen = int(cfg.tap_lead)
    turbo._tap_lead_fallback_used = False
    res0 = turbo._demodulate_at(y, meta, noise_var, true_message, genie_data_syms,
                                genie_hser, cfg.tap_lead)
    if res0.converged:
        return res0
    for P in range(1, cfg.tap_lead_max + 1):
        turbo._tap_lead_fallback_used = True
        res = turbo._demodulate_at(y, meta, noise_var, true_message, genie_data_syms,
                                   genie_hser, P)
        if res.converged:
            turbo._tap_lead_chosen = P
            return res
    turbo._tap_lead_chosen = int(cfg.tap_lead)
    return res0


def link_for(rung: int, arm: str):
    """A `RungLink(rung)` carrying the arm's receiver-only variant (transmit is untouched).

    `C` is the bare rung — since gate 11 the opt3 receiver. Every other arm is built on
    `RX_BEFORE_OPT3` (the receiver the document measured as C), so the diagnostic and option
    patches below still modify the receiver they were designed against.
    """
    from arq.phy import RungLink, RX_BEFORE_OPT3
    spec = ARMS[arm]
    base = {} if arm == "C" else dict(RX_BEFORE_OPT3)
    link = RungLink(rung, **{**base, **spec.get("link", {})})
    ota = link.ota
    if spec.get("cfg"):
        ota.cfg = replace(ota.cfg, **spec["cfg"])
    if spec.get("genie_cfo"):
        orig = ota._detect

        def _detect(audio, _o=orig):
            bb, acq = _o(audio)
            acq.cfo_hz = CFO_HZ
            return bb, acq
        ota._detect = _detect
    if spec.get("genie_timing"):
        orig_ft = ota._fine_timing

        def _ft(mf, coarse, meta=None, _o=orig_ft, _ota=ota):
            s, c = _o(mf, coarse, meta)
            # The wrap scan hands a short SEGMENT; only the full placed filter is the frame.
            if mf.size > 0.5 * _ota._diag_audio_n:
                return _ota._diag_true_start, c
            return s, c
        ota._fine_timing = _ft
    if spec.get("seg_timing"):
        ota._fine_timing = (lambda mf, coarse, meta=None, _ota=ota:
                            segmented_fine_timing(_ota, mf, coarse))
    if spec.get("wide_timing"):
        ota._fine_timing = (lambda mf, coarse, meta=None, _ota=ota:
                            wide_fine_timing(_ota, mf, coarse))
    if spec.get("pilot_timing"):
        orig_pt = ota._fine_timing

        def _pt(mf, coarse, meta=None, _o=orig_pt, _ota=ota, _meta=link._meta):
            # The wrap scan hands a short SEGMENT with no pilots in it: keep the shipped rule.
            if mf.size <= 0.5 * getattr(_ota, "_diag_audio_n", 0):
                return _o(mf, coarse, meta)
            return pilot_timing(_ota, _meta, mf, coarse)
        ota._fine_timing = _pt
    if spec.get("fb_all"):
        turbo = ota.turbo
        turbo.demodulate = (lambda *a, _t=turbo, **k: _fb_all_demodulate(_t, *a, **k))
    link._arm = arm
    return link


def decode(link, noisy: np.ndarray, bits: np.ndarray, ts: int) -> tuple[dict, object]:
    """One decode with its traces: ok, converged, timing/CFO error, lead, fallback, CPU."""
    ota = link.ota
    ota._diag_audio_n = int(noisy.size)
    ota._diag_true_start = int(ts)
    t0 = time.process_time()
    rx, info = link.receive_burst(noisy, 1)
    cpu = time.process_time() - t0
    r = rx[0] if rx else None
    ok = int(info is not None and r is not None and r.bits is not None
             and np.array_equal(np.asarray(r.bits, dtype=int)[:bits.size], bits))
    turbo = ota.turbo
    d = {"ok": ok, "cpu": round(cpu, 3), "conv": int(bool(r is not None and r.converged)),
         "ts_err": None, "cfo_err": None,
         "lead": int(getattr(turbo, "_tap_lead_chosen", 0)),
         "fb": int(bool(getattr(turbo, "_tap_lead_fallback_used", False)))}
    if info is not None:
        d["ts_err"] = round(float((info.frame_start - ts) / ota.pm.sps), 3)
        d["cfo_err"] = round(float(info.cfo_hz) - CFO_HZ, 3)
    return d, r


def classify(d: dict) -> str:
    """Where a failed C block went wrong, from its own traces."""
    if d["ok"]:
        return "ok"
    if d["ts_err"] is None:
        return "no-acq"
    e, c = d["ts_err"], abs(d["cfo_err"])
    if abs(e) >= GROSS_SYM:
        return "gross-timing"
    if e >= 0.5:
        return "late-anchor/selector-0" if d["lead"] == 0 else "late-anchor/lead-tried"
    if e <= -0.5:
        return "early-anchor"
    if c >= CFO_BAD_HZ:
        return "fade-as-cfo"
    return "synced-but-failed"


# ----------------------------------------------------------------------------------------- #
# Tasks
# ----------------------------------------------------------------------------------------- #
def cell(rung: int, channel: str, snr: float, blocks: int, arms: tuple[str, ...]) -> dict:
    links = {a: link_for(rung, a) for a in arms}
    out = {a: {"ok": [], "conv": [], "ts_err": [], "cfo_err": [], "lead": [], "fb": [],
               "cpu": []} for a in arms}
    for b in range(blocks):
        bits, noisy, off = stc.chain_audio(links[arms[0]], channel, snr, b)
        ts = true_start(links[arms[0]], off)
        for a in arms:
            d, _ = decode(links[a], noisy, bits, ts)
            for k in out[a]:
                out[a][k].append(d[k])
    return out


def _task(t: dict) -> list[dict]:
    t0 = time.process_time()
    res = cell(t["rung"], t["channel"], t["snr"], t["blocks"], tuple(t["arms"]))
    cpu = time.process_time() - t0
    recs = []
    for a in t["arms"]:
        ok = np.asarray(res[a]["ok"], dtype=bool)
        recs.append({"leg": t["leg"], "arm": a, "rung": t["rung"], "channel": t["channel"],
                     "snr": t["snr"], "blocks": t["blocks"], "decoded": int(ok.sum()),
                     "fer": float(1.0 - ok.mean()), "evidence": "passband-sim",
                     "cfo_hz": CFO_HZ, "seed_base": stc.SEED_BASE, "group_cpu_s": round(cpu, 1),
                     **res[a]})
    return recs


def _key(r: dict) -> tuple:
    return (r["arm"], int(r["rung"]), r["channel"], float(r["snr"]), int(r["blocks"]))


def load(path: Path) -> dict[tuple, dict]:
    recs: dict[tuple, dict] = {}
    if path.exists():
        with path.open() as fh:
            for line in fh:
                line = line.strip()
                if line:
                    r = json.loads(line)
                    recs[_key(r)] = r
    return recs


def run_tasks(tasks: list[dict], out: Path, jobs: int, recs: dict[tuple, dict]) -> None:
    todo = [t for t in tasks
            if any((a, t["rung"], t["channel"], float(t["snr"]), t["blocks"]) not in recs
                   for a in t["arms"])]
    print(f"{len(tasks)} cells, {len(todo)} to run, jobs={jobs}", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    ctx = mp.get_context("fork")
    with out.open("a") as fh, ctx.Pool(max(1, jobs), maxtasksperchild=4) as pool:
        for i, group in enumerate(pool.imap_unordered(_task, todo)):
            for r in group:
                fh.write(json.dumps(r) + "\n")
                recs[_key(r)] = r
            fh.flush()
            r0 = group[0]
            summ = " ".join(f"{r['arm']}={r['fer']:.3f}" for r in group)
            print(f"[{i + 1}/{len(todo)}] {r0['leg']} rung {r0['rung']} {r0['channel']} "
                  f"{r0['snr']:+.0f} n={r0['blocks']} cpu={r0['group_cpu_s']}s  {summ}", flush=True)


def repro_tasks(blocks: int) -> list[dict]:
    return [{"leg": "repro", "rung": 8, "channel": ch, "snr": snr, "blocks": blocks, "arms": ["C"]}
            for (ch, snr) in PUBLISHED_C]


def decompose_tasks(blocks: int, snrs: tuple[float, ...], arms=DECOMPOSE_ARMS) -> list[dict]:
    return [{"leg": "decompose", "rung": 8, "channel": "flutter", "snr": s, "blocks": blocks,
             "arms": list(arms)} for s in snrs]


def family_tasks(blocks: int, snrs: tuple[float, ...], arms=FAMILY_ARMS) -> list[dict]:
    return [{"leg": "family", "rung": r, "channel": "flutter", "snr": s, "blocks": blocks,
             "arms": list(arms)} for r in (5, 6, 7) for s in snrs]


def cost_tasks(blocks: int, arms=COST_ARMS) -> list[dict]:
    return [{"leg": "cost", "rung": r, "channel": ch, "snr": s, "blocks": blocks,
             "arms": list(arms)}
            for r in range(9) for ch in COST_CHANNELS for s in KNEE_SNR[r]]


# ----------------------------------------------------------------------------------------- #
# Within-frame error profile
# ----------------------------------------------------------------------------------------- #
def frame_envelope_db(link, channel: str, snr: float, b: int, n_pos: int) -> np.ndarray:
    """Per-stream-position fade envelope (dB relative to the frame mean) of block ``b``.

    Rebuilds the noiseless faded frame with the block's own seed (the same call
    `chain_audio` makes, before the window and the noise) and reads |analytic| at each
    turbo symbol's TX instant.
    """
    from functools import partial
    from scipy.signal import hilbert
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    fs = float(link.fs)
    prof = stc.CHANNEL_PROFILE[channel]
    seed = stc._seed(snr, b)
    rng = np.random.default_rng(seed)
    bits = rng.integers(0, 2, link.k)
    tx = link.transmit_burst([bits])
    if prof is None:
        return np.zeros(n_pos)
    fading = compose(make_profile(prof, fs, snr4k_db=None, seed=seed, single_shot=True),
                     partial(dial_offset_hz, fs=fs, offset_hz=CFO_HZ))
    faded = fading(tx)
    env = np.abs(hilbert(faded))
    pm = link.ota.pm
    lead_n = int(round(link.LEAD_SILENCE_S * fs))
    start = lead_n + pm.span * pm.sps + link.ota.preamble_symbols * pm.sps
    pos = start + pm.sps * np.arange(n_pos)
    pos = np.clip(pos, 0, env.size - 1)
    e = env[pos]
    # smooth over one pilot period so a per-symbol reading is not the RRC ripple
    w = link.ota.turbo.cfg.pilot_len + link.ota.turbo.cfg.data_block
    k = np.ones(w) / w
    sm = np.convolve(e ** 2, k, mode="same")
    return 10.0 * np.log10(np.maximum(sm, 1e-12) / max(np.mean(e ** 2), 1e-12))


def profile_leg(blocks: int, snr: float, out: Path, arms=("C", "gT")) -> None:
    """First-iteration channel-LLR sign errors by position for every failed block."""
    links = {a: link_for(3, a) for a in arms}
    link = links[arms[0]]
    turbo = link.ota.turbo
    cfg = turbo.cfg
    n = turbo.frame_symbols()
    meta = link._meta
    dpos = np.asarray(meta["data_pos"])
    perm = np.asarray(turbo.il.interleave(np.arange(turbo.n_tx)))  # interleaved pos -> coded idx
    period = cfg.pilot_len + cfg.data_block
    n_blocks = int(np.ceil((n - cfg.preamble_len) / period))
    rows = []
    for b in range(blocks):
        bits, noisy, off = stc.chain_audio(link, "flutter", snr, b)
        ts = true_start(link, off)
        cw = np.asarray(link.code.encode(bits), dtype=int)
        env = None
        for a in arms:
            d, r = decode(links[a], noisy, bits, ts)
            if d["ok"] or r is None or getattr(r, "channel_llr", None) is None:
                continue
            llr = np.asarray(r.channel_llr, dtype=float)
            err_coded = ((llr < 0).astype(int) != cw[:llr.size]).astype(float)
            err_sym = err_coded[perm]                     # per interleaved bit = per symbol (BPSK)
            blk = (dpos[:err_sym.size] - cfg.preamble_len) // period
            per_block = np.array([err_sym[blk == i].mean() if np.any(blk == i) else np.nan
                                  for i in range(n_blocks)])
            if env is None:
                env_full = frame_envelope_db(link, "flutter", snr, b, n)
                env = np.array([env_full[dpos[blk == i]].mean() if np.any(blk == i) else np.nan
                                for i in range(n_blocks)])
            rows.append({"leg": "profile", "arm": a, "rung": 8, "channel": "flutter", "snr": snr,
                         "block": b, "blocks": blocks, "cls": classify(d), **{k: d[k] for k in d},
                         "err_by_block": [None if np.isnan(v) else round(float(v), 4) for v in per_block],
                         "env_by_block_db": [None if np.isnan(v) else round(float(v), 2) for v in env],
                         "evidence": "passband-sim"})
            print(f"block {b} {a}: {classify(d)} ts={d['ts_err']} cfo={d['cfo_err']} "
                  f"mean err {np.nanmean(per_block):.3f}", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


# ----------------------------------------------------------------------------------------- #
# Report
# ----------------------------------------------------------------------------------------- #
def paired(a: dict, b: dict) -> tuple[int, int]:
    """(b wins, b loses) against a, block for block."""
    oa, ob = np.asarray(a["ok"], dtype=bool), np.asarray(b["ok"], dtype=bool)
    m = min(oa.size, ob.size)
    oa, ob = oa[:m], ob[:m]
    return int(np.sum(ob & ~oa)), int(np.sum(oa & ~ob))


def _pool(recs, arm, rung, channel, snrs, blocks):
    k = n = 0
    for s in snrs:
        r = recs.get((arm, rung, channel, float(s), blocks))
        if r is None:
            continue
        n += r["blocks"]
        k += r["blocks"] - r["decoded"]
    return (k / n if n else float("nan")), k, n


def report(recs: dict[tuple, dict], ref: Path | None) -> None:
    mc = stc.mcnemar_p
    # ---- repro
    rep = [r for r in recs.values() if r["leg"] == "repro"]
    if rep:
        print("\n## repro — rung 3, arm C, against the published chain row (256 blocks)")
        refrecs = stc.load(ref) if ref and ref.exists() else {}
        print("| channel | SNR | n | FER here | published | block-for-block vs stored |")
        print("|---|---|---|---|---|---|")
        for r in sorted(rep, key=lambda r: (r["channel"], r["snr"])):
            pub = PUBLISHED_C.get((r["channel"], r["snr"]))
            stored = refrecs.get(("C", 8, r["channel"], float(r["snr"]), 256))
            match = "-"
            if stored is not None:
                m = r["blocks"]
                same = int(np.sum(np.asarray(stored["ok"][:m]) == np.asarray(r["ok"][:m])))
                match = f"{same}/{m} identical"
            print(f"| {r['channel']} | {r['snr']:+.0f} | {r['blocks']} | {r['fer']:.3f} | "
                  f"{pub if pub is not None else '-'} | {match} |")
    # ---- decompose
    dec = sorted({float(r["snr"]) for r in recs.values() if r["leg"] == "decompose"})
    if dec:
        blocks = max(r["blocks"] for r in recs.values() if r["leg"] == "decompose")
        print(f"\n## decompose — rung 3 `flutter`, {blocks} blocks/cell, FER per arm; "
              f"paired vs C (won/lost, exact McNemar p) pooled over the grid")
        hdr = "| arm | " + " | ".join(f"{s:+.0f}" for s in dec) + " | pooled +14…+26 | vs C w/l (p) |"
        print(hdr)
        print("|" + "---|" * (len(dec) + 3))
        hi = tuple(s for s in dec if s >= 14.0)
        for a in ARMS:
            cells = [recs.get((a, 8, "flutter", s, blocks)) for s in dec]
            if all(c is None for c in cells):
                continue
            fers = " | ".join("-" if c is None else f"{c['fer']:.3f}" for c in cells)
            p, k, n = _pool(recs, a, 8, "flutter", hi, blocks)
            w = l = 0
            for s in dec:
                c0, c1 = recs.get(("C", 8, "flutter", s, blocks)), recs.get((a, 8, "flutter", s, blocks))
                if c0 is not None and c1 is not None:
                    ww, ll = paired(c0, c1)
                    w += ww; l += ll
            print(f"| {a} | {fers} | {p:.3f} ({k}/{n}) | {w}/{l} ({mc(w, l):.2g}) |")
        # falsifiers D1-D4
        pc = _pool(recs, "C", 8, "flutter", hi, blocks)[0]
        pt = _pool(recs, "gT", 8, "flutter", hi, blocks)[0]
        pf = _pool(recs, "gCFO", 8, "flutter", hi, blocks)[0]
        pb = _pool(recs, "gT+gCFO", 8, "flutter", hi, blocks)[0]
        print(f"\nD1 timing: gT removes {100 * (1 - pt / pc):.0f}% of C's pooled floor "
              f"({pc:.3f} -> {pt:.3f}) -> {'HOLDS' if (1 - pt / pc) >= 0.8 else 'FIRES'}")
        print(f"D2 cfo: gCFO removes {100 * (1 - pf / pc):.0f}% ({pc:.3f} -> {pf:.3f}) -> "
              f"{'co-dominant (FIRES)' if (1 - pf / pc) >= 0.5 else 'minority (holds)'}")
        print(f"D3 past the front end: gT+gCFO pooled {pb:.3f} -> "
              f"{'HOLDS' if pb <= 0.02 else 'FIRES'}")
        w = l = 0
        for s in dec:
            c0, c1 = recs.get(("C", 8, "flutter", s, blocks)), recs.get(("noTrack", 8, "flutter", s, blocks))
            if c0 is not None and c1 is not None:
                ww, ll = paired(c0, c1); w += ww; l += ll
        print(f"D4 tracker: noTrack vs C {w}/{l} discordant -> "
              f"{'HOLDS' if w + l <= 10 else 'FIRES'}")
        # failure classes of C
        print("\n### C's failures by class (from the C arm's own traces)")
        print("| SNR | n fail | " + " | ".join(["gross-timing", "late-anchor/selector-0",
              "late-anchor/lead-tried", "early-anchor", "fade-as-cfo", "synced-but-failed", "no-acq"]) + " |")
        print("|" + "---|" * 9)
        tot: dict[str, int] = {}
        for s in dec:
            c = recs.get(("C", 8, "flutter", s, blocks))
            if c is None:
                continue
            cls: dict[str, int] = {}
            for i in range(c["blocks"]):
                d = {k: c[k][i] for k in ("ok", "ts_err", "cfo_err", "lead", "fb")}
                if d["ok"]:
                    continue
                cl = classify(d)
                cls[cl] = cls.get(cl, 0) + 1
                tot[cl] = tot.get(cl, 0) + 1
            nf = sum(cls.values())
            print(f"| {s:+.0f} | {nf} | " + " | ".join(str(cls.get(k, 0)) for k in (
                "gross-timing", "late-anchor/selector-0", "late-anchor/lead-tried",
                "early-anchor", "fade-as-cfo", "synced-but-failed", "no-acq")) + " |")
        nf = sum(tot.values())
        synced = tot.get("synced-but-failed", 0)
        print(f"\nD7 position: synced-but-failed = {synced}/{nf} = "
              f"{100 * synced / max(nf, 1):.0f}% of C's failures -> "
              f"{'profile matters (FIRES)' if synced > 0.2 * nf else 'footnote (holds)'}")
        # timing-error distribution C vs the options, and CFO error spread
        print("\n### fine-timing error distribution (all blocks, symbols) and fine-CFO |error|")
        print("| arm | SNR | exact (|e|<0.5) | +1 late | −1 early | gross (|e|≥2) | median |cfo err| Hz | 90th pct |")
        print("|---|---|---|---|---|---|---|---|")
        for a in ("C", "segT", "wideT", "pilotT", "opt", "opt2", "opt3", "noFC", "fcb"):
            for s in dec:
                c = recs.get((a, 8, "flutter", s, blocks))
                if c is None:
                    continue
                e = np.array([v if v is not None else np.nan for v in c["ts_err"]], dtype=float)
                ce = np.abs(np.array([v if v is not None else np.nan for v in c["cfo_err"]], dtype=float))
                print(f"| {a} | {s:+.0f} | {int(np.sum(np.abs(e) < 0.5))} | "
                      f"{int(np.sum((e >= 0.5) & (e < 2)))} | {int(np.sum((e <= -0.5) & (e > -2)))} | "
                      f"{int(np.sum(np.abs(e) >= 2))} | {np.nanmedian(ce):.2f} | "
                      f"{np.nanpercentile(ce, 90):.2f} |")
        # CPU ratios of the options
        print("\n### receive CPU, median per decode, ratio to C (a ratio, never a budget)")
        for a in ("segT", "fcb", "fbAll", "opt", "wideT", "pilotT", "opt2", "opt3", "gT"):
            rat = []
            for s in dec:
                c0, c1 = recs.get(("C", 8, "flutter", s, blocks)), recs.get((a, 8, "flutter", s, blocks))
                if c0 is not None and c1 is not None:
                    rat.append(np.median(c1["cpu"]) / max(np.median(c0["cpu"]), 1e-9))
            if rat:
                print(f"  {a}: {np.median(rat):.2f}x (per-SNR {', '.join(f'{r:.2f}' for r in rat)})")
    # ---- family
    fam = sorted({float(r["snr"]) for r in recs.values() if r["leg"] == "family"})
    if fam:
        blocks = max(r["blocks"] for r in recs.values() if r["leg"] == "family")
        print(f"\n## family — rungs v4-5/2/v4-7 `flutter`, {blocks} blocks/cell")
        print("| rung | arm | " + " | ".join(f"{s:+.0f}" for s in fam) + " | pooled +20…+26 | vs C w/l (p) |")
        print("|" + "---|" * (len(fam) + 4))
        hi = tuple(s for s in fam if s >= 20.0)
        for rung in (5, 6, 7):
            pc = _pool(recs, "C", rung, "flutter", hi, blocks)[0]
            for a in ARMS:
                cells = [recs.get((a, rung, "flutter", s, blocks)) for s in fam]
                if all(c is None for c in cells):
                    continue
                fers = " | ".join("-" if c is None else f"{c['fer']:.3f}" for c in cells)
                p, k, n = _pool(recs, a, rung, "flutter", hi, blocks)
                w = l = 0
                for s in fam:
                    c0, c1 = recs.get(("C", rung, "flutter", s, blocks)), recs.get((a, rung, "flutter", s, blocks))
                    if c0 is not None and c1 is not None:
                        ww, ll = paired(c0, c1); w += ww; l += ll
                print(f"| {rung} | {a} | {fers} | {p:.3f} ({k}/{n}) | {w}/{l} ({mc(w, l):.2g}) |")
            pt = _pool(recs, "gT", rung, "flutter", hi, blocks)[0]
            if np.isfinite(pc) and np.isfinite(pt) and pc > 0:
                print(f"D5 rung {rung}: gT leaves {100 * pt / pc:.0f}% of C's floor -> "
                      f"{'HOLDS' if pt <= 0.2 * pc else 'FIRES'}")
    # ---- cost
    cost = [r for r in recs.values() if r["leg"] == "cost"]
    if cost:
        blocks = max(r["blocks"] for r in cost)
        print(f"\n## cost — every coherent rung at its knee, {blocks} blocks/cell, option vs C "
              f"(won/lost, exact McNemar p); a cell lost at p < 0.05 fires D6")
        fired = []
        for a in COST_ARMS[1:]:
            print(f"\n### {a}")
            print("| channel | " + " | ".join(f"rung {r}" for r in range(9)) + " | pooled w/l (p) |")
            print("|" + "---|" * 11)
            for ch in COST_CHANNELS:
                cells = []
                W = L = 0
                for rung in range(9):
                    w = l = 0
                    txt = []
                    for s in KNEE_SNR[rung]:
                        c0, c1 = recs.get(("C", rung, ch, s, blocks)), recs.get((a, rung, ch, s, blocks))
                        if c0 is None or c1 is None:
                            continue
                        ww, ll = paired(c0, c1)
                        w += ww; l += ll
                        if ll > ww and mc(ww, ll) < 0.05:
                            fired.append((a, rung, ch, s, ww, ll))
                        txt.append(f"{c0['fer']:.2f}→{c1['fer']:.2f}")
                    cells.append(f"{w}/{l}" if txt else "-")
                    W += w; L += l
                print(f"| {ch} | " + " | ".join(cells) + f" | {W}/{L} ({mc(W, L):.2g}) |")
                if L > W:
                    fired.append((a, "pooled", ch, None, W, L))
        print("\nD6 cost: " + ("HOLDS — no option loses a cell at p < 0.05 and no pooled (option, channel) has losses > wins"
                              if not fired else "FIRES on: " + "; ".join(map(str, fired))))
    # ---- gate 11: the shipped receiver against the one before it, and against its own design
    report_gate11(recs)
    # ---- profile
    prof = [r for r in recs.values() if r["leg"] == "profile"] if False else []
    _ = prof


def report_gate11(recs: dict[tuple, dict]) -> None:
    """C (the shipped receiver, opt3 since gate 11) vs `pre11` (the receiver before it) on
    every cell both were run on, D6 applied with C as the option; and C vs the harness's own
    `opt3` patch, which must agree block for block up to the matched-filter window."""
    mc = stc.mcnemar_p
    cells = sorted({(r["rung"], r["channel"], float(r["snr"]), r["blocks"], r["leg"])
                    for r in recs.values() if r["arm"] == "C"})
    both = [c for c in cells if ("pre11",) + c[:4] in recs]
    if not both:
        return
    print("\n## gate 11 — the shipped receiver (C = opt3) against the receiver before it (pre11), "
          "paired block for block; a cell C LOSES at p < 0.05 fires D6")
    print("| leg | rung | channel | SNR | n | pre11 FER | C FER | C won/lost | p | C == opt3 patch |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    fired = []
    pooled: dict[tuple, list[int]] = {}
    cpu_rat = []
    for c in both:
        rung, ch, snr, blocks, leg = c
        r0, r1 = recs[("pre11",) + c[:4]], recs[("C",) + c[:4]]
        w, l = paired(r0, r1)
        p = mc(w, l)
        if l > w and p < 0.05:
            fired.append((leg, rung, ch, snr, w, l))
        key = (leg, ch)
        pooled.setdefault(key, [0, 0])
        pooled[key][0] += w; pooled[key][1] += l
        same = "-"
        r2 = recs.get(("opt3",) + c[:4])
        if r2 is not None:
            m = min(len(r1["ok"]), len(r2["ok"]))
            same = f"{int(np.sum(np.asarray(r1['ok'][:m]) == np.asarray(r2['ok'][:m])))}/{m}"
        if r0.get("cpu") and r1.get("cpu"):
            cpu_rat.append(np.median(r1["cpu"]) / max(np.median(r0["cpu"]), 1e-9))
        print(f"| {leg} | {rung} | {ch} | {snr:+.0f} | {blocks} | {r0['fer']:.3f} | {r1['fer']:.3f} | "
              f"{w}/{l} | {p:.2g} | {same} |")
    print("\npooled C won/lost vs pre11 (exact McNemar p):")
    for (leg, ch), (w, l) in sorted(pooled.items()):
        print(f"  {leg} {ch}: {w}/{l} ({mc(w, l):.2g})" + ("  <-- losses > wins" if l > w else ""))
    if cpu_rat:
        print(f"receive CPU, median per decode, C / pre11: median {np.median(cpu_rat):.2f}x, "
              f"range {min(cpu_rat):.2f}–{max(cpu_rat):.2f}x over {len(cpu_rat)} cells "
              f"(a ratio, never a budget)")
    print("D6 (gate 11): " + ("HOLDS — the shipped receiver loses no cell at p < 0.05"
                             if not fired else "FIRES on: " + "; ".join(map(str, fired))))


def report_profile(path: Path) -> None:
    rows = []
    if path.exists():
        with path.open() as fh:
            for line in fh:
                if line.strip():
                    r = json.loads(line)
                    if r.get("leg") == "profile":
                        rows.append(r)
    if not rows:
        return
    print(f"\n## profile — rung 3 `flutter` {rows[0]['snr']:+.0f} dB, first-iteration channel-LLR "
          f"sign-error rate by pilot block, failed blocks only ({len(rows)} rows)")
    print("| arm | class | block | ts err | cfo err | mean err | err by position decile (10 bins) | env dB by decile |")
    print("|---|---|---|---|---|---|---|---|")
    for r in rows:
        e = np.array([np.nan if v is None else v for v in r["err_by_block"]], dtype=float)
        v = np.array([np.nan if x is None else x for x in r["env_by_block_db"]], dtype=float)
        dec_e = [np.nanmean(x) for x in np.array_split(e, 10)]
        dec_v = [np.nanmean(x) for x in np.array_split(v, 10)]
        print(f"| {r['arm']} | {r['cls']} | {r['block']} | {r['ts_err']} | {r['cfo_err']} | "
              f"{np.nanmean(e):.3f} | " + " ".join(f"{x:.2f}" for x in dec_e) + " | "
              + " ".join(f"{x:+.0f}" for x in dec_v) + " |")
    # pooled: synced-but-failed blocks — error vs fade depth
    sb = [r for r in rows if r["cls"] == "synced-but-failed"]
    if sb:
        e = np.concatenate([[np.nan if v is None else v for v in r["err_by_block"]] for r in sb]).astype(float)
        v = np.concatenate([[np.nan if x is None else x for x in r["env_by_block_db"]] for r in sb]).astype(float)
        m = np.isfinite(e) & np.isfinite(v)
        if m.sum() > 4:
            rho = np.corrcoef(e[m], v[m])[0, 1]
            deep = e[m & (v < -6)].mean() if np.any(m & (v < -6)) else float("nan")
            shallow = e[m & (v > 0)].mean() if np.any(m & (v > 0)) else float("nan")
            print(f"\nsynced-but-failed ({len(sb)} blocks): error rate vs fade envelope, "
                  f"Pearson ρ = {rho:.2f}; mean error where env < −6 dB: {deep:.3f}, where env > 0 dB: {shallow:.3f}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("leg", nargs="?",
                    choices=("repro", "decompose", "family", "cost", "profile", "gate11"))
    ap.add_argument("--blocks", type=int, default=None)
    ap.add_argument("--snrs", type=str, default=None, help="comma list; decompose/family only")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--arms", type=str, default=None,
                    help="comma list of arms for decompose/family (default: the leg's own set)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--ref", type=Path, default=_REPO / "results" / "surface_through_chain.jsonl",
                    help="stored chain records for the block-for-block reproduction check")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args(argv)
    recs = load(a.out)
    if a.leg == "repro":
        run_tasks(repro_tasks(a.blocks or 128), a.out, a.jobs, recs)
    elif a.leg == "decompose":
        snrs = tuple(float(s) for s in a.snrs.split(",")) if a.snrs else (8.0, 14.0, 20.0, 26.0)
        arms = tuple(a.arms.split(",")) if a.arms else DECOMPOSE_ARMS
        run_tasks(decompose_tasks(a.blocks or 256, snrs, arms), a.out, a.jobs, recs)
    elif a.leg == "family":
        snrs = tuple(float(s) for s in a.snrs.split(",")) if a.snrs else (14.0, 20.0, 26.0)
        arms = tuple(a.arms.split(",")) if a.arms else FAMILY_ARMS
        run_tasks(family_tasks(a.blocks or 128, snrs, arms), a.out, a.jobs, recs)
    elif a.leg == "cost":
        arms = tuple(a.arms.split(",")) if a.arms else COST_ARMS
        run_tasks(cost_tasks(a.blocks or 64, arms), a.out, a.jobs, recs)
    elif a.leg == "gate11":
        # The validation the gate asked for: the doc's three legs on C / pre11 / opt3.
        arms = tuple(a.arms.split(",")) if a.arms else GATE11_ARMS
        tasks = (decompose_tasks(256, (8.0, 14.0, 20.0, 26.0), arms)
                 + family_tasks(128, (14.0, 20.0, 26.0), arms)
                 + cost_tasks(a.blocks or 64, arms))
        run_tasks(tasks, a.out, a.jobs, recs)
    elif a.leg == "profile":
        snr = float(a.snrs) if a.snrs else 20.0
        profile_leg(a.blocks or 256, snr, a.out.with_name("rung8_flutter_profile.jsonl"))
    if a.report or a.leg is None:
        report(load(a.out), a.ref)
        report_profile(a.out.with_name("rung8_flutter_profile.jsonl"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
