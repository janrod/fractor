"""Pedestal audit — where a delivered bit's airtime actually goes.

An instrument, not a design change (``CLAUDE.md``, "instruments and defect fixes are not
gated"). It exists to answer one question with numbers instead of adjectives: the master
plan says Fractor is ~3.8x behind PACTOR-4 on **delivered** throughput while the PHY gap is
only ~22%, so the deficit lives in the pedestal — framing, acquisition, keying silence, the
acknowledgement and the turnaround. This module prices each of those, in seconds and in
delivered bps, at a **stated operating point**.

Two layers, and the split is deliberate.

*Geometry* (:class:`RungGeometry`) is read off the PHY that actually flies —
:class:`arq.phy.RungLink` — never off :class:`arq.airtime.CostModel`. The last time this
project let a model and an implementation describe the same burst structure separately they
drifted and every published goodput figure came out optimistic (``CLAUDE.md``, "Measurement
discipline"). An audit whose numbers came from the model could not see a gap *in* the model,
which is exactly the class of defect it is pointed at. ``test_pedestal_audit.py`` asserts the
geometry against emitted samples.

*Accounting* (:class:`Ledger`) splits a key-down into six disjoint components that sum to its
airtime::

    payload | header_crc | pad | preamble | silence | turnaround

``payload`` is the only one that carries user bytes. Everything else is the pedestal. The
block's seconds are split by bits, which is exact: a block is a fixed duration carrying
exactly ``k`` bits, so a bit's worth of airtime is ``block_s / k`` wherever it sits.

Counterfactual pricing is the point of recording key-downs rather than a single total: the
same recorded session can be re-priced under a different assumption
(:class:`PricingOptions`) and the delta *is* the price of that assumption. No assumption is
changed anywhere else in the repo by doing this — the recorded session is fixed, and only its
bill changes.

**Every number this module produces carries its operating point.** A ratio without one is the
error this project has made three times (``CLAUDE.md``); :meth:`Ledger.describe` and
:class:`SessionAudit` therefore carry the rung, the burst size and the FER alongside the
figure.

PARKED: an instrument, not a station capability — the same shape as
:mod:`modem.carrier_channel` and :mod:`modem.wideband_channel`. The station transmits and
decodes; it does not audit its own airtime, and nothing on
``scripts/stations/station_v0_03.py``'s import closure calls anything here. It lives in
``arq/`` to consume :class:`arq.turn.TurnSession` and :class:`arq.phy.RungLink` directly
rather than fork their arithmetic, which is exactly the property that makes the audit worth
trusting. Run it with ``python -m arq.pedestal_audit``. **Needs a ``parked`` row in
``scripts/tests/reachability.py``** (that file is owned elsewhere; the row's ``why`` is this
paragraph). Findings and the four gated proposals:
``docs/reference/prd_pedestal_2026-09-21.md``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import lru_cache

from .airtime import CostModel
from .frame import HEADER_BITS, Frame, FrameType
from .turn import TurnConfig, TurnRole, TurnSession

__all__ = [
    "FRAME_OVERHEAD_BITS", "COMPONENTS", "PEDESTAL_COMPONENTS",
    "RungGeometry", "rung_geometry", "PricingOptions", "KeyDown", "Ledger",
    "price_keydown", "price_keydowns", "cycle_ledger", "SessionAudit", "audit_session",
    "anchor_types", "counterfactuals", "cost_model_gap_s",
    "REPEAT_FIELDS",
]

#: Header + CRC on every frame, whatever it carries (``arq.frame``: 72-bit v4 header, CRC-16).
FRAME_OVERHEAD_BITS = HEADER_BITS + 16

#: The six disjoint slices a key-down's airtime is cut into, in report order.
COMPONENTS = ("payload", "header_crc", "pad", "preamble", "silence", "turnaround")

#: Header fields a repeat could move, in wire order. A Chase-combinable repeat moves none of
#: them (``prd_turn_protocol.md`` M4/M8): the combiner sums LLRs, so two looks must be the
#: same codeword or the sum decodes to CRC-garbage.
REPEAT_FIELDS = ("seq", "ack_seq", "rate_idx", "snr_q", "cmd_rung", "cmd_count", "cmd_tier", "session_id",
                 "more_fragments", "compressed", "end_of_turn", "more_queued",
                 "stream_complete", "burst_len")

#: Everything that is not delivered user bytes. ``pedestal_share`` is one minus the payload share.
PEDESTAL_COMPONENTS = tuple(c for c in COMPONENTS if c != "payload")


def anchor_types() -> frozenset:
    """Frame types an all-control key-down flies at the ANCHOR rung, not the data rung.

    Imported from :mod:`arq.link` rather than restated, because the routing rule is that
    module's (M7, ``prd_turn_protocol.md``) and a second copy here is precisely the drift this
    project has already paid for once. KEEPALIVE is deliberately NOT in the set — it is the
    steady-state acknowledgement carrier and anchoring it was measured to cost ~13–18 % of
    goodput at +12 dB / burst 8–16 / 3703 bps (M7 review B).
    """
    from .link import _ANCHOR_TYPES

    return _ANCHOR_TYPES


# --------------------------------------------------------------------------- #
# Geometry, read off the PHY that flies
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class RungGeometry:
    """What one rung actually emits, in seconds — emitter truth, not a model estimate.

    Every field is derived from :class:`arq.phy.RungLink`, the object the station keys
    through. ``silence_s`` is the keying bracket :meth:`arq.phy.RungLink._bracket` prepends
    and appends (coherent family) or the waveform's own configured bracket (floor/robust);
    ``shaping_tail_s`` is the pulse-shaping runout past the last symbol. Both are real
    emitted channel occupancy and neither is in :class:`~arq.airtime.CostModel`
    (see :data:`arq.airtime.CostModel.uncharged_keydown_s`).
    """

    rate_idx: int
    name: str
    k: int
    fs: float
    info_bps: float
    #: One acquisition preamble per key-down (0 on the floor/robust family: their preamble
    #: lives inside the frame airtime, which their own acquirer locates one frame per key-down).
    preamble_s: float
    #: Spacing of consecutive frames inside one key-down (a whole number of symbols).
    frame_period_s: float
    #: Keying silence bracketing the key-down (lead + tail).
    silence_s: float
    #: Pulse-shaping runout past the last symbol of the burst.
    shaping_tail_s: float
    #: True for the floor/robust family: acquisition locates exactly one frame per key-down.
    single_frame_keydown: bool

    def burst_audio_s(self, n_frames: int) -> float:
        """Seconds of keyed audio for ``n_frames`` in one key-down, brackets included.

        Asserted against ``RungLink.transmit_burst(...).size / fs`` in the tests — that
        assertion is the whole reason this class exists rather than a second arithmetic.
        """
        n = max(0, int(n_frames))
        if self.single_frame_keydown:
            # One frame per key-down; n frames are n separate key-downs.
            return n * (self.silence_s + self.frame_period_s)
        return self.silence_s + self.preamble_s + n * self.frame_period_s + self.shaping_tail_s


@lru_cache(maxsize=None)
def rung_geometry(rate_idx: int) -> RungGeometry:
    """Measure one rung's emitted geometry. Cached — building a coherent rung costs ~1.5 s."""
    from .phy import RungLink
    from .rate_control import DEFAULT_LADDER

    link = RungLink(int(rate_idx))
    plan = DEFAULT_LADDER[int(rate_idx)]
    if link.is_robust:
        # Floor/robust: the acquisition preamble and the keying silence are both already
        # inside `frame_airtime_s` (FloorOTALink / SplitBaudLink bracket their own), so the
        # split reports them as one frame period and no separate preamble.
        return RungGeometry(
            rate_idx=int(rate_idx), name=link.name, k=link.k, fs=float(link.fs),
            info_bps=float(plan.info_bps), preamble_s=0.0,
            frame_period_s=float(link.frame_airtime_s), silence_s=0.0, shaping_tail_s=0.0,
            single_frame_keydown=True)
    # Every term comes from the RungLink itself, so the audit has no second arithmetic that
    # could drift from the modulator. `keydown_airtime_s` is the sum, and the tests assert it
    # against real emitted sample counts.
    return RungGeometry(
        rate_idx=int(rate_idx), name=link.name, k=int(link.k), fs=float(link.fs),
        info_bps=float(plan.info_bps),
        preamble_s=float(link.burst_preamble_s),
        frame_period_s=float(link.burst_frame_period_s),
        silence_s=float(link.LEAD_SILENCE_S + link.TAIL_SILENCE_S),
        shaping_tail_s=float(link.shaping_tail_s), single_frame_keydown=False)


