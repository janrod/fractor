"""The one wiring of a station's protocol stack: an :class:`AdaptiveLink`, its :class:`TurnConfig` and its
:class:`TurnSession`, built and wired together in one place (owner GO 2026-11-25, `docs/reference/prd_harnesses_2026-11-25.md`
§2 item 1 and §6; `docs/reference/prd_station_ops_2026-11-25.md` §2a).

Why: the deployable (`scripts/stations/station_v0_03.build`) and the harnesses (`arq.wallclock_sim.build_stations`, which
protosim and the real-PHY sims build through) each assembled the stack themselves, the harness's copy marked "COPIED
VERBATIM ... cannot drift" with no test behind it, and it had drifted (its block-size lookup, the declared turnaround, the
listen guard, listen-before-talk, the no-progress clock and the CW-ID excision were the station's alone). Mercury builds
its simulator from its production state machine (`tests/Makefile:142-143`); this module is that one door.

:class:`StackSettings` holds every setting the build reads, with the station's defaults; it is also the schema the
station's config file is generated from (station design §2a), so each field carries its own documentation. A harness that
deliberately differs from the station sets a field explicitly and declares it in :data:`HARNESS_DIFFERENCES` with its
reason; `scripts/tests/test_one_wiring.py` holds both to that.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Callable

from .link import AdaptiveLink
from .phy import DEFAULT_LADDER, RungLink, session_rungs
from .turn import TurnConfig, TurnRole, TurnSession

__all__ = ["StackSettings", "HARNESS_DIFFERENCES", "NOT_WIRED_IN_HARNESS", "build_stack", "k_of_rate"]


@dataclass(frozen=True)
class StackSettings:
    """Every setting the stack build reads, with the deployable station's default. One field, one setting."""

    #: Receive with the fractionally spaced (T/2) equalizer. Default on since the owner gate: two of three bench radios
    #: need T/2 somewhere and a station cannot choose what the far end transmits (`LESSONS.md`).
    t2: bool = True
    #: Equalizer span override, receiver-only; None keeps each rung's shipped span.
    taps: int | None = None
    #: The U1c ceiling upshift in dB (C3 remedy), controller-only; 0 turns it off.
    ceiling_upshift_db: float = 5.0
    #: Keep both sample-rate families on the ladder (48 kHz coherent, 4 kHz robust). Default on since the owner gate of
    #: 2026-10-06: real DX paths sit below rung 3's floor, where only the robust rungs work. Off restores the one-rate
    #: ladder.
    allow_cross_fs: bool = True
    #: Acquisition-gated receive threshold (skip the turbo decoder on silence); None is off.
    acq_gate_k: float | None = None
    #: Audit every n-th gated window (0 is off).
    acq_gate_audit_n: int = 0
    #: Robust establishment and robust control. Default on (v5 protocol; establishment latches the robust waveform after
    #: a failed coherent CONNECT).
    robust_establish: bool = True
    #: Prewhitening front end against a co-channel carrier, receiver-only, default off (register row `qrm_whiten`).
    whiten: bool = False
    #: The CRC-gated whitening fallback, receiver-only, default off (owner gate 2026-10-04: opt-in).
    whiten_fallback: bool = False
    #: What arms the whitening fallback: "none", or a trigger name the link knows.
    whiten_fallback_trigger: str = "none"
    #: A-priori known-bit decoding: "crawl" (default since owner gate 15, 2026-09-28: the structural claim on the robust
    #: 96-bit blocks, in session only), "session" (opt-in), "off".
    known_bits: str = "crawl"
    #: The robust rungs' CRC-gated decision-directed retry (owner gate 2026-10-12).
    robust_dd_retry: bool = True
    #: Frames in one burst at most (the turn layer's cap; `burst_len` on the wire is 5 bits until v9).
    max_burst: int = 16
    #: The session's cold turnaround in seconds, until the receiver has measured the peer's (frame v9); None is
    #: TurnConfig's default. The deployable sets its own cold value (`station_v0_03.TURNAROUND_COLD_S`).
    turnaround_s: float | None = None
    #: Seconds of guard on every listen window; None keeps TurnConfig's default.
    listen_guard_s: float | None = None
    #: The time-bounded fade hold in seconds (owner gate 2026-09-27); None keeps TurnConfig's 900 s, 0 turns it off.
    fade_hold_s: float | None = None
    #: Seconds without progress before an established session gives up (A2); None keeps TurnConfig's 180 s.
    no_progress_s: float | None = None
    #: Advertise and arm the detected ACK (default on since owner gate 2026-09-30; inert unless both ends advertise it).
    detected_ack: bool = True
    #: Size the detected-ACK search from the measured reply time (H-dack20, default on).
    reply_sized_search: bool = True
    #: Cap the anchor pass in control and idle windows at this many slots (R-anchor); 0 or None is uncapped.
    anchor_slot_cap: int | None = 2

    @classmethod
    def field_names(cls) -> tuple[str, ...]:
        return tuple(f.name for f in fields(cls))


