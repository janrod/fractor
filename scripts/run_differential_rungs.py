#!/usr/bin/env python3
"""The −11…−1 dB@4k mid-ladder family, built NON-coherently — and its kill gate.

What this answers (CLAUDE.md "THE MASTER PLAN" → workstreams, row **WS-P / P1**)
-------------------------------------------------------------------------------
``arq.rate_control.DEFAULT_LADDER`` steps from rung 4 (15.38 bps, −11 dB@4k) straight
to rung 3 (803 bps, 0 dB@4k), and the first ionospheric contact (2026-09-21) measured
**−9…−22 dB@4k at every receiver**. The coherent answer was built first
(``scripts/run_midladder_rungs.py``: DS-spread BPSK on the turbo receiver) and measured
to cap at **−1/−2/−4 dB@4k** on ``ccir_moderate`` for R=2/4/8 — full theoretical
spreading gain on AWGN, **44%** of it on a fading path, with the residue in the coherent
receiver's dependence on a channel estimate carried through the fade. This harness
measures the route the incumbents actually take below their coherent levels:
**differential detection** (PACTOR-4's robust levels are DBPSK/DQPSK at spreading
factor 16; VARA's levels 1-8 are differential PSK). The waveform lives in
:mod:`modem.differential_link`; this file is the instrument.

The kill gate, stated before the measurement
--------------------------------------------
**≥50% of Shannon capacity in 2648 Hz at the declared floor, with that floor ≤ −9 dB@4k
on ccir_moderate** — concretely ≥333 bps at −9 or ≥216 bps at −11. "Declared floor" is
the same basis every other rung's is quoted on: the lowest SNR@4k whose **passband**
delivery, and every point above it, is ≥0.55
(``run_midladder_rungs.passband_floor_db``, imported here rather than reimplemented).

**A second threshold, because a negative is a result.** If nothing in the family reaches
a −6 dB floor on moderate, the non-coherent route is falsified as well as the coherent
one, and the documented fallback is ``modem.split_baud``'s long low-baud FSK acquisition
preamble in front of a higher-baud payload (−17 dB detection,
``docs/reference/prd_robust_mode.md`` §2.1).

**What the gate turns out to be, algebraically.** At low SNR the 50%-of-Shannon criterion
collapses to a pure **Eb/N0** condition, independent of bandwidth, rate and spreading:
with ``η = bps/B`` and ``C = B·log2(1+γ)``, ``bps/C → ln2/(Eb/N0)`` as ``γ → 0``, so
"50% of Shannon" **is** "Eb/N0 ≤ 1.42 dB" (1.79 dB at the −9 dB point, 1.67 dB at −11).
:func:`percent_of_shannon` and :func:`ebn0_db` report both, and they agree with the
project's own published figures — the coherent rungs' 19-38% is Eb/N0 4.6-6.6 dB and the
crawl's 3.5-4.5% is 12-13 dB. Spreading **conserves** Eb/N0 (``modem.robust_mode``), so
no spreading factor and no modulation choice can move a family across this gate; only a
code operating within ~3.2 dB of capacity on a fading path can. That is stated here
because it is a prediction the measurement below can falsify, not a conclusion drawn
from it.

The legs
--------
* **Leg A — chip-rate FER vs SNR@4k** on ``awgn`` / ``good`` / ``moderate``. The leg
  comparable to ``arq.fer_surface`` and to ``run_midladder_rungs`` leg A, at the same
  transmit-power noise convention (``channel_sim.awgn.tx_power``, taken BEFORE the fade).
  Carries the **R=1 unspread differential control**.
* **Leg B — the passband gate** through :class:`modem.otalink.OTALink` at 48 kHz, which
  is what a radio would key, and where the declared floor comes from. Asserts
  ``sanity_ok`` (every rung, every frame, +20 dB@4k on AWGN) before any low-SNR number
  from it may be read.
* **Leg X — the controls.** (a) the coherent DS-spread BPSK R=8 arm at −4 dB@4k, the
  thing to beat, and (b) the coherent R=1 arm at 0 dB@4k, which reproduces rung 3's
  declared floor and is how ``run_midladder_rungs`` proved its own passband leg. Both
  are built by importing that harness, not by re-deriving its geometry.
* **Leg C — occupied bandwidth and PAPR** off the audio this family actually generates,
  over ≥40 000 chips of continuous modulation (never one keyed burst — the 2026-09-20
  error). DQPSK is a complex constellation where the coherent family's BPSK was real, so
  "the −26 dB width is unchanged" is a claim that has to be measured.
* **Leg M — the acquisition-preamble length.** ``m`` repeats of ``ls``=16 chips buys
  ``10·log10(m/16)`` dB of acquisition gain for ``16·m/2000`` s of airtime; ``ls`` is not
  varied because it is a wire parameter (it sets the unambiguous CFO capture range).
  **This leg is also a worked example of "sweep, don't sample" (CLAUDE.md).** At 12
  frames/point m=32 beat m=64 at AWGN / DQPSK R=32 / −8 dB@4k, 12/12 against 7/12, and
  that reversed at 32 frames: m=64 is the best value on AWGN at every probe point
  (R=32, −10 dB@4k: **11/32 at m=16 with 17 acquisition misses, 14/32 at m=32, 24/32 at
  m=64 with none**). On ``ccir_moderate`` m buys **nothing measurable** across 16→64
  (R=32, −10 dB@4k: 3/32, 4/32, 4/32), which is the same finding as leg B's post-
  acquisition column: the fading loss is not in *finding* the frame. Leg B was swept at
  m=32; leg M's own moderate columns are the evidence that re-sweeping at m=64 would not
  move a declared floor.

Two things this harness deliberately does NOT do
------------------------------------------------
1. **It integrates nothing.** ``DEFAULT_LADDER`` stays 19 rungs; ``arq/`` is untouched.
   A PHY addition is design-gated (CLAUDE.md "Design discipline") and this is the
   *Research* step, which that section exempts: "Building a harness to answer a question
   *is* the Research step."
2. **It never bare-``except``s in a measurement loop.** ``OTALink.receive`` raises
   ``ValueError`` on an acquisition miss or an overrun; that one failure is caught and
   counted separately. Everything else propagates — an API error counted as a frame
   error has faked a whole sweep twice in this repo.

Evidence class: ``sim`` (leg A) / ``passband-sim`` (legs B, X, C, M). Nothing here has
been on the air.

Usage
-----
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        python scripts/run_differential_rungs.py --jobs 8 --blocks 64 --frames 32
    python scripts/run_differential_rungs.py --leg c        # bandwidth/PAPR, seconds
    python scripts/run_differential_rungs.py --verdict-from results/differential_rungs.json
"""