# --------------------------------------------------------------------------- #
# Accounting
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class PricingOptions:
    """What a re-pricing run assumes. The default is what the station does TODAY.

    Every non-default is a counterfactual: flipping one and re-pricing the *same* recorded
    key-downs gives the price of that assumption, with nothing else moving.

    Parameters
    ----------
    charge_silence:
        Charge the keying bracket the PHY emits. Default True because it is on the air —
        :class:`~arq.airtime.CostModel` does not charge it, which is what
        ``uncharged_keydown_s`` exists to pin.
    charge_turnaround:
        Charge ``turnaround_s`` between consecutive key-downs. Default True. The published
        delivered-goodput figure (``docs/RESULTS.md``) charges keyed audio only, so setting
        this False reproduces that convention.
    preamble_per_frame:
        Pay one acquisition preamble per FRAME rather than one per key-down. The
        counterfactual for "is burst acquisition actually happening?" — the gap between this
        and the default is what bursting buys.
    anchor_rung:
        Rung an all-control key-down flies at (M7). ``None`` prices every key-down at its
        own recorded rung.
    turnaround_s:
        Seconds of dead air per direction change.
    """

    charge_silence: bool = True
    charge_turnaround: bool = True
    preamble_per_frame: bool = False
    anchor_rung: int | None = None
    turnaround_s: float = 0.5


