"""Seeded, virtual-clock protocol simulator — the instrument three gated rows are missing (T6).

**What it is for.** H2 (narrow the acquisition search), H3b (the Chase ack-state clear) and H6
(a burst built before a rung drop) all sit on owner gates with no measurement that could settle
them, because the existing two-station harnesses either run real passband audio (slow, and
the waveform's behaviour is tangled with the protocol's) or skip the clock entirely. This module
runs the **real** link layer — :class:`~arq.turn.TurnSession` over :class:`~arq.link.AdaptiveLink`,
wired exactly as ``scripts/stations/station_v0_03.py`` wires them — between two stations on one
virtual timeline, with the PHY replaced by a per-rung frame-error model replayed from the measured
FER surfaces. Waveform behaviour and protocol behaviour are decoupled: a change to the turn
protocol can be A/B'd over N seeds x M channels in seconds, with a ``branch / baseline`` goodput
ratio per scenario.

**Baseline copied** (CLAUDE.md, "proven, but better"): Mercury's ``tests/sim`` — the real
``arq_fsm.c`` under a virtual clock, seeded channels, a per-mode PER model measured separately by
the raw waveform tools and replayed in, named invariants asserted every run (they report 0
integrity corruptions across 140 runs), and a branch-vs-trunk ratio per channel
(``docs/reference/prior_art_arq.md``). **The improvement** is that nothing here is re-implemented:
the scheduler is :class:`arq.wallclock_sim.WallClockSim` (event-driven, causally consistent,
reply-at-burst-end — its ``robust`` scheduling mode, which decodes a full-window capture through
the station's own ``AdaptiveLink.receive`` + ``absorb_window``), the stations are built by
:func:`arq.wallclock_sim.build_stations` (the station's own wiring, `arq.stack.build_stack`, with the
statistical link passed as its link class), and the
error model reads the same surfaces the rate controller selects on.

What is replaced, and only this:

* **The PHY** — each :class:`~arq.phy.RungLink` is wrapped by :class:`StatRung`, which keeps every
  geometric fact of the real link (``k``, ``fs``, frame and key-down airtime, burst capacity —
  read off the real object, emitter truth, never a price table) but replaces modulation with a
  :class:`BurstToken` and demodulation with a replay of the token's pre-drawn per-frame outcome.
  Real frames still go through ``Frame.to_bits`` / ``Frame.from_bits``, so framing and CRC are the
  production code.
* **The medium** — :class:`ReplayChannel` duck-types :class:`arq.wallclock_sim.RadioChannel`: it
  places tokens on the timeline, and a capture returns the peer emissions that started inside the
  window. Two stations' overlapping emissions destroy each other (half-duplex collision), and a
  burst that started before the window opened is lost (its preamble was not heard).

The frame-error model (:class:`FerModel`), stated because it is the tempting thing to over-read:
inside a surface's measured grid it is the surface, linearly interpolated (the same numbers
:func:`arq.rate_control.expected_fer` returns). **Outside it, and for rungs with no surface, it is
a model, not a measurement**: a logistic cliff with FER 0.10 at the rung's declared
``snr_floor_db`` and ``fer_width_db`` per e-fold (default 0.5 dB, i.e. ~2 dB from FER 0.9 to 0.1 —
the 1-2 dB cliff Mercury measured on every mode). Below the coherent grid (+4 dB) the cliff is
combined with the surface's bottom value as ``max(...)`` so it can only get worse, never better,
than what was measured. **Rung 3 (the anchor) is the only rung with no surface** and runs on the
cliff alone -- rungs 7/8/9 had none when this was written and have had measured crawl-surface
rows since 2026-09-26, so all six robust rungs are now priced from measurement. Every run records
which source priced each rung (``fer_sources``), and any result that turns on a rung's FER should
quote it. Frames within a burst are
drawn independently; slow fading enters through the SNR trajectory, not a per-burst fade.

Three pricing options, all **off by default** and byte-identical to the above when off (backlog
P1, ``docs/bench_results/honest_pricing_2026-09-27.md``): ``Scenario.fer_source`` swaps the
coherent rows for ones regenerated through the station chain (or at baseband with the ladder's
own config, or just adds rung 3's own row) from ``arq.fer_surface_chain``; and
``Scenario.snr_est_model`` replaces "true SNR plus noise" with the measured split-baud
estimator ceiling (:func:`estimator_report`). Neither changes the shipped surface or the
controller; they exist so the matrix can be A/B'd against a more faithful pricing. The third
(backlog P2, ``payload_bit_pricing_2026-09-27.md``) is ``Scenario.pricing``, which changes what
the two CONTROLLERS rank on -- block bits (today) or the payload bits a session delivers per
block -- and nothing else; the reported goodput has always been delivered payload bytes.

The rung-dependent loss term (:class:`IsiModel`, ``Scenario.isi_spread_ms`` / ``p_isi_loss``) is
**a model, not a measurement, and it is opt-in**: at its defaults the channel draws exactly what
it drew before the term existed (the same seed gives the same record). It exists because
``p_loss`` erases every rung alike, so a controller that descends can never find a better rung
and no fix can be priced (C1, ``docs/reference/prd_c1_fade_cliff_trigger.md`` S0a). The physics it
stands in for: an echo delayed by the spread spills into the following symbol, so a rung is
vulnerable in proportion to how much of its receiver's tolerance window the echo exceeds — the
symbol period for the non-coherent families, the equalizer span for the coherent one. Every
number it produces is read off the live :class:`~arq.phy.RungLink` (``symbol_rate``,
``payload_baud``, ``n_taps``), never a table of rung numbers, and every run records the
per-rung erasure it applied (``loss_model``) so a result states its own model parameters.

Not modelled (and so not measurable here): Chase combining (the stub carries no channel LLR),
acquisition-gate false alarms, CFO, and CPU cost beyond :class:`~arq.wallclock_sim.CpuModel`'s
default ratio. The streaming receiver's carrier tracker is not modelled BY DEFAULT: every window
closes at the peer burst's end. ``run_one(rx_window_model="tracker")`` replaces that with the
deployable receiver's measured crawl-window behaviour (``arq.rx_window_model``,
``docs/bench_results/crawl_receive_fidelity_2026-09-28.md``), which moves several crawl verdicts.
Evidence class of every number: ``sim``.

Named invariants, asserted on every run (:func:`check_invariants`):

* ``integrity`` — the responder's reassembled wire stream is a prefix of the initiator's, in order,
  and a responder that reports ``delivery_complete`` holds exactly the sent payload. Zero
  corruptions is the bar.
* ``liveness`` — the session terminates within the scenario's virtual-time bound, or was still
  making delivery progress in its last ``progress_window_s``. Neither is a deadlock.
* ``no_exception`` — no exception escaped the session loop. H6 is the known case
  (``arq/tests/test_burst_survives_a_late_rung_drop.py``): ``AdaptiveLink.transmit`` refuses a
  burst the rung cannot key, correctly, and nothing upstream prevents the situation.

PARKED: an instrument, not a station capability — the same shape as :mod:`arq.pedestal_audit`.
The station keys a radio; it does not simulate a peer, and nothing on
``scripts/stations/station_v0_03.py``'s import closure calls anything here. It lives in ``arq/``
so it can drive :class:`~arq.turn.TurnSession` and :class:`~arq.link.AdaptiveLink` directly
rather than fork them. Registered as the ``protocol_simulator`` row in
``scripts/tests/reachability.py``.

Run it: ``python -m arq.protosim run --seeds 8 --out base.json`` then, on a branch,
``python -m arq.protosim run --seeds 8 --out branch.json`` and
``python -m arq.protosim compare base.json branch.json``. ``scripts/run_protosim.py`` is the same
entry point. The validation note is ``docs/bench_results/protosim_t6_2026-09-23.md``.
"""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import json
import math
import subprocess
import sys
import traceback
from dataclasses import asdict, dataclass, field, replace
from types import SimpleNamespace
from typing import Any, Iterable

import numpy as np

from . import wallclock_sim as _wcs
from .airtime import PRICINGS
from .frame import Frame, FrameType
from .link import AdaptiveLink, robust_ctl_preamble
from .phy import RungLink, RungRx
from .rate_control import (DEFAULT_LADDER, DEFAULT_SELECTOR_SURFACE, SELECTOR_SURFACES,
                           _is_crawl_curve)
from .rx_window_model import RX_WINDOW_MODELS as _RX_WINDOW_MODELS
from .turn import TurnState
from .fer_surface import CHANNELS as COHERENT_CHANNELS
from .fer_surface import FER_SURFACE as COHERENT_SURFACE
from .fer_surface import SNR_GRID_DB as COHERENT_GRID
from .fer_surface_crawl import CHANNELS as CRAWL_CHANNELS
from .fer_surface_crawl import FER_SURFACE as CRAWL_SURFACE
from .fer_surface_crawl import SNR_GRID_DB as CRAWL_GRID

__all__ = [
    "Scenario", "FerModel", "BurstToken", "StatRung", "StatAdaptiveLink", "ReplayChannel",
    "run_one", "run_matrix", "check_invariants", "compare", "default_scenarios",
    "deep_fade_scenarios", "fade_duration_scenarios", "peer_vanishes_scenarios", "fade_lift_s",
    "h6_scenario", "h6_fade_scenario", "INVARIANTS", "IsiModel", "symbol_period_s",
    "c1_scenarios", "silence_table", "FER_SOURCES", "SNR_EST_MODELS", "ESTIMATOR_CEILING_DB",
    "estimator_report", "PRICINGS",
]

INVARIANTS = ("integrity", "liveness", "no_exception")

#: Legal values of :attr:`Scenario.fer_source`; the first is today's behaviour.
FER_SOURCES = ("shipped", "shipped+anchor", "baseband", "chain")
#: Legal values of :attr:`Scenario.snr_est_model`; the first is today's behaviour.
SNR_EST_MODELS = ("gaussian", "isi_ceiling")
#: Legal values of :attr:`Scenario.snr_timing`. ``"frame"`` is the default since owner gate 14 of
#: 2026-09-28; ``"keydown"`` stays selectable as the measurement arm every earlier verdict used.
SNR_TIMINGS = ("keydown", "frame")

#: How an ACK-only key-down is priced (``prd_ack_ir_2026-09-29.md``, owner gate 2026-09-29: build
#: and prove). ``"frame"`` is today: the ACK is a full coded frame on its rung. ``"detected"``
#: charges the known-sequence ACK measured through the passband chain instead -- the sequence
#: length that reached P(detect) >= 0.99 at the rung's declared floor, plus the coherent keying
#: bracket -- while the frame's FATE is still drawn from the rung's own FER. That keeps the arm
#: conservative (a detected ACK sized for its floor misses less often than a coded frame there)
#: and isolates the one thing being priced: airtime. A PRICING MODEL, not an implementation.
#: ``"protocol"`` runs the IMPLEMENTATION: both sessions built with ``detected_ack=True``, the
#: receiver keying a code only when its design conditions hold, the sender reconstructing,
#: suppressing and confirming -- with :class:`StatDackPhy` standing in for the air interface.
ACK_MODELS = ("frame", "detected", "protocol")

#: (SNR@4k, chips) at which the chain-measured detected ACK first reached P(detect) >= 0.99
#: (``scripts/run_ack_detection_chain.py``, ``passband-sim``, ccir_moderate + 8 Hz, +-0.25 s window).
DETECTED_ACK_POINTS = ((0.0, 256), (-10.0, 4096), (-15.0, 8192), (-20.0, 24576))
DETECTED_ACK_CHIP_RATE = 2000.0
DETECTED_ACK_BRACKET_S = 0.41      # arq.airtime.KEYDOWN_BRACKET_S: lead + tail silence + RRC runout

#: What the detected ACK replaces: an acknowledgement-only key-down with an EMPTY loss bitmap.
#: The acknowledgement rides KEEPALIVE far more than ACK -- a turn with no data to send answers
#: with a KEEPALIVE carrying ``ack_seq``, the SACK bitmap (``seq`` on every non-DATA frame,
#: ``TurnSession._frame``) and the rate report; measured 55 KEEPALIVE key-downs to 2 ACK over
#: two sessions. A non-empty bitmap still needs the full frame (the "NAK, bitmap follows" case),
#: so it keeps its full price -- conservative. The rate report is assumed carried by the
#: sequence set (rate up / down / hold); its quantisation loss is NOT priced.
_DETECTABLE_ACK_TYPES = frozenset({FrameType.ACK, FrameType.KEEPALIVE})


def detected_ack_s(floor_db: float) -> float:
    """Key-down seconds of a detected ACK sized for a rung whose floor is ``floor_db``.

    Log-linear in chips between the measured points; clamped at both ends (never shorter than
    the 0 dB point, never longer than the -20 dB one -- nothing below -20 dB was measured)."""
    snrs = [p[0] for p in DETECTED_ACK_POINTS][::-1]
    logc = [math.log2(p[1]) for p in DETECTED_ACK_POINTS][::-1]
    x = min(max(float(floor_db), snrs[0]), snrs[-1])
    chips = 2.0 ** float(np.interp(x, snrs, logc))
    return chips / DETECTED_ACK_CHIP_RATE + DETECTED_ACK_BRACKET_S


def _all_detectable_acks(msgs) -> bool:
    """True when every frame of a key-down is an acknowledgement with an empty loss bitmap."""
    for m in msgs:
        f = Frame.from_bits(np.asarray(m, dtype=np.uint8))
        if not isinstance(f, Frame) or f.type not in _DETECTABLE_ACK_TYPES or f.seq != 0:
            return False
    return bool(msgs)