from __future__ import annotations

# Pin the BLAS thread pools BEFORE importing numpy: the sweep fans out with
# multiprocessing and NumPy otherwise starts its own pool inside every worker
# (CLAUDE.md measurement discipline — 2.4x on an identical workload).
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import importlib.util
import json
import math
import sys
import time
from dataclasses import dataclass
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from channel_sim import get_profile
from channel_sim.awgn import add_snr4k_noise, tx_power
from channel_sim.profiles import make_profile
from channel_sim.watterson import WattersonChannel
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.differential_link import (BITS_PER_SYMBOL, DifferentialConfig,
                                     DifferentialLink, differential_config)
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import SHIPPED_SYMBOL_RATE, PassbandModem
from modem.spectrum import occupied_bandwidth, papr_db

# --------------------------------------------------------------------------- #
# Geometry. Every number is either a ladder value copied verbatim or a measured
# pick recorded in the docstring above.
# --------------------------------------------------------------------------- #
CHIP_RATE = SHIPPED_SYMBOL_RATE   # spreading multiplies chips, not the chip rate
AUDIO_FS = 48000.0                # sps = 24
CARRIER_HZ = 1500.0
ROLLOFF = 0.35

N_TAPS = 6            # DEFAULT_LADDER's shipped span; 1 ms delay = 2 chips at 2000
PREAMBLE_LEN = 120    # the mid-ladder coherent family's value — timing only here
POWER_WINDOW = 48     # LLR amplitude-tracking half-window, symbols

#: Acquisition preamble. ``ls`` is a wire parameter (it sets the unambiguous CFO capture
#: range) and is left at the shipped 16. ``m`` = 32 is a midpoint, not an optimum: leg M
#: measures m=64 as better on AWGN (acquisition energy) and indistinguishable on
#: ccir_moderate, where the declared floors are taken. Quoted with its operating point
#: because the answer differs by channel.
OTA_LS, OTA_M = 16, 32
LEAD_SILENCE_S, TAIL_SILENCE_S = 0.3, 0.1

#: The occupied bandwidth the 2000 Bd / β 0.35 geometry measures at −26 dB, which is the
#: denominator the G1 par criterion is defined in (CLAUDE.md "THE GOAL"). Leg C
#: re-measures it off this family's own audio rather than trusting the constant.
OCCUPIED_BW_HZ = 2648.0
REF_BW_HZ = 4000.0

#: The gate, in one place so the verdict cannot drift from the criterion.
GATE_SHANNON_FRACTION = 0.50
GATE_FLOOR_DB = -9.0
FALSIFY_FLOOR_DB = -6.0

CHANNELS = ("awgn", "good", "moderate")

#: The fine residual-CFO stage is OFF for this family, and unlike the coherent family
#: that is not a workaround for a defect — a differential detector is intrinsically
#: CFO-tolerant. A residual ``f`` rotates the differential product by ``2π·f·R/fs``:
#: at R=32 that is 16 ms of baseline, so 1 Hz costs 0.1 rad (cos = 0.995). Leg B
#: measures the family with it off; ``--fine-cfo`` re-enables it for anyone checking.
FINE_CFO = False


# --------------------------------------------------------------------------- #
# The candidate family
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class DiffRung:
    """One candidate: modulation, spreading factor, and what role it plays."""

    modulation: str
    spread: int
    role: str = "candidate"     # "candidate" | "control"
    note: str = ""

    @property
    def name(self) -> str:
        return f"{self.modulation}-r{self.spread}"


DEFAULT_RUNGS: tuple[DiffRung, ...] = (
    # R=1 is the CONTROL the brief requires: the same code, framing, detector and
    # receiver with NO spreading. It separates "differential detection works" from
    # "spreading works", and it is expected to lose ccir_moderate's 2-chip echo
    # outright — a DS correlator with a 1-chip window has no delay resolution
    # (`DifferentialLink.n_fingers`).
    DiffRung("dbpsk", 1, "control", "CONTROL: unspread differential, no RAKE window"),
    DiffRung("dqpsk", 2, "control", "CONTROL: unspread-rate differential at 2 bits/symbol"),
    DiffRung("dbpsk", 4, "candidate"),
    DiffRung("dqpsk", 4, "candidate"),
    DiffRung("dbpsk", 8, "candidate"),
    DiffRung("dqpsk", 8, "candidate"),
    DiffRung("dbpsk", 16, "candidate"),
    DiffRung("dqpsk", 16, "candidate"),
    DiffRung("dqpsk", 32, "candidate"),
)