@dataclass(frozen=True)
class KeyDown:
    """One key-down as it was actually built — what flew, not what a model assumed.

    ``payload_bits`` counts user bytes only (``len(frame.payload) * 8`` summed over the
    burst); ``frames`` is the slot count; ``all_control`` marks a burst carrying no DATA,
    which is what a compact control waveform could replace. Whether it flies at the ANCHOR
    is a different question — see ``anchored``.
    """

    rate_idx: int
    frames: int
    payload_bits: int
    all_control: bool
    #: True when EVERY frame is anchor-class or marked ``robust`` — the exact condition
    #: :meth:`arq.link.AdaptiveLink.transmit` keys the ANCHOR rung on, rather than
    #: ``tx_rung``. It is NOT the same as ``all_control``: a plain KEEPALIVE is a
    #: control-only burst that flies at the data rung, and anchoring it was measured to cost
    #: ~13-18 % of goodput at +12 dB / burst 8-16 / 3703 bps (M7 review B). Pricing the two
    #: as one would put the anchor's 1.2 s block under every acknowledgement of a transfer.
    anchored: bool = False
    #: Frame types in the burst, for reporting. Not load-bearing in the pricing.
    kinds: tuple[str, ...] = ()


@dataclass(frozen=True)
class Ledger:
    """Airtime cut into six disjoint components. Sums are exact, not approximate."""

    payload_s: float = 0.0
    header_crc_s: float = 0.0
    pad_s: float = 0.0
    preamble_s: float = 0.0
    silence_s: float = 0.0
    turnaround_s: float = 0.0
    keydowns: int = 0
    frames: int = 0
    payload_bits: int = 0
    #: User bytes the *receiver* ended up with. Set by the session audit; a bare key-down
    #: ledger leaves it at 0 and :attr:`delivered_bps` then falls back to what was offered.
    delivered_bytes: int = 0

    def __add__(self, other: "Ledger") -> "Ledger":
        # Keyword-built from COMPONENTS so the six slices cannot silently reorder against the
        # field list — the report, the shares and this sum all read the same tuple.
        return Ledger(**{f"{c}_s": getattr(self, f"{c}_s") + getattr(other, f"{c}_s")
                         for c in COMPONENTS},
                      keydowns=self.keydowns + other.keydowns,
                      frames=self.frames + other.frames,
                      payload_bits=self.payload_bits + other.payload_bits,
                      delivered_bytes=self.delivered_bytes + other.delivered_bytes)

    @property
    def total_s(self) -> float:
        return sum(getattr(self, f"{c}_s") for c in COMPONENTS)

    @property
    def delivered_bps(self) -> float:
        """Delivered user bits per second of channel occupancy.

        Uses :attr:`delivered_bytes` when the audit set it (retransmissions then correctly
        cost airtime without delivering), otherwise the offered ``payload_bits``.
        """
        if self.total_s <= 0:
            return 0.0
        bits = self.delivered_bytes * 8 if self.delivered_bytes else self.payload_bits
        return bits / self.total_s

    def share(self, component: str) -> float:
        """Fraction of total airtime one component takes. 0.0 on an empty ledger."""
        if component not in COMPONENTS:
            raise KeyError(f"{component!r} is not one of {COMPONENTS}")
        return (getattr(self, f"{component}_s") / self.total_s) if self.total_s > 0 else 0.0

    @property
    def shares(self) -> dict[str, float]:
        return {c: self.share(c) for c in COMPONENTS}

    @property
    def pedestal_share(self) -> float:
        """Everything that is not delivered user bytes."""
        return sum(self.share(c) for c in PEDESTAL_COMPONENTS)

    def describe(self, context: str = "") -> str:
        """One line per component with its share — always emitted WITH its operating point."""
        head = f"ledger [{context}]" if context else "ledger"
        rows = [f"{head}: total {self.total_s:.3f} s, {self.delivered_bps:.1f} delivered bps, "
                f"{self.keydowns} key-downs, {self.frames} frames"]
        rows += [f"  {c:<11} {getattr(self, f'{c}_s'):8.3f} s  {self.share(c):6.1%}"
                 for c in COMPONENTS]
        rows.append(f"  {'PEDESTAL':<11} {self.total_s - self.payload_s:8.3f} s  "
                    f"{self.pedestal_share:6.1%}")
        return "\n".join(rows)