#: The split-baud in-burst estimator's reporting ceiling on ``ccir_moderate`` (1 ms two-path),
#: dB@4k, by ladder rung NAME -- the "highest median report over the grid" table of
#: ``docs/bench_results/estimator_bias_2026-09-23.md`` (24 frames/point, `sim`). Mechanism
#: (``c3_estimator_ceiling_is_isi_2026-09-25.md``): an echo puts signal-derived energy into the
#: tone dimensions the estimator calls noise, so it converges on signal-to-ISI as SNR rises.
#: Measured on ONE channel; :func:`estimator_report` applies it whatever ``surface_channel``
#: says, and the run record labels it a model for that reason. Coherent rungs are absent
#: because they were measured unbiased (<= 0.3 dB of realised SNR) on both channels.
from arq.rate_control import ESTIMATOR_CEILING_DB  # one home: arq/rate_control.py


def estimator_report(rung: int, true_snr_db: float, model: str = "gaussian") -> float:
    """The MEDIAN report a rung's estimator gives at ``true_snr_db`` (noise is added by the caller).

    ``"gaussian"`` returns the truth (today's model). ``"isi_ceiling"`` returns the truth for
    a rung without a ceiling and, for a split-baud rung, the signal-to-(noise + ISI) that the
    in-burst estimator measures: ``1 / (1/snr + 1/ceiling)`` in linear power. Checked against the
    measured biases on rung 8 at +3/+6/+10 dB (-2.0/-3.1/-5.1 measured; this gives
    -1.5/-2.7/-5.0) in ``test_protosim_honest_pricing.py``.
    """
    if model == "gaussian":
        return float(true_snr_db)
    if model != "isi_ceiling":
        raise ValueError(f"unknown snr_est_model {model!r}")
    ceil = ESTIMATOR_CEILING_DB.get(DEFAULT_LADDER[rung].name)
    if ceil is None:
        return float(true_snr_db)
    lin = 1.0 / (10.0 ** (-float(true_snr_db) / 10.0) + 10.0 ** (-ceil / 10.0))
    return float(10.0 * math.log10(lin))



# --------------------------------------------------------------------------------------------- #
# Scenarios
# --------------------------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Scenario:
    """One channel scenario: an SNR trajectory plus per-frame loss, and the session's knobs.

    ``snr_knots`` is a piecewise-linear SNR@4k trajectory ``((t_s, snr_db), ...)`` in virtual
    seconds, held flat beyond its ends: one knot is a static channel, two a drift, four a fade.
    ``p_loss`` is an independent per-frame erasure on top of the FER model (a model of anything
    the surface does not carry — QRM, a missed key-up). ``ba_offset_db`` makes the reverse path
    (responder -> initiator) that much stronger (negative = weaker).

    ``isi_spread_ms`` / ``p_isi_loss`` switch on the rung-dependent erasure of :class:`IsiModel`
    — a MODEL of an ISI-limited path, not a measurement — on top of ``p_loss``. Both default to
    0.0, which is exactly the channel as it was before the term existed (``test_protosim.py``
    pins the draw stream). A rung whose tolerance window the spread exceeds loses ``p_isi_loss``
    of its frames; a slower rung loses proportionally less (:meth:`IsiModel.p_erase`).
    """

    name: str
    snr_knots: tuple[tuple[float, float], ...]
    p_loss: float = 0.0
    surface_channel: str = "moderate"
    snr_est_std_db: float = 1.0
    ba_offset_db: float = 0.0
    #: The reverse path's own trajectory (responder -> initiator), replacing ``snr_knots`` + ``ba_offset_db`` for that
    #: direction when set: a fade on one path only, as stack-sim schedules each direction (``--snr-ba``).
    snr_knots_ba: tuple[tuple[float, float], ...] | None = None
    #: Instrument (2026-11-29, `prd_compact_connect_2026-11-29.md` S5): the trajectory's first change starts this many
    #: seconds after the initiator's first DATA key-down instead of at its own time, so a fade written for "10 s" lands
    #: in the session on every tree, however long its opening. ``None`` is the trajectory as written.
    fade_after_first_data_s: float | None = None
    payload_bytes: int = 600
    max_burst: int = 8
    rungs: tuple[int, ...] | None = None
    doppler: float | None = None
    #: Both ends advertise robust control, as the station does (`--robust-establish`, default on since the owner gate
    #: of 2026-10-06; `test_deployable_defaults.py` ties the two). ``False`` models an opt-out station, whose deep
    #: fades have only the S2 path (`prd_deep_fade_control_2026-11-12.md` §3).
    robust_control: bool = True
    fer_width_db: float = 0.5
    responder_start_s: float = 0.0
    max_virtual_s: float = 3600.0
    progress_window_s: float = 900.0
    isi_spread_ms: float = 0.0
    p_isi_loss: float = 0.0
    #: MEASURED per-rung erasure on a long-delay path, ``((rung, p), ...)`` -- replaces the
    #: ``isi_spread_ms`` / ``p_isi_loss`` model when set (:class:`IsiModel` ``table``).
    isi_rung_loss: tuple[tuple[int, float], ...] = ()
    #: C-disp A/B: ``False`` runs both selectors without the Doppler gate on rungs 0-1
    #: (:attr:`arq.rate_control.RateController.doppler_gate`).
    doppler_gate: bool = True
    #: Which measured surface prices the coherent rungs (backlog P1, review #2 -- "pricing is
    #: not honest end to end"). ``"shipped"`` is today: ``arq.fer_surface`` rows and the cliff
    #: for rung 3. ``"shipped+anchor"`` adds rung 3's own row measured the way the others were
    #: (baseband, surface convention). ``"baseband"`` prices rungs 0-3 on rows measured at
    #: baseband with the LADDER's own ``turbo_config`` (rungs 0-1 fly ``n_turbo=8`` where their
    #: shipped rows were measured at 10). ``"chain"`` prices them on rows measured THROUGH THE
    #: STATION CHAIN (RungLink, 48 kHz, keying bracket, 8 Hz dial, own acquisition in a listen
    #: window). The last three read ``arq.fer_surface_chain`` (generated by
    #: ``scripts/run_surface_through_chain.py``) and fall back to the shipped rule for any rung
    #: that module does not carry. Every run records which source priced each rung.
    fer_source: str = "shipped"
    #: How the reported SNR is drawn from the true one. ``"gaussian"`` is today: true SNR plus
    #: N(0, ``snr_est_std_db``). ``"isi_ceiling"`` first passes the true SNR through the
    #: MEASURED behaviour of the split-baud in-burst estimator on a 1 ms path -- it reports
    #: signal-to-(noise + ISI), so it saturates at a per-rung ceiling
    #: (:data:`ESTIMATOR_CEILING_DB`, ``estimator_bias_2026-09-23.md``,
    #: ``c3_estimator_ceiling_is_isi_2026-09-25.md``) -- and leaves the coherent rungs unbiased,
    #: as measured (within 0.3 dB). Same number of generator draws either way, so the frame
    #: outcomes are paired between the two models and only the report differs.
    snr_est_model: str = "gaussian"
    #: Modelled drive (BACKLOG 2aa). ``"normalised"`` is today: every key-down arrives at the trajectory's SNR. With
    #: ``"keyed"`` each key-down arrives at its family's keyed power offset from ``snr_ref``'s
    #: (`arq.phy.KEYED_POWER_REFERENCES`: a robust frame 6.63 dB above the anchor's label, a detected ACK with the
    #: anchor), and a detected ACK's fate is drawn from the station gate's measured curve at that arrival SNR
    #: (`arq.dack_curve`) instead of its route rung's FER. The trajectory then names ``snr_ref``'s arrival SNR.
    drive: str = "normalised"
    snr_ref: str = "anchor"
    #: What BOTH stations' rate controllers count in their goodput numerator (backlog P2,
    #: review #6): ``"block"`` is today -- PHY block bits, the pricing every published figure
    #: uses; ``"payload"`` counts the bytes a session delivers per block (``k`` less the 88-bit
    #: v4 header + CRC), which is 8.3% of a k=96 crawl block and 90.5% of a k=972 one. Threaded
    #: to :func:`arq.wallclock_sim.build_stations` -> :class:`arq.link.AdaptiveLink` ->
    #: :attr:`arq.rate_control.RateController.pricing`; nothing in the PHY stub, the channel or
    #: the FER model reads it, so the frame outcomes are drawn identically and only the
    #: selection can differ. The delivered goodput this simulator REPORTS has always been
    #: payload bytes over virtual time, whichever pricing the controller selects on.
    pricing: str = "block"
    #: Which measured rows BOTH stations' SELECTORS price the coherent rungs on
    #: (:data:`arq.rate_control.SELECTOR_SURFACES`; the WS-C repricing gate,
    #: ``docs/bench_results/repricing_package_2026-09-28.md``). Defaults to what the station ships,
    #: :data:`arq.rate_control.DEFAULT_SELECTOR_SURFACE` (``"shipped+rung8"`` since owner gate 4 of
    #: 2026-09-28). This is the controller's belief, independent of :attr:`fer_source` (the
    #: channel's truth): the two can be set apart to measure what a mis-priced selector costs. The
    #: selector reads a coherent row only when the Doppler is KNOWN, so with :attr:`doppler`
    #: ``None`` every value is inert.
    selector_surface: str = DEFAULT_SELECTOR_SURFACE
    #: When a key-down's frames meet the SNR trajectory. ``"frame"`` (the DEFAULT since owner gate
    #: 14 of 2026-09-28) draws each frame at the trajectory's value at that frame's own midpoint,
    #: frames spaced evenly over the key-down (the same convention :meth:`ReplayChannel.capture`
    #: uses for when a frame ends). ``"keydown"``, the default until then and kept selectable,
    #: draws every frame of a key-down at the trajectory's value at the key-down's START, so a
    #: 6.7 s coherent burst keyed 4.6 s before a fade is drawn entirely at the pre-fade SNR even
    #: though its last frames are on the air during the ramp. Paired by seed, and identical draw
    #: for draw wherever the trajectory is flat over a key-down (so on a static scenario, end to
    #: end); once one frame's outcome differs the streams part, because the loss draw
    #: short-circuits. The flip moved one verdict's sign -- S2 on ``fade+6-to-0@8s`` goes to
    #: 0.71x goodput (slower, not lost) -- and the owner accepted it
    #: (``docs/bench_results/ws_c_gates_2026-09-28.md``,
    #: ``docs/bench_results/known_doppler_fade_2026-09-28.md``).
    snr_timing: str = "frame"
    #: How an ACK-only key-down is priced; see :data:`ACK_MODELS`. ``"protocol"`` (the implemented
    #: detected ACK, the station's default) since 2026-10-17 (BACKLOG T-rd); it was ``"frame"``, a
    #: coded acknowledgement frame, which moved the standing matrix's medians by at most 2% and one
    #: fade by 23% (`ack_model_fidelity_2026-10-12.md`). Name the model when comparing with older runs.
    ack_model: str = "protocol"
    #: ``ack_model="protocol"`` only: the probability, per armed listen window, that the detector
    #: reports an all-received code where nothing was sent -- ALWAYS with the tag the sender
    #: expects (the worst case; a real false alarm hits it ~3/8 of the time). Falsifiers F1/F2
    #: of ``prd_ack_ir_2026-09-29.md`` inject it at 1e-2, >= 10x the design P(fa).
    false_ack_rate: float = 0.0
    #: TurnConfig overrides for both stations (instrument hook; empty = as built). Used by the
    #: reply-window A/B (`prd_reply_window_2026-09-29.md`).
    turn_overrides: tuple = ()
    #: The addressed CONNECT (W-v5 item 4, the protocol since B4): the initiator JA1CALL calls ``target``
    #: and the responder is JA2CALL.
    target: str = "JA2CALL"
    #: Rung 15's drive gate (owner gate 2026-10-18): (initiator, responder) key at a calibrated drive,
    #: each advertising ``CAP_CALIBRATED_DRIVE`` in its CONNECT as the station does after
    #: ``--calibrate-drive`` / ``--tx-peak`` or a stored calibration. Default both: since A13 (owner 2026-12-11,
    #: ``prd_calibrated_default_2026-12-11.md``) a station is calibrated by default, so rung 15 flies where its row
    #: allows (it was ``(False, False)`` until 2026-12-24; ``test_deployable_defaults.py`` ties the two now).
    calibrated_drive: tuple = (True, True)
    #: Limp mode (A13 §3 item 4): ``False`` for a station with no calibration on its band, which clears CONNECT bit 3
    #: (``CAP_CALIBRATED_FAMILY``) and so flies neither rung 0 nor rung 15 in the direction it keys; a limp station
    #: also never sets bit 6, so ``False`` here clears that station's :attr:`calibrated_drive` too, as the station
    #: does (``scripts/stations/station_v0_03.py``). Default both calibrated.
    calibrated_family: tuple = (True, True)
    #: Price robust CONTROL frames on their own measured curves (`arq.fer_surface_control`,
    #: `scripts/run_hctl_control_floors.py`) instead of their rung's data curve -- a 232-bit
    #: CONNECT is not a 96-bit data frame. Both arms of a comparison must share it.
    control_fer: bool = False

    def __post_init__(self):
        if self.ack_model not in ACK_MODELS:
            raise ValueError(f"ack_model must be one of {ACK_MODELS}, got {self.ack_model!r}")
        if self.snr_timing not in SNR_TIMINGS:
            raise ValueError(f"snr_timing must be one of {SNR_TIMINGS}, got {self.snr_timing!r}")
        if self.fer_source not in FER_SOURCES:
            raise ValueError(f"fer_source must be one of {FER_SOURCES}, got {self.fer_source!r}")
        if self.selector_surface not in SELECTOR_SURFACES:
            raise ValueError(f"selector_surface must be one of {SELECTOR_SURFACES}, "
                             f"got {self.selector_surface!r}")
        if self.snr_est_model not in SNR_EST_MODELS:
            raise ValueError(f"snr_est_model must be one of {SNR_EST_MODELS}, "
                             f"got {self.snr_est_model!r}")
        if self.pricing not in PRICINGS:
            raise ValueError(f"pricing must be one of {PRICINGS}, got {self.pricing!r}")
        if self.drive not in ("normalised", "keyed"):
            raise ValueError(f"drive must be 'normalised' or 'keyed', got {self.drive!r}")
        if self.snr_ref not in ("anchor", "robust"):
            raise ValueError(f"snr_ref must be 'anchor' or 'robust', got {self.snr_ref!r}")

    def fade_anchor_s(self) -> float:
        """The last knot time before the trajectory first changes (``fade+6-to--13@10s``: 10.0)."""
        knots = list(self.snr_knots) + list(self.snr_knots_ba or ())
        t0 = min(k[0] for k in knots)
        changes = [t for seq in (self.snr_knots, self.snr_knots_ba or ()) for (t, v) in seq if v != seq[0][1]]
        if not changes:
            return float(max(k[0] for k in knots))
        first = min(changes)
        return float(max([t for seq in (self.snr_knots, self.snr_knots_ba or ()) for (t, _v) in seq if t < first]
                         or [t0]))

    def snr_at(self, t_s: float, a_to_b: bool = True) -> float:
        if not a_to_b and self.snr_knots_ba is not None:
            return float(np.interp(float(t_s), [k[0] for k in self.snr_knots_ba], [k[1] for k in self.snr_knots_ba]))
        ts = [k[0] for k in self.snr_knots]
        vs = [k[1] for k in self.snr_knots]
        snr = float(np.interp(float(t_s), ts, vs))
        return snr if a_to_b else snr + self.ba_offset_db

    # -- constructors for the three shapes the T6 row names ---------------------------------- #
    @classmethod
    def static(cls, name: str, snr_db: float, **kw) -> "Scenario":
        return cls(name=name, snr_knots=((0.0, float(snr_db)),), **kw)

    @classmethod
    def drift(cls, name: str, snr0_db: float, db_per_hour: float, hours: float = 1.0,
              **kw) -> "Scenario":
        """A linear drift — the 5-7 dB/hour a real path moves (CLAUDE.md C1)."""
        t1 = 3600.0 * hours
        return cls(name=name, snr_knots=((0.0, float(snr0_db)),
                                          (t1, float(snr0_db) + db_per_hour * hours)), **kw)

    @classmethod
    def fade(cls, name: str, snr_hi_db: float, snr_lo_db: float, t_start_s: float,
             duration_s: float, ramp_s: float = 1.0, **kw) -> "Scenario":
        """A fade: ``snr_hi`` -> ``snr_lo`` over ``ramp_s`` at ``t_start_s``, held, and back."""
        t0, t1 = float(t_start_s), float(t_start_s) + float(duration_s)
        return cls(name=name, snr_knots=((0.0, snr_hi_db), (t0, snr_hi_db),
                                          (t0 + ramp_s, snr_lo_db), (t1, snr_lo_db),
                                          (t1 + ramp_s, snr_hi_db)), **kw)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["snr_knots"] = [list(k) for k in self.snr_knots]
        if self.snr_knots_ba is not None:
            d["snr_knots_ba"] = [list(k) for k in self.snr_knots_ba]
        d["rungs"] = None if self.rungs is None else list(self.rungs)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Scenario":
        d = dict(d)
        d["snr_knots"] = tuple(tuple(k) for k in d["snr_knots"])
        if d.get("snr_knots_ba") is not None:
            d["snr_knots_ba"] = tuple(tuple(k) for k in d["snr_knots_ba"])
        if d.get("turn_overrides"):
            d["turn_overrides"] = tuple(tuple(x) for x in d["turn_overrides"])
        if d.get("rungs") is not None:
            d["rungs"] = tuple(d["rungs"])
        return cls(**d)


