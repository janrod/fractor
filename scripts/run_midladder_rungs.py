#!/usr/bin/env python3
"""The −10…0 dB@4k mid-ladder rung family — build it, then measure it.

The hole this fills (CLAUDE.md "MASTER PLAN", item 1)
-----------------------------------------------------
``arq.rate_control.DEFAULT_LADDER`` steps from rung 4 ``robust-crawl-establish``
(15.38 bps, −11 dB@4k) straight to rung 3 ``turbo-bpsk-803bps`` (803 bps, 0 dB@4k).
A whole decade of SNR is served by 15 bps, and the first ionospheric contact
(2026-09-21) measured **−9…−22 dB@4k at every receiver**
(``docs/bench_results/first_ionospheric_decode_2026-09-21.md``). VARA delivers
180–600 bps in that decade with its levels 1–8; PACTOR-4 has DBPSK/DQPSK levels there.

Research → the baseline copied, and the improvement
---------------------------------------------------
**Baseline copied:** a low-rate robust mode built by *spreading the same coherent
carrier*, which is what every incumbent does below its QPSK levels, and what
``docs/archive/robust_mode_analysis.md`` already established for this modem:
direct-sequence spreading with coherent combining **conserves Eb/N0** and buys
10·log10(R) of SNR@4k, because the same energy per bit is spread over R× the time
(``modem.robust_mode``). Nothing new is invented here — ``TurboLink``'s
``spread_factor`` has been built, tested and wired through ``modem.otalink`` since
Phase 2; it has simply never been on the ladder.

**The improvement over that baseline**, and it is measured below, not hoped: the
spreading is wrapped around the *turbo* receiver rather than a slicer, and the
decision-directed channel estimator is re-sized for the regime. The estimator's
integration half-window ``dd_window`` is expressed in **chips**, so the shipped
default (``max(2·n_taps, 16)`` = 16 chips = 8 ms) integrates over a thousandth of
the coherence time once the chip rate is 2000 and the path is 0.5 Hz. Widening it
to 512 chips (0.256 s) is worth **≥3 dB at R=8 on ccir_moderate** — 10/24 frame
errors at −8 dB@4k become 0/24 on the same seeds. That is the single largest lever
found, it costs nothing on the wire, and it is why this family reaches −9 dB rather
than −6.

**Cost side.** These rungs are ``regimes={"slow"}`` like the rest of the coherent
family: they need a channel estimate, so they do not replace the crawl rungs on a
fast-fading path. They are a *new mode* on the wire only in the sense that both ends
must agree on R; the waveform, code, interleaver, framing and acquisition preamble
are the ones already flying. Frames are 2.2–15.8 s, so a burst is one or two frames,
not sixteen, and the turnaround cost per delivered bit rises accordingly.

Geometry: 2000 baud, by decision
--------------------------------
``docs/reference/decision_occupied_bandwidth_2026-09-21.md`` — 47 CFR §97.3(a)(8)
measures amateur bandwidth at **−26 dB** and §97.307 caps data at 2.8 kHz, which the
shipped 2400-baud waveform fails at 3082 Hz. 2000 baud at β 0.35 measures 2648 Hz.
This family is designed **at** 2000 baud; leg C re-measures the −26 dB width off the
audio these rungs actually generate, because spreading must not widen the emission
(it does not — R multiplies the chips, not the chip rate).

The legs, and why each exists
-----------------------------
* **Leg A — chip-rate FER vs SNR@4k**, on ``awgn`` / ``good`` (0.5 ms, 0.1 Hz) /
  ``moderate`` (1 ms, 0.5 Hz). This is the leg comparable to ``arq.fer_surface``,
  which was generated the same way, at the same convention: the noise is referenced
  to :func:`channel_sim.awgn.tx_power` taken **before** the fade (the R3 convention;
  normalising to the faded power divides the outage out of the very curve being
  measured, 7.6 dB at FER 0.05). It answers "where is the waterfall, and is there a
  floor", and it is where ``snr_floor_db`` comes from — the same basis as every
  other rung's declared floor. It carries an **R=1 control**: the identical code,
  framing and receiver with no spreading, so "spreading works" is separable from
  "the ``dd_window`` fix works".
* **Leg B — the passband gate**, through :class:`modem.otalink.OTALink` at 48 kHz:
  RRC, upconversion, Schmidl–Cox acquisition, timing, CFO, decimation, decode. A
  rung that only exists at chip rate cannot be keyed. This leg **asserts 24/24 at
  +20 dB@4k before any low-SNR number from it is reported** (CLAUDE.md: never trust a
  harness that has not decoded a known-good input), and it is several dB harder than
  leg A — that gap is the finding, not a nuisance.
* **Leg C — occupied bandwidth** at −26 dB / 99% / −3 dB from
  :func:`modem.spectrum.occupied_bandwidth` over tens of thousands of symbols of
  continuous modulation, not one burst (the 2026-09-20 error).
* **Leg D — the fine-CFO A/B and dial-offset robustness**, which is what licenses
  ``fine_cfo=False`` below rather than leaving it an assertion.
* **Leg E — the acquisition preamble.** Spreading gives the payload 10·log10(R) and
  gives the 256-chip Schmidl–Cox preamble **nothing**, so past some depth the binding
  constraint stops being the decoder and becomes finding the frame at all. Leg B's
  acquisition-miss column shows it (R=8 on AWGN at −11 dB@4k: 17 of 24 frames never
  acquired, while the chip-rate payload is error-free at −12). Leg E measures the
  cheap lever: ``m`` repeats of ``ls``=16 chips buys 10·log10(m/16) dB of acquisition
  gain for 16·m/2000 s. **m=64 (0.512 s) removes acquisition as the binding term** —
  same rung and SNR, 0/24 with 17 misses becomes 8/24 with 0 misses. ``ls`` is left
  alone: it sets the unambiguous CFO capture range and is a wire parameter.

Two defects in the receiver that only a long frame exposes
---------------------------------------------------------
Both live in :meth:`modem.otalink.OTALink._refine_cfo`, both are receiver-only, and
neither can bite rungs 0–3 because their frames are 0.7–1.7 s.

**(1) The wide coarse pre-stage is under-sampled.**
``OTALinkConfig.fine_cfo_coarse_points`` is 241 points over ±12 Hz, a 0.1 Hz grid.
The stage maximizes a periodogram of the known symbols' phases, whose main lobe is
``1/T`` wide. At rung 3's T = 1.21 s that is 0.83 Hz and 0.1 Hz is 8× oversampled; at
R=8's T = 8.06 s it is 0.124 Hz and the argmax lands on noise. Measured through the
full passband chain at R=8 on AWGN: **4/8 at +20 dB**, 2/8 at +10, 1/8 at 0 — a broken
decode at a huge SNR, and non-monotonic in SNR, which is the signature. Sizing the grid
to ≥4 points per 1/T lobe (:func:`coarse_cfo_points`) restores 8/8 at +20, +10, 0 and
−4 dB at both R=8 and R=16.

**(2) On a fading path the fine stage fits the fade, not a CFO.** Fixing (1) is enough
on AWGN and not enough on ``ccir_moderate``: the known symbols span the whole frame, so
over 8 s of 0.5 Hz fading their phases carry the channel's own wander, the periodogram
maximum is displaced by it, and derotating by the result wrecks the frame. Measured at
R=8, ccir_moderate, **+20 dB@4k, 16 frames: 5/16 with the fine stage on, 14/16 with it
off.** So this family runs ``fine_cfo=False`` (``--fine-cfo`` re-enables it for anyone
re-measuring). That is only safe because the coarse Schmidl–Cox estimate plus the
decision-directed estimator absorb a real dial offset on their own, which is measured
rather than assumed: R=8 on AWGN at 0 dB@4k is **16/16 at 0, +5, −60 and +150 Hz**
offset — the whole ±150 Hz range ``channel_sim.profiles.dial_offset_hz`` models.

**Superseded 2026-09-22 — the fix for (2) exists and this switch is stale.** The fine
stage's baseline HAS been bounded by the coherence time since ``a49e119``
(``OTALinkConfig.fine_cfo_baseline_s`` = 0.75 s, segments accumulated non-coherently,
one segment reproducing the historical coherent sum exactly). That commit landed after
``FINE_CFO = False`` was set here (77b0816), so the switch below was decided against the
*unfixed* stage and has never been re-measured against the fixed one. Re-measured at
this family's own operating point — R=8, ``ota_m`` 64, 32 frames/point, floors at the
0.55 criterion — turning it back on is worth **+4.1 dB on AWGN (−7.2 → −11.4 dB@4k) and
+1.1 dB on ccir_moderate (−4.7 → −5.8)**, and it is a shipped default
(``OTALinkConfig.fine_cfo`` is ``True``), so this family is the thing that differs from
the deployed receiver. Flipping it re-declares the family's published floors, so it is
left alone here pending a deliberate re-measure of legs A–E.
``docs/bench_results/cfo_wrap_falsified_2026-09-22.md``.

The ceiling on this family, and it is not the waveform
------------------------------------------------------
Leg A says R=8 is error-free at −11 dB@4k on AWGN; leg B says the same rung through the
passband chain, with m=64 and no acquisition misses left, manages 15/32 at −8. Five dB
are missing, and a ladder of genie receivers at R=8 on AWGN locates all of them::

    passband (leg B)          −6 dB 12/24   −8 dB  6/24   −10 dB 0/24   −12 dB 0/24
    + exact noise_var         −6 dB 12/24   −8 dB  6/24   −10 dB 0/24   −12 dB 0/24
    + timing tracker off      −6 dB 12/24   −8 dB  6/24   −10 dB 0/24   −12 dB 0/24
    genie timing              −6 dB 24/24   −8 dB 24/24   −10 dB 24/24  −12 dB 24/24
    chip rate (leg A)         −6 dB 24/24   −8 dB 24/24   −10 dB 24/24  −12 dB 24/24

**The whole loss is synchronisation.** Handed the known frame start, the 48 kHz passband
chain is bit-for-bit as deep as the chip-rate leg. The noise-variance estimate and the
timing-drift tracker contribute nothing either way.

The mechanism is the Schmidl–Cox **CFO wrap**, not small errors. With a true offset of
0.0 Hz at R=8, m=64, the estimate's median absolute error is 0.14 Hz at 0 dB@4k and
0.96 Hz at −8 dB, but its **maximum is 127 Hz** — one alias step of ``fs/ls`` =
2000/16 = 125 Hz exactly. And a small residual is harmless: at +10 dB@4k with genie
timing, R=8 decodes 12/12 at residuals of 0.02, 0.05, 0.1, 0.2 and 0.5 Hz (4.0
cycles across the frame), because the decision-directed estimator tracks it. So the
failures are whole-frame losses from a wrapped estimate, at a rate that rises with depth.

Two consequences worth carrying past this family. First, **narrowing to 2000 baud shrinks
the unambiguous capture range** from ±fs/(2·ls) = ±75 Hz at 2400 to **±62.5 Hz**, against
the ±150 Hz dial offset ``channel_sim.profiles`` models — so ``cfo_wrap_candidates`` stops
being a refinement and becomes load-bearing for *every* rung at the new baud. Second, the
depth of this family is set by its acquisition front end and **no amount of spreading moves
it**: R=16 buys 3 dB of payload margin over R=8 at chip rate and is measurably *worse*
through the chain (declared floor −3 dB against R=8's −4 dB, at half the rate and twice
the airtime), which is why R=16 is measured here and NOT proposed as a rung.

What actually moves it, and it is one receiver change
-----------------------------------------------------
The wrap resolver is not the lever: ``cfo_wrap_candidates`` at 0, 1, 2 and 4 gives
**identical** results (R=8, m=64, AWGN: 12/24, 6/24, 0/24 at −6/−8/−10 dB@4k for every
value). The lever is CFO **precision**, against a tolerance that shrinks with frame
length. Measured at R=8 (T = 8.06 s) with genie timing at +10 dB@4k, the tolerance is a
cliff between **1.0 Hz (12/12) and 1.5 Hz (0/12)** — about 10 cycles across the frame,
which is what the decision-directed estimator can absorb as channel rotation. Schmidl–Cox
at m=64 delivers a median absolute error of 0.14 Hz at 0 dB@4k, 0.36 at −4 and **0.96 at
−8** — i.e. it crosses the cliff exactly where leg B's curve collapses.

``OTALink``'s fine residual-CFO stage exists for precisely this, and its own docstring
says so ("a spread turbo frame is R symbols longer… a 0.15 Hz residual kills a spread-8
decode"). On AWGN, with the coarse grid sized per defect (1), it delivers: R=8, m=64,
**−8 dB 6/24 → 14/24 and −10 dB 0/24 → 9/24, about +3 dB.** It is disabled here only
because of defect (2) — on ``ccir_moderate`` the same stage fits the fade and costs more
than it buys (R=16 at +20 dB: 28/32 off, 9/32 on).

**So one change unlocks roughly 3 dB for this whole family: a fine CFO stage whose
baseline is bounded by the coherence time instead of the frame.** It needs no new
waveform, no wire change and no owner gate (it restores the stage's documented intent on
the path it was never tested against). **That change was made in ``a49e119`` and this
harness has not picked it up** — see the ``FINE_CFO`` note above; re-measured at R=8,
m=64 it is worth +4.1 dB on AWGN and +1.1 dB on ``ccir_moderate`` at the 0.55 criterion
(``docs/bench_results/cfo_wrap_falsified_2026-09-22.md``). The paragraph above is
otherwise confirmed: a genie arm handed the *correct* wrap branch on every frame,
paired on identical audio, is worth **+0.0 dB on both channels** — the wrap resolver is
not the lever, and CFO precision is. Beyond that, the deeper answer is the one the other
family already uses: ``modem.split_baud`` puts a long low-baud FSK acquisition preamble in
front of a payload at its own higher baud and reaches −17 dB detection (prd_robust_mode.md
§2.1 — "a single-baud waveform cannot have both"). Putting that preamble in front of *this*
coherent spread payload is a design change, so it is named and gated, not built.

Evidence class: ``sim`` (leg A) and ``passband-sim`` (legs B–E). Nothing here has
been on the air.

Usage
-----
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
        python scripts/run_midladder_rungs.py --blocks 64
    python scripts/run_midladder_rungs.py --rungs v4-2,v4-4,3,4,32 --blocks 32
    python scripts/run_midladder_rungs.py --leg c        # bandwidth only, seconds

``--emit-operating-points`` prints the ready-to-paste ``OperatingPoint(...)`` block.
This script does **not** edit ``arq/rate_control.py``; see ``INTEGRATION`` below.
"""

