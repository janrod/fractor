"""SNR-driven mode/rate controller — the adaptive-link decision.

Turns the two validated PHY families into one adaptive link. The receiver measures
the working SNR @ 4 kHz (``modem.snr.estimate_snr4k_db``, recovered on every frame
by the OTA chain) and, over the reverse link, the transmitter is told which
operating point to use. This module is that decision: given the measured SNR (and
whether the path is fast-fading), pick the highest-throughput operating point whose
measured error-free floor the channel can support, with hysteresis so the rate does
not flap at a boundary.

The ladder (`DEFAULT_LADDER`) is the *measured* result, not a guess:

- **Robust** — the split-baud M-FSK family (``modem.split_baud``, rungs 4-9): a low-baud FSK
  acquisition preamble in front of a K=9 rate-1/3 convolutional payload. It needs no channel
  estimate, so it holds on any fading rate and its rungs are valid in both the ``slow`` and
  ``fast`` regimes. (Indices 9-15 held the older floor family, deleted 2026-10-11 and reserved.)
- **Coherent turbo** — the high-throughput ceiling (docs/archive/floor_mode_rethink.md "The
  ceiling"): higher-order QAM (BPSK → QPSK → 8-PSK → 16-QAM, ~803 → 2757 info bps) on
  the MMSE soft-IC turbo equalizer. It reaches −20 dB on *stable* paths but hits a
  CSI-bootstrap wall on fast fading, so these rungs are tagged ``slow`` only. On a
  fast-fading path the controller never selects them, which is exactly why the robust
  family exists. The richer good-channel points (lean framing, rate-3/5 puncturing to
  4344 bps) are the ``max_doppler_hz``-gated rungs: eligible only when the receiver's
  measured Doppler spread is low, and moderate-safe otherwise.

Regime + Doppler. ``select(snr, fast_fading, doppler_hz)``. ``fast_fading`` picks the
regime (only the robust rungs hold on fast fading). ``doppler_hz`` (from
:class:`modem.doppler.DopplerTracker`) unlocks the good-channel rungs within the slow
regime: a rung with a ``max_doppler_hz`` gate is eligible only when the measured Doppler
is known *and* at/below its cap. An unknown Doppler keeps them locked — the conservative
default, so a stale estimate never mis-selects an aggressive rate onto a path that can't
hold it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace, field

import numpy as np

from modem.split_baud import ROBUST_CRAWL_RUNGS, SplitBaudConfig, rung_config
from modem.turbo_qam import QAMTurboConfig

from .airtime import PRICINGS, CostModel, priced_bits
from .fer_surface import CHANNELS, FER_SURFACE, SNR_GRID_DB
from .fer_surface_chain import FER_SURFACE_CHAIN
from .fer_surface_chain import SNR_GRID_DB as CHAIN_SNR_GRID_DB
from .fer_surface_crawl import CHANNELS as CRAWL_CHANNELS
from .fer_surface_crawl import FER_SURFACE as CRAWL_FER_SURFACE
from .fer_surface_crawl import SNR_GRID_DB as CRAWL_SNR_GRID_DB

__all__ = ["OperatingPoint", "RateController", "DEFAULT_LADDER", "SELECTOR_SURFACES",
           "DEFAULT_SELECTOR_SURFACE"]


#: Legal values of :attr:`RateController.selector_surface` -- which measured rows the SELECTOR
#: prices the coherent rungs (0-8) on. The value names are kept from the repricing package so its
#: recorded results stay readable; :data:`DEFAULT_SELECTOR_SURFACE` is what ships.
#:
#: * ``"shipped"`` -- :data:`arq.fer_surface.FER_SURFACE` through ``fer_key`` (the genie-timed
#:   baseband surface, +4..+26 dB@4k); rung 3 has no ``fer_key`` and is priced on its floor rule.
#:   This was the shipped pricing until owner gate 4 of 2026-09-28; it is now arm A, kept as the
#:   comparison baseline.
#: * ``"shipped+rung8"`` -- the same, plus rung 3 priced on its own row measured THROUGH THE
#:   STATION CHAIN on the shipped receiver (:data:`arq.fer_surface_chain.FER_SURFACE_CHAIN`,
#:   -2..+26 dB@4k). The other eight rungs are untouched. **The default since 2026-09-28.**
#: * ``"chain"`` -- every coherent rung on its chain row (``FER_SURFACE_CHAIN``, keyed by ladder
#:   rung NAME), i.e. the receiver the station actually runs, acquisition included. **The default
#:   since 2026-10-11** (ladder consistency programme B). Held as an instrument until then because
#:   its `moderate` fade losses are unexplained; that caveat stands, and it is the same row every
#:   G1 score, the scorecard's floor column and protosim's faithful channel already read.
#:
#: The crawl rungs are priced on :mod:`arq.fer_surface_crawl` under every value.
SELECTOR_SURFACES = ("shipped", "shipped+rung8", "chain")

#: What the selector prices on unless told otherwise: every coherent rung on its station-chain row
#: (ladder consistency programme B, owner gate 2026-10-11; one surface for every rung, where until
#: then rungs 0/1/2/v4-7 were priced on the genie-timed surface and 8/22/23/24 on the chain, -0.6 ...
#: +0.9 dB apart at FER 0.10). Owner gate 4 of 2026-09-28 had moved rung 3 alone (``"shipped+rung8"``,
#: kept as the comparison arm). Evidence: ``docs/bench_results/one_number_protosim_2026-10-11.md``.
DEFAULT_SELECTOR_SURFACE = "chain"

# Doppler boundaries of the two channels the FER surface was measured on: `good` is 0.1 Hz
# and `moderate` 0.5 Hz. A measured Doppler picks the harder of the two it falls between,
# so the controller never prices a rung on a curve gentler than the path it is on.
_GOOD_MAX_DOPPLER_HZ = 0.25
_SURFACE_MAX_DOPPLER_HZ = 0.5
# The crawl surface (`arq.fer_surface_crawl`) adds the two faster CCIR channels the coherent one
# lacks: `poor` is 1 Hz and `flutter` 10 Hz. Same "harder of the two it falls between" rule.
_POOR_MAX_DOPPLER_HZ = 1.0
_CRAWL_SURFACE_MAX_DOPPLER_HZ = 10.0
# The crawl channel an UNKNOWN Doppler is priced on. `moderate` is the channel the crawl rungs'
# declared floors (-11/-17/-20) were measured and confirmed on (prd_robust_mode.md §5.1), so this
# is the assumption the floor + margin rule already made about an unknown path, now read off the
# whole curve instead of one point. See `_curve_channel`.
_CRAWL_UNKNOWN_DOPPLER_CHANNEL = "moderate"


@dataclass(frozen=True)
class OperatingPoint:
    """One selectable (mode, rate) point with its measured error-free SNR floor.

    Parameters
    ----------
    name:
        Human-readable label (e.g. ``"turbo-bpsk-803bps"``).
    mode:
        ``"turbo"`` (coherent single-carrier), ``"reserved"`` (a ``rate_idx`` held for a
        deleted rung, :data:`RESERVED_RATE_IDX`; never eligible, never buildable), or
        ``"robust"`` (the split-baud crawl/control waveform, ``modem.split_baud``:
        a low-baud FSK acquisition preamble in front of a ``k9_r13`` rate-1/3 low-baud
        payload — docs/reference/prd_robust_mode.md §2/§4). The robust rungs are the
        −11…−20 dB@4k crawl family appended at indices 16/17/18.
    info_bps:
        Net information throughput, bits/s.
    snr_floor_db:
        The SNR @ 4 kHz floor on the channel the point is validated for (see ``regimes``).
    regimes:
        Fading regimes this point is valid in: ``"fast"`` (10 Hz flutter) and/or
        ``"slow"`` (stable/moderate). Robust rungs carry both; turbo carries ``slow``;
        a reserved index carries none.
    turbo_config:
        A runnable :class:`QAMTurboConfig` for ``mode == "turbo"`` (the coherent
        higher-order rungs), so those selections are verifiable too; ``None`` otherwise.
    robust_config:
        A runnable :class:`~modem.split_baud.SplitBaudConfig` for ``mode == "robust"``
        (the split-baud crawl rungs), so those selections are verifiable end to end;
        ``None`` otherwise. The rung's airtime is the emitter-truth
        :attr:`~modem.split_baud.SplitBaudLink.total_airtime_s`, NOT a ``CostModel``
        guess (the FD1 model-vs-emitter cross-assert, ``CLAUDE.md`` /
        prd_robust_mode.md §8.3) — see :attr:`arq.phy.RungLink.frame_airtime_s`.
    block_bits:
        Information bits in one PHY block at this point (the code's ``k``). ``None`` means the
        ladder default, 972. The rate-3/4 codes carry 1458, and a frame there is that much
        payload per acquisition preamble — so pricing every rung at 972 would mis-rank them.
    fer_key:
        This point's row in :data:`arq.fer_surface.FER_SURFACE` — the measured FER-vs-SNR
        curve, per channel — or, for the crawl rungs, in
        :data:`arq.fer_surfaceCRAWL_FER_SURFACE`, the same format measured below +4 dB@4k.
        Required for goodput selection; ``None`` means the point was never swept, and it then
        falls back to its error-free floor under either criterion rather than being priced on a
        curve that does not exist.
    frame_airtime_s:
        Set only for a waveform that keys ONE self-acquiring frame per key-down (the crawl rungs):
        the emitter-truth airtime of that frame, acquisition included. Goodput is then priced
        per key-down (:meth:`arq.airtime.CostModel.keydown_goodput_bps`) instead of through the
        coherent burst structure, which cannot see a seconds-long in-frame preamble. Asserted
        against :attr:`arq.phy.RungLink.frame_airtime_s` in the tests. ``None`` = burst-priced.
    goodput_only:
        The point has **no measured error-free floor at any SNR** — its FER settles at a few
        percent and never reaches zero. Such a rung is invisible to the error-free criterion
        by construction, yet can be the highest-goodput choice available, which is the whole
        finding behind ``criterion="goodput"``. Marked points are selectable only under that
        criterion; ``snr_floor_db`` on them means "the SNR from which this rung wins on
        goodput", not a guarantee, and the error-free path must not read it as one.
    max_doppler_hz:
        If set, the point is eligible only when the receiver's measured Doppler
        spread is at or below this (Hz). Used for the good-channel-only rungs (lean
        framing + puncturing) that need a long coherence time; ``None`` = no Doppler
        gate (the point holds across the slow regime). A point with a gate is *never*
        eligible when the Doppler is unknown — the safe default is to not use it.
    hardware_class:
        **PARKED: inert on the shipped ladder — see the reachability register**
        (`scripts/tests/reachability.py`, row ``hardware_class_gate``; review 2026-09-05 R8
        r10). Every point on :data:`DEFAULT_LADDER` is ``"any"`` and no production caller
        raises :attr:`RateController.hardware_class` above ``"any"``, so the gate never
        excludes anything: it is a guard waiting for the ladder to grow a ``"clean"`` rung.
        Kept rather than deleted because removing it changes this dataclass's shape and
        ``RateController.__init__``'s signature for a one-dict-lookup guard, and the
        measurement below is the reason the gate has to exist at all — an SNR threshold
        cannot express it. Unpark it in the commit that puts a ``"clean"`` point on the
        ladder, and flip the register row in the same diff.

        The *minimum* analogue path this point needs, and the reason it exists is a
        measurement: on the two-Pi bench the dense 64-QAM rungs failed (BER 0.11–0.20)
        on $3 USB codecs while 64-QAM r1/2 decoded bit-exact through the same path — the
        cards' phase noise / EVM, not a modem fault (`docs/bench_results/audio_bench_2026-08-20.md`).
        A gap-SNR estimate cannot see phase noise but a dense constellation can, so no
        SNR threshold expresses this and it needs its own gate.

        ``"any"`` = validated bit-exact on the cheap sound-card bench. ``"clean"`` = needs
        a low-phase-noise path (validated on the RF bench; fails on $3 codecs). A
        controller only selects points at or below the hardware class it was told it has,
        and the default is ``"any"`` — so an unconfigured link never picks a rung the
        cheapest supported hardware cannot carry.
    note:
        Provenance / caveats. A figure in a note records the measurement that motivated the rung;
        the rung's floor is ``snr_floor_db`` alone (:func:`measured_floor`).
    """

    name: str
    mode: str
    info_bps: float
    snr_floor_db: float
    regimes: frozenset[str] = frozenset({"slow", "fast"})
    turbo_config: QAMTurboConfig | None = None
    robust_config: SplitBaudConfig | None = None
    max_doppler_hz: float | None = None
    hardware_class: str = "any"
    goodput_only: bool = False
    fer_key: str | None = None
    block_bits: int | None = None
    frame_airtime_s: float | None = None
    note: str = ""
    #: T-qam step 4 (2026-10-18, `top_rung_margin_2026-10-18.md`): eligible only where this point's own
    #: row reads FER <= FLOOR_FER at the measured SNR minus this margin. 0 = no step-up margin.
    step_up_margin_db: float = 0.0
    #: P-drive (owner gate 2026-10-18): selectable only on a station keying at a calibrated drive
    #: (`RateController.drive_calibrated`); 64-QAM splattered past the US limit at the default drive.
    needs_calibrated_drive: bool = False
    #: A13 Step 2 (owner 2026-12-11): selectable only where the transmitter keys its coherent family at a calibrated
    #: drive (`RateController.family_calibrated`, CONNECT bit 3); limp mode withholds rung 0 and rung 15.
    needs_calibrated_family: bool = False


# Coherent turbo (the "speed ceiling", docs/archive/floor_mode_rethink.md): higher-order
# QAM on the MMSE soft-IC turbo equalizer. A *safe*, moderate-robust frame geometry
# (dense pilots + delay-spread taps) so each rung closes reliably on the harder slow
# channel (0.5 Hz), not just the good one — the error-free SNR@4k floors below are
# measured on 'moderate' (N=16 FER, no outage tail). The leaner good-channel geometry
# and puncturing (16-QAM r=3/5 → 4344 bps) reach further but only hold on a slow, low-
# Doppler path, so they wait on a Doppler estimate (see the module docstring).
#: Adaptive channel-estimate alignment, DEFAULT ON for every coherent rung (owner gate
#: 2026-09-27, `docs/devlog.md` "Owner gates taken 2026-09-27" item 1). Receiver-only — the
#: transmitted stream is bit-identical, one end may run it alone — so it is not a new rung and
#: not a wire change. The lead is chosen per frame from the frame's own training symbols
#: (`QAMTurboLink.select_tap_lead`, the reference-tap placement of a probe-trained
#: MIL-STD-188-110 / STANAG 4285 equalizer), `P ∈ [0, 4]`, and with `fallback` the shipped
#: causal fit runs FIRST so a frame it decodes is returned bit for bit. Evidence: bench
#: 1742 won / 3 lost over the ladder and 0 lost in 34 560 paired chain blocks
#: (`adaptive_alignment_2026-09-27.md`, `chain_surface_aligned_2026-09-27.md`); real-HF
#: corpus 8/0 (p = 0.0078); and on air the same day rung 3 at Taiwan went 8/64 -> 19/64
#: frames, 11 won / 0 lost. `RungLink(rung, tap_lead_max=0)` rebuilds the pre-gate receiver.
TAP_LEAD_MAX_DEFAULT = 4
TAP_LEAD_FALLBACK_DEFAULT = True
#: The fallback LIST-DECODES over every lead 1..4 on a failed P=0 pass instead of trying only
#: the lead the selector named (owner gate 11, 2026-09-28, the `fbAll` half of `opt3`;
#: `docs/bench_results/rung8_flutter_floor_2026-09-28.md`). The selector's 60 ms fit returns
#: 0 on 4-9 frames per 256 on 10 Hz flutter and the fallback then never runs; trying every
#: lead is 28/0 there, 90/0 at the fading knees of rungs 0-3, 0/0 on AWGN, at 1.00x median
#: receive CPU. Receiver-only, like the two above; `RungLink(rung, tap_lead_fallback_all=False)`
#: rebuilds the 2026-09-27 receiver's fallback. Its timing half is `OTALinkConfig.fine_timing_ref`.
TAP_LEAD_FALLBACK_ALL_DEFAULT = True


#: R-eq (owner gate 2026-10-10, top goal 3): the long-delay decision-directed fit. After the
#: 6-tap trained first pass, every DD pass fits lags ``-(P + 10) … 11`` and zeroes taps below 0.3
#: of the largest, so a second path up to ~12 symbols (6 ms) either side of the timing anchor is
#: equalized instead of left as interference. Two equal paths 4.2 ms apart, +30 dB@4k: rung v4-4
#: FER 0.17 -> 0.00, rung 2 0.50 -> 0.03, rung 3 0.11 -> 0.00; ``ccir_moderate`` crossings
#: within 0.26 dB, CPU 0.94-1.14x (`passband-sim`, `req_long_delay_2026-10-10.md`).
#: Receiver-only, like the tap geometry above. Applied to rungs 1, v4-4, 2, v4-7, 3, 10, 11; rung v4-5 with a
#: +-20 equalizer window and rung v4-2 with 12 turbo passes and a 128-symbol DD window (2026-10-11;
#: plain, both cost ~0.5 dB on ``ccir_moderate``); NOT to rung 0, whose r3/4 code fails a 3-4 ms
#: two-path even with a genie channel.
DD_LONG_DELAY = {"dd_n_taps": 12, "dd_pre_taps": 10, "dd_tap_threshold": 0.3}


def _long_delay(cfg: QAMTurboConfig) -> QAMTurboConfig:
    """``cfg`` with the long-delay DD fit (:data:`DD_LONG_DELAY`)."""
    return replace(cfg, **DD_LONG_DELAY)


#: R-eq at 6 ms (owner gate 2026-10-13, top goal 3): a 6 ms echo is 12 symbols at 2000 Bd, just
#: outside :data:`DD_LONG_DELAY`'s lags -10...11 and the dense rungs' 10-symbol equalizer half-window.
#: Lags -12...13, plus half-window 14 on rungs 2/3/10/13, take every rung it is applied to but rung 1 to
#: FER <= 0.02 at 6 ms (+20/+30 dB), at <= +0.12 dB on each `moderate` crossing and 1.03-1.30x
#: receive CPU where the rung works; shifted-Doppler two-paths and `good` unchanged (`passband-sim`,
#: `req_6ms_2026-10-12.md`, `req_6ms_regression_2026-10-13.md`). Applied only where measured:
#: rungs 1, 2, 3, 11, 12, 13; retired rungs v4-2/v4-4/v4-5/v4-7 keep :data:`DD_LONG_DELAY`. Rung 10 dropped it
#: 2026-10-17 (R-eq-22, owner: "follow your recs"; `req_eq22_2026-10-17.md`): on fresh seeds the fit
#: cost it 0.30 / 0.38 dB on `good` / `moderate` (paired 73 / 0, 99 / 0, T/2) and 1.3-1.6x the plain
#: receiver's CPU, for 9 of 768 delay blocks (1.2%).
DD_LONG_DELAY_6MS = {"dd_n_taps": 14, "dd_pre_taps": 12, "dd_tap_threshold": 0.3}


def _long_delay_6ms(cfg: QAMTurboConfig, half_window: int | None = None) -> QAMTurboConfig:
    """``cfg`` with the 6 ms DD span (:data:`DD_LONG_DELAY_6MS`), and ``half_window`` if given."""
    cfg = replace(cfg, **DD_LONG_DELAY_6MS)
    return replace(cfg, half_window=half_window) if half_window is not None else cfg


def _turbo(constellation: str) -> QAMTurboConfig:
    return QAMTurboConfig(constellation=constellation, preamble_len=120, pilot_len=20,
                          data_block=48, n_taps=6, half_window=10, n_turbo=8,
                          tap_lead_max=TAP_LEAD_MAX_DEFAULT,
                          tap_lead_fallback=TAP_LEAD_FALLBACK_DEFAULT,
                          tap_lead_fallback_all=TAP_LEAD_FALLBACK_ALL_DEFAULT)


# Good-channel geometry: lean framing (sparse pilots + short preamble) — valid only on a
# low-Doppler path (≤ GOOD_DOPPLER_HZ), where the long coherence time lets the pilots be
# sparse. ``n_kept`` set => rate-compatible puncturing (the rate-3/5 top rung). These rungs
# are gated on the receiver's Doppler estimate (modem.doppler); their floors are measured
# error-free (N=16) on the good (0.1 Hz) channel (docs/archive/floor_mode_rethink.md "Pushing the
# ceiling").
GOOD_DOPPLER_HZ = 0.15


def _turbo_good(constellation: str, n_kept: int | None = None,
                code_rate: str = "1/2") -> QAMTurboConfig:
    # Equalizer geometry n_taps=6, half_window=20 is receiver-only (a bit-identical stream
    # to the old 4/8 — pinned by test_taps_and_window_are_receiver_only), so widening it is
    # not a wire change, not a new rung, adoptable by one end alone. The wider window buys
    # 1.47-2.02x delivered goodput on `moderate` and stays within 5% on `good`
    # (scripts/run_goodput_selection_campaign.py, 256 blocks; the `wide-*` FER rows). 6 taps
    # still fits the 12-symbol pilot run (least squares needs 2L-1 = 11), so tracking holds.
    return QAMTurboConfig(constellation=constellation, n_kept=n_kept, code_rate=code_rate,
                          preamble_len=60, pilot_len=12, data_block=96, n_taps=6,
                          half_window=20, n_turbo=8,
                          tap_lead_max=TAP_LEAD_MAX_DEFAULT,
                          tap_lead_fallback=TAP_LEAD_FALLBACK_DEFAULT,
                          tap_lead_fallback_all=TAP_LEAD_FALLBACK_ALL_DEFAULT)


# The robust crawl family (docs/reference/prd_robust_mode.md §2/§4): a split-baud L192 FSK
# acquisition preamble in front of a k9_r13 rate-1/3 low-baud payload, parameterized along the
# measured depth-vs-airtime frontier into three rungs (16/17/18) at baud 50/50/25 and R 1/3/3.
# The payload block is k=96 — the parity probe's crawl-DATA block, the size the −11/−17/−20
# floors were MEASURED at (every call site is _robust(N, 96); PRD §4.1). Do NOT "fix" this to
# the ARQ default 972: that would balloon airtime (~63 s payload alone) and invalidate the
# measured floors. The airtime is emitter-truth from the SplitBaudLink. fs=4000 matches the
# deployed floor rungs (fs-invariant in SNR@4k, modem.split_baud).
def _robust(rung: int, message_len: int) -> SplitBaudConfig:
    return rung_config(rung, message_len=message_len, fs=4000.0)


# The measured ladder, in `rate_idx` order (append order: the index travels on the wire). The
# coherent turbo rungs are the higher-order QAM speed ceiling (docs/archive/floor_mode_rethink.md
# "The ceiling"), slow-regime only (flutter-limited); the robust rungs hold on any fading rate.
# --------------------------------------------------------------------------------------- #
# SYMBOL RATE 2400 -> 2000 Bd (2026-09-21). Rungs 0-3 are coherent single-carrier and ride
# `modem.passband.PassbandModem`, so every one of their `info_bps` rescaled by exactly
# 2000/2400: 5554.3 -> 4628.6, 4344.1 -> 3620.1, 3702.9 -> 3085.7, 2901.0 -> 2417.9,
# 1983.7 -> 1653.1, 2757.4 -> 2297.9, 2184.3 -> 1820.2, 1523.0 -> 1268.9, 803.3 -> 669.4.
# Each value is recomputed from the rung's own link (`k / frame_symbols() * symbol_rate`),
# not scaled by hand, and `test_turbo_ladder_info_bps_matches_qam_link` re-derives it from
# `PassbandModem().symbol_rate` so the two cannot drift again.
#
# The robust crawl family runs split-baud at fs = 4000 and does not go through the passband
# modem, so its `info_bps` and SNR floors were untouched by the baud change.
#
# The CRAWL rungs 4-6 are genuinely untouched: they report emitter-truth
# `SplitBaudLink.total_airtime_s`, not a CostModel estimate. Rungs 0-3 carry no
# `frame_airtime_s` at all (they are burst-priced through `arq.airtime.CostModel`), and that
# model's per-burst acquisition charge moved with the baud because it is now derived from the
# passband geometry rather than hardcoded at 20 samples/symbol.
#
# FLOORS (ladder consistency programme B, owner gate 2026-10-11): every `snr_floor_db` is the
# rung's measured FER <= 0.10 crossing on its own regime, from the row the selector prices it on
# (`measured_floor`), to 0.1 dB. Until then rungs 0-3 carried their 2400-baud values (stale since
# the 2026-09-21 narrowing, up to 5.9 dB from the measurement on rung 0) and every rung's floor was
# typed by hand. `test_every_declared_floor_is_the_measured_crossing` holds the two equal. The rung
# NAMES of 0-8 still carry their 2400-baud bps ("turbo-bpsk-803bps" runs 669.4); names are keys of
# the FER surfaces and the corpus, and change with the v5 renumbering (programme step 4).
# --------------------------------------------------------------------------------------- #
#: ``rate_idx`` values held for deleted rungs. A reserved entry has no PHY config, no regimes and no rate: no controller
#: can select it and ``RungLink`` refuses it. Index 1 (8-PSK lean, 2901 bps) deleted 2026-12-10 (owner, "Retire it, PRD
#: first"; `prd_retire_rung1_2026-12-10.md`): 1.08x rung 12's rate, it won 0.4-0.6% over +11.75-12.00 dB@4k at
#: <= 0.2 Hz and carried 5 of 971 data bursts, where the incumbents' adjacent levels are >= 1.4x apart.
RESERVED_RATE_IDX: frozenset[int] = frozenset({1})


def _reserved(rate_idx: int) -> OperatingPoint:
    return OperatingPoint(f"reserved-{rate_idx}", "reserved", 0.0, float("inf"),
                          regimes=frozenset(), note="rate_idx held for a deleted rung")


def live_rate_idx() -> list[int]:
    """Every ``rate_idx`` that names a rung, in index order: the walk for code that visits the whole ladder (a
    sounding plan, a scorecard, a golden table). A reserved index (:data:`RESERVED_RATE_IDX`) names no rung and is
    skipped; :func:`arq.phy.session_rungs` is the walk for what a session may select."""
    return [i for i in range(len(DEFAULT_LADDER)) if i not in RESERVED_RATE_IDX]


DEFAULT_LADDER: tuple[OperatingPoint, ...] = (
    # Rate-3/4 lean 16-QAM. It has **no error-free floor at any SNR measured** — FER settles
    # around 0.04-0.10 on `good` above +16 dB and never reaches zero — so the error-free
    # criterion cannot admit it at all, and it was absent from this ladder for that reason.
    # Selected on expected delivered goodput it is the best rung on the good channel from
    # +12 dB up, by 1.21-1.37x over what the ladder picks today, retransmissions charged
    # full airtime (scripts/run_goodput_selection_campaign.py, 256 blocks/point). Its
    # `snr_floor_db` is its measured FER <= 0.10 crossing like every rung's, not an error-free
    # floor; `criterion="error_free"` must therefore never select it, and does not — see
    # `goodput_only`.
    OperatingPoint("turbo-good-16qam-r34-5554bps", "turbo", 4628.6, 17.9,
                   frozenset({"slow"}), turbo_config=_turbo_good("16qam", code_rate="3/4"),
                   max_doppler_hz=GOOD_DOPPLER_HZ, goodput_only=True,
                   fer_key="wide-16qam-r34", block_bits=1458, needs_calibrated_family=True,
                   note="16-QAM rate-3/4, good channel; no error-free floor, goodput-selected; "
                        "a calibrated family only (limp mode withholds it, A13)"),
    _reserved(1),
    OperatingPoint("turbo-8psk-2184bps", "turbo", 1820.2, 8.5, frozenset({"slow"}),
                   turbo_config=_long_delay_6ms(_turbo("8psk"), half_window=14), fer_key="safe-8psk-r12",
                   note="coherent 8-PSK, slow channel"),
    OperatingPoint("turbo-bpsk-803bps", "turbo", 669.4, 1.0, frozenset({"slow"}),
                   turbo_config=_long_delay_6ms(_turbo("bpsk"), half_window=14),
                   note="coherent BPSK, slow channel"),
    # ------------------------------------------------------------------------------------- #
    # Robust crawl rungs 4/5/6 (docs/reference/prd_robust_mode.md §4). APPENDED — rate_idx
    # is a 5-bit wire field and these are new indices; nothing at 0–15 moves (prd_frame_v4.md
    # §2.2, docs/LESSONS.md "append, never reorder"). Same split-baud L192 preamble + k9_r13 rate-1/3
    # payload; only baud (50/50/25) and repetition (R1/R3) differ. `regimes={"slow","fast"}`:
    # the non-coherent FSK family holds on flutter where the coherent ladder collapses, so these
    # are also the ≥1 Hz fast-fading fallback (§5.2). No `max_doppler_hz` gate.
    #
    # Selection (owner gate 2026-09-17, crawl-rung selection option (b)): under
    # `criterion="goodput"` (the deployed `AdaptiveLink`) these are priced on their measured FER
    # curves (`fer_key` -> `arq.fer_surface_crawl`) per key-down at the emitter-truth
    # `frame_airtime_s`, the rule the coherent rungs use. Before, they were admitted at
    # `snr_floor_db + margin_db` and ranked by raw bps; with an accurate in-burst SNR report that
    # held rung 6 where rung 5 still delivers (`docs/bench_results/ws2_on_air_2026-09-14.md`).
    # `snr_floor_db` stays: the error-free criterion, the Doppler-beyond-the-survey fallback and
    # the nothing-eligible fallback still read it.
    #
    # `snr_floor_db` −11/−17/−20 are the parity-probe 40/100-seed DECISION-GRADE floors
    # (results/parity_probe.json / control_frame_depth.json), NOT the ≥100-seed shipped truth —
    # prd_robust_mode.md §7 sets the final values; a build must not read them as final. Rung 5's
    # −17 is boundary-fragile (FER exactly 0.1 at 40 seeds, review R3); if the ≥100-seed grid
    # moves it to −16, k7_r14 R3 is the recorded alternate code (§9-B) — kept documented here.
    #
    # k=96 (the parity probe's crawl-DATA block) so the emitter-truth airtime is the measured
    # 8.6/27.1/53.9 s; RungLink builds the SplitBaudLink and reports total_airtime_s (the FD1
    # cross-assert, §8.3). info_bps is the SplitBaudLink payload rate at k=96 (payload only, so
    # the preamble does not move it). Rung 4 keys an L48 preamble since owner gate 9
    # (2026-09-28, `per_rung_preamble_2026-09-28.md`): 14.604 -> 8.556 s; rung 6 keys L384 on
    # the owner gate that followed the same day: 45.804 -> 53.868 s, then 45.756 s when it was
    # re-pointed at P9's m=8 payload (2026-10-02).
    OperatingPoint("robust-crawl-establish", "robust", 15.38, -11.9,
                   frozenset({"slow", "fast"}), robust_config=_robust(4, 96),
                   block_bits=96, fer_key="robust-crawl-establish", frame_airtime_s=8.556,
                   note="split-baud + k9_r13 b50 R1 crawl; −11 dB@4k floor (40-seed, provisional)"),
    # Re-pointed 2026-10-11 (ladder consistency programme step 5) onto the 1/T comb: 16-FSK R1 at
    # 8.33 baud behind the same L192 preamble, twice the old rate at a deeper floor
    # (`modem.split_baud.ROBUST_CRAWL_RUNGS[17]`, `docs/bench_results/rung17_repoint_2026-10-11.md`).
    OperatingPoint("robust-crawl-deep", "robust", 10.26, -18.1,
                   frozenset({"slow", "fast"}), robust_config=_robust(5, 96),
                   block_bits=96, fer_key="robust-crawl-deep", frame_airtime_s=17.724,
                   note="split-baud L192 + k9_r13 16-FSK R1 8.33-baud 1/T comb (re-pointed "
                        "2026-10-11 from 50-baud BFSK R3, 5.13 bps)"),
    # Re-pointed 2026-10-02 (owner gate) at P9's `pre-r18air-L384-m8-R2`: m=8 R2 at 7.09 baud
    # behind the same L384 preamble; -22.5 dB@4k at FER 0.062 (128 seeds, own acquisition),
    # 45.756 s key-down, 3.273 bps. modem/split_baud.ROBUST_CRAWL_RUNGS[18] has the evidence.
    OperatingPoint("robust-crawl-hold", "robust", 3.27, -22.7,
                   frozenset({"slow", "fast"}), robust_config=_robust(6, 96),
                   block_bits=96, fer_key="robust-crawl-hold", frame_airtime_s=45.756,
                   note="split-baud + k9_r13 m8 R2 7.09-baud payload (P9); −22.5 dB@4k floor "
                        "(128-seed passband-sim)"),
    # --- WS-P mid-ladder rung, appended 2026-09-22 (index 19). -------------------------- #
    # docs/bench_results/midladder_split_acq_2026-09-22.md, prd_midladder_split_acq_2026-09-22.md
    #
    # The crawl family's OWN L192 m=2 preamble -- bit-identical, asserted in
    # modem/tests/test_split_baud.py -- in front of a FASTER, 8-ARY payload. That preamble is
    # the only component in this project with `real-HF` evidence (12 frames bit-exact to
    # 8294 km, 2026-09-21), which is why it was kept and only the payload lightened.
    #
    # Measured: 56.68 bps at a -10.0 dB@4k floor on ccir_moderate, FER 0.070, OWN acquisition,
    # 128 seeds. 1943 Hz at -26 dB (857 Hz of US margin, and 705 Hz NARROWER than the coherent
    # family). PAPR 2.98 dB. 25.51 s key-down, 38.10 delivered bps per key-down = 5.80x rung 4.
    #
    # Why it exists: below 0 dB the ladder fell to rung 4's 15.4 bps, and VARA's real-world
    # 180-600 bps (third-party-measured) is its levels 3-4 at -10.9/-7.7 dB@4k -- i.e. the band
    # the incumbent actually works in is the band we served with 15 bps. This is 3.7x across
    # -6..-10 dB. It does NOT reach -11; rung 4 still owns that and below.
    #
    # Priced on its measured crawl-surface row (`fer_key` wired 2026-09-26, owner gate; FER 0.080
    # at the declared -11.0 on `ccir_moderate`, `docs/bench_results/crawl_fer_mid_rungs_2026-09-25.md`).
    # It shipped with `fer_key=None`, which priced it on floor alone and let it win bands it
    # should not.
    OperatingPoint("robust-mid-57bps", "robust", 56.51, -11.2,
                   frozenset({"slow", "fast"}), robust_config=_robust(7, 972),
                   block_bits=972, fer_key="robust-mid-57bps", frame_airtime_s=25.56,
                   note="WIRED 2026-09-26 on an owner gate. The row was measured 2026-09-25 and held back "
                        "for a day because pricing rung 7 makes it dominate rung 4 at every SNR, "
                        "and rung 4 is the only crawl rung that has crossed the ionosphere. Taken "
                        "because leaving it unpriced is not neutral: an unpriced rung wins on floor "
                        "alone, costing the 0..-10 dB band up to 3.5x its delivered rate, AND making "
                        "the session key a 25.56 s frame the receiver's capture span cannot hold "
                        "(measured: H6 session tests pass in 107.7 s wired, fail in 10.7 s unwired). "
                        "Rung 4 keeps its real-path evidence and its place in the ladder; what it "
                        "loses is the selection window. A4's 0.9 dB transmit deficit on rung 7 is "
                        "the open diagnosis that would narrow the on-air gap motivating the concern. "
                        "split-baud L192 m=2 preamble + k9_r13 payload_m=32 b34.188 R1, comb "
                        "on the 1/T grid with f0 snapped to whole cycles/symbol; -11.0 dB@4k "
                        "floor at FER 0.076 (512 seeds, ccir_moderate, own-acq, passband-sim); "
                        "1219.0 Hz at -26 dB (mean of 8 payload seeds x 20 frames, nperseg 8192); 25.56 s key-down, 38.0 delivered bps/key-down. "
                        "Re-pointed from payload_m=8 "
                        "(-10.0 dB) on 2026-09-22: M-ary is worth +1.01 dB at the SAME rate "
                        "(paired, p=4.9e-35), which puts 56.5 bps at rung 4's own floor"),
    # --- P6b, the mid-ladder hole. APPENDED 2026-09-23 on an explicit owner gate.
    #
    # Before these two the ladder had NOTHING between rung 3 (669.4 bps, floor +0.0) and
    # rung 7 (56.5, -11.0): an 11.8x rate cliff across 11 dB, and the band every real
    # path this campaign has flown actually lives in. Rung 7 owned the whole span alone,
    # so a +1 dB path and a -10 dB path got the same 56.5 bps.
    #
    # Bench: `mid_ladder_mary_2026-09-22.md`. FLOWN BEFORE THE GATE, 2026-09-23: both
    # decoded bit-exact at taiwan, 2068 km, 21.080 MHz, 41-51 W, in a session where rung
    # 16 measured the path at +1.1 dB@4k -- mid-200 ~3 dB above its floor, mid-100 ~8 dB
    # above its own, both as the bench predicted. `real-HF`.
    #
    # Both priced on measured crawl-surface rows since 2026-09-26 (owner gate), like rung 7; they
    # shipped with `fer_key=None` and were priced on floor alone until then.
    OperatingPoint("robust-mid-198bps", "robust", 198.37, -3.3,
                   frozenset({"slow", "fast"}), robust_config=_robust(8, 972),
                   block_bits=972, fer_key="robust-mid-198bps", frame_airtime_s=13.264,
                   note="split-baud L192 m=2 preamble + k9_r13 payload_m=8 b200.0 R1, "
                        "comb on the 1/T grid, f0 400 Hz snapped to whole cycles/symbol; "
                        "-2.0 dB@4k floor on ccir_moderate (passband-sim, own-acq); "
                        "13.26 s key-down. 3.5x rung 7 where each is the better choice. "
                        "Decoded bit-exact taiwan 2068 km 2026-09-23 (real-HF)"),
    OperatingPoint("robust-mid-99bps", "robust", 99.18, -7.2,
                   frozenset({"slow", "fast"}), robust_config=_robust(9, 972),
                   block_bits=972, fer_key="robust-mid-99bps", frame_airtime_s=18.164,
                   note="split-baud L192 m=2 preamble + k9_r13 payload_m=8 b100.0 R1, "
                        "comb on the 1/T grid, f0 300 Hz snapped to whole cycles/symbol; "
                        "-7.0 dB@4k floor on ccir_moderate (passband-sim, own-acq); "
                        "18.16 s key-down. 1.8x rung 7 across -3..-7 dB. "
                        "Decoded bit-exact taiwan 2068 km 2026-09-23 (real-HF)"),
    # --- BACKLOG P-mid: the coherent mid rung, APPENDED 2026-10-08 (owner mandate, overnight). -- #
    # docs/reference/prd_p_mid_coherent_low_rate_2026-10-08.md; evidence
    # docs/bench_results/p_mid_step0_2026-10-08.md, p_mid_cfo_wrap_2026-10-08.md.
    #
    # Rung 3's waveform unchanged (2000 Bd BPSK, preamble 120, 20 pilots per 48 data, k = 972,
    # the same receiver) with its code swapped for 5G NR LDPC base graph 2 shortened to k = 972
    # and rate-matched to 3888 bits: rate 1/4 (`fec.nr_ldpc`, code_rate "nr-1/4"). The baseline
    # copied is MIL-STD-188-110C App. D, which steps one BPSK serial-tone waveform down by code
    # rate alone (WF3 r1/3 600 bps, WF2 r1/4 300 bps), and the code is the incumbent's own short
    # low-rate LDPC. It fills the ladder's last cliff: rung 3 (669 bps) to rung 8 (198 bps).
    #
    # Priced on its own STATION-CHAIN row (`fer_key = None` -> `arq.fer_surface_chain`, like the
    # anchor), measured on the receiver that ships -- never on a genie surface, which is how the
    # reverted wide rungs below over-reached. It is NOT the anchor (`arq.phy.ANCHOR_RUNG`): it
    # extends data reach beneath rung 3, control stays where it was benched.
    OperatingPoint("turbo-bpsk-nr14-344bps", "turbo", 344.2, -3.0, frozenset({"slow"}),
                   # No long-delay DD fit since 2026-10-17 (R-eq-22, see DD_LONG_DELAY_6MS); the
                   # equalizer keeps the 6 ms span's half-window 14.
                   turbo_config=replace(_turbo("bpsk"), code_rate="nr-1/4", half_window=14),
                   note="coherent BPSK, 5G NR BG2 LDPC r1/4 at k=972; chain-priced. -3.0 dB@4k: "
                        "the ccir_moderate station-chain floor on the shipped receiver (FER 0.098 at "
                        "-3, 0.180 at -4; 256 blocks, own acquisition, passband-sim) -- on its gate, "
                        "so boundary-fragile like rung 5's. ccir_good floor -1 (one fade per "
                        "2.8 s frame at 0.1 Hz). 344.19 bps, 2.952 s frame, 5 frames per 15 s burst"),
    # Rung 11 (owner gate 2026-10-10, BACKLOG N4 lever (b)): rung v4-4's waveform, pilots and receiver
    # with its 802.11n n = 1944 code replaced by the same-construction QC-LDPC at 4x the length
    # (`"1/2@z324"`, n = 7776, k = 3888). Baseline copied: Mercury's DATAC17 / QAM16C2 fly
    # (15936, 9456) / (16200, 9720) codewords, MIL-STD-188-110's long interleaver -- every coherent
    # incumbent spans more than one fade per codeword. Through the station chain the FER <= 0.10
    # crossing moves -0.92 dB on `good` and -1.32 on `moderate` (`g1_chain_diversity_2026-10-10.md`);
    # in protosim on its own regime it delivers 1.35-1.98x faster from +2 to +8 dB@4k with no
    # scenario worse, where the 8x code failed (`g1_codeword_protosim_2026-10-10.md`). Rung v4-4 is
    # retired from selection in its favour (`arq.phy.RETIRED_FROM_SELECTION`). Chain-priced
    # (`fer_key = None` -> `arq.fer_surface_chain`), like rungs 3 and 10.
    OperatingPoint("turbo-good-qpsk-lift4x-1747bps", "turbo", 1746.6, 5.2, frozenset({"slow"}),
                   turbo_config=_long_delay_6ms(replace(_turbo_good("qpsk"), code_rate="1/2@z324")),
                   max_doppler_hz=GOOD_DOPPLER_HZ, block_bits=3888,
                   note="QPSK lean framing, 4x QC-LDPC (n=7776, k=3888), good channel; chain-priced. "
                        "Floor: the chain crossing on ccir_good, its own regime. 2.23 s frame"),
    # Rung 12 (owner gate 2026-10-11, BACKLOG N4): rung v4-5's waveform, dense pilots and receiver
    # (long-delay fit, +-20 window) with its code at 4x the length (`"1/2@z324"`, k = 3888), as rung
    # 23 is to rung v4-4. Through the station chain the `moderate` FER <= 0.10 crossing moves -2.32 dB
    # (`rung23_lift4x_2026-10-10.md`); priced as sessions on the faithful channel it is 1.10-1.74x
    # faster from +12 dB and never slower (`twins_protosim_2026-10-11.md`). Rung v4-5 is retired from
    # selection in its favour. Chain-priced, like rungs 3, 10 and 11.
    OperatingPoint("turbo-16qam-lift4x-2678bps", "turbo", 2677.7, 9.7, frozenset({"slow"}),
                   turbo_config=_long_delay_6ms(replace(_turbo("16qam"), half_window=20,
                                                    code_rate="1/2@z324")),
                   block_bits=3888,
                   note="coherent 16-QAM, dense pilots, 4x QC-LDPC (n=7776, k=3888), slow channel; "
                        "chain-priced; 2.32 dB below rung v4-5 on ccir_moderate"),
    # 25: rung v4-7's 4x-codeword twin (owner gate 2026-10-12, BACKLOG N4). Same waveform, dense pilots
    # and receiver as rung v4-7 with its code at 4x the length ("1/2@z324", k = 3888). On today's ladder
    # (measured floors) it delivered 1.10-1.73x rung v4-7's session goodput from +4 to +8 dB on
    # `moderate`, never below 0.99x (`twin7_confirm_2026-10-12.md`, 32 seeds, faithful channel).
    # Chain-priced like rungs 3, 10, 11 and 12; its floor is the measured crossing of its own row.
    OperatingPoint("turbo-qpsk-lift4x-1377bps", "turbo", 1376.8, 3.4, frozenset({"slow"}),
                   turbo_config=_long_delay_6ms(replace(_turbo("qpsk"), code_rate="1/2@z324"), half_window=14),
                   block_bits=3888,
                   note="coherent QPSK, dense pilots, 4x QC-LDPC (n=7776, k=3888), slow channel; "
                        "chain-priced; rung v4-7's 4x twin"),
    # --- Rung 14, the deep data rung, APPENDED 2026-10-14 (owner gate; BACKLOG P9). Rung 7's
    # 32-FSK at half the keying rate (`modem.split_baud.ROBUST_CRAWL_RUNGS[26]`): a 972-bit block
    # below rung 7, where rungs 4-6 carry one payload byte per 96-bit frame. Step 0 (`sim`,
    # `moderate`, DD retry): FER <= 0.10 from -15.27 dB@4k, 3.12 dB below rung 7, 20.7 bps of user
    # payload (`p9_deep_data_step0_2026-10-13.md`). Priced on its own crawl-surface rows (measured
    # 2026-10-14, all five channels); declared floor -14.4 = its measured `moderate` crossing (-14.43,
    # the shipped receiver, like every robust floor; the DD retry reaches deeper).
    OperatingPoint("robust-deep-28bps", "robust", 28.26, -14.4,
                   frozenset({"slow", "fast"}), robust_config=_robust(14, 972),
                   block_bits=972, fer_key="robust-deep-28bps", frame_airtime_s=42.762,
                   note="split-baud L192 m=2 preamble + k9_r13 payload_m=32 b17.094 R1, comb on the "
                        "1/T grid, f0 307.69 Hz (18 whole cycles/symbol); rung 7 at half baud; "
                        "42.76 s key-down; Step 0 floor -15.27 dB@4k with the DD retry (sim)"),
    # --- Rung 15, the 64-QAM top rung, APPENDED 2026-10-18 (owner gate: "land, calibrated only"; BACKLOG
    # T-qam). Rung 0's frame and receiver with 64-QAM and the 4x QC-LDPC r2/3 (k = 5184), 6750 bps,
    # Doppler-gated like rung 0, chain-priced on its 256-block station-chain rows. Its landing falsifier
    # passed under both ACK models with a 1 dB step-up margin (`top_rung_landing_2026-10-18.md`, `sim`).
    # Selectable only at a calibrated drive: at the default drive it splattered to 2910 Hz on the FTX-1F,
    # 2630-2640 Hz calibrated (`p_emit_ftx1f_2026-10-18.md`, `drive_calibration_landing_2026-10-18.md`).
    OperatingPoint("turbo-good-64qam-r23-lift4x-6750bps", "turbo", 6750.0, 23.7,
                   frozenset({"slow"}),
                   turbo_config=replace(_turbo_good("16qam", code_rate="3/4"), constellation="64qam",
                                        code_rate="2/3@z324", n_kept=None),
                   max_doppler_hz=GOOD_DOPPLER_HZ, goodput_only=True, block_bits=5184,
                   step_up_margin_db=1.0, needs_calibrated_drive=True, needs_calibrated_family=True,
                   note="64-QAM r2/3 4x QC-LDPC (n=7776, k=5184), lean pilots, good channel; chain-priced; "
                        "1 dB step-up margin; calibrated drive only"),
    # NOTE (2026-09-07): wide high-rate coherent rungs (16-QAM r4/5·5/6·7/8, k=1539/1620/1701)
    # were built here, appended at 19/20/21, and REVERTED after a station-chain seed sweep. As
    # priced by the current FER surface the goodput controller over-reached into them and the
    # session REGRESSED: at good / 0.1 Hz it delivered 6/6 seeds on rung 0 (r3/4) but only 2/6 at
    # +16 dB (r4/5) and 0/6 at +22 (r7/8), with 72–84-frame retransmit storms, where the no-wide
    # ladder delivered 6/6 at every SNR. The surface FER is optimistic for the thin-margin high
    # rates relative to the real chain (CFO + acquisition), and with the OLLA outer loop still
    # `known_dead` the controller cannot correct an optimistic pick. Do NOT re-add until the
    # surface is re-measured THROUGH the station chain and/or OLLA is wired. r7/8 additionally
    # carries a shallow AWGN error floor (`scripts/run_highrate_wide_rungs.py`). Full finding:
    # STATUS "Wide high-rate rungs — built, measured, reverted".
)


#: The turn layer (`prd_turn_layer_2026-11-09.md` §3.3, owner GO 2026-11-09; the default since the v8 flip): rung 4 keys
#: one slot-filling DATA block (448 bits, 43 B) instead of the 96-bit frame (5 B); rung 5's 560-bit block fired F2 on
#: `flutter`, so it keeps its frame. The airtime is the emitter's (`RungLink(r, message_len=k).frame_airtime_s`); every
#: other rung keeps its block and flies trains of it. The derived single-block geometry (W-slot, DECISIONS 2026-11-09)
#: was its alternative and is deleted.
TURN_LAYER_K = {4: 448}            # `arq.turn_layer.SINGLE_BLOCK_K`
TURN_LAYER_AIRTIME_S = {4: 29.676}
#: The block's own throughput (`SplitBaudLink(...).info_bps`) and floor, the FER <= 0.10 crossing of the row it is priced
#: on (`measured_floor`, programme B's rule). F2 measured the block 1.8 dB deeper on `moderate` (-13.7); the crawl-surface
#: harness every other robust row comes from, paired with its 96-bit arm on the same seeds, puts it at -12.2, within
#: 0.25 dB of the 96-bit frame there (`v8_flip_2026-11-11.md`), and the row now comes from that harness.
TURN_LAYER_INFO_BPS = {4: 16.37}
TURN_LAYER_FLOOR_DB = {4: -12.2}
# The new block's measured rows (`scripts/emit_turn_layer_rows.py`; rung 4 from the crawl-surface harness) join the crawl surface under their own key, so the
# selector and protosim price rung 4 on what the 448-bit block does, not on the 96-bit frame's row.
from .fer_surface_crawl import FER_SURFACE as _CRAWL_SURFACE  # noqa: E402
from .fer_surface_turn_layer import FER_SURFACE as _TURN_LAYER_ROWS  # noqa: E402

_CRAWL_SURFACE.update(_TURN_LAYER_ROWS)
TURN_LAYER_FER_KEY = {4: "turn-layer-r4-448"}
DEFAULT_LADDER = tuple(
    replace(p, robust_config=_robust(i, TURN_LAYER_K[i]), block_bits=TURN_LAYER_K[i],
            frame_airtime_s=TURN_LAYER_AIRTIME_S[i], info_bps=TURN_LAYER_INFO_BPS[i],
            snr_floor_db=TURN_LAYER_FLOOR_DB[i],
            fer_key=TURN_LAYER_FER_KEY.get(i, p.fer_key)) if i in TURN_LAYER_K else p
    for i, p in enumerate(DEFAULT_LADDER))

#: The v4 ``rate_idx`` of each rung, for reading data recorded before the v5 renumbering (W-v5 B2, owner
#: 2026-10-21): bench records, corpus manifests and measurement files such as ``results/cpu_budget.json`` keep the
#: index they were taken under. ``V4_RATE_IDX[v5_index] == v4_index``; the retired v4 rungs 1/2/4/5/7 and the
#: reserved 9-15 have no v5 index.
V4_RATE_IDX: dict[int, int] = {0: 0, 1: 3, 2: 6, 3: 8, 4: 16, 5: 17, 6: 18, 7: 19, 8: 20, 9: 21, 10: 22, 11: 23,
                               12: 24, 13: 25, 14: 26, 15: 27}


def _channel_for(doppler_hz: float | None) -> str | None:
    """Which measured channel curve applies at this Doppler, or ``None`` if none does.

    Returns ``None`` when the Doppler is unknown or faster than anything swept. Extrapolating
    a fading curve past its measured range is a guess, and this ladder's tabulated floors were
    already too optimistic once for a related reason — they were read off N=16 runs, where a
    rung sitting at FER 0.05 shows zero errors nearly half the time. So an unmeasured path
    falls back to the error-free rule and its Doppler gate rather than to an extrapolation.

    A non-finite Doppler (NaN/inf) is UNKNOWN, so it maps to ``None`` — the fail-closed
    default (review 2026-08-29, 1.10-defensive), so no NaN estimate can select the
    ``_channel_for(NaN)``="moderate" curve for goodput pricing or outer-loop feedback.
    """
    if doppler_hz is None or not math.isfinite(doppler_hz) \
            or doppler_hz > _SURFACE_MAX_DOPPLER_HZ:
        return None
    return "good" if doppler_hz <= _GOOD_MAX_DOPPLER_HZ else "moderate"


def _is_crawl_curve(point: OperatingPoint) -> bool:
    """Is this point priced on the crawl surface (:mod:`arq.fer_surface_crawl`)?"""
    return point.fer_key is not None and point.fer_key in CRAWL_FER_SURFACE


def _crawl_channel_for(doppler_hz: float | None) -> str | None:
    """Which crawl-surface channel applies at this Doppler.

    A known Doppler picks the harder of the two measured channels it falls between, exactly as
    :func:`_channel_for` does, over the crawl survey's wider range (to 10 Hz, `flutter`); faster
    than that is unmeasured and returns ``None``, so the rung falls back to its floor rule.

    An UNKNOWN (``None`` or non-finite) Doppler prices on ``moderate``, where the coherent
    rungs instead fall back to their floors. The difference is not a relaxation. The coherent
    fallback is to the floor rule, and for the crawl rungs that rule is itself a single point off
    the ``moderate`` curve (the declared floors were measured there, prd_robust_mode.md §5.1), so
    pricing on that curve keeps the channel assumption and replaces only the point + margin with
    the curve. It is also the case that matters: the Doppler tracker is fed by coherent decodes,
    so a crawl-only session never has a measured Doppler. On a faster path than ``moderate`` the
    outer loop (:meth:`RateController.observe`) is the correction, as it is for any surface
    mispredict.
    """
    if doppler_hz is None or not math.isfinite(doppler_hz):
        return _CRAWL_UNKNOWN_DOPPLER_CHANNEL
    if doppler_hz > _CRAWL_SURFACE_MAX_DOPPLER_HZ:
        return None
    if doppler_hz <= _GOOD_MAX_DOPPLER_HZ:
        return "good"
    if doppler_hz <= _SURFACE_MAX_DOPPLER_HZ:
        return "moderate"
    return "poor" if doppler_hz <= _POOR_MAX_DOPPLER_HZ else "flutter"


def _curve_channel(point: OperatingPoint, doppler_hz: float | None) -> str | None:
    """The measured channel curve ``point`` is priced on at this Doppler, or ``None``.

    One dispatch, so the crawl rungs plug into every consumer (eligibility, ranking, the outer
    loop) without a branch of their own: a coherent point resolves through :func:`_channel_for`
    unchanged, a crawl point through :func:`_crawl_channel_for`.
    """
    return _crawl_channel_for(doppler_hz) if _is_crawl_curve(point) else _channel_for(doppler_hz)


def _interp(curve, grid, snr4k_db: float) -> float:
    if snr4k_db <= grid[0]:
        return float(curve[0])
    if snr4k_db >= grid[-1]:
        return float(curve[-1])
    for i in range(1, len(grid)):
        if snr4k_db <= grid[i]:
            lo, hi = grid[i - 1], grid[i]
            t = (snr4k_db - lo) / (hi - lo)
            return float(curve[i - 1] + t * (curve[i] - curve[i - 1]))
    return float(curve[-1])


def _chain_row(point: OperatingPoint, channel: str | None, surface: str):
    """The chain-surface row that prices ``point`` under ``surface``, or ``None``.

    Only coherent points (``mode == "turbo"``) are ever re-priced; under ``"shipped+rung8"``
    only the one coherent point with no ``fer_key`` (the anchor) is.
    """
    if surface == "shipped" or point.mode != "turbo" or channel is None:
        return None
    if surface not in SELECTOR_SURFACES:
        raise ValueError(f"selector_surface must be one of {SELECTOR_SURFACES}, got {surface!r}")
    if surface == "shipped+rung8" and point.fer_key is not None:
        return None
    curve = FER_SURFACE_CHAIN.get(point.name, {}).get(channel)
    if not curve or any(v is None for v in curve):
        return None
    return curve


def _coherent_grid_bottom(point: OperatingPoint, channel: str | None, surface: str) -> float:
    """Lowest SNR at which ``point``'s coherent row is MEASURED under ``surface``."""
    if _chain_row(point, channel, surface) is not None:
        return CHAIN_SNR_GRID_DB[0]
    return SNR_GRID_DB[0]


#: The one floor criterion (G1's, restated 2026-10-10): sustained FER <= 0.10.
FLOOR_FER = 0.10


def fer_crossing_db(grid, row, target: float = FLOOR_FER) -> tuple[float | None, str]:
    """Sustained FER <= ``target`` crossing of one measured row, log-interpolated.

    Returns ``(snr_db, censor)``: censor is ``""`` for an interior crossing, ``"<="`` when the
    whole measured curve is already under target (the crossing is at or below the grid bottom),
    and ``"never"`` (snr ``None``) when the top grid point is still above it. The one
    implementation: G1 scoring, the scorecard and :func:`measured_floor` all read it.
    """
    if row is None:
        return None, "n/a"
    pts = sorted((float(x), float(f)) for x, f in zip(grid, row) if f is not None)
    if not pts or pts[-1][1] > target:
        return None, "never"
    j = len(pts) - 1
    while j > 0 and pts[j - 1][1] <= target:
        j -= 1
    if j == 0:
        return pts[0][0], "<="
    (s0, f0), (s1, f1) = pts[j - 1], pts[j]
    lf0, lf1, lt = math.log10(f0), math.log10(max(f1, 1e-4)), math.log10(target)
    frac = (lf0 - lt) / (lf0 - lf1) if lf0 != lf1 else 1.0
    return s0 + frac * (s1 - s0), ""


def own_regime(point: OperatingPoint) -> str:
    """The fading regime a rung is scored on (G1, restated 2026-10-10): `good` for the calm,
    Doppler-gated rungs, `moderate` for every other."""
    return "good" if point.max_doppler_hz is not None else "moderate"


def measured_floor(point: OperatingPoint) -> tuple[float | None, str]:
    """A rung's measured floor: :func:`fer_crossing_db` of the row the selector prices it on
    (station chain for a coherent rung, the crawl surface for a robust one), on its own regime.

    ``snr_floor_db`` on every rung IS this number to 0.1 dB, or at or below it where the measured
    row is censored at the grid bottom (``test_every_declared_floor_is_the_measured_crossing``):
    one number per rung (ladder consistency programme B, 2026-10-11).
    """
    ch = own_regime(point)
    if point.mode == "robust":
        return fer_crossing_db(CRAWL_SNR_GRID_DB, CRAWL_FER_SURFACE.get(point.fer_key, {}).get(ch))
    if point.mode == "turbo":
        return fer_crossing_db(CHAIN_SNR_GRID_DB, FER_SURFACE_CHAIN.get(point.name, {}).get(ch))
    return None, "n/a"


def expected_fer(point: OperatingPoint, snr4k_db: float, channel: str | None,
                 surface: str = DEFAULT_SELECTOR_SURFACE) -> float | None:
    """Measured FER of ``point`` at this SNR, linearly interpolated. ``None`` if unmeasured.

    Clamped to the nearest measured end outside the swept range rather than extrapolated:
    below the range a rung is failing anyway, and above it the curve has flattened into its
    error floor, which is exactly the regime where an extrapolated tail would invent a
    reliability the measurement never showed.

    A crawl point reads :mod:`arq.fer_surface_crawl` on its own grid, which reaches down to FER
    1.0 for every rung, so its bottom clamp is measured too.

    ``surface`` (:data:`SELECTOR_SURFACES`) swaps the coherent rows for the station-chain rows.
    It defaults to :data:`DEFAULT_SELECTOR_SURFACE`, so a caller that names no surface reads what
    the selector prices on -- since owner gate 4 (2026-09-28) that includes rung 3's chain row.
    ``"shipped"`` is byte-identical to the function before the option existed.
    """
    chain = _chain_row(point, channel, surface)
    if chain is not None:
        return _interp(chain, CHAIN_SNR_GRID_DB, snr4k_db)
    if _is_crawl_curve(point):
        if channel not in CRAWL_CHANNELS:
            return None
        curve = CRAWL_FER_SURFACE[point.fer_key].get(channel)
        if not curve or any(v is None for v in curve):
            return None
        return _interp(curve, CRAWL_SNR_GRID_DB, snr4k_db)
    if point.fer_key is None or channel not in CHANNELS:
        return None
    curve = FER_SURFACE.get(point.fer_key, {}).get(channel)
    if not curve or any(v is None for v in curve):
        return None
    return _interp(curve, SNR_GRID_DB, snr4k_db)


#: The split-baud in-burst estimator's measured REPORTING CEILING on ``ccir_moderate`` (1 ms
#: two-path), dB@4k, by rung NAME (``estimator_bias_2026-09-23.md``, 24 frames/point, `sim`;
#: mechanism ``c3_estimator_ceiling_is_isi_2026-09-25.md``: an echo puts signal energy where the
#: estimator looks for noise, so it reports signal-to-(noise+ISI)). Used by protosim's
#: ``isi_ceiling`` model and by :attr:`RateController.ceiling_upshift_db` (C3, owner gate).
#: Coherent rungs are absent: measured unbiased (<= 0.3 dB of realised SNR).
ESTIMATOR_CEILING_DB: dict[str, float] = {
    "robust-crawl-establish": 10.7,
    "robust-crawl-deep": 9.6,
    "robust-crawl-hold": 16.3,
    "robust-mid-57bps": 16.7,
    "robust-mid-198bps": 6.7,
    "robust-mid-99bps": 13.8,
}


@dataclass
class RateController:
    """Selects the operating point for a measured SNR, with hysteresis.

    Parameters
    ----------
    ladder:
        The operating points to choose among (default :data:`DEFAULT_LADDER`).
    margin_db:
        Required headroom above a point's floor to consider it usable
        (``snr >= floor + margin``). Covers estimation error and fading realization.
    up_hysteresis_db:
        Extra headroom demanded before stepping *up*: the link predicts the peer's rung from its
        own measurement taken this much worse (`AdaptiveLink`), so a rung boundary does not
        oscillate. Stepping *down* has no extra barrier.
    criterion:
        How to choose among the eligible points.

        ``"error_free"`` (the default, and what this ladder shipped with) takes the fastest
        point whose measured error-free floor the channel clears. It is a guarantee, and the
        cost of a guarantee is throughput: it cannot select a rung that fails a few percent
        of the time, however much that rung delivers.

        ``"goodput"`` takes the point with the highest **expected delivered goodput** —
        ``rate x (1 - FER)`` priced through the real burst structure — read off the measured
        FER surface (:mod:`arq.fer_surface`). Every incumbent gear-shifts on delivery rather
        than on a guarantee (PACTOR speed levels, VARA ACK2/ACK3, Mercury's outer loop:
        `docs/reference/prior_art_arq.md`); the improvement here is starting from a measured surface
        instead of probing to find one.

        Measured against the ladder as it ships, over 256 blocks per point: 1.18-1.65x on
        `moderate` across +4..+14 dB, and 1.21-1.37x on `good` across +10..+26 dB, with
        retransmissions charged full airtime and no Chase combining, so both are lower
        bounds (`scripts/run_goodput_selection_campaign.py`).

        The gain does **not** come from re-ranking the rungs the ladder already had — that
        is worth 1.00x above +14 dB. It comes from admitting rungs the error-free criterion
        structurally cannot: `turbo-good-16qam-r34-5554bps`, which never reaches FER 0 at
        any SNR, and the lean rungs on `moderate`, which the Doppler gate excludes for
        precisely the same reason. Which is the point: **the Doppler gate is the error-free
        criterion wearing a different hat**, so under ``"goodput"`` it is not applied to a
        point whose curve was measured on the path in question. A rung that cannot hold
        there does not need a gate — it scores badly on its own measured numbers.
    burst_frames:
        Frames per key-down assumed when pricing a rung. It matters: the fixed per-turn cost
        (two preambles, two turnarounds) is a larger share of a fast rung's shorter cycle, so
        the break-even FER for an aggressive rung improves with burst size. The default
        matches ``arq.turn.TurnConfig.max_burst_frames``.
    cost:
        The airtime model used for that pricing (:class:`arq.airtime.CostModel`) — the same
        one the link and the simulator charge.
    pricing:
        What the goodput numerator counts (:data:`arq.airtime.PRICINGS`). ``"block"`` — the
        default, and the only value anything shipped constructs — counts the PHY block's
        ``k`` information bits, as every published goodput figure does. ``"payload"`` counts
        the bytes a session actually delivers from a block: ``k`` less the 88-bit v4
        header + CRC, rounded to whole bytes. The two rankings differ only where block
        sizes differ, and the one place they differ materially is the crawl family: a k=96
        frame carries ONE payload byte (8.3% of its block) where a k=972 frame carries 110
        (90.5%), so under ``"payload"`` rungs 4/5/6 price 12x lower against 19/20/21 and
        the coherent family. Built DEFAULT-OFF and measured before any gate (backlog P2,
        `docs/bench_results/payload_bit_pricing_2026-09-27.md`); the measured consequence
        is that rung 4 loses the −14.1…−13.4 dB window
        `test_rung_16_still_owns_a_window_after_rung_19_was_priced` pins, so flipping this
        is an owner decision about that rung's real-path evidence, not a numerical fix.
    olla_step_db, olla_max_offset_db, olla_target_fer, olla_leak:
        Outer-loop link adaptation — see :meth:`observe`. ``olla_step_db`` is the correction
        applied per acknowledged frame, ``olla_max_offset_db`` bounds the accumulated
        correction so a pathological path cannot walk the link off the ladder, and
        ``olla_target_fer`` is the equilibrium error rate used only for rungs that have no
        measured FER curve to converge onto.

        ``olla_leak`` pulls the offset back toward zero a little on every update, and it is
        there for a specific reason. Above its waterfall a rung's FER curve **flattens into an
        error floor**, and on a flat stretch the offset is not identifiable at all: every
        offset in a wide band predicts the same error rate, so the loop satisfies its own
        equilibrium everywhere and random-walks. The walk is harmless for *selection* — the
        prediction still matches what is observed — but it lets a meaningless number grow
        until it is large enough to move the rung for no reason. The leak makes the resting
        point zero wherever the data cannot say otherwise, while a curve with real slope
        drives hard enough to hold its correction against it. (Weighting the leak *down* on
        sloped curves to remove its small steady-state bias was tried and reverted: the pull
        toward zero is also what damps the offset's random walk, so gating it by slope trades a
        bias for more variance and loses on both the flap and the prediction — see devlog.)
    hardware_class:
        The analogue path this station actually has — ``"any"`` (a $3 USB codec, the
        default and the conservative assumption) or ``"clean"`` (a low-phase-noise
        path). Points needing more than we have are never selected; see
        :attr:`OperatingPoint.hardware_class` for the measurement behind it.
    """

    ladder: tuple[OperatingPoint, ...] = DEFAULT_LADDER
    margin_db: float = 1.0
    up_hysteresis_db: float = 1.0
    hardware_class: str = "any"
    criterion: str = "error_free"
    burst_frames: int = 16
    cost: CostModel = field(default_factory=CostModel)
    pricing: str = "block"
    olla_step_db: float = 0.5
    olla_max_offset_db: float = 10.0
    #: C1 S2 -- consecutive silent in-session windows before the sender JUMPS to the
    #: shallowest robust rung instead of continuing to step toward it. 3 is measured, not
    #: chosen: across 96 clean sessions the DATA sender's longest run of consecutive silent
    #: windows is 1 and the receiver reaches 2 twice, so 1 fires on 12-34% of clean sessions
    #: and 3 fires on none, with one run of margin
    #: (`docs/bench_results/protosim_rung_dependent_loss_2026-09-25.md` section 4).
    #: Why a jump and not a walk: `observe_silence` moves 0.5 dB per window against a
    #: 7-window give-up budget, so 3.5 dB is the whole authority a walk has, against an
    #: 11.0 dB gap from the anchor's floor to rung 4/7 -- it cannot arrive in time at any N
    #: (`docs/bench_results/c1_the_descent_budget_2026-09-25.md`).
    #: **ENABLED at 3 on an owner gate 2026-09-26.** 0 disables entirely. Non-zero is the trigger: that many
    #: consecutive silent in-session windows before the sender stops stepping and JUMPS to a
    #: deeper robust rung (C1 S2).
    #:
    #: Why it ships off. N = 3 is measured safe on the CLEAN trio, where the longest run of
    #: consecutive silent windows is 1. It is NOT safe on a deep robust session: `static-15-robust`
    #: produces runs of 3 (x6), 4 (x2), 5 (x2) and 7 (x1) while delivering perfectly well, because
    #: a slow lossy rung is silent sometimes by construction. Measured cost of firing there: a
    #: robust-only session at -17 dB goes from 34 key-downs to 44, a 29% regression on a link that
    #: was working. And no value of N fixes it -- the give-up budget is 7 windows, deep sessions
    #: reach runs of 7, so any N that does not false-fire there also never fires at all.
    #:
    #: That makes N, the step and `max_burst_retries` a single coupled decision rather than three
    #: knobs, which is the owner gate. With it enabled at 3 and `fade_fallback_extra_windows = 4`
    #: the model-free C1 arm goes 0/16 -> 16/16 complete
    #: (`docs/bench_results/c1_s2_implemented_2026-09-25.md`).
    fade_fallback_after_silent_windows: int = 3
    #: The same walk's trigger for the end that still hears (`AdaptiveLink.observe_unanswered`,
    #: `prd_data_unit_2026-10-11.md` §6.10): DATA bursts in a row the peer answered with nothing,
    #: silence included. 5, from a sweep of 3 / 4 / 5 against the PRD's falsifier (`sim`, protosim
    #: 16 seeds): 3 and 4 dropped the one-way fade to 0 dB into the robust family where the
    #: report was still descending to rung 10 (0.89x / 0.90x of the switch arm); 5 holds it
    #: (0.98x), and every stream liveness run outside the blackout completes at all three.
    #: 0 disables it.
    fade_fallback_after_unanswered_bursts: int = 5
    #: C1 S2, the other half of the coupled parameter. Each fallback STEP is a new hypothesis
    #: -- a different rung, not a repeat of a dead one -- but the give-up budget does not know
    #: that and counts it like any silent window. Measured: with the walk at 3 windows per step
    #: and `max_burst_retries = 6`, a session reaches only the SECOND robust rung before dying
    #: at its seventh silent window, so the descent arrives one rung short of the one that would
    #: have carried the channel. This grants that many extra windows each time the fallback rung
    #: actually CHANGES, bounded by the robust family being finite (six members).
    #: DEFAULT 0 = today's behaviour exactly; raising it is an owner gate, because it decides
    #: how much airtime a station may spend on a channel that may simply be gone.
    fade_fallback_extra_windows: int = 4
    #: Which measured rows price the coherent rungs -- :data:`SELECTOR_SURFACES`. Defaults to
    #: :data:`DEFAULT_SELECTOR_SURFACE` (``"shipped+rung8"``, owner gate 4 of 2026-09-28: rung 3
    #: on its station-chain row). ``"shipped"`` (the pricing before that gate) and ``"chain"`` are
    #: measurement arms and constructed by nothing shipped. Note the selector reads a coherent
    #: row only when the Doppler is KNOWN (:func:`_channel_for`); with it unknown every value here
    #: is inert.
    selector_surface: str = DEFAULT_SELECTOR_SURFACE
    #: C-disp (owner decision 2026-10-10, conditional on protosim): ``False`` drops the
    #: Doppler gate on the calm, lean-pilot rungs (``max_doppler_hz``), as Mercury selects on
    #: SNR + OLLA + backlog alone -- delivery feedback then steps down off a path a rung cannot
    #: hold. Through the station chain Doppler to 5 Hz costs rungs v4-4/3/10 nothing while delay
    #: spread floors rung v4-4 (`coherent_dispersion_sweep_2026-10-09.md`). ``True`` (today) keeps it.
    doppler_gate: bool = True
    #: This station keys at a calibrated drive (`--calibrate-drive` picked one, or `--tx-peak` is set):
    #: only then are `needs_calibrated_drive` points eligible for what IT keys. `AdaptiveLink` passes
    #: the transmitter's drive per direction (`CAP_CALIBRATED_DRIVE`). Off in every simulator by default.
    drive_calibrated: bool = False
    #: This station keys its coherent family at a calibrated drive (A13 Step 2, CONNECT bit 3): only then are
    #: `needs_calibrated_family` points (rungs 0 and 15) eligible for what IT keys. True in every simulator by default;
    #: the station clears it in limp mode.
    family_calibrated: bool = True
    olla_target_fer: float = 0.10
    olla_leak: float = 0.004
    #: C3 remedy candidate (``c3_session_cost_2026-10-04.md``, OWNER GATE -- 0 = disabled =
    #: today's behaviour). A delivered frame on a robust rung whose REPORTED SNR is within this
    #: many dB of that rung's measured estimator ceiling (:data:`ESTIMATOR_CEILING_DB`) steps the
    #: offset UP even where the FER curve is flat: near its ceiling the report is a lower bound,
    #: so a clean decode is evidence of headroom the estimator cannot show. The incumbents'
    #: answer to the same situation is a delivery-driven upshift (VARA ``ACK2``, PACTOR CS4/CS5);
    #: this is that, confined to the one place the estimate is known to saturate. A failure still
    #: backs off as before, so an over-reach costs one frame.
    ceiling_upshift_db: float = 0.0
    snr_offset_db: float = field(default=0.0, init=False)
    _last: tuple[float, bool, float | None] | None = field(default=None, init=False)
    # The point the last selection actually landed on, whichever entry point made it. It is
    # the outer loop's *enabler*: :meth:`observe` needs a rung to price the prediction against,
    # and until 2026-09-06 it read the stateful selector's `current` (deleted 2026-12-07 with that selector),
    # which :meth:`select_stateless` never set — so a station that selects statelessly (the whole
    # `AdaptiveLink` path) could call `observe` forever and the offset never moved (review 2026-09-05 R8 r1).
    # Known cost, recorded rather than fixed: `AdaptiveLink` reads `tx_rung`/`rx_rung` as
    # properties (`arq/link.py:341`), each read calls `select_stateless`, so this is overwritten
    # by bookkeeping between a transmission and its acknowledgement. Any caller wiring
    # `observe` on the live path must pin the point it is reporting on — P3 3.1's problem, and
    # the reason this batch wires the enabler and not the control law.
    _last_point: OperatingPoint | None = field(default=None, init=False)

    # Analogue-path classes, ordered by how demanding they are. A point is eligible only
    # when the hardware we actually have is at least as good as the point requires.
    _HW_RANK = {"any": 0, "clean": 1}

    def __post_init__(self) -> None:
        if self.pricing not in PRICINGS:
            raise ValueError(f"pricing must be one of {PRICINGS}, got {self.pricing!r}")
        if self.selector_surface not in SELECTOR_SURFACES:
            raise ValueError(f"selector_surface must be one of {SELECTOR_SURFACES}, "
                             f"got {self.selector_surface!r}")

    def _fer(self, p: OperatingPoint, snr4k_db: float, channel: str | None) -> float | None:
        """:func:`expected_fer` on this controller's :attr:`selector_surface`."""
        return expected_fer(p, snr4k_db, channel, self.selector_surface)

    def _hardware_ok(self, p: OperatingPoint) -> bool:
        """Is our analogue path good enough for this point? See OperatingPoint.hardware_class."""
        have = self._HW_RANK.get(self.hardware_class, 0)
        need = self._HW_RANK.get(p.hardware_class, 0)
        return need <= have

    def _regime_doppler_ok(self, p: OperatingPoint, fast_fading: bool,
                           doppler_hz: float | None) -> bool:
        regime = "fast" if fast_fading else "slow"
        if regime not in p.regimes:
            return False
        if not self._hardware_ok(p):
            return False
        # A point with no error-free floor is invisible to the error-free criterion — there is
        # no SNR at which it is safe, so `snr_floor_db` on it is not a promise to honour.
        if p.goodput_only and self.criterion != "goodput":
            return False
        # Fail-closed on a non-finite Doppler (review 2026-08-29, 1.10-defensive): a NaN/inf
        # estimate is UNKNOWN, not "below the cap". Left unguarded, `NaN > cap` is False, so the
        # gate below would slip open and the goodput bypass would price the rung on the
        # `_channel_for(NaN)`="moderate" curve — either path admitting an aggressive rung on a
        # path we cannot characterise. Treat it exactly like an unknown (None) estimate so the
        # Doppler-gated rungs stay locked. The estimator side gets its own guard (another brief);
        # this is the backstop in the selector.
        if doppler_hz is not None and not math.isfinite(doppler_hz):
            doppler_hz = None
        # A Doppler-gated (good-channel) rung needs a *known* Doppler at/below its cap;
        # unknown Doppler => not eligible (conservative: don't risk the aggressive rung).
        # Under the goodput criterion the gate is redundant *where we measured the rung on
        # this path*: it exists to keep a rung off a channel it cannot hold error-free, and
        # a measured FER curve says that directly and more precisely. Off a measured path the
        # gate still applies — see `_channel_for`.
        if p.max_doppler_hz is not None and self.doppler_gate:
            if self.criterion == "goodput" and _curve_channel(p, doppler_hz) is not None \
                    and self._fer(p, 0.0, _curve_channel(p, doppler_hz)) is not None:
                return True
            if doppler_hz is None or doppler_hz > p.max_doppler_hz:
                return False
        return True

    def goodput_bps(self, p: OperatingPoint, snr4k_db: float, channel: str | None) -> float:
        """Expected delivered bps of one point, priced through the real burst structure.

        Falls back to the point's error-free floor where no curve was measured (the floor
        rungs, and BPSK): treat it as perfect above its floor and useless below, which is
        exactly what the error-free criterion already assumes about it.

        The AIRTIME is always the block's (a frame occupies its whole ``k``-bit block on the
        air whatever it carries); only the numerator follows :attr:`pricing`. Under the
        default ``"block"`` this is byte-identical to the pricing the ladder shipped with.
        """
        fer = self._fer(p, snr4k_db, channel)
        if fer is None:
            fer = 0.0 if snr4k_db >= p.snr_floor_db + self.margin_db else 1.0
        k = p.block_bits or self.cost.k
        train = self._train(p)
        if train is not None:
            # A robust rung that keys a train under the turn layer is priced on its full turn (step 3, 2k).
            got = self.cost.train_goodput_bps(train[1], train[0], fer, k, ack_airtime_s=p.frame_airtime_s)
        elif p.frame_airtime_s is not None:
            got = self.cost.keydown_goodput_bps(p.frame_airtime_s, fer, k)
        else:
            # Owner gate 5 (2026-09-28): a lost end-of-turn frame or ACK resends the WHOLE
            # burst: selective repeat's (1 - fer) goodput is further multiplied by (1 - fer)**2.
            got = self.cost.turn_goodput_bps(p.info_bps, self.burst_frames, fer, k)
        if self.pricing == "block":
            return got
        return got * priced_bits(k, self.pricing) / k

    def _train(self, p: OperatingPoint) -> tuple[int, float] | None:
        """``(N_max, full-turn key-down s)`` of a robust rung that keys a train under the turn layer, else ``None``."""
        if p.frame_airtime_s is None or getattr(p, "mode", None) != "robust":
            return None
        rung = next((i for i, q in enumerate(DEFAULT_LADDER) if q.name == p.name), None)
        if rung is None:
            return None
        from .turn_layer import full_turn_s, n_max  # noqa: PLC0415
        n = n_max(rung)
        turn = full_turn_s(rung) if n and n > 1 else None
        return (int(n), float(turn)) if turn else None

    def _priced_on_curve(self, p: OperatingPoint, doppler_hz: float | None,
                         snr4k_db: float) -> bool:
        """Is this point priced from a measured FER curve on the path we are actually on?

        The curve-priced bypass (skip the error-free floor test — a channel a rung cannot
        hold shows up as FER~=1 and scores last on its own numbers) is only valid *inside the
        swept SNR grid*. Below ``SNR_GRID_DB[0]`` (+4 dB) :func:`expected_fer` clamps to the
        grid-bottom value, so an all-zero FER row (e.g. ``wide-qpsk-r12``) reads FER 0.0 at any
        SNR — pricing a lean rung error-free at −5/−10 dB and never letting BPSK be the argmax
        (review 2026-08-29 T6). Below the grid the surface is UNKNOWN, so a curve-priced rung
        must fall back to the error-free floor test like everyone else; the bypass applies only
        inside the grid. Above ``SNR_GRID_DB[-1]`` the clamp is honest (the curve has flattened
        into its measured error floor), so the bypass still holds there.
        """
        if self.criterion != "goodput":
            return False
        channel = _curve_channel(p, doppler_hz)
        if channel is None or self._fer(p, 0.0, channel) is None:
            return False
        # The crawl grid is measured down to FER 1.0 on every rung, so its bottom clamp is a
        # measurement and the bypass holds at any SNR; the coherent grid's is not (T6 above).
        # A chain row (`selector_surface` != "shipped") is measured from -2 dB, so its bottom is
        # lower; `_coherent_grid_bottom` is SNR_GRID_DB[0] for every shipped row.
        return _is_crawl_curve(p) or snr4k_db >= _coherent_grid_bottom(
            p, channel, self.selector_surface)

    def _eligible(self, snr4k_db: float, fast_fading: bool,
                  doppler_hz: float | None = None, extra_db: float = 0.0,
                  drive_calibrated: bool | None = None, family_calibrated: bool | None = None):
        """Points this station may select right now.

        The ``snr >= floor + margin`` test **is** the error-free criterion, so applying it
        before a goodput ranking would re-impose the very rule the goodput criterion exists to
        replace — and it did, in the first version of this: at +12 dB on a good path it
        excluded the 16-QAM rung delivering 2697 bps and left 8-PSK delivering 2251, because
        the faster rung's tabulated floor sits 1 dB higher. A point priced on a measured curve
        needs no floor test: a channel it cannot hold shows up as a FER near 1 and scores last
        on its own numbers. Points with no curve keep the floor rule, having no other pricing.

        One exclusion, crawl curves only: a crawl rung whose measured FER here is 1.0 is not
        eligible. The crawl grid reaches FER 1.0 on every rung, so below every rung's waterfall
        they would all score zero and the argmax would return the FASTEST; excluding them sends
        that SNR to the most-robust fallback, as the floor rule did. (The coherent curves start
        at +4 dB, where the floor-priced anchor is always eligible and scores above zero.)
        """
        calibrated = self.drive_calibrated if drive_calibrated is None else bool(drive_calibrated)
        family = self.family_calibrated if family_calibrated is None else bool(family_calibrated)
        return [
            p for p in self.ladder
            if self._regime_doppler_ok(p, fast_fading, doppler_hz)
            and (self._priced_on_curve(p, doppler_hz, snr4k_db)
                 or snr4k_db >= p.snr_floor_db + self.margin_db + extra_db)
            and not self._measured_dead(p, doppler_hz, snr4k_db)
            and (not p.needs_calibrated_drive or calibrated)
            and (not p.needs_calibrated_family or family)
            and not self._below_step_up_margin(p, doppler_hz, snr4k_db)
        ]

    def _below_step_up_margin(self, p: OperatingPoint, doppler_hz: float | None,
                              snr4k_db: float) -> bool:
        """True where ``p`` has a step-up margin and its own row reads FER > FLOOR_FER at the measured SNR
        minus that margin, or no row applies (T-qam step 4: 1 dB on rung 15 removed every protosim loss)."""
        if p.step_up_margin_db <= 0.0:
            return False
        ch = _channel_for(doppler_hz)
        f = expected_fer(p, snr4k_db - p.step_up_margin_db, ch) if ch is not None else None
        return f is None or f > FLOOR_FER

    def _measured_dead(self, p: OperatingPoint, doppler_hz: float | None,
                       snr4k_db: float) -> bool:
        """A curve-priced crawl rung measured at FER 1.0 at this SNR. See :meth:`_eligible`."""
        if not (_is_crawl_curve(p) and self._priced_on_curve(p, doppler_hz, snr4k_db)):
            return False
        fer = self._fer(p, snr4k_db, _curve_channel(p, doppler_hz))
        return fer is not None and fer >= 1.0

    def _rank(self, snr4k_db: float, doppler_hz: float | None):
        """The key that orders eligible points under the active criterion.

        Under ``error_free`` that is raw throughput, because eligibility has already applied
        the guarantee. Under ``goodput`` it is expected delivered bps, which is where a rung
        failing a tenth of the time can outrank a clean slower one.
        """
        if self.criterion != "goodput":
            return lambda p: p.info_bps

        # Per point: a coherent point resolves exactly as before (raw bps when its channel is
        # unknown). A key-down-priced point (floor and crawl rungs, `frame_airtime_s` set) is
        # always ranked on goodput: its curve where one applies, else its floor rule. Ranking one
        # of them on raw bps beside another on goodput put floor rung v4-9 (6.0 "bps", 2.99 emitted)
        # above crawl rung 4 (3.18 emitted). Mixing units with the coherent rungs changes no
        # coherent choice: a non-coherent rung scores <= 3.18 bps and every eligible coherent rung
        # that could lose to it is outscored by the anchor (803 bps, eligible from +1 dB, below
        # every curve-priced coherent rung's +4 dB grid bottom).
        def key(p: OperatingPoint) -> float:
            channel = _curve_channel(p, doppler_hz)
            if channel is None and p.frame_airtime_s is None:
                return p.info_bps
            return self.goodput_bps(p, snr4k_db, channel)
        return key

    def select_stateless(self, snr4k_db: float, fast_fading: bool = True,
                         doppler_hz: float | None = None) -> OperatingPoint:
        """Best (highest-throughput) point the channel supports, ignoring history.

        ``doppler_hz`` (the receiver's measured Doppler spread, Hz) unlocks the
        good-channel-only rungs when it is known and low; leave it ``None`` to stay on
        the moderate-safe ladder. Falls back to the most robust (lowest-floor)
        regime-eligible point when the SNR supports none — a link this poor should send
        at the floor and hope, rather than have no mode at all.
        """
        self._last = (snr4k_db, fast_fading, doppler_hz)
        corrected = snr4k_db + self.snr_offset_db     # outer-loop correction (see observe)
        point = self._select_corrected(corrected, fast_fading, doppler_hz)
        self._last_point = point                      # the outer loop's enabler
        return point

    def _select_corrected(self, snr4k_db: float, fast_fading: bool,
                          doppler_hz: float | None,
                          drive_calibrated: bool | None = None,
                          exclude: frozenset = frozenset(),
                          family_calibrated: bool | None = None) -> OperatingPoint:
        """Pick the best point at an **already outer-loop-corrected** SNR.

        The correction and ``_last`` bookkeeping live in the callers, so this method must be
        handed the corrected SNR and must not touch ``snr_offset_db``: a caller that passes an
        already-corrected SNR applies the offset exactly once (review 2026-08-29: a drop path that
        re-entered :meth:`select_stateless` applied it twice and poisoned :meth:`observe`).

        ``drive_calibrated`` names the TRANSMITTER's drive for this selection (``None``: this
        controller's own :attr:`drive_calibrated`). The link passes it per direction: its own for
        the rung it keys, the peer's advertised one for the rung it predicts the peer keys. ``family_calibrated``
        likewise names the transmitter's CONNECT bit 3 (rungs 0 and 15; ``None``: :attr:`family_calibrated`).
        """
        # ``exclude``: point names the receiver's ledger has ruled out (dead rungs, and on a dead command everything at
        # or above its rate; rate control revision 3 step 2, `arq.dead_rungs`). The ranking over the rest is unchanged.
        elig = [p for p in self._eligible(snr4k_db, fast_fading, doppler_hz, drive_calibrated=drive_calibrated,
                                          family_calibrated=family_calibrated)
                if p.name not in exclude]
        if elig:
            return max(elig, key=self._rank(snr4k_db, doppler_hz))
        regime_pts = [p for p in self.ladder
                      if self._regime_doppler_ok(p, fast_fading, doppler_hz) and p.name not in exclude]
        if not regime_pts:
            # Nothing in the ladder this station can run at all. Better a clear error at
            # selection time than a bare min() failure, or — worse — returning a point the
            # analogue path cannot carry, which would look like a channel problem on air.
            raise ValueError(
                f"no operating point is usable: regime="
                f"{'fast' if fast_fading else 'slow'}, doppler={doppler_hz}, "
                f"hardware_class={self.hardware_class!r}, ladder has {len(self.ladder)} points")
        return min(regime_pts, key=lambda p: p.snr_floor_db)

    def observe(self, delivered: bool, *, point: "OperatingPoint | None" = None,
                snr: float | None = None, doppler: float | None = None) -> float:
        """Feed back one frame's fate and correct the working SNR. Returns the new offset.

        The measured FER surface (:mod:`arq.fer_surface`) is a **seed**, not the truth. It was
        measured on Watterson, and the path a station is actually on differs — a different
        delay profile, an SNR estimator with its own bias, a receiver in a warm shack. Every
        incumbent closes this loop rather than trusting a table: PACTOR steps its speed levels
        on delivery, VARA's ACK2/ACK3 mean go-faster and go-slower, and Mercury runs textbook
        outer-loop link adaptation for the stated reason that closing on observed delivery
        stops the mode ladder oscillating on a fading path (`docs/reference/prior_art_arq.md`). Copying
        that is the point; starting it from a measured surface instead of from a blind probe
        is the improvement.

        The correction is an SNR offset added to every measurement before selection, moved by

            success:  offset += step * p        failure:  offset -= step * (1 - p)

        where ``p`` is the FER the surface predicts for the rung in use at the **currently
        corrected** SNR. The expected step is zero exactly when the observed error rate equals
        the predicted one, so the loop drives the surface into agreement with the path rather
        than toward some fixed target — which matters here, because the goodput criterion has
        no single right error rate: the optimal FER differs from rung to rung, and a classic
        fixed-target OLLA would fight the criterion instead of serving it.

        The correction is applied ONLY where it is identifiable — where raising the working SNR
        by a step lowers the surface's predicted FER (the waterfall's slope). Above the waterfall
        (the curve flattened to its floor), or where the surface cannot price the point at all
        (Doppler unknown or faster than the survey, a rung with no measured curve), a delivered
        frame never pushes the offset ABOVE zero: a uniform +offset there is inventing headroom the
        measurement does not show, and it over-promotes the rung — the optimistic over-reach this
        loop exists to prevent. Below zero it lifts the offset back by ``step * olla_target_fer``
        (Mercury's two-sided update; 2026-12-10, `docs/reference/prd_olla_pin_2026-12-10.md`: with
        a pure rest one faded window pinned the offset at the cap and only the leak undid it). A
        FAILURE always backs off (toward :attr:`olla_target_fer` where the point is unpriceable),
        so a non-delivering rung is escapable in every regime; :meth:`observe_window` bounds a
        whole window to one step there. This makes the loop a true safety
        net against surface over-optimism, and makes the "rests at zero above the waterfall" claim
        actually hold (adversarial review 2026-09-07, must-fix 1).

        This corrects *where on the surface we are*, never the surface itself: a station's
        offset is its own, and nothing here writes back into `fer_surface`. Persisting a
        correction learned on one path into the shipped table would be how a simulator-fitted
        ladder quietly becomes a path-fitted one.
        """
        # The rung this report is about, and the SNR/Doppler it was sent at. EXPLICIT context
        # (`point`/`snr`/`doppler`) is the deployed path: `AdaptiveLink.tx_rung` re-runs
        # `select_stateless` on every access, clobbering `_last`/`_last_point`, so a live caller
        # must correct the point the acked frames were ACTUALLY transmitted at, captured at
        # transmit time (`AdaptiveLink.observe_delivery`) — never a re-selected one. When no
        # context is passed, fall back to the last selection (:attr:`_last_point`); with the explicit
        # path the loop is correct under the property-driven re-selection the live link does.
        if point is not None:
            if snr is None:
                return self.snr_offset_db     # a point with no SNR context is uncorrectable
        else:
            point = self._last_point
            if point is None or self._last is None:
                return self.snr_offset_db
            snr, _fast, doppler = self._last
        channel = _curve_channel(point, doppler)
        here = snr + self.snr_offset_db
        priced = self._fer(point, here, channel) if channel else None
        # The offset is IDENTIFIABLE only where the FER curve has slope — the waterfall. Raise the
        # working SNR by one step and see whether the surface predicts a lower FER: if it does, a
        # delivered frame is evidence the path sits higher on that slope than measured, and pushing
        # up is warranted. If it does NOT — the curve has flattened to its floor (the shipped
        # r0/r1/r2 never reach FER 0, so they clamp), or the surface cannot price the point at all
        # (Doppler unknown or > the surveyed max, the floor/BPSK rungs) — then a uniform +offset is
        # inventing headroom the measurement does not show, and it PROMOTES the rung into exactly
        # the optimistic over-reach this loop exists to prevent (adversarial review 2026-09-07,
        # must-fix 1). There, a delivered frame never pushes the offset above zero; below zero it lifts
        # it back toward zero (2026-12-10, the OLLA pin), making true the "rests at zero above the
        # waterfall" the design claims. A FAILURE still backs off in every regime, so a
        # non-delivering rung is always escapable.
        identifiable = self.offset_identifiable(point, snr, doppler)
        leaked = self.snr_offset_db * (1.0 - self.olla_leak)
        if identifiable:
            step = self.olla_step_db * (priced if delivered else -(1.0 - priced))
        else:
            fallback = priced if priced is not None else self.olla_target_fer
            # Off the waterfall a delivered frame lifts a NEGATIVE offset toward zero by step x target, never past it
            # (Mercury's two-sided update, `arq_olla_update`: "held down until clean delivery at the lower mode raises
            # it again"); at or above zero it rests, so must-fix 1 stands. Before 2026-12-10 it rested everywhere, so
            # off the waterfall the loop could only move down and the leak was the only way back: one faded window
            # pinned the offset at -10 dB (`docs/reference/prd_olla_pin_2026-12-10.md`).
            step = (min(self.olla_step_db * self.olla_target_fer, max(0.0, -leaked)) if delivered
                    else -self.olla_step_db * (1.0 - fallback))
            if delivered and self.ceiling_upshift_db > 0.0 and point is not None \
                    and getattr(point, "mode", None) == "robust":
                ceil = ESTIMATOR_CEILING_DB.get(getattr(point, "name", ""))
                if ceil is not None and snr is not None and snr >= ceil - self.ceiling_upshift_db:
                    step = self.olla_step_db
        self.snr_offset_db = float(np.clip(leaked + step,
                                           -self.olla_max_offset_db, self.olla_max_offset_db))
        return self.snr_offset_db

    def offset_identifiable(self, point: "OperatingPoint", snr: float, doppler: float | None) -> bool:
        """Whether the offset is identifiable at this point: raising the working SNR by one step lowers the priced
        row's FER (the waterfall). False where the row is flat or no row prices the point (see :meth:`observe`)."""
        channel = _curve_channel(point, doppler)
        if not channel or snr is None:
            return False
        here = snr + self.snr_offset_db
        priced = self._fer(point, here, channel)
        below = self._fer(point, here + self.olla_step_db, channel)
        return priced is not None and below is not None and below < priced - 1e-9

    def observe_window(self, delivered: int, lost: int, *, point: "OperatingPoint", snr: float,
                       doppler: float | None) -> float:
        """Feed back one received window's frames (``delivered`` decoded, ``lost`` the rest of the announced burst).

        Each frame is one :meth:`observe`. Where the offset is not identifiable at the window's first frame, the
        window's net move (frames and leak) is clipped to one ``olla_step_db``: off the waterfall the frames carry no
        SNR information beyond the window's outcome, and losses in one faded window are one event, not independent
        trials. That is the incumbents' unit: Mercury updates once per first-try frame of a stop-and-wait cycle,
        VARA's ACK2/ACK3 and PACTOR's speed counters once per cycle (`docs/reference/prior_art_arq.md`). On the
        waterfall the frame-weighted update is kept. Before 2026-12-10 one faded window billed 25 losses at 0.45 dB
        each (`docs/reference/prd_olla_pin_2026-12-10.md`)."""
        before = self.snr_offset_db
        bounded = not self.offset_identifiable(point, snr, doppler)
        for _ in range(max(0, delivered)):
            self.observe(True, point=point, snr=snr, doppler=doppler)
        for _ in range(max(0, lost)):
            self.observe(False, point=point, snr=snr, doppler=doppler)
        if bounded:
            self.snr_offset_db = float(np.clip(self.snr_offset_db, before - self.olla_step_db,
                                               before + self.olla_step_db))
        return self.snr_offset_db

    def clear_offset(self) -> None:
        """Zero the outer-loop offset (a family crossing, `AdaptiveLink._note_decode_family`)."""
        self.snr_offset_db = 0.0

    def reset(self, keep_offset: bool = True) -> None:
        """Forget the last selection.

        The outer-loop offset survives by default: it describes the *path*, which a rate change
        does not alter, and throwing it away would make the loop relearn the same correction
        every time the rung moves. Pass ``keep_offset=False`` for a genuinely new link.
        """
        self._last = None
        self._last_point = None
        if not keep_offset:
            self.snr_offset_db = 0.0
