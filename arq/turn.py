"""Burst-mode half-duplex turn protocol — the link layer that replaces stop-and-wait.

Why this exists: the first two-radio contact delivered a message at 400 m but could not
close the session. The responder's final ACK fell outside the initiator's fixed listen
window and the initiator retransmitted into a channel nobody was listening to
(``docs/bench_results/ota_6m_field.md``). That single failure is four defects — a blind
listen window, turn ownership inferred from strict alternation, a turnaround charged per
frame, and an unbudgeted teardown — and this module fixes all four.

**Stance: proven, but better** (``CLAUDE.md``). The structure here is not invented. PACTOR,
VARA and ARDOP independently converged on the same shape — one burst of frames per key-down,
one cheap acknowledgement, negotiated timing, explicit handoff — and this module copies it,
following ARDOP most closely because its protocol rules are public
(``docs/reference/prior_art_arq.md``). What it does *not* copy is a sliding window: measured at equal
payload and turnaround, windowing costs 6–7% against sending the same burst as one
transmission, and on the fading profiles where Fractor's coherent rungs are used a burst
spans well under one coherence time, so it fades as a unit and a selective bitmap would have
nothing to select. Cumulative acknowledgement it is (``docs/reference/prd_turn_protocol.md`` §5c).

Driving it. The protocol is a pure state machine — no PHY, no I/O, no clock — so it is
exhaustively testable. A caller runs::

    action = session.start()                       # initiator only
    while not session.done:
        transmit(action.frames)                    # ONE key-down for the whole burst
        heard = listen(until=action.listen_s)      # [Frame | None], oldest first
        action = session.on_burst(heard, snr_db, doppler_hz)

:class:`TurnAction` says what to put on air and the ``listen_s`` **ceiling** — the longest
the caller should wait for the peer's reply before treating the window as a timeout. In the
streaming caller (WS2, ``arq/streaming_rx.py``) the reply arrives when the burst *resolves*
(the peer's ``end_of_turn`` frame decodes), so ``listen_s`` is the backstop the recovery
timeout is built on, not the mechanism that times a blind record. The ceiling is *derived*,
never guessed: it is the peer's announced burst plus a turnaround allowance the two stations
measure and exchange during the handshake — ARDOP's auto-timing — so the degraded path
(burst-end signal lost) has a bounded, peer-sized budget. The legacy full-window caller
(retired from the live receive path in WS2, kept for the historical T1 reproduction) records
the whole ``listen_s`` with no early exit; the streaming caller stops at the burst end. The
values ``TurnSession`` returns are identical for both — only *when* the caller stops
consuming the window changes.

Turn ownership is explicit. Exactly one station is the sender; it keeps the turn until it
sets ``end_of_turn`` on the last frame of a burst. A station with an empty queue says so with
an IDLE frame, which does *not* itself hand the turn over — the listener claims the turn by
sending data, exactly as ARDOP's ISS/IRS transition works. There is no interrupt: BREAK is a
reserved codepoint this protocol never sends (``arq/frame.py``; the live-lock that removed it
is recorded in ``prd_turn_protocol.md`` §5a) — a listener waits for the sender's end-of-turn.

Nothing here can deadlock. Every state that waits also arms a recovery timeout — the
``listen_s`` ceiling — and when the window elapses with the burst-end signal never seen the
waiting station either seizes the turn (nothing decoded) or stays silent on a fresh recovery
window (a mid-burst peer heard but no handoff), and recovery comes from the *sender's* own
ceiling firing. The two stations derive their ceilings from deliberately different multipliers
keyed off role (initiator 1.0×, responder 1.75×), so they can never seize simultaneously when
both expect the same peer-burst size — the one place where symmetry would be fatal, since a
half-duplex radio cannot hear itself collide. The general case (unequal ``_peer_burst_frames``
bases) is a build-stage sweep, not a guarantee (``docs/reference/prd_streaming_receive.md``
§6 stage 2.5, the OQ3 seize sweep), and it is measured WEAKER than that wording implies —
the multiplier is rational, so the two ladders tie outright. The recovery-listen GRID
(``TurnConfig.seize_grid_s``) restores a Q/2 separation for every pair by construction, but it
is built DEFAULT OFF: enabling it was measured to phase-lock the wall-clock sim's field run into
non-delivery. See :meth:`TurnSession._recovery_listen` for the numbers.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from enum import Enum, auto
from math import ceil as _ceil
from math import isfinite as _isfinite

from .compression import StreamIntegrityError, open_stream, seal_stream
from .compression import compress as _compress
from .compression import decompress as _decompress
from .frame import Frame, FrameType, count_from_code, dequantize_doppler, dequantize_snr
from .frame import COMPACT_K, COMPACT_WINDOW, SNR_UNKNOWN, max_data_payload_bytes, quantize_doppler, quantize_snr
from .frame import CALLSIGN_MAX_LEN, _PACK_DIGITS, callsign_crc16, pack_callsign, unpack_callsign  # noqa: F401 -- the callsign codec lives
# with the frame since the short CONNECT (4b), which packs it into the 96-bit block; re-exported here, its old home

#: The turn layer's slow start applies to rungs whose frame is at least this long: the robust family's (8.6-45.8 s),
#: never the coherent family's (<= 3 s), whose 15 s turn a fade costs little (`TurnSession._max_frames`).
_SLOW_START_FRAME_S = 5.0

#: The rung-independent data unit (v7, `prd_data_unit_2026-10-11.md` §6, default since 2026-11-09): a DATA frame's Seq
#: is the byte offset of its first payload byte and every Ack Seq the receiver's byte frontier, both mod 2^16, so a
#: re-cut is safe with data in flight and the receiver keeps what it holds across a rate change. The session keeps
#: absolute byte positions and puts their low bits on the wire. Queued chunks keep an index, local to this end.
_POS_MOD = 1 << 16
#: In-flight bytes stay below half the 16-bit space (`_build_burst`), so a wire position unwraps unambiguously.
_BYTE_WINDOW = 1 << 15

# Keying uncertainty per end that the recovery-listen grid is sized against: CAT/relay latency
# plus the audio device starting — the station's `PTT_ALLOWANCE_S`, restated here because the
# protocol stays PHY/station-free. Q = 2 x (turnaround_s + this) (`TurnSession._recovery_listen`).
SEIZE_PTT_ALLOWANCE_S = 0.3

__all__ = ["TurnRole", "TurnState", "TurnAction", "TurnConfig", "TurnSession",
           "CAP_ANNOUNCED_COUNT", "CAP_DOPPLER_OPERAND", "CAP_STREAM_COMPLETE",
           "CAP_CALIBRATED_FAMILY", "CAP_STREAM_CRC32", "CAP_DETECTED_ACK", "CAP_CALIBRATED_DRIVE", "CAP_V4", "CALLSIGN_MAX_LEN",
           "DISCONNECT_REASON_INTEGRITY", "STREAM_INTEGRITY_ATTEMPTS"]

# ---- v4 CONNECT-payload capability bitfield (frame v4 PRD §2.6) -------------- #
# Each bit is a feature the sender IMPLEMENTS AND WILL USE, so the peer can refuse or
# degrade knowingly (§3). The capability SET is the improvement over a bare version number:
# two stations sharing a subset can interoperate on that subset instead of an all-or-nothing
# version match — the graceful-degradation path the review asked for.
CAP_ANNOUNCED_COUNT = 1 << 0   # receiver trusts burst_len for burst-end (§2.4)
CAP_DOPPLER_OPERAND = 1 << 1   # both ends evaluate the rate rule on doppler_operand_q (§1.5)
CAP_STREAM_COMPLETE = 1 << 2   # receiver requires the completion bit for a "complete" verdict
# bit3 = calibrated_family (owner 2026-12-11, `prd_calibrated_default_2026-12-11.md` §3 item 4): the sender keys its
# coherent family at a calibrated drive (a stored calibration for the band, a ramp this session, or `--tx-peak`), so
# the direction it TRANSMITS may fly rung 0, the coherent top below rung 15. A station in limp mode (no calibration on
# this band) clears it. Per direction, as bit 6: each end maps reports to rungs with the transmitter's bit. Reserved
# since v4 for WS4's robust control, which landed unconditionally in v5 (H-ctl) and never set it, so the bit was free;
# no installed base, so the wire revision stays 0. A session sets it by default (the simulators' stations are
# calibrated); the station clears it where it is not.
CAP_CALIBRATED_FAMILY = 1 << 3
# bit4 = stream_crc32 (owner gate 2026-09-28, item 3): the sender seals its payload stream with
# an end-to-end CRC-32 trailer (`arq.compression.seal_stream`) and the receiver delivers the
# message only if it verifies. Used only when BOTH ends advertise it, so a peer built before
# the gate gets the old stream byte for byte and the pair runs unchecked -- visibly, through
# `TurnSession.stream_crc_agreed`, never silently. This is the stream's version: the frame
# header and the frame version are untouched. Bits 5-7 stay reserved.
CAP_STREAM_CRC32 = 1 << 4
# bit5 = detected_ack (`prd_ack_ir_2026-09-29.md`, owner gate 2026-09-29: build and prove behind a
# flag). The receiver may answer a wholly-received DATA burst with a known chip sequence
# (`modem.detected_ack`) instead of a coded KEEPALIVE; the sender reconstructs the acknowledgement
# it implies. Used only when BOTH ends advertise it and NOT in CAP_V4: off unless a station asks.
CAP_DETECTED_ACK = 1 << 5
# bit6 = calibrated_drive (owner gate 2026-10-18, "make the newest rung selectable"): the sender keys
# its coherent rungs at a calibrated drive (`--calibrate-drive` picked one, or `--tx-peak` is set),
# so the direction it TRANSMITS may fly rung 15, the 64-QAM top rung, which splattered past the US
# limit at the default drive (`p_emit_ftx1f_2026-10-18.md`). Per direction, not agreed: each end
# maps reports to rungs with the transmitter's bit (`AdaptiveLink._rung_for`), so both ends hold
# one map. A peer that never sets it simply never receives rung 15.
CAP_CALIBRATED_DRIVE = 1 << 6
#: This end runs a stream session (O5-2: a host behind the TNC, bytes both ways until it closes). Frame v9 negotiates
#: the mode in the CONNECT (BACKLOG 4g, `prd_wire_v9_2026-11-26.md` item 8, owner 2026-11-26): a plain station called by
#: a stream caller answers it as a stream. Without it the plain callee acknowledged the stream and waited for a message
#: completion marker a stream never sends (`station_daemon_2026-11-25.md` §6: the caller's host saw BUFFER 0).
CAP_STREAM_SESSION = 1 << 7

# What a v4 TurnSession advertises: every framing/telemetry capability this build implements.
# robust_control is deliberately excluded — declaring a capability the station cannot honour
# would let a peer gate on a feature that does not exist.
CAP_V4 = CAP_ANNOUNCED_COUNT | CAP_DOPPLER_OPERAND | CAP_STREAM_COMPLETE | CAP_STREAM_CRC32

#: DISCONNECT payload byte 0: the receiver tore the session down because the reassembled
#: message failed its end-to-end CRC-32 and could not be repaired in-session. Winlink B2F's
#: answer to a message checksum error: abort, deliver nothing, leave the message queued at the
#: sender for the next connection (`docs/reference/prior_art_arq.md`, "End-to-end integrity").
#: A peer that predates the gate ignores a DISCONNECT's payload, so this costs it nothing.
DISCONNECT_REASON_INTEGRITY = 0x01

#: How many times the frame carrying the completion marker may arrive and fail the end-to-end
#: check before the receiver gives the message up. The first failure rejects that frame (it is
#: not acknowledged, so the sender resends it): if the corrupt bytes were in the FINAL chunk the
#: resend repairs the message. A second failure means the corruption sits in an earlier chunk
#: that is already acknowledged and retired at the sender, which this protocol cannot re-request,
#: so the session is aborted rather than looping on a chunk that cannot fix it.
STREAM_INTEGRITY_ATTEMPTS = 2

# Callsign field width (frame v4 PRD §2.7, ratified §8/§9): 12 ASCII bytes, length-prefixed so
# short calls cost only their length. Covers every national format plus a two-char suffix with
# margin (JA ≤ 7, ITU longest ~10, plus /P /QRP /MM /1). Longer calls TRUNCATE-WITH-WARNING —
# the field never silently drops characters (see TurnSession._callsign_payload).
#: (The width is defined in :mod:`arq.frame` beside the codec and imported above.)
# The ASCII alphabet a callsign may use on the wire (§2.7): uppercase, digits, and the
# portable-suffix slash. Anything else is dropped when sanitizing, with a warning.
_CALLSIGN_ALPHABET = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/")

# W-v5 item 4, destination addressing (owner GO 2026-10-17; `prd_wire_v5_2026-10-13.md` item 4).
# Baseline copied: Mercury's CALL (`datalink_arq/arq_protocol.h`), the called station as the
# CRC16-CCITT of its upper-cased callsign, the caller's callsign compressed; ARDOP's connect request
# carries both. Improvement: none claimed beyond the packing (8 B instead of Mercury's 10). The
# own callsign packs base 38 (0 terminates, `A-Z 0-9 /` = 1..37): 38**12 < 2**63, so 12 characters fit
# 8 bytes. "No target" is CRC 0; a callsign whose CRC is 0 rides as 1 (both ends apply the rule).
ADDRESSED_PAYLOAD_LEN = 13   # 1 wire revision + 1 caps + 1 Doppler + 2 target + 8 callsign (frame v9)
#: The CONNECT_ACK's measured fields after the CONNECT's 13 bytes (frame v9 item 5, `prd_wire_v9_2026-11-26.md` §6): the
#: turnaround the callee measured, the in-call probe's coherent SNR and its delay spread. Reserved and named: each is keyed
#: 0xFF (unmeasured) until the improvement that fills it beats the plain copy (owner 2026-11-26, 2026-11-28: the turnaround
#: is measured by each end on the peer's replies, not declared). 16 bytes fill the 232-bit robust CONNECT block (88-bit
#: header, CRC-16); the PRD's fourth, the probe's Doppler, has no room, and each end measures Doppler on the other's frames
#: itself since v9 (4l).
CONNECT_ACK_MEASURED_LEN = 3
CONNECT_ACK_PAYLOAD_LEN = ADDRESSED_PAYLOAD_LEN + CONNECT_ACK_MEASURED_LEN
#: The CONNECT's wire-revision byte (v9 PRD §6, owner): later wire changes negotiate on it, so the version nibble never
#: moves again. 0 is frame v9 as first released.
WIRE_REVISION = 0


#: O5-2 stream sessions: one host write is one record on the session's byte stream -- this magic byte,
#: the length (2 bytes, big-endian), the bytes, and a CRC-32 (`zlib.crc32`, big-endian). Zero bytes
#: between records are padding the sender inserts to keep its chunk cut aligned (:meth:`TurnSession.append`).
STREAM_RECORD_MAGIC = 0xA5
#: At most this many host bytes per record (owner 2026-10-25): a record reaches the host only whole, and one
#: record per turn of host writes (up to Pat's 889 bytes) spanned about nine rung-14 chunks at -15 dB, some
#: 15 min before the receiving host saw a byte. 128 >= Pat's own 127-byte writes, so strong paths are unchanged.
STREAM_RECORD_MAX = 128


def _stream_record(data: bytes) -> bytes:
    """``data`` as stream records, split at :data:`STREAM_RECORD_MAX` bytes."""
    import zlib
    out = b""
    for i in range(0, len(data), STREAM_RECORD_MAX):
        part = data[i:i + STREAM_RECORD_MAX]
        out += (bytes([STREAM_RECORD_MAGIC]) + len(part).to_bytes(2, "big") + part
                + zlib.crc32(part).to_bytes(4, "big"))
    return out


class TurnRole(Enum):
    """Who opens the link. Turn *ownership* is separate and moves during the session."""

    INITIATOR = auto()
    RESPONDER = auto()


#: Rungs whose retransmissions are REBUILT rather than replayed verbatim: the crawl family
#: (`modem.split_baud.ROBUST_CRAWL_RUNGS`, cross-asserted in `arq/tests/test_turn.py` so the two
#: cannot drift). Named here as rung indices rather than imported, because this layer owns the
#: protocol and the ladder is injected into it (`k`, `airtime_of_rung`), not imported by it.
#: Why these: the verbatim repeat exists for Chase combining and the crawl family produces no
#: channel LLR to combine, while the repeat's stale `snr_q` deadlocks the rate loop — see the
#: comment at the cache lookup in `_build_burst` (owner gate 2026-09-18).
#: **Rung 7 added 2026-09-22** with the mid-ladder rung. It is the same split-baud family
#: (no channel LLR, same stale-report deadlock), so both reasons apply unchanged — and its
#: absence had a second consequence the cross-assert did not name: a verbatim repeat replays
#: a burst built when the rung allowed MORE frames, and rung 7 carries one
#: (`max_burst_frames == 1`), so `AdaptiveLink.transmit` refused the burst outright
#: (`ValueError: burst of 3 frames exceeds rung 7's max_burst_frames=1`) and the session
#: died. Rungs 4/5/6 never reached that path because rebuilding always yields one frame.
#: **Rungs 8/9 added 2026-09-23** with the P6b mid-ladder rungs, for all three reasons
#: above unchanged: same split-baud family (no channel LLR to Chase-combine), same stale
#: `snr_q` deadlock, and the same `max_burst_frames == 1`. That last one is not cosmetic —
#: omitting them would reproduce the exact session death rung 7 caused: a verbatim repeat
#: replays a burst built when the rung allowed more frames, `AdaptiveLink.transmit` refuses
#: it, and the session dies. The cross-assert in test_turn.py is what catches the omission.
NO_VERBATIM_REPEAT_RUNGS = frozenset({4, 5, 6, 7, 8, 9, 14})   # 26: the deep data rung, 2026-10-14


class TurnState(Enum):
    IDLE = auto()           # nothing yet
    CONNECTING = auto()     # initiator: CONNECT sent, awaiting CONNECT_ACK
    SENDING = auto()        # we own the turn
    # The peer owns the turn. Assigned on the BREAK branch and on the degraded "peer still
    # mid-burst" branch of `_on_frames`, and read through :attr:`TurnSession.is_listening`:
    # it is the state a caller reads to know the session is in a SILENT recovery window
    # rather than mid-burst, which is a different thing from IDLE (no session at all) and
    # from SENDING (we key next). The station branches on it for its state label; deleting
    # the member would remove that observability and save nothing (2.9(g)).
    LISTENING = auto()
    DISCONNECTING = auto()  # we sent DISCONNECT, awaiting its ACK
    LINGER = auto()         # we answered a DISCONNECT; re-answer duplicates for a while
    DONE = auto()


@dataclass
class TurnAction:
    """What the caller should do next: transmit these frames, then listen up to ``listen_s``.

    ``listen_s`` is a **ceiling**, not a fixed record length (WS2). The streaming caller
    (``arq/streaming_rx.py``) replies the instant the peer's burst resolves — its
    ``end_of_turn`` frame decodes — and only falls back to ``listen_s`` when that signal was
    lost (the degraded path, §3.4/§3.7 of ``prd_streaming_receive.md``). The value is derived
    exactly as before (peer-burst airtime + turnaround + guard, role-scaled for a recovery
    window), so the degraded budget and the seize asymmetry are unchanged; what changed in WS2
    is that a clean turn no longer waits it out. The legacy full-window caller still records the
    whole ``listen_s`` (the T1 reproduction).

    ``built_k`` is the block size the DATA in ``frames`` was actually cut at — stamped in
    :meth:`TurnSession._build_burst` from the ``k`` applied to *this* burst, after any pending
    re-cut lands (addition 4, review 2026-08-29). The ladder can move between the turn that built
    a burst and the turn that keys it, so the transmitter reads the size a burst was cut at from
    the action; a burst whose ``built_k`` is not the keyed rung's block is cut again for it
    (:meth:`TurnSession.rebuild_burst`, via ``AdaptiveLink.refit_for_rung``). Defaults to 0 for control-only actions
    (CONNECT/CONNECT_ACK/DISCONNECT/ACK/IDLE), which carry no ladder-cut payload.
    """

    frames: list[Frame] = field(default_factory=list)
    listen_s: float = 0.0
    done: bool = False
    built_k: int = 0

    @property
    def transmits(self) -> bool:
        return bool(self.frames)


#: The **key-down** airtime budget: how long one transmission may hold the transmitter,
#: which is what bounds burst SIZE (:meth:`TurnSession._max_frames` divides it by the
#: per-frame period). Distinct from :data:`arq.phy.MAX_FRAME_AIRTIME_S`, the **rung
#: selection** budget — whether a rung may be chosen at all, given that ONE of its frames
#: keys for that long. The two are the same 15.0 s today **by choice, not by identity**, and
#: they bind at opposite ends of the ladder: the 16-frame cap binds the fast rungs, whose
#: frames are short, while this budget binds the anchor.
#:
#: Named 2026-09-22. Until then both were bare ``15.0`` literals that did not reference each
#: other — the drift ``CLAUDE.md``'s measurement discipline was written after.
#: ``arq/tests/test_airtime_budgets_agree.py`` now pins the relationship so neither can move
#: alone. **Neither value is derived**: ``arq/phy.py`` justifies *having* a cap, but nothing
#: in the repo derives 15.0, in contrast to ``MAX_ROBUST_FRAME_AIRTIME_S = 64.0``, which is
#: ("admits the ~63 s deep CONNECT with a thin margin"). Five candidates could set it — ARQ
#: latency (implies 1.25–5 s; PACTOR runs a 1.25 s cycle, VARA a 5.225 s DATA block), PA duty
#: cycle (implies a duty budget the ladder does not have), estimator tracking across the
#: frame, channel courtesy, and time diversity (which argues for *longer*) — and only
#: courtesy brackets 15.0. Deriving it is an open owner gate; this constant exists so that
#: when the value moves, it moves somewhere visible.
MAX_KEYDOWN_AIRTIME_S = 15.0


#: The re-check window of an opening CONNECT deferred by A8 (BACKLOG 4d, 2026-12-06): long enough for the station's busy
#: detector, fed once per window, to see its 1.5 s hang of quiet after an occupant stops; short enough that the call
#: keys within a few seconds of the channel clearing, as ARDOP's does, where a recovery window held it 87.7 s.
LBT_RECHECK_S = 3.0
#: 2ag B1 (owner 2026-12-13): the shortest window a responder's silent wait is cut to at the end of its give-up budget,
#: so a budget a fraction of a second from its end does not spin a zero-length window; the give-up then lands within
#: this of the stated bound.
GIVE_UP_LISTEN_FLOOR_S = 3.0

#: The time-bounded hold's T (owner gate 2026-09-27): the point on the swept completion curve
#: (a fade of duration D completes at T >~ D + 125 s) chosen in `prd_time_bounded_hold.md`.
DEFAULT_FADE_HOLD_S: float = 900.0


@dataclass(frozen=True)
class DetectedAckRx:
    """What a link hands :meth:`TurnSession.ingest` in place of a frame when it DETECTED a
    known-sequence acknowledgement (``modem.detected_ack``): only the code. The session turns
    it into the acknowledgement it implies (:meth:`TurnSession._reconstruct_detected`), or
    drops it as silence. ``prd_ack_ir_2026-09-29.md`` step 2."""

    code: int
    #: A detected ACK is a whole reply: the peer's turn is over. Receive loops that read
    #: ``end_of_turn`` off whatever they heard (the streaming receiver's burst-end rule) must see
    #: that, or they would sit out the listen ceiling after every detected ACK.
    end_of_turn: bool = True

    @property
    def type(self):
        """Duck-types ``Frame.type`` for receive loops that print or log ``f.type.name`` (the live
        station's `after_decode` crashed on the first detected ACK on the bench without it,
        2026-09-29). Its ``name`` is ``"DETECTED_ACK"``; any ``f.type is FrameType.X`` is False."""
        return _DETECTED_ACK_TYPE


_DETECTED_ACK_TYPE = SimpleNamespace(name="DETECTED_ACK")


@dataclass(frozen=True)
class TurnConfig:
    """Protocol constants. Defaults are conservative; M3/M4 measure them.

    Parameters
    ----------
    max_burst_frames:
        Frames per key-down. The burst is what amortises turnaround, so this is the
        throughput knob. Bounded here and by ``max_burst_s``; per the PRD it should
        ultimately be derived from the measured coherence time rather than fixed.
    frame_airtime_s:
        Nominal airtime of one frame, used to derive the listen **ceiling** (the recovery
        timeout). The caller sets it from the operating point actually in use. The streaming
        caller replies at the peer's real burst-end; this only sizes the backstop.
    turnaround_s:
        Allowance for PTT, the TX/RX switch and the peer's decode. Seeded from this
        default and then **replaced by what the peers measure** during the handshake.
    listen_guard_s:
        Slack added to every derived listen ceiling, so a slightly slow peer is not cut off
        before the ceiling fires — the mistake that lost the field run's final ACK. On the
        streaming path the reply lands at burst-end and this guard is rarely reached; it is
        the degraded-path budget, not the per-turn wait.
    max_burst_retries:
        Consecutive failed turns before the session gives up. Bounds retransmission by
        construction: the field failure was an unbudgeted retransmit loop.
    disconnect_retries:
        DISCONNECT attempts before tearing down anyway. ARDOP does the same — the sender
        gives up on a session timeout rather than waiting forever for an END.
    linger_turns:
        How many further receptions a station answers duplicate DISCONNECTs for after it
        has torn down. This is ARDOP's rule verbatim and it is what makes a lost final
        acknowledgement cost a few seconds of silence instead of a retransmit storm.
    """

    # 16 is the measured best single fixed value across 0.1-2.0 Hz Doppler
    # (scripts/run_burst_sizing.py): fixed 8 loses 19% on a slow path, fixed 32 loses 35%
    # on a fast one, and 16 is within 8% of the per-row best everywhere. It is also the
    # fallback whenever Doppler is unknown, which is exactly when a safe middle matters.
    max_burst_frames: int = 16
    max_burst_s: float = MAX_KEYDOWN_AIRTIME_S
    # Size the burst from the peer's measured Doppler rather than the fixed cap above.
    adaptive_burst: bool = True
    #: Detected ACK (``CAP_DETECTED_ACK``): a full acknowledgement frame goes out at least every
    #: this many detected ones, so provisional suppression always has a confirmation coming and
    #: the rate controller gets a precise SNR (PRD step 2, layer 3). Swept, not picked.
    detected_ack_full_every: int = 4
    #: ...and no more than this many DATA frames ride provisionally between full frames, which
    #: keeps the unconfirmed span far inside the in-flight window.
    detected_ack_max_frames: int = 48
    #: The rate command's step (dB) and the drift that forces a full report instead.
    detected_ack_step_db: float = 1.0
    detected_ack_full_drift_db: float = 3.0
    # Ceiling when adapting, and THE ONLY ceiling on the adaptive branch: once the path is
    # measured the burst may grow past `max_burst_frames`, up to here and the airtime budget.
    # That is deliberate (the fixed cap is the unknown-Doppler fallback, not a hard bound),
    # but it means a caller who wants the fixed cap to hold must set BOTH -- which is why
    # `__post_init__` refuses `adaptive_burst_cap < max_burst_frames` rather than letting a
    # config that reads "at most 16 frames" silently key 45. Every current call site already
    # ties them (`station_v0_03.py`, `wallclock_sim.build_stations`) or leaves both default.
    adaptive_burst_cap: int = 64
    frame_airtime_s: float = 1.5
    turnaround_s: float = 0.5
    listen_guard_s: float = 1.0
    #: Reply-window candidates (2026-09-29, `prd_reply_window_2026-09-29.md`; all OFF = today).
    #: ``listen_keydown_bracket_s``: the coherent rungs' airtime PRICE omits the 0.41 s keying
    #: bracket the radio actually keys (`frame_airtime_s` is a price, not a measurement), so the
    #: reply ceiling is 0.41 s short of its own stated intent; set 0.41 to add it back.
    listen_keydown_bracket_s: float = 0.0
    #: H-overlap (owner 2026-10-24, R + Y; `prd_insession_collision_2026-10-23.md`). R default-on 2026-10-25
    #: (owner). ``defer_late_reply`` (R): a reply ready after the peer's listen ceiling for it has expired is not keyed;
    #: the station keeps listening and answers the peer's re-key (the master repeats; a late answer only lands on that
    #: repeat). Y (the responder never keys on its own silence, ARDOP's IRS rule) starved a deep fade of the
    #: responder's recovery, the only traffic that moves data there, and fired the turn layer's F11 in every variant
    #: (`turn_layer_4b_2026-11-10.md`: vanish 0/16); deleted at the v8 flip.
    defer_late_reply: bool = True
    #: A watchdog for talking without progress (owner 2026-10-25): every other give-up counts SILENT windows,
    #: so a live-lock in which both ends keep answering never tripped one (bench 2026-10-24: `retries` 0 for
    #: 14 min). With data outstanding and no forward progress for this long, the session ends through a
    #: DISCONNECT. The liveness matrix's longest healthy stretch outside a blackout is 562 s. 0 disables.
    talk_no_progress_s: float = 900.0
    #: ``adaptive_reply``: RFC 6298's retransmission timer applied to the peer's REPLY latency --
    #: widen the ceiling by ``srtt + 4*rttvar`` beyond the negotiated turnaround, measured from
    #: decoded replies, plus an exponential backoff after each silent window (0.5 s doubling to
    #: ``adaptive_reply_max_s``), reset by any decode.
    adaptive_reply: bool = False
    adaptive_reply_max_s: float = 8.0
    #: Reply at a lost-handoff burst's ANNOUNCED end (owner gate 2026-10-06,
    #: `docs/reference/prd_late_reply_2026-10-02.md`, "Part (a), its missing half"). When the
    #: receiver resolved the window because the burst's announced end had passed
    #: (`ingest(burst_over=True)`) and it decoded at least one DATA frame of this session, the
    #: turn is ours even though the `end_of_turn` frame was lost: answer with the normal
    #: acknowledgement (pointer + SACK) instead of staying silent until the sender times out.
    #: Every incumbent replies at start + known length (ARDOP, VARA, PACTOR, Mercury; STANAG
    #: 5066 carries time-to-end in every D_PDU). Inert unless the receive side reports the
    #: announced end, which today needs `--announced-end` / `--scheduled-end`. False restores the
    #: old silent rule.
    reply_at_announced_end: bool = True
    # Recovery-listen grid Q (todo 2.6). `0.0` (DEFAULT) = no grid, the shipped ceilings. `None`
    # derives Q = 2 x (turnaround_s + SEIZE_PTT_ALLOWANCE_S) from the NEGOTIATED turnaround (1.6 s
    # at the defaults), so both ends of an established pair share one grid; a positive value sets
    # Q directly. Default OFF because turning it on was MEASURED to stop delivery in the wall-clock
    # sim (2026-09-13, see `TurnSession._recovery_listen`) -- an owner decision, not a session's.
    seize_grid_s: float | None = 0.0
    max_burst_retries: int = 6
    #: Seconds without forward progress before an ESTABLISHED session gives up (owner gate
    #: 2026-10-06, link-layer divergence audit item A2). Every incumbent with published source
    #: ends a connected session on time since the last progress, not on a count of silent
    #: windows: Mercury `ARQ_NO_PROGRESS_TIMEOUT_S_DEFAULT = 180` (its retry count drives rate
    #: and never disconnects), ARDOP `ARQTimeout = 120`. A Fractor window lasts 2–46 s by rung,
    #: so a window count is a budget of 15 s to 5 min (`prior_art_arq.md`, "What the give-up
    #: budget counts"). The give-up now needs BOTH this many seconds AND `max_burst_retries`
    #: silent windows: the seconds are the incumbents' rule, and the window floor only binds on
    #: the long robust windows, where no incumbent has a comparable frame, so the change can only
    #: move a give-up LATER. CONNECT and DISCONNECT keep their counts (ARDOP counts both). The
    #: fade-hold (`fade_hold_s`) still governs while a fallback is armed. 0 restores the old
    #: window-only rule; with no clock wired (pure-FSM callers) it is inert.
    no_progress_s: float = 180.0
    #: Seconds of calling before an unanswered call is abandoned (4b, `prd_connection_setup_2026-11-25.md` §2 item 2:
    #: Mercury's 300 s, its own budget apart from the session's). Measured from the opening CONNECT on the session's
    #: clock; the first silent window at or past it ends the call (a call keyed before it gets its window), and while
    #: a clock is wired the window count no longer bounds a call: the robust tiers' windows run 16-170 s, so seven
    #: counted CONNECTs were ~12-13 min (research B.2). With no clock (pure-FSM callers) the count still applies.
    call_cap_s: float = 300.0
    disconnect_retries: int = 3
    linger_turns: int = 4
    #: ARDOP's close verbatim (owner 2026-12-06, `prior_art_arq.md` "linger"): the answering station ends its
    #: session as soon as it has acknowledged a DISCONNECT (one key-down, a 0.5 s window), and a held station's next
    #: listening session answers a duplicate DISCONNECT for the closed session (:attr:`TurnSession.prior_close`) for
    #: the ``linger_turns`` windows the linger used to hold the session open. Off: the session lingers, as before.
    close_at_once: bool = False
    #: A time-bounded hold for the C1 S2 fade fallback -- SHIPPED at T = 900 s (owner gate taken
    #: 2026-09-27, `docs/devlog.md` "Owner gates taken 2026-09-27" item 3;
    #: `docs/reference/prd_time_bounded_hold.md`). Seconds without forward progress after
    #: which the session gives up, consulted ONLY while a fallback is armed
    #: (`fade_fallback_airtime_s` set by `arq.link.absorb_window`) and only when the environment
    #: has wired :attr:`TurnSession.clock`. While it governs it is the only thing that ends the
    #: session: `max_burst_retries` counts windows, and a window is as long as whatever was keyed,
    #: which is why a cheap control frame gave up inside a survivable fade and why S2's credit and
    #: ceiling widening let a survivor outlive a dead peer by ~10x (`s2_termination_2026-09-27.md`).
    #: Mercury's two-level shape: a retry COUNT that drives rate and a no-progress budget in
    #: SECONDS that alone decides disconnect (`prior_art_arq.md`, "What the give-up budget
    #: counts"). 0.0 = off, byte-identical to before the field existed. Every session in which
    #: S2 never arms is byte-identical at any T (the hold cannot engage without an armed
    #: fallback). Hold key-downs pass through A8's `channel_busy` gate (`_on_timeout`), part of
    #: the same gate. Accepted cost, named at the gate: a peer that dies mid-fade is keyed at for
    #: up to T.
    fade_hold_s: float = DEFAULT_FADE_HOLD_S
    #: Who keys after a silent window in an established session (research, `prd_silent_turn_2026-12-02.md`; OFF):
    #: ``"both"`` is `main` (each end seizes on its own ceiling); ``"initiator"`` (Y1, ARDOP's IRS and PACTOR's
    #: master) lets only the initiator seize, the responder answering only what it heard; ``"sender"`` (Y2, ARDOP's
    #: ISS) lets the end holding unacknowledged or queued data seize, the initiator when neither does. Shipped:
    #: ``"initiator_robust"`` (Yr v10, merged 2026-12-03); the research env switches were deleted at release
    #: qualification (2026-12-06, `test_no_ab_switches`), the fields stay settable for tests and harnesses.
    silence_owner: str = "initiator_robust"
    #: Y1e: under Y the owner's ceiling after a key-down reaches only the latest an answer can start (the peer's
    #: turnaround + guard + this margin, which bounds the answering end's decode lag: robust decodes run 2-9 s).
    answer_start_window: int = 3
    answer_start_margin_coherent_s: float = 4.0
    answer_start_margin_s: float = 10.0
    # rate_idx -> block size k, injected by the layer that owns the ladder (the protocol
    # stays PHY-free). Used by the receiver's re-chunk guard: only a k change re-cuts the
    # sender's chunking, so only a k change invalidates frames held past a hole. Without
    # it the guard falls back to clearing on any rung change - correct but wasteful on
    # same-k changes (rungs 1-3 all share k=972; review: finder C3).
    k_of_rate: object = None
    # rate_idx -> WORST-CASE frame airtime at that rung, injected by the layer that owns the
    # ladder (:meth:`arq.link.AdaptiveLink.rung_worst_frame_airtime_s`) — the twin of
    # `k_of_rate`, and the same shape for the same reason: the protocol stays PHY-free while
    # still sizing its windows from the rung actually keyed. Used by `_listen_for`, which
    # otherwise prices every peer burst at the anchor's `frame_airtime_s` and hands a 2.82 s
    # window to a 14.6–94.8 s crawl frame the peer is entitled to key (todo 0.6, R1
    # docs/reference/engineering_review_2026-09-05). ``None`` keeps the pre-R1 behaviour
    # exactly — a single-rate session has nothing to look up.
    airtime_of_rate: object = None
    #: A8 listen-before-talk (owner gate 2026-09-25): a zero-argument callable returning True
    #: while the channel is occupied. ``None`` = no gate, which is the shipped default and
    #: byte-identical to before this existed.
    #:
    #: Consulted ONLY where a session is opened -- the first CONNECT and its retries. Never for
    #: in-session data: breaking a live ARQ exchange to yield is worse for both stations than the
    #: collision it avoids, and every HF incumbent reaches the same conclusion (ARDOP gates
    #: CALL/retry/CQ only). Taking a callable rather than a detector keeps the FSM modem-agnostic;
    #: the station wires it to the receiver's own carrier-presence sensor, so the busy decision and
    #: the demodulator's carrier decision come from one definition.
    channel_busy: object = None
    # The per-frame price of the FIRST window only -- before any frame from the peer has
    # decoded, so `airtime_of_rate` has no rung to look up. A robust-capable station seeds it
    # from the longest frame the peer can open with (the ~94.8 s deep CONNECT); a coherent-only
    # station leaves it ``None`` and the anchor's `frame_airtime_s` applies. It is a seed, not
    # a floor: it is consulted only while `_peer_rate_idx is None` and left behind the moment
    # a frame decodes. Kept separate from `frame_airtime_s` on purpose -- that field is the
    # running floor `_listen_for` and `_max_frames` widen from, and seeding *it* with 94.8 s
    # priced every window of the session at 94.8 s/frame (final review of the 2026-09-05 P0
    # batch, must-fix 2). Under H-ctl it is the link's ``cold_start_airtime_s`` method, read per
    # window, so each CONNECT attempt waits for its own reply (`_listen_for` calls it).
    cold_start_frame_airtime_s: float | Callable[[], float | None] | None = None
    # How `_max_frames` prices one frame of OUR next burst against the `max_burst_s` budget.
    #   "widen"   -- max(cfg.frame_airtime_s, tx_rung_airtime): the shipped rule. A crawl
    #                rung's 14.6 s frame forces the burst down, but a FAST rung's 0.37 s frame
    #                does NOT grow it past what the anchor's price allows.
    #   "tx_rung" -- price purely at the rung we will key, so a fast rung grows the burst too
    #                (rung 0, no Doppler: 11 -> 16 frames; at 1 Hz: 4 -> 15).
    # The growth arm is a live timing change the wall-clock instrument cannot see today
    # (`wallclock_sim.build_stations` does not wire `airtime_of_rate`), so it is a SELECTOR,
    # not a decision: Lane F's deferred `sweep_burst_growth` measures it, and the default is
    # "widen" until that sweep passes its stated rule (all three channel classes' median
    # cycle time not worse, 0 timeouts, 0 collisions, payload share not falling, delivery's
    # Wilson lower bound not dropping). Default-preserving by construction.
    burst_airtime_pricing: str = "widen"

    def __post_init__(self) -> None:
        if self.adaptive_burst_cap < self.max_burst_frames:
            raise ValueError(
                f"adaptive_burst_cap ({self.adaptive_burst_cap}) is below max_burst_frames "
                f"({self.max_burst_frames}); it is the ONLY ceiling on the adaptive branch, "
                f"so this config reads as a cap it does not enforce")
        if self.burst_airtime_pricing not in ("widen", "tx_rung"):
            raise ValueError(
                f"burst_airtime_pricing must be 'widen' or 'tx_rung', "
                f"got {self.burst_airtime_pricing!r}")


class TurnSession:
    """One end of a burst-mode half-duplex link.

    ``session_id`` identifies the connection on a shared frequency; the initiator picks it
    and the responder adopts it from the CONNECT. Frames carrying a different id are
    ignored outright, which is what stops a second pair within earshot from having its
    control frames accepted here (``docs/reference/prior_art_arq.md``).
    """

    def __init__(self, role: TurnRole, data: bytes = b"", *, session_id: int = 1,
                 k: int = 972, config: TurnConfig | None = None, rate_idx: int = 0,
                 compress: bool = True, callsign: str = "",
                 declared_doppler: float | None = None, end_to_end_crc: bool = True,
                 detected_ack: bool = False, calibrated_drive: bool = False,
                 calibrated_family: bool = True, target: str = "", stream: bool = False, idle_close_s: float = 0.0):
        self.role = role
        # O5-2 stream sessions (owner 2026-10-23, ARDOP/VARA ARQ's model): the session carries a
        # host's byte stream both ways and stays open until a host asks to close or it has carried
        # no DATA either way for `idle_close_s` (0 = never). Each host write is one record --
        # STREAM_RECORD_MAGIC, a 2-byte length, the bytes, a CRC-32 -- appended to the send stream
        # (:meth:`append`) and handed up as soon as it arrives in order and verifies
        # (:meth:`take_received`). No whole-stream seal or compression: the record carries its own
        # CRC, and a host's B2F payloads are already compressed.
        self._stream_mode = bool(stream)
        self.adopted_stream = False            # 4g: a plain callee answering a stream caller's CONNECT as a stream
        self.peer_wire_revision: int | None = None   # the peer CONNECT's wire-revision byte (frame v9), once heard
        self._idle_close_s = float(idle_close_s)
        self._close_requested = False
        self._rx_records: list[bytes] = []
        self._rx_parse_off = 0
        self._rx_taken = 0
        self._t_last_data: float | None = None
        if self._stream_mode:
            compress = False
            data = _stream_record(data) if data else b""
        # The capability byte this end advertises. `end_to_end_crc=False` withdraws
        # CAP_STREAM_CRC32 (owner gate 2026-09-28, item 3): the session then behaves exactly as a
        # pre-gate build -- it neither seals nor verifies, and tells its peer so -- which is the
        # paired "before" arm of `scripts/run_integrity_session.py` and the stand-in for a legacy
        # peer in the interop tests. Not a station flag: the check is the shipped behaviour.
        self._caps = CAP_V4 if end_to_end_crc else (CAP_V4 & ~CAP_STREAM_CRC32)
        if detected_ack:
            self._caps |= CAP_DETECTED_ACK
        if calibrated_drive:
            self._caps |= CAP_CALIBRATED_DRIVE
        if calibrated_family:
            self._caps |= CAP_CALIBRATED_FAMILY
        self.cfg = config or TurnConfig()
        self.session_id = session_id & 0xFF
        self.k = k
        self.rate_idx = rate_idx
        self.state = TurnState.IDLE

        # ---- v4 identity/negotiation (frame v4 PRD §2.2/§4) --------------------- #
        # Our callsign rides the CONNECT / CONNECT_ACK payload (§1.2): an unattended --serve
        # must identify itself on air (JA compliance gap the review's ops tier flagged; every
        # incumbent carries a callsign). Sanitized once here (uppercased, filtered to the §2.7
        # alphabet, truncated-with-warning past CALLSIGN_MAX_LEN) so what we store is exactly
        # what will fly. Empty stays empty — the sim and the station's un-plumbed path default
        # to no callsign, and the handshake still opens/closes without one.
        self.callsign = self._sanitize_callsign(callsign)
        # W-v5 item 4: the station a CONNECT of ours names ("" = anyone, a CQ-style call);
        # `connects_not_for_us` counts the CONNECT / CONNECT_ACKs the address filter dropped.
        self.target_callsign = self._sanitize_callsign(target)
        self.connects_not_for_us = 0
        # Our declared Doppler operand (§1.5): the number OUR end wants the symmetric rate rule
        # to evaluate. It rides CONNECT; both ends take the MIN of the two declarations
        # (NEGOTIATED-MIN, ratified §8/§9). A LOWER operand UNLOCKS the aggressive good-channel
        # rungs, so min biases AGGRESSIVE — an owner-revisitable safety tradeoff, backstopped by
        # the OLLA loop + measured-Doppler burst sizing (see negotiated_doppler_hz for the full
        # rationale). None = "no operand / measure it".
        self._declared_doppler = declared_doppler
        # The peer's advertised capability set and callsign, learned at CONNECT / CONNECT_ACK.
        # 0 / "" until the handshake carries them; the station gates future features off these.
        self._peer_capabilities = 0
        self._peer_callsign = ""
        # The peer's declared Doppler operand (§1.5); None until CONNECT carries it or the peer
        # omitted it. The NEGOTIATED operand is min(ours, theirs) once both are known.
        self._peer_declared_doppler: float | None = None
        # Set once a CONNECT / CONNECT_ACK is exchanged: True if the peer advertised the
        # doppler_operand capability, so the min-negotiation applies; False means fall back to
        # per-station measurement and the station logs the asymmetry (§3.1, kills the trap).
        self._doppler_operand_agreed = False

        # Compress the whole message stream before chunking, exactly as the retired
        # ArqSession did. This was never carried across when the turn protocol was written
        # as a new module beside stop-and-wait (the PRD does not mention compression at
        # all), so it silently left the deployable when v0.01/v0.02 were retired -- costing
        # the ~1.8x text multiplier on air. The wire always supported it: `Frame.compressed`
        # is bit 1 of the header and rides every DATA frame.
        #
        # Only adopt the compressed form if it is actually smaller. `compress` already
        # falls back to STORED so its output never exceeds len(data)+1, but a 1-byte growth
        # on an incompressible payload is still a loss worth declining.
        self._compressed = False
        self._plain_message = data   # what the receiver delivers: the end-to-end CRC covers it
        if compress and data:
            packed = _compress(data)
            if len(packed) < len(data):
                data, self._compressed = packed, True
        self._rx_compressed = False   # set from the DATA frames' compressed flag
        self._rx_rate_idx: int | None = None   # last DATA rung seen, to spot a re-chunk
        # The rung of the LAST frame decoded from the peer, of any type. Deliberately separate
        # from `_rx_rate_idx`, which is DATA-only because its job is the re-chunk guard: a
        # control-only turn (CONNECT_ACK, a lean ACK) must not look like a rate change to the
        # chunker, but it IS the best evidence of what the peer will key next, which is what
        # `_listen_for` needs to size its window (todo 0.6).
        self._peer_rate_idx: int | None = None
        # Worst-case airtime of one frame at the rung WE will transmit at next, committed
        # alongside `k` and the burst cap by :meth:`rechunk`. None = fall back to
        # `cfg.frame_airtime_s` (a single-rate session, and every pre-R1 caller).
        self._tx_frame_airtime_s: float | None = None
        self._proven_rate: int | None = None    # the rung a DATA turn was last answered on (slow start, `_max_frames`)
        self._entered_in_silence = False        # ...and whether the current rung was entered with the peer silent
        self._awaiting_rate: int | None = None
        # v4 (F1, §2.5): flips True once a DATA frame carrying stream_complete is DECODED and
        # DELIVERED in order (not merely held past a hole — a completion behind a hole is not
        # the message end yet). The honest delivery verdict `delivery_complete` reads this: a
        # DONE reached by retry exhaustion never saw the marker, so a truncated prefix reports
        # incomplete instead of a silent success. Reset on a fresh CONNECT (a new transfer).
        self._rx_stream_complete = False
        # Sequence of a decoded stream_complete frame that is currently held PAST A HOLE (not yet
        # delivered in order). When the hole fills and it drains contiguously, the marker flips.
        # None once resolved. Kept as the mod-256 wire seq; the completing frame is the message's
        # last, so within one in-flight window the value is unambiguous.
        self._rx_complete_seq: int | None = None

        chunk = max(1, max_data_payload_bytes(k, compact=True))
        # (seq, payload), with the sequence assigned once and for all. Selective
        # acknowledgement retires frames OUT OF ORDER, so the queue has to be keyed by
        # sequence rather than by position — an earlier version popped the head on every
        # ack and silently dropped the wrong chunk the moment a SACK arrived.
        # Keyed by ABSOLUTE index, not by the mod-256 sequence: past 256 chunks the
        # sequence space wraps, so chunk 5 and chunk 261 share a sequence and retiring by
        # sequence alone would drop the wrong one. The wire still carries index & 0xFF —
        # unambiguous because the in-flight window is far smaller than 256.
        # The stream and the chunking epoch are kept so the payload can be RE-CUT when the
        # rate changes to a rung with a different block size. Chunks are uniform within an
        # epoch, so a chunk's byte offset is (idx - epoch_start_idx) * chunk_size + epoch
        # start -- no per-chunk bookkeeping needed. See :meth:`rechunk`.
        # The end-to-end check (owner gate 2026-09-28, item 3). The stream is SEALED -- the
        # message plus a CRC-32 trailer (`arq.compression.seal_stream`) -- from construction,
        # because a peer's capabilities are PRESUMED to be this build's until its CONNECT /
        # CONNECT_ACK says otherwise (`stream_crc_agreed`). Presuming, rather than waiting for
        # the handshake, is what keeps the two ends' decisions equal when a CONNECT_ACK is lost:
        # the initiator then proceeds on any frame of the session (`_on_frames`), and a sender
        # that sealed only on a HEARD capability byte would fly an unsealed stream at a
        # responder that heard the CONNECT and verifies. `_consume_connect` re-cuts the stream
        # unsealed for a peer that says it lacks the bit, before any DATA frame is built.
        self._message_stream = data
        self._stream_sealed = (bool(self._caps & CAP_STREAM_CRC32) and bool(data)
                               and not self._stream_mode)
        if self._stream_sealed:
            data = seal_stream(data, self._plain_message)
        self._stream = data
        # Set once a CONNECT / CONNECT_ACK carrying the capability byte has been read.
        self._peer_caps_known = False
        # Receive side of the check: failed verifications of the completing frame this
        # transfer, whether the message was given up, and whether the abort is still to be
        # keyed (we may not own the turn at the instant the second failure lands).
        self._rx_integrity_failures = 0
        self._integrity_failed = False
        self._integrity_abort_pending = False
        # Send side: the peer tore the session down on a failed check (DISCONNECT reason).
        self._peer_integrity_abort = False
        self._chunk_size = chunk
        self._epoch_start_idx = 0
        self._epoch_start_byte = 0
        self._tx_queue: list[tuple[int, bytes]] = [
            (i, data[i * chunk:(i + 1) * chunk])
            for i in range((len(data) + chunk - 1) // chunk)]
        # Absolute index of the chunk carrying the LAST byte of the message — where
        # stream_complete rides (v4, F1, §2.5). -1 for an empty message (no data, no marker).
        # Updated on re-cut (indices renumber). The marker rides this chunk's frame and NOT
        # whichever frame merely ends a burst with remaining_after==0, because SACK-held chunks
        # (already at the peer, held past a hole) inflate remaining_after and would suppress the
        # marker on a transfer that IS complete once they drain.
        self._final_chunk_idx = len(self._tx_queue) - 1
        self._sent: list[int] = []        # sequences put on air this turn
        self._last_burst_completes = False   # our last key-down carried the stream's end (`peer_due_on_command`)
        # High-water mark: one past the highest stream byte ever put on air (issue 2). Bounds the stale-ack guard by
        # the in-flight span. 0 = nothing sent yet. And the stride of the last DATA burst (the one the peer's SACK is
        # cut at).
        self._max_sent_end = 0
        self._sack_stride = 0
        #: One past the last byte of the burst now in flight, or None: what a detected ACK says the peer has.
        self._inflight_end: int | None = None
        # H6: the value of `_max_sent_end` BEFORE the most recent `_build_burst` committed.
        # `_max_sent_end` is a high-water `max()`, so a burst that was built and then never
        # keyed cannot be discounted from it without the previous value -- and an inflated
        # high-water mark loosens the stale-ack guard, which would accept an ack for bytes
        # that never went out. Saved so `refit_burst` can restore it exactly.
        self._max_sent_end_before_build = 0
        # C1 S2: how long one fallback frame would be, set each turn by `arq.link.absorb_window`
        # from the link's `fade_listen_rung`. `None` whenever no fallback is armed, which is
        # every turn on a healthy link. Bridged as an attribute rather than a config field
        # because it moves per turn, like `snr_report_offset_db`.
        self.fade_fallback_airtime_s = None
        self.fade_fallback_burst_cap = None   # frames per burst on that rung (robust: 1)
        # The airtime of the rung our own newest report COMMANDS the peer to fly, set each turn by
        # `arq.link.absorb_window`. Distinct from `_peer_rate_idx`, which is what we last HEARD;
        # the gap between the two is exactly one burst, and that burst is the one a ceiling priced
        # on history cannot hold.
        self.commanded_frame_airtime_s = None
        self.commanded_burst_cap = None
        #: A8: how many times a session-opening transmission, or (owner gate 2026-09-27) a hold
        #: key-down, yielded to a busy channel.
        self.lbt_deferrals = 0
        self.late_replies_deferred = 0   # R: replies ready after the peer's ceiling, not keyed
        self.talk_watchdog_ends = 0      # sessions ended by `talk_no_progress_s`
        self.idle_refills = 0            # O5-buf: idle KEEPALIVEs rebuilt as DATA with the host's bytes
        self._dack_rx_since_full = 0     # detected ACKs accepted since the last full acknowledgement
        self.full_report_probes = 0      # robust KEEPALIVEs sent to draw a lost full report
        self._sack_reach_end: int | None = None   # the turn layer's deferral bound (`_deferred`)
        # `prd_data_unit_2026-10-11.md` §6.10. A compact frame carries no Ack, so on the crawl block an end owing an
        # acknowledgement sends it before its own data: `_acked_rx` is what the last ack-bearing frame we built said.
        self._acked_rx: tuple[int, frozenset[int]] = (0, frozenset())
        self._acked_rx_before_build = self._acked_rx
        # The peer resent data we already hold since our last ack-bearing frame: it did not hear that ack (PACTOR
        # re-acknowledges a repeated frame), so the acknowledgement is owed again.
        self._peer_resent = False
        self.owed_acks_keyed = 0
        # Our DATA bursts the peer has answered with nothing, in a row, while we still hear it: the fade fallback's
        # evidence for the end that hears (`arq.link.AdaptiveLink.observe_unanswered`), where silence never comes.
        self.unanswered_bursts = 0
        self._awaiting_answer = False
        # The run of peer DATA bursts that resent only bytes we had acknowledged: our acknowledgement went unheard (ARDOP's
        # IRS reads a repeated frame so). The link deepens our control tier on it (`AdaptiveLink.observe_acks_unheard`);
        # a burst that moves our receive state resets it.
        self.acks_unheard = 0
        self._dups_this_burst = False
        # SACK NO-RENEGE (Task 1.2 / review T3). Selective acknowledgement is ADVISORY, as in
        # TCP: it SUPPRESSES retransmission of the chunks the peer is holding past a hole, but
        # it never RETIRES them -- a chunk leaves _tx_queue only when the CUMULATIVE ack
        # passes it. A receiver may drop what it holds (a restart, an integrity give-up), and if
        # the sender had already retired it the data would be lost at both ends (measured under
        # the chunk index, which dropped the hold on every rate change: 333/1300 B, both done).
        # This set holds the queued indices currently suppressed; it is rebuilt from each
        # incoming ack, never accumulated, so the moment the peer stops SACKing a range the
        # chunk is eligible to send again. `docs/reference/adversarial_review_2026-08-29.md` T3.
        self._sack_held: set[int] = set()
        # Consecutive consumed acks showing the ends disagree about the stream (the peer's frontier behind bytes it
        # acknowledged, or every queued chunk SACK-held; see `_consume_full_ack`), and the sessions ended on it.
        self._all_held_acks = 0
        self.desyncs = 0
        # Desired transmit block size recorded by :meth:`rechunk`, applied at once or, from a path
        # that records it, before the next burst build (Task 1.5 / review T5). None = no re-cut pending.
        self._pending_k: int | None = None
        # Burst capacity of the rung the current cut will fly at, recorded by `rechunk`
        # alongside `k` and committed with it (they must move together, or a burst sized for
        # the coherent family is handed to a floor rung that can key exactly one frame).
        # None = unconstrained, the pre-rung-aware default for callers that pass only `k`.
        self._rung_burst_cap: int | None = None
        self._pending_burst_cap: int | None = None
        # Deferred twin of `_tx_frame_airtime_s`, recorded by `rechunk` and committed by
        # `_apply_pending_rechunk` on the same paths as `k` and the burst cap (todo 0.6).
        self._pending_frame_airtime_s: float | None = None
        self._rx_expected = 0       # next DATA seq we expect from the peer (byte unit: the absolute byte frontier)
        self._rx_buf: list[bytes] = []
        # Frames that arrived past a hole. They MUST be held, not dropped: the selective
        # acknowledgement below tells the peer we have them, so discarding one would lose
        # data outright. Bounded by the bitmap width — we can only report 8 of them.
        self._rx_ooo: dict[int, bytes] = {}

        # Reverse-path telemetry (ours of them / theirs of us), as in ArqSession.
        # `_last_snr` is None until a real window decodes: None -> quantize_snr -> SNR_UNKNOWN
        # (0x80) on the wire, so a frame sent before any measurement (a fresh CONNECT) or after
        # an all-lost window with no prior reading carries the honest "no measurement" sentinel,
        # not a fabricated 0.0 that crashes the peer's rate (WS1 1.3's wire half, frame v4 §2.3,
        # review T4). The peer reads None as "keep the current rung" (link._rung_for(None) ->
        # anchor). A real measurement (on_burst on a decoded window) overwrites it with the value.
        self._last_snr: float | None = None
        self._last_doppler: float | None = None
        # Receiver-commanded rate (WS2.y): the receive-side OLLA offset the link folds into the
        # SNR we REPORT, so the peer's transmit rung is steered through the one shared map
        # (`arq.link.absorb_window` sets it each window). `_last_snr` stays the raw measurement.
        self.snr_report_offset_db: float = 0.0
        self._peer_snr = 0.0
        # The peer's newest command for our transmissions (frame v9: the receiver decides): (rung, count code), None
        # until a frame with a measured report has carried one. `arq.link.absorb_window` hands it to the link.
        self._peer_cmd: tuple[int, int] | None = None
        # Receiver role: the link's map from a report to the command it carries (`AdaptiveLink.command_for`), set each
        # window by `arq.link.absorb_window`, so a detected ACK whose stepped report would change the command flies as
        # a full frame instead (`_maybe_detect_ack`). None (no link) skips that check.
        self.command_of = None
        # Option A (BACKLOG 2aa): whether a detected ACK keyed now is inside its design on the route the link would key
        # it on (`AdaptiveLink.detected_ack_covers`), set each window by `arq.link.absorb_window`; None skips the check.
        self.dack_covers = None
        # heard_from_peer flips on the first decoded frame, so a caller can distinguish
        # "peer reported 0 dB" from "no report yet" (the wire report starts at 0.0).
        self.heard_from_peer = False
        self._peer_had_data = False        # rule 3: the peer's queue as its frames state it (`ingest`)
        self._peer_more_queued = False
        self._peer_queue_known = False
        # ...and ours as the peer reads it: a station that told the peer it has nothing queued announces its first
        # data with more-queued a turn ahead, so the peer's window is never a control shape when a train comes.
        self._ever_keyed_data = False
        self._said_empty = False
        self._said_empty_prev = False
        self.data_announcements = 0
        self.turn_layer_reply_max_s = 0.0  # rule 3: the longest control reply the peer may key (`absorb_window`)
        self._ingested_frames: list[Frame] = []

        # THE SLOT. Design stance (2026-08-28, PACTOR's branch of the timing fork): the
        # turnaround is a fixed protocol constant both ends ship, and processing is
        # engineered to FIT it -- never the reverse. It does not adapt mid-session: an
        # elastic window that grows to accommodate slow decode was built, committed
        # (2c2f539) and reverted the same day, because widening windows to fit slow code
        # optimises the wrong thing -- turnaround dominates goodput (measured 792 -> 109 bps
        # as it goes 0 -> 3 s, docs/RESULTS.md). The CONNECT handshake still exchanges the
        # constant (shipped v0.02 behaviour; identical ends make it a no-op, a misconfigured
        # pair adopts the slower end's constant ONCE, at connect). The station polices the
        # slot every turn and reports violations; the fit knobs are burst size now and the
        # port later. docs/reference/prd_turn_protocol.md, "the slot is the budget".
        # and refined from what we actually observe, then told to the peer.
        self.turnaround_s = self.cfg.turnaround_s
        self._peer_burst_frames = 1   # how long to expect the peer's next burst to be
        # Encoded bytes actually handed to the transmitter -- header + payload + CRC of every
        # frame this session emits, RETRANSMITS AND CONTROL INCLUDED. The only honest
        # denominator for a net-efficiency ratio: `run_station_sim`'s `wire_bps` fell back to
        # `len(compress(payload))`, which is the compressed payload, not what went on air.
        # Counted at the session's public exits (`_count_wire`), so a cached M8 replay counts
        # too -- it is on the air whether or not it is a new codeword.
        self.wire_bytes_sent: int = 0
        # A session was actually OPENED at this end: the initiator entered CONNECTING, or the
        # responder adopted a peer's session id. A responder that never decoded a CONNECT was
        # never in a session (see `session_closed`).
        self._established = False
        self._connect_unconfirmed = False

        self.retries = 0            # consecutive failed turns
        # The time-bounded hold's level 2 (`TurnConfig.fade_hold_s`). The FSM stays clock-free:
        # `clock` is a zero-argument callable the ENVIRONMENT sets after construction (the
        # wall-clock sim its virtual `_now`, the station `time.monotonic`), the `channel_busy`
        # shape. `None` keeps the hold inert whatever the config says. `_t_last_progress` is
        # Mercury's "last ACK that advanced the send window", seeded when the session enters
        # `in_session` and reset on the progress event `advance` already counts.
        self.clock = None
        self._t_last_progress: float | None = None
        self._call_t0: float | None = None   # the opening CONNECT's time on `clock` (4b's call cap)
        self.hold_lbt_deferrals = 0    # hold key-downs A8 deferred to a busy channel
        self.silent_yields = 0         # silent windows this end let pass without keying (Y1/Y2 research)
        self.window_missed_frame = False  # the last window located a frame it could not decode (D4 (a)); wired per window
        self._heard_unanswered = False
        self.peer_path_robust = False     # Yr: the rung this end commands for the peer is robust (wired per window)
        self.silence_polls = 0            # Y research: recovery key-downs that polled instead of resending
        self.hold_windows = 0           # silent windows the hold, not the window budget, judged
        self._gave_up_by_hold = False
        # Once the hold has judged a window it stays the governing budget until FORWARD
        # PROGRESS, whatever the listen plan does in between. Measured without this (first
        # sweep, `fade+6-to--18@10s-for600s`, hold 750-1800 s): at the lift the responder heard
        # the peer's short KEEPALIVE -- a decode with no progress -- which disarmed
        # `fade_listen_rungs`, and the next silent window fired the WINDOW budget on a `retries`
        # that level 1 had run to 21 under the hold. A session that survived a 600 s fade died
        # 50 s after it lifted, 13 of 16 seeds. Mercury's no-progress budget governs until
        # progress, not until a plan changes; so does this.
        self._hold_latched = False
        self._disconnects = 0
        # Honest-exit flag (WS6.4): set when the session reaches DONE by retry exhaustion
        # BEFORE delivering — a CONNECT that never opened or a transfer that stalled mid-stream.
        # A sender's `done` alone cannot tell success from give-up (both are DONE); this can.
        # NOT set by the post-delivery DISCONNECT timeout, which is a clean close (data landed,
        # only the final ack was lost — ARDOP tears down anyway; silence, not failure).
        self._gave_up = False
        # M8 (prd_turn_protocol.md): bit-identical retransmits. Chase combining requires a
        # repeat to be the SAME codeword; re-encoding with live snr_q/ack fields made every
        # repeat different (15 genuine combines, 0 bytes delivered at -5 dB). DATA frames
        # cache by ABSOLUTE chunk index (the mod-256 wire seq collides past 256 chunks --
        # review E found silent-corruption paths in a (type, seq&0xFF) key); entries die on
        # ack retirement and wholesale on rechunk (a re-cut reuses indices for different
        # byte spans -- review F). Control frames replay only on their own consecutive
        # retry paths, where staleness is structurally one turn deep (review I).
        self._data_cache: dict[int, Frame] = {}
        self._ctl_cache: dict[FrameType, Frame] = {}
        self._linger_left = 0
        #: ``(session_id, ack_frame)`` of a DISCONNECT this session answered with close_at_once: the held station
        #: hands it to its next listening session as :attr:`prior_close`.
        self.closed_ack: tuple[int, Frame] | None = None
        #: ``(session_id, ack_frame, deadline_mono)``: a just-closed session whose duplicate DISCONNECT this IDLE
        #: responder still answers (ARDOP: "if another DISC ... matches the session ID of the previous connected
        #: session it replies with an END").
        self.prior_close: tuple[int, Frame, float] | None = None
        self._dup_close = False
        self.dup_closes_answered = 0
        self._peer_burst_over = False   # this window ended at the burst's announced end
        self.announced_end_replies = 0  # turns taken on an announced end, no handoff frame
        self.tx_frames = 0
        self.retransmits = 0
        #: Cumulative count of frames we SENT that the peer cumulatively acknowledged (delivered).
        #: Paired with `retransmits` (frames the ack forced to resend) it is the OLLA outer
        #: loop's success/failure feed; the station loop diffs both turn-over-turn.
        self.frames_delivered = 0
        # RFC 6298-style reply-latency estimator (`cfg.adaptive_reply`); None until a reply decodes.
        self._reply_srtt: float | None = None
        self._reply_rttvar: float = 0.0
        self._reply_backoff_s: float = 0.0
        # ---- detected ACK state (PRD 2026-09-29 step 2) ---------------------------------- #
        # Sender: chunks a detected ACK covered. SUPPRESSED from resend but kept -- the SACK
        # no-renege rule -- until a full acknowledgement retires them or, by not covering them,
        # releases them (a false detection then costs a resend, never data).
        self._provisional: set[int] = set()
        # Receiver: whether the burst just ingested was received WHOLE (its end_of_turn frame
        # held and the pointer exactly one past it), and the detected ACKs / frames since the
        # last full acknowledgement went out.
        self._last_burst_whole = False
        self._last_burst_frames = 0
        self._dack_since_full = 0
        self._dack_frames_since_full = 0
        # Both ends: the SNR report the rate command moves (half-dB units, as on the wire).
        # Receiver: the last report it sent in full, stepped by its commands. Sender: the last
        # report it read in full, stepped the same way. None until a full report has flown.
        self._dack_tx_ref_q: int | None = None    # receiver role: last report SENT, stepped by commands
        self._dack_rx_ref_q: int | None = None    # sender role: last report READ, stepped the same way
        # Receiver: the Doppler of the last full frame it sent, the one its command was mapped with until the next
        # (`Frame.report_doppler_q`, held by every detected ACK it keys). Unknown until a frame has flown.
        self._dack_tx_ref_dq: int = quantize_doppler(None)
        # Receiver: the command of the last full frame it sent (`AdaptiveLink.transmit` stamps it; the session predicts
        # it with `command_of`). Sender: the command of the last full frame it read, rebuilt into every detected ACK.
        self._dack_tx_ref_cmd: tuple | None = None     # (rung, count code, control tier), frame v9
        self._dack_rx_ref_cmd: tuple | None = None
        self.detected_acks_sent = 0
        self.last_dack_reason: str | None = None
        self.detected_acks_accepted = 0
        self.detected_acks_rejected = 0

    # ------------------------------------------------------------------ #
    @property
    def done(self) -> bool:
        return self.state is TurnState.DONE

    @property
    def session_closed(self) -> bool:
        """Terminal for teardown purposes: DONE, or never opened at all.

        A responder that never decoded a CONNECT was never in a session, so it has nothing to
        tear down -- and it must not transmit to "give up", because unsolicited keepalives on
        a shared frequency are exactly the 2026-08-28 incident (`_on_timeout`'s IDLE branch).
        Every incumbent's listening station behaves the same way: ARDOP sits in DISC, VARA
        listens, PACTOR's slave monitors. ``done`` alone is therefore the wrong invariant for
        a harness asking "did both ends converge?", and the IDLE life-bound belongs to the
        caller (`--max-keydowns`, the cumulative TX budget), not to the protocol.

        This is strictly weaker than ``done`` by one scenario, so any harness using it must
        ALSO assert that a never-established responder has ``tx_frames == 0`` -- otherwise a
        genuine regression (an IDLE responder keying) would pass silently.
        """
        return self.done or not self._established

    @property
    def gave_up(self) -> bool:
        """Reached DONE by retry exhaustion before delivering (WS6.4 honest exit). The sender's
        counterpart to the receiver's :attr:`delivery_complete`: a give-up must exit nonzero, a
        clean close (all data acked, or a post-delivery DISCONNECT timeout) exits zero."""
        return self._gave_up

    def received_data(self) -> bytes:
        """The reassembled message -- decompressed if the sender marked the stream so.

        A transfer that stalled mid-message leaves a *truncated* compressed blob, which no
        codec here tolerates; decompressing that raises, so it is caught and reported as
        "nothing complete yet" (``b""``) rather than as a corrupt delivery. A fully
        delivered stream decompresses cleanly.

        **With the end-to-end check agreed** (``stream_crc_agreed``, owner gate 2026-09-28) the
        message is delivered whole or not at all: ``b""`` until the completion marker has been
        committed, which happens only after the CRC-32 over the whole decoded message verified,
        and
        ``b""`` for good once the check has failed (:attr:`integrity_failed`). An unverified
        prefix is never handed up -- the frame CRC-16 is the only check on it, and a corrupt
        frame passes that at 2^-16 (``docs/bench_results/false_accept_2026-09-27.md``).
        """
        if self._stream_mode:
            return b"" if self._integrity_failed else b"".join(self._rx_records)
        raw = b"".join(self._rx_buf)
        if self.stream_crc_agreed:
            if self._integrity_failed or not self._rx_stream_complete:
                return b""
            try:
                return open_stream(raw, self._rx_decode())
            except StreamIntegrityError:   # pragma: no cover - completion commits only verified
                return b""
        if self._rx_compressed and raw:
            try:
                return _decompress(raw)
            except Exception:
                return b""
        return raw

    @property
    def delivery_complete(self) -> bool:
        """Honest receiver-side verdict: did the whole message stream arrive? (v4 F1, §2.5)

        True iff a DATA frame carrying ``stream_complete`` was decoded AND delivered in order —
        the sender sets that bit only on the truly final frame (last chunk + handoff), so seeing
        it means the reassembled buffer is the complete message, not a prefix. A session that
        reaches DONE by retry exhaustion (F1) never saw the marker, so this stays False and the
        truncation is *reported* rather than passing as a silent success. The station's honest
        exit code (WS6.4) reads this instead of the never-consumed ``more_fragments``.

        Note the completion is only credited once the marker frame is delivered IN ORDER: a
        completion held past a hole is a prefix, not the message end, so ``delivery_complete``
        stays False until the hole fills (:meth:`_drain_ooo`). If the final frame is lost
        outright the receiver is genuinely missing that chunk and correctly stays incomplete —
        never a false-complete.
        """
        return self._rx_stream_complete

    # ---- end-to-end message integrity (owner gate 2026-09-28, item 3) ------------------- #
    @property
    def stream_crc_agreed(self) -> bool:
        """The end-to-end check is in force: we advertise :data:`CAP_STREAM_CRC32` and the peer
        advertised it too -- or has not said yet, in which case it is presumed to run this build
        (see ``__init__``). The receiver verifies, and the sender seals, on exactly this. False
        only against a peer whose CONNECT / CONNECT_ACK lacked the bit; that pair runs
        unchecked, as every pair did before the gate."""
        ours = bool(self._caps & CAP_STREAM_CRC32)
        theirs = (bool(self._peer_capabilities & CAP_STREAM_CRC32)
                  if self._peer_caps_known else True)
        return ours and theirs

    @property
    def stream_crc_confirmed(self) -> bool:
        """Like :attr:`stream_crc_agreed`, but only on the peer's HEARD capability byte, never on
        the presumption -- what a station log records about who it was talking to."""
        return self._peer_caps_known and self.stream_crc_agreed

    @property
    def integrity_failed(self) -> bool:
        """The receiver gave the message up: its end-to-end CRC-32 failed
        :data:`STREAM_INTEGRITY_ATTEMPTS` times. Nothing was delivered (``received_data`` is
        ``b""``), and the session is torn down with :data:`DISCONNECT_REASON_INTEGRITY`."""
        return self._integrity_failed

    @property
    def integrity_rejections(self) -> int:
        """Completing frames rejected by the end-to-end check this transfer (0 on a clean one)."""
        return self._rx_integrity_failures

    @property
    def peer_integrity_abort(self) -> bool:
        """The PEER tore the session down because our message failed its check at its end: the
        message was not delivered and must be sent again in a new session (B2F's rule)."""
        return self._peer_integrity_abort

    def _restream(self, sealed: bool) -> None:
        """Re-cut the send queue from the message, with or without the end-to-end trailer.

        Only ever called before the first DATA frame has been built (`_consume_connect` checks),
        so no index, cache entry or acknowledgement refers to the old cut. The chunk size is
        unchanged: a pending re-cut (``rechunk``) still applies to the new stream exactly as it
        would have to the old one.
        """
        data = (seal_stream(self._message_stream, self._plain_message) if sealed
                else self._message_stream)
        chunk = self._chunk_size
        self._stream = data
        self._stream_sealed = bool(sealed and data)
        self._epoch_start_idx = 0
        self._epoch_start_byte = 0
        self._tx_queue = [(i, data[i * chunk:(i + 1) * chunk])
                          for i in range((len(data) + chunk - 1) // chunk)]
        self._final_chunk_idx = len(self._tx_queue) - 1

    def _rx_decode(self):
        """How the reassembled stream becomes the message: decompression when the sender's
        frames said the stream is compressed, else nothing. The end-to-end CRC is over the
        result, so a stream that fails to decompress fails the check."""
        return _decompress if self._rx_compressed else None

    def _nothing_sent_yet(self) -> bool:
        return (self._max_sent_end == 0 and not self._sent and not self._data_cache
                and self._epoch_start_idx == 0)

    def _completion_verifies(self, payload: bytes) -> bool:
        """Would committing ``payload`` -- the frame carrying the completion marker -- complete a
        message whose end-to-end CRC-32 verifies? Always True when the check is not agreed.

        On a failure the frame is NOT committed: the caller leaves ``_rx_expected`` where it is,
        so the cumulative ack keeps asking for it and the sender resends it. That repairs a
        corrupt final chunk. The second failure (:data:`STREAM_INTEGRITY_ATTEMPTS`) proves the
        corruption is upstream, in a chunk the sender has already retired, so the message is
        given up: the buffer is discarded and the abort is queued for the next turn we own.
        """
        if self._integrity_failed:
            return False
        if not self.stream_crc_agreed:
            return True
        try:
            open_stream(b"".join(self._rx_buf) + payload, self._rx_decode())
            return True
        except StreamIntegrityError:
            self._rx_integrity_failures += 1
            if self._rx_integrity_failures >= STREAM_INTEGRITY_ATTEMPTS:
                self._integrity_failed = True
                self._integrity_abort_pending = True
                self._rx_buf = []
                self._rx_ooo = {}
                self._rx_complete_seq = None
            return False

    def _abort_integrity(self) -> TurnAction:
        """Key the integrity DISCONNECT and enter teardown (B2F: abort, deliver nothing)."""
        self._integrity_abort_pending = False
        self.state = TurnState.DISCONNECTING
        self._disconnects = 1
        # A lean (96-bit) control frame holds no payload, so the reason rides in the SACK field, which every other
        # DISCONNECT sends as 0 (`_frame`).
        f = self._frame(FrameType.DISCONNECT, end_of_turn=True, seq=DISCONNECT_REASON_INTEGRITY)
        self._ctl_cache[FrameType.DISCONNECT] = f
        return TurnAction(frames=[f], listen_s=self._recovery_listen())

    def rechunk(self, k: int, max_burst_frames: int | None = None,
                tx_frame_airtime_s: float | None = None) -> bool:
        """Record the desired transmit block size and re-cut the unacknowledged stream at it.

        Without a re-cut the session ladder is confined to rungs sharing one ``k``, which
        cost the deployable its top rung (rung 0 carries k=1458 against everything else's 972).
        The obstacle was never the PHY; it was that chunks are cut once, at construction,
        against a ``k`` assumed constant for the session.

        **Every re-cut is safe** (v7, `prd_data_unit_2026-10-11.md` §6.3). A DATA frame names
        its bytes by their stream offset, so a frame of the old cut that still lands is placed
        where it belongs and the receiver keeps what it holds past a hole. The re-cut starts at
        the oldest unacknowledged byte, with data in flight or not; what was in flight, SACK-held
        or provisionally delivered crosses it as byte spans (:meth:`_recut_queue`). Under the
        v5 chunk index a re-cut waited for a safe point (an ack covering everything sent) and a
        quiet probe, and the receiver dropped its hold on every rate change (deleted 2026-11-09).

        ``tx_frame_airtime_s`` is the THIRD fact about that same rung
        (:attr:`arq.link.AdaptiveLink.tx_frame_airtime_s`), and it travels with the other two
        for the same reason. Block size, burst capacity and frame airtime all change together
        when the ladder moves; a session that updates only the first two sizes its bursts
        against the anchor's 1.317 s while keying a 14.6 s crawl frame, so ``by_time`` admits
        11 frames of a 15 s budget one such frame already overruns (todo 0.6, R1
        docs/reference/engineering_review_2026-09-05). It is committed wherever ``k`` is, so a
        deferred re-cut can never leave the three describing different rungs. ``None`` leaves
        it unchanged.

        ``max_burst_frames`` is the burst capacity of the same rung ``k`` was read from
        (:attr:`arq.link.AdaptiveLink.tx_max_burst_frames`) and travels with it: block size
        and burst capacity are two facts about one rung, and a caller that updates only the
        first hands a multi-frame burst to a floor rung whose acquisition locates exactly one
        frame. It is committed wherever ``k`` is, so a deferred re-cut never leaves the two
        describing different rungs. ``None`` leaves the bound unchanged -- the behaviour for
        callers that pass only ``k``, and for single-block ladders where it cannot bite.

        Returns ``True`` if the re-cut applied, ``False`` on a no-op (same ``k``, or nothing
        queued). Cheap to call every turn.
        """
        if k == self.k:
            # Re-targeting the CURRENT cut cancels any pending re-cut outright. The cap still lands: rungs 4/5/6 share k=96, so a move between them is a
            # no-op re-cut that can still change burst capacity.
            self._pending_k = self._pending_burst_cap = None
            self._pending_frame_airtime_s = None
            if max_burst_frames is not None:
                self._rung_burst_cap = max_burst_frames
            if tx_frame_airtime_s is not None:
                self._tx_frame_airtime_s = float(tx_frame_airtime_s)
            return False
        self._pending_k = k
        self._pending_burst_cap = max_burst_frames
        self._pending_frame_airtime_s = tx_frame_airtime_s
        return self._apply_pending_rechunk()

    def _apply_pending_rechunk(self) -> bool:
        """Apply a recorded re-cut if one is pending; every re-cut is safe (:meth:`rechunk`). Returns ``True`` iff a
        re-cut happened."""
        if self._pending_k is None:
            return False
        k = self._pending_k
        cap = self._pending_burst_cap
        airtime = self._pending_frame_airtime_s
        self._pending_k = self._pending_burst_cap = None
        self._pending_frame_airtime_s = None
        # The cap commits with `k` on every exit below, including the no-op one: both describe
        # the rung this cut will fly at, and a cut that keeps its block size can still have
        # changed the burst capacity underneath it.
        if cap is not None:
            self._rung_burst_cap = cap
        # The frame airtime is the third such fact (todo 0.6) and commits on exactly the same
        # paths, so the three never land apart.
        if airtime is not None:
            self._tx_frame_airtime_s = float(airtime)
        if k == self.k:
            return False
        new_chunk = max(1, max_data_payload_bytes(k, compact=True))
        if not self._tx_queue:
            # Re-anchor the epoch at the end of the stream: everything queued so far is delivered,
            # so the next chunk is the receiver's next-expected index, cut at the new size from
            # here. A one-shot session never queues again, but a stream session (O5-2) appends
            # after an empty queue, and without this `append` counted the old epoch's bytes at the
            # new chunk size, numbering past indices that were never sent: the receiver waited for
            # them forever while the sender read its pointer as stale (liveness fuzzer, 2026-10-24).
            self._epoch_start_idx = self._final_chunk_idx + 1
            self._epoch_start_byte = len(self._stream)
            self.k, self._chunk_size = k, new_chunk
            return False
        lowest = min(i for i, _ in self._tx_queue)
        start = self._epoch_start_byte + (lowest - self._epoch_start_idx) * self._chunk_size
        self._recut_queue(lowest, start, new_chunk)
        self.k = k
        return True

    def _recut_queue(self, lowest: int, start: int, new_chunk: int) -> None:
        """Re-cut everything from stream byte ``start`` into ``new_chunk``-byte chunks numbered from ``lowest``."""
        # A re-cut happens with state live (a burst in flight, a detected ACK's provisional suppression, a SACK hold):
        # carry each over as byte spans, so a new chunk wholly inside one inherits it. Without this a re-cut just after
        # a detected ACK released everything it had suppressed and the sender resent delivered data (protosim static
        # +4, 20 kB: 28.9 DATA frames a session against 16.4).
        prov, held, sent = self._spans(self._provisional), self._spans(self._sack_held), self._spans(self._sent)
        rest = self._stream[start:]
        self._tx_queue = [
            (lowest + j, rest[j * new_chunk:(j + 1) * new_chunk])
            for j in range((len(rest) + new_chunk - 1) // new_chunk)]
        # The final chunk (where stream_complete rides) renumbers with the re-cut: it is the
        # highest index in the freshly-cut tail (the last byte of the stream is in the last new
        # chunk). Already-delivered chunks (below `lowest`) are gone, so this is the new max.
        self._final_chunk_idx = lowest + len(self._tx_queue) - 1
        # The re-cut reuses queue indices for different byte spans; a cached frame replayed
        # across it would carry the old cut's payload (M8 review F). Flush wholesale.
        self._data_cache.clear()
        self._epoch_start_idx, self._epoch_start_byte = lowest, start
        self._chunk_size = new_chunk
        # The carried state, re-expressed over the new cut's indices.
        self._provisional, self._sack_held = self._inside(prov), self._inside(held)
        self._sent = sorted(self._inside(sent))

    @property
    def pending(self) -> int:
        """Payload chunks still to deliver. A chunk leaves the queue only when acked."""
        return len(self._tx_queue)

    # Width of the selective-acknowledgement bitmap, in frames past the cumulative ack.
    SACK_WIDTH = 8
    #: Consumed acks in a row that SACK-hold every queued chunk before the session is declared
    #: desynchronised. One can be a stale (wire-delayed) ack read against an older pointer.
    DESYNC_ACKS = 3

    def _sack_bits(self) -> int:
        """Bitmap of byte ranges held *past* the hole at the frontier ``_rx_expected``.

        Bit j: every byte of ``[frontier + (j+1)·S, frontier + (j+2)·S)`` is held, S the stride
        (:meth:`_rx_stride`). With one frame lost at the frontier and the burst cut at S these are
        exactly the frames past the hole; otherwise a bit is set only for bytes truly held, so a
        misaligned report under-reports and never claims a byte the receiver lacks. It rides in
        the ``seq`` field of a control frame.

        This reverses an earlier decision (PRD §5c) that cumulative acknowledgement was
        enough. That argument assumed a burst fits inside one coherence time and therefore
        fades as a unit; the burst-sizing measurement then put the optimum burst at several
        coherence times, where frames plainly fail independently — cumulative repeat resends
        1.5-1.7x as many frames as it needs to (``scripts/run_burst_sizing.py``).
        """
        if not self._rx_ooo:
            return 0
        S, f = self._rx_stride(), self._rx_expected
        held = [(st, st + len(pl)) for st, pl in self._rx_ooo.items()]
        bits = 0
        for j in range(self.SACK_WIDTH):
            if self._covered(held, f + (j + 1) * S, f + (j + 2) * S):
                bits |= 1 << j
        return bits

    # ---- byte positions (`prd_data_unit_2026-10-11.md` §6.3) ------------ #
    def _chunk_start(self, idx: int) -> int:
        """Stream byte at which queued chunk ``idx`` starts: chunks are uniform within an epoch."""
        return self._epoch_start_byte + (idx - self._epoch_start_idx) * self._chunk_size

    @staticmethod
    def _unwrap(wire: int, ref: int) -> int:
        """The absolute position nearest ``ref`` whose low 16 bits are ``wire`` (TCP's sequence arithmetic)."""
        d = (int(wire) - ref) % _POS_MOD
        return ref + (d - _POS_MOD if d >= _POS_MOD // 2 else d)

    def _rx_stride(self) -> int:
        """S, the SACK bitmap's stride: one DATA frame's payload on the rung of the last DATA frame decoded."""
        kof = self.cfg.k_of_rate
        if kof is not None and self._rx_rate_idx is not None:
            try:
                return max(1, max_data_payload_bytes(kof(self._rx_rate_idx), compact=True))
            except (IndexError, KeyError, ValueError):
                pass
        return max(1, self._chunk_size)

    @staticmethod
    def _covered(spans, lo: int, hi: int) -> bool:
        """Do the ``(start, end)`` byte spans cover every byte of ``[lo, hi)``?"""
        pos = lo
        for start, end in sorted(spans):
            if start > pos:
                break
            pos = max(pos, end)
            if pos >= hi:
                return True
        return pos >= hi

    def _spans(self, ids) -> list[tuple[int, int]]:
        """The byte spans of queued chunks ``ids``."""
        q = dict(self._tx_queue)
        return [(self._chunk_start(i), self._chunk_start(i) + len(q[i])) for i in ids if i in q]

    def _inside(self, spans) -> set[int]:
        """Queued chunks lying wholly inside ``spans``."""
        return {i for i, pl in self._tx_queue
                if spans and self._covered(spans, self._chunk_start(i), self._chunk_start(i) + len(pl))}

    @staticmethod
    def _dack_tag(pointer: int) -> int:
        """The detected ACK's 1-bit tag for a byte pointer: the parity of its 16 bits (v5's chunk pointer used its low
        bit, which a byte pointer moves only when a burst's payload total is odd)."""
        return bin(int(pointer) % _POS_MOD).count("1") & 1

    # ---- frame construction ------------------------------------------ #
    def _frame(self, ftype: FrameType, **kw) -> Frame:
        self.tx_frames += 1
        kw.setdefault("seq", 0 if ftype in (FrameType.DATA, FrameType.DISCONNECT) else self._sack_bits())
        # burst_len is the announced count of THIS burst (frame v4, §2.4). Control frames
        # (CONNECT/CONNECT_ACK/ACK/KEEPALIVE/DISCONNECT) are single-frame bursts, so default to
        # 1; a multi-frame DATA burst overrides it in _build_burst with the real count from
        # _max_frames. The receiver reads it off ANY decoded frame of the burst.
        kw.setdefault("burst_len", 1)
        if ftype is FrameType.DATA:
            self._ever_keyed_data = True
        elif ftype not in (FrameType.CONNECT, FrameType.CONNECT_ACK):
            self._said_empty_prev, self._said_empty = self._said_empty, not kw.get("more_queued", False)
        if not (ftype is FrameType.DATA and self.k == COMPACT_K):
            self._acked_rx = self._rx_state()       # this frame carries the Ack (a compact one does not)
            self._peer_resent = False
        return Frame(type=ftype, rate_idx=self.rate_idx, session_id=self.session_id,
                     ack_seq=self._rx_expected % _POS_MOD,
                     snr_q=quantize_snr(None if self._last_snr is None
                                        else self._last_snr + self.snr_report_offset_db),
                     report_doppler_q=quantize_doppler(self._last_doppler), **kw)

    def _rx_state(self) -> tuple[int, frozenset[int]]:
        """What an Ack sent now would say: the frontier and the held starts."""
        return self._rx_expected, frozenset(self._rx_ooo)

    def _ack_owed(self) -> bool:
        """Has the peer data we have not acknowledged: our receive state moved since our last ack-bearing frame, or
        the peer resent bytes we hold, so it did not hear that frame (§6.10)."""
        return self._rx_state() != self._acked_rx or self._peer_resent

    def _answer_state(self) -> tuple[int | None, int]:
        """Our oldest unacknowledged byte and the bytes the peer holds or provisionally has: what an answer moves."""
        if not self._tx_queue:
            return None, 0
        lo = self._chunk_start(min(i for i, _ in self._tx_queue))
        return lo, sum(len(pl) for i, pl in self._tx_queue if i in self._sack_held or i in self._provisional)

    def _note_answer(self, before: tuple[int | None, int], answered: bool) -> None:
        """Count a peer turn after our DATA burst, heard or silent, that answered none of it (§6.10)."""
        if not self._awaiting_answer:
            return
        self._awaiting_answer = False
        after = self._answer_state()
        if answered or after[0] is None or after != before:
            self.unanswered_bursts = 0
        else:
            self.unanswered_bursts += 1
        if answered or (after[0] is not None and after != before):
            self._proven_rate = self._awaiting_rate      # the turn layer's slow start: this rung carries a train

    @property
    def rx_frontier(self) -> int:
        """The receive byte frontier (absolute): the compact frame's acceptability window is centred on it
        (`arq.frame.COMPACT_WINDOW`, `arq.link.absorb_window`)."""
        return self._rx_expected

    @property
    def is_idle(self) -> bool:
        """No session yet — the only state where the window-level CFAR gate may fire."""
        return self.state is TurnState.IDLE

    @property
    def is_listening(self) -> bool:
        """The peer owns the turn and we are in a silent recovery window.

        Distinct from :attr:`is_idle` (no session at all) and from SENDING (we key next), and
        it is what makes :class:`TurnState`'s LISTENING member load-bearing rather than merely
        assigned. The station branches on it for its state label ("listening" / "idle" /
        "active"), so an operator watching the log can tell a station waiting out a lost
        handoff from one that has heard nothing at all.
        """
        return self.state is TurnState.LISTENING

    @property
    def connect_unconfirmed(self) -> bool:
        """Responder: we answered a CONNECT and have heard nothing from the peer since but CONNECTs
        -- so our CONNECT_ACK may not have crossed, and a robust re-CONNECT may follow."""
        return bool(self._connect_unconfirmed) and self.role is TurnRole.RESPONDER

    @property
    def expects_control(self) -> bool:
        """The next burst, if any, is control — M7 pins those to the anchor, so the
        receiver should try the anchor first. One definition, both callers (the station
        and the sim), so the sim can never green-light a control flow the station does
        not run."""
        if self.state in (TurnState.CONNECTING, TurnState.DISCONNECTING, TurnState.LINGER):
            return True
        # Y research (v7): after the keying end's own control-only key-down (a poll, an idle KEEPALIVE) the answer can
        # only be control, keyed on robust control on the robust path (v6), so this window decodes robust control
        # too; without it the caller never heard a rung-6 answer and re-keyed into it (P1b on v6, B:6:0, 14.9 s).
        # v9: after any robust key-down too -- on the robust path the answering end's answers are robust control (v6),
        # and a caller that expected none after its DATA train re-keyed into a 51.8 s rung-6 answer (P1b on v7,
        # -12.5 dB s2 B:6:0, 4.4 s).
        return bool((getattr(self, "_last_keyed_control", False) or float(self._tx_frame_airtime_s or 0.0) >= 5.0)
                    and self._y_on() and self._owns_silence())

    @property
    def peer_snr_db(self) -> float | None:
        """The peer's wire-reported SNR of OUR path (None until first decode) — the
        quantity `AdaptiveLink.on_peer_report` is documented to take. The first field
        session fed the link its OWN measurement of the peer instead, which chose the
        DISCONNECT rung from the wrong direction's SNR (prd_turn_protocol.md M7)."""
        return self._peer_snr if self.heard_from_peer else None

    @property
    def peer_command(self) -> tuple[int, int, int] | None:
        """The peer's newest command for our transmissions, (rung, count code, control tier), or None before one
        (frame v9)."""
        return self._peer_cmd if self.heard_from_peer else None

    @property
    def path_doppler_hz(self) -> float | None:
        """Our own last real measurement of the path's Doppler (the peer's frames; v9 carries no report of it)."""
        return self._last_doppler

    @property
    def ingested_frames(self) -> list[Frame]:
        """Own-session frames the most recent :meth:`ingest` admitted (the receive-side OLLA feed)."""
        return list(self._ingested_frames)

    @property
    def in_session(self) -> bool:
        """An established session in which a silent window means a missed burst, not "nobody
        calling yet": opened, peer heard, and not idle/establishing/tearing down."""
        return (self._established and self.heard_from_peer
                and self.state in (TurnState.SENDING, TurnState.LISTENING))

    # ---- v4 callsign / capabilities / doppler-operand (frame v4 PRD §2.7, §4) --- #
    @staticmethod
    def _sanitize_callsign(callsign: str) -> str:
        """Uppercase, filter to the §2.7 alphabet, and TRUNCATE-WITH-WARNING past 12 bytes.

        A callsign that overflows :data:`CALLSIGN_MAX_LEN` is truncated — never SILENTLY
        (frame v4 PRD §2.7, ratified §8/§9): the field is 12 bytes and a longer call
        (a rare special-event / contest / /MM string) is warned about so the operator sees
        the loss, not a mystery mis-attribution on air. Characters outside uppercase
        A-Z / 0-9 / '/' are dropped (also warned) since the wire alphabet does not carry them.
        """
        if not callsign:
            return ""
        up = callsign.strip().upper()
        filtered = "".join(c for c in up if c in _CALLSIGN_ALPHABET)
        # Warn only if a real (non-whitespace) character was dropped -- surrounding whitespace
        # is stripped silently, an illegal glyph is not.
        if any(c not in _CALLSIGN_ALPHABET and not c.isspace() for c in up):
            import warnings
            warnings.warn(
                f"callsign {callsign!r} has characters outside A-Z/0-9/'/'; "
                f"dropped to {filtered!r} for the wire", stacklevel=3)
        if len(filtered) > CALLSIGN_MAX_LEN:
            import warnings
            truncated = filtered[:CALLSIGN_MAX_LEN]
            warnings.warn(
                f"callsign {callsign!r} exceeds {CALLSIGN_MAX_LEN} bytes; "
                f"TRUNCATED to {truncated!r} on the wire (frame v4 §2.7)", stacklevel=3)
            return truncated
        return filtered

    def _connect_payload(self) -> bytes:
        """The CONNECT / CONNECT_ACK payload: the addressed v5 layout (PROTOCOL.md §7), one form since
        W-v5 B4. Per-session fields ride once at connect, never in every DATA frame (ARDOP's model)."""
        return self._addressed_payload()

    def _addressed_payload(self) -> bytes:
        """The v9 CONNECT / CONNECT_ACK payload (PROTOCOL.md §7), 13 bytes, and the CONNECT_ACK's 4 measured ones::

            byte 0      wire revision (:data:`WIRE_REVISION`)
            byte 1      capabilities, as v4, with :data:`CAP_STREAM_SESSION` (the session mode, 4g)
            byte 2      doppler_operand_q, as v4
            byte 3..4   target CRC16, big-endian: a CONNECT names the called station
                        (0 = anyone); a CONNECT_ACK names the caller it heard
            byte 5..12  own callsign, base 38 (:func:`pack_callsign`)
            byte 13..15 CONNECT_ACK only: measured turnaround, probe SNR, probe delay spread; 0xFF each
                        (reserved, :data:`CONNECT_ACK_MEASURED_LEN`)

        The declared-turnaround bytes are gone (v9 item 7): each end measures its peer's reply latency on the peer's
        replies (`AdaptiveLink.measured_turnaround_s`)."""
        target = self.target_callsign if self.role is TurnRole.INITIATOR else self._peer_callsign
        caps = (self._caps | (CAP_STREAM_SESSION if self._stream_mode else 0)) & 0xFF
        body = (bytes([WIRE_REVISION, caps, quantize_doppler(self._declared_doppler)])
                + callsign_crc16(target).to_bytes(2, "big") + pack_callsign(self.callsign))
        if self.role is TurnRole.RESPONDER:
            body += b"\xff" * CONNECT_ACK_MEASURED_LEN
        return body

    def _names_us(self, f: Frame) -> bool:
        """Does this CONNECT / CONNECT_ACK name this station, or no one (the v5 address filter)? Any
        other frame type passes. A payload too short to carry the field names no one."""
        if f.type not in (FrameType.CONNECT, FrameType.CONNECT_ACK):
            return True
        p = bytes(f.payload or b"")
        target = int.from_bytes(p[3:5], "big") if len(p) >= 5 else 0
        return target == 0 or target == callsign_crc16(self.callsign)

    def _consume_connect(self, payload: bytes) -> None:
        """Read the peer's callsign / capabilities / doppler-operand off a CONNECT payload.

        Tolerant of a short/legacy payload: the timing majority-vote (_read_timing) is done by
        the caller; here we read the v4 tail if it is present (byte 3 onward), and leave the
        peer fields at their defaults otherwise (a pre-v4 or truncated payload declares nothing,
        so the negotiation falls back to per-station measurement — the graceful path of §3.1).
        """
        if len(payload) >= 1:
            self.peer_wire_revision = int(payload[0])
        if len(payload) >= 2:
            self._peer_capabilities = payload[1]
        if len(payload) >= 3:
            self._peer_declared_doppler = dequantize_doppler(payload[2])
        if len(payload) >= ADDRESSED_PAYLOAD_LEN:
            self._peer_callsign = unpack_callsign(payload[5:ADDRESSED_PAYLOAD_LEN])
        # 4g: a plain callee answers a stream caller as a stream, before anything is sent or received.
        if (self.role is TurnRole.RESPONDER and not self._stream_mode and (self._peer_capabilities & CAP_STREAM_SESSION)
                and self._nothing_sent_yet() and not self._message_stream):
            self._stream_mode = True
            self.adopted_stream = True
        # NEGOTIATED-MIN doppler operand (§1.5, §3.1). Applies only when BOTH ends advertise the
        # capability (the actual min is computed in negotiated_doppler_hz, on the wire grid so
        # the two ends cannot split at a rung boundary). If either omits it, both fall back to
        # per-station measurement and the station logs the asymmetry (the trap stays diagnosable,
        # not silent).
        self._doppler_operand_agreed = bool(
            (self._peer_capabilities & CAP_DOPPLER_OPERAND)
            and (CAP_V4 & CAP_DOPPLER_OPERAND))
        # The end-to-end check (owner gate 2026-09-28). Once the peer's byte is heard the
        # presumption is replaced by what it said, and the send stream follows it -- re-cut
        # unsealed for a peer without the bit, sealed again for one with it -- but only while no
        # DATA frame has been built. After that the cut stands: the only way a sealed stream
        # reaches a peer without the bit is a legacy peer whose handshake reply was lost, and it
        # then delivers the 4-byte trailer as data (docs/bench_results/integrity_2026-09-28.md,
        # "Wire consequence").
        # A CONNECT / CONNECT_ACK too short to carry byte 3 is a peer that advertises nothing
        # (pre-v4, or a hand-built frame): known, and without the bit. The presumption is only
        # for a session in which no handshake frame was heard at all.
        self._peer_caps_known = True
        if self._nothing_sent_yet() and not self._stream_mode:
            want = self.stream_crc_agreed and bool(self._message_stream)
            if want != self._stream_sealed:
                self._restream(want)

    # ---- peer identity / negotiated operand (read by the station) -------------- #
    @property
    def peer_callsign(self) -> str:
        """The peer's callsign, adopted from CONNECT / CONNECT_ACK ("" until heard)."""
        return self._peer_callsign

    def advertise_calibrated_drive(self, on: bool = True) -> None:
        """Set or clear :data:`CAP_CALIBRATED_DRIVE` before the CONNECT / CONNECT_ACK is built.

        The station calibrates its drive after building the session (the ramp needs the rig open
        and the preflight passed), so the bit is set here rather than at construction."""
        self._caps = (self._caps | CAP_CALIBRATED_DRIVE) if on else (self._caps & ~CAP_CALIBRATED_DRIVE)

    def advertise_calibrated_family(self, on: bool = True) -> None:
        """Set or clear :data:`CAP_CALIBRATED_FAMILY` before the CONNECT / CONNECT_ACK is built (limp mode clears it)."""
        self._caps = (self._caps | CAP_CALIBRATED_FAMILY) if on else (self._caps & ~CAP_CALIBRATED_FAMILY)

    @property
    def peer_calibrated_family(self) -> bool:
        """The peer's CONNECT said it keys its coherent family at a calibrated drive (rung 0). ``False`` until heard."""
        return self._peer_caps_known and bool(self._peer_capabilities & CAP_CALIBRATED_FAMILY)

    @property
    def peer_calibrated_drive(self) -> bool:
        """The peer's CONNECT said it keys at a calibrated drive. ``False`` until heard."""
        return self._peer_caps_known and bool(self._peer_capabilities & CAP_CALIBRATED_DRIVE)

    @property
    def peer_capabilities(self) -> int:
        """The peer's advertised v4 capability bitfield (0 until the handshake carries it)."""
        return self._peer_capabilities

    @property
    def negotiated_doppler_hz(self) -> float | None:
        """The Doppler operand the symmetric rate rule should evaluate (frame v4 §1.5, §3.1).

        NEGOTIATED-MIN: when both ends advertised the ``doppler_operand`` capability, this is
        ``min(our declared, the peer's declared)``, both evaluated on the WIRE GRID (see below).
        This is what kills the ``--doppler`` pair-mismatch trap: a pair where one end declared
        0.1 Hz and the other None/0.3 Hz now agrees on the identical operand and predicts the
        same rung.

        **Why min biases AGGRESSIVE, and why that is acceptable (rationale corrected).** The
        good-channel rungs are unlocked when Doppler ``<=`` a cap (``_GOOD_MAX_DOPPLER_HZ`` =
        0.25, ``_SURFACE_MAX_DOPPLER_HZ`` = 0.5 in ``arq/rate_control.py``), so a LOWER operand
        UNLOCKS the more aggressive rungs. Min therefore biases toward the aggressive rung and
        can OVER-unlock on a genuinely-faster end (a 0.4 Hz path forced to a top rung when its
        own path wants a lower one). This is defensible because the declared operand is an
        estimate of the reciprocal shared path, and an over-aggressive pick is backstopped by
        burst sizing, which still runs on each end's own MEASURED Doppler (``_last_doppler`` /
        ``_max_frames``; under the turn layer the receiver's command, the rung's full turn). **That is the only backstop.** This sentence used to name the OLLA
        outer loop (``RateController.observe``) as a second one; ``observe`` has no production
        caller and does not run on air (reachability register row ``olla_outer_loop``, still
        ``known_dead`` after P2 A1 wired its enabler), so citing it would have been a claim of
        protection this station does not have.

        MAX would be the conservative alternative that protects the faster end at the cost of
        goodput on the slower one. Min is owner-ratified (§8/§9) and, with the wire-grid fix
        below, kills the split — the primary goal — but **min-vs-max is an owner-revisitable
        safety tradeoff**.

        **Wire-grid symmetry (the fix, 2026-08-30).** Both operands are compared as their
        ON-WIRE representation, ``dequantize_doppler(quantize_doppler(x))``. Our own declaration
        is a raw constructor float; the peer's arrives already round-tripped through the wire
        (``_consume_connect`` reads ``dequantize_doppler(payload[2])``). Comparing a raw float
        against a quantized copy of the SAME declaration let ``min`` pick the raw value on one
        end and the quantized value on the other, so the two ends held different floats for the
        same operand and split at a rung threshold (reproduced: 318 pair/SNR splits across 24
        declared pairs, e.g. declared (None, 0.26) -> operands (0.25, 0.26) -> rung (0, 2) at
        +12 dB). Quantizing our own operand first makes both ends ``min`` the identical wire
        value; the wire format is unchanged.

        The station feeds this into ``AdaptiveLink.on_peer_report`` in place of its own
        ``--doppler`` CLI value (the deferred one-liner). If negotiation did not happen (a peer
        that omitted the capability, or before CONNECT), it returns our own declared operand so
        the pre-negotiation behaviour is unchanged. ``None`` means "no operand — measure it".
        """
        if not self._doppler_operand_agreed:
            return self._declared_doppler
        # Compare on the wire grid: our declaration is raw, the peer's already arrived
        # round-tripped through quantize/dequantize, so quantize ours too or the two ends
        # min() different floats for the same value and split at a rung boundary (the 318-split
        # bug, 2026-08-30). None stays None ("measure it") — quantize_doppler(None) is the 255
        # sentinel, dequantize back to None.
        mine = dequantize_doppler(quantize_doppler(self._declared_doppler))
        theirs = self._peer_declared_doppler
        if mine is None:
            return theirs
        if theirs is None:
            return mine
        return min(mine, theirs)

    # ---- listen-ceiling derivation ----------------------------------- #
    def _listen_for(self, peer_frames: int) -> float:
        """The listen **ceiling** for a peer burst of ``peer_frames`` frames — the timeout backstop.

        Derived, not guessed: the peer's airtime plus one turnaround plus a guard. WS2 changed
        what a caller *does* with this number, not the number: the streaming caller replies when
        the peer's burst actually ends (``end_of_turn`` decodes) and only falls back to this
        ceiling when that signal was lost; the legacy full-window caller records the whole span.
        Either way this is the bound, and it is the fix for the defect that lost the field run's
        final ACK — that station recorded for a fixed 5 s regardless of what the peer was about
        to send. The value is intact so the degraded-path budget (§3.7) and the closed-form
        window arithmetic the T1 tests pin are unchanged.

        **Priced at the peer's rung, not ours** (todo 0.6, R1 docs/reference/
        engineering_review_2026-09-05). ``cfg.frame_airtime_s`` is one number seeded from the
        anchor, and the ladder spans 0.33 s (rung v4-1) to 94.8 s (a rung-6 deep CONNECT) — a
        286x spread. Pricing a crawl-rung peer at the anchor's 1.317 s gave a 2.82 s ceiling
        for a 14.6 s frame, so the window closed before the peer had finished keying and the
        session could not converge at depth. ``cfg.airtime_of_rate`` (the ladder owner's
        :meth:`arq.link.AdaptiveLink.rung_worst_frame_airtime_s`) is consulted whenever we have
        heard the peer at all; before that, and for a single-rate session, the configured
        constant stands.
        """
        aor = self.cfg.airtime_of_rate
        # Before the peer has been heard at all, the cold-start price applies if the caller
        # set one (a robust-capable station seeds it from the ~94.8 s deep CONNECT); it is
        # a *seed*, not a floor -- the moment a frame decodes, the peer's actual rung prices
        # the window and the seed is left behind. Final review must-fix 2: flooring the
        # running price at the seed made every window 94.8 s/frame for the session.
        #
        # Once heard: ``max`` with the configured (anchor) constant, never a replacement.
        # The ladder's fast rungs (rung v4-1: 0.33 s/frame) would otherwise pull the ceiling
        # 4x *below* the anchor's, a tightening of live coherent timing that no wall-clock
        # measurement backs. 0.6 fixes the ceiling being too short for a crawl peer; it does
        # not license shortening it anywhere else. Widening only.
        #
        # ``rate_idx`` is a 5-bit wire field and the ladder has 19 rungs, so a CRC-valid
        # frame from a longer-ladder peer names a rung the pricer does not know; fall back to
        # the constant rather than crash the session (R17 -- a new crash path this batch
        # would otherwise have introduced).
        if self._peer_rate_idx is None:
            cold = self.cfg.cold_start_frame_airtime_s
            if callable(cold):
                # H-ctl: the link prices the reply to the CONNECT it keyed last
                # (`AdaptiveLink.cold_start_airtime_s`), so each attempt waits for its own reply.
                cold = cold()
            per_frame = cold or self.cfg.frame_airtime_s
        else:
            per_frame = self.cfg.frame_airtime_s
            if aor is not None:
                try:
                    per_frame = max(per_frame, float(aor(self._peer_rate_idx)))
                except (IndexError, KeyError, ValueError):
                    pass
        # C1 S2: while a fallback is armed the peer may key a robust rung whose frame is far
        # longer than anything it has sent us -- rung 8 is 13.26 s against the anchor's ~2 s --
        # and the price above is read from the LAST rung heard, which by construction predates
        # the jump. Widening only, like the `aor` clause: a ceiling that is too short loses the
        # very burst the fallback exists to deliver, while one that is too long costs a
        # streaming receiver nothing, since it replies when the burst resolves.
        # PRICE BURSTS, NOT FRAMES (owner gate 2026-09-26, a defect fix). Each clause below is a
        # hypothesis about which rung the peer keys next, and a burst's length is a property of
        # ONE rung: its frame airtime times the frames IT can carry. Widening `per_frame` to the
        # fallback's 45.8 s and multiplying by the frame count of the last COHERENT burst (up to
        # 8) priced a transmission that cannot exist -- robust rungs carry one frame per burst --
        # and gave a responder a 644 s ceiling, behind every liveness failure in
        # `docs/bench_results/below_band_hold_instruments_2026-09-26.md`. The H6 lesson again:
        # two facts about a transmission, taken from two different rungs.
        bursts = [peer_frames * per_frame]
        fb = getattr(self, "fade_fallback_airtime_s", None)
        if fb:
            cap = getattr(self, "fade_fallback_burst_cap", None)
            bursts.append(min(peer_frames, int(cap)) * float(fb) if cap
                          else peer_frames * float(fb))
        # BE READY FOR THE RUNG WE ASKED FOR, not only the one we last heard. The `aor` clause
        # above prices from `_peer_rate_idx`, which is the rung of the last frame that DECODED --
        # so the very first burst after a rate change is priced for where the peer WAS. That is
        # not an edge case: the receiver commands the peer's rung with its own report, so every
        # ordinary rate change, every H6 re-cut and every robust establishment has a first burst
        # the ceiling was not sized for. Measured 2026-09-26: a 25.56 s rung-19 frame against a
        # 24.4 s capture span, which `StreamingReceiver` correctly refuses rather than truncating.
        # Bounded by the ladder we actually command, so unlike widening to the deepest rung on the
        # ladder it does not pin every quiet window at rung 6's 45.8 s.
        cmd = getattr(self, "commanded_frame_airtime_s", None)
        if cmd:
            cap = getattr(self, "commanded_burst_cap", None)
            bursts.append(min(peer_frames, int(cap)) * float(cmd) if cap
                          else peer_frames * float(cmd))
        reply_max = getattr(self, "turn_layer_reply_max_s", 0.0)
        control_only = bool(reply_max and self._peer_sends_control_only())
        if control_only:
            # Rule 3 (prd_turn_layer §3.5): a peer that has never had data and said its queue is empty can only answer
            # with a control shape, so its window is that shape, not the hypotheses above (a full train on the
            # commanded rung priced the initiator's windows at 121-237 s on stack-sim, 2026-11-09). A peer with data
            # announces it a turn ahead with more-queued, which restores them.
            bursts = [float(reply_max)]
        peer_turn = getattr(self, "turn_layer_peer_turn_s", 0.0)
        if peer_turn and self.state is not TurnState.LINGER and not control_only:
            # The peer's full turn (`arq.link.absorb_window`). Not while lingering: those windows only catch a repeated
            # DISCONNECT (stack-sim 2026-11-09, -2 dB@4k: four 28-60 s linger windows kept a responder on 205 s past
            # teardown against v7's ~60 s; the 2026-09-30 lesson below, again).
            bursts.append(float(peer_turn))
        extra = float(self.cfg.listen_keydown_bracket_s)
        # The learned reply allowance is capped AS A WHOLE at `adaptive_reply_max_s`, and not
        # applied while lingering (2026-09-30, `RF-bench`). Only the backoff was capped: replies
        # that arrived 15-20 s late in held-open windows inflated SRTT + 4*RTTVAR, every later
        # window grew to 73.5 s, and a responder's four linger turns -- which only need to catch
        # a repeated 2 s DISCONNECT -- kept it on the channel for ~5 minutes after teardown.
        if self.cfg.adaptive_reply and self.state is not TurnState.LINGER:
            adaptive = self._reply_backoff_s
            if self._reply_srtt is not None:
                adaptive += max(0.0, self._reply_srtt + 4.0 * self._reply_rttvar - self.turnaround_s)
            extra += min(adaptive, float(self.cfg.adaptive_reply_max_s))
        return (max(bursts)
                + self.turnaround_s + self.cfg.listen_guard_s + extra)

    def _keying_rung(self) -> int:
        """The rung the next burst keys: the link's stamp (`arq.link._stamp_tx`), else the construction rung."""
        r = getattr(self, "tx_rung_idx", None)
        return self.rate_idx if r is None else int(r)

    def _note_rate(self) -> None:
        """On a move to another rung, remember whether it was made in silence (the turn layer's slow start): the link
        keying its fade fallback, or our own silence counters up. Any other move is a report commanding the rung."""
        rung = self._keying_rung()
        if rung != getattr(self, "_seen_rate", None):
            self._seen_rate = rung
            self._entered_in_silence = bool(getattr(self, "tx_on_fallback", False)
                                            or self.retries > 0 or self.unanswered_bursts > 0)

    @property
    def peer_due_on_command(self) -> bool:
        """Whether the peer's reply in our window was due on the rung we command it: it may key DATA (its queue not
        known empty), or every reply is a full frame (no detected ACKs agreed), or the detected-ACK budget makes the
        next one a full report (`detected_ack_full_every`: the peer keys a full frame after that many minus one). A
        detected ACK is a code, not a frame on the commanded rung, so a window that missed one says nothing about the
        rung, unless the peer heard nothing of ours (then it answers on the rung), which this end cannot see. The count
        is of detected ACKs heard, so a missed one undercounts. Where this is False the dead-rung ledger bills a dark
        window at its base run, not the near-floor shortcut (BACKLOG 2v). A burst carrying the stream's end is answered
        in full whatever the peer heard (whole: a completing burst is answered in full; part: not whole; none: on the
        rung), so its window is due (bench 2026-12-01 s353: predicted a detected ACK there, rung 14 died two rounds
        late)."""
        if self._last_burst_completes:
            return True
        if not (self._peer_queue_known and not self._peer_more_queued):
            return True
        if not self.detected_ack_agreed:
            return True
        return self._dack_rx_since_full >= self.cfg.detected_ack_full_every - 1

    def _peer_sends_control_only(self) -> bool:
        """The peer has been heard, has never sent DATA, and its last frame said its queue is empty (rule 3's
        control-shape case; an unheard peer's queue is unknown, so it is not this case)."""
        return bool(self._peer_queue_known and not self._peer_had_data and not self._peer_more_queued)

    def observe_reply_latency(self, latency_s: float | None) -> None:
        """Feed one decoded reply's latency (seconds from our window opening to the peer's frame
        start, ``AdaptiveLink.last_reply_at_s``) into the RFC 6298 estimator, and clear the
        backoff. Inert unless ``cfg.adaptive_reply``."""
        if not self.cfg.adaptive_reply or latency_s is None or not _isfinite(latency_s):
            return
        lat = float(latency_s)
        if self._reply_srtt is None:
            self._reply_srtt, self._reply_rttvar = lat, lat / 2.0
        else:
            self._reply_rttvar = 0.75 * self._reply_rttvar + 0.25 * abs(self._reply_srtt - lat)
            self._reply_srtt = 0.875 * self._reply_srtt + 0.125 * lat
        self._reply_backoff_s = 0.0

    def _lbt_recheck_listen(self) -> float:
        """The window an opening CONNECT that yielded to a busy channel listens before asking again (BACKLOG 4d,
        defect fix 2026-12-06). ARDOP's call waits until its busy detector reads clear; this one waited a whole
        recovery window, and the station feeds its detector once per window, so a 5.6 s CW ID held the call 87.7 s
        (`RF-bench` 2026-12-06). The call's own budget is seconds (`call_cap_s`), so short windows cannot exhaust it."""
        return min(self._recovery_listen(), LBT_RECHECK_S)

    def _recovery_listen(self) -> float:
        """The recovery ceiling before seizing the turn, deliberately asymmetric by role.

        Both stations must never seize at the same moment: a half-duplex radio cannot hear
        a collision, so nothing would detect it and nothing would recover except another
        timeout. Making the two ceilings unequal by construction (initiator 1.0×, responder
        1.75×) removes the possibility rather than making it unlikely — **when both ends share
        the same ``_peer_burst_frames`` base**. Unequal bases can land the two ceilings close
        (a pre-existing property WS2 does not regress; streaming *removes* the decode-latency
        jitter that eroded the old margin), so the general case is a build-stage sweep, not a
        proof (``prd_streaming_receive.md`` §6 stage 2.5, the OQ3 seize sweep). Under streaming
        this ceiling is the timeout that fires only when a burst-end signal was lost; on a clean
        turn the reply keys at burst-end, well inside it.

        **The multiplier alone ties — todo 2.6, measured.** 1.75 = 7/4 is RATIONAL, so both
        ladders live on one T/4 grid: they do not merely land close, they TIE. Swept over
        ``(a, b) ∈ [1..64]²`` without the grid: 9 exact ties at the shipped defaults, 45/4096
        pairs inside the 0.8 s physical keying uncertainty at the deployed 1.3167 s frame, and
        172/4096 at rung v4-1's 0.3304 s.

        **The grid (``TurnConfig.seize_grid_s``; built, DEFAULT OFF).** Initiator ceilings are
        rounded UP onto multiples of Q, responder ceilings UP onto Q/2 + kQ, with Q = 2 ×
        (turnaround_s + PTT allowance 0.3 s) = 1.6 s at the defaults, which gives
        ``|c_i − c_r| ≥ Q/2`` for every pair at every geometry by arithmetic (min gap 0.800 s at
        all four frame airtimes; ``test_the_seize_grid_separates_every_pair_of_recovery_ceilings``).

        **Why it is still off — measured 2026-09-13 (WS2 step 3), sim, field config (rung 3,
        12 dB@4k, CFO 8 Hz, seed 1).** Enabling it by default is not just the T1 instrument re-pin
        P2 expected (``initiator_window_s`` 2.817 → 3.200 s). On the legacy full-window path it
        STOPS DELIVERY: 22/22 bytes → 0/22, both ends give up, because the initiator's 5.44 s
        re-key cycle and the responder's 5.6 s record + decode phase-lock so every CONNECT_ACK
        lands while the initiator is keying (6.10, 14.49, 22.89 s); the pre-grid 2.817 s window
        drifted into alignment instead. It also fails the STREAMING Pi-class run (cpu ratio 10,
        burst 1: bit-exact → 0 bytes), the streaming-flip pair and the causal-consistency test.
        A quantised ceiling trades a random tie for a deterministic lock at some geometries; the
        grid needs a de-phasing term (or a sweep that shows where it locks) before an owner turns
        it on. Strict xfail on the defaults in ``arq/tests/test_turn.py``.
        """
        base = self._listen_for(self._peer_burst_frames)
        raw = base * (1.0 if self.role is TurnRole.INITIATOR else 1.75)
        q = self.cfg.seize_grid_s
        if q is None:
            q = 2.0 * (self.turnaround_s + SEIZE_PTT_ALLOWANCE_S)
        if q <= 0.0:
            return raw
        eps = 1e-9      # a ceiling already ON its grid point must not round up a whole Q
        if self.role is TurnRole.INITIATOR:
            return q * max(1, _ceil(raw / q - eps))
        return q * (max(0, _ceil(raw / q - 0.5 - eps)) + 0.5)

    # ---- burst construction ------------------------------------------ #
    # Measured optimum burst duration, in coherence times. Two effects compete: turnaround
    # amortisation wants a long burst and saturates, while a fade costs the rest of the
    # burst under cumulative acknowledgement and so wants a short one. The balance sits at
    # ~5.6 Tc — fitted to the sweep in scripts/run_burst_sizing.py, which reproduces the
    # measured optimum exactly at 0.5, 1.0 and 2.0 Hz (32, 16 and 8 frames).
    # 5.6 was fitted under the pre-2026-09-06 noise convention. The N=32 re-measurement
    # (runbook step 7, 2026-09-07) found the optimum burst at 16 frames at every Doppler
    # 0.1-2.0 Hz, so this constant has lost its cited fit; its value is a gated protocol
    # question (docs/archive/STATUS_2026-10-06.md, P2 owner gates) and is left as-is until decided.
    _BURST_COHERENCE_TIMES = 5.6

    def _max_frames(self) -> int:
        """Burst size: sized to the measured coherence time, then bounded.

        **This is the improvement no surveyed protocol makes** (docs/reference/prd_turn_protocol.md
        §5b). VARA's data frame is a fixed 5225 ms, ARDOP's are fixed ~2 s and ~4 s, PACTOR
        runs a fixed 1.25 s cycle — none of them estimates Doppler, so none can adapt the
        burst to the path. Fractor measures it (``modem/doppler.py``) and the peer reports
        it back in every frame, so the burst can follow the channel instead of the spec.

        The Doppler used is our own measurement of the path (frame v9 carries no report of it; one path, one spread,
        both ways). Unknown Doppler falls back to the configured cap — a large burst on a fast path is the expensive
        mistake, so the safe default is the small one. The peer's command caps all of it on the rung it names
        (frame v9: the receiver decides the count; under the turn layer it commands the rung's full turn, rounded up
        to the wire code, so the turn binds).

        The rung's own capacity bounds all of it. `cfg.max_burst_frames` and the Doppler
        estimate are both properties of the *session*, and neither can see that the ladder
        moved to a rung whose acquisition locates one frame per key-down. Sizing against them
        alone builds a burst the floor family cannot key -- the block-boundary guard in
        `AdaptiveLink.transmit` does not catch it, because `k` agrees (rungs 4/5/6 carry
        k=96 legitimately) and only the burst length is wrong. Bounding here keeps the cut and
        the rung consistent at the one place burst size is decided; a crawl rung then simply
        takes more turns, which is what a crawl rung is for.
        """
        # `or` treated a cap of ZERO as "unset" and handed back the unbounded 1<<30, so a
        # cap of zero produced MORE frames than a cap of one (measured 15 vs 1). `None` is the
        # only "unset" (2.9(c)); a zero cap floors at one frame via the `max(1, ...)` below.
        rung_cap = (1 << 30) if self._rung_burst_cap is None else self._rung_burst_cap
        if self._rung_burst_cap is not None:
            # The turn layer (`prd_turn_layer_2026-11-09.md` §3.2): the geometry table's full turn on the keying rung
            # (`AdaptiveLink.tx_max_burst_frames`) is the burst; the queue cuts it shorter (`_build_burst`), nothing
            # pads it. The 16-frame cap, the 15 s budget and the Doppler sizing are the table's to replace (§4).
            self._note_rate()
            if (rung_cap > 1 and (self._tx_frame_airtime_s or 0.0) >= _SLOW_START_FRAME_S
                    and self._proven_rate != self._keying_rung()):
                if not self._entered_in_silence:
                    self._proven_rate = self._keying_rung()   # a report moved us here: the peer measured this rung
                else:
                    # Slow start (TCP's, per rung) for a rung the session fell to in silence: the fade fallback steps
                    # down blind, one rung per three silent windows, so three unanswered 58 s rung-8 trains cost
                    # ~170 s a step where three 13 s frames cost ~40 (protosim 2026-11-10: -13 dB then vanish at
                    # 300 s, 9 of 16 delivered against v7's 15). A rung a report commanded keeps its train: applied
                    # on every move, slow start withheld the trains a ramping fade delivers on the way down (-18 dB
                    # fade 1.13x -> 0.99x of v7). The earned-train experiment it replaces cut to one block on any
                    # unanswered burst, the rung's own losses included.
                    return 1
            return max(1, min(rung_cap, self._commanded_count()))
        # Priced at the rung WE will key, not at the anchor (todo 0.6): `cfg.max_burst_s` is an
        # airtime budget, so dividing it by the anchor's frame overstates the burst by the ratio
        # of the two rungs' airtimes -- 11x at rung 0 (0.369 s against the anchor's 1.317 s),
        # and understates nothing, because a crawl rung's 14.6 s frame already overruns the
        # whole 15 s budget on its own. Falls back to the configured constant when the ladder
        # owner has not committed a rung airtime (a single-rate session, every pre-R1 caller).
        # Widening only, like `_listen_for`: a crawl rung's 14.6 s frame still forces
        # `by_time == 1` (the defect 0.6 fixes), but a fast rung's 0.37 s frame must NOT
        # grow the burst past what the anchor's price allows -- at rung 0 that would be
        # 11 -> 16 frames (no Doppler) and 4 -> 15 (1 Hz) on the *default* station, a
        # live timing change the wall-clock instrument cannot yet see because
        # `wallclock_sim.build_stations` does not wire `airtime_of_rate`. Final review
        # must-fix 3. The fast-rung growth is deferred until that instrument measures it.
        if self.cfg.burst_airtime_pricing == "tx_rung":
            per_frame = max(self._tx_frame_airtime_s or self.cfg.frame_airtime_s, 1e-6)
        else:
            per_frame = max(self.cfg.frame_airtime_s, self._tx_frame_airtime_s or 0.0, 1e-6)
        by_time = max(1, int(self.cfg.max_burst_s / per_frame))
        hard_cap = max(1, min(self.cfg.max_burst_frames, by_time, rung_cap, self._commanded_count()))
        if not self.cfg.adaptive_burst or not self._last_doppler:
            return hard_cap
        coherence_s = 1.0 / max(self._last_doppler, 1e-3)
        want = self._BURST_COHERENCE_TIMES * coherence_s / per_frame
        return max(1, min(int(round(want)), by_time, self.cfg.adaptive_burst_cap, rung_cap,
                          self._commanded_count()))

    def _commanded_count(self) -> int:
        """The frames the peer's newest command allows on the rung we key: its count where we key the rung it names,
        else no bound (a fade fallback or the mirror keys a rung the command did not name)."""
        cmd = self._peer_cmd
        if cmd is None or self.command_of is None or int(cmd[0]) != self._keying_rung():
            return 1 << 30      # no command, a rung it did not name, or no link (no map: it neither commands nor obeys)
        return count_from_code(int(cmd[1]))

    def _build_burst(self, cap: int | None = None) -> list[Frame]:
        """Fill one key-down: queued DATA, or an IDLE frame when there is nothing to send.

        The last frame always carries ``end_of_turn`` — that is the handoff, and the reason
        the peer knows the channel is now free rather than inferring it from silence.

        SACK no-renege (Task 1.2 / review T3): chunks the peer is holding past a hole stay in
        ``_tx_queue`` but are SUPPRESSED here -- skipped when filling the burst -- so they are
        not resent while outstanding, yet remain available to resend if the peer later drops
        them. The burst is therefore built from the queue MINUS ``_sack_held``.
        """
        # Apply any recorded re-cut now that we are about to build (a no-op unless one is
        # pending). Keeps build-k == the k this burst will fly at.
        self._apply_pending_rechunk()
        # The full report the peer's detected-ACK budget forces (every `detected_ack_full_every`) did
        # not arrive: at depth it is lost where the detected ACK is not, and a sender with new data
        # never times out into the robust recovery that would draw one, so nothing ever retired and the
        # session gave up while delivering (liveness fuzzer, -15 dB, 2026-10-24). Solicit it with a
        # KEEPALIVE on the anchor instead of adding more provisional data.
        if self._provisional and self._dack_rx_since_full >= self.cfg.detected_ack_full_every:
            f = self._frame(FrameType.KEEPALIVE, end_of_turn=True, more_queued=bool(self._tx_queue))
            f.robust = True
            self._note_full_ack(f)
            self.full_report_probes += 1
            return [f]
        if self.k == COMPACT_K and self._tx_queue and self._ack_owed():
            # A compact frame has no Ack (§5.7), so an end with data of its own and peer data unacknowledged would
            # never acknowledge it: two-way data on the crawl block resent the same frames until the watchdog
            # (`prd_data_unit_2026-10-11.md` §6.9; v5's re-cut probes carried the acks). Acknowledge first, as
            # PACTOR and VARA do before a changeover; the data goes on the next turn we own.
            f = self._frame(FrameType.KEEPALIVE, end_of_turn=True, more_queued=True)
            self._maybe_detect_ack(f)
            if f.detected_ack is None:
                self._note_full_ack(f)
            self.owed_acks_keyed += 1
            return [f]
        if self._tx_queue and self._said_empty and not self._ever_keyed_data:
            # Rule 3's other half: the peer prices our reply as a control shape while we have said we have nothing
            # queued, so the first data is announced a turn ahead (`prd_turn_layer` §3.5 r. 3; ARDOP's and PACTOR's
            # changeover is likewise announced) rather than keyed into a window that would close on its preamble.
            f = self._frame(FrameType.KEEPALIVE, end_of_turn=True, more_queued=True)
            self._note_full_ack(f)
            self.data_announcements += 1
            return [f]
        # Chunks the peer is holding are suppressed but kept; send the rest, oldest first.
        sendable = [(i, pl) for i, pl in self._tx_queue
                    if i not in self._sack_held and i not in self._provisional]
        if self._tx_queue:
            # Deferred chunks wait for the cumulative ack; new data is cut only while the in-flight span stays below
            # half the 16-bit offset space, so `_BYTE_WINDOW`'s assertion stays unreachable (review N3).
            lo = self._chunk_start(min(i for i, _ in self._tx_queue))
            sendable = [(i, pl) for i, pl in sendable if not self._deferred(i, pl)
                        and self._chunk_start(i) + len(pl) - lo < _BYTE_WINDOW]
        if self.k == COMPACT_K and self._tx_queue:
            # A compact frame is accepted only within COMPACT_WINDOW of the peer's frontier, which is at or past our
            # oldest unacknowledged byte, so nothing ending further out than that is keyed (`arq.frame`).
            lo = self._chunk_start(min(i for i, _ in self._tx_queue))
            sendable = [(i, pl) for i, pl in sendable if self._chunk_start(i) + len(pl) - lo <= COMPACT_WINDOW]
        n = min(self._max_frames(), len(sendable))
        # H6: an explicit ceiling from the KEY boundary, not the build boundary. `_max_frames`
        # bounds the burst by the rung capacity known when the action was built; the ladder can
        # move before it is keyed, and `refit_burst` re-enters here with the capacity that will
        # actually apply. `None` leaves every existing caller byte-identical.
        if cap is not None:
            n = min(n, max(int(cap), 0))
        burst: list[Frame] = []
        if n == 0:
            # ARDOP's IDLE: nothing sendable this turn (queue empty, or everything still
            # suppressed by the peer's SACK). It hands the turn over so the peer can speak,
            # but the peer claiming it is what actually transfers ownership.
            f = self._frame(FrameType.KEEPALIVE, end_of_turn=True, more_queued=False)
            if self.retries > 0:
                f.robust = True     # recovery traffic rides the anchor (M7 review B)
            else:
                self._maybe_detect_ack(f)
            if f.detected_ack is None:
                self._note_full_ack(f)
            return [f]
        # Anything still owed after this burst -- suppressed chunks included -- means the
        # transfer is not finished, so the flags must say "more to come".
        remaining_after = len(self._tx_queue) - n
        # The announced count (v4, §2.4). 5 bits hold 1..31; a burst larger than 31 (not
        # reachable at the deployed cap of 16, but possible under a large adaptive_burst_cap)
        # announces 0 = "unannounced" and falls back to end_of_turn/ceiling, rather than
        # wrapping `n & 0x1F` to a smaller, wrong count that would truncate the burst.
        announced = n if n <= 0x1F else 0
        for i in range(n):
            abs_idx, payload = sendable[i]
            last = (i == n - 1)
            # M8: a re-sent chunk replays its cached frame VERBATIM so the repeat is the
            # same codeword and the peer's Chase combiner can stack it. The final frame of
            # a multi-frame burst is always built fresh — it is where the peer reads
            # ack/telemetry from (end_of_turn), so currency wins there and combining for
            # that slot is honestly forfeited; a single-frame burst replays verbatim,
            # which is exactly the deep-SNR regime the -5/-6 dB bench measured (review I).
            want_mf = not (last and remaining_after == 0)
            want_mq = remaining_after > 0
            # stream_complete (v4, F1, §2.5): the message boundary, set ONLY on the frame carrying
            # the FINAL chunk of the whole transfer (the last byte of the stream). Distinct from
            # end_of_turn (the burst boundary): a mid-message burst hands off but does not complete
            # the stream. Keyed off the final chunk's absolute index, NOT `remaining_after==0`,
            # because SACK-held chunks (already at the peer, held past a hole) sit in `_tx_queue`
            # and inflate `remaining_after`, so a transfer that IS complete once they drain would
            # never get the marker. It must also be the burst handoff (`last`): the marker rides a
            # frame the receiver reads as the turn's end. The receiver credits COMPLETE only when
            # this frame is delivered in order; a DONE reached by retry exhaustion never built it,
            # so a truncated prefix is no longer silent (fuzz F1).
            want_sc = last and abs_idx == self._final_chunk_idx and not self._stream_mode
            # CRAWL EXEMPTION (owner gate 2026-09-18): a crawl rung replays nothing verbatim.
            # The verbatim repeat below exists so the receiver can Chase-combine two looks at the
            # SAME codeword (prd_turn_protocol.md M4), and the crawl family produces no channel LLR
            # to combine (`arq.phy.RungLink._receive_floor` returns `channel_llr=None`;
            # Chase-on-crawl is gated, prd_robust_mode.md §6.2). What the repeat DOES carry on a
            # crawl rung is a stale `snr_q`: the report is the one measured before the rung moved,
            # and since the peer picks its transmit rung from that report, a sender stuck
            # retransmitting keeps commanding a rung it can no longer decode while its own silence
            # steps never reach the wire. Measured: that deadlock is all 5 of the sessions the
            # surface-priced crawl ladder lost where the head delivered (`sim`, ccir_moderate
            # -15.5...-14.5 dB@4k, seeds 1-16, `~/fractor-bench-data/2026-09-17_crawl_surface/`).
            # So on a crawl rung the frame is rebuilt, which refreshes `snr_q` and the command (and
            # `ack_seq`, also current rather than stale). Everything else is unchanged: the chunk's
            # `seq`, payload and position flags are recomputed to the same values, so the receiver's
            # ordering and dedup see exactly what they saw before.
            cached = None if self.rate_idx in NO_VERBATIM_REPEAT_RUNGS \
                else self._data_cache.get(abs_idx)
            if (cached is not None and not (last and n > 1)
                    and cached.end_of_turn == last
                    and cached.more_fragments == want_mf
                    and cached.more_queued == want_mq
                    and cached.stream_complete == want_sc
                    and cached.burst_len == announced):
                # Verbatim replay is only bit-identical if the position flags still hold.
                # A mid-burst chunk left alone by SACK becomes the sole (final) frame of
                # the retry; replaying its cached end_of_turn=False would silently drop
                # the turn handoff and cost a full timeout cycle (review: finder A1).
                # burst_len (v4, §2.4) and stream_complete (§2.5) ride the header too, so they
                # must also match — a resend at a different burst size / completion state is not
                # a bit-identical Chase repeat, and replaying a stale count / marker would
                # misannounce the burst or fabricate a completion the transfer had not reached.
                burst.append(cached)
                continue
            f = self._frame(
                FrameType.DATA, payload=payload,
                seq=self._chunk_start(abs_idx) % _POS_MOD,
                compressed=self._compressed,
                more_fragments=want_mf,
                end_of_turn=last, more_queued=want_mq, burst_len=announced,
                stream_complete=want_sc)
            self._data_cache[abs_idx] = f
            burst.append(f)
        self._max_sent_end_before_build = self._max_sent_end
        self._sent = [abs_idx for abs_idx, _ in sendable[:n]]
        self._awaiting_answer = True
        self._awaiting_rate = self._keying_rung()      # the rung an answer to this burst proves (slow start)
        # The span from the oldest unacknowledged byte to one past the newest ever sent bounds an ack's forward
        # progress (issue 2's guard, `_consume_ack`) and must stay inside half the 16-bit offset space, so a wire
        # position unwraps unambiguously. The stride is the one the peer's next SACK will be cut at (its
        # `_rx_stride`), recorded for `_consume_ack`.
        self._sack_stride = self._chunk_size
        sent_end = max(self._chunk_start(i) + len(pl) for i, pl in sendable[:n])
        self._max_sent_end = max(self._max_sent_end, sent_end)
        self._inflight_end = sent_end
        lo = self._chunk_start(min(i for i, _ in self._tx_queue))
        assert self._max_sent_end - lo < _BYTE_WINDOW, (
            f"in-flight span {self._max_sent_end - lo} B reached half the 16-bit offset space")
        return burst

    def _count_wire(self, act: TurnAction) -> TurnAction:
        """Charge ``act``'s frames to :attr:`wire_bytes_sent` and return it unchanged.

        Called at the session's PUBLIC exits (`start`, `on_burst`) rather than in the burst
        builders, so every emitted frame is counted exactly once whatever path built it --
        including the cached control replays and the M8 verbatim DATA replays, which are on
        the air like any other frame. `Frame.to_bytes()` is header (9) + payload + CRC (2),
        i.e. exactly what `to_bits` pads into the PHY block.
        """
        if act.frames:
            self._last_keyed_control = not any(f.type is FrameType.DATA for f in act.frames)
        if (act.frames and self._y_on() and not self._owns_silence()
                and self.state not in (TurnState.CONNECTING, TurnState.IDLE)):
            # Y research: on the robust path the answering end's control answers ride robust control, as recovery
            # traffic does on main (M7) -- its acknowledgement must survive the fade the caller is keying through. Keyed
            # on its ordinary reply rung (a stale coherent command), a rung-3 KEEPALIVE answered a rung-6 DATA at -18 dB
            # and was lost, and the caller's hold expired with the stream moving (P6 on Yr v5, the 1200 s fade, seed 10).
            for f in act.frames:
                if f.type in (FrameType.KEEPALIVE, FrameType.ACK):
                    f.robust = True
        if (act.frames and act.listen_s and getattr(self.cfg, "answer_start_window", 0) == 3
                and self._y_on() and self._owns_silence()
                and self.state not in (TurnState.CONNECTING, TurnState.IDLE)):
            # Mode 3 (research): cap every keying-end window at the answer-start bound, teardown included (the 85.6 s
            # DISCONNECT wait), and raise it to the bound only after a robust key-down, whose answer lags most. Mode 2's
            # floor on coherent windows slowed recovery where base's ~3 s windows were safe (P6 on Yr v4: 0 dB static
            # 1.38x, the 0 dB fade 1.37x).
            robust = float(self._tx_frame_airtime_s or 0.0) >= 5.0
            margin = float(self.cfg.answer_start_margin_s) if robust else float(self.cfg.answer_start_margin_coherent_s)
            bound = (float(self.turnaround_s) + float(self.cfg.listen_guard_s)
                     + float(self.cfg.listen_keydown_bracket_s) + margin)
            act = replace(act, listen_s=bound if robust else min(float(act.listen_s), bound))
        elif (act.frames and act.listen_s and getattr(self.cfg, "answer_start_window", 0) == 2
                and self._y_on() and self._owns_silence()
                and self.state not in (TurnState.CONNECTING, TurnState.IDLE)):
            # Y1x research: under Y an answer starts within the peer's turnaround plus its decode lag or never, so the
            # keying end's window is exactly that bound, teardown included: never longer (a lost DISCONNECT waited out an
            # 85.6 s robust price, the stream fuzzer's static+12-loss0.2 s6) and never shorter (a 3.08 s DISCONNECT retry
            # keyed 0.6 s into an ACK decoded 3.6 s late). The lag margin follows our keyed rung's family (the rigs: robust
            # answers p99 1.2 s, max 4.4; coherent p99 2.9 s), coherent frames being under 3 s and robust over 8 s.
            robust = float(self._tx_frame_airtime_s or 0.0) >= 5.0
            margin = float(self.cfg.answer_start_margin_s) if robust else float(self.cfg.answer_start_margin_coherent_s)
            act = replace(act, listen_s=float(self.turnaround_s) + float(self.cfg.listen_guard_s)
                          + float(self.cfg.listen_keydown_bracket_s) + margin)
        elif (act.frames and act.listen_s and getattr(self.cfg, "answer_start_window", False)
                and self._y_on() and self._owns_silence()
                and self.state not in (TurnState.CONNECTING, TurnState.DISCONNECTING, TurnState.IDLE)):
            # Y1e research (`prd_silent_turn_2026-12-02.md`): under Y the peer keys only in answer, at its turnaround
            # after our key-down, so our ceiling need reach only the latest an answer can START; a located answer
            # holds the window open to its end (the receiver's carrier hold and preamble lookahead). A full-length
            # ceiling made every silent round cost the longest answer the peer might key (~100 s at depth).
            bound = (float(self.turnaround_s) + float(self.cfg.listen_guard_s)
                     + float(self.cfg.listen_keydown_bracket_s) + float(self.cfg.answer_start_margin_s))
            act = replace(act, listen_s=min(float(act.listen_s), bound))
        if act.frames:
            self._heard_unanswered = False
        self.wire_bytes_sent += sum(len(f.to_bytes()) for f in act.frames)
        if act.frames:
            # Recorded here for the same reason: a verbatim replay of the completing frame completes the stream too.
            self._last_burst_completes = any(f.type is FrameType.DATA and f.stream_complete for f in act.frames)
        return act

    def _send_turn(self) -> TurnAction:
        """Take the turn: transmit a burst, then listen for the peer's reply."""
        burst = self._build_burst()
        self.state = TurnState.SENDING
        # `_build_burst` applies any pending re-cut first, so `self.k` now names the block the
        # DATA was cut at. Stamp it for the transmitter (addition 4); 0 for an IDLE/KEEPALIVE
        # burst, which carries no ladder-cut payload.
        built_k = self.k if any(f.type is FrameType.DATA for f in burst) else 0
        if built_k:
            # a DATA burst's last frame carries a full ack; its Doppler rides the last non-compact one
            self._note_full_ack(burst[-1], next((f for f in reversed(burst) if not f.compact), None))
        return TurnAction(frames=burst, listen_s=self._recovery_listen(), built_k=built_k)

    # ---- detected ACK (PRD 2026-09-29 step 2) --------------------------------------------- #
    #: Code layout, M = 8 (`modem.detected_ack.DEFAULT_M`): tag (pointer low bit) x rate
    #: command (hold / up / down) in 0..5; 6 = NAK and 7 = BREAK are reserved for the set and not
    #: keyed by this build (a NAK is the full frame it would announce; this protocol sends no
    #: BREAK -- `FrameType.BREAK`).
    DACK_HOLD, DACK_UP, DACK_DOWN = 0, 1, 2

    @staticmethod
    def dack_code(tag: int, cmd: int) -> int:
        return (int(tag) & 1) * 3 + int(cmd)

    @staticmethod
    def dack_split(code: int) -> tuple[int, int] | None:
        """``(tag, cmd)`` for an all-received code, ``None`` for anything else (NAK/BREAK/junk)."""
        return (code // 3, code % 3) if 0 <= code < 6 else None

    @property
    def detected_ack_agreed(self) -> bool:
        """Both ends advertise :data:`CAP_DETECTED_ACK` and we have HEARD the peer say so."""
        return (bool(self._caps & CAP_DETECTED_ACK) and self._peer_caps_known
                and bool(self._peer_capabilities & CAP_DETECTED_ACK))

    @property
    def detected_ack_listen(self) -> bool:
        """Should our receiver LISTEN for a detected ACK? Agreed, or we advertise the capability and
        have not heard the peer's byte.

        The sender keys a detected ACK only once it has heard our capability byte
        (:attr:`detected_ack_agreed`), so a peer that keys one heard our CONNECT. The byte rides
        only CONNECT and CONNECT_ACK, and when the CONNECT_ACK is lost the session can still open
        on a later frame -- leaving the responder agreed and the initiator not. On `RF-bench`
        2026-10-07 that one-sided agreement lost all 9 of the responder's detected ACKs: the
        initiator never armed its detector, and each cost a full data resend
        (`bench_b1b_rerun_2026-10-07.md`). So the listener is liberal: an unknown peer may be
        keying them. A peer without the capability never keys one; the cost is a detection pass
        in an otherwise empty window, inside the detector's own false-alarm budget.
        """
        if not self._caps & CAP_DETECTED_ACK:
            return False
        return self.detected_ack_agreed or not self._peer_caps_known

    def _note_full_ack(self, f: Frame, dop: Frame | None | bool = True) -> None:
        """A full acknowledgement is going out: reset the provisional budget and the report refs.

        ``dop`` is the frame whose Doppler the peer will read (default ``f`` itself; ``None`` when the
        burst has only compact frames, which carry none, so the peer keeps the last one)."""
        self._dack_since_full = 0
        self._dack_frames_since_full = 0
        if f.snr_q != SNR_UNKNOWN:
            self._dack_tx_ref_q = int(f.snr_q)
        dop = f if dop is True else dop
        if dop is not None and not dop.compact:
            self._dack_tx_ref_dq = int(dop.report_doppler_q)
        if self.command_of is not None:
            self._dack_tx_ref_cmd = self.command_of(f.snr_q, dop.report_doppler_q if dop is not None and not dop.compact
                                                    else self._dack_tx_ref_dq)

    def _maybe_detect_ack(self, f: Frame) -> None:
        """Mark an IDLE KEEPALIVE to be keyed as a detected ACK, when every condition holds.

        The conditions are the design's, in order: the capability is agreed; the burst just
        ingested was received whole; the provisional budget (count and frames) has room; a full
        report has flown to step from; and the report has not drifted past what a +-step command
        can carry. Anything else leaves ``f`` a full frame.
        """
        c = self.cfg
        # `last_dack_reason`: why this opportunity did or did not become a detected ACK -- an
        # instrument the station logs with every key-down (the first bench run keyed none and
        # the logs could not say why, 2026-09-29).
        why = ("not_agreed" if not self.detected_ack_agreed
               else "no_length" if self.dack_covers is not None and not self.dack_covers()
               else "not_whole" if not self._last_burst_whole
               else "no_ref" if self._dack_tx_ref_q is None
               else "snr_unknown" if f.snr_q == SNR_UNKNOWN
               else "full_due" if self._dack_since_full >= c.detected_ack_full_every - 1
               else "frame_budget" if (self._dack_frames_since_full + self._last_burst_frames
                                       > c.detected_ack_max_frames)
               else None)
        self.last_dack_reason = why
        if why is not None:
            return
        step = max(1, int(round(c.detected_ack_step_db * 2)))
        diff = int(dequantize_snr(f.snr_q) * 2) - int(dequantize_snr(self._dack_tx_ref_q) * 2)
        if abs(diff) > c.detected_ack_full_drift_db * 2:
            self.last_dack_reason = f"drift_{diff / 2:+.1f}dB"
            return
        cmd = (self.DACK_UP if diff >= step else self.DACK_DOWN if diff <= -step
               else self.DACK_HOLD)
        stepped = quantize_snr(dequantize_snr(self._dack_tx_ref_q) + {0: 0.0, 1: 1.0, 2: -1.0}[cmd] * step / 2)
        if (self.command_of is not None and self._dack_tx_ref_cmd is not None
                and self.command_of(stepped, self._dack_tx_ref_dq) != self._dack_tx_ref_cmd):
            # Frame v9: a detected ACK carries no command, so the peer keys the last full frame's. Where the stepped
            # report would command another rung or count (v8's peer re-mapped it), the new command goes as a full frame.
            self.last_dack_reason = "cmd_changed"
            return
        self.last_dack_reason = "keyed"
        self._said_empty = self._said_empty_prev      # a detected ACK carries no more-queued: the peer's belief stands
        self._dack_tx_ref_q = stepped
        f.snr_q = self._dack_tx_ref_q      # the report the peer will reconstruct, recorded as keyed
        # ... with the Doppler its command was mapped with: the peer keys the last full frame's command. Our fresh
        # measurement left here split the one map whenever it crossed a gate between full reports (stack-sim
        # 2026-11-21, R_mpm15_s1: 0.604 -> 0.428 Hz across the 0.5 Hz cut, the sender keyed rung 2 into a receiver
        # listening on rung 12, 45 frames lost); it reaches the peer on the next full frame.
        f.report_doppler_q = self._dack_tx_ref_dq
        f.detected_ack = self.dack_code(self._dack_tag(f.ack_seq), cmd)
        self._dack_since_full += 1
        self._dack_frames_since_full += self._last_burst_frames
        self._last_burst_whole = False
        self.detected_acks_sent += 1

    def accept_detected_ack(self, code: int, measured_snr_db: float = 0.0,
                            measured_doppler_hz: float | None = None) -> TurnAction:
        """The link detected ``code`` in the reply window: advance on the acknowledgement it implies.

        Equivalent to ``on_burst([DetectedAckRx(code)], ...)``; kept as the direct entry the
        session tests drive."""
        return self.on_burst([DetectedAckRx(int(code))], measured_snr_db, measured_doppler_hz)

    def _reconstruct_detected(self, code: int) -> Frame | None:
        """The acknowledgement an all-received ``code`` implies, or ``None`` (reject = silence).

        An all-received code says exactly what this end already knows a whole-burst ack must say
        -- the pointer one past the last frame we sent -- so the frame is rebuilt here, marked so
        ``_consume_ack`` suppresses rather than retires. A code whose tag disagrees with that
        pointer, or one arriving with nothing in flight, is rejected: a noise false alarm must
        also hit the right tag, the 3/8 factor of the design.
        """
        split = self.dack_split(int(code))
        # `detected_ack_listen`, not `_agreed`: a peer that keys one heard our CONNECT even when we
        # missed its CONNECT_ACK (`detected_ack_listen`); the tag check below still guards noise.
        if (split is None or not self.detected_ack_listen or self._inflight_end is None
                or self._dack_rx_ref_q is None or self._dack_rx_ref_cmd is None):
            self.detected_acks_rejected += 1
            return None
        tag, cmd = split
        # One past the last byte sent this turn: the frontier a whole-burst receipt leaves the peer at.
        pointer = int(self._inflight_end) % _POS_MOD
        if tag != self._dack_tag(pointer):
            self.detected_acks_rejected += 1
            return None
        step = max(1, int(round(self.cfg.detected_ack_step_db * 2)))
        self._dack_rx_ref_q = quantize_snr(dequantize_snr(self._dack_rx_ref_q)
                                           + {0: 0.0, 1: 1.0, 2: -1.0}[cmd] * step / 2)
        # `rate_idx`: the rung the peer last KEYED, as heard -- the link mirrors it
        # (`_peer_rate_idx` -> `_peer_tx_rung`), so our own rung here would tell it the peer moved.
        peer_rung = self._peer_rate_idx if self._peer_rate_idx is not None else self.rate_idx
        f = Frame(type=FrameType.KEEPALIVE, rate_idx=peer_rung, session_id=self.session_id,
                  ack_seq=pointer, seq=0, end_of_turn=True, burst_len=1,
                  snr_q=self._dack_rx_ref_q, cmd_rung=self._dack_rx_ref_cmd[0],
                  cmd_count=self._dack_rx_ref_cmd[1], cmd_tier=self._dack_rx_ref_cmd[2])
        f.detected_ack = int(code)
        self.detected_acks_accepted += 1
        return f

    # ------------------------------------------------------------------ #
    def _channel_is_busy(self) -> bool:
        """A8: is the channel occupied right now? Fail OPEN — a broken sensor must not mute us.

        A station that can never transmit is a worse failure than one that occasionally doubles
        with a neighbour, so anything other than a clean ``True`` is treated as clear: no callback
        wired, a callback that raises, a callback that returns something non-boolean. The gate is
        courtesy, and courtesy that can brick the station is not a feature.
        """
        cb = self.cfg.channel_busy
        if cb is None:
            return False
        try:
            return bool(cb())
        except Exception:
            return False

    def start(self) -> TurnAction:
        """Open the link. The initiator keys CONNECT; the responder just listens.

        A responder's ``start()`` transmits nothing, but it must still return the window the
        caller should listen for -- it used to return ``TurnAction()``, i.e. ``listen_s =
        0.0`` against a real recovery ceiling of 5.25 s, and the station carried a local
        workaround to paper over it (2.9(d)). One definition of the ceiling, both roles.
        """
        if self.role is not TurnRole.INITIATOR:
            return TurnAction(listen_s=self._recovery_listen())
        self.state = TurnState.CONNECTING
        self._established = True
        if self.clock is not None:
            try:
                self._call_t0 = float(self.clock())
            except Exception:                   # noqa: BLE001 -- no clock, no cap: the count applies
                self._call_t0 = None
        # A8: yield the OPENING transmission to an occupied channel. The state transition still
        # happens, so the retry path below owns emission and sends the CONNECT on the first clear
        # window -- deferring the frame rather than the session keeps one emission site.
        if self._channel_is_busy():
            self.lbt_deferrals += 1
            return TurnAction(listen_s=self._lbt_recheck_listen())
        f = self._frame(FrameType.CONNECT, end_of_turn=True,
                        payload=self._connect_payload())
        self._ctl_cache[FrameType.CONNECT] = f
        return self._count_wire(
            TurnAction(frames=[f], listen_s=self._recovery_listen()))

    def on_burst(self, heard: list[Frame | None], measured_snr_db: float = 0.0,
                 measured_doppler_hz: float | None = None) -> TurnAction:
        """Advance on everything decoded during one listen window; return the next action.

        A thin wrapper over :meth:`ingest` then :meth:`advance`, kept as the single call every
        test and the fuzz harness make. The deployed loops split the two so the peer's report
        can reach the rate/block machinery **before** the next burst is built -- see
        :meth:`ingest`.
        """
        self.ingest(heard, measured_snr_db, measured_doppler_hz)
        return self.advance()

    def ingest(self, heard: list[Frame | None], measured_snr_db: float = 0.0,
               measured_doppler_hz: float | None = None, burst_over: bool = False) -> None:
        """Absorb one listen window -- the peer's SNR/Doppler report and the decoded frames --
        WITHOUT building the response yet.

        Splitting this out from :meth:`advance` is what lets a deployed loop re-cut the send
        queue to the peer-reported rung's block **before** the first DATA burst is built. The
        peer's report of our path (``snr_q``) rides every frame and is read here; the loop then
        drives ``link.on_peer_report`` -> ``rechunk`` off it, and only then calls
        :meth:`advance`. Without the split the cold-start DATA burst is cut at the anchor block
        and flies at the anchor rung even when the handshake already reported a faster one -- a
        full anchor key-down wasted per transfer (measured: a 3.6 kB transfer at +22 dB@4k flew
        its first 11-frame burst at 803 bps / 13.8 s instead of 5554 bps / 3.4 s;
        ``docs/archive/STATUS_2026-10-06.md`` "Owner item from the re-measurement", ``arq/turn.py`` issue 1).

        ``heard`` is oldest-first with ``None`` for a reception that did not decode; an empty or
        all-``None`` window is a timeout, acted on in :meth:`advance`.

        ``burst_over`` is the receive side's verdict that this window ended at the peer burst's
        ANNOUNCED end (``burst_end_reason == "announced_end"``): the burst is over even if its
        ``end_of_turn`` frame did not decode. See ``TurnConfig.reply_at_announced_end``.
        """
        self._peer_burst_over = bool(burst_over)
        if any(isinstance(h, DetectedAckRx) for h in heard):
            heard = [self._reconstruct_detected(h.code) if isinstance(h, DetectedAckRx) else h
                     for h in heard]
        # Frames from another connection are not ours to act on. On a shared frequency this
        # is the difference between a second pair being harmless and it corrupting our
        # state -- and our teardown rule keys off the id matching (ARDOP does the same).
        #
        # Session hygiene (Task 1.13 / review turn.py:533). IDLE bypasses the id filter only
        # for CONNECT: a station with no session must still be reachable by a new caller
        # whose id we have not yet adopted, but a foreign DATA/DISCONNECT/KEEPALIVE in IDLE
        # must NOT be absorbed or answered -- doing so let pre-session traffic contaminate
        # the first real transfer. Once a session exists the id must match outright.
        #
        # An IDLE RESPONDER admits only CONNECT, whatever its id: its id is a local placeholder
        # no peer has been told, so a non-CONNECT frame carrying it is noise that happened to
        # pass CRC-16 (1/256 of false frames). Admitting it let a false DISCONNECT push an idle
        # station into LINGER and key an ACK (`false_accept_2026-09-27.md`, 59/20k measured).
        # An initiator's id is the one its CONNECT announces, so it keeps the id match.
        if self.state is TurnState.IDLE and self.role is TurnRole.RESPONDER:
            pc = self.prior_close
            if pc is not None and (self.clock is None or float(self.clock()) <= pc[2]) and any(
                    f is not None and f.type is FrameType.DISCONNECT and f.session_id == pc[0] for f in heard):
                self._dup_close = True          # the closed session's peer missed our ACK: answer it again
            frames = [f for f in heard if f is not None and f.type is FrameType.CONNECT]
        else:
            frames = [f for f in heard
                      if f is not None and (f.session_id == self.session_id
                                            or (self.state is TurnState.IDLE
                                                and f.type is FrameType.CONNECT))]
        # W-v5 item 4: a CONNECT naming another station is not ours to answer, and a CONNECT_ACK
        # naming another caller is not ours to accept (Mercury's CALL / ACCEPT).
        kept = [f for f in frames if self._names_us(f)]
        self.connects_not_for_us += len(frames) - len(kept)
        frames = kept

        # ON_BURST SNR CONTRACT (Task 1.3 / review T4; foreign-frame gate, issue 3 review
        # 2026-08-29). The station passes the measured SNR UNCHANGED, including NaN from a
        # silent window. TurnSession must IGNORE (not store, not report) any measurement that
        # is non-finite OR comes from a window where zero frames of OUR SESSION decoded; wire
        # frames then carry the last REAL measurement. Gating on the FILTERED own-session
        # frames -- not the raw `heard` -- is what stops a decoded FOREIGN-session frame from
        # updating `_last_snr` with the other pair's signal (measured: 12.0->25.0 mid-session;
        # 30.0 stored in IDLE). In IDLE only an admitted CONNECT counts, since that is the only
        # frame that filters through. No layer may fabricate a numeric SNR that was not
        # measured -- the v0.01 hardcoded-10.0 defect class, reintroduced worse as a NaN->0.0
        # map that collapsed the peer's rate. `docs/reference/adversarial_review_2026-08-29.md` T4.
        if frames and _isfinite(measured_snr_db):
            self._last_snr = measured_snr_db
            self._last_doppler = measured_doppler_hz
        # else: keep the last real measurement; an empty/undecoded/foreign window carries none.

        if frames:
            # The report rides every frame, the compact deep DATA frame included since its
            # 2026-10-19 re-scope (W-v5 item 3: a stale report from an older v4 frame keyed lean
            # control on the wrong geometry). The Doppler report rides only v4 frames, so a burst of
            # compact frames alone leaves the last one standing.
            # The report rides every full frame, as information (frame v9: the compact frame carries the command only).
            if not frames[-1].compact:
                self._peer_snr = dequantize_snr(frames[-1].snr_q)
            # The command rides every frame (a detected ACK rebuilt with its last full frame's). A full frame reporting
            # no measurement commands nothing: the peer had nothing to decide on, and v8's sender kept its rung there.
            last = frames[-1]
            if last.compact or last.snr_q != SNR_UNKNOWN:
                self._peer_cmd = (int(last.cmd_rung), int(last.cmd_count), int(last.cmd_tier))
                if last.detected_ack is None:
                    self._dack_rx_ref_cmd = self._peer_cmd
            # The rung the peer actually keyed, from any frame type -- the operand `_listen_for`
            # prices the next window with (todo 0.6). `rate_idx` is stamped on every frame the
            # link emits, robust control included, so this needs no wire change.
            self._peer_rate_idx = frames[-1].rate_idx
            self.heard_from_peer = True
            # The peer's queue as its frames state it (the turn layer's rule 3: its reply window prices a control shape
            # only for a peer that has never had data and whose last frame said its queue is empty).
            self._peer_had_data = self._peer_had_data or any(f.type is FrameType.DATA for f in frames)
            flagged = [f for f in frames if f.type not in (FrameType.CONNECT, FrameType.CONNECT_ACK)
                       and getattr(f, "detected_ack", None) is None]
            if flagged:
                # Only a frame that carries the flag to us is evidence: a CONNECT / CONNECT_ACK leaves it at its
                # default, and a detected ACK carries none (its reconstruction leaves it false).
                self._peer_queue_known = True
                self._peer_more_queued = bool(flagged[-1].more_queued)
            if any(f.type is not FrameType.CONNECT for f in frames):
                self._connect_unconfirmed = False   # the initiator moved on: our ACK arrived

        if frames:
            self._heard_unanswered = True     # Y1/Y2 research: something heard that no key-down has answered yet
        self._ingested_frames = frames

    def refit_burst(self, action: TurnAction, max_frames: int) -> TurnAction:
        """Re-cut a built-but-unkeyed DATA burst for a rung that can carry fewer frames (H6).

        The station builds an action on one turn and keys it on the next, and ``on_peer_report``
        runs in between, so the ladder can move to a rung whose ``max_burst_frames`` is smaller
        than the burst already cut. :meth:`arq.link.AdaptiveLink.transmit` refuses that burst —
        correctly, since a floor-family acquisition locates exactly one frame per key-down — and
        before this the refusal escaped into the session loop and killed the session (H6).

        **Why this re-cuts instead of trimming**, which is what the row's own wording suggested.
        Shortening a burst changes the flags on EVERY kept frame, not just the announced count:
        ``burst_len`` is ``n`` (§2.4), ``end_of_turn`` marks the last frame and is the turn
        handoff, ``more_fragments``/``more_queued`` derive from ``remaining_after``, and
        ``stream_complete`` rides only the frame carrying the final chunk. Keeping the first *m*
        frames verbatim would announce the wrong count, hand the turn off from a frame that is no
        longer last, and — where the trimmed tail held the final chunk — carry a completion marker
        for a stream that has not completed. So the only correct trim is a rebuild, and the one
        place those flags are computed correctly is :meth:`_build_burst`.

        The bookkeeping the abandoned build committed is rolled back first: ``_sent`` (this turn's
        in-flight set) and ``_max_sent_end`` (the high-water mark behind the stale-ack guard). The latter is a ``max()`` and cannot be lowered by inspection, which
        is why :meth:`_build_burst` records the pre-commit value. ``_data_cache`` is deliberately
        NOT cleared: it is keyed by absolute chunk index and its entries are reused only when
        every position flag still matches, so a re-cut at a different ``burst_len`` rebuilds the
        frames it must and replays verbatim the ones it may — which is what keeps a Chase repeat
        combinable across the re-cut.

        A no-op unless the action is a multi-frame DATA burst longer than ``max_frames``; control
        bursts are single-frame and anchor-pinned, so they never reach the cap.
        """
        frames = action.frames
        if max_frames < 1 or len(frames) <= max_frames:
            return action
        if not frames or not all(f.type is FrameType.DATA for f in frames):
            return action
        # Undo the build that will not fly. Order matters only for readability; neither is read
        # between here and the rebuild.
        self._sent = []
        self._max_sent_end = self._max_sent_end_before_build
        self._acked_rx = self._acked_rx_before_build
        burst = self._build_burst(cap=max_frames)
        built_k = self.k if any(f.type is FrameType.DATA for f in burst) else 0
        return replace(action, frames=burst, built_k=built_k)

    def rebuild_burst(self, action: TurnAction) -> TurnAction:
        """Rebuild a built-but-unkeyed DATA burst at the current cut (`prd_data_unit_2026-10-11.md` §6.3). The ladder
        can move between the turn that built a burst and the turn that keys it; with chunks named by position the
        burst is simply cut again for the rung that keys it (v5 retargeted it to a rung carrying its old k). A no-op
        unless ``built_k`` names another cut."""
        frames = action.frames
        if (not frames or not action.built_k or action.built_k == self.k
                or not all(f.type is FrameType.DATA for f in frames)):
            return action
        self._sent = []
        self._max_sent_end = self._max_sent_end_before_build
        self._acked_rx = self._acked_rx_before_build
        burst = self._build_burst()
        built_k = self.k if any(f.type is FrameType.DATA for f in burst) else 0
        return replace(action, frames=burst, built_k=built_k)

    # ---- O5-buf: an idle turn carries the host's new bytes ------------- #
    def refill_idle_candidate(self, action: TurnAction) -> bool:
        """Would :meth:`refill_idle` rebuild ``action`` if the host had bytes queued? (A plain idle
        KEEPALIVE of an open stream session with nothing in flight.)"""
        f = action.frames
        # Never while a detected ACK's chunks are provisional: that idle KEEPALIVE solicits the full
        # report that retires them. Refilled with new DATA, it drew only more detected ACKs, so at
        # -15 dB (where the full report is lost and the detected ACK is not) nothing retired, no
        # progress was stamped, and the session gave up while delivering (liveness fuzzer, 2026-10-24).
        return (self._stream_mode and self.state is TurnState.SENDING and len(f) == 1
                and f[0].type is FrameType.KEEPALIVE and not f[0].robust
                and f[0].detected_ack is None and not self._sent and not self._provisional)

    def refill_idle(self, action: TurnAction) -> TurnAction:
        """A stream session's next key-down was built as an idle KEEPALIVE before the host's new bytes
        were appended; rebuild it as a DATA burst so they fly this turn, not a round trip later.

        Bench 2026-10-23 (Pat, 20 kB): the turn loop decides what the next key-down carries before it
        takes the host's writes, so Pat's next window rode three KEEPALIVE round trips late (27.3 s per
        889-byte window against ~4 s of airtime). Only a plain idle KEEPALIVE is rebuilt: never a
        recovery or probe KEEPALIVE (robust), a detected ACK (the peer's detector is armed for it), or
        anything in teardown; and only with a sendable chunk and nothing in flight."""
        frames = action.frames
        if not self.refill_idle_candidate(action) or not any(
                i not in self._sack_held and i not in self._provisional for i, _ in self._tx_queue):
            return action
        self.wire_bytes_sent -= len(frames[0].to_bytes())     # it will not fly; `_count_wire` re-charges
        self.idle_refills += 1
        return self._count_wire(self._send_turn())

    # ---- R: a late reply is not keyed (H-overlap) ---------------------- #
    def reply_deadline_s(self, action: TurnAction, peer_burst_s: float | None = None) -> float:
        """How long after the peer's burst ended our reply may still start and END inside the peer's
        listen ceiling for it. The peer prices that ceiling as our burst plus the negotiated
        turnaround (the slower end's declared, measured reply latency, A5) plus the guard, and the
        responder's ceiling carries the 1.75 role factor (`_recovery_listen`); our burst is priced at
        our transmit rung's frame airtime. A reply inside its usual latency is never late.

        The peer's ceiling is also at least one frame of the rung it just keyed: on its S2 fallback it
        prices our reply at that robust frame (`_listen_for`, `fade_fallback_airtime_s`). Priced at our
        coherent burst alone, a robust burst's 2-9 s decode latency read as late against a 1.5 s
        deadline while the peer listened 47 s, and every reply was withdrawn until the session ended
        (`sim`, 2026-10-25: the liveness matrix 158 of 416 runs failing, the fade tests too)."""
        if self._y_on():
            # Y1/Y2 research (`prd_silent_turn_2026-12-02.md`): the end that owns silence answers a peer that never
            # re-keys on its own, so nothing can be keyed into. The answering end's late reply could meet only the
            # owner's re-key, after a window priced for that reply plus the measured reply latency (robust decodes run
            # 2-9 s); this end cannot see that price, and a withdrawn answer is never re-sent until the next heard frame,
            # so under Y nothing is withdrawn and P1/P2's overlap clause measures what that costs.
            return float("inf")
        per = float(self._tx_frame_airtime_s or self.cfg.frame_airtime_s)
        ours = len(action.frames) * per
        priced = ours
        aor = self.cfg.airtime_of_rate
        if peer_burst_s is not None and peer_burst_s > 0.0:
            # The burst actually heard, when the caller knows it: the rung's worst frame overstated a
            # 6.5 s rung-7 CONNECT's reply window and kept CONNECT_ACKs 20 s late (`sim`, 2026-10-25,
            # the overlap falsifier's late-responder arms).
            priced = max(priced, float(peer_burst_s))
        elif aor is not None and self._peer_rate_idx is not None:
            try:
                priced = max(priced, float(aor(self._peer_rate_idx)))
            except (IndexError, KeyError, ValueError):
                pass
        ceiling = (priced + self.turnaround_s + self.cfg.listen_guard_s
                   + float(self.cfg.listen_keydown_bracket_s))
        if self.role is TurnRole.INITIATOR:
            ceiling *= 1.75                       # the peer is the responder
        return ceiling - ours

    #: A late CONNECT_ACK IS deferred: the initiator re-sends CONNECT on silence (escalating to the
    #: next establishment tier, a 30 s frame at depth) and a repeated CONNECT resets cleanly, so the
    #: late answer would only land on that repeat (`sim`, 2026-10-24).
    _NEVER_DEFERRED = frozenset({FrameType.CONNECT, FrameType.DISCONNECT, FrameType.ACK})

    def reprice_connect(self, action: TurnAction) -> TurnAction:
        """A CONNECT's listen window, re-priced now that the link has keyed it.

        H-ctl prices the reply to the CONNECT this end keyed last (`AdaptiveLink.cold_start_airtime_s`),
        and the action is built before the link knows what it will key. The first CONNECT was
        therefore priced as "no CONNECT yet", the ladder's worst frame (85.6 s), and every later one
        for the attempt before it: a missed first CONNECT cost 86 s, and Pat's connect timeout expired
        first (deep re-fly 6, `RF-bench` 2026-10-25). Called right after keying; any other action is
        returned unchanged."""
        if not action.frames or not any(f.type is FrameType.CONNECT for f in action.frames):
            return action
        return replace(action, listen_s=self._recovery_listen())

    def late_reply_rule(self, action: TurnAction, lateness_s: float | None,
                        peer_burst_s: float | None = None) -> TurnAction:
        """R: given how long after the peer's burst ended this reply would key, keep it or defer it.

        Applies only to a reply in state SENDING with frames (a CONNECT_ACK included); never to the
        initiator's CONNECT or to teardown (DISCONNECT/ACK), whose own retry rules bound them. ``lateness_s`` is
        measured by the caller (the station from the resolved burst end, the simulator from the
        peer's last emission) and ``None`` keeps the action."""
        if (not self.cfg.defer_late_reply or lateness_s is None or not action.frames
                or self.state is not TurnState.SENDING
                or any(f.type in self._NEVER_DEFERRED for f in action.frames)
                or lateness_s <= self.reply_deadline_s(action, peer_burst_s)):
            return action
        return self.defer_late_reply(action)

    def defer_late_reply(self, action: TurnAction | None = None) -> TurnAction:
        """Withdraw the built reply and listen: the peer's timer has already re-keyed or is about to,
        and this end answers that repeat. The build's bookkeeping is rolled back as
        :meth:`refit_burst` rolls it back (nothing flew) -- only for a DATA burst built this turn: a
        KEEPALIVE commits no high-water mark, and rolling back to an older build's lowered it below
        chunks that had flown, so every later ack read as impossible progress and nothing retired
        (a live-lock the liveness fuzzer found, 2026-10-24)."""
        if action is not None and any(f.type is FrameType.DATA for f in action.frames):
            self._sent = []
            self._max_sent_end = self._max_sent_end_before_build
        self._acked_rx = self._acked_rx_before_build     # nothing keyed, nothing acknowledged
        self.late_replies_deferred += 1
        self.state = TurnState.LISTENING
        return TurnAction(listen_s=self._recovery_listen())

    def advance(self) -> TurnAction:
        """Build the next action from the frames the most recent :meth:`ingest` absorbed.

        Runs after the loop has driven ``on_peer_report``/``rechunk`` off the fresh peer
        report, so any pending block re-cut is applied by ``_build_burst`` here, on the FIRST
        DATA burst as well as every later one.
        """
        frames = self._ingested_frames
        # What our acknowledgements said before this turn's builds: a build that never flies as built (re-cut for
        # another rung, refilled, deferred) acknowledged nothing, and a rebuild compact on the crawl block must still
        # owe it (§6.10). Every rollback below restores it.
        self._acked_rx_before_build = self._acked_rx

        # ONE counting site for every exit (`_count_wire`), so the wire byte tally cannot
        # miss a path as the state machine grows.
        if self.state is TurnState.LINGER:
            return self._count_wire(self._on_linger(frames))
        if self._dup_close and self.state is TurnState.IDLE and self.prior_close is not None:
            self._dup_close = False
            self.dup_closes_answered += 1
            return self._count_wire(TurnAction(frames=[self.prior_close[1]], listen_s=self._recovery_listen()))
        if self.state is TurnState.DONE:
            return self._count_wire(TurnAction(done=True))
        if not frames:
            # Silence after our burst answers none of it either; the link's silence run cannot carry that across the
            # peer frames heard in between, which reset it (§6.10).
            self._note_answer(self._answer_state(), answered=False)
            return self._count_wire(self._on_timeout())

        before = (len(self._rx_buf), self.pending)
        was_in_session = self.in_session
        action = self._on_frames(frames)
        if (len(self._rx_buf), self.pending) != before:
            self.retries = 0   # real progress: data arrived, or our queue drained
            self._stamp_progress()
        elif self._talk_watchdog_expired():
            self.talk_watchdog_ends += 1
            self._gave_up = True
            return self._count_wire(self._key_disconnect())
        elif not was_in_session and self.in_session:
            # Seed the hold's baseline at establishment (Mercury seeds at CONNECTED), so a
            # session that opens and then hears nothing is bounded from its first data window.
            self._stamp_progress()
        return self._count_wire(action)

    # ---- the time-bounded hold (prototype, default off) ---------------- #
    def _stamp_progress(self) -> None:
        if self.clock is not None:
            self._t_last_progress = float(self.clock())
        self._hold_latched = False

    @property
    def hold_active(self) -> bool:
        """True while level 2 (`fade_hold_s`) governs the give-up instead of the window count:
        a hold is configured, a clock is wired, a baseline exists, the session is past
        establishment (CONNECT keeps its window-counted, A8-gated budget), and either a
        fallback is armed now or the hold took over earlier and no progress has happened since
        (`_hold_latched`). A session in which S2 never arms can therefore never enter it."""
        return (float(self.cfg.fade_hold_s) > 0.0 and self.clock is not None
                and self._t_last_progress is not None
                and self.state not in (TurnState.IDLE, TurnState.CONNECTING)
                and (self._hold_latched
                     or getattr(self, "fade_fallback_airtime_s", None) is not None))

    @property
    def hold_latched(self) -> bool:
        return self._hold_latched

    @property
    def hold_elapsed_s(self) -> float | None:
        """Seconds since the last forward progress, or ``None`` with no clock or baseline."""
        if self.clock is None or self._t_last_progress is None:
            return None
        return float(self.clock()) - self._t_last_progress

    def _talk_watchdog_expired(self) -> bool:
        """`talk_no_progress_s` passed with data outstanding and no forward progress, the peer still
        answering (the silent path has its own budgets)."""
        limit = float(self.cfg.talk_no_progress_s)
        elapsed = self.hold_elapsed_s
        return (limit > 0.0 and elapsed is not None and elapsed >= limit and bool(self._tx_queue)
                and self.in_session
                and self.state not in (TurnState.DISCONNECTING, TurnState.LINGER, TurnState.DONE))

    def _no_progress_expired(self) -> bool:
        """Has an established session gone `no_progress_s` without forward progress (A2)?

        True — the window budget alone decides, as before — whenever the seconds rule cannot or
        should not apply: it is disabled (`no_progress_s <= 0`), no clock or baseline is wired,
        or the session is not established (CONNECT keeps ARDOP's counted retries)."""
        limit = float(self.cfg.no_progress_s)
        elapsed = self.hold_elapsed_s
        if (limit <= 0.0 or elapsed is None
                or self.state in (TurnState.IDLE, TurnState.CONNECTING)):
            return True
        return elapsed >= limit

    @property
    def gave_up_by_hold(self) -> bool:
        """The give-up was the hold's (level 2), not the window budget's."""
        return self._gave_up_by_hold

    # ---- timeout / recovery ------------------------------------------ #
    def _on_timeout(self) -> TurnAction:
        """Nothing decoded. Seize the turn and try again — bounded, so this cannot storm.

        This is the no-deadlock guarantee for an *established* session: whatever mid-session
        state we are in, a silent window leads back to transmitting, and the retry budget
        means it eventually stops. IDLE is the one exception, below.
        """
        if self.state is TurnState.IDLE:
            # A responder that has never heard a CONNECT has no session to recover — silence
            # here means nobody is calling *yet*, not that a peer was lost. Transmitting
            # would put unsolicited keepalives on a shared frequency and burn the retry
            # budget until the station exits (observed live 2026-08-28: a fresh responder
            # keyed 5 KEEPALIVEs and quit). v0.01's responder loop — listen, answer only
            # what it heard — was structurally immune; this restores that behaviour.
            self.retries = 0
            return TurnAction(frames=[], listen_s=self._recovery_listen())

        self.retries += 1
        if (self.state not in (TurnState.CONNECTING, TurnState.DISCONNECTING) and not self._owns_silence()
                and not getattr(self, "window_missed_frame", False) and not self._heard_unanswered):
            # Research (`prd_silent_turn_2026-12-02.md`, Y1/Y2): this end only answers. True silence keeps listening (a
            # window that located a frame and could not decode it, D4 (a), and own-session frames heard since our last
            # key-down -- a burst whose end did not decode -- are answers owed and fall through, rule Y's 2026-10-25 fix). ARDOP's IRS
            # waits while the ISS repeats; its give-up must outlive the keying end's, whose hold (`fade_hold_s`) runs
            # from the same last progress, so it leaves one recovery window after that hold would have ended.
            # The keying end's hold is this end's configured one (both ends run one configuration); with the hold off
            # (0) the keying end gives up by its window count instead, so the shipped hold stands in for it. A floor at
            # the shipped hold for every configuration kept a 300 s station listening 1124 s after a vanished peer
            # (`test_time_bounded_hold`, 2026-12-03).
            el = self.hold_elapsed_s
            hold = float(self.cfg.fade_hold_s) if float(self.cfg.fade_hold_s) > 0.0 else DEFAULT_FADE_HOLD_S
            listen = self._recovery_listen()
            if self._delivered_and_idle():
                # BACKLOG 2ag B2 (owner 2026-12-13, `prd_family_gap_teardown_2026-12-12.md` §3): the whole message is
                # here and nothing is ours to send, so the keying end has only its teardown left, governed by its
                # DISCONNECT count, not by its hold. ARDOP's IRS ends 120 s after its last progress and Mercury 180 s;
                # this end outlives the peer's governor (`disconnect_retries` + 1 windows) by `no_progress_s`. The
                # price is ARDOP's: a final ACK lost into a path dark for minutes leaves the sender retransmitting into
                # a responder that has gone (FG4 counts it). L2: 20 delivered responders listened a median 3044 s.
                limit = float(self.cfg.no_progress_s) + self._peer_teardown_span_s()
            else:
                limit = max(hold, float(self.cfg.no_progress_s)) + listen
            if (el is not None and el >= limit) or (el is None and self.retries > 2 * self.cfg.max_burst_retries):
                self._gave_up = True
                self._gave_up_by_hold = True
                self.state = TurnState.DONE
                return TurnAction(done=True)
            self.silent_yields += 1
            if el is not None:
                # 2ag B1: the bound stated is the bound kept. The check runs only when a window ends, and the recovery
                # window grows to 1.75x the peer's burst as the S2 mirror walks it deeper (1184 s in L2's WGN 0 s1), so
                # a 2084 s limit was checked at 1836 s and next at 3036 s. Cut the window at the budget left.
                listen = min(listen, max(limit - el, GIVE_UP_LISTEN_FLOOR_S))
            return TurnAction(listen_s=listen)
        if self.cfg.adaptive_reply:
            # A silent window: the reply may have come too late to hear. RFC 6298 §5.5 backoff.
            self._reply_backoff_s = min(max(0.5, 2.0 * self._reply_backoff_s),
                                        float(self.cfg.adaptive_reply_max_s))
        if self.hold_active:
            # Level 2 of the two-level budget (`TurnConfig.fade_hold_s`): while a fallback is
            # armed, seconds without progress decide the give-up and the window count does not.
            # `retries` keeps counting -- it still drives level 1 (the S2 walk reads its own
            # counter, but `_silence_summary` and the credit read this one) -- and the window
            # budget resumes the moment the fallback disarms, so nothing is unbounded either way.
            self.hold_windows += 1
            self._hold_latched = True
            if self.hold_elapsed_s >= float(self.cfg.fade_hold_s):
                self._gave_up = True
                self._gave_up_by_hold = True
                self.state = TurnState.DONE
                return TurnAction(done=True)
            # A8 (owner gate 2026-09-27, item 3): a hold key-down passes through the same
            # listen-before-talk gate as CALL and its retries. The hold is the one mid-session
            # regime in which this station keys into silence for minutes -- the peer is not
            # answering, so the channel may well have been taken by someone else -- which is the
            # situation ARDOP's gate exists for. DEFERRED, not dropped: nothing is consumed
            # (`_sent` keeps the unacked chunks, the queue is untouched), the hold's clock keeps
            # running, and the next silent window asks again -- so a busy channel cannot
            # extend the session past T either. Fails open like every other A8 site.
            if self._channel_is_busy():
                self.lbt_deferrals += 1
                self.hold_lbt_deferrals += 1
                return TurnAction(listen_s=self._recovery_listen())
        elif self.state is TurnState.CONNECTING and self._call_t0 is not None:
            # 4b: the call's own budget, seconds of calling (Mercury's 300 s); the window count is not consulted.
            if float(self.clock()) - self._call_t0 >= float(self.cfg.call_cap_s):
                self._gave_up = True
                self.state = TurnState.DONE
                return TurnAction(done=True)
        elif (self.retries > self.cfg.max_burst_retries
                and self.state is not TurnState.DISCONNECTING
                and self._no_progress_expired()):
            # Teardown has its own governor (`disconnect_retries`, ARDOP's rule, below), so the
            # window budget must not fire in DISCONNECTING: `retries` can carry into teardown from
            # silence that no progress reset, and exhausting it there reported a clean close with
            # the queue fully acked as a give-up (and cut the DISCONNECT attempts short).
            # `docs/bench_results/teardown_after_fade_2026-09-27.md`.
            # Retry exhaustion before delivery — a CONNECT that never opened or a mid-stream
            # stall. This is a give-up, not a clean close (WS6.4 honest exit).
            self._gave_up = True
            self.state = TurnState.DONE
            return TurnAction(done=True)

        if self.state is TurnState.CONNECTING:
            # A8: the retry is session-opening traffic too, and it is the one ARDOP names first.
            if self._channel_is_busy():
                self.lbt_deferrals += 1
                return TurnAction(listen_s=self._lbt_recheck_listen())
            # Replay the cached CONNECT verbatim (M8): identical codeword -> the peer's
            # Chase combiner can stack retries, which is exactly the deep-SNR case where
            # a session must still open. Timing payload is a session constant anyway.
            f = self._ctl_cache.get(FrameType.CONNECT) or self._frame(
                FrameType.CONNECT, end_of_turn=True, payload=self._connect_payload())
            self._ctl_cache[FrameType.CONNECT] = f
            return TurnAction(frames=[f], listen_s=self._recovery_listen())

        if self.state is TurnState.DISCONNECTING:
            self._disconnects += 1
            if self._disconnects > self.cfg.disconnect_retries:
                # ARDOP: the station sending DISCONNECT gives up on a session timeout and
                # tears down anyway. A lost final acknowledgement costs silence, not a storm.
                self.state = TurnState.DONE
                return TurnAction(done=True)
            f = self._ctl_cache.get(FrameType.DISCONNECT) or self._frame(
                FrameType.DISCONNECT, end_of_turn=True)
            self._ctl_cache[FrameType.DISCONNECT] = f
            return TurnAction(frames=[f], listen_s=self._recovery_listen())

        if self._integrity_abort_pending:
            return self._abort_integrity()

        # Mid-session silence. What we send depends on whether we have anything to say,
        # and getting this wrong live-locks the link: an early version answered every
        # timeout with BREAK, so a station with an empty queue kept demanding a channel it
        # did not want while the peer — which yields to BREAK by going quiet — sat silent.
        # Two stations, both waiting for the other, neither deadlocked. ARDOP separates the
        # two meanings and so do we.
        if (self._y_on() and self.retries >= 2 and self.retries % 2 == 0
                and getattr(self.cfg, "silence_poll", True)):
            # Y research (`prd_silent_turn_2026-12-02.md`): the answering end never keys on its own, so in a fade its
            # report and acknowledgement come only in answer. Every second silent recovery polls instead of resending
            # (VARA's REQ when an ACK failed): a robust KEEPALIVE the peer answers with its acknowledgement and command,
            # which is what a re-cut into the deeper block family needs (the data-quiet probe `_apply_pending_rechunk`
            # waits for). The unacknowledged chunks stay in `_sent` for the next resend.
            f = self._frame(FrameType.KEEPALIVE, end_of_turn=True, more_queued=bool(self._tx_queue))
            f.robust = True
            self._note_full_ack(f)
            self.silence_polls += 1
            self.state = TurnState.SENDING
            return TurnAction(frames=[f], listen_s=self._recovery_listen())
        if self._sent:
            # Our last burst went unacknowledged: resend from the queue, which still holds
            # exactly the chunks nobody has acked, and keep the turn. A lost-ack turn may have
            # been delivered; the resend's byte offsets let the receiver discard what it holds.
            self.retransmits += len(self._sent)
            self._sent = []
            return self._send_turn()
        if self._tx_queue:
            # We have data and heard nothing, so the peer is not holding the channel.
            # Claim it by sending — ARDOP's listener becomes the sender the same way.
            return self._send_turn()
        # Nothing to send. Say so explicitly (ARDOP's IDLE) and hand the channel over,
        # which prompts a peer that *does* have data to use it. This is the recovery
        # path -- silence preceded it -- so the frame rides the anchor (M7: robust).
        f = self._frame(FrameType.KEEPALIVE, end_of_turn=True)
        f.robust = True
        self._note_full_ack(f)
        self.state = TurnState.SENDING
        return TurnAction(frames=[f], listen_s=self._recovery_listen())

    def _y_on(self) -> bool:
        """Whether the Y rules govern this end now (`prd_silent_turn_2026-12-02.md`): always under ``initiator`` and
        ``sender``; under ``initiator_robust`` (Yr) only on the robust path -- the responder reads the rung it commands
        for the caller (``peer_path_robust``, wired per window by `arq.link.absorb_window`), the initiator its own keyed
        rung (robust frames are over 8 s, coherent under 3 s). A disagreement leaves one end on base rules, so both
        seize as on `main`; two silent ends cannot arise."""
        mode = getattr(self.cfg, "silence_owner", "both")
        if mode in ("initiator", "sender"):
            return True
        if mode == "initiator_robust":
            if self.role is TurnRole.RESPONDER:
                return bool(getattr(self, "peer_path_robust", False))
            # The initiator's Y rules (the answer-start window, no rule-R withdrawal, the poll) cost nothing on a
            # coherent path and decide its walk's pace in a fade: gated on its own keyed rung, the first robust windows
            # kept base's ~100 s price and a 1200 s -18 dB fade ran out the hold before the walk reached rung 5
            # (stream fuzzer, seed 1). Only the responder's silence is path-dependent.
            # v10: but not on a healthy coherent path, where they changed decisions without need (P4 on v9: mpg5 s1
            # 0.938x, the cap re-keying 8.7 s sooner after a lost answer): the initiator's rules apply once it keys a
            # robust rung or its fade-fallback listen is armed by silence (the walk's pace in a fade is kept).
            return bool(float(self._tx_frame_airtime_s or 0.0) >= 5.0
                        or getattr(self, "fade_fallback_airtime_s", None) is not None)
        return False

    def _delivered_and_idle(self) -> bool:
        """2ag B2: this end holds the peer's whole message (:attr:`delivery_complete`) and has nothing queued or
        unacknowledged of its own, so only the peer's teardown can still arrive."""
        return bool(self.delivery_complete) and not self._tx_queue and not self._sent

    def _peer_teardown_span_s(self) -> float:
        """2ag B2: how long the keying end's DISCONNECT governor can run, read from this end: `disconnect_retries` + 1
        windows, each the peer's DISCONNECT key-down and its wait for our one-frame answer (:meth:`_listen_for` prices
        the peer's frame with turnaround and guard; our frame, a turnaround and a guard close its window)."""
        own = float(self._tx_frame_airtime_s or self.cfg.frame_airtime_s)
        window = self._listen_for(1) + own + float(self.turnaround_s) + float(self.cfg.listen_guard_s)
        return (int(self.cfg.disconnect_retries) + 1) * window

    def _owns_silence(self) -> bool:
        """Whether this end may key after a silent window (`TurnConfig.silence_owner`); always true outside Y."""
        if not self._y_on():
            return True
        mode = getattr(self.cfg, "silence_owner", "both")
        if mode in ("initiator", "initiator_robust"):
            return self.role is not TurnRole.RESPONDER
        if mode == "sender":
            if self._sent or self._tx_queue:
                return True
            # Neither end holds data we know of: the initiator polls (the peer's `more_queued` says it has some).
            return self.role is not TurnRole.RESPONDER
        return True

    def _on_linger(self, frames: list[Frame]) -> TurnAction:
        """After teardown, keep answering duplicate DISCONNECTs on the old session id.

        ARDOP's rule verbatim: this is what accommodates the case where the acknowledgement
        that ended the session was missed by the peer. Bounded by ``linger_turns`` so the
        station eventually goes quiet either way.
        """
        self._linger_left -= 1
        dup = any(f.type is FrameType.DISCONNECT for f in frames)
        if dup and self._linger_left > 0:
            f = self._ctl_cache.get(FrameType.ACK) or self._frame(
                FrameType.ACK, end_of_turn=True)
            return TurnAction(frames=[f], listen_s=self._listen_for(1))
        if self._linger_left <= 0:
            self.state = TurnState.DONE
            return TurnAction(done=True)
        return TurnAction(listen_s=self._listen_for(1))

    # ---- normal reception --------------------------------------------- #
    def _on_frames(self, frames: list[Frame]) -> TurnAction:
        types = {f.type for f in frames}

        # Teardown takes precedence over anything else in the burst.
        if FrameType.DISCONNECT in types:
            d = next(f for f in frames if f.type is FrameType.DISCONNECT)
            reason = d.seq
            if reason == DISCONNECT_REASON_INTEGRITY and self._tx_queue:
                # The peer could not verify our message and gave it up (B2F's checksum-error
                # abort). It was NOT delivered, whatever the acks said: report a give-up so the
                # caller keeps the message for the next session. Gated on an undelivered queue
                # so a stray reason byte cannot turn a finished transfer into a failure.
                self._peer_integrity_abort = True
                self._gave_up = True
            self.state = TurnState.LINGER
            self._linger_left = self.cfg.linger_turns
            f = self._frame(FrameType.ACK, end_of_turn=True)
            self._ctl_cache[FrameType.ACK] = f
            if self.cfg.close_at_once:
                # key the ACK, a short window, then done: the station's loop keys an action's frames before it
                # checks `done`, so the session ends on the next advance
                self._linger_left = 1
                self.closed_ack = (self.session_id, f)
                return TurnAction(frames=[f], listen_s=0.5)
            return TurnAction(frames=[f], listen_s=self._listen_for(1))

        # Our DISCONNECT was acknowledged. It must actually BE an acknowledgement (2.9(a)):
        # the branch used to fire on ANY frame of our session, so a KEEPALIVE the peer keyed
        # before it saw the DISCONNECT -- or a straggling DATA frame -- closed the session as
        # if the teardown had been agreed. A non-ACK falls through to the normal path below,
        # which is correct: the peer is still talking, and our own DISCONNECT retry budget
        # (`_on_timeout`) still bounds the teardown.
        if self.state is TurnState.DISCONNECTING and FrameType.ACK in types:
            self.state = TurnState.DONE
            return TurnAction(done=True)
        if self.state is TurnState.DISCONNECTING and self._integrity_failed:
            # The peer is still sending (it never heard our integrity DISCONNECT): do not absorb
            # its data -- the message is already given up -- and repeat the teardown, bounded by
            # the same `disconnect_retries` the silent path uses.
            self._disconnects += 1
            if self._disconnects > self.cfg.disconnect_retries:
                self.state = TurnState.DONE
                return TurnAction(done=True)
            f = self._ctl_cache[FrameType.DISCONNECT]
            return TurnAction(frames=[f], listen_s=self._recovery_listen())

        if FrameType.CONNECT in types:
            # Responder adopts the initiator's session id and its timing estimate.
            c = next(f for f in frames if f.type is FrameType.CONNECT)
            self._established = True   # a session is open at this end (see `session_closed`)
            self._connect_unconfirmed = True   # until the peer shows our CONNECT_ACK arrived
            # NOTE (P2 B2 item 2, ESCALATED — not applied). The build spec asks that a CONNECT
            # arriving with a non-empty receiver be answered WITHOUT wiping receive state, on
            # the premise that "a peer restart draws a new session id". That premise does not
            # hold here: `on_burst`'s session filter admits a foreign-id CONNECT only in IDLE,
            # so a differing id never reaches this branch mid-session, and the two existing
            # regression guards (`test_connect_clears_all_receive_state`,
            # `test_reconnect_mid_transfer_delivers_only_the_second_transfer`) pin the
            # SAME-id reconnect as a full reset — the anti-concatenation rule of Task 1.13.
            # Applying the spec's edit turns both red. Left unchanged pending the owner; the
            # finding is kept visible as a strict xfail in `test_turn.py`.
            self.session_id = c.session_id
            # Adopt the peer's callsign, capabilities and declared Doppler operand (frame v4
            # §4). The negotiated-min operand is computed here; our CONNECT_ACK below echoes
            # our own fields so the initiator learns them symmetrically.
            self._consume_connect(c.payload)
            # Session hygiene (Task 1.13 / review turn.py:662). A CONNECT starts a fresh
            # transfer, so ALL transfer-scoped receive state must be wiped -- otherwise a
            # pre-session stray frame, or a mid-session reconnect (same id = the peer
            # restarted), concatenates two transfers into one corrupt delivery. Reset the
            # reassembly buffer, the out-of-order hold, the compression flag and the
            # last-seen rung as well as the expected sequence.
            self._rx_expected = 0
            self._rx_buf = []
            self._rx_ooo = {}
            self._rx_compressed = False
            self._rx_rate_idx = None
            self._rx_stream_complete = False   # a fresh transfer has seen no completion marker
            self._rx_complete_seq = None
            self._rx_integrity_failures = 0
            self._integrity_failed = False
            self._integrity_abort_pending = False
            self._rx_records, self._rx_parse_off, self._rx_taken = [], 0, 0
            self.state = TurnState.SENDING
            ack = self._frame(FrameType.CONNECT_ACK, end_of_turn=True,
                              payload=self._connect_payload())
            return TurnAction(frames=[ack], listen_s=self._recovery_listen())

        if FrameType.CONNECT_ACK in types and self.state is TurnState.CONNECTING:
            ca = next(f for f in frames if f.type is FrameType.CONNECT_ACK)
            # The CONNECT_ACK echoes the responder's callsign / capabilities / declared operand
            # (frame v4 §3.1); read them so the initiator has the peer identity and the
            # negotiated-min operand after this single round trip.
            self._consume_connect(ca.payload)
            self._consume_ack(ca)
            return self._send_turn()

        # Cumulative acknowledgement rides every v4 frame, so any of them updates our queue. A
        # compact deep DATA frame carries no ack_seq (absent, not 0), so it is never consumed.
        acker = next((f for f in reversed(frames) if not f.compact), None)
        answer_before = self._answer_state()
        if acker is not None:
            self._consume_ack(acker)
        self._note_answer(answer_before, answered=False)

        # Absorb any DATA in the burst, holding what arrives past a hole.
        got_data = False
        rx_before = self._rx_state()
        self._dups_this_burst = False
        for f in frames:
            if f.type is not FrameType.DATA:
                continue
            got_data = True
            # The sender's stream-compression flag rides every DATA frame, so a receiver
            # that joins mid-stream (or loses the first frame to a hole) still learns it.
            self._rx_compressed = bool(f.compressed)
            # The rung each DATA frame arrived on sets the SACK stride (`_rx_stride`). A rate change no longer
            # touches what is held past a hole: a held frame's position does not depend on the cut it came from
            # (v7; v5 dropped the hold on every block-size change).
            #
            # `rate_idx` is a 5-bit wire field (0..31), so a CRC-VALID frame from a longer-ladder peer names a rung
            # `k_of_rate` cannot price (todo 2.4 / R17); such a rung is not stored, so the stride keeps the last
            # rung this end can price.
            kof = self.cfg.k_of_rate
            known_rung = True
            if kof is not None:
                try:
                    kof(f.rate_idx)
                except (IndexError, KeyError, ValueError):
                    known_rung = False
            if known_rung:
                self._rx_rate_idx = f.rate_idx
            if self._integrity_failed:
                continue    # the message is given up; nothing more enters the buffer
            self._absorb_data(f)

        if got_data:
            if self._rx_state() != rx_before:
                self.acks_unheard = 0
            elif self._dups_this_burst:
                self.acks_unheard += 1

        # Detected ACK, receive side: was this burst received WHOLE? Only then may the answer be
        # a detected "all received" -- an empty bitmap is not enough, since a burst whose tail
        # was lost has no hole but a short pointer (PRD refinement (ii)). A completing burst is
        # answered in full so the sender can retire and close without an extra exchange.
        eot = [f for f in frames if f.type is FrameType.DATA and f.end_of_turn]
        eot_end = None
        if eot:
            eot_end = self._unwrap(eot[-1].seq, self._rx_expected) + len(eot[-1].payload)
        self._last_burst_whole = bool(
            got_data and eot and self._sack_bits() == 0 and not self._rx_stream_complete
            and self._rx_expected == eot_end)
        self._last_burst_frames = sum(1 for f in frames if f.type is FrameType.DATA)

        peer_done = any(f.end_of_turn for f in frames)
        if (not peer_done and self.cfg.reply_at_announced_end and self._peer_burst_over
                and any(f.type is FrameType.DATA for f in frames)):
            # The handoff frame was lost but the burst's announced end has passed (owner gate
            # 2026-10-06): the turn is ours. The reply is the normal acknowledgement -- the
            # pointer and SACK say what is missing, and `_last_burst_whole` is False above
            # because no `end_of_turn` decoded, so no detected "all received" is sent.
            peer_done = True
            self.announced_end_replies += 1
        # Peer burst size for the next listen ceiling. Prefer the ANNOUNCED count (frame v4,
        # §2.4/§4): any decoded frame of the burst carries burst_len = the burst's true frame
        # count, so even a lossy prefix sizes the window correctly and the first-burst guess is
        # no longer retrospective. Fall back to the last-heard DATA count for an unannounced
        # (burst_len=0, legacy/degraded) frame — the announced count is the middle burst-end
        # signal, not the only one. Read off any frame that announces (the count is uniform
        # across a burst; a control burst announces its own tiny count, usually 1).
        # ONLY from a burst that carried DATA (2.6). A control-only burst -- a lean ACK, a
        # KEEPALIVE -- announces its own count of 1 and says nothing about the peer's next
        # DATA burst, but it used to overwrite the estimate anyway: one 1-frame ACK between
        # two 16-frame DATA bursts collapsed the ceiling 44.62 s -> 5.25 s, 8.5x, and the
        # next degraded window then closed long before the peer had finished keying. A
        # control-only burst now leaves the previous estimate standing (the safe direction:
        # it holds a large estimate one turn longer).
        if any(f.type is FrameType.DATA for f in frames):
            announced = max((f.burst_len for f in frames if f.burst_len > 0), default=0)
            if announced > 0:
                self._peer_burst_frames = announced
            else:
                self._peer_burst_frames = max(
                    1, len([f for f in frames if f.type is FrameType.DATA]))

        # A BREAK is the peer asking for the channel; give it up. WE NEVER SEND ONE
        # (`arq/frame.py` `FrameType.BREAK` carries the why: `prd_turn_protocol.md` §5a's
        # live-lock), so this branch is reachable only from a peer that does. It is kept
        # deliberately: leniency toward a future or foreign peer costs two lines, and deleting
        # it would turn a frame we can honour into one we ignore.
        if FrameType.BREAK in types:
            self.state = TurnState.LISTENING
            return TurnAction(listen_s=self._recovery_listen())

        if not peer_done:
            # The peer is still mid-burst (its handoff frame did not decode). Go silent on a
            # fresh recovery ceiling rather than transmitting over it -- the R1 degraded path
            # (prd_streaming_receive.md §3.7): we CANNOT reply here (no handoff seen), so
            # recovery comes from the SENDER's own ceiling firing (it times out, `_sent`
            # non-empty, and resends the whole burst), after which its `end_of_turn` decodes
            # and we reply then. Under streaming this ceiling is a timeout backstop, not dead
            # air; the receiver simply keys nothing until the sender re-drives.
            self.state = TurnState.LISTENING
            return TurnAction(listen_s=self._recovery_listen())

        # We have the turn now. A message given up on its end-to-end check is torn down first,
        # whatever else is queued (B2F aborts the session on a checksum error).
        if self._integrity_abort_pending:
            return self._abort_integrity()
        # Send data if we have it; otherwise close (initiator) or idle back (responder).
        if self._tx_queue:
            return self._send_turn()
        if self._stream_mode:
            if got_data:
                self._note_stream_data()
            if self._all_sent() and (self._close_requested or self._stream_idle_expired()):
                return self._key_disconnect()
            return self._send_turn()   # an open stream session idles on KEEPALIVE
        if self.role is TurnRole.INITIATOR and got_data is False and self._all_sent():
            self.state = TurnState.DISCONNECTING
            self._disconnects = 1
            f = self._frame(FrameType.DISCONNECT, end_of_turn=True)
            self._ctl_cache[FrameType.DISCONNECT] = f
            return TurnAction(frames=[f], listen_s=self._recovery_listen())
        return self._send_turn()   # emits IDLE when the queue is empty

    def _absorb_data(self, f: Frame) -> None:
        """Place one DATA frame by its byte offset (v7, `prd_data_unit_2026-10-11.md` §6.3).

        A frame reaching the frontier delivers whatever of it is new (a frame of a wider, older cut can overlap what
        is already delivered); one past a gap is held. ``_rx_complete_seq`` holds the stream's END byte,
        read off any frame carrying the completion marker: frames of two cuts can both end at the last byte, and
        only the end is the same for both. The piece that reaches it commits only if the message verifies (owner
        gate 2026-09-28)."""
        start = self._unwrap(f.seq, self._rx_expected)
        end = start + len(f.payload)
        if f.stream_complete:
            self._rx_complete_seq = end
        if end <= self._rx_expected:
            self._peer_resent = True    # a duplicate: the cumulative ack says so, if the peer heard it
            self._dups_this_burst = True
            return
        if start > self._rx_expected:
            if start - self._rx_expected < _BYTE_WINDOW:
                prev = self._rx_ooo.get(start)
                if prev is None or len(f.payload) > len(prev):
                    self._rx_ooo[start] = f.payload
            return
        if not self._commit_bytes(f.payload[self._rx_expected - start:], end):
            return
        self._drain_ooo()

    def _commit_bytes(self, piece: bytes, end: int) -> bool:
        """Deliver ``piece``, which runs from the frontier to ``end``; refuse a completing piece that fails the
        end-to-end check, leaving the frontier where it is so the peer resends it."""
        final = self._rx_complete_seq is not None and end >= self._rx_complete_seq
        if final and not self._completion_verifies(piece):
            return False
        self._rx_buf.append(piece)
        self._rx_expected = end
        if final:
            self._rx_stream_complete = True
            self._rx_complete_seq = None
        return True

    def _drain_ooo(self) -> None:
        """Deliver held ranges the frontier has reached, trimming what they repeat; drop the ones it has passed."""
        while True:
            reach = [st for st in self._rx_ooo if st <= self._rx_expected]
            if not reach:
                break
            st = min(reach)
            pl = self._rx_ooo.pop(st)
            end = st + len(pl)
            if end > self._rx_expected and not self._commit_bytes(pl[self._rx_expected - st:], end):
                break
        if self._stream_mode:
            self._parse_records()

    # ---- O5-2 stream sessions ------------------------------------------- #
    def append(self, data: bytes) -> None:
        """Queue a host write on an open stream session (one or more records, :func:`_stream_record`).

        The chunk cut stays uniform within the epoch (what :meth:`_chunk_start` relies on). The last
        chunk is re-cut with the new bytes, on air or not: frames name their bytes by offset, so a
        short frame of the old cut that lands is placed where it belongs, and the receiver trims what
        a longer resend repeats. (v5 padded the stream to the boundary instead, which only worked
        because a chunk index never put the padding on the wire; under offsets it left a gap no frame
        could fill. The parser still skips zero bytes between records.)"""
        if not self._stream_mode:
            raise RuntimeError("append() needs a stream session (TurnSession(stream=True))")
        if not data:
            return
        chunk = self._chunk_size
        epoch_len = len(self._stream) - self._epoch_start_byte
        n_full, rem = divmod(epoch_len, chunk)
        start_idx = self._epoch_start_idx + n_full
        if rem and start_idx not in {i for i, _ in self._tx_queue}:
            # The short last chunk is acknowledged, so the queue is empty (chunks retire only on the cumulative
            # frontier): start a new epoch at the stream's end rather than resend delivered bytes.
            self._epoch_start_idx = start_idx = self._final_chunk_idx + 1
            self._epoch_start_byte = len(self._stream)
        elif rem:
            # The short last chunk grows. A copy cached for verbatim replay, a SACK hold or a detected ACK's
            # suppression all describe its shorter self, so it must be eligible to fly again in full.
            self._data_cache.pop(start_idx, None)
            self._sack_held.discard(start_idx)
            self._provisional.discard(start_idx)
        self._stream += _stream_record(bytes(data))
        off = self._epoch_start_byte + (start_idx - self._epoch_start_idx) * chunk
        tail = self._stream[off:]
        self._tx_queue = [(i, p) for i, p in self._tx_queue if i < start_idx] + [
            (start_idx + j, tail[j * chunk:(j + 1) * chunk])
            for j in range((len(tail) + chunk - 1) // chunk)]
        self._final_chunk_idx = start_idx + (len(tail) + chunk - 1) // chunk - 1
        self._note_stream_data()

    @property
    def stream_appended(self) -> int:
        """Bytes appended to the send stream so far, framing and padding included (stream sessions)."""
        return len(self._stream)

    @property
    def stream_acked(self) -> int:
        """Stream offset below which every byte is acknowledged: the lowest queued chunk's start, or
        the whole stream once the queue is empty."""
        if not self._tx_queue:
            return len(self._stream)
        lowest = min(i for i, _ in self._tx_queue)
        return self._epoch_start_byte + (lowest - self._epoch_start_idx) * self._chunk_size

    def take_received(self) -> bytes:
        """The verified host bytes that arrived since the last call (stream sessions)."""
        out = b"".join(self._rx_records[self._rx_taken:])
        self._rx_taken = len(self._rx_records)
        return out

    def request_close(self) -> None:
        """A host asked to disconnect: the session sends DISCONNECT on its next turn with nothing
        left in flight (either end may close a stream session; the DISCONNECT/ACK exchange is
        role-neutral)."""
        self._close_requested = True

    def _parse_records(self) -> None:
        """Hand up every complete record now contiguous in the receive buffer; a record that fails
        its CRC-32, or bytes that are not a record, give the stream up (B2F's checksum-error rule)."""
        import zlib
        raw = b"".join(self._rx_buf)
        i = self._rx_parse_off
        while i < len(raw):
            if raw[i] == 0:
                i += 1
                continue
            if raw[i] != STREAM_RECORD_MAGIC:
                self._stream_integrity_fail()
                return
            if i + 3 > len(raw):
                break
            n = int.from_bytes(raw[i + 1:i + 3], "big")
            end = i + 3 + n + 4
            if end > len(raw):
                break
            body = raw[i + 3:i + 3 + n]
            if zlib.crc32(body).to_bytes(4, "big") != raw[end - 4:end]:
                self._stream_integrity_fail()
                return
            self._rx_records.append(body)
            i = end
            self._note_stream_data()
        self._rx_parse_off = i

    def _stream_integrity_fail(self) -> None:
        self._integrity_failed = True
        self._integrity_abort_pending = True

    def _note_stream_data(self) -> None:
        if self.clock is not None:
            self._t_last_data = float(self.clock())

    def _stream_idle_expired(self) -> bool:
        if self._idle_close_s <= 0.0 or self.clock is None:
            return False
        now = float(self.clock())
        if self._t_last_data is None:
            self._t_last_data = now
            return False
        return now - self._t_last_data >= self._idle_close_s

    def _key_disconnect(self) -> TurnAction:
        self.state = TurnState.DISCONNECTING
        self._disconnects = 1
        f = self._frame(FrameType.DISCONNECT, end_of_turn=True)
        self._ctl_cache[FrameType.DISCONNECT] = f
        return TurnAction(frames=[f], listen_s=self._recovery_listen())

    def _all_sent(self) -> bool:
        return not self._tx_queue

    def _deferred(self, idx: int, payload: bytes) -> bool:
        """A chunk the turn layer's deferral holds back: it already flew, and it lies beyond the last full ack's SACK
        reach while that ack named data held past the hole (:meth:`_consume_full_ack`). Counted with the held
        chunks by the desync guard, so a queue with nothing sendable for `DESYNC_ACKS` acks still ends (review N3)."""
        reach = self._sack_reach_end
        if reach is None:
            return False
        start = self._chunk_start(idx)
        return start >= reach and start + len(payload) <= self._max_sent_end

    def _consume_full_ack(self, frame: Frame, sack: int) -> None:
        """The full acknowledgement's half of :meth:`_consume_ack` (`prd_data_unit_2026-10-11.md` §6.3): Ack Seq is the
        peer's byte frontier. Chunks wholly below it retire; a frontier inside a chunk re-cuts the queue from that
        byte, since the peer holds the chunk's head (it was cut wider before a rate change). A held range is
        suppressed, never retired. No safe point: every re-cut already is one."""
        sent = list(self._sent)       # a re-cut below clears `_sent`; the OLLA feeds count what flew
        lo_idx = min(i for i, _ in self._tx_queue)
        lo = self._chunk_start(lo_idx)
        # Forward progress is bounded by what was ever put on air; a stale or wrapped ack showing more retires
        # nothing (issue 2's guard, in bytes). A frontier behind ours is an older receiver state: also nothing.
        peer = self._unwrap(frame.ack_seq, lo)
        behind = peer < lo
        cum = lo if behind or peer > max(self._max_sent_end, lo) else peer
        done = {i for i, pl in self._tx_queue if self._chunk_start(i) + len(pl) <= cum}
        if done:
            self._tx_queue = [(i, pl) for i, pl in self._tx_queue if i not in done]
            for i in done:
                self._data_cache.pop(i, None)
        recut = False
        if self._tx_queue:
            head_idx = min(i for i, _ in self._tx_queue)
            if self._chunk_start(head_idx) < cum:
                self._recut_queue(head_idx, cum, self._chunk_size)
                recut = True

        # Bit j holds `[cum + (j+1)·S, cum + (j+2)·S)`, S the stride of our last DATA burst (the peer's
        # `_rx_stride`). A chunk is suppressed only when every byte of it lies in held ranges.
        # The bits count from the receiver's own frontier, also when it is behind ours.
        S = max(1, self._sack_stride or self._chunk_size)
        base = peer if behind else cum
        held = [(base + (j + 1) * S, base + (j + 2) * S) for j in range(self.SACK_WIDTH) if (sack >> j) & 1]
        self._sack_held = self._inside(held)
        # The turn layer's deferral (`prd_turn_layer_2026-11-09.md` §3.3, review B2): a train runs past the bitmap's
        # reach, so a chunk beyond it that already flew is held for all the sender knows; it waits for the next
        # cumulative ack rather than being resent. Only when the bitmap names held data past the hole: a hole with
        # nothing held after it is a fade that took the rest too, and the rest is resent as today.
        self._sack_reach_end = base + (self.SACK_WIDTH + 1) * S if sack else None
        # The ends disagree about the stream when the peer's frontier sits below bytes it acknowledged, or when
        # its hole is no chunk this end can send; neither mends by retransmission (bench 2026-10-24). One such
        # ack can be stale, so it takes `DESYNC_ACKS` in a row.
        if self._tx_queue and (behind or all(i in self._sack_held or self._deferred(i, pl) for i, pl in self._tx_queue)):
            self._all_held_acks += 1
            if self._all_held_acks >= self.DESYNC_ACKS and not self._integrity_abort_pending:
                self.desyncs += 1
                self._integrity_abort_pending = True
        else:
            self._all_held_acks = 0
        self._provisional.clear()
        self.frames_delivered += sum(1 for i in sent if i in done)
        # After a re-cut the old indices name nothing, so every undelivered frame that flew counts as resent.
        will_resend = sum(1 for i in sent if i not in done and (recut or i not in self._sack_held))
        if will_resend > 0:
            self.retransmits += will_resend
        self._sent = []
        self._inflight_end = None
        self._apply_pending_rechunk()

    def _consume_ack(self, frame: Frame) -> None:
        """Retire cumulatively-delivered chunks; record (do not retire) the SACKed ones.

        SACK NO-RENEGE (Task 1.2 / review T3). Two mechanisms, and they are NOT symmetric —
        that asymmetry is the whole fix:

        * ``ack_seq`` is next-expected, so everything strictly before it is delivered and is
          RETIRED from the queue and the frame cache. This is the only irreversible step.
        * The bitmap in ``seq`` names byte ranges the peer is holding *past* the hole. Chunks
          wholly inside them are SUPPRESSED from retransmission (recorded in ``_sack_held``)
          but KEPT in the queue, because a receiver may drop what it holds and only the
          sender still having the bytes makes that drop harmless. TCP's rule verbatim: a SACK
          is advisory; a segment leaves the send buffer only when the cumulative ack passes
          it (``docs/reference/adversarial_review_2026-08-29.md`` T3).

        ``_sack_held`` is rebuilt from THIS ack every time, never accumulated: the moment the
        peer stops naming a range the chunk is eligible to send again. Positions are absolute
        stream bytes, unwrapped from the 16-bit wire field within the in-flight window. An ack
        is consumed also when nothing is in flight: it may move a SACK suppression.
        """
        if frame.detected_ack is None and frame.snr_q != SNR_UNKNOWN:
            self._dack_rx_ref_q = int(frame.snr_q)     # sender role: the last full report READ
        if frame.detected_ack is not None:
            # A reconstructed detected ACK (`accept_detected_ack`): everything in flight arrived,
            # PROVISIONALLY. Suppress, do not retire -- the next full acknowledgement is what
            # retires (PRD step 2, layer 2).
            self._dack_rx_since_full += 1
            if self._inflight_end is not None:
                # Everything below the in-flight end arrived, whichever cut it was sent in.
                self._provisional |= {i for i, pl in self._tx_queue
                                      if self._chunk_start(i) + len(pl) <= self._inflight_end}
                self._inflight_end = None
            self.frames_delivered += len(self._sent)
            self._sent = []
            return
        if not self._tx_queue:
            self._sent = []
            self._inflight_end = None
            self._provisional.clear()
            # Everything ever queued is delivered; a re-cut here only updates `self.k`.
            self._apply_pending_rechunk()
            return
        sack = frame.seq if frame.type is not FrameType.DATA else 0
        self._dack_rx_since_full = 0          # a full acknowledgement arrived
        self._consume_full_ack(frame, sack)
