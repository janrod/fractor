"""The turn layer's geometry table: one source for the emitter, the receiver and the selector
(`docs/reference/prd_turn_layer_2026-11-09.md` §3.2, §3.3, §3.7, §3.9; owner GO 2026-11-09).

A turn is one key-down of N code blocks behind one preamble, the turnaround, the reply and the turnaround back. Time
is designed: each rung's turn length is one of :data:`SLOTS_S`, bounded by the session profile's cap, and a key-down
is never padded to it. The waveforms and their code blocks are today's, so every measured floor still applies; the
two exceptions are rungs 4 and 5, whose 96-bit block (5 B behind a 4.5–12.7 s reply) is replaced by one slot-filling
block of 448 / 560 bits (:data:`SINGLE_BLOCK_K`).

The default since the v8 flip (owner 2026-11-10, `prd_v8_flip_2026-11-11.md`); its switch and v7's path are deleted.
"""
from __future__ import annotations

from functools import lru_cache


#: The slot set both ends know (design.md §4b; FST4's 15 / 30 / 60 s at depth, PACTOR's short cycle at the top).
SLOTS_S: tuple[float, ...] = (4.0, 8.0, 15.0, 30.0, 60.0)
#: Session profiles and their key-down caps (§3.7): coherent rungs 15 s always; robust rungs 60 s in message mode,
#: 45 s per whole turn under a host (Pat's 60 s timeouts; Mercury's 30 / 45 s from NNCP's 60 s pings).
COHERENT_CAP_S = 15.0
MESSAGE_CAP_S = 60.0
HOST_TURN_CAP_S = 45.0
#: Rung 4 keys one slot-filling block (§3.3); rung 6 keeps today's 96-bit compact frame (§3.3, review M3). Rung 5's
#: 560-bit block is out: F2 fired on `flutter` (FER 0.15 at floor + 10 dB against today's crossing at −12.2, 256 paired
#: seeds, `turn_layer_steps_0ab_2026-11-09.md`), so it keeps today's frame. Rung 4's 448-bit block holds on all five
#: channels (1.8 dB deeper on `moderate`, 2.1 on `poor`).
SINGLE_BLOCK_K: dict[int, int] = {4: 448}
#: Rungs whose train F1 fired (`run_turn_train_f1.py`, 1024 seeds a cell). Rung 7 fired on five cells and rung 9 on three
#: (2026-11-09), six of the eight on the CFO-ramp arms; with each later block's residual CFO re-estimated (BACKLOG 2g,
#: `SplitBaudLink.residual_cfo_hz`) rung 7 holds on all 28 cells and rung 9 fires on one, `good` a dB below the floor at
#: +50 ppm, a clock arm the CFO does not touch (`turn_layer_4b_2026-11-10.md`). Rung 9 keys one block until that passes.
TRAIN_N_LIMIT: dict[int, int] = {9: 1}
#: Rungs whose turn stays today's single frame: rung 5 (its 560-bit block fired F2 on `flutter`, so it keeps today's
#: 96-bit frame, and no train of that frame has run F1: left off this list, the slot rule gave it a 5-block 55 s
#: train, found 2026-11-10 against the step-0 record), rung 6 (the hold rung, 5 B; a slot-filling block would be 18%
#: slower, review M3) and rung 14 (one 972-bit block fills 60 s; two would take 77 s, §3.3).
KEPT_FRAME_RUNGS = frozenset({5, 6, 14})
#: Burst Len's 5 bits announce 1..31 blocks.
N_CAP = 31
#: The turnaround the table prices each way (0.5 s negotiated + 0.3 s PTT + decode; A5's declared value per session).
TURNAROUND_S = 1.0


def data_block_k(rung: int, default_k: int) -> int:
    """The DATA block a rung keys under the layer (today's block where the layer keeps it)."""
    return SINGLE_BLOCK_K.get(rung, default_k)


def _keydown_s(L, n: int) -> float:
    """One key-down of ``n`` blocks behind one preamble on rung link ``L``, at the emitter's own sample counts."""
    if not L.is_robust:
        return float(L.keydown_airtime_s(n))
    o = L.ota
    return float(o.cfg.lead_silence_s + o.cfg.tail_silence_s + (o.preamble_samples + n * o.payload_samples) / L.fs)


@lru_cache(maxsize=None)
def _reply_s(rung: int) -> float:
    """The reply a receiver keys for a burst on ``rung`` (§3.4): the detected ACK sized for that rung
    (`dack_chips_for_route`, option A), or where no length covers it the lean robust control frame on rung 5,
    the shortest frame a robust route answers with outside the short tier (17.7 s; a deep route's rung-6 frame,
    51.6 s, does not fit a 45 s host turn at all: BACKLOG 2aa, the owner's)."""
    from .link import _ROBUST_LEAN_BITS, _ROBUST_LEAN_RUNG, AdaptiveLink, DackPhy, dack_chips_for_route
    chips = dack_chips_for_route(rung)
    if chips is None:
        link = AdaptiveLink(robust_control=True)
        return float(link._robust_ctl_link(_ROBUST_LEAN_RUNG, _ROBUST_LEAN_BITS).keydown_airtime_s(1))
    ph = DackPhy()
    return float(ph.LEAD_S + ph.ack(chips).airtime_s + ph.TAIL_S)