def h6_scenario() -> Scenario:
    """The H6 validation case: the xfail's own operating point, replayed.

    ``test_burst_survives_a_late_rung_drop.py`` runs a real-audio session at 0 dB@4k, 600 B of
    prose, burst cap 8, full ladder. At 0 dB the anchor (rung 3, cap 64) opens the session and
    the rate loop then drops to a single-frame split-baud rung; a burst built on the turn before
    the drop is keyed after it, and ``AdaptiveLink.transmit`` refuses it.
    """
    return Scenario.static("h6-static0", 0.0, payload_bytes=600, max_burst=8)


def h6_fade_scenario() -> Scenario:
    """The same hole reached by a FADE: +6 dB (coherent, cap 64) falling to 0 dB at t = 8 s."""
    return Scenario.fade("fade+6-to-0@8s", 6.0, 0.0, t_start_s=8.0, duration_s=600.0,
                         ramp_s=2.0, payload_bytes=3000, max_virtual_s=2400.0)


def c1_scenarios(p: float = 0.7, spread_ms: float = 7.0) -> list[Scenario]:
    """The C1 fade-cliff pair (``prd_c1_fade_cliff_trigger.md`` F2), NOT in the default matrix.

    Both sit at static +12 dB@4k, far above every coherent floor, and erase ``p`` of the
    coherent frames. The first erases every rung alike (the 2026-09-25 measurement, in which a
    descent has nothing to find); the second erases by :class:`IsiModel` at ``spread_ms`` so the
    slow rungs survive — the arm on which a fallback trigger's benefit can be priced at all, and
    the arm whose ``branch / base`` must stay ~1.0 on the first if the benefit is real.
    """
    return [
        Scenario.static(f"static+12-loss{p:g}", 12.0, p_loss=p, payload_bytes=3000),
        Scenario.static(f"static+12-isi{spread_ms:g}ms-{p:g}", 12.0, payload_bytes=3000,
                        isi_spread_ms=spread_ms, p_isi_loss=p),
    ]


#: The payload every standing fade scenario carries (T-fade, owner go 2026-10-13). It was 3000 B, but
#: since rung 13 (2026-10-12) a 3 kB transfer at +6 dB completes in ~12 s, before a fade starting at
#: 10 s has ramped down, so those scenarios no longer exercised a fade at all (every A/B over them read
#: 1.000x; `mirror_lock_2026-10-12.md`). 20 kB straddles the fade. The H6 fade (to 0 dB at 8 s) keeps
#: 3000 B: its transfer already runs minutes into the fade.
FADE_PAYLOAD_BYTES = 20_000


def deep_fade_scenarios() -> list[Scenario]:
    """Fades that settle BELOW rung 7's -11.0 dB floor, NOT in the default matrix.

    Every fade in the standing matrix settles at or above -6 dB, which rung 7 carries at FER
    0.000 -- so the matrix cannot see where S2's descent actually stops. These two settle at -13
    and -18 dB, where the only rungs that carry the channel are 17 and 18 (FER 0.000 and 0.005).

    Both are expected to deliver **nothing** as the ladder stands, and that is the point: the
    robust family spans two block sizes (19/20/21 at ``block_bits=972``, 16/17/18 at 96) and a
    sender with an unacknowledged burst cannot cross between them, because the re-cut needs an
    ack that a fade makes impossible. They are kept out of the default matrix for the same
    reason as :func:`c1_scenarios` -- a standing matrix asserts sessions complete -- and kept in
    the module so the bound is reproducible by name.
    `docs/bench_results/c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md`
    """
    return [
        Scenario.fade("fade+6-to--13@10s", 6.0, -13.0, t_start_s=10.0, duration_s=600.0,
                      ramp_s=2.0, payload_bytes=FADE_PAYLOAD_BYTES, max_virtual_s=2400.0),
        Scenario.fade("fade+6-to--18@10s", 6.0, -18.0, t_start_s=10.0, duration_s=600.0,
                      ramp_s=2.0, payload_bytes=FADE_PAYLOAD_BYTES, max_virtual_s=2400.0),
    ]


#: The fade durations F-b1 names (``prd_short_payload_frame.md`` step 3 (b)): a hold must win at
#: all three or it is fitted to the 600 s construction.
FADE_SWEEP_DURATIONS_S = (300.0, 600.0, 1200.0)

#: How far below every rung's floor a vanished peer sits. Rung 6's crawl surface is already FER
#: 1.000 at its -26 dB grid bottom and holds flat below it; every session rung prices FER > 1 - 1e-15
#: here, and the least-dead rung on the whole ladder (rung v4-15, -26 dB floor, in no session) 1 - 6e-12.
VANISHED_SNR_DB = -40.0


def fade_duration_scenarios() -> list[Scenario]:
    """The -18 dB deep fade at three durations (F-b1), NOT in the default matrix.

    Everything except the held duration is the existing ``fade+6-to--18@10s`` arm: +6 dB, down at
    10 s over a 2 s ramp, :data:`FADE_PAYLOAD_BYTES` of prose. The horizon keeps that arm's 1788 s after the lift
    (``max_virtual_s = duration + 1800``), so the 600 s member is that arm exactly, bar its name,
    and its seeds reproduce it draw for draw (the channel generator is seeded on the seed alone).
    No measured HF fade-duration distribution exists; 300/600/1200 bracket the construction so a
    fix that wins only at 600 s shows as a fit.
    """
    return [
        Scenario.fade(f"fade+6-to--18@10s-for{d:g}s", 6.0, -18.0, t_start_s=10.0,
                      duration_s=d, ramp_s=2.0, payload_bytes=FADE_PAYLOAD_BYTES,
                      max_virtual_s=d + 1800.0)
        for d in FADE_SWEEP_DURATIONS_S
    ]


def peer_vanishes_scenarios() -> list[Scenario]:
    """The peer becomes permanently unreachable mid-session (F-b2), NOT in the default matrix.

    The question these answer is not "does it deliver" -- nothing can -- but "does the session
    END, and when". A hold that replaces a window-counted give-up with a seconds-counted one must
    end within T_hold plus one window; a change of that shape is exactly what turns a loss into a
    hang, and ``check_invariants``' liveness (no termination and no progress for
    ``progress_window_s``) is the tripwire.

    * ``vanish@10s`` -- +6 dB, then at 10 s (2 s ramp) both directions fall to
      :data:`VANISHED_SNR_DB` and never return. The first burst is keyed before the drop and
      lands (880 of 946 wire bytes, seed 0), so the session is open and mid-transfer.
    * ``fade+6-to--13@10s-vanish@300s`` -- the -13 dB fade, where rung 7 still delivers during
      the fade on some arms, then gone at 300 s: the vanish arrives AFTER in-fade progress, so a
      progress-reset hold timer is exercised from a live state rather than from establishment.

    The horizon is 3600 s so an end at "T_hold + one window" for any T_hold up to ~40 min is
    visible, and ``progress_window_s`` stays the matrix's 900 s.
    """
    v = VANISHED_SNR_DB
    return [
        Scenario(name="vanish@10s", snr_knots=((0.0, 6.0), (10.0, 6.0), (12.0, v)),
                 payload_bytes=3000, max_virtual_s=3600.0),
        Scenario(name="fade+6-to--13@10s-vanish@300s",
                 snr_knots=((0.0, 6.0), (10.0, 6.0), (12.0, -13.0), (300.0, -13.0),
                            (302.0, v)),
                 payload_bytes=3000, max_virtual_s=3600.0),
    ]


def one_way_fade_scenarios() -> list[Scenario]:
    """The -13 dB fade on one path only, NOT in the default matrix: stack-sim's ``ackfade13`` and ``datafade13`` cells.

    ``ackfade`` fades the responder's path (its acknowledgements) and keeps the data path at +6 dB; ``datafade`` the
    reverse. A one-way fade is the mirror's case: the end that still hears is not silent, so its own fade arming never
    fires. On stack-sim 2026-11-12 the shipped responder decoded the initiator's rung-7 fallback once and then went deaf
    to it for 450 s on a +6 dB path (`docs/bench_results/deep_fade_design_d_2026-11-12.md`)."""
    lo, hi = -13.0, 6.0
    fade = ((0.0, hi), (10.0, hi), (12.0, lo), (610.0, lo), (612.0, hi))
    return [
        Scenario(name="ackfade+6-to--13@10s", snr_knots=((0.0, hi),), snr_knots_ba=fade,
                 payload_bytes=FADE_PAYLOAD_BYTES, max_virtual_s=2400.0),
        Scenario(name="datafade+6-to--13@10s", snr_knots=fade, snr_knots_ba=((0.0, hi),),
                 payload_bytes=FADE_PAYLOAD_BYTES, max_virtual_s=2400.0),
    ]


def fade_lift_s(scenario: Scenario) -> float | None:
    """When the channel is back at its starting SNR after a dip, or ``None`` if it never is.

    For :meth:`Scenario.fade` this is the end of the up-ramp (612 s for the standing -18 dB arm).
    A static or monotone trajectory has no dip and returns ``None``, as does one that ends below
    where it began (a vanished peer). "During the fade" means a delivery before this instant.
    """
    first, last = scenario.snr_knots[0][1], scenario.snr_knots[-1][1]
    if last < first or min(v for _t, v in scenario.snr_knots) >= first:
        return None
    return float(scenario.snr_knots[-1][0])


