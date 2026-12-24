"""SP-3: a decode budget for one receive window, in symbol-iterations (`docs/reference/prd_window_turbo_budget_2026-10-19.md`
§6).

A coherent decode that fails is the expensive one: gate 11's list runs up to five leads x 6-8 turbo iterations on every
failed slot, and at depth a station listening to noise spent a median 13 s of CPU a window on it and overran its own
ceiling by a median 15 s (`stack-sim`, 2026-11-12). The incumbents bound a decode in time so the reply keys on schedule
(PACTOR's fixed cycle, Mercury's fixed iteration count); this bounds the window.

The unit is deterministic: one turbo iteration of a frame costs its data symbols, so every simulator and sweep stays
reproducible, and a slower platform gets fewer units for the same seconds rather than a late reply. The turbo loops
charge each iteration (:func:`spend`) and stop when the budget refuses; the slot loops skip a slot outright once the
budget is spent (:func:`spent_out`), so a spent window pays no further equalizer set-up. A frame the budget cut fails
as any failed frame does and is Chase-held for the retransmission.

No budget open (``window(None)``, the default everywhere) is byte-identical to the decoder without SP-3.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from dataclasses import dataclass

_local = threading.local()


@dataclass
class Budget:
    """``units`` symbol-iterations for one decode; ``spent`` and ``refused`` are the record."""

    units: float
    spent: float = 0.0
    refused: int = 0

    def take(self, cost: float) -> bool:
        if self.spent + cost > self.units:
            self.refused += 1
            return False
        self.spent += cost
        return True

    @property
    def exhausted(self) -> bool:
        return self.refused > 0 or self.spent >= self.units


def current() -> Budget | None:
    """The budget open on this thread, or ``None``."""
    return getattr(_local, "budget", None)


def spend(cost: float) -> bool:
    """Charge one turbo iteration of ``cost`` symbols; ``False`` means stop (the frame fails). Always ``True`` with no
    budget open."""
    b = current()
    return True if b is None else b.take(float(cost))


def spent_out() -> bool:
    """Is the open budget spent? A slot loop skips the rest of the burst when it is."""
    b = current()
    return b is not None and b.exhausted


@contextmanager
def window(units: float | Budget | None):
    """Open a budget of ``units`` for the decodes inside; ``None`` opens none, and a :class:`Budget` re-opens that one
    (a nested decode drawing on its caller's budget, PRD §7). Nests: the inner budget governs, and the outer one is
    restored on exit."""
    prev = current()
    b = units if isinstance(units, Budget) else (Budget(float(units)) if units is not None else None)
    _local.budget = b
    try:
        yield b
    finally:
        _local.budget = prev