_N_MAX: dict[tuple[int, bool], int] = {}
_FULL_TURN_S: dict[tuple[int, bool], float] = {}


def n_max(rung: int, host: bool = False, link=None) -> int:
    """Blocks in a full turn on ``rung`` under the profile (§3.2): the most blocks whose key-down fits the profile's
    cap (coherent 15 s; robust 60 s, or a whole turn within 45 s under a host), at most :data:`N_CAP`; 0 when not
    even one block fits (the rung is not on that profile's ladder).

    Memoised per process, and priced on ``link`` when given (the caller's cached :class:`~arq.phy.RungLink`): a fresh
    one constructs the rung's code, up to 6 s on the 3888-bit rungs, and the first call is in the keying path
    (stack-sim 2026-11-09: the first DATA turn keyed 1.1 s late at each end)."""
    key = (int(rung), bool(host))
    got = _N_MAX.get(key)
    if got is None:
        from .phy import RungLink
        L = link if link is not None else RungLink(int(rung))
        got = _N_MAX[key] = _n_max(int(rung), bool(host), L)
        _FULL_TURN_S[key] = _keydown_s(L, got) if got else 0.0
    return got


def full_turn_s(rung: int, host: bool = False) -> float | None:
    """The key-down of a full turn on ``rung`` (its N_max blocks), or ``None`` until :func:`n_max` has priced the rung
    (the link warms the table on its own cached rungs, :func:`warm`), so a session reading it never builds a code."""
    return _FULL_TURN_S.get((int(rung), bool(host)))


def slot_s(rung: int) -> float:
    """The slot a rung's full turn occupies in message mode: the shortest of :data:`SLOTS_S` its key-down fits, or the
    longest slot when the rung is not yet priced (:func:`n_max` warms the table)."""
    kd = full_turn_s(rung)
    if not kd:
        return SLOTS_S[-1]
    return min([s for s in SLOTS_S if s >= kd - 1e-9] or [SLOTS_S[-1]])


def warm(link) -> None:
    """Price every rung of an :class:`~arq.link.AdaptiveLink`'s ladder on its own cached rung links, once a process."""
    for r in getattr(link, "rungs", ()):
        n_max(r, link=link.link(r))


def plan_turn_s(link, expect_control: bool = False) -> float:
    """The longest full turn of the train rungs a window decodes (``link.rx_pass_plan``), or 0.0 when it decodes none.

    The receiver's capture arena is sized from it (``StreamingReceiver.receive_window``), so a
    train is heard to its end before the window has learned the peer's turn (stack-sim 2026-11-09, −2 dB@4k: the first
    57 s rung-8 train after a CONNECT ran into a 36 s arena sized for a 15 s burst, and 4 of its 9 blocks were lost).
    The plan's rungs only, and the arena only (not the stuck-carrier bound): sized ladder-wide, and applied to the stuck
    carrier, it let any window, an idle CONNECT wait included, run ~60 s past its ceiling (stack-sim, −6 dB@4k)."""
    warm(link)
    try:
        rungs = link.rx_pass_plan(bool(expect_control))
    except (AttributeError, IndexError, KeyError):
        return 0.0
    turns = [_FULL_TURN_S.get((int(r), False), 0.0) for r in rungs
             if r in getattr(link, "rungs", ()) and link.link(r).is_robust and _N_MAX.get((int(r), False), 0) > 1]
    return max(turns or [0.0])


def _n_max(rung: int, host: bool, L) -> int:
    if L.is_robust and rung in SINGLE_BLOCK_K:
        cap_kd = MESSAGE_CAP_S
        if host:
            cap_kd = HOST_TURN_CAP_S - 2 * TURNAROUND_S - _reply_s(rung)
        return 1 if _keydown_s(L, 1) <= cap_kd + 1e-9 else 0
    if not L.is_robust:
        cap_kd = COHERENT_CAP_S
    elif host:
        cap_kd = HOST_TURN_CAP_S - 2 * TURNAROUND_S - _reply_s(rung)
    else:
        cap_kd = MESSAGE_CAP_S
    if rung in KEPT_FRAME_RUNGS:
        # Today's single frame, kept (§3.3): it fits message mode's 60 s; under a host its whole turn must fit 45 s.
        return 1 if _keydown_s(L, 1) <= cap_kd + 1e-9 else 0
    # The slot bounds the key-down: the longest slot within the cap is the most the turn may take.
    slot = max((s for s in SLOTS_S if s <= cap_kd + 1e-9), default=0.0)
    n = 0
    while n < min(N_CAP, TRAIN_N_LIMIT.get(rung, N_CAP)) and _keydown_s(L, n + 1) <= slot + 1e-9:
        n += 1
    return n