#: Settings where a harness deliberately differs from the station, each with its reason. `build_stations` may differ
#: from :class:`StackSettings`' defaults only by these (`scripts/tests/test_one_wiring.py`).
HARNESS_DIFFERENCES: dict[str, str] = {
    "t2": "AdaptiveLink's constructor default stays symbol-spaced so the sims, the tests and the published corpus are "
          "unchanged (LESSONS.md, the T/2 default); a harness passes frac_spaced to test T/2",
    "robust_establish": "the harness's robust_control argument, default off, so a coherent-only simulated session is "
                        "the base case; protosim and the deep-fade studies turn it on explicitly",
    "known_bits": "protosim models known-bit decoding in its own PHY model; the real-PHY harness keeps the link's "
                  "'off' so its frame outcomes stay comparable to the chain surfaces",
    "allow_cross_fs": "the harness takes an explicit rung list (or the session ladder), not the station's filter",
    "max_burst": "a per-call argument of the harness (its default equals the station's 16)",
    "fade_hold_s": "a per-call argument of the harness (its default equals TurnConfig's)",
}


#: Station-side sensors and hooks the harness does not wire, each with its reason (not settings: the station builds them
#: from its hardware or its history and hands them to :func:`build_stack` or attaches them after).
NOT_WIRED_IN_HARNESS: dict[str, str] = {
    "listen-before-talk detector": "an energy detector on the station's audio; the harness keys into a simulated medium "
                                   "with no other occupant (BACKLOG 4e: the lockstep harness can host one)",
    "cold turnaround": "the station starts at its own cold value (TURNAROUND_COLD_S); harness sessions start at "
                       "TurnConfig's default unless a test sets turnaround_s, and both adopt the measured one",
    "CW-ID excision": "the harness keys no CW station ID, so there is nothing to excise",
    "session clock": "the harness's virtual clock, wired by WallClockSim.run",
}


def k_of_rate(link: AdaptiveLink, rate_idx: int) -> int:
    """Block size ``k`` for a wire ``rate_idx``, total over the whole 5-bit field.

    ``rate_idx`` is 5 bits (0..31) and the ladder is shorter, so a CRC-valid frame from a longer-ladder peer names a
    rung this cannot price (todo 2.4). ``TurnSession._on_frames`` treats an ``IndexError``/``KeyError``/``ValueError``
    from here as *rung unchanged*; a ``None`` answer would instead clear the out-of-order hold on every foreign frame,
    so the off-ladder case must signal, and the bound is asserted here rather than left to ``RungLink``.
    """
    if not 0 <= rate_idx < len(DEFAULT_LADDER):
        raise IndexError(f"rate_idx {rate_idx} outside the {len(DEFAULT_LADDER)}-rung ladder")
    return link.link(rate_idx).k