#: SNR@4k grids, centred on the probe sweeps and deliberately wider than the waterfall
#: so an error FLOOR above it is visible too (several of these rungs have one).
SNR_GRIDS: dict[tuple[str, int], tuple[float, ...]] = {
    ("dbpsk", 1): (14, 12, 10, 8, 6, 4, 2, 0),
    ("dqpsk", 2): (14, 12, 10, 8, 6, 4, 2, 0),
    ("dbpsk", 4): (8, 6, 4, 2, 0, -2, -4),
    ("dqpsk", 4): (8, 6, 4, 2, 0, -2, -4),
    ("dbpsk", 8): (4, 2, 0, -2, -4, -6, -8),
    ("dqpsk", 8): (4, 2, 0, -2, -4, -6, -8),
    ("dbpsk", 16): (0, -2, -4, -6, -8, -10, -12),
    ("dqpsk", 16): (0, -2, -4, -6, -8, -10, -12),
    ("dqpsk", 32): (-4, -6, -8, -10, -12, -14),
}


def grid_for(r: DiffRung) -> tuple[float, ...]:
    try:
        return SNR_GRIDS[(r.modulation, r.spread)]
    except KeyError:
        raise SystemExit(f"no SNR grid for {r.name}; add one before sweeping it")


# --------------------------------------------------------------------------- #
# The coherent controls, imported rather than re-derived
# --------------------------------------------------------------------------- #
_MIDLADDER = None