from __future__ import annotations

# Pin the BLAS thread pools BEFORE importing numpy: the sweep fans out with
# multiprocessing and NumPy otherwise starts its own pool inside every worker
# (CLAUDE.md measurement discipline — 2.4x on an identical workload).
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import json
import math
import sys
import time
from dataclasses import dataclass, field
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from channel_sim import get_profile
from channel_sim.awgn import add_snr4k_noise, tx_power
from channel_sim.profiles import dial_offset_hz, make_profile
from channel_sim.watterson import WattersonChannel
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.spectrum import occupied_bandwidth, papr_db
from modem.turbo_link import TurboLink, TurboLinkConfig
from modem.passband import SHIPPED_SYMBOL_RATE

# --------------------------------------------------------------------------- #
# The family's fixed geometry. Every number here is either a ladder value copied
# verbatim or a measured pick recorded in the docstring above.
# --------------------------------------------------------------------------- #
CHIP_RATE = SHIPPED_SYMBOL_RATE   # spreading multiplies chips, not the chip rate
AUDIO_FS = 48000.0      # sps = 24
CARRIER_HZ = 1500.0
ROLLOFF = 0.35

N_TAPS = 6              # DEFAULT_LADDER's shipped span; 1 ms delay = 2 chips at 2000
HALF_WINDOW = 10        # `_turbo`'s value
PILOT_LEN = 20          # `_turbo`'s value
PREAMBLE_LEN = 120      # `_turbo`'s value
N_TURBO = 8             # `_turbo`'s value
EQ_BLOCK = 64           # chips per equalizer redesign; 32 ms at 2000, << coherence time
DATA_BLOCK_PER_R = 96   # data-block CHIPS per spread factor => 96 coded symbols/block
DD_WINDOW = 512         # decision-directed half-window in CHIPS (0.256 s) — the lever

