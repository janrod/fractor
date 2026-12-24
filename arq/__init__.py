"""arq/ — the link layer above the PHY.

The adaptive-link logic that sits on top of the validated modems: choosing which
waveform and rate to run from the measured channel, and (later) framing, ACK/NACK
and retransmission. It depends on ``modem/`` and ``fec/``; nothing in those depends
on it (one-directional, per the phase layering in design.md §7).

Contents:

- :mod:`arq.rate_control` — the SNR-driven mode/rate controller that turns the two
  validated PHY families (the non-coherent floor ladder and the coherent turbo link)
  into one adaptive link.
- :mod:`arq.frame` — the ARQ frame format (header + payload + CRC) packed into the
  PHY's information-bit block.
- :mod:`arq.turn` — the **burst-mode half-duplex turn protocol** that replaces stop-and-wait:
  one burst of frames per key-down, cumulative acknowledgement, derived listen windows,
  explicit turn handoff and a bounded teardown. Copied from ARDOP's published protocol
  rules where they are settled (``docs/reference/prior_art_arq.md``), improved where Fractor already
  owns an asset the incumbents lack (``docs/reference/prd_turn_protocol.md`` §5b). The stop-and-wait
  ``arq.session`` it replaced was deleted 2026-12-07.
- :mod:`arq.two_station_sim` — a two-station virtual testbed that runs two turn sessions
  against each other over a channel with a real noise floor (the software analogue
  of the two-radio test).
"""

from __future__ import annotations

from .frame import Frame, FrameType
from .rate_control import DEFAULT_LADDER, OperatingPoint, RateController
from .turn import TurnAction, TurnConfig, TurnRole, TurnSession, TurnState
from .two_station_sim import CostModel, StatChannel, run_turn_session

__all__ = [
    "OperatingPoint", "RateController", "DEFAULT_LADDER",
    "Frame", "FrameType",
    "TurnSession", "TurnRole", "TurnState", "TurnAction", "TurnConfig",
    "CostModel", "StatChannel", "run_turn_session",
]
