#!/usr/bin/env python3
"""Regenerate the coherent FER surface THROUGH THE STATION CHAIN, and compare it to the shipped one.

The shipped surface (`arq/fer_surface.py`, generator `run_goodput_selection_campaign.py`) is
measured at symbol-rate complex baseband by `link.demodulate(y, meta)` with the TRANSMITTER's
frame metadata: the frame position is given, there is no acquisition, no timing search and no
carrier offset. The deployable never gets that. It keys audio through `RungLink` at 48 kHz with
a keying bracket, the fade lands on the passband signal, the dial is off by a few Hz, and the
receiver has to FIND the frame in a listen window. `run_short_frame_chain.py` validated exactly
this chain for the split-baud family; this is the coherent family through the same chain, and
it asks one question per cell: is the number the controller prices on the number the station
sees? (2026-09-26 review, "Pricing is not honest end to end"; backlog P1.)

Three arms, so the answer decomposes:

  S  the campaign's own measurement (campaign config, campaign seeds) -- reproduces the shipped
     cell bit-identically or the harness is not validated (F0).
  B  baseband, same as S, but with the LADDER's `turbo_config` -- rungs 0-1 fly n_turbo=8
     where their `wide-*` rows were measured at 10, so S->B isolates the config gap.
  C  the station chain: RungLink.transmit_burst (keying bracket) -> Watterson on the analytic
     passband at 48 kHz (`make_profile(..., single_shot=True)`) -> +8 Hz dial -> the frame at a
     uniform random offset in a window 3x its key-down -> AWGN referenced to `tx_power` (active
     samples, the surface's convention) -> float32 -> RungLink.receive_burst.  B->C is the chain.

Seeds follow the campaign exactly: `seed_base + 100003 * round(10*snr) + block`, so a cell is
reproducible on its own and rungs at one (channel, SNR, block) share the draw.

Rung 3 (the anchor) has no shipped row; its B arm IS the campaign convention (its config equals
`safe-bpsk-r12` exactly) and is the row `fer_key` would point at. Nothing here writes to
`arq/fer_surface.py`; `--emit` writes a NEW module, `arq/fer_surface_chain.py`.

Two more chain arms (2026-09-27, `chain_surface_aligned_2026-09-27.md`) -- the ADAPTIVE
channel-estimate alignment merged default-off in `adaptive_alignment_2026-09-27.md`, so the
chain column can be priced with and without it:

  A  the chain with `RungLink(rung, tap_lead_max=4)` ("select": one pass at the lead the
     frame's own preamble selects, `QAMTurboConfig.tap_lead_tol` at its shipped default).
  F  the chain with `RungLink(rung, tap_lead_max=4, tap_lead_fallback=True)` ("fallback":
     the shipped P=0 pass first, the selected lead only where it fails to converge -- the
     variant the alignment doc recommends for a station).

The 2026-09-27 owner gate then made the fallback alignment the LADDER default (the energy-
gate fix was validated and did NOT land, `acq_gate_validation_2026-09-27.md`), so the arm
letters were re-cut around the receiver the published rows were measured with
(`CHAIN_LINK_KW`): C is now the bare `RungLink(rung)` = the SHIPPED receiver = F; L is the
legacy receiver (what C was before the gate, and what F0 reproduces); G/P carry the
peak-relative gate candidate; T/A/F keep their published meaning.

Chain-family arms requested together (C, T, A, F) are decoded on the SAME received audio
per block -- one transmit + fade + noise draw, several receivers -- so the per-block `ok`
arrays support an exact McNemar test between arms, not just a difference of two FERs. The
seed scheme is unchanged, so an A/F block is paired with the C block already in
`arq/fer_surface_chain.py` whether or not C is re-run alongside it (F0 below checks that a
re-run C reproduces the emitted cell exactly). `--emit-aligned` writes the A/F rows to a
SIBLING module, `arq/fer_surface_chain_aligned.py`; the existing chain module is not
rewritten.

Falsifiers for the aligned column, written before it ran (the doc carries the outcome):

  F0   a re-run C cell must reproduce `arq/fer_surface_chain.py`'s emitted FER exactly (same
       seeds => same audio => same decode); F must be byte-identical to C on every AWGN
       block above the waterfall (the fallback only fires on a failed pass).
  F1   F never loses to C: no (rung, channel, SNR) cell with lose > win at McNemar p < 0.05.
  F2   on `moderate`, pooled +18..+26, F closes >= 50% of the C -> genie gap on rungs 0 and 11
       (the alignment doc measured 55-64% at 160 frames) and rung 3 recovers to <= 0.15
       at +8/+12 (74% of the gap there).
  F3   the rung-3 rise with SNR survives alignment (the honest-pricing T arm climbed back to
       0.19-0.35 above +8 dB with a fixed lead of 2): F's rung-3 `moderate` FER at +20..+26
       is > 2x its +8 value. If F is FLAT, the "second mechanism" was the fixed lead's own
       span cost and needs no separate diagnosis.

Evidence class: `passband-sim` (arms C, T, A, F), `sim` (arms S, B).

    python scripts/run_surface_through_chain.py --rungs 0,11,3 --channels moderate --arms B,C
    python scripts/run_surface_through_chain.py --rungs coherent --channels moderate,good,awgn --arms C,A,F
    python scripts/run_surface_through_chain.py --report
    python scripts/run_surface_through_chain.py --emit arq/fer_surface_chain.py
    python scripts/run_surface_through_chain.py --emit-aligned arq/fer_surface_chain_aligned.py
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import multiprocessing as mp
import os
import subprocess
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

from arq.fer_surface import FER_SURFACE as SHIPPED  # noqa: E402
from arq.fer_surface import SNR_GRID_DB as SHIPPED_GRID  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from channel_sim import get_profile  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from channel_sim.watterson import WattersonChannel  # noqa: E402
from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402
from modem.turbo_qam import build_qam_link  # noqa: E402

SYMBOL_RATE = float(SHIPPED_SYMBOL_RATE)
CFO_HZ = 8.0            # the crawl surface's and the candidate-chain harness's dial offset
WINDOW_X = 3.0          # listen window as a multiple of the key-down
GUARD_S = 0.5           # the frame never starts or ends flush against the window edge
SEED_BASE = 20260826    # the campaign's default --seed
#: The grid extends the shipped one (4..26) down to -2 so the anchor's own floor (0.0 dB) is
#: inside it; the shipped comparison uses the shared points only.
GRID_DB: tuple[float, ...] = (-2.0, 0.0, 2.0) + tuple(SHIPPED_GRID)
#: `poor` (2 ms / 1 Hz) and `flutter` (0.5 ms / 10 Hz) are validation channels only
#: (`run_acq_gate_validation.py`); the emitted modules carry good/moderate/awgn.
CHANNEL_PROFILE = {"good": "ccir_good", "moderate": "ccir_moderate", "awgn": None,
                   "poor": "ccir_poor", "flutter": "flutter_10hz",
                   # C-poor Step 0 (`prd_poor_row_2026-12-10.md` §5): the 4 ms / 1 Hz instrument beside `poor`.
                   "4ms1hz": "watterson_4ms_1hz"}
COHERENT_RUNGS = tuple(i for i, p in enumerate(DEFAULT_LADDER) if p.mode == "turbo")
DEFAULT_OUT = _REPO / "results" / "surface_through_chain.jsonl"
#: The adaptive alignment's ceiling for arms A/F -- the value `adaptive_alignment_2026-09-27.md`
#: measured (`RungLink(rung, tap_lead_max=4)`); `tap_lead_tol` stays at the config's default.
#: Since the 2026-09-27 owner gate it is also the LADDER's default, so the bare `RungLink(rung)`
#: of arm C carries it (C == F) and arm L has to switch it off explicitly.
TAP_LEAD_MAX = 4
#: Arms decoded through the station chain; requested together they share each block's audio.
#:
#: The 2026-09-27/28 gates moved two receiver defaults (the adaptive alignment ON on
#: 2026-09-27, and the coarse detector's energy gate from the median/max rule to the
#: peak-relative one on 2026-09-28), so the arm letters were re-cut around the LEGACY receiver
#: rather than renamed under it, and every published arm names its gate EXPLICITLY:
#:
#:   L  the receiver every published chain row before 2026-09-27 was measured with: causal
#:      fit (`tap_lead_max=0`) and the legacy energy gate. Reproduces the pre-gate
#:      `FER_SURFACE_CHAIN` cell for cell (F0) and is what the emitted
#:      `FER_SURFACE_CHAIN_LEGACY` holds. (It was arm "C" before the gates.)
#:   T  L with a fixed lead of 2 -- the C2b diagnostic (`tap_lead_column_2026-09-23.md`).
#:   A  L with the alignment's `select` variant; F with its `fallback` variant -- the arms
#:      `chain_surface_aligned_2026-09-27.md` published (`arq/fer_surface_chain_aligned.py`),
#:      both on the legacy gate; F was the shipped receiver between the two gates.
#:   C  the bare `RungLink(rung)` -- the SHIPPED receiver: since 2026-09-28 the peak-relative
#:      gate (`ENERGY_GATE_FLOOR_FRAC` 0.05) with the fallback alignment, and since owner
#:      gate 11 the same day the `opt3` front end -- frame timing from every known symbol
#:      (`OTALinkConfig.fine_timing_ref = "known"`) and the list-decoding fallback over every
#:      lead (`QAMTurboConfig.tap_lead_fallback_all`), `rung8_flutter_floor_2026-09-28.md`.
#:      `FER_SURFACE_CHAIN` is this arm.
#:   Q  the receiver between the energy-gate landing and gate 11 (`arq.phy.RX_BEFORE_OPT3`:
#:      peak gate, fallback at the selector's lead, PN-preamble timing) -- what arm C named
#:      when the 2026-09-28 column was generated at 023d4f1, kept so the two columns pair
#:      block for block. (It was arm "C" between the two gates; P still names the same
#:      receiver on the explicit-override path.)
#:   G  the peak-relative energy gate ALONE (alignment off); P the same gate WITH the
#:      2026-09-27 alignment -- validated in `acq_gate_validation_2026-09-27.md` (0.02, two
#:      falsifiers fired) and `acq_gate_validation_2026-09-28.md` (0.05, none fired; landed).
CHAIN_ARMS = ("C", "Q", "L", "G", "P", "A", "F", "W", "K", "X", "Z")
#: Every arm but C was measured before owner gate 11 (2026-09-28), so each names the
#: PN-preamble timing explicitly (`fine_timing_ref="preamble"`); the bare rung times on
#: every known symbol since that gate.
LEGACY_RX: dict = {"tap_lead_max": 0, "acq_gate": "legacy", "fine_timing_ref": "preamble"}
CHAIN_LINK_KW: dict[str, dict] = {
    "C": {},
    "Q": {"tap_lead_fallback_all": False, "fine_timing_ref": "preamble"},
    "L": dict(LEGACY_RX),
    "G": {"tap_lead_max": 0, "acq_gate": "peak", "fine_timing_ref": "preamble"},
    "P": {"acq_gate": "peak", "tap_lead_max": TAP_LEAD_MAX, "tap_lead_fallback": True,
          "fine_timing_ref": "preamble"},
    "A": {"tap_lead_max": TAP_LEAD_MAX, "acq_gate": "legacy", "fine_timing_ref": "preamble"},
    "F": {"tap_lead_max": TAP_LEAD_MAX, "tap_lead_fallback": True, "acq_gate": "legacy",
          "fine_timing_ref": "preamble"},
    # W: the shipped receiver with the QRM prewhitening front end (`--whiten`), decoded on the
    # same audio as C -- does whitening cost anything on a fading channel with NO interferer?
    # (`prd_late_reply_2026-10-02.md`.) Measured 2026-10-02, before gate 11 landed, so it names
    # the PN-preamble timing like every other pre-gate arm.
    "W": {"whiten": True, "fine_timing_ref": "preamble"},
    # K: C with the CFO-wrap aliases ranked on every known symbol of the frame
    # (`OTALinkConfig.cfo_wrap_ref="known"`), measured 2026-10-08 before it was made a default
    # (`docs/bench_results/p_mid_cfo_wrap_2026-10-08.md`).
    "K": {"cfo_wrap_ref": "known"},
    # X: C with the 12-tap equalizer of the station's `--taps 12` OPT-IN (its default was 12 from
    # the 2026-09-13 gate until the 2026-09-27 gate put it back to the ladder's 6). Least squares needs pilot runs of 2L - 1 = 23 symbols and the dense / lean
    # runs are 20 / 12, so X tracks from the preamble alone (`modem/turbo_qam.py`
    # `_min_run_for`); measured 2026-10-09, PRD `prd_engineered_ladder_2026-10-09.md` Step 1.
    "X": {"n_taps": 12},
    # Z: C on the station's fractionally-spaced (T/2) receiver (`RungLink(frac_spaced=True)`, the
    # station's `--t2` default since the 2026-09-13 gate). Every emitted row is arm C, the bare
    # symbol-spaced receiver; Z decodes the same audio so the two pair block for block (T-qam path
    # step 5, `prd_top_rung_2026-10-14.md` section 7, 2026-10-14).
    "Z": {"frac_spaced": True},
}
#: The `fer_key`-less anchor's genie reference is the baseband arm B (the surface's own
#: convention); every other coherent rung's is the shipped surface row (measured identically).
ARM_LABEL = {"S": "shipped", "B": "baseband", "C": "chain (shipped rx)", "Q": "chain rx before opt3",
             "L": "chain legacy rx", "G": "chain peak-gate only", "P": "chain peak-gate+fallback4",
             "A": "chain+select4", "F": "chain+fallback4",
             "W": "chain+whiten (pre-opt3 timing)", "K": "chain+known-symbol CFO wrap",
             "X": "chain, 12 taps (station default)", "Z": "chain, T/2 (the station's receiver)"}


def _campaign():
    spec = importlib.util.spec_from_file_location(
        "_camp", _REPO / "scripts" / "run_goodput_selection_campaign.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_camp"] = mod
    spec.loader.exec_module(mod)
    return mod


def campaign_key(rung: int) -> str:
    """The campaign rung whose config the ladder rung flies (fer_key, or safe-bpsk-r12 for 3)."""
    p = DEFAULT_LADDER[rung]
    return p.fer_key if p.fer_key is not None else "safe-bpsk-r12"


# ----------------------------------------------------------------------------------------- #
# The three arms
# ----------------------------------------------------------------------------------------- #
def _seed(snr: float, b: int) -> int:
    return SEED_BASE + 100003 * int(round(snr * 10)) + b


def baseband(cfg, channel: str, snr: float, blocks: int) -> np.ndarray:
    """`run_goodput_selection_campaign._measure`, line for line, for one config (arms S and B)."""
    link = build_qam_link(cfg)
    code = link.code
    P = None if channel == "awgn" else get_profile(channel)
    ok = np.empty(blocks, dtype=bool)
    for b in range(blocks):
        rng = np.random.default_rng(_seed(snr, b))
        m = rng.integers(0, 2, code.k)
        stream, meta = link.modulate(m)
        p_tx = tx_power(stream)
        faded = stream if P is None else WattersonChannel(P, fs=SYMBOL_RATE, rng=rng).apply(stream)
        y, s2 = add_snr4k_noise(faded, p_tx, snr, SYMBOL_RATE, rng)
        res = link.demodulate(y, meta, noise_var=s2, true_message=m)
        ok[b] = not np.any(res.message_bits != m)
    return ok


def chain_audio(link, channel: str, snr: float, b: int) -> tuple[np.ndarray, np.ndarray, int]:
    """One block's received window: (bits, noisy float32 audio, frame offset in samples).

    The station chain, structure after `run_short_frame_chain.trial`: RungLink.transmit_burst
    (48 kHz, its own keying bracket) -> the Watterson fade on the analytic passband, noiseless
    -> +CFO_HZ dial on the same analytic signal -> the frame at a uniform random offset inside
    a WINDOW_X x key-down window -> AWGN referenced to `tx_power` of the keyed samples (the
    surface's convention) -> float32. The RNG is seeded on (snr, block) only, never on the
    receiver, so every arm decodes the identical array.
    """
    from channel_sim.profiles import compose, dial_offset_hz, make_profile

    fs = float(link.fs)
    prof = CHANNEL_PROFILE[channel]
    seed = _seed(snr, b)
    rng = np.random.default_rng(seed)
    bits = rng.integers(0, 2, link.k)
    tx = link.transmit_burst([bits])                   # 48 kHz, RungLink's own bracket
    p_tx = tx_power(tx)                                # active samples only (surface convention)
    # Fade the frame alone, noiseless; the dial offset rides on the same analytic signal.
    if prof is None:
        fading = partial(dial_offset_hz, fs=fs, offset_hz=CFO_HZ)(lambda x: x)
    else:
        fading = compose(make_profile(prof, fs, snr4k_db=None, seed=seed, single_shot=True),
                         partial(dial_offset_hz, fs=fs, offset_hz=CFO_HZ))
    faded = fading(tx)
    win_n = int(round(WINDOW_X * tx.size))
    lo = int(GUARD_S * fs)
    hi = max(lo + 1, win_n - faded.size - lo)
    off = int(rng.integers(lo, hi))
    window = np.zeros(win_n)
    window[off:off + faded.size] = faded
    noisy, _ = add_snr4k_noise(window, p_tx, float(snr), fs, rng=rng)
    return bits, noisy.astype(np.float32), off


def _decode_ok(link, noisy: np.ndarray, bits: np.ndarray) -> bool:
    rx, _info = link.receive_burst(noisy, 1)
    got = rx[0].bits if rx and rx[0].bits is not None else None
    return bool(got is not None and np.asarray(got).size >= bits.size
                and np.array_equal(np.asarray(got, dtype=int)[:bits.size], bits))


def chain_group(rung: int, channel: str, snr: float, blocks: int,
                arms: tuple[str, ...] = ("C",)) -> dict[str, dict]:
    """The station chain for several receiver arms on ONE audio draw per block.

    Arm C is the shipped receiver; T is the fixed-lead DIAGNOSTIC C2b measured
    (`tap_lead_column_2026-09-23.md`; refused as a default on `poor`); A and F are the adaptive
    alignment's `select` and `fallback` variants (`adaptive_alignment_2026-09-27.md`), all as
    `RungLink` constructor arguments (`CHAIN_LINK_KW`). Every arm is receiver-only, so the
    transmitted audio is byte-identical across arms and the pairing is exact.

    Returns ``{arm: {"ok": [...], "lead": [...], "fb": [...]}}``; ``lead`` is the tap lead the
    receiver actually decoded at (0 for C, 2 for T, the selector's choice for A, the lead that
    produced the returned result for F) and ``fb`` is 1 where F spent its second pass.
    """
    from arq.phy import RungLink

    links = {a: RungLink(rung, **CHAIN_LINK_KW[a]) for a in arms}
    out = {a: {"ok": [], "lead": [], "fb": [],
               "tap_lead_max": int(links[a].ota.turbo.cfg.tap_lead_max),
               "acq_gate": str(links[a].ota.cfg.acq_gate)} for a in arms}
    for b in range(blocks):
        bits, noisy, _off = chain_audio(links[arms[0]], channel, snr, b)
        for a in arms:
            link = links[a]
            out[a]["ok"].append(int(_decode_ok(link, noisy, bits)))
            turbo = link.ota.turbo
            out[a]["lead"].append(int(getattr(turbo, "_tap_lead_chosen", 0)))
            out[a]["fb"].append(int(bool(getattr(turbo, "_tap_lead_fallback_used", False))))
    return out


def chain(rung: int, channel: str, snr: float, blocks: int) -> np.ndarray:
    """The station chain on the LEGACY receiver (arm L); see :func:`chain_group`. Kept with its pre-gate
    meaning for the harnesses that call it."""
    return np.asarray(chain_group(rung, channel, snr, blocks, ("L",))["L"]["ok"], dtype=bool)


def _record(t: dict, arm: str, ok, t0: float, extra: dict | None = None) -> dict:
    ok = np.asarray(ok, dtype=bool)
    return {**{k: v for k, v in t.items() if k != "arms"}, "arm": arm, "seed_base": SEED_BASE,
            "decoded": int(ok.sum()), "fer": float(1.0 - ok.mean()),
            "ok": [int(v) for v in ok], "cpu_s": round(time.process_time() - t0, 2),
            "cfo_hz": CFO_HZ if arm in CHAIN_ARMS else 0.0,
            "evidence": "passband-sim" if arm in CHAIN_ARMS else "sim", **(extra or {})}


def _task(t: dict) -> list[dict]:
    """One cell for one or more arms; chain arms in one task share each block's audio."""
    arms, rung, channel, snr, blocks = t["arms"], t["rung"], t["channel"], t["snr"], t["blocks"]
    t0 = time.process_time()
    out = []
    plain = [a for a in arms if a not in CHAIN_ARMS]
    grouped = tuple(a for a in arms if a in CHAIN_ARMS)
    for arm in plain:
        if arm == "S":
            camp = _campaign()
            cfg = {r.name: r for r in camp.RUNGS}[campaign_key(rung)].config()
            ok = baseband(cfg, channel, snr, blocks)
        elif arm == "B":
            ok = baseband(DEFAULT_LADDER[rung].turbo_config, channel, snr, blocks)
        else:
            raise ValueError(arm)
        out.append(_record(t, arm, ok, t0))
        t0 = time.process_time()
    if grouped:
        res = chain_group(rung, channel, snr, blocks, grouped)
        cpu = time.process_time() - t0
        for arm in grouped:
            # `cpu_s` is the group's time shared equally (the audio is built once for all of
            # them and per-arm decode time is not separated); `group_cpu_s` is the whole.
            extra = {"lead": res[arm]["lead"], "fb": res[arm]["fb"], "group": list(grouped),
                     "group_cpu_s": round(cpu, 2), "cpu_s": round(cpu / len(grouped), 2),
                     "tap_lead_max": res[arm]["tap_lead_max"],
                     "acq_gate": res[arm]["acq_gate"]}
            out.append(_record(t, arm, res[arm]["ok"], t0, extra))
    return out


# ----------------------------------------------------------------------------------------- #
# Records, statistics, report
# ----------------------------------------------------------------------------------------- #
def _key(r: dict) -> tuple:
    return (r["arm"], int(r["rung"]), r["channel"], float(r["snr"]), int(r["blocks"]))


def load(path: Path) -> dict[tuple, dict]:
    out: dict[tuple, dict] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                out[_key(r)] = r
    return out


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def delta_ci(k1: int, n1: int, k2: int, n2: int, z: float = 1.96) -> tuple[float, float, float]:
    """(p1 - p2, lo, hi): normal-approximation CI on a difference of independent proportions."""
    p1, p2 = k1 / n1, k2 / n2
    se = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    return (p1 - p2, p1 - p2 - z * se, p1 - p2 + z * se)


def shipped_fer(rung: int, channel: str, snr: float) -> float | None:
    key = DEFAULT_LADDER[rung].fer_key
    if key is None or channel not in SHIPPED.get(key, {}) or snr not in SHIPPED_GRID:
        return None
    return float(SHIPPED[key][channel][SHIPPED_GRID.index(snr)])


def mcnemar_p(win: int, lose: int) -> float:
    """Exact two-sided McNemar on the discordant pairs (binomial, p = 0.5)."""
    from scipy.stats import binomtest
    n = win + lose
    if n == 0:
        return 1.0
    return float(binomtest(min(win, lose), n, 0.5, alternative="two-sided").pvalue)


def paired(a: dict | None, b: dict | None) -> tuple[int, int]:
    """(a wins, a loses) over the per-block `ok` arrays of two records of one cell."""
    if a is None or b is None:
        return (0, 0)
    oa, ob = np.asarray(a["ok"], dtype=bool), np.asarray(b["ok"], dtype=bool)
    return int(np.sum(oa & ~ob)), int(np.sum(~oa & ob))


def emitted_chain_fer(rung: int, channel: str, snr: float, var: str = "legacy") -> float | None:
    """A chain FER already published in `arq/fer_surface_chain.py`, for F0 and pairing.

    ``var="legacy"`` is the pre-2026-09-27 receiver's column (arm L): ``FER_SURFACE_CHAIN_LEGACY``
    once the module has been re-emitted with the shipped receiver, else ``FER_SURFACE_CHAIN``
    itself (the module as published before the gates, when that WAS the legacy receiver).
    ``var="shipped"`` is ``FER_SURFACE_CHAIN`` (arm C after the re-emit)."""
    try:
        import arq.fer_surface_chain as mod
    except ImportError:
        return None
    if var == "legacy":
        table = getattr(mod, "FER_SURFACE_CHAIN_LEGACY", None) or mod.FER_SURFACE_CHAIN
    else:
        table = mod.FER_SURFACE_CHAIN
    name = DEFAULT_LADDER[rung].name
    if name not in table or channel not in table[name] or snr not in mod.SNR_GRID_DB:
        return None
    return float(table[name][channel][mod.SNR_GRID_DB.index(snr)])


def genie_fer(recs: dict[tuple, dict], rung: int, channel: str, snr: float, blocks: int) -> float | None:
    """The genie-timed reference for a cell: the shipped surface row where the rung has one,
    else the baseband arm B (this run's, or the emitted `FER_SURFACE_BASEBAND`)."""
    s = shipped_fer(rung, channel, snr)
    if s is not None:
        return s
    r = recs.get(("B", rung, channel, snr, blocks))
    if r is not None:
        return 1.0 - r["decoded"] / r["blocks"]
    try:
        from arq.fer_surface_chain import FER_SURFACE_BASEBAND, SNR_GRID_DB
    except ImportError:
        return None
    name = DEFAULT_LADDER[rung].name
    if name in FER_SURFACE_BASEBAND and channel in FER_SURFACE_BASEBAND[name] and snr in SNR_GRID_DB:
        return float(FER_SURFACE_BASEBAND[name][channel][SNR_GRID_DB.index(snr)])
    return None


def first_at_or_below(recs: dict[tuple, dict], arm: str, rung: int, channel: str,
                      blocks: int, fer: float = 0.10) -> float | None:
    """Lowest grid SNR at which `arm` reads FER <= `fer` (None = never on the grid)."""
    for snr in GRID_DB:
        r = recs.get((arm, rung, channel, snr, blocks))
        if r is not None and 1.0 - r["decoded"] / r["blocks"] <= fer:
            return snr
    return None


def aligned_summary(recs: dict[tuple, dict], blocks: int, top: tuple[float, ...] | None = None,
                    ref: str = "L", arms: tuple[str, ...] = ("A", "F", "G", "C")) -> list[dict]:
    """Per (rung, channel): the reference arm and every requested arm pooled over the top-5
    shipped grid points against the genie reference, the first FER <= 0.10 SNR per arm, the
    fraction of the ref -> genie gap each arm closes, paired McNemar against ``ref``, and the
    F0 checks. Printed AND returned (the doc's tables are generated from the return value).

    ``ref`` defaults to L, the legacy receiver every published chain row was measured with;
    before the 2026-09-27 gates that receiver was arm C and this function compared A/F to it.
    """
    top = tuple(SHIPPED_GRID[-5:]) if top is None else top
    rows = []
    arms = tuple(a for a in arms if any(k[0] == a for k in recs))
    rungs = sorted({k[1] for k in recs if k[0] in arms})
    channels = [c for c in ("moderate", "good", "awgn", "poor", "4ms1hz", "flutter") if any(k[2] == c for k in recs)]
    print(f"\n=== arm summary vs {ref}: pooled +{top[0]:.0f}..+{top[-1]:.0f} dB, {blocks} blocks/cell ===")
    head = f"{'rung':>4} {'chan':>8} {ref:>7} " + " ".join(f"{a:>7}" for a in arms) + f" {'genie':>7} "
    head += " ".join(f"{a + ' gap%':>7}" for a in arms) + f" {ref + '<=.10':>7} "
    head += " ".join(f"{a + '<=.10':>7}" for a in arms) + " "
    head += " ".join(f"{a + ' vs ' + ref + ' w/l':>14} {'p':>8} {'cells lost':>10}" for a in arms)
    head += f" {'F0 ' + ref:>6} {'F0 awgn':>8}"
    print(head)
    fmt = lambda v: "--" if v is None else f"{v:.3f}"          # noqa: E731
    pct = lambda v: "--" if v is None else f"{100*v:.0f}"      # noqa: E731
    snr_txt = lambda v: "never" if v is None else f"{v:+.0f}"  # noqa: E731
    for rung in rungs:
        for ch in channels:
            cell = {}
            for arm in (ref,) + arms:
                rs = [recs.get((arm, rung, ch, x, blocks)) for x in top]
                cell[arm] = (None if not all(rs) else
                             (sum(r["blocks"] - r["decoded"] for r in rs), sum(r["blocks"] for r in rs)))
            gs = [genie_fer(recs, rung, ch, x, blocks) for x in top]
            g = None if any(v is None for v in gs) else float(np.mean(gs))
            fer = {a: (v[0] / v[1] if v else None) for a, v in cell.items()}
            gap, paired_stats = {}, {}
            for a in arms:
                if fer[ref] is not None and fer[a] is not None and g is not None and fer[ref] > g:
                    gap[a] = (fer[ref] - fer[a]) / (fer[ref] - g)
                else:
                    gap[a] = None
                # Paired over the WHOLE grid, and the count of cells where the arm loses significantly.
                w = l = losing = 0
                for snr in GRID_DB:
                    cw, cl = paired(recs.get((a, rung, ch, snr, blocks)), recs.get((ref, rung, ch, snr, blocks)))
                    w += cw; l += cl
                    if cl > cw and mcnemar_p(cw, cl) < 0.05:
                        losing += 1
                paired_stats[a] = (w, l, mcnemar_p(w, l), losing)
            # F0: the re-run reference must reproduce the emitted legacy cell; on AWGN above the
            # waterfall (>= +8 dB is above every coherent rung's AWGN knee) the fallback arm F
            # must equal L block for block (the fallback only fires on a failed pass).
            f0c = []
            for snr in GRID_DB:
                r = recs.get((ref, rung, ch, snr, blocks)); e = emitted_chain_fer(rung, ch, snr, "legacy")
                if r is not None and e is not None and blocks == 256:
                    f0c.append(abs(round(1.0 - r["decoded"] / r["blocks"], 4) - e) <= 5e-5)
            f0c_txt = ("--" if not f0c else ("OK" if all(f0c) else f"BAD{f0c.count(False)}"))
            f0a_txt = "--"
            if ch == "awgn" and "F" in arms:
                diff = 0; n_awgn = 0
                for snr in GRID_DB:
                    if snr < 8.0:
                        continue
                    rc, rf = recs.get((ref, rung, ch, snr, blocks)), recs.get(("F", rung, ch, snr, blocks))
                    if rc is not None and rf is not None:
                        diff += int(np.sum(np.asarray(rc["ok"]) != np.asarray(rf["ok"]))); n_awgn += 1
                f0a_txt = ("--" if not n_awgn else ("OK" if diff == 0 else f"DIFF{diff}"))
            first = {a: first_at_or_below(recs, a, rung, ch, blocks) for a in (ref,) + arms}
            line = f"{rung:>4} {ch:>8} {fmt(fer[ref]):>7} " + " ".join(f"{fmt(fer[a]):>7}" for a in arms)
            line += f" {fmt(g):>7} " + " ".join(f"{pct(gap[a]):>7}" for a in arms)
            line += f" {snr_txt(first[ref]):>7} " + " ".join(f"{snr_txt(first[a]):>7}" for a in arms) + " "
            line += " ".join(f"{str(paired_stats[a][0]) + '/' + str(paired_stats[a][1]):>14} "
                             f"{paired_stats[a][2]:>8.2g} {paired_stats[a][3]:>10}" for a in arms)
            line += f" {f0c_txt:>6} {f0a_txt:>8}"
            print(line)
            row = {"rung": rung, "channel": ch, "ref": ref, f"fer_{ref}": fer[ref], "genie": g,
                   f"first_{ref}": first[ref], f"f0_{ref}": f0c_txt, "f0_awgn": f0a_txt}
            for a in arms:
                w, l, p, losing = paired_stats[a]
                row.update({f"fer_{a}": fer[a], f"gap_{a}": gap[a], f"first_{a}": first[a],
                            f"{a}_vs_{ref}_win": w, f"{a}_vs_{ref}_lose": l, f"{a}_vs_{ref}_p": p,
                            f"cells_{a}_loses": losing})
            # Backward-compatible keys for the aligned doc's grader (F vs its reference).
            if "F" in arms:
                row.update({"fer_C": fer[ref], "fer_F": fer["F"], "gap_F": gap["F"],
                            "first_C": first[ref], "first_F": first["F"],
                            "F_vs_C_win": paired_stats["F"][0], "F_vs_C_lose": paired_stats["F"][1],
                            "F_vs_C_p": paired_stats["F"][2], "cells_F_loses": paired_stats["F"][3],
                            "f0_C": f0c_txt})
                if "A" in arms:
                    row.update({"fer_A": fer["A"], "gap_A": gap["A"], "first_A": first["A"]})
            rows.append(row)
    return rows


def report(recs: dict[tuple, dict], blocks: int) -> None:
    rungs = sorted({k[1] for k in recs})
    channels = [c for c in ("awgn", "good", "moderate") if any(k[2] == c for k in recs)]
    print(f"blocks/cell = {blocks}; FER as fail/N with 95% Wilson CI; S = shipped surface value")
    for rung in rungs:
        name = DEFAULT_LADDER[rung].name
        for ch in channels:
            print(f"\nrung {rung} {name}  channel={ch}")
            print(f"{'SNR':>5} {'S shipped':>10} {'S-repro':>16} {'B base(deployed)':>18} "
                  f"{'L chain legacy':>18} {'C chain SHIPPED':>18} {'G gate-only':>18} "
                  f"{'T chain+lead2':>18} {'A chain+select4':>18} {'F chain+fallback4':>18} "
                  f"{'C-S delta [CI]':>24} {'C-B delta [CI]':>24} {'C vs L w/l p':>16}")
            for snr in GRID_DB:
                s = shipped_fer(rung, ch, snr)
                cells = {}
                for arm in "SBLCGTAF":
                    r = recs.get((arm, rung, ch, snr, blocks))
                    cells[arm] = r
                row = [f"{snr:+5.0f}", f"{s:10.4f}" if s is not None else f"{'--':>10}"]
                for arm in "SBLCGTAF":
                    r = cells[arm]
                    if r is None:
                        row.append(f"{'--':>18}" if arm != "S" else f"{'--':>16}")
                        continue
                    n = r["blocks"]; f = n - r["decoded"]
                    lo, hi = wilson(f, n)
                    txt = f"{f/n:.4f} [{lo:.3f},{hi:.3f}]"
                    row.append(f"{txt:>18}" if arm != "S" else f"{txt:>16}")
                c = cells["C"]; b = cells["B"]
                for ref in ((None if s is None else s), b):
                    if c is None or ref is None:
                        row.append(f"{'--':>24}"); continue
                    n = c["blocks"]; fc = n - c["decoded"]
                    if isinstance(ref, dict):
                        d, lo, hi = delta_ci(fc, n, ref["blocks"] - ref["decoded"], ref["blocks"])
                    else:
                        d, lo, hi = delta_ci(fc, n, int(round(ref * 256)), 256)
                    row.append(f"{d:+.3f} [{lo:+.3f},{hi:+.3f}]".rjust(24))
                w, l = paired(cells["C"], cells["L"])
                row.append((f"{w}/{l} {mcnemar_p(w, l):.2g}" if cells["C"] and cells["L"] else "--").rjust(16))
                print(" ".join(row))
            # F1 statistic: pooled top-5 shipped grid points, chain vs shipped, Fisher exact.
            top = [x for x in SHIPPED_GRID[-5:]]
            cs = [recs.get(("C", rung, ch, x, blocks)) for x in top]
            ss = [shipped_fer(rung, ch, x) for x in top]
            if all(cs) and all(v is not None for v in ss):
                from scipy.stats import fisher_exact
                fc = sum(r["blocks"] - r["decoded"] for r in cs); nc = sum(r["blocks"] for r in cs)
                fs_ = int(round(sum(v * 256 for v in ss))); ns = 256 * len(top)
                p = fisher_exact([[fc, nc - fc], [fs_, ns - fs_]])[1]
                print(f"  pooled +{top[0]:.0f}..+{top[-1]:.0f}: chain {fc}/{nc} = {fc/nc:.3f}  "
                      f"shipped {fs_}/{ns} = {fs_/ns:.3f}  Fisher p = {p:.2e}  "
                      f"{'CHAIN WORSE' if fc/nc > fs_/ns else 'chain not worse'}")
            # F0: the S arm must reproduce the shipped row bit-identically.
            srep = [(x, recs.get(("S", rung, ch, x, blocks))) for x in SHIPPED_GRID]
            have = [(x, r) for x, r in srep if r is not None and shipped_fer(rung, ch, x) is not None]
            if have and blocks == 256:
                # The emitter rounds to 4 decimals; identity is to that rounding.
                bad = [(x, r["fer"], shipped_fer(rung, ch, x)) for x, r in have
                       if abs(round(r["fer"], 4) - shipped_fer(rung, ch, x)) > 5e-5]
                print(f"  F0 S-repro vs shipped over {len(have)} points: "
                      + ("IDENTICAL (to the emitter's 4-decimal rounding)" if not bad
                         else f"MISMATCH at {bad}"))


def _git_rev() -> str:
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                           text=True, timeout=5, cwd=_REPO)
        return r.stdout.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def carry_forward(surf: dict[str, dict[str, dict[str, tuple]]]) -> int:
    """Fill rows the records cannot rebuild from the module being replaced; return how many.

    The LEGACY and BASEBAND columns were last measured on 2026-09-28 and their records are not
    kept, so an emit from today's records alone would silently drop 45 of the module's 72 rows
    (found 2026-10-08 before appending rung 10). A carried row is copied verbatim and only on
    the same grid; a row the records DO rebuild always wins over the old one."""
    import arq.fer_surface_chain as old

    if tuple(old.SNR_GRID_DB) != tuple(GRID_DB):
        return 0
    n = 0
    for arm, prev in (("C", old.FER_SURFACE_CHAIN), ("L", old.FER_SURFACE_CHAIN_LEGACY),
                      ("B", old.FER_SURFACE_BASEBAND)):
        for name, chans in prev.items():
            for ch, row in chans.items():
                if ch not in surf[arm].get(name, {}):
                    surf[arm].setdefault(name, {})[ch] = tuple(row)
                    n += 1
    return n