# Acquisition preamble, unchanged from the coherent family (`RungLink._OTA_LS/_OTA_M`).
OTA_LS, OTA_M = 16, 16
LEAD_SILENCE_S, TAIL_SILENCE_S = 0.3, 0.1

# The wide coarse residual-CFO pre-stage: keep its ±12 Hz span, oversample its grid.
FINE_CFO_COARSE_RANGE_HZ = 12.0
CFO_GRID_OVERSAMPLE = 4.0   # points per 1/T main lobe; 4 restores 8/8 at +20 dB
# The fine residual-CFO stage is OFF for this family: on a fading path its whole-frame
# baseline fits the fade rather than a CFO (module docstring, defect 2). Process-global
# because the OTA links are cached; `main` sets it before anything is built.
FINE_CFO = False

CHANNELS = ("awgn", "good", "moderate")


def coarse_cfo_points(frame_seconds: float,
                      span_hz: float = FINE_CFO_COARSE_RANGE_HZ,
                      oversample: float = CFO_GRID_OVERSAMPLE) -> int:
    """Grid points the wide coarse CFO pre-stage needs for a frame this long.

    The pre-stage (``OTALink._refine_cfo``) maximizes a periodogram of the known
    symbols' phases over ±``span_hz``. That periodogram's main lobe is ``1/T`` wide,
    so a grid step coarser than ``1/(oversample·T)`` can miss it and the argmax lands
    on noise — measured as a **broken decode at +20 dB@4k** at R=8 with the shipped
    241 points (module docstring). Returns an odd count so 0 Hz is on the grid, which
    keeps the zero-residual case bit-identical to the single-stage search.
    """
    pts = int(math.ceil(2.0 * span_hz * oversample * float(frame_seconds)))
    return max(241, pts + 1 if pts % 2 == 0 else pts + 2)


@dataclass(frozen=True)
class MidRung:
    """One candidate mid-ladder rung: spread factor, name, and its derived geometry."""

    spread: int
    name: str
    note: str = ""

    @property
    def config(self) -> TurboLinkConfig:
        return spread_config(self.spread)


def spread_config(spread: int) -> TurboLinkConfig:
    """The mid-ladder family's PHY config — ``_turbo``'s geometry, respread.

    The one config dataclass this family needs already exists:
    :class:`modem.turbo_link.TurboLinkConfig`. Only four fields differ from a
    literal transcription of ``arq.rate_control._turbo("bpsk")``:

    * ``spread_factor`` — the rung's identity, R chips per coded BPSK symbol.
    * ``data_block = 96·R`` chips — 96 coded symbols between pilot clusters either
      way, so the pilot **fraction** is 5% at R=8 instead of ``_turbo``'s 29%;
      measured free against 48·R on ccir_moderate at R=8 (0/24 both, and +2.5% rate).
    * ``dd_window = 512`` chips — the estimator lever (module docstring), a TIME
      window, so it does not scale with R.
    * ``eq_block = 64`` chips — the channel moves far slower than a chip here, so
      redesigning the equalizer every 8 chips is wasted work.

    ``symbol_rate`` is the CHIP rate; every Doppler-dependent estimator inside
    ``TurboLink`` converts Hz to chips through it, so leaving it at the 2400 default
    would silently mis-size them (the field's own docstring).
    """
    if spread < 1 or (spread & (spread - 1)):
        raise ValueError(f"spread factor must be a power of two, got {spread}")
    return TurboLinkConfig(
        symbol_rate=CHIP_RATE,
        spread_factor=spread,
        n_taps=N_TAPS,
        half_window=HALF_WINDOW,
        pilot_len=PILOT_LEN,
        data_block=DATA_BLOCK_PER_R * spread,
        preamble_len=PREAMBLE_LEN,
        n_turbo=N_TURBO,
        eq_block=EQ_BLOCK,
        dd_window=DD_WINDOW,
    )


DEFAULT_RUNGS: tuple[MidRung, ...] = (
    # R=1 is the CONTROL, not a proposed rung: the same code, framing and receiver
    # geometry with no spreading, i.e. rung 3's waveform narrowed to 2000 baud. It is
    # what separates "spreading works" from "the dd_window fix works", and it is the
    # reference every number below is quoted against.
    MidRung(1, "control-bpsk-r1-776bps", "CONTROL: unspread, = rung 3 at 2000 baud"),
    MidRung(2, "spread-bpsk-r2-437bps", "R=2 DS-spread BPSK r1/2, 2000 chips/s"),
    MidRung(4, "spread-bpsk-r4-233bps", "R=4 DS-spread BPSK r1/2, 2000 chips/s"),
    MidRung(8, "spread-bpsk-r8-121bps", "R=8 DS-spread BPSK r1/2, 2000 chips/s"),
    MidRung(16, "spread-bpsk-r16-61bps", "R=16 DS-spread BPSK r1/2, 2000 chips/s"),
)

# Where each rung's waterfall is expected to sit, from the probe sweeps; the grids
# are deliberately wider than the waterfall so a floor above it is visible too.
SNR_GRIDS: dict[int, tuple[float, ...]] = {
    1: (-6, -5, -4, -3, -2, -1, 0, 2, 4, 8, 12),
    2: (-9, -8, -7, -6, -5, -4, -3, -1, 1, 3, 5),
    4: (-12, -11, -10, -9, -8, -7, -6, -4, -2, 0, 2),
    8: (-14, -13, -12, -11, -10, -9, -8, -6, -4, -2, 0),
    16: (-17, -16, -15, -14, -13, -12, -11, -9, -7, -5, -3),
    32: (-20, -19, -18, -17, -16, -15, -14, -12, -10, -8, -6),
}