def price_keydown(kd: KeyDown, opts: PricingOptions | None = None,
                  *, first: bool = False) -> Ledger:
    """Cut one key-down's airtime into components under ``opts``.

    ``first`` suppresses the turnaround charge: the first transmission of a session follows
    no direction change. Every subsequent key-down is preceded by one.
    """
    opts = opts or PricingOptions()
    rung = kd.rate_idx
    if kd.anchored and opts.anchor_rung is not None:
        rung = int(opts.anchor_rung)
    geo = rung_geometry(rung)
    n = max(0, int(kd.frames))
    turn = 0.0 if first or not opts.charge_turnaround else float(opts.turnaround_s)

    # Block seconds split by bits. Exact: a block is a fixed duration carrying exactly k bits.
    per_bit = geo.frame_period_s / max(geo.k, 1)
    header_bits = n * FRAME_OVERHEAD_BITS
    payload_bits = int(kd.payload_bits)
    pad_bits = max(0, n * geo.k - header_bits - payload_bits)

    if geo.single_frame_keydown:
        # Floor/robust: acquisition AND the keying bracket are both inside `frame_period_s`
        # (FloorOTALink / SplitBaudLink emit their own), so `geo.silence_s` is 0 and the
        # silence counterfactual is inert here by construction rather than by omission.
        pre = 0.0
        sil = n * geo.silence_s if opts.charge_silence else 0.0
    else:
        pre = geo.preamble_s * (n if opts.preamble_per_frame else 1)
        pre += geo.shaping_tail_s      # runout is emitted energy with no information in it
        sil = geo.silence_s if opts.charge_silence else 0.0

    return Ledger(payload_s=payload_bits * per_bit,
                  header_crc_s=header_bits * per_bit,
                  pad_s=pad_bits * per_bit,
                  preamble_s=pre, silence_s=sil, turnaround_s=turn,
                  keydowns=1, frames=n, payload_bits=payload_bits)


def price_keydowns(keydowns, opts: PricingOptions | None = None,
                   *, delivered_bytes: int = 0) -> Ledger:
    """Price a whole recorded session. The first key-down pays no turnaround."""
    total = Ledger(delivered_bytes=int(delivered_bytes))
    for i, kd in enumerate(keydowns):
        total = total + price_keydown(kd, opts, first=(i == 0))
    return total


