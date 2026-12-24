"""What the operator console's pages share: the helpers, the per-process state (:class:`Shared`), the tables.

Split out of ``operator_views.py`` (UI review A5); its original header follows.

The operator console — Station · Contact · Messages · History.

`prd_alpha_operator_ui_and_installer.md` §4.3–§4.6. This module only *renders*: decisions live
in `session_ctl` (start / reduce / file), `readiness` (the station's own verdicts, the guarded
PTT test), `config_store` (`.env`) and `inbox`. The engineering cockpit (`app.py` --dev)
remains for the developer; nothing here exposes a receiver or protocol knob (`station_cmd`).

Built per client inside NiceGUI's ``root`` page function, over ONE process-wide
:class:`session_ctl.SessionController`, so a browser reload or a second tab shows the same
running station instead of forgetting it.
"""
from __future__ import annotations

import json
import re
from html import escape as html_escape
import time
from dataclasses import fields
from pathlib import Path

from nicegui import run, ui

import config_store
import datadir
import discovery
import inbox
import readiness
import rig_profile
import station_options
from radio.jurisdictions import JURISDICTIONS
from audio_meter import Meter
from contact import rung_family, ContactView
from monitor import PALETTES, build_monitor, palette_choice, set_palette_choice
from procs import EXIT_BANNERS, EXIT_PTT_UNVERIFIED, EXIT_WATCHDOG
from session_ctl import SessionController, StartRefused
from station_cmd import (MAX_PAYLOAD_BYTES, STATION_API_PORT, TNC_PORT, PayloadError, check_payload,
                         config_problems)

#: The Display card's sizes: "auto" fits the 1280x720 layout to the window (`theme._SCALE`), or a fixed zoom.
DISPLAY_SIZES = {"auto": "Auto (fill the screen)", "0.9": "90 %", "1": "100 %", "1.1": "110 %", "1.25": "125 %",
                 "1.5": "150 %", "1.75": "175 %", "2": "200 %"}

# Notes for the two no-CAT choices (per-radio notes live in rig_profile.PROVEN).
PRESET_NOTES = {
    "Interface with RTS PTT, no CAT": "No CAT: the dial can't be read back. PTT-test into a dummy load.",
    "VOX (no PTT line)": "VOX: the station can't confirm the release.",
}
#: One icon per option group (Options tab), so the groups can be told apart at a glance.
GROUP_ICONS = {   # Phosphor, as everywhere else (the Material ones read in another style)
    "Link and rate": "ph-chart-line-up", "Transmit": "ph-broadcast", "Receiver": "ph-cell-signal-high",
    "Turn-taking": "ph-arrows-left-right", "Channel courtesy": "ph-ear",
    "Troubleshooting": "ph-wrench", "Log notes": "ph-tag", "Bench and research": "ph-flask",
}

PTT_METHODS = {"rig": "CAT PTT (rigctld)", "rts": "Hardware RTS + CAT", "dtr": "Hardware DTR + CAT",
               "cm108": "CM108 GPIO + CAT", "serial-rts": "Raw RTS (no CAT)",
               "serial-dtr": "Raw DTR (no CAT)", "vox": "VOX"}

PHASE_TEXT = {   # evo2: sentence case, a light display weight (owner 2026-12-06)
    "idle": "Idle", "starting": "Starting", "listening": "Listening", "calling": "Calling",
    "connected": "Connected", "sending": "Sending", "receiving": "Receiving",
    "closing": "Closing", "delivered": "Delivered ✓", "received": "Received ✓",
    "failed": "Failed", "refused": "Refused", "stopped": "Stopped",
}


def peer_plan_note(call: str, dial_hz: float | None) -> tuple[str, str]:
    """Whose band plan the called station answers to, and whether the dial suits it (owner 2026-12-06): it replies on
    the same dial, under its own administration's rules. Returns ``(level, text)``, level ``ok``, ``warn`` or ``info``
    (no text when there is no callsign). Its licence class is unknown, so every class of its plan is checked: a warning
    when none may send data here, a note naming the classes when only some may. A call names where it is licensed; a
    station operating abroad answers to the rules where it is, which a call without a portable prefix cannot show."""
    from radio.band_plan import STATION_EMISSION_SPAN_HZ, STATION_OBW_HZ, check_transmit  # noqa: PLC0415
    from radio.callsign_prefix import CALL_ADJECTIVES, jurisdiction_of  # noqa: PLC0415
    call = (call or "").strip().upper()
    if not call:
        return "info", ""
    code = jurisdiction_of(call)
    if code is None:
        return "info", f"{call}: no band plan known for this call; check theirs"
    who = f"{call} is {CALL_ADJECTIVES[code]} call"
    if not dial_hz:
        return "info", f"{who}; the dial is not known yet"

    def ok(cls):
        return not check_transmit(float(dial_hz), STATION_OBW_HZ, emission_span_hz=STATION_EMISSION_SPAN_HZ,
                                  jurisdiction=code, licence_class=cls)
    mhz = f"{float(dial_hz) / 1e6:.4f} MHz"
    rules = f"{CALL_ADJECTIVES[code].split()[-1]} rules"
    if code == "JA":
        return ("ok", f"{who}: {mhz} is fine under {rules}") if ok(None) else \
            ("warn", f"{who}: {mhz} is not a data frequency under {rules}")
    classes = list(JURISDICTIONS[code].classes)
    good = [c for c in classes if ok(c)]
    if len(good) == len(classes):
        return "ok", f"{who}: {mhz} is fine under {rules}"
    if not good:
        return "warn", f"{who}: {mhz} is not a data frequency under {rules} for any licence class"
    return "warn", f"{who}: at {mhz} only {', '.join(good)} licences may send data under {rules}"