# --------------------------------------------------------------------------- #
# Link construction. Cached per process so a multiprocessing worker builds the
# LDPC generator once rather than once per task.
# --------------------------------------------------------------------------- #
_CODE: LDPCCode | None = None
_LINKS: dict[int, TurboLink] = {}
_OTAS: dict[tuple[int, bool, int], OTALink] = {}


def code() -> LDPCCode:
    """The ladder's FEC: 802.11n rate-1/2, k=972 — the same block every coherent rung carries."""
    global _CODE
    if _CODE is None:
        _CODE = LDPCCode.from_802_11n("1/2")
    return _CODE


def build_link(spread: int) -> TurboLink:
    """A runnable chip-rate link for this rung (``modem.turbo_link``, the BPSK family)."""
    if spread not in _LINKS:
        c = code()
        _LINKS[spread] = TurboLink(c, Interleaver(c.n, seed=1),
                                   BPDecoder(c.H, max_iter=25, alpha=0.8),
                                   spread_config(spread))
    return _LINKS[spread]


def build_ota(spread: int, fine_cfo: bool | None = None, m: int = OTA_M) -> OTALink:
    """The same link wrapped for real passband audio — what a radio would key.

    ``OTALink`` is typed on ``TurboLink`` and its own docstring already discusses
    spread frames, so this family is *more* native to it than the QAM rungs are; no
    new PHY is built here (the consolidation rule, CLAUDE.md).
    """
    fine = FINE_CFO if fine_cfo is None else bool(fine_cfo)
    key = (spread, fine, int(m))
    if key not in _OTAS:
        link = build_link(spread)
        ota_cfg = OTALinkConfig(
            ls=OTA_LS, m=int(m), lead_silence_s=LEAD_SILENCE_S,
            fine_cfo=fine,
            fine_cfo_coarse_points=coarse_cfo_points(frame_seconds(spread)),
        )
        _OTAS[key] = OTALink(link, PassbandModem(symbol_rate=CHIP_RATE,
                                                 audio_fs=AUDIO_FS,
                                                 carrier_hz=CARRIER_HZ,
                                                 rolloff=ROLLOFF), ota_cfg)
    return _OTAS[key]


def frame_chips(spread: int) -> int:
    """Chips in one modulated frame (preamble + pilot clusters + spread data), emitter truth."""
    link = build_link(spread)
    _, meta = link.modulate(np.zeros(code().k, dtype=int))
    return int(meta["n"])


def frame_seconds(spread: int) -> float:
    """Seconds of modulated stream in one frame, acquisition preamble EXCLUDED."""
    return frame_chips(spread) / CHIP_RATE


def info_bps(spread: int) -> float:
    """Net information rate: k bits per modulated frame, framing overhead included.

    Acquisition preamble excluded, matching how every other coherent rung's
    ``info_bps`` is defined (``arq.airtime.CostModel`` charges the preamble separately,
    once per burst).
    """
    return code().k / frame_seconds(spread)


def keydown_seconds(spread: int) -> float:
    """One standalone frame on the air: acquisition preamble + frame + keying silence.

    The acquisition preamble is ``ls·m`` = 256 chips, which at 2000 baud (sps = 24) is
    **0.128 s**, not the 0.10667 s ``CostModel.preamble_s`` hardcodes for sps = 20. The
    constant is a 2400-baud value and the narrowing workstream has to move it; noted
    here rather than worked around, so the two do not silently disagree.
    """
    return (OTA_LS * OTA_M) / CHIP_RATE + frame_seconds(spread) + LEAD_SILENCE_S + TAIL_SILENCE_S


# --------------------------------------------------------------------------- #
# Leg A — chip-rate FER vs SNR@4k. The ``arq.fer_surface``-comparable measurement.
# --------------------------------------------------------------------------- #
def _fer_point(task: tuple[int, str, float, int, int]) -> tuple[int, str, float, int, int]:
    """Frame errors out of ``n_blocks`` at one (rung, channel, SNR@4k) point.

    **No exception handling.** At chip rate there is no acquisition and therefore no
    expected failure mode: ``demodulate`` either returns bits or the harness is broken,
    and a bare ``except`` here is precisely what has printed FER 1.000 across a whole
    sweep twice in this repo. Leg B, which does have an expected failure, catches
    exactly that one.
    """
    spread, channel, snr4k_db, n_blocks, seed = task
    link = build_link(spread)
    k = code().k
    rng = np.random.default_rng(seed)
    profile = None if channel == "awgn" else get_profile(channel)
    errors = 0
    for _ in range(n_blocks):
        msg = rng.integers(0, 2, k)
        stream, meta = link.modulate(msg)
        x = np.asarray(stream, dtype=complex)
        # Transmit-power convention: the reference is taken BEFORE the channel
        # (channel_sim.awgn.tx_power, R3). On the AWGN arm there is no channel, so it
        # is the same number taken at the same place — not a renormalisation.
        p_tx = tx_power(x)
        if profile is not None:
            x = WattersonChannel(profile, fs=CHIP_RATE, rng=rng).apply(x)
        y, noise_var = add_snr4k_noise(x, p_tx, snr4k_db, CHIP_RATE, rng)
        res = link.demodulate(y, meta, noise_var=noise_var)
        errors += int(np.any(res.message_bits != msg))
    return spread, channel, snr4k_db, errors, n_blocks


def leg_a(rungs, n_blocks: int, jobs: int, channels=CHANNELS) -> dict:
    """FER vs SNR@4k for every rung on every channel; returns the curves + the floors."""
    tasks = []
    for r in rungs:
        for ch in channels:
            for i, snr in enumerate(SNR_GRIDS[r.spread]):
                # Common random numbers ACROSS RUNGS at the same (channel, SNR) point,
                # so two rungs are compared on the same channel realisations — the rule
                # arq.fer_surface was generated under.
                tasks.append((r.spread, ch, float(snr), n_blocks,
                              1000 + 17 * i + 977 * channels.index(ch)))
    t0 = time.time()
    if jobs > 1:
        with Pool(jobs, maxtasksperchild=8) as pool:
            rows = pool.map(_fer_point, tasks, chunksize=1)
    else:
        rows = [_fer_point(t) for t in tasks]
    elapsed = time.time() - t0

    out: dict = {"n_blocks": n_blocks, "wall_s": elapsed, "rungs": {}}
    for r in rungs:
        grid = [float(s) for s in SNR_GRIDS[r.spread]]
        entry = {
            "name": r.name, "spread": r.spread,
            "info_bps": info_bps(r.spread),
            "frame_s": frame_seconds(r.spread),
            "keydown_s": keydown_seconds(r.spread),
            "snr_grid_db": grid, "fer": {}, "error_free_db": {}, "floor": {},
        }
        for ch in channels:
            fer = []
            for snr in grid:
                hit = [row for row in rows
                       if row[0] == r.spread and row[1] == ch and row[2] == snr]
                fer.append(hit[0][3] / hit[0][4])
            entry["fer"][ch] = fer
            # The error-free floor: the lowest SNR from which EVERY higher point on
            # this grid is 0. A single zero with errors above it is a sampling
            # accident, not a floor.
            ef = None
            for i in range(len(grid)):
                if all(f == 0.0 for f in fer[i:]):
                    ef = grid[i]
                    break
            entry["error_free_db"][ch] = ef
            # If the top of the grid is not clean, report the residual as a floor
            # (the `goodput_only` condition — a rung with no error-free SNR).
            entry["floor"][ch] = None if ef is not None else fer[-1]
        out["rungs"][r.name] = entry
    return out