def default_scenarios() -> list[Scenario]:
    """The standing M-scenario matrix. Every operating point is in the name (CLAUDE.md).

    Below the coherent control floor the station only opens with ``--robust-establish``, which every
    scenario advertises by default as the station does; without it a -8 dB session never connects.
    """
    return [
        Scenario.static("static+12", 12.0, payload_bytes=3000),
        Scenario.static("static+4", 4.0, payload_bytes=3000),
        Scenario.static("static+12-loss0.2", 12.0, p_loss=0.2, payload_bytes=3000),
        Scenario.drift("drift+10-at--6dB/h", 10.0, -6.0, payload_bytes=3000),
        Scenario.fade("fade+6-to--6@10s", 6.0, -6.0, t_start_s=10.0, duration_s=600.0,
                      ramp_s=2.0, payload_bytes=FADE_PAYLOAD_BYTES, max_virtual_s=2400.0),
        Scenario.static("static-15-robust", -15.0, robust_control=True, payload_bytes=60,
                        max_virtual_s=7200.0, progress_window_s=1800.0),
        h6_fade_scenario(),
        h6_scenario(),
    ]


# --------------------------------------------------------------------------------------------- #
# The frame-error model
# --------------------------------------------------------------------------------------------- #
class FerModel:
    """Per-rung FER(SNR@4k), replayed from the measured surfaces; see the module docstring.

    ``source(rung)`` names what priced a rung: ``"surface"`` (in-grid everywhere it is asked),
    ``"surface+cliff"`` (coherent surface, cliff below its +4 dB grid) or ``"cliff"`` (no surface).
    """

    def __init__(self, channel: str = "moderate", width_db: float = 0.5,
                 source: str = "shipped", control_curves: dict | None = None):
        if source not in FER_SOURCES:
            raise ValueError(f"fer_source must be one of {FER_SOURCES}, got {source!r}")
        self.channel = channel
        self.width_db = float(width_db)
        self.fer_source = source
        # H-ctl: measured curves for robust CONTROL geometries, ``{(rung, block): (grid, fer)}``
        # on this channel (`arq.fer_surface_control`). A token whose (rung, k) is here is priced on
        # its own curve; every other frame on its rung's data curve, as before. None = today.
        self._control = dict(control_curves or {})
        self._regen = None
        if source != "shipped":
            # Generated by scripts/run_surface_through_chain.py; absent until it has been run.
            try:
                from . import fer_surface_chain as regen
            except ImportError as e:
                raise ImportError(
                    f"fer_source={source!r} needs arq/fer_surface_chain.py, which is GENERATED: "
                    f"run scripts/run_surface_through_chain.py, then --emit arq/fer_surface_chain.py"
                ) from e
            self._regen = regen

    def _regen_curve(self, rung: int):
        """A regenerated row for ``rung`` under ``fer_source``, or ``(None, None)``."""
        if self._regen is None:
            return None, None
        name = DEFAULT_LADDER[rung].name
        if self.fer_source == "chain":
            table = self._regen.FER_SURFACE_CHAIN
        elif self.fer_source == "baseband":
            table = self._regen.FER_SURFACE_BASEBAND
        else:                                   # "shipped+anchor": rung 3's own row only
            table = ({name: self._regen.FER_SURFACE_BASEBAND[name]}
                     if DEFAULT_LADDER[rung].fer_key is None
                     and name in self._regen.FER_SURFACE_BASEBAND else {})
        c = table.get(name, {}).get(self.channel)
        if c and all(v is not None for v in c):
            return c, self._regen.SNR_GRID_DB
        return None, None

    def _curve(self, rung: int):
        p = DEFAULT_LADDER[rung]
        if p.mode == "turbo":
            c, g = self._regen_curve(rung)
            if c is not None:
                return c, g
        if p.fer_key is None:
            return None, None
        if _is_crawl_curve(p):
            if self.channel not in CRAWL_CHANNELS:
                return None, None
            c = CRAWL_SURFACE[p.fer_key].get(self.channel)
            return (c, CRAWL_GRID) if c and all(v is not None for v in c) else (None, None)
        if self.channel not in COHERENT_CHANNELS:
            return None, None
        c = COHERENT_SURFACE.get(p.fer_key, {}).get(self.channel)
        return (c, COHERENT_GRID) if c and all(v is not None for v in c) else (None, None)

    def cliff(self, rung: int, snr_db: float) -> float:
        """FER 0.10 at the declared floor, one e-fold of odds per ``width_db``."""
        floor = float(DEFAULT_LADDER[rung].snr_floor_db)
        x = (float(snr_db) - floor) / self.width_db
        x = max(-60.0, min(60.0, x))
        return 1.0 / (1.0 + 9.0 * math.exp(x))

    def source(self, rung: int) -> str:
        curve, grid = self._curve(rung)
        if curve is None:
            return "cliff"
        # The crawl grid reaches FER 1.0 at its bottom end, so its clamp is a measurement.
        if grid is CRAWL_GRID:
            return "surface"
        if self._regen is not None and grid is self._regen.SNR_GRID_DB:
            return ("chain" if self.fer_source == "chain" else "baseband") + "+cliff"
        return "surface+cliff"

    def fer(self, rung: int, snr_db: float, k: int | None = None) -> float:
        ctl = self._control.get((int(rung), int(k))) if k is not None else None
        if ctl is not None:
            grid, curve = ctl
            return min(1.0, max(0.0, float(np.interp(float(snr_db), grid, curve))))
        curve, grid = self._curve(rung)
        if curve is None:
            return self.cliff(rung, snr_db)
        v = float(np.interp(float(snr_db), grid, curve))
        if grid is not CRAWL_GRID and snr_db < grid[0]:
            v = max(v, self.cliff(rung, snr_db))
        return min(1.0, max(0.0, v))


def symbol_period_s(real: RungLink) -> tuple[float, str]:
    """``(payload symbol period in s, family)`` read off a live :class:`~arq.phy.RungLink`.

    Emitter truth, the same rule :class:`StatRung` follows for airtime: the coherent family's
    :attr:`modem.passband.PassbandModem.symbol_rate`, the split-baud family's ``payload_baud`` (the PAYLOAD symbol, not the 24 Bd acquisition
    preamble — it is the payload the erasure is about). Never a table of rung numbers.
    """
    if getattr(real, "is_robust", False):
        return 1.0 / float(real.ota.cfg.payload_baud), "robust"
    return 1.0 / float(real.ota.pm.symbol_rate), "coherent"


class IsiModel:
    """Rung-dependent frame erasure from a delay spread. **A MODEL, NOT A MEASUREMENT.**

    Say it plainly, because this repo has been burned by modelled numbers that read as measured:
    nothing here was measured on any channel. The coherent surface was measured on Watterson at
    1 ms spread, the crawl surface on Doppler, and neither carries a spread axis (C4). This class
    is the instrument the C1 PRD's S0a asks for — a stand-in for an ISI-limited path so that a
    controller change can be priced — and every number it yields is labelled ``"kind": "model"``
    in the run record.

    The physical reasoning, which is all that justifies the shape:

    * A two-path channel delays an echo of the signal by the spread ``tau``. Energy of symbol
      ``i`` then lands in symbol ``i + tau / T`` — inter-symbol interference.
    * A receiver tolerates the echo inside a window: for the non-coherent families (floor FSK,
      split-baud M-ary FSK) an echo shorter than the symbol period ``T`` lands mostly on the same
      tone and adds; an echo longer than ``T`` lands on a *different* symbol's tone at the echo's
      full power. For the coherent family the equalizer fits ``n_taps`` symbol-spaced taps, so
      its window is ``n_taps * T`` (6 taps at 2000 Bd = 3 ms); an echo beyond that span is
      unrepresentable and stays as interference (the mechanism the tap-lead work measured for
      even a one-symbol miss, ``timing_under_fading_2026-09-22.md``).
    * So vulnerability rises with symbol rate and falls with symbol period. The model takes the
      fraction of the echo the window cannot hold, ``spill = min(1, tau / window)``, and erases
      each frame with probability ``p_isi_loss * spill``.

    Two consequences, both deliberate. The whole coherent family at 2000 Bd / 6 taps is erased
    alike (their windows are equal), so ``p_isi_loss`` is "the coherent loss" at any spread
    ≥ 3 ms — which is how the C1 measurement's ``p_loss`` transfers. And a spread inside what the
    surface already measured (≤ 1 ms) double-counts the surface; the term is for spreads beyond
    it, and a scenario that sets one below 1 ms is mis-using it.

    Draws happen only when :attr:`active` (``spread_ms > 0`` and ``p_isi_loss > 0``), so at the
    defaults the channel's random stream is byte-identical to the pre-existing one.
    """

    KIND = "model"

    def __init__(self, spread_ms: float = 0.0, p_isi_loss: float = 0.0,
                 table: dict[int, float] | None = None):
        # ``table`` (rung -> per-frame erasure) replaces the spill MODEL with MEASURED loss:
        # each coherent rung's FER floor at high SNR on a two-path channel through the station
        # chain (`docs/bench_results/coherent_dispersion_sweep_2026-10-09.md`,
        # `run_coherent_dispersion_sweep.py`). Rungs absent from it erase nothing.
        self.table = {int(k): float(v) for k, v in (table or {}).items()}
        if self.table:
            self.KIND = "measured"
        if not 0.0 <= float(p_isi_loss) <= 1.0:
            raise ValueError(f"p_isi_loss must be a probability, got {p_isi_loss}")
        if float(spread_ms) < 0.0:
            raise ValueError(f"isi_spread_ms must be >= 0, got {spread_ms}")
        self.spread_ms = float(spread_ms)
        self.p_isi_loss = float(p_isi_loss)

    @property
    def active(self) -> bool:
        return bool(self.table) or (self.spread_ms > 0.0 and self.p_isi_loss > 0.0)

    def geometry(self, rung: int) -> dict:
        """The live rung's symbol period and tolerance window, in ms, with the family name."""
        real = _real_link(rung)
        period_s, family = symbol_period_s(real)
        if family == "coherent":
            window_s = period_s * int(real.ota.turbo.cfg.n_taps)
        else:
            window_s = period_s
        return {"family": family, "symbol_period_ms": round(1e3 * period_s, 4),
                "isi_window_ms": round(1e3 * window_s, 4)}

    def spill(self, rung: int) -> float:
        """Fraction of the echo outside the rung's tolerance window, ``min(1, tau / window)``."""
        if not self.active:
            return 0.0
        g = self.geometry(rung)
        return min(1.0, self.spread_ms / g["isi_window_ms"])

    def p_erase(self, rung: int) -> float:
        """Per-frame erasure probability this model applies to ``rung`` (0.0 when inactive)."""
        if self.table:
            return self.table.get(int(rung), 0.0)
        return self.p_isi_loss * self.spill(rung) if self.active else 0.0

    def describe(self, rungs: Iterable[int], p_loss: float = 0.0) -> dict:
        """The record every run carries: the parameters and the per-rung effective erasure.

        ``p_erase_total`` is the whole non-FER erasure a frame at that rung faces, the
        rung-independent ``p_loss`` and this term combined — the number a result must state.
        """
        per = {}
        for r in sorted(set(int(x) for x in rungs)):
            g = self.geometry(r)
            pi = self.p_erase(r)
            per[str(r)] = {**g, "isi_spill": round(self.spill(r), 6), "p_isi": round(pi, 6),
                           "p_erase_total": round(1.0 - (1.0 - float(p_loss)) * (1.0 - pi), 6)}
        return {"kind": self.KIND, "active": self.active, "isi_spread_ms": self.spread_ms,
                "p_isi_loss": self.p_isi_loss, "p_loss": float(p_loss), "per_rung": per}


# --------------------------------------------------------------------------------------------- #
# The PHY stub
# --------------------------------------------------------------------------------------------- #
@dataclass
class BurstToken:
    """What a key-down puts on the air instead of audio.

    ``size`` is the sample count the real link would have keyed (emitter truth: the real
    ``RungLink.keydown_airtime_s``), so the scheduler charges the true airtime from
    ``size / fs`` exactly as it does for audio. ``ok`` / ``meas_db`` are drawn by the channel when
    the burst is placed on the air, so every decode pass a receiver runs over it sees one outcome.
    """

    rung: int
    k: int
    fs: float
    size: int
    bits: list
    is_robust: bool
    ok: list = field(default_factory=list)
    meas_db: list = field(default_factory=list)
    snr_db: float = float("nan")
    #: Set on a detected-ACK key-down (:class:`StatDackPhy`): the code, and no frame (``k = -1``
    #: so no :class:`StatRung` ever decodes it; one ``bits`` entry so the channel draws one fate).
    dack_code: int | None = None
    #: The detected ACK's length (chips), for the keyed-drive draw (`arq.dack_curve`); 0 on every other token.
    dack_chips: int = 0


@dataclass
class _Heard:
    token: BurstToken
    t_start: float
    clean: bool
    n_in_window: int


@dataclass
class CaptureToken:
    """A captured window: the peer emissions that started inside it."""

    heard: list
    duration_s: float = 0.0


_REAL: dict[tuple[int, int | None], RungLink] = {}


def _real_link(rung: int, message_len: int | None = None) -> RungLink:
    """The real :class:`RungLink`, built once per process and read only for its geometry.

    A control-sized link takes its preamble from :func:`arq.link.robust_ctl_preamble`, the same
    rule :meth:`arq.link.AdaptiveLink._robust_ctl_link` builds with, so a short control frame is
    charged the 4.16 s the radio keys rather than a full-preamble 9.59 s."""
    key = (int(rung), None if message_len is None else int(message_len))
    got = _REAL.get(key)
    if got is None:
        got = _REAL[key] = (RungLink(rung) if message_len is None
                            else RungLink(rung, message_len=message_len,
                                          preamble_len=robust_ctl_preamble(rung, message_len)))
    return got