def cycle_ledger(rate_idx: int, burst_frames: int,
                 opts: PricingOptions | None = None,
                 *, ack_rate_idx: int | None = None) -> Ledger:
    """Price ONE steady-state turn: a DATA burst, the peer's one-frame reply, two turnarounds.

    The reply is a KEEPALIVE carrying the cumulative acknowledgement — what the turn protocol
    actually sends every turn of a transfer (``arq/turn.py`` ``_build_burst``'s IDLE branch;
    KEEPALIVE is deliberately *not* anchor-class, M7 review B). It is a full padded block,
    which is the 100 %-of-a-data-frame anomaly this module exists to price.

    ``ack_rate_idx`` overrides the reply's rung for the case where the reply really is an
    anchor-class ACK (teardown), so the two prices can be compared without pretending they
    are the same turn.
    """
    opts = opts or PricingOptions()
    geo = rung_geometry(rate_idx)
    payload_per_frame = max(0, geo.k - FRAME_OVERHEAD_BITS)
    data = KeyDown(rate_idx=rate_idx, frames=int(burst_frames),
                   payload_bits=int(burst_frames) * payload_per_frame,
                   all_control=False, anchored=False, kinds=("DATA",))
    # The steady-state reply is a KEEPALIVE, which is NOT anchor-class, so it flies at the
    # data rung. `ack_rate_idx` is how a caller prices the teardown ACK instead.
    ack = KeyDown(rate_idx=rate_idx if ack_rate_idx is None else int(ack_rate_idx),
                  frames=1, payload_bits=0, all_control=True,
                  anchored=ack_rate_idx is not None, kinds=("KEEPALIVE",))
    # Both turnarounds belong to the cycle: one before the reply, one back to the sender.
    return (price_keydown(data, opts, first=True)
            + price_keydown(ack, opts)
            + Ledger(turnaround_s=opts.turnaround_s if opts.charge_turnaround else 0.0))


# --------------------------------------------------------------------------- #
# Session audit — drive the real state machine, record what it keys
# --------------------------------------------------------------------------- #

@dataclass
class SessionAudit:
    """A recorded session plus everything needed to re-price it.

    ``repeats`` / ``verbatim_repeats`` measure the Chase-combining precondition directly: a
    DATA frame put on air more than once is a repeat, and it is combinable only if the bytes
    are identical to the earlier look (``prd_turn_protocol.md`` M8). The ratio is the answer
    to "are repeats bit-identical?" — measured, not assumed.
    """

    rate_idx: int
    fer: float
    seed: int
    offered_bytes: int
    delivered_bytes: int
    bit_exact: bool
    clean_close: bool
    keydowns: list[KeyDown] = field(default_factory=list)
    frames_on_air: int = 0
    data_frames_on_air: int = 0
    repeats: int = 0
    verbatim_repeats: int = 0
    burst_sizes: list[int] = field(default_factory=list)
    #: Why a repeat was not bit-identical: the tuple of header fields that moved between the
    #: first look and the repeat -> how many repeats moved exactly those. This is the whole
    #: diagnosis of "is Chase fed a combinable repeat?", and it is a measurement rather than
    #: an argument: M8's cache freezes `snr_q`/the command/`ack_seq`, so anything still
    #: appearing here is a field M8 did not (or could not) freeze.
    repeat_diffs: dict[tuple[str, ...], int] = field(default_factory=dict)

    @property
    def context(self) -> str:
        """The operating point, so no ratio from this audit can be quoted without one."""
        bursts = self.burst_sizes or [0]
        return (f"rung {self.rate_idx}, {self.offered_bytes} B offered, FER {self.fer:.2f}, "
                f"seed {self.seed}, burst {min(bursts)}-{max(bursts)}")

    @property
    def verbatim_fraction(self) -> float:
        return (self.verbatim_repeats / self.repeats) if self.repeats else float("nan")

    def ledger(self, opts: PricingOptions | None = None) -> Ledger:
        return price_keydowns(self.keydowns, opts, delivered_bytes=self.delivered_bytes)


def _loss_mask(n: int, fer: float, rng) -> list[bool]:
    """True = the frame decoded. Independent per frame, which is the selective-repeat model
    :meth:`arq.airtime.CostModel.goodput_bps` already assumes; it is NOT a fading model."""
    return [bool(x) for x in (rng.random(n) >= float(fer))]