# --------------------------------------------------------------------------- #
# Leg B — the passband gate. Acquisition + decode through real audio.
# --------------------------------------------------------------------------- #
def _passband_point(task: tuple[int, str, float, int, int, bool, float, int]) -> tuple:
    """Decodes / acquisition misses out of ``n`` frames, through the full OTA chain.

    ``OTALink.receive`` raises ``ValueError`` when acquisition misses or the recovered
    frame runs past the audio — the ONE expected failure, and the only one caught.
    Everything else propagates: an API error counted as a frame error is the defect
    that has faked a whole sweep twice here.
    """
    spread, channel, snr4k_db, n, seed, fine_cfo, dial_hz, m = task
    ota = build_ota(spread, fine_cfo, m)
    k = code().k
    rng = np.random.default_rng(seed)
    lead = np.zeros(int(LEAD_SILENCE_S * AUDIO_FS))
    tail = np.zeros(int(TAIL_SILENCE_S * AUDIO_FS))
    fixture = "awgn4k" if channel == "awgn" else f"ccir_{channel}"
    ok = miss = 0
    snr_reports = []
    for _ in range(n):
        msg = rng.integers(0, 2, k)
        audio, meta = ota.transmit(msg)
        keyed = np.concatenate([lead, audio, tail])
        channel_fn = make_profile(fixture, fs=AUDIO_FS, snr4k_db=snr4k_db,
                                  seed=int(rng.integers(1 << 30)), single_shot=True)
        if dial_hz:
            channel_fn = dial_offset_hz(channel_fn, AUDIO_FS, offset_hz=dial_hz)
        try:
            res, info = ota.receive(channel_fn(keyed), meta)
        except ValueError:
            miss += 1
            continue
        ok += int(not np.any(res.message_bits != msg))
        if np.isfinite(info.snr4k_db):
            snr_reports.append(float(info.snr4k_db))
    return (spread, channel, snr4k_db, ok, miss, n,
            float(np.mean(snr_reports)) if snr_reports else float("nan"))


def leg_b(rungs, n_frames: int, jobs: int, sanity_db: float = 20.0) -> dict:
    """Passband gate: a high-SNR sanity point first, then the interesting SNRs.

    The sanity point is not decoration. It is the thing that separates "this rung has
    a floor" from "this harness is broken": at +20 dB@4k on AWGN every rung here MUST
    decode every frame, and the result carries ``sanity_ok`` so a reader can check that
    before reading anything else.
    """
    tasks, out = [], {"n_frames": n_frames, "sanity_db": sanity_db,
                      "fine_cfo": FINE_CFO, "rungs": {}}
    for r in rungs:
        grid = [sanity_db] + [s for s in SNR_GRIDS[r.spread] if s >= SNR_GRIDS[r.spread][2]]
        for ch in ("awgn", "moderate"):
            for i, snr in enumerate(grid):
                tasks.append((r.spread, ch, float(snr), n_frames, 5000 + 31 * i,
                              FINE_CFO, 0.0, OTA_M))
    if jobs > 1:
        with Pool(jobs, maxtasksperchild=4) as pool:
            rows = pool.map(_passband_point, tasks, chunksize=1)
    else:
        rows = [_passband_point(t) for t in tasks]

    for r in rungs:
        entry = {"name": r.name, "spread": r.spread,
                 "coarse_cfo_points": coarse_cfo_points(frame_seconds(r.spread)),
                 "points": [], "sanity_ok": None}
        for spread, ch, snr, ok, miss, n, rep in rows:
            if spread != r.spread:
                continue
            entry["points"].append({"channel": ch, "snr4k_db": snr, "decoded": ok,
                                    "acq_miss": miss, "n": n, "reported_snr4k_db": rep})
            if ch == "awgn" and snr == sanity_db:
                entry["sanity_ok"] = (ok == n)
        out["rungs"][r.name] = entry
    return out


def leg_d(rungs, n_frames: int, jobs: int) -> dict:
    """Why ``fine_cfo=False`` is safe, and what it costs — both measured, neither assumed.

    Two paired columns per rung, on the SAME frames and seeds:

    * **dial offset** — AWGN at 0 dB@4k with the fine stage OFF, at 0 / +5 / −60 /
      +150 Hz. ``channel_sim.profiles.dial_offset_hz`` bounds two SSB radios' dial +
      TCXO error at ±150 Hz, so this is the whole modelled range. If the coarse
      Schmidl–Cox estimate plus the decision-directed tracker cannot absorb it, the
      fine stage cannot be dropped and the family needs a different answer.
    * **the A/B itself** — ccir_moderate at +20 dB@4k with the fine stage on and off.
      That is the point where the defect is unmistakable, because no SNR explanation
      is available at +20 dB.
    """
    tasks = []
    for r in rungs:
        for i, dial in enumerate((0.0, 5.0, -60.0, 150.0)):
            tasks.append((r.spread, "awgn", 0.0, n_frames, 8000 + 13 * i, False, dial,
                          OTA_M))
        for fine in (False, True):
            tasks.append((r.spread, "moderate", 20.0, n_frames, 8500, fine, 0.0, OTA_M))
    if jobs > 1:
        with Pool(jobs, maxtasksperchild=4) as pool:
            rows = pool.map(_passband_point, tasks, chunksize=1)
    else:
        rows = [_passband_point(t) for t in tasks]

    out: dict = {"n_frames": n_frames, "rungs": {}}
    for rung in rungs:
        dial_rows, ab_rows = [], []
        for task, row in zip(tasks, rows):
            if task[0] != rung.spread:
                continue
            record = {"decoded": row[3], "acq_miss": row[4], "n": row[5]}
            if task[1] == "awgn":
                dial_rows.append({"dial_hz": task[6], **record})
            else:
                ab_rows.append({"fine_cfo": task[5], **record})
        out["rungs"][rung.name] = {"dial_offset_awgn_0db": dial_rows,
                                   "fine_cfo_ab_moderate_20db": ab_rows}
    return out