def current_dial(shared) -> float | None:
    """The dial as the header shows it: the running station's read-back, else the last CAT read or set here."""
    v, ctl = shared.ctl.view, shared.ctl
    if v is not None and getattr(v, "dial_hz", None) and ctl.running:
        return float(v.dial_hz)
    d = (shared.dial or {}).get("freq_hz")
    return float(d) if d else None


def known_calls(shared, limit: int = 8) -> list[str]:
    """Callsigns this station has sent to or received from, most recent first (the Send field's memory)."""
    seen: dict[str, str] = {}
    for d, key in ((datadir.path("sent"), "peer"), (inbox_dir(shared), "peer_callsign")):
        try:
            files = list(Path(d).glob("*.json"))
        except OSError:
            continue
        for f in files:
            try:
                m = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            c = str(m.get(key) or "").strip().upper()
            t = str(m.get("utc") or "")
            if c and t > seen.get(c, ""):
                seen[c] = t
    return [c for c, _ in sorted(seen.items(), key=lambda kv: kv[1], reverse=True)][:limit]


_CALL_RE = re.compile(r"[A-Z0-9]+(?:/[A-Z0-9]+)*")


def reply_call(message) -> str | None:
    """The callsign a "Reply" on this message addresses (UI review U9): the sender of a received message, as the
    station recorded it; None for a sent message, no message, or a sender the station did not hear as a callsign."""
    if message is None or message.meta.get("direction") == "sent":
        return None
    c = str(message.meta.get("peer_callsign") or "").strip().upper()
    return c if _CALL_RE.fullmatch(c) else None


def take_pending(shared, form: dict) -> None:
    """Move what Messages handed to Send (Resend's bytes, Reply's callsign) into Send's form, once.

    Resend: the exact bytes, a binary payload as a file, text back into the box. Reply: the call into "to", the
    message and any file left as they are (a reply is typed fresh)."""
    if shared.pending_resend is not None:
        data, shared.pending_resend = shared.pending_resend, None
        if inbox.is_text(data):
            form["message"], form["file"], form["source"] = data.decode("utf-8"), None, ""
        else:
            form["file"], form["source"] = data, "resend"
    if shared.pending_reply_to is not None:
        form["target"], shared.pending_reply_to = shared.pending_reply_to, None


def _typeable(sel):
    """A select you can also type into (a filter or a hand-typed value) that shows its value like any select:
    NiceGUI's `fill-input` put the value into the input, so a click selected its text (owner 2026-12-06)."""
    return sel.props(remove="fill-input hide-selected")


def parse_mhz(text) -> float | None:
    """A typed dial, in MHz ("28.58", "28,580"), as Hz; ``None`` when it is not a number in 1.8–54 MHz."""
    try:
        mhz = float(str(text or "").strip().replace(",", "."))
    except ValueError:
        return None
    return mhz * 1e6 if 1.8 <= mhz <= 54.0 else None


def dial_ranges(cfg) -> list:
    """The dial ranges the frequency selector offers: where the declared jurisdiction's band plan lets the station key
    (`radio.band_plan.usable_dial_ranges`, derived from the keying check itself) and the declared antenna allows."""
    from radio.antenna import check_antenna  # noqa: PLC0415
    from radio.band_plan import usable_dial_ranges  # noqa: PLC0415
    rs = usable_dial_ranges(cfg.jurisdiction.strip() or None, cfg.licence_class.strip() or None)
    return [r for r in rs if not check_antenna(r.lo_hz, cfg.antenna or "")]


MANUAL_DRIVE_WARNING = ("⚠ Manual drive replaces the calibration on every band. Above the calibrated level the "
                        "signal can splatter wider than 2.8 kHz; calibrate instead where you can.")