def _control_curves(channel: str) -> dict:
    """``{(rung, block): (grid, fer)}`` for ``channel`` from the generated control surface."""
    from . import fer_surface_control as fsc
    return {key: (fsc.SNR_GRID_DB[key], row[channel])
            for key, row in fsc.CONTROL_FER_SURFACE.items() if channel in row}


class StatRung:
    """A :class:`RungLink` whose air interface is a replay; every other attribute is the real one."""

    def __init__(self, real: RungLink, owner: Any = None):
        self._real = real
        self._owner = owner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def transmit_burst(self, messages) -> BurstToken:
        msgs = [np.asarray(m, dtype=np.uint8) for m in messages]
        for m in msgs:
            if m.size != self._real.k:
                raise ValueError(f"frame is {m.size} bits, rung {self._real.name} "
                                 f"carries k={self._real.k}")
        if self._real.is_robust and not 1 <= len(msgs) <= self._real.max_burst_frames:
            raise ValueError(f"rung {self._real.name} is robust: at most {self._real.max_burst_frames} frame(s) per "
                             f"key-down (a train only under the turn layer), got {len(msgs)}")
        n = len(msgs)
        dur = float(self._real.keydown_airtime_s(n))
        if getattr(self._owner, "ack_model", "frame") == "detected" and _all_detectable_acks(msgs):
            # Only the airtime moves; routing, the rung stamp and the fate draw are the real ones.
            dur = detected_ack_s(DEFAULT_LADDER[int(self._real.rate_idx)].snr_floor_db)
            self._owner.detected_ack_txs += 1
        return BurstToken(rung=int(self._real.rate_idx), k=int(self._real.k),
                          fs=float(self._real.fs), size=int(round(dur * self._real.fs)),
                          bits=msgs, is_robust=bool(self._real.is_robust))

    def receive_burst(self, audio, n_frames: int = 1, gate_k: float | None = None,
                      fs: float | None = None, known=None, burst_len_of=None):
        # ``burst_len_of`` (the decode-speed stop) is accepted and ignored: a replay has no decode
        # cost to save, and no frame of ours exists past the announced burst length anyway.
        if known is not None:
            # A-priori known bits (`AdaptiveLink(known_bits=)`) change a real Viterbi's
            # survivor; this rung is a per-frame erasure MODEL with no trellis, so it cannot
            # price the claim and must not pretend to. Loud, not silently unpriced.
            raise ValueError("StatRung cannot model a-priori known bits; run protosim with "
                             "known_bits='off' (the gain is a PHY measurement: "
                             "scripts/run_known_bits_rung16.py)")
        n = max(1, int(n_frames))
        nan = float("nan")
        results = [RungRx(bits=None) for _ in range(n)]
        info = SimpleNamespace(metric=nan, metric_median=nan, gated=False, cfar_ratio=0.0,
                               frame_start=-1, timing=-1, cfo_hz=None, channel_snaps=None)
        heard = getattr(audio, "heard", None) or []
        mine = next((h for h in heard if h.token.rung == self._real.rate_idx
                     and h.token.k == self._real.k), None)
        if mine is None:
            return results, info
        tok = mine.token
        info.frame_start = int(round(max(0.0, mine.t_start) * self._real.fs))
        info.timing = info.frame_start
        info.cfo_hz = 0.0
        for i in range(min(n, len(tok.bits))):
            if i >= mine.n_in_window:
                break
            meas = tok.meas_db[i]
            decoded = mine.clean and tok.ok[i]
            results[i] = RungRx(
                bits=(np.asarray(tok.bits[i], dtype=int) if decoded else None),
                converged=decoded, channel_llr=None, snr4k_db=meas,
                snr4k_inburst_db=(meas if (decoded and tok.is_robust) else nan))
        return results, info


class StatDackPhy:
    """:class:`arq.link.DackPhy`'s token stand-in: same interface, same search window.

    The code rides a :class:`BurstToken` charged at the design length's airtime plus the keying
    bracket, keyed at the ROUTE rung so its fate is drawn from that rung's FER -- conservative,
    exactly as the ``"detected"`` pricing arm draws it. The listener finds it only if it STARTED
    inside the first ``search_s`` of the window and arrived clean, the real detector's rule.
    """

    def __init__(self, search_s: float = 3.0, false_ack_rate: float = 0.0,
                 rng: np.random.Generator | None = None, sess=None):
        self.search_s = float(search_s)
        self.false_ack_rate = float(false_ack_rate)
        self._rng = rng
        self._sess = sess
        self.false_acks = 0

    #: The reply-shape interface (`AdaptiveLink.reply_shapes_s`, the reply probes' schedule): a shape is LEAD_S +
    #: ``ack(chips).airtime_s`` + TAIL_S, here exactly the token's priced duration below. Missing until the v8 flip made
    #: reply probes the rule, when every armed protosim window raised on it.
    LEAD_S, TAIL_S = 0.0, DETECTED_ACK_BRACKET_S

    @staticmethod
    def ack(chips: int):
        from types import SimpleNamespace
        return SimpleNamespace(airtime_s=int(chips) / DETECTED_ACK_CHIP_RATE)

    def transmit(self, link, code: int, chips: int, route_rung: int):
        real = _real_link(int(route_rung))
        dur = int(chips) / DETECTED_ACK_CHIP_RATE + DETECTED_ACK_BRACKET_S
        tok = BurstToken(rung=int(route_rung), k=-1, fs=float(real.fs),
                         size=int(round(dur * real.fs)), bits=[np.zeros(0, dtype=np.uint8)],
                         is_robust=False, dack_code=int(code), dack_chips=int(chips))
        return tok, int(route_rung)

    def detect(self, link, audio, fs) -> int | None:
        for h in getattr(audio, "heard", None) or []:
            tok = h.token
            if tok.dack_code is None or h.t_start > self.search_s + 1e-9:
                continue
            if h.clean and h.n_in_window >= 1 and tok.ok and tok.ok[0]:
                return int(tok.dack_code)
        if self.false_ack_rate > 0.0 and self._rng.random() < self.false_ack_rate:
            s = self._sess
            if s is not None and s._inflight_end is not None:
                # The worst case: the tag the sender expects, so the guard's parity cannot help.
                self.false_acks += 1
                return s.dack_code(s._dack_tag(s._inflight_end), s.DACK_HOLD)
        return None


class StatAdaptiveLink(AdaptiveLink):
    """The production :class:`AdaptiveLink`, with only its :class:`RungLink` factory swapped.

    Every decision — rung selection, the receive pass plan, control routing, the ``built_k``
    retarget, the burst-capacity refusal, the OLLA feed — is the inherited code. ``receive`` drops
    the ``fs`` declaration only because a token needs no resampling between the two families.
    """

    def link(self, rate_idx: int):
        got = self._links.get(rate_idx)
        if got is None:
            got = self._links[rate_idx] = StatRung(_real_link(rate_idx), owner=self)
        return got

    def _robust_ctl_link(self, rung: int, message_len: int):
        key = (int(rung), int(message_len))
        got = self._robust_ctl_links.get(key)
        if got is None:
            got = self._robust_ctl_links[key] = StatRung(_real_link(rung, message_len), owner=self)
        return got

    def receive(self, audio, n_frames: int, idle: bool = False, expect_control: bool = False,
                fs: float | None = None, slots_at=None, robust_only: bool = False):
        return super().receive(audio, n_frames, idle=idle, expect_control=expect_control,
                               fs=None, slots_at=slots_at, robust_only=robust_only)

    #: Set per run from :attr:`Scenario.ack_model`; read by this link's :class:`StatRung`s, which
    #: price the key-down (the link's own ``transmit`` stays inherited -- see
    #: ``test_the_link_decisions_are_inherited_not_reimplemented``).
    ack_model = "frame"
    detected_ack_txs = 0


# --------------------------------------------------------------------------------------------- #
# The medium
# --------------------------------------------------------------------------------------------- #
class ReplayChannel:
    """Duck-types :class:`arq.wallclock_sim.RadioChannel` for tokens instead of audio.

    ``emit`` draws each frame's fate once, at the SNR the trajectory has at the key-down's start,
    from one seeded generator — so a run is a pure function of ``(scenario, seed)`` and the code
    under test. ``capture`` returns every peer emission that STARTED inside the window (a burst
    whose preamble predates the window was not acquired), with the frames that ended inside it,
    and marks an emission unclean if any emission from another station overlapped it in time.
    """

    def __init__(self, scenario: Scenario, seed: int, fs: float, fer: FerModel,
                 a_name: str = "initiator", isi: IsiModel | None = None):
        self.scenario = scenario
        self.fs = float(fs)
        self.seed = int(seed)
        self.snr4k_db = scenario.snr_at(0.0)
        self.cfo_hz = 0.0
        self.fade_profile = None
        self.emissions: list[_wcs.Emission] = []
        self.drive_steps: list = []
        self.causal = False
        self.band_ref_fn = lambda: 1.0
        self._read_through: dict[str, float] = {}
        self._fer = fer
        # The rung-dependent term is built from the scenario unless handed in, so a channel
        # constructed the old way (no ``isi``) still honours a scenario that sets it.
        self._isi = isi if isi is not None else IsiModel(scenario.isi_spread_ms,
                                                         scenario.p_isi_loss,
                                                         dict(scenario.isi_rung_loss) or None)
        self._a_name = a_name
        self._rng = np.random.default_rng([0x7E6, int(seed)])
        self.frames_drawn = 0
        self.frames_failed = 0
        #: `Scenario.fade_after_first_data_s`: the trajectory's time shift, fixed at the initiator's first DATA key-down.
        self.fade_shift_s: float | None = None
        self._fade_anchor_s = scenario.fade_anchor_s() if scenario.fade_after_first_data_s is not None else 0.0
        self.frames_isi_erased = 0      # frames the rung-dependent term alone erased
        self.draws: list[tuple[int, float, bool]] = []    # (rung, snr, ok) per frame

    def _snr(self, t_s: float, a_to_b: bool) -> float:
        """The trajectory's SNR at ``t_s``, shifted when the scenario times its fade from the first DATA key-down."""
        sc = self.scenario
        if sc.fade_after_first_data_s is not None:
            t_s = min(float(t_s), self._fade_anchor_s) if self.fade_shift_s is None else float(t_s) - self.fade_shift_s
        return sc.snr_at(t_s, a_to_b=a_to_b)

    def _drive_offset_db(self, tok: "BurstToken") -> float:
        """How far above the trajectory this key-down arrives: 0 normalised; keyed, its family's keyed power over
        ``snr_ref``'s (a detected ACK keys like the anchor whatever rung it routes for)."""
        sc = self.scenario
        if getattr(sc, "drive", "normalised") != "keyed":
            return 0.0
        from .phy import KEYED_POWER_ANCHOR, KEYED_POWER_REFERENCES, KEYED_POWER_ROBUST
        p = KEYED_POWER_ROBUST if (tok.is_robust and tok.dack_code is None) else KEYED_POWER_ANCHOR
        return 10.0 * math.log10(p / KEYED_POWER_REFERENCES[sc.snr_ref])

    def _p_fail(self, tok: "BurstToken", snr: float) -> float:
        """A frame's failure probability at its arrival SNR: the FER surface, except a detected ACK under keyed drive,
        which misses with the station gate's measured probability (`arq.dack_curve`)."""
        if tok.dack_code is not None and getattr(self.scenario, "drive", "normalised") == "keyed":
            from .dack_curve import curve_channel, p_detect
            return 1.0 - p_detect(tok.dack_chips, snr, curve_channel(self.scenario.surface_channel))
        return self._fer.fer(tok.rung, snr, tok.k)

    @staticmethod
    def _carries_data(tok: "BurstToken") -> bool:
        """Does this key-down carry a DATA frame? Every layout puts the type in bits 4-6."""
        if tok.k <= 0:
            return False
        return any(int(b[4]) * 4 + int(b[5]) * 2 + int(b[6]) == int(FrameType.DATA) for b in tok.bits if len(b) > 6)

    # -- the RadioChannel surface the scheduler uses -------------------------------------- #
    def emit(self, station: str, t_start: float, audio, fs_tx: float | None = None):
        self.check_causal_emit(station, float(t_start))
        tok: BurstToken = audio
        if (self.scenario.fade_after_first_data_s is not None and self.fade_shift_s is None
                and station == self._a_name and self._carries_data(tok)):
            self.fade_shift_s = (float(t_start) + float(self.scenario.fade_after_first_data_s)
                                 - self._fade_anchor_s)
        offset = self._drive_offset_db(tok)
        snr = self._snr(t_start, station == self._a_name) + offset
        tok.snr_db = snr
        p_fer = self._p_fail(tok, snr)
        # The rung-dependent term draws ONLY when active, and only after the two standing draws
        # survive: with it off the generator is consumed exactly as before, so every existing
        # (scenario, seed) reproduces byte-for-byte (`and` short-circuits, so even the draw
        # count depends on the outcomes -- the order here is load-bearing).
        p_isi = self._isi.p_erase(tok.rung) if self._isi.active else 0.0
        n_frames = len(tok.bits)
        per_frame = self.scenario.snr_timing == "frame" and n_frames > 0
        dur = tok.size / float(fs_tx if fs_tx is not None else tok.fs) if per_frame else 0.0
        for i, _ in enumerate(tok.bits):
            if per_frame:
                snr = self._snr(float(t_start) + dur * (i + 0.5) / n_frames, station == self._a_name) + offset
                p_fer = self._p_fail(tok, snr)
            ok = (self._rng.random() >= p_fer) and (self._rng.random() >= self.scenario.p_loss)
            if ok and self._isi.active and self._rng.random() < p_isi:
                ok = False
                self.frames_isi_erased += 1
            tok.ok.append(bool(ok))
            # The report: the estimator's median at this true SNR (identity under "gaussian",
            # the measured split-baud ceiling under "isi_ceiling") plus ONE normal draw -- the
            # same draw either way, so the two models differ only in what is reported.
            tok.meas_db.append(float(estimator_report(tok.rung, snr, self.scenario.snr_est_model)
                                     + self.scenario.snr_est_std_db
                                     * self._rng.standard_normal()))
            self.frames_drawn += 1
            self.frames_failed += (not ok)
            self.draws.append((tok.rung, snr, bool(ok)))
        em = _wcs.Emission(station=station, t_start=float(t_start), audio=tok, fs=self.fs,
                           fs_tx=float(fs_tx if fs_tx is not None else tok.fs), n_tx=tok.size)
        self.emissions.append(em)
        return em

    def note_read(self, listener: str, t_end: float) -> None:
        prev = self._read_through.get(listener)
        if prev is None or t_end > prev:
            self._read_through[listener] = float(t_end)

    def check_causal_emit(self, station: str, t_start: float) -> None:
        if not self.causal:
            return
        for listener, t_read in self._read_through.items():
            if listener != station and t_start < t_read - 1e-9:
                raise _wcs.CausalityViolation(
                    f"causality violation: {station!r} keyed at t={t_start:.4f} s into audio "
                    f"{listener!r} already read through t={t_read:.4f} s")

    def step_drive(self, emitter: str, t_from: float, delta_db: float) -> None:
        self.drive_steps.append((str(emitter), float(t_from), float(delta_db)))

    def drive_db(self, em) -> float:
        return sum(d for who, t0, d in self.drive_steps
                   if who == em.station and em.t_start >= t0 - 1e-9)

    def overlapping(self, t0: float, t1: float, *, exclude: str | None = None) -> list:
        return [e for e in self.emissions
                if e.t_end > t0 and e.t_start < t1 and e.station != exclude]

    def _clean(self, em) -> bool:
        return not any(o is not em and o.station != em.station
                       and o.t_end > em.t_start and o.t_start < em.t_end
                       for o in self.emissions)

    def capture(self, listener: str, t0: float, duration: float):
        t1 = t0 + duration
        self.note_read(listener, t1)
        heard: list[_Heard] = []
        names: set[str] = set()
        # Set only for the duration of one capture by the tracker receive-window model
        # (`WallClockSim(rx_window_model="tracker")`); both None otherwise, so the ideal model's
        # capture is unchanged.
        excl = getattr(self, "capture_exclude", None) or ()
        tol_fn = getattr(self, "capture_tail_tol", None)
        for e in self.overlapping(t0, t1, exclude=listener):
            names.add(e.station)
            if e.t_start < t0 - 1e-9:
                continue                        # the preamble predates the window: not acquired
            if id(e) in excl:
                continue                        # the onset skipped its preamble (tracker model)
            tok: BurstToken = e.audio
            n = len(tok.bits)
            dur = e.t_end - e.t_start
            tol = float(tol_fn(tok)) if tol_fn is not None else 0.0
            n_in = sum(1 for i in range(n) if e.t_start + dur * (i + 1) / n <= t1 + tol + 1e-6)
            heard.append(_Heard(token=tok, t_start=e.t_start - t0, clean=self._clean(e),
                                n_in_window=n_in))
        return CaptureToken(heard=heard, duration_s=float(duration)), sorted(names)

    def capture_clean(self, listener: str, t0: float, duration: float):
        return self.capture(listener, t0, duration)