def leg_e(rungs, n_frames: int, jobs: int, m_values=(16, 64, 128)) -> dict:
    """The binding constraint: spreading helps the payload and does NOT help acquisition.

    Leg B's own acquisition-miss column is the finding. The Schmidl–Cox preamble is
    ``ls·m`` = 256 chips = 0.128 s **whatever R is**, so the payload gains
    10·log10(R) and the preamble gains nothing; past some depth every extra chip of
    spreading buys a frame the receiver can no longer find. At R=8 on AWGN, leg B
    measures 11/24 acquisition misses at −10 dB@4k where the chip-rate payload is
    error-free at −12. This is exactly the trade ``prd_robust_mode.md`` §2.1 names —
    "a single-baud waveform cannot have both" — and the crawl family answers it with a
    long low-baud preamble.

    The cheap lever, measured here rather than assumed: lengthen the preamble. ``m``
    repeats of ``ls``=16 chips gives ``10·log10(m/16)`` dB of acquisition gain for
    ``16·m/2000`` s of airtime — m=64 is +6.0 dB for 0.512 s, m=128 is +9.0 dB for
    1.024 s. ``ls`` is NOT changed: it sets the unambiguous CFO capture range
    (``fs/(2·ls·sps)``) and is a wire parameter both ends must agree on.
    """
    tasks = []
    for r in rungs:
        # Two SNRs per rung, straddling where leg B's acquisition misses took over.
        grid = SNR_GRIDS[r.spread]
        probe = (float(grid[3]), float(grid[5]))
        for m in m_values:
            for ch in ("awgn", "moderate"):
                for i, snr in enumerate(probe):
                    tasks.append((r.spread, ch, snr, n_frames, 9000 + 7 * i,
                                  FINE_CFO, 0.0, m))
    if jobs > 1:
        with Pool(jobs, maxtasksperchild=4) as pool:
            rows = pool.map(_passband_point, tasks, chunksize=1)
    else:
        rows = [_passband_point(t) for t in tasks]

    out: dict = {"n_frames": n_frames, "m_values": list(m_values), "rungs": {}}
    for rung in rungs:
        entry = []
        for task, row in zip(tasks, rows):
            if task[0] != rung.spread:
                continue
            entry.append({"m": task[7], "preamble_s": OTA_LS * task[7] / CHIP_RATE,
                          "channel": task[1], "snr4k_db": task[2],
                          "decoded": row[3], "acq_miss": row[4], "n": row[5]})
        out["rungs"][rung.name] = entry
    return out


# --------------------------------------------------------------------------- #
# Leg C — occupied bandwidth off the audio these rungs actually generate.
# --------------------------------------------------------------------------- #
def leg_c(rungs, min_symbols: int = 40000) -> dict:
    """−26 dB / 99% / −3 dB widths, measured over ``min_symbols`` chips of modulation.

    Measured from waveform geometry over tens of thousands of symbols, never from one
    keyed burst: a burst includes the keying transients, and its PSD is too short to
    average, which is how a 2026-09-20 session briefly recorded the opposite finding
    (CLAUDE.md). The −26 dB column is the one 47 CFR §97.3(a)(8) defines and §97.307
    caps at 2800 Hz; the 99% column is Japan's 占有周波数帯幅, capped at 3000 Hz.
    """
    out = {"min_symbols": min_symbols, "us_limit_hz": 2800.0, "jp_limit_hz": 3000.0,
           "rungs": {}}
    for r in rungs:
        link, k = build_link(r.spread), code().k
        rng = np.random.default_rng(20260921)
        streams, total = [], 0
        while total < min_symbols:
            stream, _ = link.modulate(rng.integers(0, 2, k))
            streams.append(np.asarray(stream, dtype=complex))
            total += stream.size
        pm = PassbandModem(symbol_rate=CHIP_RATE, audio_fs=AUDIO_FS,
                           carrier_hz=CARRIER_HZ, rolloff=ROLLOFF)
        audio = pm.to_audio(np.concatenate(streams))
        bw = occupied_bandwidth(audio, AUDIO_FS, nperseg=8192)
        out["rungs"][r.name] = {
            "symbols": int(total), "bw26_hz": bw["bw26_hz"], "bw99_hz": bw["bw99_hz"],
            "bw3_hz": bw["bw3_hz"], "papr_db": papr_db(audio),
            "us_legal": bw["bw26_hz"] <= 2800.0, "jp_legal": bw["bw99_hz"] <= 3000.0,
        }
    return out


# --------------------------------------------------------------------------- #
# The deliverable: ready-to-paste ladder rows.
# --------------------------------------------------------------------------- #
INTEGRATION = """\
INTEGRATION (this script deliberately does not edit arq/rate_control.py)

1. APPEND at ladder indices 19+. Never insert between 8 and 16:
   `modem.split_baud.ROBUST_CRAWL_RUNGS` is keyed by ABSOLUTE rung index ({16,17,18})
   and `rung_config` raises for an index not in it, so inserting anything before 16
   renumbers the crawl family and breaks it. `rate_idx` is a 5-bit wire field (0..31),
   so 19..22 are free. Ladder position stops being monotonic in SNR; nothing depends
   on that (selection reads `snr_floor_db` / the FER surface, never the index).

2. `mode="robust"`, deliberately, even though the waveform is coherent. `mode` is read
   in exactly two places -- `arq.phy.selectable_rungs` (which airtime cap) and
   `arq.phy.session_rungs` (ordering) -- and nothing else in `arq/` or `radio/`
   dispatches on the string. Both do the right thing with "robust":

   * `session_rungs` puts every non-"robust" rung FIRST, most-robust-first by index
     descending, so a `mode="turbo"` rung at index 19..22 would sort AHEAD of rung 3
     and become `session_rungs()[0]` -- the cold-start anchor. Every cold start would
     then open on a 2..16 s deep frame. That is precisely the trap the `session_rungs`
     docstring describes for rung 6. `mode="robust"` sorts these after the coherent
     family: selectable at depth, never the anchor.
   * `selectable_rungs` then admits them under MAX_ROBUST_FRAME_AIRTIME_S (64 s)
     instead of the 15 s coherent cap, so `spread-bpsk-r16-61bps` (about 16.0 s
     per key-down) is admitted as it stands. No new cap constant is needed.

   The cost of the choice: "robust" currently reads as "the split-baud crawl family"
   in `OperatingPoint`'s docstring, so that docstring must be widened to say the
   `mode` field is a SELECTION class (anchor-eligibility + airtime cap), not a
   waveform family -- the waveform is decided by which `*_config` field is set.

3. `OperatingPoint` gains one field, APPENDED so nothing moves:
       spread_config: TurboLinkConfig | None = None
   `arq.rate_control` imports `TurboLinkConfig` from `modem.turbo_link` and grows a
   `_spread(R)` builder beside `_turbo`/`_turbo_good`/`_robust` (copy `spread_config`
   from this module verbatim -- every constant in it is measured).

4. `arq.phy.RungLink` gains a `_build_spread` branch, taken when
   `plan.spread_config is not None`. It is the COHERENT shape -- `is_robust = False`,
   `is_robust = False`, a real `channel_llr` (TurboLinkResult carries one since the
   Chase fix), so burst receive and Chase combining work unchanged:
       link = TurboLink(code, Interleaver(code.n, 1), BPDecoder(code.H, 25, 0.8), cfg)
       self.ota = OTALink(link, PassbandModem(symbol_rate=2000.0),
                          OTALinkConfig(ls=16, m=64, fine_cfo=False,
                                        lead_silence_s=LEAD_SILENCE_S,
                                        fine_cfo_coarse_points=<see 6>))
   `m=64` (0.512 s preamble), NOT the coherent family's 16 -- leg E. That is a WIRE
   parameter for these rungs: a receiver listening blind must try both preamble lengths,
   or the station must know which family it is listening for. Cheapest honest answer is
   that a session already knows its rung; a blind listener pays one extra correlation.
   Note `rung_airtime_s` branches on `plan.robust_config is not None`, NOT on `mode`,
   so a spread rung is priced through `CostModel` from its declared `info_bps`. Every
   `info_bps` below is emitter truth (k / (meta["n"] / 2000)), so the declared and
   emitted figures agree; do not hand-edit them.

5. `fine_cfo=False` is REQUIRED for this family (module docstring, defect 2), and
   `fine_cfo_coarse_points` must be sized to the frame (defect 1). Both are
   receiver-only.

6. Prefer fixing the receiver over configuring around it: make `OTALink._refine_cfo`
   derive its coarse grid from `meta["n"]` (defect 1) and bound the fine stage's
   baseline by the coherence time rather than the whole frame (defect 2). Both are
   defect fixes restoring existing intent, so they are not design-gated -- and defect 1
   is latent for ANY long frame, not only these rungs.

7. `fer_key=None` on every row below. The coherent surface's grid starts at +4 dB@4k
   and these rungs live at -14..+2, so they must NOT be priced on it; with no key they
   fall back to `snr_floor_db` under either criterion, which is correct and safe. The
   JSON carries the measured FER rows for a later surface module.

8. `CostModel.preamble_s` is hardcoded 256*20/48000 for sps=20 (2400 baud). At 2000
   baud the same preamble is 0.128 s. The narrowing workstream owns that constant; it
   under-prices every 2000-baud rung by 21 ms until it moves.
"""


