"""Dead rungs on measured loss, at the receiver of each direction (rate control revision 3, step 2).

`docs/reference/prd_rate_control_2026-11-25.md` §7, row "stepping down in a fade"; the registered design and falsifiers
are `docs/bench_results/v9_r3_step2_2026-11-26.md`. The baseline is Mercury's carousel
(`docs/reference/prior_art_rate_control_2026-11-25.md` A.4, `carousel.c:1060-1107`, `1068-1094`): a rung the receiver
commanded is dead after a run of lost frames and re-probed on a clock, and with nothing of the peer's decoded for 90 s
both ends fall to the floor. It replaces `main`'s silence term, S2 walk and mirror, which inferred from silence what
the receiver can count.

The one adaptation: a dark round (a window that decoded nothing of the peer's) bills the commanded rung ONE lost frame.
Mercury bills it the round's asked count, and its counts are small; this stack commands a rung's full turn (9 frames on
rung 3), so billing the count would kill a rung on one missed turn. Mercury's own rule reads "two dark rounds make a
rung dead after 2 losses", one loss a round.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

__all__ = ["DeadRungs", "DECAY", "DEAD_AFTER_LOST", "DEAD_AFTER_LOST_NEAR", "NEAR_FLOOR_DB", "DEAD_RUN_P",
           "DEAD_BACKOFF_S", "DEAD_BACKOFF_MAX_S", "FLOOR_FALLBACK_S", "DARK_ROUNDS_NEAR"]

DECAY = 0.8                    # per round, Mercury's "memory of ~5 frames"
DEAD_AFTER_LOST = 4            # consecutive lost frames
DEAD_AFTER_LOST_NEAR = 2       # within NEAR_FLOOR_DB of the rung's floor, or after DARK_ROUNDS_NEAR dark rounds
NEAR_FLOOR_DB = 3.0
DARK_ROUNDS_NEAR = 2
DEAD_RUN_P = 0.02              # more losses where the rung's own past delivery makes such a run likely
DEAD_BACKOFF_S = 60.0          # a dead rung is re-probed after this, doubling
DEAD_BACKOFF_MAX_S = 480.0
FLOOR_FALLBACK_S = 90.0        # S_FALLBACK_MS (0.6 x 150 s): nothing of the peer's decoded this long, the floor


@dataclass
class _Rung:
    asked: float = 0.0
    heard: float = 0.0
    run_lost: int = 0
    dead_until: float | None = None
    backoff_s: float = DEAD_BACKOFF_S
    run_from: tuple[float, float] | None = None    # (asked, heard) when the current run of losses began


@dataclass
class DeadRungs:
    """One direction's ledger at its receiver. Times are the session clock's seconds."""

    _state: dict = field(default_factory=dict)
    dark_rounds: int = 0
    last_decode_s: float | None = None
    kills: int = 0

    def _st(self, rung: int) -> _Rung:
        return self._state.setdefault(int(rung), _Rung())

    def _dead_after(self, st: _Rung, snr_db: float | None, floor_db: float) -> int:
        near = snr_db is not None and math.isfinite(snr_db) and snr_db < floor_db + NEAR_FLOOR_DB
        n = DEAD_AFTER_LOST_NEAR if (near or self.dark_rounds >= DARK_ROUNDS_NEAR) else DEAD_AFTER_LOST
        # The rung's delivery BEFORE this run: a run's own losses are not the past that makes it likely (counted in,
        # four dark rounds on a rung that had delivered 5 of 5 raised the bar 2, 3, 4, 6 and never killed it, `sim`).
        asked, heard = st.run_from if st.run_from is not None else (st.asked, st.heard)
        if asked > 1e-9 and heard > 0:
            miss = 1.0 - min(1.0, heard / asked)
            if 0.0 < miss < 1.0:
                n = max(n, math.ceil(math.log(DEAD_RUN_P) / math.log(miss)))
        return n

    def observe_round(self, rung: int, asked: int, heard: int, now_s: float, *, snr_db: float | None,
                      floor_db: float) -> bool:
        """One burst of the peer's resolved on ``rung``: ``heard`` of ``asked`` frames decoded. A partly heard burst
        restarts the run (a frame got through; the slots after the last decode are not known here). Returns True when
        it killed the rung."""
        st = self._st(rung)
        asked, heard = max(int(asked), int(heard), 1), max(0, int(heard))
        dead_after = self._dead_after(st, snr_db, floor_db)     # on the rung's past delivery, before this round
        st.asked = st.asked * DECAY + asked
        st.heard = st.heard * DECAY + heard
        if heard:
            self.observe_decode(now_s)
            st.run_lost, st.run_from = 0, None
            if heard >= asked:
                st.backoff_s = DEAD_BACKOFF_S
            return False
        if st.run_lost == 0:
            st.run_from = (st.asked - asked, st.heard)
        st.run_lost += asked
        return self._maybe_kill(st, dead_after, now_s)

    def observe_dark(self, rung: int | None, now_s: float, *, snr_db: float | None, floor_db: float,
                     ambiguous: bool = False) -> bool:
        """An in-session window that decoded nothing of the peer's: one lost frame on the commanded ``rung``.

        ``ambiguous``: the peer may have owed only a detected ACK, a code rather than a frame on the rung, so the dark
        window is weaker evidence; such a run kills at Mercury's base run (:data:`DEAD_AFTER_LOST`), never the
        near-floor or dark-rounds shortcut. A peer that heard nothing of ours cannot key a detected ACK and answers on
        the rung, so the window cannot be dropped either (BACKLOG 2v, `docs/bench_results/rung4_lock_2v_2026-11-30.md`:
        two missed detected ACKs at -13 dB killed rung 14 by the shortcut; dropping such windows instead stalled a peer
        whose rung-14 replies were all lost)."""
        self.dark_rounds += 1
        if rung is None:
            return False
        st = self._st(rung)
        dead_after = self._dead_after(st, snr_db, floor_db)
        if ambiguous:
            dead_after = max(dead_after, DEAD_AFTER_LOST)
        if st.run_lost == 0:
            st.run_from = (st.asked, st.heard)
        st.asked = st.asked * DECAY + 1
        st.heard = st.heard * DECAY
        st.run_lost += 1
        return self._maybe_kill(st, dead_after, now_s)

    def observe_decode(self, now_s: float) -> None:
        """Any frame of the peer's decoded, control included: the dark run and the floor clock restart."""
        self.last_decode_s = float(now_s)
        self.dark_rounds = 0

    def _maybe_kill(self, st: _Rung, dead_after: int, now_s: float) -> bool:
        if st.run_lost < dead_after:
            return False
        st.dead_until = float(now_s) + st.backoff_s
        st.backoff_s = min(DEAD_BACKOFF_MAX_S, 2.0 * st.backoff_s)
        st.run_lost, st.run_from = 0, None
        self.kills += 1
        return True

    def dead(self, rung: int, now_s: float | None) -> bool:
        st = self._state.get(int(rung))
        return st is not None and st.dead_until is not None and now_s is not None and now_s < st.dead_until

    def dead_set(self, now_s: float | None) -> frozenset[int]:
        return frozenset(r for r in self._state if self.dead(r, now_s))

    def floor_fallback(self, now_s: float | None) -> bool:
        """Nothing of the peer's decoded for :data:`FLOOR_FALLBACK_S` since the last decode."""
        return (now_s is not None and self.last_decode_s is not None
                and float(now_s) - self.last_decode_s >= FLOOR_FALLBACK_S)