def build_stack(settings: StackSettings, *, role: TurnRole, session_id: int, data: bytes = b"",
                callsign: str = "", target: str = "", declared_doppler: float | None = None,
                stream: bool = False, idle_close_s: float = 0.0,
                channel_busy_for: Callable | None = None, calibrated_drive: bool = False,
                rungs: list[int] | None = None, link_kwargs: dict | None = None,
                turn_overrides: dict | None = None, link_cls: Callable | None = None) -> tuple[AdaptiveLink, TurnSession]:
    """The link, its turn configuration and its session, wired: the station's wiring, the only one.

    Per-session inputs (the role, the payload, the session id, the identities, a
    listen-before-talk detector's factory, called with the link once it exists and returning the callback or ``None``)
    are arguments; settings are :class:`StackSettings`. ``rungs`` overrides the ladder
    (a harness's explicit list); ``link_kwargs`` passes link options no station exposes (a harness's ``chase`` /
    ``adaptive`` / ``pricing`` arms), never a setting :class:`StackSettings` holds. ``turn_overrides`` replaces
    `TurnConfig` fields after the build (an instrument hook: protosim's A/Bs of TurnConfig candidates). ``link_cls``
    builds the link in place of :class:`AdaptiveLink`, with the same keyword arguments (protosim's statistical
    `StatAdaptiveLink`, an instrument's laddered factory). It is passed, never swapped in by reassigning a module's
    ``AdaptiveLink``: such a swap aims at a name this function does not read, and on 2026-11-25 protosim's swap of
    `wallclock_sim.AdaptiveLink` silently built real links once the build moved here (25 tests failed;
    `scripts/tests/test_one_wiring.py` now refuses the pattern).
    """
    s = settings
    if rungs is None and not s.allow_cross_fs:
        all_rungs = session_rungs()
        anchor_fs = RungLink(all_rungs[0]).fs
        rungs = [r for r in all_rungs if RungLink(r).fs == anchor_fs]
    extra = dict(link_kwargs or {})
    clash = set(extra) & {"frac_spaced", "n_taps", "ceiling_upshift_db", "rungs", "acq_gate_k", "acq_gate_audit_n",
                          "robust_control", "whiten", "whiten_fallback", "whiten_fallback_trigger", "known_bits",
                          "robust_dd_retry"}
    if clash:
        raise ValueError(f"link_kwargs may not carry settings StackSettings holds: {sorted(clash)}")
    make_link = link_cls or AdaptiveLink
    link = make_link(frac_spaced=s.t2, n_taps=s.taps, ceiling_upshift_db=float(s.ceiling_upshift_db or 0.0),
                     rungs=rungs, acq_gate_k=s.acq_gate_k, acq_gate_audit_n=s.acq_gate_audit_n,
                     robust_control=s.robust_establish, whiten=s.whiten, whiten_fallback=s.whiten_fallback,
                     whiten_fallback_trigger=s.whiten_fallback_trigger, known_bits=s.known_bits,
                     robust_dd_retry=s.robust_dd_retry, **extra)
    # `frame_airtime_s` stays the anchor's number in every configuration (the running floor `_listen_for` and
    # `_max_frames` widen from); the robust worst case is `cold_start_frame_airtime_s`, read per window from the link
    # (H-ctl: the reply to its own last CONNECT), consulted only until the peer's first frame decodes.
    channel_busy = channel_busy_for(link) if channel_busy_for is not None else None
    turnaround = float(s.turnaround_s) if s.turnaround_s else None
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     cold_start_frame_airtime_s=link.cold_start_airtime_s,
                     max_burst_frames=s.max_burst,
                     adaptive_burst_cap=s.max_burst,
                     k_of_rate=lambda r: k_of_rate(link, r),
                     airtime_of_rate=link.rung_worst_frame_airtime_s,
                     **({"turnaround_s": turnaround} if turnaround else {}),
                     **({"listen_guard_s": float(s.listen_guard_s)} if s.listen_guard_s else {}),
                     **({"channel_busy": channel_busy} if channel_busy is not None else {}),
                     **({"fade_hold_s": float(s.fade_hold_s)} if s.fade_hold_s is not None else {}),
                     **({"no_progress_s": float(s.no_progress_s)} if s.no_progress_s is not None else {}))
    if turn_overrides:
        from dataclasses import replace as _replace
        cfg = _replace(cfg, **turn_overrides)
    # The detected ACK is a 48 kHz chip sequence (`DackPhy.KEY_FS`): a ladder that captures below it cannot hear one
    # (0 of 36 keyed ACKs detected at -10 dB@4k on a rung-6-only ladder, 2026-10-17), so such a stack falls back to the
    # coded acknowledgement frame. The station's mixed ladder always captures at 48 kHz.
    from .link import DackPhy
    dack = bool(s.detected_ack) and float(link.capture_fs) >= float(DackPhy.KEY_FS)
    sess = TurnSession(role, data=b"" if stream else data, session_id=session_id, k=link.k, config=cfg,
                       callsign=callsign, declared_doppler=declared_doppler, detected_ack=dack,
                       target=target or "", stream=stream, idle_close_s=float(idle_close_s or 0.0),
                       calibrated_drive=bool(calibrated_drive))
    # The detected ACK's detector is armed off this session: the capability agreed with the peer and a burst of ours in
    # flight (inert unless both ends advertise CAP_DETECTED_ACK).
    link.detected_ack_armed_fn = lambda: sess.detected_ack_listen and bool(sess._sent)
    # The short robust CONNECT's CRC is seeded by the addresses (4b): this station's callsign and, on a caller, the
    # station it named, read at parse time so the first idle window can already hear a call.
    from .frame import ConnectAddress
    link.connect_address_fn = lambda: ConnectAddress.of(
        sess.callsign, sess.target_callsign if sess.role is TurnRole.INITIATOR else "")
    link.reply_sized_search = bool(s.reply_sized_search)
    link.anchor_slot_cap = s.anchor_slot_cap or None
    return link, sess