# Delivery fraction a declared `snr_floor_db` corresponds to, CALIBRATED rather than
# chosen: the R=1 control (rung 3's waveform at 2000 baud) delivers 18/32 = 0.563 at
# 0 dB@4k on ccir_moderate through the passband chain, and rung 3's published floor is
# 0.0 dB. So "the SNR at which passband delivery on ccir_moderate first reaches ~0.55,
# and stays there" IS the basis the shipped ladder's floors are already quoted on. Using
# the chip-rate leg-A floor instead would make these rungs non-comparable with the crawl
# rungs beside them, whose -11/-17/-20 were measured through their own passband emitter.
FLOOR_DELIVERY_FRACTION = 0.55


def passband_floor_db(leg_b_result: dict | None, name: str,
                      channel: str = "moderate",
                      frac: float = FLOOR_DELIVERY_FRACTION) -> float | None:
    """Declared floor: lowest SNR@4k whose passband delivery -- and every point above it --
    is at least ``frac``. Requiring every higher point too stops one lucky sample from
    declaring a floor below the waterfall."""
    if leg_b_result is None or name not in leg_b_result.get("rungs", {}):
        return None
    pts = sorted((p for p in leg_b_result["rungs"][name]["points"]
                  if p["channel"] == channel), key=lambda p: p["snr4k_db"])
    if not pts:
        return None
    rates = [p["decoded"] / p["n"] for p in pts]
    for i in range(len(pts)):
        if all(r >= frac for r in rates[i:]):
            return float(pts[i]["snr4k_db"])
    return None