def drive_summary() -> str:
    """The stored drive per band (``drive.json``, the station's ``--drive-table``), one line."""
    try:
        t = json.loads((datadir.root() / "drive.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        t = {}
    if not t:
        return ("Limp mode: not calibrated on any band, so it transmits at a low, safe level (peak 0.066) without "
                "the two fastest modes. Calibrate for full output")
    parts = [f"{b}: " + ("natural" if e.get("natural_ok") else f"peak {float(e.get('peak') or 0):.3f}")
             + _fastest_mode(e) for b, e in sorted(t.items())]
    return "Calibrated " + " · ".join(parts) + "; other bands in limp mode (the safe level, no fastest modes)"


def _fastest_mode(e: dict) -> str:
    """Whether a calibrated band flies rung 15 (A13): its own drive costs at most 1 dB of power, else why not."""
    d = e.get("d_db")
    if not e.get("top_peak") or d is None:
        return ", fastest mode after a new calibration"
    if float(d) > 1.0:
        return f", no fastest mode (its clean drive costs {float(d):.0f} dB)"
    return ""


def _antenna_options() -> dict[str, str]:
    from radio.antenna import BANDS, DUMMY, MULTIBAND  # light: stdlib only
    opts = {"": "Not declared"}
    opts.update({b: f"{b} only" for b in BANDS})
    opts[MULTIBAND] = "Multiband (tuned)"
    opts[DUMMY] = "Dummy load"
    return opts


def _callsign_verdict(call: str) -> tuple[bool, str]:
    from radio.station_id import NoCallsignError, normalise_callsign  # light
    try:
        return True, f"IDs as {normalise_callsign(call)} in CW every 10 min and at the end"
    except NoCallsignError as e:
        msg = str(e)
        return False, msg[:1].upper() + msg[1:]



AUTO_AUDIO = "Auto"


def inbox_dir(shared) -> Path:
    """Where the station files deliveries: the operator's FRACTOR_INBOX, else the data dir's."""
    c = shared.cfg.inbox.strip()
    return Path(c).expanduser() if c else datadir.path("inbox")


def read_set(shared) -> set:
    """Sidecar names the operator has opened. The first run marks everything already there as read, so only
    messages that arrive from now on show unread (owner 2026-12-06: a received message shows as unread)."""
    st = datadir.load_state()
    if "inbox_read" not in st:
        names = sorted(p.name for p in inbox_dir(shared).glob("*.json")) if inbox_dir(shared).is_dir() else []
        datadir.save_state(inbox_read=names)
        return set(names)
    return set(st.get("inbox_read") or [])


def mark_read(shared, name: str) -> None:
    read = read_set(shared)
    if name not in read:
        datadir.save_state(inbox_read=sorted(read | {name}))


def unread_count(shared) -> int:
    d = inbox_dir(shared)
    if not d.is_dir():
        return 0
    read = read_set(shared)
    return sum(1 for m in inbox.list_received(d, include_undelivered=False)
               if m.sidecar is not None and m.sidecar.name not in read)


def local_time(utc) -> str:
    """A sidecar's UTC stamp in this machine's local time (owner 2026-12-06: the list read 02:50 for 11:50)."""
    from datetime import datetime, timezone  # noqa: PLC0415
    try:
        t = datetime.fromisoformat(str(utc).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return t.astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(utc or "")[:16].replace("T", " ")


def station_state(s, v) -> tuple[str, str, str, str]:
    """``(key, title, detail, dot)``: what the always-on station is doing, one answer (owner 2026-12-06)."""
    ctl = s.ctl
    if not ctl.running:
        rc = ctl.exit_rc
        if rc is None:
            return "off", "Station off", "not started", "idle"
        if v is not None and getattr(v, "rig_silent", False):
            return "off", "Station off", "the rig is not answering CAT: is it on?", "warn"
        if rc in (0, 130, 143) or rc < 0:
            return "off", "Station off", "stopped", "idle"
        # the refusal's own reason (UI review U5): the station's structured one, else its own words, else the code
        why = (v.detail if v is not None and getattr(v, "phase", "") == "refused" and v.detail
               and v.detail != "preflight refused" else "") or getattr(ctl, "last_refusal", "")
        return "off", "Station off", (f"stopped: {why}" if why
                                      else f"stopped with an error (exit {rc}); see the station log"), "bad"
    if not getattr(ctl, "station_up", False):
        return "starting", "Starting", (v.detail if v and v.detail else "bringing the rig up"), "warn"
    if v is not None and v.tx_state(running=True) == "tx":
        return "tx", "Transmitting", v.detail or "", "tx"
    if v is not None and v.phase in ("calling", "connected", "sending", "receiving", "closing") and not v.finished:
        return "contact", PHASE_TEXT.get(v.phase, v.phase), (v.detail or ""), "ok"
    note = ctl.sleep_note() if hasattr(ctl, "sleep_note") else ""
    live = s.answering_live()
    detail = ("answering calls" if live else
              "not answering calls until a PTT test passes (Station → Rig)" if s.answering else "not answering calls")
    return ("listening", "Listening", detail + (f" · {note}" if note else ""), "ok" if live else "idle")


def _head_html(num: str, icon: str, title: str) -> str:
    """The evo2 card head: the step number, a Phosphor glyph, the title (PRD §2.6, §2.8a)."""
    return f'<span class="n">{num}</span><i class="ph {icon}"></i>{title}'


def _card_head(num: str, icon: str, title: str):
    return ui.html(_head_html(num, icon, title), sanitize=False).classes("card-head w-full")


def audio_options(scan, configured: str) -> dict:
    """The sound-card menu: auto, every input device a scan found (the suggested one starred), and the configured
    device (``.env`` FRACTOR_AUDIO_DEVICE) whether or not a scan has run, so the bound value is always an option."""
    opts = {"": AUTO_AUDIO}
    if scan:
        for d in scan.audio:
            if d.inputs > 0:
                star = "★ " if d.index == scan.suggested_audio_in else ""
                opts[str(d.index)] = f"{star}{d.index}: {d.name}"
    if configured and configured not in opts:
        opts[configured] = configured
    return opts

class Shared:
    """Process-wide: one controller, one config, the last readiness result."""

    def __init__(self, ctl: SessionController, view_only: bool = False, dev: bool = False):
        self.ctl = ctl
        self.dev = dev            # --dev: bench and research options are shown and sent
        # --view-only: look at the console without touching hardware — no sound card, no
        # serial port, no rig, no station, no doctor. For looking while a bench run owns
        # the radios on this machine.
        self.view_only = view_only
        self.cfg = config_store.load()
        self.dial: dict | None = None
        self.meter = Meter()
        self.scan: discovery.DiscoveryReport | None = None
        self.pending_resend: bytes | None = None
        self.pending_reply_to: str | None = None   # a callsign Messages' "Reply" puts in Send's "to"
        self.open_message: str | None = None     # a sidecar name the Messages view opens (Contact's "Open")
        # Answer calls (owner 2026-12-06): on by default, remembered across restarts; acted on only once a PTT test
        # has passed on this rig (UI review U11, answering_live)
        self.answering: bool = bool(datadir.load_state().get("answering", True))
        # Every station option, read from the station's own parser (station_options.py).
        # Loaded off the UI thread: the first read imports the station (~seconds), later
        # reads hit the per-station-version cache.
        self.options_spec: list[dict] | None = None
        self.options_error: str = ""
        self.options_values: dict = station_options.load_values()
        self.rig_models: list = []
        self.rigctl_version: str | None = None
        import threading
        threading.Thread(target=self._load_options, daemon=True).start()
        threading.Thread(target=self._load_rig_models, daemon=True).start()

    def _load_rig_models(self) -> None:
        """`rigctl -l` — Hamlib's model table. Spawns no daemon and opens no port."""
        try:
            self.rigctl_version, self.rig_models = discovery.scan_rigctl()
        except Exception:  # noqa: BLE001 - the picker still offers the proven radios
            self.rig_models = []

    def _load_options(self) -> None:
        try:
            self.options_spec = station_options.load_spec()
        except Exception as e:  # noqa: BLE001 - shown in the Options view
            self.options_error = str(e)

    def start_station(self) -> str | None:
        """Start the always-on station (the TNC daemon) with this config and the changed options; None when it
        started, else the reason it did not (shown to the operator)."""
        if self.view_only:
            return "view-only: the station is not started"
        if self.ctl.running:
            return None
        probs = config_problems(self.cfg)
        if probs:
            return "; ".join(probs)
        extra = self.option_extras()
        if extra:
            ok, err = station_options.validate(extra)      # the station's own parser judges them first
            if not ok:
                return f"station options rejected: {err}"
        try:
            self.ctl.start_daemon(self.cfg, answering=self.answering_live(), extra=self.option_extras())
        except (StartRefused, ValueError) as e:
            return str(e)
        return None

    def answering_live(self) -> bool:
        """Whether the station answers calls: the operator's switch, once a PTT test has passed on this rig (UI review
        U11: a fresh install keyed to answer the first call before its PTT path was ever seen to key and release)."""
        return bool(self.answering) and readiness.ptt_passed(self.cfg)

    def restart_station(self) -> str | None:
        """Apply a changed config or option: stop the station (PTT-safe) and start it again."""
        if self.ctl.running:
            self.ctl.stop()
        return self.start_station()

    def option_extras(self) -> list[str]:
        if not self.options_spec:
            return []
        return station_options.extra_argv(self.options_spec, self.options_values, self.dev)

    def options_changed(self) -> list[dict]:
        if not self.options_spec:
            return []
        return station_options.changed(self.options_spec, self.options_values, self.dev)