def audit_session(payload: bytes, *, rate_idx: int = 0, fer: float = 0.0, seed: int = 0,
                  config: TurnConfig | None = None, snr_db: float = 20.0,
                  doppler_hz: float | None = 0.3, max_steps: int = 2000,
                  compress: bool = True) -> SessionAudit:
    """Run a real two-station :class:`~arq.turn.TurnSession` pair and record every key-down.

    No PHY and no channel simulation: frames are dropped by an independent Bernoulli mask, so
    the run is fast, deterministic and exercises the *protocol's* airtime rather than a
    particular waveform's error behaviour. That is the right instrument for pricing the
    pedestal — the question is how many seconds the turn structure spends per delivered byte,
    and the answer must not be entangled with a FER surface.

    The rung is held fixed (both ends are constructed at ``rate_idx``'s block size and no rate
    control runs), because a moving rung would make every share in the ledger a blend of
    operating points — the error ``CLAUDE.md`` names three times.
    """
    import numpy as np

    geo = rung_geometry(rate_idx)
    cfg = config or TurnConfig(frame_airtime_s=geo.frame_period_s + geo.preamble_s)
    rng = np.random.default_rng(seed)

    a = TurnSession(TurnRole.INITIATOR, data=payload, session_id=42, k=geo.k,
                    config=cfg, rate_idx=rate_idx, compress=compress,
                    declared_doppler=doppler_hz)
    b = TurnSession(TurnRole.RESPONDER, session_id=42, k=geo.k, config=cfg,
                    rate_idx=rate_idx, compress=compress, declared_doppler=doppler_hz)

    audit = SessionAudit(rate_idx=rate_idx, fer=float(fer), seed=int(seed),
                         offered_bytes=len(payload), delivered_bytes=0,
                         bit_exact=False, clean_close=False)
    seen: dict[int, Frame] = {}          # DATA seq -> its most recent look

    action = a.start()
    tx, rx = a, b
    for _ in range(int(max_steps)):
        if a.done and b.done:
            break
        heard: list[Frame | None] = []
        if action.frames:
            kinds = tuple(f.type.name for f in action.frames)
            all_control = all(f.type is not FrameType.DATA for f in action.frames)
            # `AdaptiveLink.transmit`'s own rule, not a paraphrase of it.
            anchor = anchor_types()
            anchored = all(f.type in anchor or getattr(f, "robust", False)
                           for f in action.frames)
            audit.keydowns.append(KeyDown(
                rate_idx=rate_idx,
                frames=len(action.frames),
                payload_bits=sum(len(f.payload) * 8 for f in action.frames
                                 if f.type is FrameType.DATA),
                all_control=all_control, anchored=anchored,
                kinds=kinds))
            audit.frames_on_air += len(action.frames)
            audit.burst_sizes.append(len(action.frames))
            for f in action.frames:
                if f.type is not FrameType.DATA:
                    continue
                audit.data_frames_on_air += 1
                prior = seen.get(f.seq)
                seen[f.seq] = f
                if prior is None:
                    continue
                audit.repeats += 1
                if prior.to_bytes() == f.to_bytes():
                    audit.verbatim_repeats += 1
                    continue
                moved = tuple(n for n in REPEAT_FIELDS if getattr(prior, n) != getattr(f, n))
                audit.repeat_diffs[moved] = audit.repeat_diffs.get(moved, 0) + 1
            ok = _loss_mask(len(action.frames), fer, rng)
            heard = [f if good else None for f, good in zip(action.frames, ok)]
        # The deployed split (`RESULTS.md`, cold-start fix 2026-09-07): ingest the window,
        # then build. No rate control runs here, so there is nothing between the two.
        rx.ingest(heard, snr_db, doppler_hz)
        action = rx.advance()
        tx, rx = rx, tx

    audit.delivered_bytes = len(b.received_data())
    audit.bit_exact = b.received_data() == payload
    audit.clean_close = bool(a.done and b.done)
    return audit


def counterfactuals(audit: SessionAudit,
                    base: PricingOptions | None = None) -> dict[str, Ledger]:
    """Price one recorded session under each pedestal assumption, one at a time.

    The delta from ``"as built"`` is that assumption's price, in seconds and in delivered bps.
    Nothing but the assumption moves: the key-downs are the ones the protocol really built.
    """
    base = base or PricingOptions()
    out = {"as built": audit.ledger(base)}
    out["no keying silence"] = audit.ledger(replace(base, charge_silence=False))
    out["no turnaround (RESULTS convention)"] = audit.ledger(
        replace(base, charge_turnaround=False))
    out["acquisition per frame"] = audit.ledger(replace(base, preamble_per_frame=True))
    return out