def emit_operating_points(leg_a_result: dict | None, rungs,
                          leg_b_result: dict | None = None) -> str:
    """The ready-to-paste ladder rows, with the measured floor if the legs have run."""
    lines = [
        "    # ------------------------------------------------------------------------------------- #",
        "    # Mid-ladder spread-BPSK rungs 7-10 (scripts/run_midladder_rungs.py). APPENDED -- nothing",
        "    # at 0-18 moves, because `modem.split_baud.ROBUST_CRAWL_RUNGS` is keyed by ABSOLUTE rung",
        "    # index and an insertion before 16 renumbers the crawl family out from under it.",
        "    # NOTE for the next reader: indices 19/20/21 previously held the wide high-rate 16-QAM",
        "    # rungs (r4/5, r5/6, r7/8) built and REVERTED on 2026-09-07 -- they won on the FER surface",
        "    # and lost through the deployed chain (the NOTE below, docs/archive/STATUS_2026-10-06.md). These are unrelated",
        "    # rungs that merely reuse the freed indices; nothing here is a revival of those.",
        "    # DS-spread (modem.robust_mode) BPSK r1/2 on the validated turbo equalizer at 2000 chips/s:",
        "    # R chips per coded symbol buys 10*log10(R) of SNR@4k at conserved Eb/N0, filling the",
        "    # -10..0 dB@4k decade that separated rung 4 (15.38 bps) from rung 3 (803 bps).",
        "    #",
        "    # `mode=\"robust\"` is a SELECTION class, not a waveform family (the waveform is",
        "    # `spread_config`). It is what keeps rung 3 the cold-start anchor: `arq.phy.session_rungs`",
        "    # orders every non-robust rung first, so a `mode=\"turbo\"` rung at index 19+ with a deeper",
        "    # floor would become `session_rungs()[0]` and every cold start would open on a 2-16 s frame.",
        "    # It also puts these under MAX_ROBUST_FRAME_AIRTIME_S (64 s) rather than the 15 s coherent",
        "    # cap, which is what admits the R=16 rung at ~16.0 s per key-down.",
        "    #",
        "    # `regimes={\"slow\"}` -- they need a channel estimate, so they do NOT replace the crawl",
        "    # rungs on a fast-fading path. `fer_key=None`: the coherent surface starts at +4 dB@4k and",
        "    # these live below it, so they are priced on `snr_floor_db` until their own surface exists.",
        "    # `info_bps` is emitter truth (k / (meta['n']/2000)); `rung_airtime_s` prices these through",
        "    # CostModel from it, so do not hand-edit it.",
        "    #",
        "    # `snr_floor_db` is the PASSBAND figure (`passband-sim`): the lowest SNR@4k at which",
        "    # delivery through the full OTALink chain on ccir_moderate -- and every point above it --",
        "    # is at least 0.55. That fraction is calibrated, not chosen: the unspread R=1 control",
        "    # delivers 0.56 at 0 dB@4k, and rung 3's published floor is 0.0 dB, so this is the basis",
        "    # the shipped ladder already quotes. The crawl rungs' -11/-17/-20 are passband figures",
        "    # too, and these rungs sit beside them in the same selection, so a chip-rate floor here",
        "    # would not be comparable with its neighbours.",
    ]
    for r in rungs:
        if r.spread == 1:
            continue    # the control is not a rung
        bps = info_bps(r.spread)
        floor = passband_floor_db(leg_b_result, r.name)
        chip = (leg_a_result["rungs"][r.name]["error_free_db"].get("moderate")
                if leg_a_result is not None else None)
        floor_s = f"{floor:.1f}" if floor is not None else "None  # NOT MEASURED"
        lines += [
            f'    OperatingPoint("{r.name}", "robust", {bps:.1f}, {floor_s},',
            '                   frozenset({"slow"}), spread_config=_spread(%d),' % r.spread,
            '                   goodput_only=True, fer_key=None,',
            f'                   note="DS-spread BPSK r1/2, R={r.spread}, 2000 chips/s; '
            f'{frame_seconds(r.spread):.2f} s frame, {keydown_seconds(r.spread):.2f} s key-down; '
            f'chip-rate error-free {chip} dB@4k on moderate"),',
        ]
    lines += [
        "    # `goodput_only=True` is not a formality: through the passband chain NONE of these",
        "    # reaches FER 0 on ccir_moderate at any SNR -- the flat-fading outage of a 2-8 s frame",
        "    # leaves 10-25% -- so `snr_floor_db` here means 'the SNR from which this rung wins on",
        "    # goodput', exactly as the field's docstring requires, and the error-free criterion",
        "    # must not read it as a promise. The `note` carries the chip-rate error-free floor for",
        "    # comparison; it is 4-7 dB deeper and is NOT what these rungs deliver on the air.",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rungs", default="2,4,8,16",
                    help="comma-separated spread factors (powers of two)")
    ap.add_argument("--blocks", type=int, default=64,
                    help="frames per leg-A point (>=32; a single point is a hypothesis)")
    ap.add_argument("--passband-frames", type=int, default=16,
                    help="frames per leg-B point")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--leg", default="abcd", help="which legs to run, e.g. 'a', 'acd'")
    ap.add_argument("--fine-cfo", action="store_true",
                    help="re-enable OTALink's fine residual-CFO stage (it breaks a long "
                         "frame on a fading path -- see the module docstring, defect 2)")
    ap.add_argument("--out", default="results/midladder_rungs.json")
    ap.add_argument("--ota-m", type=int, default=None,
                    help="Schmidl-Cox preamble repeats (ls=16 fixed). 16 is the shipped "
                         "coherent geometry; leg E measures 64 as the value that removes "
                         "acquisition as the binding term for the spread rungs")
    ap.add_argument("--emit-operating-points", action="store_true")
    ap.add_argument("--emit-from", default=None,
                    help="print the ladder rows from a previous run's JSON and exit "
                         "(no sweep) -- so the paste can be regenerated without "
                         "re-measuring")
    args = ap.parse_args(argv)

    global FINE_CFO, OTA_M
    FINE_CFO = bool(args.fine_cfo)
    if args.ota_m is not None:
        OTA_M = int(args.ota_m)

    rungs = []
    for tok in args.rungs.split(","):
        spread = int(tok)
        match = [r for r in DEFAULT_RUNGS if r.spread == spread]
        rungs.append(match[0] if match else
                     MidRung(spread, f"spread-bpsk-r{spread}", "exploratory"))
    for r in rungs:
        if r.spread not in SNR_GRIDS:
            raise SystemExit(f"no SNR grid for spread factor {r.spread}")

    if args.emit_from:
        prior = json.loads(Path(args.emit_from).read_text())
        print(emit_operating_points(prior.get("leg_a_fer"), rungs,
                                    prior.get("leg_b_passband")))
        print()
        print(INTEGRATION)
        return 0

    result: dict = {"chip_rate": CHIP_RATE, "rolloff": ROLLOFF,
                    "geometry": {"n_taps": N_TAPS, "half_window": HALF_WINDOW,
                                 "pilot_len": PILOT_LEN, "preamble_len": PREAMBLE_LEN,
                                 "n_turbo": N_TURBO, "eq_block": EQ_BLOCK,
                                 "data_block_per_r": DATA_BLOCK_PER_R,
                                 "dd_window": DD_WINDOW},
                    "rungs": {r.name: {"spread": r.spread,
                                       "info_bps": info_bps(r.spread),
                                       "frame_s": frame_seconds(r.spread),
                                       "keydown_s": keydown_seconds(r.spread),
                                       "frame_chips": frame_chips(r.spread)}
                              for r in rungs}}

    print(f"mid-ladder candidates at {CHIP_RATE:.0f} chips/s, beta {ROLLOFF}")
    for r in rungs:
        print(f"  {r.name:26s} R={r.spread:2d}  {info_bps(r.spread):7.1f} bps  "
              f"frame {frame_seconds(r.spread):6.2f} s  key-down {keydown_seconds(r.spread):6.2f} s")
    print()

    if "c" in args.leg:
        result["leg_c_bandwidth"] = leg_c(rungs)
        print("leg C -- occupied bandwidth (real generated audio, >=40 000 chips)")
        for name, row in result["leg_c_bandwidth"]["rungs"].items():
            print(f"  {name:26s} -26 dB {row['bw26_hz']:7.1f} Hz  99% {row['bw99_hz']:7.1f} Hz  "
                  f"PAPR {row['papr_db']:5.2f} dB  US {'OK' if row['us_legal'] else 'OVER'}  "
                  f"JA {'OK' if row['jp_legal'] else 'OVER'}")
        print()

    leg_a_result = None
    if "a" in args.leg:
        leg_a_result = leg_a(rungs, args.blocks, args.jobs)
        result["leg_a_fer"] = leg_a_result
        print(f"leg A -- FER vs SNR@4k, {args.blocks} frames/point, "
              f"{leg_a_result['wall_s']:.0f} s wall on {args.jobs} workers")
        for r in rungs:
            e = leg_a_result["rungs"][r.name]
            print(f"  {r.name}  ({e['info_bps']:.1f} bps, {e['frame_s']:.2f} s frame)")
            print(f"    SNR@4k  " + " ".join(f"{s:6.0f}" for s in e["snr_grid_db"]))
            for ch in CHANNELS:
                print(f"    {ch:8s}" + " ".join(f"{f:6.3f}" for f in e["fer"][ch])
                      + f"   error-free {e['error_free_db'][ch]}"
                      + ("" if e["floor"][ch] is None else f"  FLOOR {e['floor'][ch]:.3f}"))
        print()

    if "b" in args.leg:
        result["leg_b_passband"] = leg_b(rungs, args.passband_frames, args.jobs)
        print(f"leg B -- passband gate through OTALink, {args.passband_frames} frames/point")
        for r in rungs:
            e = result["leg_b_passband"]["rungs"][r.name]
            flag = "PASS" if e["sanity_ok"] else "*** SANITY FAILED -- do not read this row ***"
            print(f"  {r.name}  coarse_cfo_points={e['coarse_cfo_points']}  "
                  f"sanity @ +{result['leg_b_passband']['sanity_db']:.0f} dB: {flag}")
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

    if "d" in args.leg:
        result["leg_d_cfo"] = leg_d(rungs, args.passband_frames, args.jobs)
        print("leg D -- dial-offset robustness with the fine CFO stage off, "
              "and the fine-stage A/B")
        for r in rungs:
            e = result["leg_d_cfo"]["rungs"][r.name]
            dial = "  ".join(f"{p['dial_hz']:+.0f}Hz {p['decoded']}/{p['n']}"
                             for p in sorted(e["dial_offset_awgn_0db"],
                                             key=lambda p: p["dial_hz"]))
            ab = "  ".join(f"fine={p['fine_cfo']} {p['decoded']}/{p['n']}"
                           for p in e["fine_cfo_ab_moderate_20db"])
            print(f"  {r.name}")
            print(f"    awgn @ 0 dB, no fine stage:   {dial}")
            print(f"    ccir_moderate @ +20 dB:       {ab}")
        print()

    if "e" in args.leg:
        result["leg_e_preamble"] = leg_e(rungs, args.passband_frames, args.jobs)
        print("leg E -- acquisition preamble length (ls=16 fixed, m varied)")
        for r in rungs:
            print(f"  {r.name}")
            rows = result["leg_e_preamble"]["rungs"][r.name]
            for ch in ("awgn", "moderate"):
                for m in result["leg_e_preamble"]["m_values"]:
                    cells = [f"{p['snr4k_db']:+.0f}dB {p['decoded']}/{p['n']}"
                             f"(acq-miss {p['acq_miss']})"
                             for p in rows if p["channel"] == ch and p["m"] == m]
                    pre = OTA_LS * m / CHIP_RATE
                    print(f"    {ch:8s} m={m:3d} ({pre:.3f} s preamble)  " + "  ".join(cells))
        print()

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=2, default=float))
    print(f"wrote {args.out}")

    if args.emit_operating_points:
        print()
        print(emit_operating_points(leg_a_result, rungs,
                                    result.get("leg_b_passband")))
        print()
        print(INTEGRATION)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