def midladder():
    """``scripts/run_midladder_rungs.py`` as a module.

    ``scripts/`` is not a package, so this loads it by path. Importing rather than
    copying is the point: the coherent control arm must be the *same* geometry that
    produced the −1/−2/−4 dB@4k ladder row, and ``passband_floor_db`` must be the same
    function, or the two families' floors are not comparable numbers.

    Cached per process: with the ``spawn`` start method (the default on macOS) every
    worker re-imports, and executing a module that builds an LDPC generator is not free.
    """
    global _MIDLADDER
    if _MIDLADDER is not None:
        return _MIDLADDER
    path = Path(__file__).resolve().parent / "run_midladder_rungs.py"
    spec = importlib.util.spec_from_file_location("_midladder", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_midladder"] = mod
    spec.loader.exec_module(mod)
    _MIDLADDER = mod
    return mod


# --------------------------------------------------------------------------- #
# Shannon accounting — the gate's arithmetic, in one place
# --------------------------------------------------------------------------- #
def shannon_bps(snr4k_db: float, bw_hz: float = OCCUPIED_BW_HZ) -> float:
    """Capacity of ``bw_hz`` at an SNR quoted in the project's 4 kHz reference band.

    SNR@4k is referenced to 4000 Hz of noise, so the same signal in ``bw_hz`` of noise
    measures ``+10·log10(4000/bw)`` — +1.79 dB at 2648 Hz. Getting that conversion
    wrong is worth 1.8 dB of apparent efficiency, which is most of the margin the gate
    is arguing about.
    """
    snr = 10.0 ** ((snr4k_db + 10.0 * math.log10(REF_BW_HZ / bw_hz)) / 10.0)
    return bw_hz * math.log2(1.0 + snr)


def percent_of_shannon(info_bps: float, snr4k_db: float,
                       bw_hz: float = OCCUPIED_BW_HZ) -> float:
    """G1's par criterion: delivered rate as a fraction of capacity at the same SNR."""
    return 100.0 * info_bps / shannon_bps(snr4k_db, bw_hz)


def ebn0_db(info_bps: float, snr4k_db: float) -> float:
    """Information-bit Eb/N0 at this rate and SNR@4k.

    ``Eb/N0 = S/(N0·Rb)`` and ``N0 = S/(SNR@4k · 4000)``, so it depends only on the
    4 kHz figure and the bit rate — not on the occupied bandwidth, the modulation or
    the spreading factor. That independence is exactly why this column is the one to
    read when comparing a spread rung against an unspread one.
    """
    return 10.0 * math.log10(10.0 ** (snr4k_db / 10.0) * REF_BW_HZ / info_bps)


def gate_bps(snr4k_db: float) -> float:
    """Bits per second the kill gate demands at a floor of ``snr4k_db``."""
    return GATE_SHANNON_FRACTION * shannon_bps(snr4k_db)


# --------------------------------------------------------------------------- #
# Link construction, cached per worker process
# --------------------------------------------------------------------------- #
_CODE: LDPCCode | None = None
_LINKS: dict[tuple[str, int], DifferentialLink] = {}
_OTAS: dict[tuple[str, int, int, bool], OTALink] = {}


def code() -> LDPCCode:
    """The ladder's FEC: 802.11n rate-1/2, k=972 — the block every coherent rung carries."""
    global _CODE
    if _CODE is None:
        _CODE = LDPCCode.from_802_11n("1/2")
    return _CODE


def build_link(modulation: str, spread: int, pi4: bool = False) -> DifferentialLink:
    key = (modulation + ("-pi4" if pi4 else ""), spread)
    if key not in _LINKS:
        c = code()
        _LINKS[key] = DifferentialLink(
            c, Interleaver(c.n, seed=1), BPDecoder(c.H, max_iter=25, alpha=0.8),
            differential_config(spread, preamble_len=PREAMBLE_LEN, n_taps=N_TAPS,
                                chip_rate=CHIP_RATE),
            DifferentialConfig(modulation=modulation, pi4=pi4,
                               power_window=POWER_WINDOW),
        )
    return _LINKS[key]


def build_ota(modulation: str, spread: int, m: int = OTA_M,
              fine_cfo: bool | None = None) -> OTALink:
    fine = FINE_CFO if fine_cfo is None else bool(fine_cfo)
    key = (modulation, spread, int(m), fine)
    if key not in _OTAS:
        _OTAS[key] = OTALink(
            build_link(modulation, spread),
            PassbandModem(symbol_rate=CHIP_RATE, audio_fs=AUDIO_FS,
                          carrier_hz=CARRIER_HZ, rolloff=ROLLOFF),
            OTALinkConfig(ls=OTA_LS, m=int(m), fine_cfo=fine,
                          lead_silence_s=LEAD_SILENCE_S),
        )
    return _OTAS[key]


def keydown_seconds(link: DifferentialLink, m: int = OTA_M) -> float:
    """One standalone frame on the air: acquisition preamble + frame + keying silence.

    The keying bracket is charged here because it is real airtime the station keys and
    ``arq.airtime.CostModel`` charges nowhere (pedestal defect D1, +18.4% delivered on a
    3.6 kB session — CLAUDE.md). A family whose frames are 2-16 s pays it once per frame.
    """
    return (OTA_LS * m) / CHIP_RATE + link.frame_seconds + LEAD_SILENCE_S + TAIL_SILENCE_S


# --------------------------------------------------------------------------- #
# Leg A — chip-rate FER vs SNR@4k
# --------------------------------------------------------------------------- #
def _fer_point(task) -> tuple:
    """Frame errors out of ``n_blocks`` at one (rung, channel, SNR@4k) point.

    **No exception handling.** At chip rate there is no acquisition and therefore no
    expected failure mode: ``demodulate`` returns bits or the harness is broken.
    """
    modulation, spread, channel, snr4k_db, n_blocks, seed = task
    link = build_link(modulation, spread)
    k = code().k
    rng = np.random.default_rng(seed)
    profile = None if channel == "awgn" else get_profile(channel)
    errors = 0
    for _ in range(n_blocks):
        msg = rng.integers(0, 2, k)
        stream, meta = link.modulate(msg)
        x = np.asarray(stream, dtype=complex)
        # Transmit-power convention: the reference is taken BEFORE the channel
        # (channel_sim.awgn.tx_power, R3) — the rule arq.fer_surface was generated under.
        p_tx = tx_power(x)
        if profile is not None:
            x = WattersonChannel(profile, fs=CHIP_RATE, rng=rng).apply(x)
        y, noise_var = add_snr4k_noise(x, p_tx, snr4k_db, CHIP_RATE, rng)
        # noise_var is NOT passed: the detector's own despread-gain estimator
        # (`_noise_from_despread`) is what a receiver would have, and handing it the
        # truth here would make leg A a genie measurement leg B could never reproduce.
        res = link.demodulate(y, meta)
        errors += int(np.any(res.message_bits != msg))
    return modulation, spread, channel, snr4k_db, errors, n_blocks


def leg_a(rungs, n_blocks: int, jobs: int, channels=CHANNELS) -> dict:
    tasks = []
    for r in rungs:
        for ch in channels:
            for i, snr in enumerate(grid_for(r)):
                # Common random numbers ACROSS RUNGS at the same (channel, SNR) point.
                tasks.append((r.modulation, r.spread, ch, float(snr), n_blocks,
                              1000 + 17 * i + 977 * channels.index(ch)))
    t0 = time.time()
    rows = _run(tasks, _fer_point, jobs, maxtasks=8)
    out: dict = {"n_blocks": n_blocks, "wall_s": time.time() - t0, "rungs": {}}
    for r in rungs:
        link = build_link(r.modulation, r.spread)
        grid = [float(s) for s in grid_for(r)]
        entry = {"name": r.name, "role": r.role, "modulation": r.modulation,
                 "spread": r.spread, "info_bps": link.info_bps,
                 "frame_s": link.frame_seconds,
                 "snr_grid_db": grid, "fer": {}, "error_free_db": {}, "floor": {}}
        for ch in channels:
            fer = []
            for snr in grid:
                hit = [row for row in rows
                       if row[0] == r.modulation and row[1] == r.spread
                       and row[2] == ch and row[3] == snr]
                fer.append(hit[0][4] / hit[0][5])
            entry["fer"][ch] = fer
            # Error-free floor: the lowest SNR from which EVERY higher point is 0. One
            # zero with errors above it is a sampling accident, not a floor.
            order = sorted(range(len(grid)), key=lambda i: grid[i])
            ef = None
            for pos, i in enumerate(order):
                if all(fer[j] == 0.0 for j in order[pos:]):
                    ef = grid[i]
                    break
            entry["error_free_db"][ch] = ef
            entry["floor"][ch] = None if ef is not None else min(fer)
        out["rungs"][r.name] = entry
    return out


# --------------------------------------------------------------------------- #
# Leg B — the passband gate
# --------------------------------------------------------------------------- #
def _passband_point(task) -> tuple:
    """Decodes / acquisition misses out of ``n`` frames through the full OTA chain.

    ``OTALink.receive`` raises ``ValueError`` when acquisition misses or the recovered
    frame runs past the audio — the ONE expected failure, and the only one caught.
    """
    modulation, spread, channel, snr4k_db, n, seed, m, fine_cfo = task
    ota = build_ota(modulation, spread, m, fine_cfo)
    k = code().k
    rng = np.random.default_rng(seed)
    lead = np.zeros(int(LEAD_SILENCE_S * AUDIO_FS))
    tail = np.zeros(int(TAIL_SILENCE_S * AUDIO_FS))
    fixture = "awgn4k" if channel == "awgn" else f"ccir_{channel}"
    ok = miss = 0
    cfo = []
    for _ in range(n):
        msg = rng.integers(0, 2, k)
        audio, meta = ota.transmit(msg)
        keyed = np.concatenate([lead, audio, tail])
        channel_fn = make_profile(fixture, fs=AUDIO_FS, snr4k_db=snr4k_db,
                                  seed=int(rng.integers(1 << 30)), single_shot=True)
        try:
            res, info = ota.receive(channel_fn(keyed), meta)
        except ValueError:
            miss += 1
            continue
        ok += int(not np.any(res.message_bits != msg))
        cfo.append(abs(float(info.cfo_hz)))
    return (modulation, spread, channel, snr4k_db, ok, miss, n,
            float(np.median(cfo)) if cfo else float("nan"))


def leg_b(rungs, n_frames: int, jobs: int, sanity_db: float = 20.0,
          channels=("awgn", "moderate")) -> dict:
    """Passband gate: a high-SNR sanity point first, then the interesting SNRs.

    The sanity point is not decoration. It separates "this rung has a floor" from "this
    harness is broken": at +20 dB@4k on AWGN every rung MUST decode every frame, and the
    result carries ``sanity_ok`` so a reader can check that before reading anything else
    (CLAUDE.md: never trust a harness that has not decoded a known-good input).
    """
    tasks = []
    for r in rungs:
        grid = [sanity_db] + [float(s) for s in grid_for(r)]
        for ch in channels:
            for i, snr in enumerate(grid):
                tasks.append((r.modulation, r.spread, ch, float(snr), n_frames,
                              5000 + 31 * i, OTA_M, FINE_CFO))
    rows = _run(tasks, _passband_point, jobs, maxtasks=4)

    out = {"n_frames": n_frames, "sanity_db": sanity_db, "ota_m": OTA_M,
           "fine_cfo": FINE_CFO, "rungs": {}}
    for r in rungs:
        link = build_link(r.modulation, r.spread)
        entry = {"name": r.name, "role": r.role, "modulation": r.modulation,
                 "spread": r.spread, "info_bps": link.info_bps,
                 "frame_s": link.frame_seconds,
                 "keydown_s": keydown_seconds(link),
                 "known_symbol_fraction": link.known_symbol_fraction,
                 "points": [], "sanity_ok": None}
        for mod_, sp, ch, snr, ok, miss, n, cfo in rows:
            if mod_ != r.modulation or sp != r.spread:
                continue
            entry["points"].append({"channel": ch, "snr4k_db": snr, "decoded": ok,
                                    "acq_miss": miss, "n": n, "median_abs_cfo_hz": cfo})
            if ch == "awgn" and snr == sanity_db:
                entry["sanity_ok"] = (ok == n)
        out["rungs"][r.name] = entry
    return out


# --------------------------------------------------------------------------- #
# Leg X — the coherent controls
# --------------------------------------------------------------------------- #
def _coherent_point(task) -> tuple:
    """The coherent spread-BPSK arm through ITS OWN geometry, in this process.

    Built from ``run_midladder_rungs`` so the control is the same waveform, receiver and
    ``fine_cfo``/``m`` settings that produced the published −1/−2/−4 dB@4k row — not a
    re-derivation that might differ in a way nobody notices.
    """
    spread, channel, snr4k_db, n, seed = task
    ml = midladder()
    ota = ml.build_ota(spread, fine_cfo=True, m=64)
    k = ml.code().k
    rng = np.random.default_rng(seed)
    lead = np.zeros(int(ml.LEAD_SILENCE_S * ml.AUDIO_FS))
    tail = np.zeros(int(ml.TAIL_SILENCE_S * ml.AUDIO_FS))
    fixture = "awgn4k" if channel == "awgn" else f"ccir_{channel}"
    ok = miss = 0
    for _ in range(n):
        msg = rng.integers(0, 2, k)
        audio, meta = ota.transmit(msg)
        keyed = np.concatenate([lead, audio, tail])
        channel_fn = make_profile(fixture, fs=ml.AUDIO_FS, snr4k_db=snr4k_db,
                                  seed=int(rng.integers(1 << 30)), single_shot=True)
        try:
            res, _info = ota.receive(channel_fn(keyed), meta)
        except ValueError:
            miss += 1
            continue
        ok += int(not np.any(res.message_bits != msg))
    return spread, channel, snr4k_db, ok, miss, n


def leg_x(n_frames: int, jobs: int,
          arms=((8, -4.0), (8, -2.0), (1, 0.0), (1, 2.0),
                (16, -3.0), (16, -6.0), (16, -8.0))) -> dict:
    """The two controls the brief requires, plus one point above each so a floor reads.

    * coherent DS-spread BPSK **R=8 at −4 dB@4k** — the published mid-ladder floor and
      the number this family has to beat.
    * coherent **R=1 at 0 dB@4k** — reproduces rung 3's declared floor, which is how
      ``run_midladder_rungs`` calibrated its own delivery fraction. If this arm does not
      land near 0.55 delivery at 0 dB, the two harnesses are not measuring the same
      thing and nothing below is comparable.
    * coherent **R=16** (61 bps, declared floor −3 dB@4k in that harness) — the deep end,
      where the two families are closest in rate and the comparison would otherwise have
      to be made across two runs with different seeds and frame counts.
    """
    ml = midladder()
    tasks = [(sp, "moderate", snr, n_frames, 7000 + 13 * i)
             for i, (sp, snr) in enumerate(arms)]
    rows = _run(tasks, _coherent_point, jobs, maxtasks=2)
    return {
        "n_frames": n_frames, "ota_m": 64, "fine_cfo": True,
        "points": [{"spread": sp, "channel": ch, "snr4k_db": snr, "decoded": ok,
                    "acq_miss": miss, "n": n,
                    "info_bps": ml.info_bps(sp),
                    "delivery": ok / n}
                   for sp, ch, snr, ok, miss, n in rows],
    }


# --------------------------------------------------------------------------- #
# Leg C — occupied bandwidth and PAPR off this family's own audio
# --------------------------------------------------------------------------- #
def leg_c(rungs, min_chips: int = 40000) -> dict:
    """−26 dB / 99% / −3 dB widths and PAPR, over ≥``min_chips`` of continuous modulation.

    Measured from waveform geometry over tens of thousands of chips, never from one keyed
    burst (a burst carries the keying transients and its PSD is too short to average —
    the 2026-09-20 error, CLAUDE.md). The −26 dB column is what 47 CFR §97.3(a)(8)
    defines and §97.307 caps at 2800 Hz; the 99% column is Japan's 占有周波数帯幅 at 3000.

    DQPSK is measured **with and without π/4 rotation** because PAPR is the reason to
    care: an SSB PA is peak-limited, so PAPR is link margin, and a complex constellation
    is a change from the coherent family's real BPSK.
    """
    out = {"min_chips": min_chips, "us_limit_hz": 2800.0, "jp_limit_hz": 3000.0,
           "iaru_r1_limit_hz": 2700.0, "rungs": {}}
    seen = set()
    for r in rungs:
        for pi4 in ((False, True) if r.modulation == "dqpsk" else (False,)):
            key = f"{r.name}{'-pi4' if pi4 else ''}"
            if (r.modulation, r.spread, pi4) in seen:
                continue
            seen.add((r.modulation, r.spread, pi4))
            link = build_link(r.modulation, r.spread, pi4=pi4)
            rng = np.random.default_rng(20260922)
            streams, total = [], 0
            while total < min_chips:
                stream, _ = link.modulate(rng.integers(0, 2, code().k))
                streams.append(np.asarray(stream, dtype=complex))
                total += stream.size
            pm = PassbandModem(symbol_rate=CHIP_RATE, audio_fs=AUDIO_FS,
                               carrier_hz=CARRIER_HZ, rolloff=ROLLOFF)
            audio = pm.to_audio(np.concatenate(streams))
            bw = occupied_bandwidth(audio, AUDIO_FS, nperseg=8192)
            out["rungs"][key] = {
                "chips": int(total), "bw26_hz": bw["bw26_hz"], "bw99_hz": bw["bw99_hz"],
                "bw3_hz": bw["bw3_hz"], "papr_db": papr_db(audio),
                "us_legal": bw["bw26_hz"] <= 2800.0,
                "jp_legal": bw["bw99_hz"] <= 3000.0,
                "iaru_r1_legal": bw["bw26_hz"] <= 2700.0,
            }
    return out


# --------------------------------------------------------------------------- #
# Leg M — the acquisition preamble length
# --------------------------------------------------------------------------- #
def leg_m(rungs, n_frames: int, jobs: int, m_values=(16, 32, 64)) -> dict:
    """``m`` repeats of ``ls``=16 chips: more energy, but a wider coarse plateau.

    The coherent family's leg E found m=64 removed acquisition as its binding term. This
    family's binding term is the other side of the same trade. Two probe SNRs per rung
    straddling where the failures took over; ``ls`` is NOT varied (it is a wire parameter
    that sets the unambiguous CFO capture range). The ``median_abs_cfo_hz`` column is the
    diagnostic: a value near ``fs/ls`` = 125 Hz is the plateau/fine-window failure, not noise.
    """
    tasks = []
    for r in rungs:
        grid = grid_for(r)
        probe = (float(grid[len(grid) // 2]), float(grid[-2]))
        for m in m_values:
            for ch in ("awgn", "moderate"):
                for i, snr in enumerate(probe):
                    tasks.append((r.modulation, r.spread, ch, snr, n_frames,
                                  9000 + 7 * i, m, FINE_CFO))
    rows = _run(tasks, _passband_point, jobs, maxtasks=4)
    out = {"n_frames": n_frames, "m_values": list(m_values), "rungs": {}}
    for r in rungs:
        entry = []
        for task, row in zip(tasks, rows):
            if task[0] != r.modulation or task[1] != r.spread:
                continue
            entry.append({"m": task[6], "preamble_s": OTA_LS * task[6] / CHIP_RATE,
                          "channel": task[2], "snr4k_db": task[3],
                          "decoded": row[4], "acq_miss": row[5], "n": row[6],
                          "median_abs_cfo_hz": row[7]})
        out["rungs"][r.name] = entry
    return out


# --------------------------------------------------------------------------- #
def _run(tasks, fn, jobs: int, maxtasks: int):
    if jobs > 1:
        with Pool(jobs, maxtasksperchild=maxtasks) as pool:
            return pool.map(fn, tasks, chunksize=1)
    return [fn(t) for t in tasks]


# --------------------------------------------------------------------------- #
# The verdict
# --------------------------------------------------------------------------- #
def verdict(result: dict) -> dict:
    """The kill gate, evaluated against leg B. First line of the deliverable.

    Reads ``sanity_ok`` first and refuses to return a verdict without it, because a
    floor measured by a broken harness is worse than no floor at all.
    """
    ml = midladder()
    leg_b_result = result.get("leg_b_passband")
    if leg_b_result is None:
        return {"verdict": "NOT MEASURED", "reason": "leg B was not run"}

    sanity = {n: e["sanity_ok"] for n, e in leg_b_result["rungs"].items()}
    rows = []
    for name, e in leg_b_result["rungs"].items():
        floor = ml.passband_floor_db(leg_b_result, name, channel="moderate")
        awgn_floor = ml.passband_floor_db(leg_b_result, name, channel="awgn")
        row = {"name": name, "role": e["role"], "info_bps": e["info_bps"],
               "frame_s": e["frame_s"], "keydown_s": e["keydown_s"],
               "known_symbol_fraction": e["known_symbol_fraction"],
               "floor_moderate_db": floor, "floor_awgn_db": awgn_floor,
               "sanity_ok": e["sanity_ok"]}
        if floor is not None:
            row.update(pct_shannon=percent_of_shannon(e["info_bps"], floor),
                       ebn0_db=ebn0_db(e["info_bps"], floor),
                       gate_bps_at_floor=gate_bps(floor),
                       clears_shannon=e["info_bps"] >= gate_bps(floor),
                       clears_floor=floor <= GATE_FLOOR_DB)
            row["clears_gate"] = bool(row["clears_shannon"] and row["clears_floor"]
                                      and e["sanity_ok"])
        else:
            row.update(pct_shannon=None, ebn0_db=None, gate_bps_at_floor=None,
                       clears_shannon=False, clears_floor=False, clears_gate=False)
        rows.append(row)

    candidates = [r for r in rows if r["role"] == "candidate"]
    passers = [r for r in candidates if r["clears_gate"]]
    deepest = min((r["floor_moderate_db"] for r in candidates
                   if r["floor_moderate_db"] is not None), default=None)
    if not all(sanity.values()):
        v = "INVALID — sanity failed"
    elif passers:
        v = "PASS"
    elif deepest is not None and deepest <= FALSIFY_FLOOR_DB:
        v = "FAIL the kill gate; the route is NOT falsified"
    else:
        v = "FAIL the kill gate; the non-coherent route is FALSIFIED"
    return {"verdict": v, "gate": {"shannon_fraction": GATE_SHANNON_FRACTION,
                                   "floor_db": GATE_FLOOR_DB,
                                   "falsify_floor_db": FALSIFY_FLOOR_DB,
                                   "bandwidth_hz": OCCUPIED_BW_HZ,
                                   "bps_at_-9dB": gate_bps(-9.0),
                                   "bps_at_-11dB": gate_bps(-11.0)},
            "deepest_candidate_floor_db": deepest,
            "sanity_ok": all(sanity.values()), "rows": rows}


def print_verdict(v: dict) -> None:
    print(f"VERDICT: {v['verdict']}")
    if "rows" not in v:
        print(f"  {v.get('reason', '')}")
        return
    g = v["gate"]
    print(f"  gate: >= {g['shannon_fraction']:.0%} of Shannon in {g['bandwidth_hz']:.0f} Hz "
          f"at a floor <= {g['floor_db']:+.0f} dB@4k on ccir_moderate "
          f"({g['bps_at_-9dB']:.0f} bps at -9, {g['bps_at_-11dB']:.0f} bps at -11)")
    print(f"  sanity (+20 dB@4k AWGN, every frame): "
          f"{'PASS' if v['sanity_ok'] else '*** FAILED — read nothing below ***'}")
    print()
    print(f"  {'rung':16s} {'role':10s} {'bps':>7s} {'frame':>7s} {'floor':>7s} "
          f"{'awgn':>6s} {'%Shan':>6s} {'Eb/N0':>6s} {'need':>7s}  gate")
    for r in sorted(v["rows"], key=lambda r: -r["info_bps"]):
        fl = f"{r['floor_moderate_db']:+.0f}" if r["floor_moderate_db"] is not None else "none"
        aw = f"{r['floor_awgn_db']:+.0f}" if r["floor_awgn_db"] is not None else "none"
        ps = f"{r['pct_shannon']:.1f}" if r["pct_shannon"] is not None else "-"
        eb = f"{r['ebn0_db']:+.1f}" if r["ebn0_db"] is not None else "-"
        nd = f"{r['gate_bps_at_floor']:.0f}" if r["gate_bps_at_floor"] is not None else "-"
        print(f"  {r['name']:16s} {r['role']:10s} {r['info_bps']:7.1f} "
              f"{r['frame_s']:6.2f}s {fl:>7s} {aw:>6s} {ps:>6s} {eb:>6s} {nd:>7s}  "
              f"{'PASS' if r['clears_gate'] else 'no'}")


# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    global FINE_CFO, OTA_M
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rungs", default="",
                    help="comma-separated 'mod:R' (e.g. dqpsk:16,dbpsk:8); default = "
                         "the whole family including both controls")
    ap.add_argument("--blocks", type=int, default=64,
                    help="frames per leg-A point (>=32; a single point is a hypothesis)")
    ap.add_argument("--frames", type=int, default=32,
                    help="frames per leg-B/X/M point (>=32)")
    ap.add_argument("--jobs", type=int, default=min(8, max(1, (os.cpu_count() or 2) - 1)))
    ap.add_argument("--leg", default="abx", help="which legs to run, e.g. 'a', 'abcx', 'm'")
    ap.add_argument("--fine-cfo", action="store_true",
                    help="re-enable OTALink's fine residual-CFO stage (a differential "
                         "detector does not need it; see the module docstring)")
    ap.add_argument("--ota-m", type=int, default=None,
                    help=f"Schmidl-Cox preamble repeats, ls=16 fixed (default {OTA_M}; "
                         "leg M is the measurement behind that value)")
    ap.add_argument("--out", default="results/differential_rungs.json")
    ap.add_argument("--verdict-from", default=None,
                    help="print the verdict from a previous run's JSON and exit")
    args = ap.parse_args(argv)

    FINE_CFO = bool(args.fine_cfo)
    if args.ota_m is not None:
        OTA_M = int(args.ota_m)

    if args.verdict_from:
        print_verdict(verdict(json.loads(Path(args.verdict_from).read_text())))
        return 0

    if args.rungs:
        rungs = []
        for tok in args.rungs.split(","):
            mod, _, sp = tok.partition(":")
            mod, sp = mod.strip(), int(sp)
            if mod not in BITS_PER_SYMBOL:
                raise SystemExit(f"unknown modulation {mod!r}")
            match = [r for r in DEFAULT_RUNGS
                     if r.modulation == mod and r.spread == sp]
            rungs.append(match[0] if match else DiffRung(mod, sp))
    else:
        rungs = list(DEFAULT_RUNGS)
    for r in rungs:
        grid_for(r)     # fail fast on a missing grid

    result: dict = {
        "chip_rate": CHIP_RATE, "rolloff": ROLLOFF, "audio_fs": AUDIO_FS,
        "geometry": {"n_taps": N_TAPS, "preamble_len": PREAMBLE_LEN,
                     "power_window": POWER_WINDOW, "ota_ls": OTA_LS, "ota_m": OTA_M,
                     "lead_silence_s": LEAD_SILENCE_S, "tail_silence_s": TAIL_SILENCE_S},
        "rungs": {},
    }
    print(f"differential mid-ladder candidates at {CHIP_RATE:.0f} chips/s, beta {ROLLOFF}")
    for r in rungs:
        link = build_link(r.modulation, r.spread)
        result["rungs"][r.name] = {
            "modulation": r.modulation, "spread": r.spread, "role": r.role,
            "info_bps": link.info_bps, "frame_s": link.frame_seconds,
            "frame_chips": link.frame_chips, "keydown_s": keydown_seconds(link),
            "known_symbol_fraction": link.known_symbol_fraction,
            "bits_per_symbol": BITS_PER_SYMBOL[r.modulation], "note": r.note,
        }
        e = result["rungs"][r.name]
        print(f"  {r.name:14s} {r.role:10s} {e['info_bps']:7.1f} bps  "
              f"frame {e['frame_s']:6.2f} s  key-down {e['keydown_s']:6.2f} s  "
              f"in-frame overhead {e['known_symbol_fraction']:6.2%}")
    print()

    if "c" in args.leg:
        result["leg_c_bandwidth"] = leg_c(rungs)
        print("leg C -- occupied bandwidth and PAPR (generated audio, >=40 000 chips)")
        for name, row in result["leg_c_bandwidth"]["rungs"].items():
            print(f"  {name:18s} -26 dB {row['bw26_hz']:7.1f} Hz  99% {row['bw99_hz']:7.1f} Hz"
                  f"  PAPR {row['papr_db']:5.2f} dB  US {'OK' if row['us_legal'] else 'OVER'}"
                  f"  R1 {'OK' if row['iaru_r1_legal'] else 'OVER'}"
                  f"  JA {'OK' if row['jp_legal'] else 'OVER'}")
        print()

    if "a" in args.leg:
        la = leg_a(rungs, args.blocks, args.jobs)
        result["leg_a_fer"] = la
        print(f"leg A -- chip-rate FER vs SNR@4k, {args.blocks} frames/point, "
              f"{la['wall_s']:.0f} s wall on {args.jobs} workers")
        for r in rungs:
            e = la["rungs"][r.name]
            print(f"  {e['name']}  ({e['info_bps']:.1f} bps, {e['frame_s']:.2f} s frame)")
            print("    SNR@4k  " + " ".join(f"{s:6.0f}" for s in e["snr_grid_db"]))
            for ch in CHANNELS:
                print(f"    {ch:8s}" + " ".join(f"{f:6.3f}" for f in e["fer"][ch])
                      + f"   error-free {e['error_free_db'][ch]}"
                      + ("" if e["floor"][ch] is None else f"  FLOOR {e['floor'][ch]:.3f}"))
        print()

    if "b" in args.leg:
        result["leg_b_passband"] = leg_b(rungs, args.frames, args.jobs)
        print(f"leg B -- passband gate through OTALink, {args.frames} frames/point, "
              f"m={OTA_M}, fine_cfo={FINE_CFO}")
        for r in rungs:
            e = result["leg_b_passband"]["rungs"][r.name]
            flag = "PASS" if e["sanity_ok"] else "*** SANITY FAILED -- do not read this row ***"
            print(f"  {e['name']}  sanity @ +{result['leg_b_passband']['sanity_db']:.0f} dB: {flag}")
            for ch in ("awgn", "moderate"):
                pts = sorted((p for p in e["points"] if p["channel"] == ch),
                             key=lambda p: -p["snr4k_db"])
                cells = []
                for p in pts:
                    cell = f"{p['snr4k_db']:+.0f}dB {p['decoded']}/{p['n']}"
                    if p["acq_miss"]:
                        cell += f"(acq-miss {p['acq_miss']})"
                    cells.append(cell)
                print(f"    {ch:8s}" + "  ".join(cells))
        print()

    if "x" in args.leg:
        result["leg_x_coherent_control"] = leg_x(args.frames, args.jobs)
        print("leg X -- the coherent controls (run_midladder_rungs geometry, m=64, fine CFO on)")
        for p in result["leg_x_coherent_control"]["points"]:
            print(f"  coherent spread-BPSK R={p['spread']:2d} ({p['info_bps']:6.1f} bps)  "
                  f"{p['channel']:8s} {p['snr4k_db']:+5.0f} dB  "
                  f"{p['decoded']}/{p['n']} delivered {p['delivery']:.2f}"
                  + (f"  acq-miss {p['acq_miss']}" if p["acq_miss"] else ""))
        print()

    if "m" in args.leg:
        result["leg_m_preamble"] = leg_m(rungs, args.frames, args.jobs)
        print("leg M -- acquisition preamble repeats (ls=16 fixed)")
        for r in rungs:
            print(f"  {r.name}")
            for row in result["leg_m_preamble"]["rungs"][r.name]:
                print(f"    {row['channel']:8s} m={row['m']:3d} ({row['preamble_s']:.3f} s)  "
                      f"{row['snr4k_db']:+5.0f} dB  {row['decoded']}/{row['n']}"
                      f"  acq-miss {row['acq_miss']}"
                      f"  |cfo| median {row['median_abs_cfo_hz']:.2f} Hz")
        print()

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=2, default=float))
    print(f"wrote {args.out}")
    print()
    print_verdict(verdict(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