# --------------------------------------------------------------------------------------------- #
# One run
# --------------------------------------------------------------------------------------------- #
def _payload(n: int) -> bytes:
    from .par_bench import prose_payload
    return prose_payload(int(n))


def run_one(scenario: Scenario, seed: int, *, cpu_factor: float = 1.0,
            fade_hold_s: float = _wcs.DEFAULT_FADE_HOLD_S, rx_window_model: str = "ideal",
            rx_window_scope: str = "crawl", payload: bytes | None = None) -> dict:
    """Run one session under ``scenario`` with ``seed``; return its metrics and invariants.

    ``fade_hold_s`` is the time-bounded hold prototype (`TurnConfig.fade_hold_s`,
    `docs/reference/prd_time_bounded_hold.md`), default the shipped T = 900 s (owner gate
    2026-09-27); 0.0 = off, the pre-gate session.

    ``rx_window_model`` selects how a listen window resolves (``arq.rx_window_model``):
    ``"ideal"`` (default, every published protosim number) or ``"tracker"``, the deployable
    streaming receiver's measured behaviour on the windows ``rx_window_scope`` selects
    (``docs/bench_results/crawl_receive_fidelity_2026-09-28.md``). The frame-outcome draws are the
    channel's own and do not depend on the model, so the two are paired seed for seed up to the
    point the timelines diverge.
    """
    # ``payload``: a caller's own message (the TNC's simulated engine, `fractor_tnc.py`) instead of
    # the scenario's generated prose. The record then also carries the bytes delivered, under
    # ``_delivered`` (bytes, so callers that JSON-dump records must not pass a payload).
    given = payload is not None
    payload = bytes(payload) if given else _payload(scenario.payload_bytes)
    # The statistical link is passed to the one wiring (`arq.stack.build_stack`), never swapped in by name.
    a, b = _wcs.build_stations(
        payload, doppler=scenario.doppler, max_burst=scenario.max_burst,
        rungs=(list(scenario.rungs) if scenario.rungs else None),
        robust_control=scenario.robust_control, session_id=(seed & 0x7F) or 1,
        pricing=scenario.pricing,
        fade_hold_s=fade_hold_s,
        detected_ack=(scenario.ack_model == "protocol"),
        callsign="JA1CALL", responder_callsign="JA2CALL", target=scenario.target,
        turn_overrides=dict(scenario.turn_overrides) or None, link_cls=StatAdaptiveLink)
    _apply_calibration(scenario, a, b)
    for st in (a, b):
        st.link._ctl.selector_surface = scenario.selector_surface
        st.link._ctl.doppler_gate = scenario.doppler_gate
        st.link.ack_model = scenario.ack_model
        if scenario.ack_model == "protocol":
            st.link.dack_phy = StatDackPhy(
                false_ack_rate=scenario.false_ack_rate, sess=st.sess,
                rng=np.random.default_rng([0xFA15E, int(seed), 0 if st is a else 1]))
    fer = FerModel(scenario.surface_channel, scenario.fer_width_db, scenario.fer_source,
                   control_curves=(_control_curves(scenario.surface_channel)
                                   if scenario.control_fer else None))
    ch = ReplayChannel(scenario, seed, a.fs, fer, a_name=a.name)
    sim = _wcs.WallClockSim(a, b, ch, cpu=_wcs.CpuModel(cpu_factor=cpu_factor),
                            max_keydowns=10 ** 6, max_virtual_s=scenario.max_virtual_s,
                            robust=True, responder_start_s=scenario.responder_start_s,
                            rx_window_model=rx_window_model, rx_window_scope=rx_window_scope,
                            rx_window_seed=seed)

    progress: list[tuple[float, int, int]] = []      # (t, rx wire bytes, tx frames acked)
    t_complete: list[float] = []
    # Per-window log for the silence metric (C1 PRD S0b): one row per decoded window per
    # station, ``(t, station, in_session BEFORE the window, own-session frames decoded,
    # sess.retries AFTER, state name AFTER)``. ``in_session`` is read before the window exactly
    # as `absorb_window` reads it for the OLLA feed, so "silent in-session window" here is the
    # same event that steps the receiver's report (`observe_silence`).
    windows: list[tuple[float, str, bool, int, int, str]] = []

    def hook(st):
        inner = st.receive_and_advance

        def wrapped(capture, listen_s):
            in_session = bool(st.sess.in_session)
            out = inner(capture, listen_s)
            windows.append((float(getattr(sim, "_now", 0.0)), st.name, in_session,
                            len(st.sess.ingested_frames), int(st.sess.retries),
                            st.sess.state.name))
            t = float(getattr(sim, "_now", 0.0))
            rx = len(b"".join(b.sess._rx_buf))
            acked = int(a.sess.frames_delivered)
            if not progress or progress[-1][1:] != (rx, acked):
                progress.append((t, rx, acked))
            if b.sess.delivery_complete and not t_complete:
                t_complete.append(t)
            return out
        st.receive_and_advance = wrapped

    hook(a)
    hook(b)

    exc = None
    try:
        sim.run()
    except Exception as e:                                   # the invariant, not a crash
        tb = traceback.extract_tb(e.__traceback__)
        where = f"{tb[-1].filename.rsplit('/', 1)[-1]}:{tb[-1].lineno}" if tb else "?"
        exc = {"type": type(e).__name__, "message": str(e), "where": where}

    rec = _metrics(scenario, seed, a, b, sim, ch, fer, payload, progress, t_complete, exc,
                   windows)
    rec["rx_window_model"] = rx_window_model
    if sim._tracker is not None:
        rec["rx_window"] = {"scope": rx_window_scope, **sim._tracker.counts}
    rec["invariants"] = check_invariants(rec, scenario)
    if given:
        rec["_delivered"] = bytes(b.sess.received_data())
    return rec


# --------------------------------------------------------------------------------------------- #
# Stream sessions (O5-2): the TNC's host model, for the liveness fuzzer
# --------------------------------------------------------------------------------------------- #
class _PatHost:
    """One end's host behind the TNC, as Pat drives VARA (Pat-Vara v1.2.0, wl2k-go v1.0.1).

    Pat writes in 127-byte pieces (a 125-byte B2F block, STX, length) and blocks while the TNC's
    ``BUFFER`` is at or above 7x the write (`conn.Write`'s magic number). ``BUFFER`` is the TNC's count
    (`fractor_tnc._StreamHost.unacked`): host bytes written whose records the peer has not acknowledged.
    The timing is the bench's: the TNC reports ``BUFFER`` after a turn, Pat's writes land in the TNC's
    buffer then, and the session takes them at its next turn boundary (`station_v0_03.stream_exchange`).
    """

    WRITE, WINDOW = 127, 7

    def __init__(self, sess):
        self.sess = sess
        self.out = bytearray()          # what Pat still has to write
        self.tnc_in = bytearray()       # written by Pat, not yet taken by the session
        self.written = 0
        self.wrote = bytearray()        # every byte Pat wrote, in order (the integrity reference)
        self.marks: list[tuple[int, int]] = []
        self.got = b""
        self.close = False
        self.acked_seen = 0             # the station's last-seen acknowledged offset (write grace)

    def unacked(self) -> int:
        acked = self.sess.stream_acked
        done = max((n for end, n in self.marks if end <= acked), default=0)
        return max(len(self.tnc_in), self.written - done)

    def queue(self, data: bytes) -> None:
        self.out += data

    def exchange(self) -> int:
        """The station's `stream_exchange` and then Pat's reaction to the BUFFER it reports; returns
        the host bytes received this call."""
        if self.tnc_in:
            data, self.tnc_in = bytes(self.tnc_in), bytearray()
            self.sess.append(data)
            self.marks.append((self.sess.stream_appended, self.written))
        new = self.sess.take_received()
        self.got += new
        if self.close:
            self.sess.request_close()
        while self.out and self.unacked() < self.WINDOW * self.WRITE:
            w = bytes(self.out[:self.WRITE])
            del self.out[:self.WRITE]
            self.tnc_in += w
            self.wrote += w
            self.written += len(w)
        return len(new)

    def outstanding(self) -> bool:
        return bool(self.out or self.tnc_in or self.unacked() > 0)


def _b2f_script(a: _PatHost, b: _PatHost, msg: bytes):
    """A P2P B2F exchange shaped like the bench's: banners, a proposal, the message, ``FF``, ``FQ``."""
    st = {"ab": False, "bb": False, "fc": False, "fs": False, "msg": False, "ff": False, "fq": False}

    def step():
        if a.sess.in_session and not st["ab"]:
            st["ab"] = True
            a.queue(b"[PAT-1.0.0-B2FHM$]\r; N1CALL DE JA1CALL QTC 1\r")
        if b"[PAT" in b.got and not st["bb"]:
            st["bb"] = True
            b.queue(b"[WL2K-5.0-B2FHM$]\r; JA1CALL DE N1CALL\rFF\r")
        if b"FF\r" in a.got and not st["fc"]:
            st["fc"] = True
            a.queue(b"FC EM Y5CL6ISB5N5R 493 370 0\rF> 90\r")
        if b"F> 90" in b.got and not st["fs"]:
            st["fs"] = True
            b.queue(b"FS +\r")
        if b"FS +" in a.got and not st["msg"]:
            st["msg"] = True
            a.queue(msg)
        if msg in b.got and not st["ff"]:
            st["ff"] = True
            b.queue(b"FF\r")
        if st["msg"] and a.got.count(b"FF\r") >= 2 and not st["fq"]:
            st["fq"] = True
            a.queue(b"FQ\r")
            a.close = True
    return step, st


def _apply_calibration(scenario: Scenario, a, b) -> None:
    """Each station's drive and family state, as the station's bring-up sets it (A13, `station_v0_03.py`).

    Calibrated (the default) advertises CONNECT bit 6 and may key rung 15; an uncalibrated drive keeps bit 6 clear;
    limp mode (``calibrated_family`` False) clears bit 3 too, which withholds rungs 0 and 15.
    """
    for st, cal, fam in ((a, scenario.calibrated_drive[0], scenario.calibrated_family[0]),
                         (b, scenario.calibrated_drive[1], scenario.calibrated_family[1])):
        st.link.drive_calibrated = bool(cal) and bool(fam)
        st.sess.advertise_calibrated_drive(bool(cal) and bool(fam))
        if not fam:
            st.link.family_calibrated = False
            st.sess.advertise_calibrated_family(False)