def cost_model_gap_s(rate_idx: int, n_frames: int = 1,
                     cost: CostModel | None = None) -> float:
    """Seconds of a key-down the PHY emits and :class:`~arq.airtime.CostModel` does not charge.

    The model-vs-emitter cross-check, as a number rather than a passing test: positive means
    the model under-charges, and every goodput figure derived from it is optimistic by that
    much. See :data:`arq.airtime.CostModel.uncharged_keydown_s`, which is this quantity
    stated by the model itself, and the test that pins the two together.

    The comparison is against whatever model the LADDER uses for that rung, which is not one
    function: :func:`arq.phy.rung_airtime_s` prices a robust crawl rung off the split-baud
    emitter (silence already inside it) and only the coherent/floor rungs through
    :class:`~arq.airtime.CostModel`. Comparing a crawl rung to ``CostModel.burst_s`` measures
    a model nothing uses and reads 8.3 s at rung 4.
    """
    from .phy import rung_airtime_s
    from .rate_control import DEFAULT_LADDER

    geo = rung_geometry(rate_idx)
    n = max(0, int(n_frames))
    if DEFAULT_LADDER[int(rate_idx)].robust_config is not None:
        return geo.burst_audio_s(n) - n * rung_airtime_s(int(rate_idx))
    cost = cost or CostModel(k=geo.k)
    return geo.burst_audio_s(n) - cost.burst_s(rate_idx, n)


# --------------------------------------------------------------------------- #
# Runnable report:  python -m arq.pedestal_audit
# --------------------------------------------------------------------------- #

def _incompressible(n: int, seed: int = 7) -> bytes:
    """Printable ASCII with no structure — a payload the compressor cannot flatter.

    ``RESULTS.md`` records what a repeated template does to a throughput figure (a
    repeated-template payload once read 24 kbps), so the audit's default corpus is chosen
    to make the pedestal visible rather than the compressor.
    """
    import numpy as np

    return bytes(np.random.default_rng(seed).integers(32, 127, int(n)).tolist())


def report(rungs=(0, 11, 3), bursts=(1, 4, 8, 16, 32),
           payloads=(3600, 20000), fers=(0.0, 0.10), anchor_rung: int = 3) -> None:
    """Print the whole audit: geometry, steady-state cycles, sessions, counterfactuals.

    Every block states its operating point on the same line as its numbers.
    """
    print("=" * 96)
    print("EMITTED GEOMETRY  (RungLink truth; CostModel charges neither silence nor runout)")
    print(f"{'rung':<5}{'name':<34}{'k':>6}{'preamble':>10}{'period':>9}"
          f"{'silence':>9}{'runout':>8}{'uncharged/kd':>14}")
    for r in rungs:
        g = rung_geometry(r)
        print(f"{r:<5}{g.name:<34}{g.k:>6}{g.preamble_s:>10.5f}{g.frame_period_s:>9.5f}"
              f"{g.silence_s:>9.3f}{g.shaping_tail_s:>8.5f}{cost_model_gap_s(r, 1):>14.5f}")

    print()
    print("STEADY-STATE TURN  (one DATA burst + one KEEPALIVE ack at the same rung + 2 turnarounds)")
    print(f"{'rung':<5}{'burst':<7}{'cycle_s':>9}{'del_bps':>10}"
          + "".join(f"{c:>11}" for c in COMPONENTS))
    for r in rungs:
        for n in bursts:
            L = cycle_ledger(r, n)
            print(f"{r:<5}{n:<7}{L.total_s:>9.3f}{L.delivered_bps:>10.1f}"
                  + "".join(f"{L.share(c):>10.1%} " for c in COMPONENTS))

    opts = PricingOptions(anchor_rung=anchor_rung)
    for nb in payloads:
        for fer in fers:
            a = audit_session(_incompressible(nb), rate_idx=rungs[0], fer=fer, seed=3)
            cf = counterfactuals(a, opts)
            base = cf["as built"].delivered_bps
            print()
            print(f"SESSION  {a.context}, control anchored at rung {anchor_rung}"
                  f"  [delivered {a.delivered_bytes} B, bit-exact {a.bit_exact},"
                  f" clean close {a.clean_close}]")
            for name, L in cf.items():
                delta = 100 * (L.delivered_bps / base - 1) if base else 0.0
                print(f"    {name:<34}{L.delivered_bps:>9.1f} bps{delta:>+8.1f}%"
                      f"   total {L.total_s:>7.2f} s")
            if a.repeats:
                print(f"    repeats {a.repeats}, bit-identical {a.verbatim_repeats} "
                      f"({a.verbatim_fraction:.1%}); fields that moved: "
                      + ("; ".join(f"{'+'.join(k)}:{v}"
                                   for k, v in sorted(a.repeat_diffs.items(),
                                                      key=lambda kv: -kv[1])[:4]) or "none"))


if __name__ == "__main__":       # pragma: no cover - a report, not a library path
    report()
