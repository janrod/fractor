"""The operator console — Station · Contact · Messages · History.

`prd_alpha_operator_ui_and_installer.md` §4.3–§4.6. This module only *renders*: decisions live
in `session_ctl` (start / reduce / file), `readiness` (the station's own verdicts, the guarded
PTT test), `config_store` (`.env`) and `inbox`. The engineering cockpit (`app.py` --dev)
remains for the developer; nothing here exposes a receiver or protocol knob (`station_cmd`).

Built per client inside NiceGUI's ``root`` page function, over ONE process-wide
:class:`session_ctl.SessionController`, so a browser reload or a second tab shows the same
running station instead of forgetting it.

UI review A5 (2026-12-12): each page is its own module (``views_station``, ``views_contact``, ``views_options``,
``views_messages``, ``views_history``), a mixin of :class:`OperatorConsole`; what they share is ``views_common``,
whose names this module re-exports, so ``operator_views.X`` still names everything it did.
"""
from __future__ import annotations

from views_common import *  # noqa: F401,F403 -- the module's names, as before the split
from views_common import (_CALL_RE, _antenna_options, _callsign_verdict, _card_head, _fastest_mode,  # noqa: F401
                          _head_html, _typeable)
from views_contact import ContactPage
from views_history import HistoryPage
from views_messages import MessagesPage
from views_options import OptionsPage
from views_station import StationPage


class OperatorConsole(StationPage, ContactPage, OptionsPage, MessagesPage, HistoryPage):
    """One browser client's view over the Shared state."""

    def __init__(self, shared: Shared, tabs, tab_ids: dict):
        self.s = shared
        self.tabs = tabs
        self.tab_ids = tab_ids

    def _blocked(self) -> bool:
        """True (and says so) when view-only mode forbids a hardware action."""
        if self.s.view_only:
            ui.notify("view-only mode: this would touch the sound card, a serial port or the "
                      "rig, so it is disabled", type="warning")
            return True
        return False

    def _in_contact(self) -> bool:
        """True (and says so) while a call or transfer is in progress or the rig transmits: Save and Apply restart the
        station, which would end it (fresh-eyes UI review 2026-12-08: one click silently ended a contact)."""
        key = station_state(self.s, getattr(self.s.ctl, "view", None))[0]
        if key in ("contact", "tx"):
            ui.notify("A contact is in progress: Save and Apply restart the station and would end it. Finish or Stop "
                      "the contact first.", type="warning", multi_line=True)
            return True
        return False




# ====================================================================== header
def header_tick(shared: Shared, chips: dict) -> None:
    cfg, ctl = shared.cfg, shared.ctl
    v = ctl.view
    chips["call"].text = cfg.callsign.upper() or "NO CALL"
    chips["call"].classes(replace="chip ck-call" + ("" if cfg.callsign else " warn"))
    chips["antenna"].text = f"ANT {cfg.antenna or '—'}"
    chips["antenna"].classes(replace="chip ck-antenna" + ("" if cfg.antenna else " warn"))
    d = shared.dial or {}
    # the running station's own read-back carries a mark: its preflight passed it, so it is in the plan
    checked = v is not None and bool(getattr(v, "dial_hz", None)) and ctl.running
    if checked:
        d = {"freq_hz": v.dial_hz}
    if d.get("freq_hz"):
        chips["dial"].text = f"{float(d['freq_hz']) / 1e6:.4f}{' ✓' if checked else ''}"
        chips["dial"].classes(replace="chip ck-dial")
    else:
        chips["dial"].text = "DIAL —"
        chips["dial"].classes(replace="chip ck-dial")
    tx = v.tx_state(running=ctl.running) if v else ("off" if not ctl.running else "rx")
    if tx == "rx" and (v is None or v.phase in ("starting", "idle")):
        # RX only once the station receives (owner 2026-12-06: a green RX while the station was still starting up)
        tx = "off"
    chips["tx"].text = {"tx": "● TX", "rx": "○ RX", "unknown": "◐ TX ?", "off": "TX off"}[tx]
    chips["tx"].classes(replace="chip ck-tx " + {"tx": "tx", "rx": "", "unknown": "warn",
                                           "off": ""}[tx])
    # sentence case, as the Link card says it (fresh-eyes UI review 2026-12-08: the chip showed the raw key)
    ph = (v.phase if v else "idle") if ctl.running or v else "idle"
    chips["contact"].text = PHASE_TEXT.get(ph, ph)
