"""One entry point from a rate-ladder rung to a radio-ready link.

This is the consolidation point of the whole stack. Fractor has two PHY *families* — the
coherent QAM turbo link (:mod:`modem.turbo_qam`) and the non-coherent split-baud M-FSK link
(:mod:`modem.split_baud`, the robust rungs) — and each needs a different passband wrapper,
a different acquisition, and a different decode call. Before this module every caller that
wanted to put a rung on the air picked a family by hand and wired it up itself, which is
how the deployed station ended up flying a hand-built BPSK link that **was not on the
ladder at all** (693.5 bps against rung 3's 803 bps, both at the 2400 baud of the time; the
same pair reads 577.9 against 669.4 at the shipped 2000, because the gap is a framing ratio
and not a rate — the same modulation and code, a different framing, and a ~16% gap between
every simulated number and the thing that flew).

:class:`RungLink` removes the choice. A rung index goes in; a link with one uniform
interface comes out, and the ladder in :data:`arq.rate_control.DEFAULT_LADDER` becomes the
single description of what Fractor can transmit. Rate control then selects an *index*
rather than a waveform, so adaptation works on air for free.

The architectural bet this serves (``docs/design.md`` §4): a single wideband carrier
through an adaptive equalizer, resolving and recombining multipath rather than losing
power to nulls between OFDM subcarriers. Every coherent rung here is that one waveform at
a different constellation and code rate; the robust rungs are the same bet's deep-SNR tail,
where coherent tracking gives out and non-coherent FSK with a strong convolutional code takes over.

Dependency direction (``CLAUDE.md``): this lives in ``arq/`` because it reads the ladder,
and ``arq`` may import ``modem`` but never the reverse.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from modem.acquisition import DEFAULT_ACQ_GATE

from .airtime import CostModel
from .rate_control import DEFAULT_LADDER, OperatingPoint

__all__ = ["RungLink", "RungRx", "selectable_rungs", "session_rungs", "resample_rational",
           "MAX_FRAME_AIRTIME_S", "MAX_ROBUST_FRAME_AIRTIME_S"]


def resample_rational(x: np.ndarray, fs_in: float, fs_out: float) -> np.ndarray:
    """Rational resample ``fs_in`` -> ``fs_out`` (reduced integer up/down), identity when equal.

    The ladder spans two sample rates -- the coherent family runs at 48 kHz, the robust crawl
    family at 4 kHz -- while a sound card runs at exactly one. Anything that carries audio
    across that boundary needs this, and the boundary is where R1 (engineering_review_2026-09-05)
    found the station handing a 4 kHz waveform the anchor's 48000 as if it were its rate.

    Deliberately duplicated from :meth:`radio.hardware.SoundDeviceAudio._resample`: ``arq`` may
    import ``modem``/``fec`` but never ``radio`` (CLAUDE.md, one-directional package deps), and a
    link layer that cannot resample cannot decode a rung whose rate differs from the capture's.
    The duplication is pinned by ``radio/tests/test_station_v0_03_fs.py::
    test_resample_rational_matches_the_hardware_resampler`` so the two cannot drift.
    """
    if int(round(fs_in)) == int(round(fs_out)):
        return np.asarray(x, dtype=float)
    from math import gcd  # noqa: PLC0415

    from scipy.signal import resample_poly  # noqa: PLC0415

    a, b = int(round(fs_out)), int(round(fs_in))
    g = gcd(a, b)
    return resample_poly(np.asarray(x, dtype=float), a // g, b // g)


# A rung is only *usable* for a live session if one frame fits in a sane key-down. The
# deleted floor family's deepest rung ran 0.19 bps, so a single 972-bit block keyed the transmitter
# for 5184 s -- over an hour -- and rate control bootstraps at the most robust point, meaning
# an unbounded controller opened every CONNECT there (docs/reference/prd_turn_protocol.md §9). The
# live stations used to dodge this by pinning the rung and disabling adaptation, which is
# also why the defect was never measured. Bounding selection by airtime is the fix, and it
# belongs next to the thing that builds the rungs.
# Named alongside its twin 2026-09-22: this is the **rung SELECTION** budget, and
# `arq.turn.MAX_KEYDOWN_AIRTIME_S` is the **key-down** budget that bounds burst SIZE.
# Both are 15.0 by choice rather than by identity, they bind at opposite ends of the
# ladder, and until they were named neither referenced the other.
# `arq/tests/test_airtime_budgets_agree.py` pins the relationship. The VALUE is still
# underived -- that constant's own note carries the five candidates and why only one of
# them brackets 15.0.
MAX_FRAME_AIRTIME_S = 15.0

# The robust crawl rungs (docs/reference/prd_robust_mode.md §4.2/§9-D) run 14.6–45.8 s per
# frame, and the deep establishment CONNECT on the b25 waveform is ~63 s — all far past the
# 15 s coherent cap. They live under a SECOND, mode-scoped cap set to 64 s (admits the ~63 s
# deep CONNECT with a thin margin, §9-D). The cap is per-mode on purpose (defence-in-depth):
# a coherent rung is a 15 s rung, a robust rung a 64 s rung, so a long coherent rung cannot be
# admitted by an accident of the robust number. Inseparable from
# WS6.6 busy-detect on an unattended --serve station (§8.2) — a Stage-c/d dependency, not this
# stage's concern; this stage only makes the rungs airtime-selectable.
MAX_ROBUST_FRAME_AIRTIME_S = 64.0

#: Rungs kept in `DEFAULT_LADDER` (``rate_idx`` is a wire field, so nothing is deleted) but
#: retired from selection by name. Rung v4-1 (16-QAM r3/5, 3620 bps): the deployed goodput
#: selector never picked it across -25...+30 dB@4k x Doppler unknown / 0.05-1 Hz x slow / fast
#: (owner gate 2026-10-09, BACKLOG P-r1; `docs/DECISIONS.md`) -- rung 0 takes the good channel
#: from +16 dB and rung v4-2 below it. `test_rung_1_stays_retired_only_while_the_selector_ignores_it`
#: re-runs that sweep with rung v4-1 offered, so a repricing (C-rp) that gives it a niche turns red.
#: Rung v4-4 retired 2026-10-10 (owner, BACKLOG N4): rung 11 is its 4x-codeword twin -- same waveform,
#: pilots and receiver -- and replaces it in selection; rung v4-4 stays decodable on the wire.
#: Rung v4-5 retired 2026-10-11 (owner, BACKLOG N4): rung 12 is its 4x-codeword twin.
#: Rung v4-2 retired 2026-10-11 (owner, BACKLOG L-next): with rung 12 in the ladder the selector never
#: picks it (the rung-v4-1 sweep: rung 12 below it, rung 0 above); the same guard test re-runs that sweep.
#: Rung v4-7 retired 2026-10-12 (owner, BACKLOG N4): rung 13 is its 4x-codeword twin.
RETIRED_FROM_SELECTION: frozenset[int] = frozenset()

#: The cold-start anchor: the coherent rung every session opens on and keys its control at
#: (M7; `AdaptiveLink.anchor = session_rungs()[0]`). Rung 3, BPSK rate 1/2 -- every bench and
#: on-air session, the detected ACK's sizing and the control-routing gates were measured on it.
#: Moving it is a station-behaviour change with its own gate, not a side effect of appending.
ANCHOR_RUNG = 3


#: Just above the highest digital peak any coherent rung keys at its natural amplitude (0.31-0.40
#: measured 2026-10-07, up to 0.43 across payloads 2026-09-13), so no coherent burst is ever
#: scaled. The robust rungs' natural peak is 1.414 at 4 kHz and
#: ~1.8 once resampled for the sound card, so since N1 put them on the default ladder (2026-10-06) a
#: station without `--tx-peak` CLIPPED every robust key-down -- splatter outside the measured
#: emission (G2) -- and a sim keying natural amplitudes put robust frames 16.6 dB above the
#: coherent frames that set its band floor (`bench_b1b_rerun_2026-10-07.md`).
#: ``test_natural_peak_cap_is_the_coherent_familys_peak`` re-measures it.
NATURAL_PEAK_CAP = 0.45


#: The mean power (over the keyed samples, at the card's 48 kHz) each family keys at with no drive set: the reference
#: a simulator's SNR label names when it models drive (BACKLOG 2aa, `docs/bench_results/dack_drive_gap_2026-12-03.md`).
#: Every coherent rung and every detected ACK key within 0.35 dB of the anchor's power; every robust rung within 0.05
#: dB of the robust power, +6.63 dB above it (the cap at the rung's 4 kHz, a 3 dB PAPR, and the resample to the card
#: lifting the peak 0.45 -> 0.57). ``test_keyed_reference_powers_match_the_modulator`` re-measures both.
KEYED_POWER_ANCHOR = 0.0221
KEYED_POWER_ROBUST = 0.1017
#: The references a modelled-drive simulator may name: the SNR label is the SNR this family's frames arrive at.
KEYED_POWER_REFERENCES = {"anchor": KEYED_POWER_ANCHOR, "robust": KEYED_POWER_ROBUST}


def cap_natural_drive(audio: np.ndarray) -> np.ndarray:
    """Scale a key-down whose peak exceeds :data:`NATURAL_PEAK_CAP` down to it; others untouched.

    The transmit drive with no `--tx-peak`: every coherent burst keys exactly as before, and a
    robust burst keys at the top of the coherent family's peak range -- about the same PEP, as a
    radio's ALC would hold it (at equal peak the robust family averages 1.5 dB above the coherent
    one, its 5.0 against 6.5 dB PAPR). The station and the wallclock sim both call this, so the sim models the drive the
    deployable keys.
    """
    if not isinstance(audio, np.ndarray) or audio.dtype.kind not in "fc":
        return audio          # protosim keys a token stand-in, not audio: nothing to scale
    x = audio
    pk = float(np.max(np.abs(x))) if x.size else 0.0
    if pk <= NATURAL_PEAK_CAP:
        return audio
    return x * (NATURAL_PEAK_CAP / pk)


@dataclass
class RungRx:
    """One frame off the air, uniform across PHY families.

    ``bits`` is ``None`` when the frame did not decode. ``channel_llr`` carries the
    first-iteration coded-bit LLRs where the family produces them (the coherent rungs), so
    Chase combining can sum *channel* observations across retransmissions; the robust rungs
    return ``None`` and a caller must treat that as "no combining available" rather than as
    a failure. See ``fec.harq.ChaseCombiner``.

    ``snr4k_db`` is the gap-method estimate (every family). ``snr4k_inburst_db`` is measured inside
    the frame from what ``bits`` re-encode to: on the robust rungs the tones they occupy
    (:func:`modem.snr.fsk_inburst_snr4k`), on the coherent rungs the stream their codeword re-maps to,
    refitted by the receiver's own channel estimator (:func:`modem.turbo_qam.inburst_esn0_db`, owner GO
    2026-11-23); it is true only if ``bits`` is the transmitted frame, so a caller uses it only for a
    CRC-valid frame (:meth:`arq.link.AdaptiveLink._window_snr`).
    """

    bits: np.ndarray | None
    converged: bool = False
    channel_llr: np.ndarray | None = None
    snr4k_db: float = float("nan")
    snr4k_inburst_db: float = float("nan")
    #: A coherent frame's in-burst SNR, deferred (a zero-argument callable, dB@4k): measured only when
    #: :meth:`inburst_snr4k` is asked, for the one frame a window reports.
    inburst_fn: object = None

    def inburst_snr4k(self) -> float:
        """``snr4k_inburst_db``, evaluating and keeping the deferred coherent measurement on first use."""
        if not math.isfinite(self.snr4k_inburst_db) and self.inburst_fn is not None:
            fn, self.inburst_fn = self.inburst_fn, None
            try:
                self.snr4k_inburst_db = float(fn())
            except Exception:  # noqa: BLE001 -- a measurement, never a decode failure
                self.snr4k_inburst_db = float("nan")
        return self.snr4k_inburst_db


def decoder_converged(res) -> bool:
    """May this reception's bits be handed to the frame parser? (owner gate 2026-09-28, item 3)

    The coherent rungs end in an LDPC decoder whose syndrome says whether the hard decisions
    are a codeword; ``RungRx.converged`` carries it. Before the gate nothing read it, so a
    non-converged decode reached ``Frame.from_bits`` and only CRC-16 stood between it and the
    session. Measured on rung 3 at and below its floor, every correct decode converged and no
    wrong output did (157 / 161, ``docs/bench_results/false_accept_2026-09-27.md``), so the
    syndrome is a free second check with no wire change.

    The robust family has no syndrome and set ``converged=True`` on every
    reception, so this is a no-op for them by construction. An object without the attribute
    (a test stand-in) is admitted, as it always was.
    """
    return bool(getattr(res, "converged", True))


def rung_airtime_s(rate_idx: int, cost: CostModel | None = None) -> float:
    """Single-frame emitted airtime of a rung, per its PHY family.

    Coherent rungs are priced through :class:`arq.airtime.CostModel` (one airtime
    model, deliberately — the last time this project let a model and an implementation
    describe the same burst structure separately they drifted and every published goodput
    figure was optimistic, ``CLAUDE.md``). A **robust** rung instead reports the
    emitter-truth :attr:`~modem.split_baud.SplitBaudLink.total_airtime_s` — the split-baud
    preamble + payload + silence measured off the modulator, not a CostModel estimate that
    knows nothing of the two-baud waveform. This is the FD1 model-vs-emitter cross-assert
    (prd_robust_mode.md §8.3): the airtime that gates a robust rung is the airtime it emits.

    **The keying bracket is deliberately NOT charged here** (D1, 2026-09-22). ``CostModel``
    now charges it by default, but this property is a *standalone frame* airtime and every
    consumer multiplies it by a frame count: ``TurnSession._burst_cap``'s ``by_time`` divides
    an airtime budget by it, and ``_listen_for`` sizes a window from it. The bracket is paid
    **once per key-down**, not once per frame, so carrying it here would over-count it
    ``n``-fold inside a burst — at rung 3, burst 9, that is 3.3 s of invented airtime. The
    once-per-key-down occupancy already has its own emitter-truth home,
    :meth:`RungLink.keydown_airtime_s`. D1's measurement was of rung *selection*
    (``scripts/run_d1_bracket_repricing.py``); the airtime a rung *declares* is F2 in
    ``docs/reference/prd_pedestal_2026-09-21.md`` and is still open, so nothing timing-side
    moves on it here.
    """
    plan = DEFAULT_LADDER[rate_idx]
    if plan.robust_config is not None:
        from modem.split_baud import SplitBaudLink
        return SplitBaudLink(plan.robust_config).total_airtime_s
    cost = cost or CostModel()
    return replace(cost, keydown_silence_s=0.0).transmission_s(rate_idx)


def selectable_rungs(max_frame_airtime_s: float = MAX_FRAME_AIRTIME_S,
                     cost: CostModel | None = None,
                     max_robust_frame_airtime_s: float = MAX_ROBUST_FRAME_AIRTIME_S) -> list[int]:
    """Ladder indices whose single-frame airtime fits their **mode-scoped** cap, less the rungs
    retired from selection by name (:data:`RETIRED_FROM_SELECTION`).

    A coherent rung is admitted under ``max_frame_airtime_s`` (15 s); a **robust** rung
    under ``max_robust_frame_airtime_s`` (64 s, admits the ~63 s deep CONNECT, prd_robust_mode.md
    §9-D), priced from its emitter-truth airtime (:func:`rung_airtime_s`), NOT the ``CostModel``
    — the FD1 cross-assert (§8.3). Keying the cap on the rung's own mode — not on a single
    global number — is what admits rung 4 (14.6 s) as a *robust* rung rather than because it
    slips under the 15 s coherent number (defence-in-depth, §4.2). A reserved index
    (:data:`arq.rate_control.RESERVED_RATE_IDX`) is never admitted.
    """
    cost = cost or CostModel()
    out = []
    for i, plan in enumerate(DEFAULT_LADDER):
        if i in RETIRED_FROM_SELECTION or plan.mode == "reserved":
            continue
        cap = max_robust_frame_airtime_s if plan.mode == "robust" else max_frame_airtime_s
        if rung_airtime_s(i, cost) <= cap:
            out.append(i)
    return out


def session_rungs(max_frame_airtime_s: float = MAX_FRAME_AIRTIME_S,
                  max_robust_frame_airtime_s: float = MAX_ROBUST_FRAME_AIRTIME_S) -> list[int]:
    """Rungs a live adaptive session can move between, ordered so the anchor is first.

    Filtered by the mode-scoped **airtime** caps (:func:`selectable_rungs`) -- a session
    cannot open on an hour-long frame. Rungs with differing block sizes used to be excluded
    too, because ``TurnSession`` cut its payload once at construction; that cost the deployable
    its top rung (rung 0 carries k=1458 against everything else's 972). :meth:`arq.turn.
    TurnSession.rechunk` re-cuts the unsent payload on a rate change, so the whole airtime-usable
    ladder is now reachable.

    **Ordering (the cold-start invariant, prd_robust_mode.md §4.2 / §8.4 note 4).** A cold-start
    session opens on ``session_rungs()[0]``, and that MUST be the coherent anchor (the most
    robust *coherent* rung, rung 3), never a robust crawl rung. A naive most-robust-first sort
    (by index reverse) would return rung 6 first once 16/17/18 are appended — a session would
    open on a 46 s deep-crawl frame, breaking every cold start (and the sim). So the coherent rungs
    come first, most-robust-first, and the robust crawl rungs come *after*
    them, deepest-last. The robust rungs stay SELECTABLE at depth (they are in the returned list,
    so the rate controller can climb to them below the coherent floor) but are never the
    cold-start default. The deep crawl rungs must not be the fallback anchor a stalled session
    drops onto either — that is the same 46 s-key-down trap.
    """
    sel = set(selectable_rungs(max_frame_airtime_s,
                               max_robust_frame_airtime_s=max_robust_frame_airtime_s))
    # The anchor is NAMED (`ANCHOR_RUNG`), not inferred from index order. A coherent rung
    # appended beneath it (BACKLOG P-mid: rung 3 with a lower-rate code) would otherwise sort
    # first by index and silently move every CONNECT and control frame onto a longer waveform
    # nothing has been benched on -- the same trap the robust tail below is ordered to avoid.
    # After the anchor, most-robust-first by the rung's declared floor (rate breaks ties). Until
    # 2026-10-10 this sorted by descending index, which equalled robustness only for rungs 0-3;
    # appended rungs 10 and 11 sorted ahead of slower ones. Nothing reads positions past the anchor.
    coherent_floor = sorted((i for i in sel if DEFAULT_LADDER[i].mode != "robust"),
                            key=lambda i: (i != ANCHOR_RUNG, DEFAULT_LADDER[i].snr_floor_db,
                                           DEFAULT_LADDER[i].info_bps))
    # Deepest-LAST, by the rung's own floor -- not by index. Until 2026-09-22 this was a plain
    # index sort, which gave the right answer only because 16/17/18 happened to be appended in
    # order of increasing depth. Rung 7 broke that coincidence: it is a -11.0 dB rung at index
    # 19, so an index sort put the SHALLOWEST crawl rung last and made it the fallback anchor a
    # stalled session drops onto -- the exact trap this ordering exists to prevent, arrived at
    # from the other direction. Ties (16 and 19 share -11.0) put the FASTER rung first, so a
    # fallback walks 19 -> 16 -> 17 -> 18, monotonically more robust at every step.
    robust = sorted((i for i in sel if DEFAULT_LADDER[i].mode == "robust"),
                    key=lambda i: (-DEFAULT_LADDER[i].snr_floor_db, -DEFAULT_LADDER[i].info_bps))
    return coherent_floor + robust


#: The coherent receiver BEFORE owner gate 11 (2026-09-28, `opt3`): the 2026-09-27 fallback
#: alignment at the selector's lead only, and frame timing from the PN preamble alone. Every
#: chain row, decodes.json and bench figure written between the 2026-09-28 energy-gate landing
#: and gate 11 was measured with this receiver; ``RungLink(rung, **RX_BEFORE_OPT3)`` rebuilds it
#: for a paired A/B against the bare rung (`docs/bench_results/rung8_flutter_floor_2026-09-28.md`).
RX_BEFORE_OPT3: dict = {"tap_lead_fallback_all": False, "fine_timing_ref": "preamble"}


class RungLink:
    """A ladder rung, ready for the radio.

    One interface over both PHY families::

        link = RungLink(rate_idx)
        audio          = link.transmit_burst([frame_bits, ...])
        results, info  = link.receive_burst(audio, n_frames)

    ``results`` is a list of :class:`RungRx`, one per frame slot, and ``info`` carries the
    sync diagnostics including a measured ``snr4k_db`` -- which is what the link layer
    should report to its peer instead of a constant.

    Parameters
    ----------
    rate_idx:
        Index into :data:`arq.rate_control.DEFAULT_LADDER`. The rung's own
        ``turbo_config`` / ``robust_config`` decides the family, so the caller never does.
    frac_spaced:
        Use the fractionally-spaced (T/2) receiver on the coherent rungs. **Receiver-only**
        -- the transmitted stream is bit-identical either way, so one end of a live link may
        enable it alone. Measured *not* to pay at BPSK r1/2 and to pay at the high-rate
        rungs (docs/bench_results/frac_spaced_station.md, soundcard_frac_spaced.md), so it
        is a switch rather than a default. Ignored on the robust rungs, which have no
        equalizer.
    """

    # The coherent passband geometry every OTA result on this project was measured with:
    # ls*m = 256 preamble symbols, 0.1280 s at the shipped 2000 baud (24 sps on 48 kHz) and
    # 0.1067 s at the 2400 baud retired 2026-09-21. `arq.airtime.ACQ_PREAMBLE_S` derives the
    # same seconds from the same geometry rather than restating them. `ls` is a WIRE
    # parameter -- both ends must agree -- so it is pinned here rather than passed in, and
    # the 2026-09-21 narrowing deliberately left it at 16: the CFO capture range it costs is
    # recovered by the receiver-only wrap scan (measured; `modem.otalink.OTALinkConfig`).
    _OTA_LS = 16
    _OTA_M = 16

    # Keying silence bracketing every transmission. Two jobs, both load-bearing:
    # PTT/relay settling on a real rig, and -- the reason it lives here rather than in the
    # caller -- giving the receiver's SNR estimator a noise-floor window. OTALink.transmit
    # emits no silence of its own, so a burst handed straight to a sound card measures
    # snr4k_db = NaN, and a link layer that reports SNR to its peer then has nothing real to
    # report. FloorOTALink already brackets for exactly this reason (0.3 / 0.1 s).
    LEAD_SILENCE_S = 0.3
    TAIL_SILENCE_S = 0.1

    def __init__(self, rate_idx: int, *, frac_spaced: bool = False,
                 message_len: int | None = None,
                 whiten: bool = False, n_taps: int | None = None,
                 tap_lead_max: int | None = None,
                 tap_lead_fallback: bool = False, tap_lead_fallback_all: bool | None = None,
                 preamble_len: int | None = None, acq_gate: str | None = None,
                 fine_timing_ref: str | None = None, cfo_wrap_ref: str | None = None,
                 whiten_fallback: bool = False,
                 whiten_fallback_trigger: str = "none"):
        if not 0 <= rate_idx < len(DEFAULT_LADDER):
            raise IndexError(f"rate_idx {rate_idx} outside the {len(DEFAULT_LADDER)}-rung ladder")
        self.rate_idx = int(rate_idx)
        self.plan: OperatingPoint = DEFAULT_LADDER[self.rate_idx]
        self.frac_spaced = bool(frac_spaced)
        # Equalizer SPAN override. RECEIVER-ONLY, the same shape as `frac_spaced`, and
        # `None` means the rung's shipped `turbo_config.n_taps` -- this changes no default.
        # It exists because the measured winning config could not be flown at all: on the
        # IC-7300 -> FTX-1F path the shipped 6 taps score 0/3 on rungs v4-2 and v4-1 while 12 taps
        # score 3/3, and the station had no way to ask for 12 (`docs/bench_results/
        # two_station_bench/README.md` section 3).
        # Wider is NOT monotonically better, which is why this is an override and not a new
        # default: 2560 paired trials (McNemar, 2026-09-13) put T/2 6 -> 12 taps at free overall
        # (p=0.136) with gains on ccir_good (+11, p=0.001) and QPSK rung v4-4 (+18, p=0.0001), but
        # 12 -> 20 taps at -50 (p=1.65e-13) -- a real cost, presumably noise enhancement from
        # fitting more taps than the channel carries. Moving the ladder's own default is an
        # owner gate and has not been taken.
        self._n_taps_override = int(n_taps) if n_taps is not None else None
        # ADAPTIVE tap lead (`QAMTurboConfig.tap_lead_max` / `tap_lead_fallback`): the lead is
        # chosen PER FRAME from the frame's own training symbols, `0…tap_lead_max`, by the
        # energy-capture rule (`QAMTurboLink.select_tap_lead`). RECEIVER-ONLY, the same shape
        # as `n_taps`, and `None` means the rung's shipped `turbo_config` value — which is
        # `tap_lead_max=4, tap_lead_fallback=True` on every coherent rung since the
        # 2026-09-27 owner gate (`arq/rate_control.py`, `_turbo`/`_turbo_good`). It exists
        # because the FIXED lead is channel-dependent — 2 rescues `ccir_moderate` and loses on
        # `ccir_poor` (`docs/bench_results/tap_lead_column_2026-09-23.md`) — so the receiver
        # has to decide per frame. `tap_lead_fallback` decodes at P=0 first and spends the
        # selected lead only on a failure. Measured in `docs/bench_results/
        # adaptive_alignment_2026-09-27.md` (bench 1742/3, real-HF 8/0) and on air the same
        # day (rung 3 at Taiwan, 11 won / 0 lost). Passing `tap_lead_max=0` explicitly
        # rebuilds the pre-gate receiver (the strictly causal fit, one pass).
        self._tap_lead_max_override = int(tap_lead_max) if tap_lead_max is not None else None
        self._tap_lead_fallback = bool(tap_lead_fallback)
        # LIST-DECODING fallback (`QAMTurboConfig.tap_lead_fallback_all`, owner gate 11,
        # 2026-09-28): on a failed P=0 pass try every lead 1..tap_lead_max, not only the one the
        # selector named. `None` means the rung's shipped value (True on every coherent rung,
        # `arq/rate_control.py`); with an explicit `tap_lead_max`/`tap_lead_fallback` override
        # it defaults to False so `RungLink(r, tap_lead_max=4, tap_lead_fallback=True)` still
        # names the 2026-09-27 receiver exactly, as every harness that wrote it intends.
        # `RX_BEFORE_OPT3` rebuilds the receiver before gate 11 in one keyword set.
        self._tap_lead_fallback_all = (bool(tap_lead_fallback_all)
                                       if tap_lead_fallback_all is not None else None)
        # Fine-timing reference (`OTALinkConfig.fine_timing_ref`, the same gate): "known" scores
        # every known symbol of the frame over a widened window, "preamble" is the PN-preamble
        # correlation every result before gate 11 was timed with. `None` = the shipped "known".
        self._fine_timing_ref = str(fine_timing_ref) if fine_timing_ref is not None else None
        # Which known symbols rank the CFO-wrap aliases (`OTALinkConfig.cfo_wrap_ref`).
        # RECEIVER-ONLY; `None` = the shipped rule.
        self._cfo_wrap_ref = str(cfo_wrap_ref) if cfo_wrap_ref is not None else None
        # Coarse-acquisition energy gate (`OTALinkConfig.acq_gate`): `None` means the shipped
        # rule -- "peak" since the 2026-09-28 landing (`modem.acquisition.DEFAULT_ACQ_GATE`,
        # `acq_gate_validation_2026-09-28.md`); "legacy" rebuilds the pre-gate receiver every
        # decodes.json up to 2026-09-27 was written with. RECEIVER-ONLY; see
        # `modem.acquisition.energy_gate_bar` for the rules and the defect.
        self._acq_gate = str(acq_gate) if acq_gate is not None else DEFAULT_ACQ_GATE
        # ``message_len`` overrides the robust rung's k for a CONTROL-sized frame (Stage-4.5c,
        # prd_robust_mode.md §3/§7.3). A robust crawl rung is k=96 DATA (the parity block), but
        # a CONNECT (~184 bits incl. callsign) or a lean ACK (~88 bits) rides the SAME split-baud
        # waveform (same preamble + k9_r13 rate-1/3 code + baud/R) with its own block size — the
        # pin measured control-frame decode depth per block size (§7.3). Only valid on a robust
        # rung; the coherent families set their k from their fec code and ignore it.
        self._message_len_override = int(message_len) if message_len is not None else None
        # ``preamble_len`` overrides the robust rung's acquisition preamble for the same kind of
        # control-sized frame. A preamble only has to acquire where its own payload still
        # decodes (P11, `docs/bench_results/preamble_is_sized_for_the_deepest_rung_2026-09-22.md`),
        # so a short control block on rung 7's geometry flies L48 rather than the data frame's
        # L192: 4.16 s against 25.56 s, measured through the station chain to hold rung 7's
        # floor (`docs/reference/prd_short_payload_frame.md`, gate step 1). Robust rungs only;
        # both ends must build the identical link, so it is a fixed constant of the routing that
        # asks for it (`arq.link._SHORT_CONTROL_PREAMBLE`), never a per-frame value.
        self._preamble_len_override = int(preamble_len) if preamble_len is not None else None
        # Prewhitening front end for co-channel-carrier robustness (`OTALinkConfig.whiten_qrm`).
        # RECEIVER-ONLY and default OFF, the same shape as `--t2`: it flattens a
        # narrowband interferer's spectral spike before acquisition + decode, so the Schmidl-Cox
        # timing detector stops locking on the carrier's self-similar plateau. Acquisition — not
        # the equalizer — is the carrier bottleneck; measured to move the real-carrier cliff from
        # −3 dB to ≤ −15 dB SIR (docs/bench_results/qrm_bench_ftx1f.md). Coherent path only here
        # (the robust links build their own OTA front ends).
        self.whiten = bool(whiten)
        # CRC-gated WHITENING FALLBACK (`docs/reference/prd_conditional_whitening_2026-10-03.md`,
        # owner gate 2026-10-04: GO, opt-in). RECEIVER-ONLY and default OFF. When a coherent
        # decode leaves a slot without a CRC-valid frame AND the caller has armed the fallback
        # (:attr:`whiten_armed` -- a co-channel line in the window's reply gap, set per window by
        # `arq.streaming_rx.StreamingReceiver`), the SAME buffer is decoded again through a lazily
        # built whitening front end and the attempt with more CRC-valid frames is kept. Why not
        # always whiten: `--whiten` costs rung 0 significantly in 8/8 fading cells without a
        # carrier; why not whiten on detection: on rung 0 the winning arm flips with SIR near
        # +12…+18 dB. A second attempt kept only when it decodes more can lose nothing (V1:
        # X = C ∪ W in all 72 cells, `passband-sim`). Precedent: `tap_lead_fallback`, the robust
        # timing retry. No-op when `whiten` is already on, and on the robust families.
        self.whiten_fallback = bool(whiten_fallback)
        # Which first attempts earn the second decode. "any" (the PRD's rule): a slot without a
        # CRC-valid frame. "none": no CRC-valid frame at all -- the case a carrier defeats
        # acquisition. Why "none" exists (`RF-bench` 2026-10-04, V3 at drive 0.038): under "any"
        # every speculative decode of a partial burst qualifies (its later frames have not
        # arrived), so an armed window paid a whitened decode (~6x a failed shipped decode's CPU)
        # on each burst-end check and a reply went out 4.8 s late against a 1.1-1.3 s norm.
        if whiten_fallback_trigger not in ("any", "none"):
            raise ValueError(f"whiten_fallback_trigger {whiten_fallback_trigger!r}: 'any' or 'none'")
        self.whiten_fallback_trigger = whiten_fallback_trigger
        self.whiten_armed = False
        # Armed windows decode whitened FIRST (owner gate 2026-10-05). `runs` counts the shipped
        # retries that followed (whitened left a slot without a CRC-valid frame); `won` counts armed
        # decodes whose kept result was the whitened one and carried at least one CRC-valid frame.
        self.whiten_fallback_runs = 0
        self.whiten_fallback_won = 0
        self._white_ota = None
        # The decoder settings the coherent family actually flies, captured in
        # `_build_coherent` so a second consumer (the Chase combiner in `arq/link.py`) can
        # read them instead of re-typing literals that then drift (todo 2.5(d)). Defaults
        # mirror `modem.turbo_qam.build_qam_link`; the robust families overwrite nothing
        # because they carry their own decoders.
        self.decoder_iters = 25
        self.decoder_alpha = 0.8

        if self.plan.turbo_config is not None:
            self._build_coherent()
        elif self.plan.robust_config is not None:
            self._build_robust()
        else:
            raise ValueError(f"rung {self.rate_idx} ({self.plan.name}) has no PHY config")

    # ---- construction ------------------------------------------------- #
    def _build_coherent(self) -> None:
        from modem.otalink import OTALink, OTALinkConfig
        from modem.passband import PassbandModem
        from modem.turbo_qam import build_qam_link

        self.is_robust = False
        cfg = self.plan.turbo_config
        if self._n_taps_override is not None:
            # Receiver-only: the equalizer span changes what the RECEIVER fits, never what is
            # transmitted, so one end of a live link may widen alone -- the same interop
            # property as `frac_spaced`.
            cfg = replace(cfg, n_taps=self._n_taps_override)
            if cfg.dd_n_taps is not None and cfg.dd_n_taps < cfg.n_taps:
                # the long-delay DD span only ever widens the trained one (`DD_LONG_DELAY`)
                cfg = replace(cfg, dd_n_taps=cfg.n_taps)
        if self._tap_lead_max_override is not None:
            # Receiver-only: the selector reads the RECEIVED
            # training symbols and changes which lags the receiver fits, never what is
            # transmitted. Applied last so it is validated against the span actually flown. An explicit
            # override names the 2026-09-27 receiver unless the list decode is asked for.
            cfg = replace(cfg, tap_lead_max=self._tap_lead_max_override,
                          tap_lead_fallback=self._tap_lead_fallback,
                          tap_lead_fallback_all=bool(self._tap_lead_fallback_all))
        elif self._tap_lead_fallback_all is not None:
            # Receiver-only: which leads a failed frame is re-decoded at, never what is sent.
            cfg = replace(cfg, tap_lead_fallback_all=self._tap_lead_fallback_all
                          and bool(cfg.tap_lead_fallback))
        link = build_qam_link(cfg)
        self._qam_link = link
        self.ota = OTALink(link, PassbandModem(),
                           OTALinkConfig(ls=self._OTA_LS, m=self._OTA_M,
                                         whiten_qrm=self.whiten,
                                         acq_gate=self._acq_gate,
                                         # Receiver-only: which known symbols fix the frame
                                         # start; the geometry is untouched.
                                         **({} if self._fine_timing_ref is None
                                            else {"fine_timing_ref": self._fine_timing_ref}),
                                         **({} if self._cfo_wrap_ref is None
                                            else {"cfo_wrap_ref": self._cfo_wrap_ref}),
                                         # The silence `_bracket` emits IS the noise gap the
                                         # receiver may trust -- one constant, both ends.
                                         lead_silence_s=self.LEAD_SILENCE_S))
        self.code = link.code
        # `link.dec` is the decoder this rung flies (`self._qam_link` keeps it); its settings are kept here so every
        # other consumer (the Chase combiner's decoder) builds the same one (todo 2.5(d)).
        self.decoder_iters = link.dec.max_iter
        self.decoder_alpha = link.dec.alpha
        self.fs = self.ota.pm.audio_fs
        # One meta describes every frame at this rung, so it is built once here rather
        # than per transmission.
        self._meta = link.modulate(np.zeros(self.code.k, dtype=int))[1]

    def _build_robust(self) -> None:
        """The split-baud crawl waveform (modem.split_baud) as a RungLink.

        Consumes the Stage-4.5a :class:`~modem.split_baud.SplitBaudLink` as-is (the
        consolidation rule: a rate_idx goes in, a link comes out — no new PHY). It is
        own-acquisition, one frame per key-down, with no channel LLR (a ``ConvFloorLink``
        payload; Chase-on-crawl is gated, prd_robust_mode.md §6.2), and it brackets its own
        keying silence (SplitBaudConfig.lead/tail_silence_s).
        """
        from dataclasses import replace as _replace

        from modem.split_baud import SplitBaudLink

        self.is_robust = True         # single frame per key-down, own acquisition, no channel LLR
        cfg = self.plan.robust_config
        if self._message_len_override is not None:
            # A control-sized robust link: same waveform, a different block. The DATA rung's
            # k=96 config is re-cut to the control frame's block size (§7.3 option-1 routing).
            cfg = _replace(cfg, message_len=self._message_len_override)
        if self._preamble_len_override is not None:
            cfg = _replace(cfg, preamble_len=self._preamble_len_override)
        self.ota = SplitBaudLink(cfg)
        # SplitBaudLink has no fec code object; k is the payload message length.
        self.code = None
        self.fs = self.ota.cfg.fs
        self._meta = None

    # ---- properties ---------------------------------------------------- #
    @property
    def k(self) -> int:
        """Information bits per frame -- the block dimension the ARQ layer pads to.

        The coherent families expose it as the fec code's ``k``; the robust family has
        no fec code object, so it is the split-baud payload's message length (96, the parity
        probe's crawl-DATA block — prd_robust_mode.md §4.1)."""
        if self.is_robust:
            return int(self.ota.message_bits)
        return int(self.code.k)

    @property
    def name(self) -> str:
        return self.plan.name

    @property
    def frame_airtime_s(self) -> float:
        """Airtime of one padded frame.

        Coherent rungs price it through the shared :class:`~arq.airtime.CostModel`. A
        robust rung reports the **emitter-truth** :attr:`~modem.split_baud.SplitBaudLink.
        total_airtime_s` — the actual split-baud preamble + payload + silence, not a CostModel
        estimate that cannot see the two-baud waveform. This is the FD1 model-vs-emitter
        cross-assert (prd_robust_mode.md §8.3): the airtime a rung declares is the airtime it
        emits. See :func:`arq.phy.rung_airtime_s`, including why the keying bracket
        ``CostModel`` charges by default since D1 (2026-09-22) is excluded here: this is a
        per-FRAME quantity and the bracket is paid once per KEY-DOWN
        (:meth:`keydown_airtime_s` is the occupancy figure).
        """
        if self.is_robust:
            return float(self.ota.total_airtime_s)
        return CostModel(k=self.k, keydown_silence_s=0.0).transmission_s(self.rate_idx)

    # ---- burst geometry: what a receiver sizing a span must count ------- #
    # `frame_airtime_s` is a STANDALONE frame (its own preamble + one block). Inside a burst the
    # preamble is paid once and frames follow at the block period, so sizing a span in standalone
    # airtimes under-counts a long burst by ~(n-1) x preamble / airtime: measured, an 11-frame
    # rung-v4-5 burst was sized 10 slots and lost the frame carrying `end_of_turn` (defect fixed
    # 2026-09-14, `docs/bench_results/ws2_on_air_2026-09-14.md`). One formula, owned here beside
    # the modulator it describes, and asserted against it in
    # `test_receiver_slot_count_covers_every_frame_a_burst_carries`.
    @property
    def burst_frame_period_s(self) -> float:
        """Spacing of consecutive frames inside one key-down, EMITTER TRUTH: the modulated stream's
        whole symbols (``meta["n"] x sps / fs``). CostModel's ``k / info_bps`` idealises the block
        to a fractional symbol count and differs by under one symbol per frame (rung v4-7: 0.63833 vs
        0.63821 s; rung 1 runs the other way), which a slot count must not accumulate. A
        robust train's blocks follow its one preamble at the payload period."""
        if self.is_robust:
            return float(self.ota.payload_samples) / float(self.fs)
        return int(self._meta["n"]) * int(self.ota.pm.sps) / float(self.fs)

    @property
    def burst_preamble_s(self) -> float:
        """The one acquisition preamble a burst pays (a robust train's too)."""
        if self.is_robust:
            return float(self.ota.preamble_samples) / float(self.fs)
        return int(self.ota.preamble_symbols) * int(self.ota.pm.sps) / float(self.fs)

    def burst_airtime_s(self, n_frames: int) -> float:
        """Airtime of ``n_frames`` behind ONE preamble, keying silence and pulse-shaping tail
        excluded — :meth:`CostModel.burst_s` at emitter-truth symbol counts (robust:
        ``n_frames`` separate key-downs).

        This is the *modulated* span, which is what a receiver sizing a decode window counts.
        It is NOT what the transmitter occupies the channel for: see
        :meth:`keydown_airtime_s`."""
        return self.burst_preamble_s + max(0, int(n_frames)) * self.burst_frame_period_s

    def keydown_airtime_s(self, n_frames: int) -> float:
        """Seconds of channel this key-down actually occupies — what :meth:`transmit_burst`
        emits, brackets and pulse-shaping runout included.

        The twin of :meth:`burst_airtime_s`, and the distinction is load-bearing: a receiver
        sizing a decode span wants the modulated part, while anything pricing AIRTIME wants
        this one. :class:`~arq.airtime.CostModel` charged the modulated part only until the
        D1 gate (2026-09-22) — :data:`~arq.airtime.KEYDOWN_BRACKET_S` = **0.41000 s** per
        key-down short at every coherent rung, so every goodput figure derived from it was
        optimistic by that much per key-down. (0.40833 s is the same structure at the retired
        2400 Bd: the RRC runout is ``2*span*sps/fs`` and sps was 20.) It now charges the
        bracket by default and :attr:`~arq.airtime.CostModel.uncharged_keydown_s` reads 0.0 —
        the model-vs-emitter drift class ``CLAUDE.md``'s measurement discipline exists for,
        closed. Asserted against emitted sample counts in
        ``arq/tests/test_pedestal_audit.py``.

        A robust key-down carries exactly one frame and brackets its own silence inside
        :attr:`frame_airtime_s`, so ``n_frames`` there is a count of separate key-downs.
        """
        n = max(0, int(n_frames))
        if self.is_robust:
            o = self.ota                      # one key-down: lead, one preamble, n payloads, tail
            return float(o.cfg.lead_silence_s + o.cfg.tail_silence_s) + self.burst_airtime_s(n) if n else 0.0
        return (self.LEAD_SILENCE_S + self.TAIL_SILENCE_S
                + self.burst_airtime_s(n) + self.shaping_tail_s)

    @property
    def shaping_tail_s(self) -> float:
        """Pulse-shaping runout emitted past the last symbol of a coherent burst.

        Real occupancy carrying no information: the RRC filter's own group delay flushed out
        of the modulator. ``np.convolve`` in :meth:`~modem.passband.PassbandModem.to_audio`
        returns ``n*sps + len(rrc) - 1`` samples for an ``n``-symbol stream and the RRC is
        ``2*span*sps + 1`` long, so the runout is exactly ``2*span*sps`` samples — 0.00833 s
        at the shipped span 10, sps 20, 48 kHz. Derived rather than measured per call, and
        pinned against emitted samples in the tests. Zero on the robust family, whose
        airtime is already emitter truth.
        """
        if self.is_robust:
            return 0.0
        pm = self.ota.pm
        return 2.0 * float(pm.span) * float(pm.sps) / float(self.fs)

    def slots_in_span(self, span_s: float) -> int:
        """Decode slots for audio that starts at or before a burst's preamble: the frames whose
        nominal block ENDS inside it.

        Frame ``i`` occupies ``[preamble_s + i x period, preamble_s + (i+1) x period)`` after the
        preamble, so the count is ``floor((span_s - preamble_s) / period)``. A span holding the
        whole burst holds all n blocks, so it is ≥ n (the pulse-shaping tail, ~8 ms, is shorter than
        a period and cannot push it to n + 1); audio in front of the preamble or after the last
        frame adds ``floor(slack / period)``. Counting a frame that has started but not finished buys
        nothing: its last symbols are not in the span, :meth:`receive_burst` returns ``None`` for it,
        and the resolving decode always runs over the completed capture. (A ``ceil`` "can start"
        count was tried first and bought one decode slot per window: rung 0, burst 1, +26 dB@4k
        moved the A2 median cycle 3.0 → 3.047 s for slots that can hold nothing.)

        A robust train's blocks follow its one preamble at the payload period, as a coherent burst's frames do,
        capped at :data:`ROBUST_TRAIN_CAP`.
        """
        span_s = max(0.0, float(span_s))
        if self.is_robust:
            fit = math.floor((span_s - self.burst_preamble_s) / max(self.burst_frame_period_s, 1e-6) + 1e-9)
            return max(1, min(self.ROBUST_TRAIN_CAP, fit))
        pre = self.burst_preamble_s
        period = max(self.burst_frame_period_s, 1e-6)
        # 1e-9 absorbs float noise on an exact multiple, so a span of exactly n frames is n slots.
        return max(1, math.floor((span_s - pre) / period + 1e-9))

    #: The turn layer's block train on a robust rung (`docs/reference/prd_turn_layer_2026-11-09.md` §3.3, Step 0a): N
    #: code blocks behind one preamble, each block's origin tracked from the one before. Blocks in one train: Burst Len's 5 bits announce 1..31.
    ROBUST_TRAIN_CAP = 31
    #: The two stations' differential sample-clock offset a train's timing tracker is sized for: two sound cards at
    #: ±50 ppm each, with margin (§3.3). Each block searches only this drift over one payload period, plus a sample.
    TRAIN_DRIFT_PPM = 150.0

    @property
    def max_burst_frames(self) -> int:
        """Frames this rung can carry behind ONE acquisition.

        The coherent receiver re-tracks timing per frame from a single preamble, so a burst
        is genuinely one key-down. A robust rung's acquisition serves a train of blocks (:meth:`_receive_robust_train`).
        """
        if self.is_robust:
            return self.ROBUST_TRAIN_CAP
        return 64

    # ---- the air interface --------------------------------------------- #
    def transmit_burst(self, messages) -> np.ndarray:
        """Frames -> keyed passband audio for one key-down."""
        msgs = [np.asarray(m, dtype=int) for m in messages]
        for m in msgs:
            if m.size != self.k:
                raise ValueError(f"frame is {m.size} bits, rung {self.name} carries k={self.k}")
        if self.is_robust:
            if len(msgs) > self.max_burst_frames or not msgs:
                raise ValueError(
                    f"rung {self.name} is robust: at most {self.max_burst_frames} frame(s) per key-down "
                    f"got {len(msgs)}")
            if len(msgs) == 1:
                return self.ota.transmit(msgs[0])  # SplitBaudLink brackets its own silence
            return self.ota.transmit_train(msgs)
        audio, _meta = self.ota.transmit_burst(msgs)
        return self._bracket(audio)

    def _bracket(self, audio: np.ndarray) -> np.ndarray:
        """Add the keying silence the SNR estimator needs and a real PTT chain wants."""
        lead = np.zeros(int(round(self.LEAD_SILENCE_S * self.fs)))
        tail = np.zeros(int(round(self.TAIL_SILENCE_S * self.fs)))
        return np.concatenate([lead, np.asarray(audio, dtype=float), tail])

    def receive_burst(self, audio, n_frames: int = 1, gate_k: float | None = None,
                      fs: float | None = None, known=None, burst_len_of=None):
        """Recorded audio -> (list of :class:`RungRx`, sync info).

        ``known`` is the link layer's a-priori knowledge of the frame's information bits
        (:class:`fec.known_bits.KnownBits` over this rung's ``k``), honoured by the ROBUST
        family's convolutional payload decoder only (`modem/split_baud.py`; receiver-side,
        no wire change, docs/reference/prior_art_phy.md §4). ``None`` — the default and what
        every existing caller passes — is the shipped decode bit-for-bit. A claim handed to a
        coherent rung raises rather than being silently ignored: a caller that
        thinks it is helping the decoder must not be told nothing when it is not.

        Never raises on a bad reception: acquisition failing, or the recording being too
        short for the frames asked for, is an ordinary thing for a receiver to meet on a
        half-duplex link, and the link layer's job is to see a miss, not an exception.

        ``gate_k`` arms the coherent family's CFAR acquisition gate (see
        ``docs/reference/prd_acquisition_gate.md``); the robust family has its own
        acquisition and ignores it.

        ``fs`` is the caller's declaration of the rate ``audio`` is sampled at, and a
        mismatch against this rung's own rate DOES raise -- the one exception to the
        never-raise rule above, because it is not a bad reception, it is a caller wiring
        the wrong rate into the wrong waveform. R1 (docs/reference/engineering_review_
        2026-09-05): the station handed the anchor's 48000 to a 4 kHz robust rung, which
        decodes as silence at a 12x time-scale error rather than as an error. The tripwire
        never fires from :meth:`arq.link.AdaptiveLink.receive`, which resamples per
        candidate rung before it gets here; it fires for a hand-wired caller, which is
        exactly the class of defect the consolidation rule exists to make unrepresentable.
        ``None`` (the default) declares nothing and keeps every existing caller byte-identical.
        """
        if fs is not None and int(round(fs)) != int(round(self.fs)):
            raise ValueError(
                f"audio declared at {float(fs):.0f} Hz but rung {self.rate_idx} "
                f"({self.name}) runs at {float(self.fs):.0f} Hz -- resample before decoding")
        n = int(n_frames)
        if known is not None and not self.is_robust:
            raise ValueError(
                f"a-priori known bits were handed to rung {self.rate_idx} ({self.name}), "
                "which is not a robust rung -- only the split-baud convolutional payload "
                "decodes with a claim")
        if self.is_robust:
            return self._receive_robust(audio, n, known)
        return self._receive_coherent(audio, n, gate_k, burst_len_of)

    def _receive_coherent(self, audio, n: int, gate_k: float | None = None, burst_len_of=None):
        if not (self.whiten_fallback and self.whiten_armed) or self.whiten:
            return self._decode_coherent(self.ota, audio, n, gate_k, burst_len_of)
        # ARMED: a co-channel line was seen in the reply gap, so decode WHITENED FIRST and fall back
        # to the shipped front end -- owner gate 2026-10-05, on `RF-bench` V3 (PRD "V3 on the
        # bench"). Shipped-first put a second decode on the reply's critical path in exactly the
        # windows a carrier was in: the IC-7300's key-down slid 0.2 -> 3.6 s past the peer's 3.24 s
        # window and the sessions were lost with the frames recovered (series B: 0/3 at drive
        # 0.027, always-whiten 2/3). Whitened-first costs a carrier window one decode, as
        # always-whiten does; the shipped retry keeps the union property for the windows where
        # whitening is the worse front end (rung 0 at high SIR, V1). Unarmed windows are untouched.
        out, info = self._decode_coherent(self._whitening_ota(), audio, n, gate_k, burst_len_of)
        got = self._crc_valid(out)
        if got >= n or (self.whiten_fallback_trigger == "none" and got > 0):
            self.whiten_fallback_won += got > 0
            return out, info
        self.whiten_fallback_runs += 1
        out_s, info_s = self._decode_coherent(self.ota, audio, n, gate_k, burst_len_of)
        if self._crc_valid(out_s) > got:
            return out_s, info_s
        self.whiten_fallback_won += got > 0
        return out, info

    def full_lead_list(self):
        """Context: gate 11's second-sweep policy (``OTALink.lead_policy = "sweep"``: slot 0 gets the
        whole lead list, later slots only once a slot proves the rung) on this rung's front ends,
        the shipped one and the whitening twin if built.
        Used only by `AdaptiveLink.receive`'s second sweep, which runs when no pass of the plan
        decoded anything and some burst deferred its alternate leads (`modem.otalink._LeadProof`)."""
        import contextlib  # noqa: PLC0415

        @contextlib.contextmanager
        def _ctx():
            otas = [o for o in (getattr(self, "ota", None), self._white_ota) if o is not None]
            prev = [getattr(o, "lead_policy", "full") for o in otas]
            for o in otas:
                o.lead_policy = "sweep"
            try:
                yield
            finally:
                for o, p in zip(otas, prev):
                    o.lead_policy = p
        return _ctx()

    def _crc_valid(self, out) -> int:
        """CRC-valid frames among a decode's slots -- the only arbiter of which attempt to keep."""
        return sum(1 for r in out if r.bits is not None and self._frame_ok(r.bits))

    def _frame_ok(self, bits) -> bool:
        """Does ``bits`` parse as a frame? The retry chains' only arbiter. A link the station's
        :class:`~arq.link.AdaptiveLink` built for robust control carries its ``frame_ok`` (parsed under the station's
        address, so a short robust CONNECT is judged as its receiver will judge it, 4b); every other link parses
        unseeded, as before."""
        hook = getattr(self, "frame_ok", None)
        if hook is not None:
            return bool(hook(bits))
        from .frame import Frame  # noqa: PLC0415
        return isinstance(Frame.from_bits(np.asarray(bits, dtype=int)), Frame)

    def _whitening_ota(self):
        """The whitening twin of :attr:`ota`, built on first use: same link, modem and
        configuration but ``whiten_qrm=True`` -- receiver-only, so nothing transmitted changes."""
        if self._white_ota is None:
            from dataclasses import replace as _replace  # noqa: PLC0415
            from modem.otalink import OTALink  # noqa: PLC0415
            self._white_ota = OTALink(self._qam_link, self.ota.pm,
                                      _replace(self.ota.cfg, whiten_qrm=True))
            self._white_ota.lead_policy = getattr(self.ota, "lead_policy", "full")
        return self._white_ota

    def _decode_coherent(self, ota, audio, n: int, gate_k: float | None = None,
                         burst_len_of=None):
        recv = ota.receive_burst_fs if self.frac_spaced else ota.receive_burst
        try:
            if burst_len_of is None:
                results, info = recv(audio, self._meta, n, gate_k=gate_k)
            else:
                results, info = recv(audio, self._meta, n, gate_k=gate_k,
                                     burst_len_of=burst_len_of)
        except Exception:
            return [RungRx(None) for _ in range(n)], None
        snr = getattr(info, "snr4k_db", float("nan"))
        # The in-burst Es/N0 a converged frame measured on itself (modem.turbo_qam.inburst_esn0_db) moved from the symbol
        # band to the 4 kHz reference by the gap method's own band rule (N0 in the -3 dB band, which is the symbol
        # rate: modem.otalink._snr_estimates), so both read one scale (prd_coherent_inburst_snr_2026-11-23.md).
        band_db = 10.0 * math.log10(float(ota.pm.symbol_rate) / 4000.0)
        out = []
        for r in results:
            if r is None:
                out.append(RungRx(None, snr4k_db=snr))
                continue
            fn = getattr(r, "inburst_fn", None)
            out.append(RungRx(
                bits=np.asarray(r.message_bits, dtype=int),
                converged=bool(r.converged),
                channel_llr=getattr(r, "channel_llr", None),
                snr4k_db=snr,
                inburst_fn=(None if fn is None else (lambda fn=fn, b=band_db: float(fn()) + b))))
        return out, info

    def _receive_robust(self, audio, n: int, known=None):
        if n > 1 and hasattr(self.ota, "train_soft"):
            return self._receive_robust_train(audio, n, known)
        try:
            if self.is_robust and self.robust_timing_retry and hasattr(self.ota, "retime_soft"):
                bits, info = self._receive_robust_retiming(audio, known)
            elif known is not None:
                bits, info = self.ota.receive(audio, known=known)
            else:
                bits, info = self.ota.receive(audio)
        except Exception:
            return [RungRx(None) for _ in range(n)], None
        snr = getattr(info, "snr4k_db", float("nan"))
        # Floor acquisition locates one frame; any further slot asked for is a miss.
        out = [RungRx(bits=np.asarray(bits, dtype=int), converged=True, snr4k_db=snr,
                      snr4k_inburst_db=getattr(info, "snr4k_inburst_db", float("nan")))]
        out += [RungRx(None, snr4k_db=snr) for _ in range(max(0, n - 1))]
        return out, info

    #: Robust rungs: when the preamble-timed decode fails its frame CRC, re-time the payload
    #: and decode once more (``modem.split_baud.SplitBaudLink.retime_soft``). A frame the
    #: preamble's timing decodes is returned untouched, so this cannot lose one; it costs a
    #: second demodulation on failed windows only. Why (`RF-bench`, 2026-10-01): real SSB radios
    #: delay the 300/420 Hz preamble 1.5-3.5 ms more than the payload, and rung 8's 5 ms symbols
    #: do not survive it -- 0/8 through the IC-7300 -> FTX-1F chain at +17 dB, 8/8 re-timed.
    #: A search on EVERY frame was measured first and rejected: it cost rung 8 17-21 frames in
    #: 128 on a correctly-timed fading channel (`payload_timing_search_2026-10-01.md`).
    robust_timing_retry: bool = True

    #: Robust rungs: when the timing retry fails too, re-time the payload segment by segment
    #: (``modem.split_baud.SplitBaudLink.segment_retime_soft``, BACKLOG 2u D2, owner GO 2026-11-29): the bench's
    #: capture slips mid-frame lost whole rung-14 frames at -12 dB@4k (`r14_onair_losses_2026-11-29.md`). CRC-gated
    #: like the other retries, on failed frames only.
    robust_segment_retime: bool = True

    #: Robust rungs: when the preamble-timed decode AND the timing retry both fail their frame
    #: CRC, re-decode coherently with the channel fitted across the tone comb from the failed
    #: decision (``modem.split_baud.SplitBaudLink.dd_candidates``; owner gate 2026-10-12, PRD
    #: `prd_fst4_robust_rung_2026-10-12.md` §5a). Each pass is accepted only on a valid CRC, so a
    #: frame an earlier stage decodes is untouched and none can be lost. Measured: floors 0.8-2.7
    #: dB deeper on rungs 4/7/8/9 (`sim`), +17% frames on the real-HF corpus; it costs up to
    #: 3 decodes per timing (6 when the search moved the payload) on failed windows only.
    #: DEFAULT ON since the owner gate of 2026-10-13: all three PRD falsifiers pass, and in sessions
    #: it is never worse on any channel (`dd_retry_2026-10-12.md`, `dd_candidate_protosim_2026-10-13.md`).
    #: The station's `--no-robust-dd-retry` turns it off.
    robust_dd_retry: bool = True
    #: The rungs the retry runs on: where it was measured to gain. Rungs 5/6 (7-8 Bd payloads, 2
    #: symbols per 0.3 s fit window) gained 0.17 / 0.08 dB, which does not pay for 3 more decodes of
    #: their long frames (`genie_phase_robust_2026-10-12.md`). Rung 14 joined 2026-10-19 (owner GO,
    #: P-dd26): +1.06 / +1.35 / +0.79 dB on `moderate` / `good` / `poor` on real frames, no frame lost,
    #: 1.35x CPU on failed frames only (`dd_retry_r26_2026-10-17.md`).
    ROBUST_DD_RUNGS = frozenset({4, 7, 8, 9, 14})

    def _receive_robust_train(self, audio, n: int, known=None):
        """``n`` blocks behind one acquisition (§3.3 of the turn-layer PRD). Block 1 is decoded exactly as a lone
        frame; block ``j`` is chained one payload period after block ``j − 1``'s origin and tracked within the
        clocks' drift bound (:data:`TRAIN_DRIFT_PPM`, :meth:`~modem.split_baud.SplitBaudLink.track_offset`), decoded or
        not, so the drift never accumulates to the half symbol where the timing metric aliases. A failed CRC is
        re-timed with the widened window (:meth:`~modem.split_baud.SplitBaudLink.retime_train_soft`); a block that
        fails every retry is a miss and the chain continues from its tracked origin."""
        from .frame import Frame  # noqa: PLC0415
        audio = np.asarray(audio, dtype=float)
        try:
            first = self.ota.receive_soft(audio)
        except Exception:
            return [RungRx(None) for _ in range(n)], None
        period = int(self.ota.payload_samples)
        window = int(math.ceil(self.TRAIN_DRIFT_PPM * 1e-6 * period)) + 1
        out, info0, start, n_end = [], None, first.data_start, n
        for j in range(n):
            if j >= n_end:
                out.append(RungRx(None))
                continue
            if j == 0:
                soft = first
            else:
                chained = start + period
                start = chained + self.ota.track_offset(first.corrected, chained, window)
                soft = self.ota.train_soft(first, start)
            try:
                bits, info, used = self._decode_robust_soft(soft, audio, known, train_block=j > 0)
            except Exception:
                out.append(RungRx(None))
                continue
            info0 = info0 or info
            frame = Frame.from_bits(np.asarray(bits, dtype=int))
            if isinstance(frame, Frame):
                start = used.data_start      # a retry's timing that decoded is the better anchor
                if frame.burst_len and j < frame.burst_len <= n:
                    n_end = frame.burst_len  # the announced length: no decode past the train's last block
            snr = getattr(info, "snr4k_db", float("nan"))
            out.append(RungRx(bits=np.asarray(bits, dtype=int), converged=True, snr4k_db=snr,
                              snr4k_inburst_db=getattr(info, "snr4k_inburst_db", float("nan"))))
        return out, info0

    def _decode_robust_soft(self, soft, audio, known=None, train_block: bool = False):
        """One block's retry chain: the given timing, then the timing search on a failed CRC (a train block with
        the widened window), then the decision-directed retry. Returns ``(bits, info, the soft that produced
        them)``; the CRC is the only arbiter, so a block an earlier stage decodes is never touched."""
        from .frame import Frame  # noqa: PLC0415
        bits, info = self.ota.decode_soft(soft, known=known)
        if self._frame_ok(bits) or not self.robust_timing_retry:
            return bits, info, soft
        again = (self.ota.retime_train_soft(soft) if train_block
                 else self.ota.retime_soft(soft, audio))
        bits2 = None
        if again is not None:
            bits2, info2 = self.ota.decode_soft(again, known=known)
            if self._frame_ok(bits2):
                self.timing_retries_won = getattr(self, "timing_retries_won", 0) + 1
                return bits2, info2, again
        if (self.robust_dd_retry and self.rate_idx in self.ROBUST_DD_RUNGS
                and hasattr(self.ota, "dd_candidates")):
            bases = [(soft, bits)] + ([(again, bits2)] if again is not None else [])
            for base, first in bases:
                # A train block after the first re-estimates its residual CFO (BACKLOG 2g): it inherits the
                # preamble's estimate, which a drifting offset leaves behind by the later blocks.
                for cand in self.ota.dd_candidates(base, first, known=known, track_cfo=train_block):
                    if self._frame_ok(cand):
                        self.dd_retries_won = getattr(self, "dd_retries_won", 0) + 1
                        return cand, self.ota.info_for(base, cand), base
        return bits, info, soft

    def _receive_robust_retiming(self, audio, known=None):
        from .frame import Frame  # noqa: PLC0415 -- the CRC is the only arbiter of a retry
        soft = self.ota.receive_soft(np.asarray(audio, dtype=float))
        bits, info = self.ota.decode_soft(soft, known=known)
        if self._frame_ok(bits):
            return bits, info
        again = self.ota.retime_soft(soft, audio)
        if again is not None:
            bits2, info2 = self.ota.decode_soft(again, known=known)
            if self._frame_ok(bits2):
                self.timing_retries_won = getattr(self, "timing_retries_won", 0) + 1
                return bits2, info2
        if self.robust_segment_retime and hasattr(self.ota, "segment_retime_soft"):
            # D2 (BACKLOG 2u): a slip mid-frame mistimes every later symbol; the payload re-timed per segment.
            seg = self.ota.segment_retime_soft(soft)
            if seg is not None:
                bits3, info3 = self.ota.decode_soft(seg, known=known)
                if self._frame_ok(bits3):
                    self.segment_retimes_won = getattr(self, "segment_retimes_won", 0) + 1
                    return bits3, self.ota.info_for(seg, bits3)
        if (self.robust_dd_retry and self.rate_idx in self.ROBUST_DD_RUNGS
                and hasattr(self.ota, "dd_candidates")):
            # The preamble-timed payload first, as measured; then the re-timed one when the search
            # moved it (real radios deliver the payload early). On a correctly-timed fading channel
            # the search moves 42 of 49 failed rung-20 frames, and DD from there recovers 24 of
            # them against 34 from the preamble's timing (`dd_retry_2026-10-12.md`).
            bases = [(soft, bits)] + ([(again, bits2)] if again is not None else [])
            for base, first in bases:
                for cand in self.ota.dd_candidates(base, first, known=known):
                    if self._frame_ok(cand):
                        self.dd_retries_won = getattr(self, "dd_retries_won", 0) + 1
                        return cand, self.ota.info_for(base, cand)
        return bits, info

    def __repr__(self) -> str:
        return (f"RungLink({self.rate_idx}, {self.name!r}, k={self.k}, "
                f"{'robust' if self.is_robust else 'coherent'}"
                f"{', T/2' if self.frac_spaced else ''})")