def run_stream_one(scenario: Scenario, seed: int, *, msg_bytes: int | None = None,
                   cpu_factor: float = 1.0, stall_s: float = 600.0,
                   late_resolve: tuple[str, float, float] | None = None,
                   refill: bool = True) -> dict:
    """One Pat-shaped stream session (O5-2) under ``scenario``; the liveness fuzzer's unit.

    Both ends are stream sessions built as the station builds them behind the TNC; each has a
    :class:`_PatHost`. Returns the timeline facts the liveness check needs: whether the B2F exchange
    completed, the longest stretch with host bytes outstanding and no progress (a host received
    bytes, or a ``BUFFER`` fell), and the integrity of each direction (what a host received is a
    prefix of what the other wrote).

    ``late_resolve`` = ``(station, p, max_s)``: each of that station's windows (``"initiator"``,
    ``"responder"`` or ``"both"``), with probability ``p``, resolves up to ``max_s`` seconds late
    (uniform), so its next key-down slips by that much: the late resolution behind the bench's
    overlaps (H-overlap PRD falsifier). ``both_keyed_*`` count the seconds both stations were on air.
    ``refill`` models the station's O5-buf loop (write grace, then `TurnSession.refill_idle`);
    ``False`` is the loop before it."""
    msg = _payload(scenario.payload_bytes if msg_bytes is None else msg_bytes)
    # The statistical link is passed to the one wiring (`arq.stack.build_stack`), never swapped in by name.
    a, b = _wcs.build_stations(
        b"", doppler=scenario.doppler, max_burst=scenario.max_burst,
        rungs=(list(scenario.rungs) if scenario.rungs else None),
        robust_control=scenario.robust_control, session_id=(seed & 0x7F) or 1,
        pricing=scenario.pricing, detected_ack=(scenario.ack_model == "protocol"),
        callsign="JA1CALL", responder_callsign="JA2CALL", target=scenario.target,
        turn_overrides=dict(scenario.turn_overrides) or None, stream=True, link_cls=StatAdaptiveLink)
    _apply_calibration(scenario, a, b)
    for st in (a, b):
        st.link._ctl.selector_surface = scenario.selector_surface
        st.link._ctl.doppler_gate = scenario.doppler_gate
        st.link.ack_model = scenario.ack_model
        if scenario.ack_model == "protocol":
            st.link.dack_phy = StatDackPhy(
                false_ack_rate=scenario.false_ack_rate, sess=st.sess,
                rng=np.random.default_rng([0xFA15E, int(seed), 0 if st is a else 1]))
    fer = FerModel(scenario.surface_channel, scenario.fer_width_db, scenario.fer_source,
                   control_curves=(_control_curves(scenario.surface_channel)
                                   if scenario.control_fer else None))
    ch = ReplayChannel(scenario, seed, a.fs, fer, a_name=a.name)
    sim = _wcs.WallClockSim(a, b, ch, cpu=_wcs.CpuModel(cpu_factor=cpu_factor),
                            max_keydowns=10 ** 6, max_virtual_s=scenario.max_virtual_s,
                            robust=True, responder_start_s=scenario.responder_start_s)
    if late_resolve is not None:
        who, p_late, max_late = late_resolve
        lrng = np.random.default_rng([0x1A7E, int(seed)])
        sim.late_resolve_fn = (lambda st: float(lrng.uniform(0.0, max_late))
                               if who in ("both", st.name) and lrng.random() < p_late else 0.0)
    ha, hb = _PatHost(a.sess), _PatHost(b.sess)
    step, st = _b2f_script(ha, hb, msg)
    last = {"t": 0.0, "buf": (0, 0), "wire": (0, 0, 0, 0)}
    gaps: list[tuple[float, float]] = []                 # (start, length) of no-progress stretches

    def hook(station, host):
        inner = station.receive_and_advance

        def wrapped(capture, listen_s):
            out = inner(capture, listen_s)
            t = float(getattr(sim, "_now", 0.0))
            busy = ha.outstanding() or hb.outstanding()
            got = host.exchange()
            step()
            if refill:
                acked = station.sess.stream_acked
                if acked > host.acked_seen and station.sess.refill_idle_candidate(out[0]) and host.tnc_in:
                    got += host.exchange()             # the station's write grace: Pat's bytes, now
                    step()
                host.acked_seen = acked
                out = (station.sess.refill_idle(out[0]), out[1])
            buf = (ha.unacked(), hb.unacked())
            # Wire progress counts too: a host sees only whole records, and at depth one record
            # spans many chunks, so a session moving chunk by chunk is not stalled.
            wire = (len(a.sess._rx_buf), len(b.sess._rx_buf), a.sess.stream_acked, b.sess.stream_acked)
            progress = (got > 0 or any(n < o for n, o in zip(buf, last["buf"]))
                        or any(n > o for n, o in zip(wire, last["wire"])))
            last["wire"] = wire
            if progress or not busy:
                if busy and t - last["t"] > 0:
                    gaps.append((last["t"], t - last["t"]))
                last["t"] = t
            last["buf"] = buf
            return out
        station.receive_and_advance = wrapped

    hook(a, ha)
    hook(b, hb)
    exc = None
    try:
        sim.run()
    except Exception as e:                                   # the invariant, not a crash
        tb = traceback.extract_tb(e.__traceback__)
        where = f"{tb[-1].filename.rsplit('/', 1)[-1]}:{tb[-1].lineno}" if tb else "?"
        exc = {"type": type(e).__name__, "message": str(e), "where": where}
    t_end = float(getattr(sim, "_now", 0.0))
    if ha.outstanding() or hb.outstanding():
        gaps.append((last["t"], t_end - last["t"]))
    worst = max(gaps, key=lambda g: g[1], default=(0.0, 0.0))
    # A scenario's own blackout (its SNR held at or below -10 dB@4k, a deep fade) is time no protocol
    # can use; a stall is measured beyond it.
    k = scenario.snr_knots
    blackout = sum(t1 - t0 for (t0, s0), (t1, s1) in zip(k, k[1:]) if s0 <= -10.0 and s1 <= -10.0)
    ems_a = [e for e in ch.emissions if e.station == a.name]
    ems_b = [e for e in ch.emissions if e.station == b.name]
    overlaps = [min(x.t_end, y.t_end) - max(x.t_start, y.t_start) for x in ems_a for y in ems_b
                if min(x.t_end, y.t_end) > max(x.t_start, y.t_start)]
    return {
        "scenario": scenario.name, "seed": int(seed), "t_end_s": round(t_end, 1),
        "both_keyed_s": round(sum(overlaps), 2), "both_keyed_n": int(sum(o > 0.5 for o in overlaps)),
        "keydowns": (len(ems_a), len(ems_b)),
        "completed": bool(st["fq"] and msg in hb.got),
        "steps": {k: bool(v) for k, v in st.items()},
        "max_stall_s": round(worst[1], 1), "stall_at_s": round(worst[0], 1),
        "stalled": worst[1] >= stall_s + blackout, "blackout_s": round(blackout, 1),
        "integrity": bool(hb.got == bytes(ha.wrote[:len(hb.got)])
                          and ha.got == bytes(hb.wrote[:len(ha.got)])),
        "states": (a.sess.state.name, b.sess.state.name),
        "unacked_end": (ha.unacked(), hb.unacked()),
        "exception": exc,
    }


def _silence_summary(windows: list, station: str, silence_steps: int) -> dict:
    """Consecutive silent in-session windows for one station (C1 PRD S0b / F1).

    A window is *silent* when the station was in session before it opened and it decoded no
    own-session frame — the event the receiver bills as `observe_silence` and the sender bills
    as a `retries` increment. ``runs`` are the lengths of maximal runs of consecutive silent
    in-session windows; anything that is not a silent in-session window ends a run.
    ``max_retries_in_session`` is the sender-side view: the largest `TurnSession.retries` seen
    after any in-session window, the counter an "after N timeouts" trigger would read.
    ``silence_steps`` is the link's own count of the same event; the two must agree.
    """
    mine = [w for w in windows if w[1] == station]
    runs: list[int] = []
    cur = 0
    n_in = n_silent = 0
    max_retries = 0
    for _t, _s, in_session, n_own, retries, _state in mine:
        if in_session:
            n_in += 1
            max_retries = max(max_retries, retries)
        silent = in_session and n_own == 0
        if silent:
            n_silent += 1
            cur += 1
        elif cur:
            runs.append(cur)
            cur = 0
    if cur:
        runs.append(cur)
    return {"windows": len(mine), "in_session_windows": n_in, "silent_windows": n_silent,
            "silence_steps": int(silence_steps), "runs": runs,
            "max_run": max(runs, default=0), "max_retries_in_session": max_retries}


def _metrics(scenario, seed, a, b, sim, ch, fer, payload, progress, t_complete, exc,
             windows=()) -> dict:
    tx_events = [ev for ev in sim.timeline if ev.kind == "tx"]
    rung_history = {a.name: [], b.name: []}
    for ev in tx_events:
        rung_history[ev.station].append([round(ev.t, 3), int(ev.detail.get("rung", -1)),
                                         int(ev.detail.get("frames", 0))])
    elapsed = max([ev.t for ev in sim.timeline] + [0.0])
    delivered = b.sess.received_data()
    wire_rx = b"".join(b.sess._rx_buf)
    t_done = t_complete[0] if t_complete else None
    denom = t_done if t_done else elapsed
    data_frames_sent = sum(ev.detail.get("types", []).count("DATA")
                           for ev in tx_events if ev.station == a.name)
    rungs_used = sorted({r for _t, r, _n in rung_history[a.name]})
    return {
        "scenario": scenario.name,
        "seed": int(seed),
        "evidence": "sim",
        "payload_bytes": len(payload),
        "wire_bytes": len(a.sess._stream),
        "delivered_bytes": len(delivered),
        "wire_delivered_bytes": len(wire_rx),
        "delivery_complete": bool(b.sess.delivery_complete),
        "bit_exact": bool(delivered == payload),
        "both_done": bool(a.sess.done and b.sess.done),
        # `TurnSession.session_closed`: DONE, or never opened. A responder that never decoded a
        # CONNECT has nothing to tear down -- and must not key, the paired assertion its
        # docstring asks every harness using it to make.
        "terminated": bool(a.sess.done and b.sess.session_closed),
        "responder_keyed_unestablished": bool(not b.sess._established and b.keydowns > 0),
        "gave_up": bool(a.sess.gave_up),
        "elapsed_virtual_s": round(elapsed, 3),
        "t_delivered_s": (None if t_done is None else round(t_done, 3)),
        "goodput_bps": round(8.0 * len(delivered) / denom, 4) if denom > 0 else 0.0,
        "keydowns": int(a.keydowns + b.keydowns),
        "data_frames_sent": int(data_frames_sent),
        "retransmits": int(a.sess.retransmits),
        "detected_acks": {"false_injected": int(sum(getattr(st.link.dack_phy, "false_acks", 0)
                                                    for st in (a, b))),
                          "sent": int(a.sess.detected_acks_sent + b.sess.detected_acks_sent),
                          "accepted": int(a.sess.detected_acks_accepted
                                          + b.sess.detected_acks_accepted),
                          "rejected": int(a.sess.detected_acks_rejected
                                          + b.sess.detected_acks_rejected)},
        "rung_changes": int(a.link.rung_changes),
        "rungs_used": rungs_used,
        "rung_history": rung_history,
        "collisions": int(sim._scan_collisions()),
        "frames_drawn": int(ch.frames_drawn),
        "frames_failed": int(ch.frames_failed),
        "fer_sources": {str(r): fer.source(r) for r in sorted(set(a.link.rungs))},
        # What priced the run (backlog P1): the surface family and the estimator model, with
        # the ceilings the estimator model applied. ``kind: "model"`` -- the ceilings were
        # measured on one channel and are applied whatever ``surface_channel`` says.
        "pricing": {"fer_source": scenario.fer_source, "snr_est_model": scenario.snr_est_model,
                    # What the two controllers ranked on, read back off the live links rather
                    # than off the scenario, so a record cannot claim a pricing the stations
                    # did not run (P2, review #6).
                    "goodput_bits": {a.name: a.link.pricing, b.name: b.link.pricing},
                    # Read back off the live controllers; recorded only when not the shipped
                    # default, so a default run's record stays byte-identical.
                    **({"selector_surface": {a.name: a.link._ctl.selector_surface,
                                             b.name: b.link._ctl.selector_surface}}
                       if scenario.selector_surface != DEFAULT_SELECTOR_SURFACE else {}),
                    "estimator": {"kind": "model", "measured_on": "ccir_moderate",
                                  "ceiling_db": ({DEFAULT_LADDER[r].name: ESTIMATOR_CEILING_DB[
                                      DEFAULT_LADDER[r].name] for r in sorted(set(a.link.rungs))
                                      if DEFAULT_LADDER[r].name in ESTIMATOR_CEILING_DB}
                                                 if scenario.snr_est_model == "isi_ceiling"
                                                 else {})}},
        # The non-FER erasure each rung faced, `p_loss` and the (modelled) ISI term combined --
        # so any result states its own model parameters. `kind: "model"` says which it is.
        "loss_model": ch._isi.describe(a.link.rungs, scenario.p_loss),
        "frames_isi_erased": int(ch.frames_isi_erased),
        "silence": {st.name: _silence_summary(list(windows), st.name, st.link.silence_steps)
                    for st in (a, b)},
        "progress": [[round(t, 3), rx, ack] for t, rx, ack in progress],
        "fade_shift_s": ch.fade_shift_s,
        "_stream_prefix_ok": bool(a.sess._stream.startswith(wire_rx)),
        "_complete_exact": (not b.sess.delivery_complete) or delivered == payload,
        "exception": exc,
    }