def emit(recs: dict[tuple, dict], blocks: int, dst: Path) -> int:
    """Write `arq/fer_surface_chain.py`: complete rows only, keyed by LADDER RUNG NAME.

    ``FER_SURFACE_CHAIN`` is arm C, the SHIPPED receiver (since the 2026-09-27 gates: the
    peak-relative energy gate plus the fallback alignment); ``FER_SURFACE_CHAIN_LEGACY`` is arm
    L, the receiver every chain row before those gates was measured with, kept in the module
    so the two columns stay paired block for block; ``FER_SURFACE_BASEBAND`` is arm B."""
    surf: dict[str, dict[str, dict[str, tuple]]] = {"C": {}, "L": {}, "B": {}}
    for arm in ("C", "L", "B"):
        for rung in COHERENT_RUNGS:
            name = DEFAULT_LADDER[rung].name
            for ch in ("good", "moderate", "awgn"):
                row = [recs.get((arm, rung, ch, snr, blocks)) for snr in GRID_DB]
                if all(row):
                    surf[arm].setdefault(name, {})[ch] = tuple(
                        round(1.0 - r["decoded"] / r["blocks"], 4) for r in row)
    carried = carry_forward(surf)
    lines = [
        '"""Coherent FER surface regenerated THROUGH THE STATION CHAIN -- FER(rung, channel, SNR@4k).',
        "",
        "GENERATED by ``scripts/run_surface_through_chain.py --emit``. Do not edit by hand.",
        "",
        "NOT the shipped surface. ``arq/fer_surface.py`` is what the controller prices on; this",
        "module holds the same cells measured through ``RungLink`` at 48 kHz with the keying",
        "bracket, the fade on the analytic passband, an 8 Hz dial offset, the frame at a random",
        "offset in a 3x listen window, and noise referenced to ``tx_power`` (evidence class",
        "``passband-sim``). ``FER_SURFACE_CHAIN`` is the SHIPPED receiver -- the bare",
        "``RungLink(rung)``, which since the 2026-09-27 owner gate carries the adaptive",
        "channel-estimate alignment (``tap_lead_max=4, tap_lead_fallback=True``), since",
        "2026-09-28 the peak-relative coarse-acquisition energy gate (``acq_gate='peak'``,",
        "``ENERGY_GATE_FLOOR_FRAC`` 0.05; ``docs/bench_results/acq_gate_validation_2026-09-28.md``)",
        "and since owner gate 11 the same day the ``opt3`` front end: frame timing from every",
        "known symbol (``OTALinkConfig.fine_timing_ref='known'``) and the list-decoding",
        "fallback over every lead (``QAMTurboConfig.tap_lead_fallback_all``;",
        "``docs/bench_results/rung8_flutter_floor_2026-09-28.md``).",
        "``FER_SURFACE_CHAIN_LEGACY`` is the receiver every chain row before those gates was",
        "measured with (``RungLink(rung, tap_lead_max=0, acq_gate='legacy')``), same seeds,",
        "so the two are paired block for block (``docs/bench_results/",
        "acq_gate_validation_2026-09-27.md``). ``FER_SURFACE_BASEBAND`` is the same cells at",
        "symbol-rate baseband with the LADDER's own ``turbo_config`` (``sim``), the shipped",
        "convention. Rows are keyed by ladder rung NAME because rung 3 has no ``fer_key``.",
        "Replacing the shipped surface with any of these is an owner gate",
        "(``docs/bench_results/honest_pricing_2026-09-27.md``).",
        "",
        f"Regenerated {time.strftime('%Y-%m-%d')} at git {_git_rev()}: {blocks} blocks/cell, seeds",
        f"``{SEED_BASE} + 100003*round(10*snr) + block`` (the campaign's), CFO {CFO_HZ:g} Hz,",
        f"window {WINDOW_X:g}x key-down, guard {GUARD_S:g} s, symbol rate {SYMBOL_RATE:.0f} Bd.",
        f"{carried} row(s) carried unchanged from the previous module (no records on disk to",
        "rebuild them; `carry_forward`).",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        '__all__ = ["FER_SURFACE_CHAIN", "FER_SURFACE_CHAIN_LEGACY", "FER_SURFACE_BASEBAND",',
        '           "SNR_GRID_DB", "CHANNELS", "BLOCKS", "GENERATED_AT_SYMBOL_RATE", "CFO_HZ"]',
        "",
        f"GENERATED_AT_SYMBOL_RATE: float = {SYMBOL_RATE!r}",
        f"CFO_HZ: float = {CFO_HZ!r}",
        f"BLOCKS: int = {blocks}",
        f"SNR_GRID_DB: tuple[float, ...] = {tuple(float(x) for x in GRID_DB)!r}",
        "CHANNELS: tuple[str, ...] = ('good', 'moderate', 'awgn')",
        "",
    ]
    for arm, var in (("C", "FER_SURFACE_CHAIN"), ("L", "FER_SURFACE_CHAIN_LEGACY"),
                     ("B", "FER_SURFACE_BASEBAND")):
        lines.append(f"# {{ladder rung name: {{channel: (FER at each SNR in SNR_GRID_DB, ...)}}}}")
        lines.append(f"{var}: dict[str, dict[str, tuple[float, ...]]] = {{")
        for name in sorted(surf[arm]):
            lines.append(f"    {name!r}: {{")
            for ch in ("good", "moderate", "awgn"):
                if ch in surf[arm][name]:
                    lines.append(f"        {ch!r}: {surf[arm][name][ch]!r},")
            lines.append("    },")
        lines.append("}")
        lines.append("")
    dst.write_text("\n".join(lines))
    n = sum(len(v) for v in surf["C"].values())
    print(f"wrote {dst}: {n} shipped chain rows, {sum(len(v) for v in surf['L'].values())} legacy "
          f"chain rows, {sum(len(v) for v in surf['B'].values())} baseband rows")
    return 0


def emit_aligned(recs: dict[tuple, dict], blocks: int, dst: Path) -> int:
    """Write `arq/fer_surface_chain_aligned.py`: the A/F chain rows, complete rows only, keyed
    by LADDER RUNG NAME like the chain module. The existing chain module is left alone."""
    surf: dict[str, dict[str, dict[str, tuple]]] = {"F": {}, "A": {}}
    leads: dict[str, dict[str, list[int]]] = {}
    for arm in ("F", "A"):
        for rung in COHERENT_RUNGS:
            name = DEFAULT_LADDER[rung].name
            for ch in ("good", "moderate", "awgn"):
                row = [recs.get((arm, rung, ch, snr, blocks)) for snr in GRID_DB]
                if all(row):
                    surf[arm].setdefault(name, {})[ch] = tuple(
                        round(1.0 - r["decoded"] / r["blocks"], 4) for r in row)
                    if arm == "A":
                        hist = [0] * (TAP_LEAD_MAX + 1)
                        for r in row:
                            for v in r.get("lead", []):
                                hist[int(v)] += 1
                        leads.setdefault(name, {})[ch] = hist
    lines = [
        '"""Coherent FER surface THROUGH THE STATION CHAIN with the ADAPTIVE ALIGNMENT on.',
        "",
        "GENERATED by ``scripts/run_surface_through_chain.py --emit-aligned``. Do not edit by hand.",
        "",
        "A sibling of ``arq/fer_surface_chain.py`` (same chain, same seeds, same grid, so every",
        "cell is paired block for block with that module's ``FER_SURFACE_CHAIN_LEGACY``) measured",
        "with the receiver-only channel-estimate alignment of ``adaptive_alignment_2026-09-27.md``",
        f"on the legacy coarse-acquisition gate: ``RungLink(rung, tap_lead_max={TAP_LEAD_MAX},",
        "tap_lead_fallback=True)`` for ``FER_SURFACE_CHAIN_ALIGNED`` (the `fallback` variant)",
        f"and ``tap_lead_max={TAP_LEAD_MAX}`` alone for ``FER_SURFACE_CHAIN_SELECT``;",
        "``tap_lead_tol`` at ``QAMTurboConfig``'s default. Since the 2026-09-27 owner gate the",
        "fallback alignment IS the ladder default, and ``FER_SURFACE_CHAIN_ALIGNED`` was the",
        "shipped column until the 2026-09-28 energy-gate landing moved the chain module's",
        "``FER_SURFACE_CHAIN`` onto the peak-relative gate as well; this module keeps its",
        "legacy-gate meaning (``RungLink(..., acq_gate='legacy')``) as the record of the step the",
        "alignment gate was decided on (``docs/bench_results/chain_surface_aligned_2026-09-27.md``",
        "and ``acq_gate_validation_2026-09-28.md``). ``SELECT_LEAD_HISTOGRAM``",
        f"counts the lead the selector chose, 0..{TAP_LEAD_MAX}, over a row's blocks.",
        "",
        f"Regenerated {time.strftime('%Y-%m-%d')} at git {_git_rev()}: {blocks} blocks/cell, seeds",
        f"``{SEED_BASE} + 100003*round(10*snr) + block`` (the campaign's), CFO {CFO_HZ:g} Hz,",
        f"window {WINDOW_X:g}x key-down, guard {GUARD_S:g} s, symbol rate {SYMBOL_RATE:.0f} Bd.",
        "Evidence class: ``passband-sim``.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        '__all__ = ["FER_SURFACE_CHAIN_ALIGNED", "FER_SURFACE_CHAIN_SELECT", "SELECT_LEAD_HISTOGRAM",',
        '           "SNR_GRID_DB", "CHANNELS", "BLOCKS", "GENERATED_AT_SYMBOL_RATE", "CFO_HZ",',
        '           "TAP_LEAD_MAX", "TAP_LEAD_FALLBACK"]',
        "",
        f"GENERATED_AT_SYMBOL_RATE: float = {SYMBOL_RATE!r}",
        f"CFO_HZ: float = {CFO_HZ!r}",
        f"BLOCKS: int = {blocks}",
        f"TAP_LEAD_MAX: int = {TAP_LEAD_MAX}",
        "TAP_LEAD_FALLBACK: bool = True",
        f"SNR_GRID_DB: tuple[float, ...] = {tuple(float(x) for x in GRID_DB)!r}",
        "CHANNELS: tuple[str, ...] = ('good', 'moderate', 'awgn')",
        "",
    ]
    for arm, var in (("F", "FER_SURFACE_CHAIN_ALIGNED"), ("A", "FER_SURFACE_CHAIN_SELECT")):
        lines.append("# {ladder rung name: {channel: (FER at each SNR in SNR_GRID_DB, ...)}}")
        lines.append(f"{var}: dict[str, dict[str, tuple[float, ...]]] = {{")
        for name in sorted(surf[arm]):
            lines.append(f"    {name!r}: {{")
            for ch in ("good", "moderate", "awgn"):
                if ch in surf[arm][name]:
                    lines.append(f"        {ch!r}: {surf[arm][name][ch]!r},")
            lines.append("    },")
        lines.append("}")
        lines.append("")
    lines.append(f"# {{ladder rung name: {{channel: [blocks decoded at lead 0..{TAP_LEAD_MAX}] over the whole row}}}}")
    lines.append("SELECT_LEAD_HISTOGRAM: dict[str, dict[str, list[int]]] = {")
    for name in sorted(leads):
        lines.append(f"    {name!r}: {{")
        for ch in ("good", "moderate", "awgn"):
            if ch in leads[name]:
                lines.append(f"        {ch!r}: {leads[name][ch]!r},")
        lines.append("    },")
    lines.append("}")
    lines.append("")
    dst.write_text("\n".join(lines))
    print(f"wrote {dst}: {sum(len(v) for v in surf['F'].values())} fallback rows, "
          f"{sum(len(v) for v in surf['A'].values())} select rows")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rungs", default="0,11,3", help="ladder indices, or 'coherent' for all nine")
    ap.add_argument("--channels", default="moderate", help="comma list of good,moderate,awgn")
    ap.add_argument("--arms", default="B,C",
                    help="comma list of S,B,C,Q,L,G,P,A,F: C = the chain on the SHIPPED receiver, "
                         "Q = the receiver before gate 11 (opt3), "
                         "L = on the legacy (pre-2026-09-27) receiver, G/P = the peak-relative "
                         "energy-gate candidate alone / with the alignment, "
                         "A/F = L with the adaptive alignment, select/fallback "
                         "(see CHAIN_LINK_KW)")
    ap.add_argument("--snr", default=None, help="comma list; default the full grid")
    ap.add_argument("--blocks", type=int, default=256)
    ap.add_argument("--jobs", type=int, default=3, help="worker processes (hard cap 3)")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--report", action="store_true", help="print tables from --out and exit")
    ap.add_argument("--aligned", action="store_true",
                    help="print the aligned-column summary (A/F vs C vs genie) from --out and exit")
    ap.add_argument("--emit", default=None, help="write the generated module to this path and exit")
    ap.add_argument("--emit-aligned", default=None,
                    help="write the A/F rows as a sibling module to this path and exit")
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    recs = load(out)
    if args.report:
        report(recs, args.blocks)
        return 0
    if args.aligned:
        aligned_summary(recs, args.blocks)
        return 0
    if args.emit:
        return emit(recs, args.blocks, Path(args.emit))
    if args.emit_aligned:
        return emit_aligned(recs, args.blocks, Path(args.emit_aligned))

    rungs = list(COHERENT_RUNGS) if args.rungs == "coherent" else [int(x) for x in args.rungs.split(",")]
    channels = [c.strip() for c in args.channels.split(",")]
    arms = [a.strip() for a in args.arms.split(",")]
    grid = GRID_DB if args.snr is None else tuple(float(x) for x in args.snr.split(","))
    tasks = []
    for c in channels:
        for r in rungs:
            for s in grid:
                missing = [a for a in arms if (a, r, c, float(s), args.blocks) not in recs]
                # Chain arms of one cell go in ONE task (shared audio, exact pairing); the
                # baseband arms are cheap and go one per task.
                grouped = [a for a in missing if a in CHAIN_ARMS]
                if grouped:
                    tasks.append({"arms": grouped, "rung": r, "channel": c, "snr": float(s),
                                  "blocks": args.blocks})
                for a in missing:
                    if a not in CHAIN_ARMS:
                        tasks.append({"arms": [a], "rung": r, "channel": c, "snr": float(s),
                                      "blocks": args.blocks})
    # Chain tasks are the slow ones; front-load them so the pool tail is short. Within the
    # chain tasks keep the caller's channel order (moderate first is the useful one).
    tasks.sort(key=lambda t: (t["arms"][0] not in CHAIN_ARMS, channels.index(t["channel"]), t["rung"]))
    print(f"{len(tasks)} tasks to run, {len(recs)} cells already in {out}; jobs={min(args.jobs, 3)}")
    t0 = time.time()
    with mp.Pool(min(args.jobs, 3)) as pool, open(out, "a") as fh:
        for i, rs in enumerate(pool.imap_unordered(_task, tasks), 1):
            for r in rs:
                fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"[{i}/{len(tasks)} {time.time()-t0:6.0f}s] rung {rs[0]['rung']} "
                  f"{rs[0]['channel']:8s} {rs[0]['snr']:+5.0f} dB  "
                  + "  ".join(f"{r['arm']} {r['fer']:.4f}" for r in rs)
                  + f"  cpu {sum(r['cpu_s'] for r in rs):.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