def check_invariants(rec: dict, scenario: Scenario) -> dict:
    """The three named invariants for one run; each ``{"ok": bool, "detail": str}``."""
    integ_ok = bool(rec["_stream_prefix_ok"] and rec["_complete_exact"])
    integ = {"ok": integ_ok, "detail": (
        "rx wire stream is an in-order prefix of the sent stream"
        + ("" if rec["_stream_prefix_ok"] else " -- VIOLATED: corrupt or reordered bytes")
        + ("" if rec["_complete_exact"] else
           "; VIOLATED: delivery_complete with a payload that differs from the one sent"))}

    terminated = rec["terminated"]
    last_progress = rec["progress"][-1][0] if rec["progress"] else 0.0
    end = rec["elapsed_virtual_s"]
    progressing = (end - last_progress) <= scenario.progress_window_s and bool(rec["progress"])
    if rec["exception"] is not None:
        live = {"ok": True, "detail": "not evaluated: the session loop raised"}
    elif rec["responder_keyed_unestablished"]:
        live = {"ok": False, "detail": "VIOLATED: a never-established responder keyed"}
    elif terminated:
        live = {"ok": True, "detail": f"terminated at {end:.1f} s virtual"
                + ("" if rec["both_done"] else " (responder never established)")}
    elif progressing:
        live = {"ok": True, "detail": (f"still progressing at the {scenario.max_virtual_s:.0f} s "
                                       f"bound (last progress {last_progress:.1f} s)")}
    else:
        live = {"ok": False, "detail": (f"DEADLOCK: not terminated by {end:.1f} s and no delivery "
                                        f"progress since {last_progress:.1f} s "
                                        f"(> {scenario.progress_window_s:.0f} s)")}
    exc = rec["exception"]
    noexc = {"ok": exc is None, "detail": ("none" if exc is None else
                                           f"{exc['type']} at {exc['where']}: {exc['message']}")}
    return {"integrity": integ, "liveness": live, "no_exception": noexc}


# --------------------------------------------------------------------------------------------- #
# Matrix, JSON and the branch / baseline comparison
# --------------------------------------------------------------------------------------------- #
def _git_rev() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, check=True,
                              cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
    except Exception:
        return "unknown"


def run_matrix(scenarios: Iterable[Scenario], seeds: Iterable[int], *,
               cpu_factor: float = 1.0, rx_window_model: str = "ideal") -> dict:
    scenarios = list(scenarios)
    runs = []
    for sc in scenarios:
        for s in seeds:
            rec = run_one(sc, int(s), cpu_factor=cpu_factor, rx_window_model=rx_window_model)
            for k in [k for k in rec if k.startswith("_")]:
                rec.pop(k)
            runs.append(rec)
    viol = {name: sum(1 for r in runs if not r["invariants"][name]["ok"]) for name in INVARIANTS}
    return {"meta": {"tool": "arq.protosim", "evidence": "sim", "git": _git_rev(),
                     "cpu_factor": cpu_factor, "n_runs": len(runs),
                     "rx_window_model": rx_window_model,
                     "violations": viol,
                     "scenarios": [sc.to_dict() for sc in scenarios]},
            "runs": runs}


def compare(base: dict, branch: dict) -> dict:
    """Per-scenario ``branch / baseline`` goodput, paired by seed.

    ``ratio_of_means`` is the headline (Mercury's per-channel ``branch / trunk``); the paired
    median of per-seed ratios and the win/loss count sit beside it so one lucky seed cannot carry
    a scenario. Invariant violations are reported per side: a branch that raises the ratio by
    breaking an invariant has not raised anything.
    """
    def index(doc):
        return {(r["scenario"], r["seed"]): r for r in doc["runs"]}
    bi, ri = index(base), index(branch)
    out = {}
    for sc in sorted({k[0] for k in bi} & {k[0] for k in ri}):
        keys = sorted(k for k in bi if k[0] == sc and k in ri)
        g0 = np.array([bi[k]["goodput_bps"] for k in keys], dtype=float)
        g1 = np.array([ri[k]["goodput_bps"] for k in keys], dtype=float)
        per = [b1 / b0 for b0, b1 in zip(g0, g1) if b0 > 0]
        out[sc] = {
            "n_pairs": len(keys),
            "base_mean_bps": round(float(g0.mean()), 4) if len(keys) else 0.0,
            "branch_mean_bps": round(float(g1.mean()), 4) if len(keys) else 0.0,
            "ratio_of_means": (round(float(g1.mean() / g0.mean()), 4)
                               if len(keys) and g0.mean() > 0 else None),
            "median_paired_ratio": round(float(np.median(per)), 4) if per else None,
            "wins": int(np.sum(g1 > g0)), "losses": int(np.sum(g1 < g0)),
            "base_violations": sum(1 for k in keys for n in INVARIANTS
                                   if not bi[k]["invariants"][n]["ok"]),
            "branch_violations": sum(1 for k in keys for n in INVARIANTS
                                     if not ri[k]["invariants"][n]["ok"]),
        }
    return out


def silence_table(doc: dict) -> dict:
    """Aggregate each run's ``silence`` record per scenario (C1 PRD S0b): the distribution of
    silent in-session windows and of the longest consecutive run, per station role."""
    out: dict[str, dict] = {}
    for r in doc["runs"]:
        sil = r.get("silence")
        if not sil:
            continue
        row = out.setdefault(r["scenario"], {})
        for station, s in sil.items():
            agg = row.setdefault(station, {"n": 0, "in_session_windows": 0, "silent_windows": 0,
                                           "runs": [], "max_run_per_session": [],
                                           "max_retries_per_session": []})
            agg["n"] += 1
            agg["in_session_windows"] += s["in_session_windows"]
            agg["silent_windows"] += s["silent_windows"]
            agg["runs"].extend(s["runs"])
            agg["max_run_per_session"].append(s["max_run"])
            agg["max_retries_per_session"].append(s["max_retries_in_session"])
    return out


def _print_silence(doc: dict) -> None:
    tab = silence_table(doc)
    print(f"{'scenario':28s} {'station':10s} {'n':>3s} {'win':>5s} {'silent':>6s} {'frac':>6s} "
          f"{'runs (len:count)':22s} {'max run per session (count)':30s} {'max retries'}")
    for sc, row in tab.items():
        for station, a in row.items():
            frac = a["silent_windows"] / a["in_session_windows"] if a["in_session_windows"] else 0
            hist = {}
            for x in a["runs"]:
                hist[x] = hist.get(x, 0) + 1
            per = {}
            for x in a["max_run_per_session"]:
                per[x] = per.get(x, 0) + 1
            print(f"{sc:28s} {station:10s} {a['n']:3d} {a['in_session_windows']:5d} "
                  f"{a['silent_windows']:6d} {frac:6.3f} "
                  f"{' '.join(f'{k}:{v}' for k, v in sorted(hist.items())):22s} "
                  f"{' '.join(f'{k}:{v}' for k, v in sorted(per.items())):30s} "
                  f"{max(a['max_retries_per_session'], default=0)}")


def _print_matrix(doc: dict) -> None:
    by: dict[str, list] = {}
    for r in doc["runs"]:
        by.setdefault(r["scenario"], []).append(r)
    print(f"{'scenario':28s} {'n':>3s} {'goodput':>9s} {'complete':>8s} {'retx':>6s} "
          f"{'keyd':>6s}  violations (integrity/liveness/no_exception)")
    for sc, rs in by.items():
        v = [sum(1 for r in rs if not r["invariants"][n]["ok"]) for n in INVARIANTS]
        print(f"{sc:28s} {len(rs):3d} {np.mean([r['goodput_bps'] for r in rs]):9.2f} "
              f"{sum(r['delivery_complete'] for r in rs):5d}/{len(rs):<2d} "
              f"{np.mean([r['retransmits'] for r in rs]):6.1f} "
              f"{np.mean([r['keydowns'] for r in rs]):6.1f}  {v[0]}/{v[1]}/{v[2]}")
    print(f"evidence: sim; git {doc['meta']['git']}; violations {doc['meta']['violations']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m arq.protosim", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run N seeds x M scenarios, write JSON")
    r.add_argument("--seeds", type=int, default=8)
    r.add_argument("--seed0", type=int, default=1)
    r.add_argument("--scenario", action="append", default=None,
                   help="scenario name from the default matrix (repeatable); default all")
    r.add_argument("--cpu-factor", type=float, default=1.0)
    r.add_argument("--p-loss", type=float, default=None,
                   help="override every selected scenario's rung-independent p_loss")
    r.add_argument("--isi-spread-ms", type=float, default=None,
                   help="override the (modelled) ISI spread; see IsiModel")
    r.add_argument("--p-isi-loss", type=float, default=None,
                   help="override the (modelled) ISI erasure at full spill; see IsiModel")
    r.add_argument("--fer-source", choices=FER_SOURCES, default=None,
                   help="which measured surface prices the coherent rungs; see Scenario")
    r.add_argument("--snr-est-model", choices=SNR_EST_MODELS, default=None,
                   help="how the reported SNR is drawn from the true one; see Scenario")
    r.add_argument("--pricing", choices=PRICINGS, default=None,
                   help="what both controllers' goodput numerator counts; see Scenario")
    r.add_argument("--ack-model", choices=ACK_MODELS, default=None,
                   help="how an ACK-only key-down is priced; see ACK_MODELS")
    r.add_argument("--listen-bracket", type=float, default=None,
                   help="TurnConfig.listen_keydown_bracket_s for both stations (reply-window A/B)")
    r.add_argument("--adaptive-reply", action="store_true",
                   help="TurnConfig.adaptive_reply for both stations (reply-window A/B)")
    r.add_argument("--false-ack-rate", type=float, default=None,
                   help="protocol arm: injected false detected ACKs per armed window (F1/F2)")
    r.add_argument("--rx-window-model", choices=_RX_WINDOW_MODELS, default="ideal",
                   help="how a listen window resolves; see arq.rx_window_model")
    r.add_argument("--out", required=True)
    c = sub.add_parser("compare", help="branch / baseline goodput per scenario")
    c.add_argument("base")
    c.add_argument("branch")
    c.add_argument("--out", default=None)
    sl = sub.add_parser("silence", help="silent in-session window distribution of a run JSON")
    sl.add_argument("doc")
    args = ap.parse_args(argv)

    if args.cmd == "run":
        scs = (default_scenarios() + c1_scenarios() + deep_fade_scenarios()
               + fade_duration_scenarios() + peer_vanishes_scenarios() + one_way_fade_scenarios())
        if args.scenario:
            want = set(args.scenario)
            scs = [s for s in scs if s.name in want]
            missing = want - {s.name for s in scs}
            if missing:
                ap.error(f"unknown scenario(s): {sorted(missing)}")
        else:
            scs = default_scenarios()
        over = {k: v for k, v in (("p_loss", args.p_loss), ("isi_spread_ms", args.isi_spread_ms),
                                  ("p_isi_loss", args.p_isi_loss),
                                  ("fer_source", args.fer_source),
                                  ("snr_est_model", args.snr_est_model),
                                  ("pricing", args.pricing),
                                  ("ack_model", args.ack_model),
                                  ("false_ack_rate", args.false_ack_rate)) if v is not None}
        tov = []
        if args.listen_bracket is not None:
            tov.append(("listen_keydown_bracket_s", float(args.listen_bracket)))
        if args.adaptive_reply:
            tov.append(("adaptive_reply", True))
        if tov:
            over["turn_overrides"] = tuple(tov)
        if over:
            # An override is visible in the name so a record never reads as the matrix's own.
            tag = ",".join(f"{k}={v:g}" if isinstance(v, (int, float)) else f"{k}={v}"
                           for k, v in over.items())
            scs = [replace(s, name=f"{s.name}@{tag}", **over) for s in scs]
        doc = run_matrix(scs, range(args.seed0, args.seed0 + args.seeds),
                         cpu_factor=args.cpu_factor, rx_window_model=args.rx_window_model)
        with open(args.out, "w") as fh:
            json.dump(doc, fh, indent=1)
        _print_matrix(doc)
        return 0

    if args.cmd == "silence":
        with open(args.doc) as fh:
            _print_silence(json.load(fh))
        return 0

    with open(args.base) as fh:
        base = json.load(fh)
    with open(args.branch) as fh:
        branch = json.load(fh)
    res = compare(base, branch)
    print(f"{'scenario':28s} {'n':>3s} {'base':>9s} {'branch':>9s} {'ratio':>7s} "
          f"{'med':>7s} {'W/L':>7s}  viol b/r")
    for sc, v in res.items():
        print(f"{sc:28s} {v['n_pairs']:3d} {v['base_mean_bps']:9.2f} {v['branch_mean_bps']:9.2f} "
              f"{str(v['ratio_of_means']):>7s} {str(v['median_paired_ratio']):>7s} "
              f"{v['wins']:>3d}/{v['losses']:<3d}  {v['base_violations']}/{v['branch_violations']}")
    if args.out:
        with open(args.out, "w") as fh:
            json.dump({"evidence": "sim", "base_git": base["meta"].get("git"),
                       "branch_git": branch["meta"].get("git"), "per_scenario": res}, fh,
                      indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
