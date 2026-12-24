"""Every station option, read from the station, shown at the station's own default.

`prd_alpha_operator_ui_and_installer.md` §4.3. The engineering cockpit hand-copied ten flags
and drifted (the T/2 box could not turn T/2 off). This module copies none: the option list,
kinds, defaults, choices and help text come from the station's own argparse parser
(`station_options_probe.py`, cached per station-source version), so a flag added to the
station appears here with no UI edit, and grouping is only presentation — an option no group
names lands in "Other" rather than disappearing.

Only options the operator has CHANGED from the station default are emitted
(:func:`extra_argv`), so a console with nothing changed runs the station exactly as shipped
— falsifier F7 still holds. Options the console owns elsewhere (identity, wiring, payload,
logging, dry run) are excluded here so they cannot be set twice.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import datadir

GUI = Path(__file__).resolve().parent
PROBE = GUI / "station_options_probe.py"
STATION = GUI.parents[1] / "scripts" / "stations" / "station_v0_03.py"

#: dests the console sets elsewhere (Station view, Contact view, the controller).
OWNED = frozenset({
    "role", "callsign", "message", "message_file", "inbox", "target", "session_id", "serve",
    "audio_device", "auto_audio", "rig_model", "rig_port", "rig_baud", "vox", "ptt_type", "ptt_port",
    "civaddr", "set_mode", "ptt_rts", "ptt_dtr", "tx_peak", "jurisdiction", "licence_class",
    "log", "no_log", "dry_run", "dry_run_snr", "api_port", "drive_table",
})

#: The operator's catalogue: the station options an operator may set, in plain language.
#: Owner 2026-10-07: bench-only, unshipped and research flags are not operator options, and
#: a command-line flag is not a label. An option not named here is NOT shown in the operator
#: console (a new station flag is research until someone writes its entry); with --dev it
#: appears under "Bench and research" with its raw flag and help. Re-cut 2026-11-21 against the
#: station's 66 options (revision 2): twelve of revision 1's entries were deleted from the station.
#:   group, title, about (plain language), unit, default_label (when the parser's default is
#:   "unset" and the real behaviour has a value), status "experimental" (opt-in, not yet
#:   proven on air), invert (the switch shows the positive of a --no-X store_true).
CATALOG: dict[str, dict] = {
    # ---- link and rate
    "allow_cross_fs": dict(
        group="Link and rate", title="Slow down on weak signals",
        about="Switch to slower, sturdier modes when the signal is weak."),
    "robust_establish": dict(
        group="Link and rate", title="Connect on very weak paths",
        about="Retry a failed call in the most robust mode."),
    "top_rung": dict(
        group="Link and rate", title="Allow the fastest mode",
        about="6750 bps (64-QAM) on a very strong signal, on a band whose drive is calibrated."),
    "doppler": dict(
        group="Link and rate", title="Fading speed", unit="Hz", default_label="measured live",
        about="A starting guess for how fast the signal fades; the receiver measures it."),
    "max_burst": dict(
        group="Link and rate", title="Frames per transmission", unit="frames",
        about="Most frames in one transmission."),
    "max_keydowns": dict(
        group="Link and rate", title="Transmission limit", unit="transmissions",
        about="Stop after this many transmissions."),
    "no_progress_s": dict(
        group="Link and rate", title="Give up after no progress", unit="s",
        default_label="the station's budget",
        about="End a session after this long with no data through."),
    # ---- transmit
    "calibrate_drive": dict(
        group="Transmit", title="Calibrate the drive at start",
        about="Set the drive from the rig's ALC before the first contact."),
    # ---- receiver
    "t2": dict(
        group="Receiver", title="Double-rate sampling",
        about="Sample twice per symbol: better on paths with echoes."),
    "taps": dict(
        group="Receiver", title="Equalizer length", unit="taps", default_label="the rung's own",
        about="How far back the equalizer looks for echoes."),
    "known_bits": dict(
        group="Receiver", title="Use known header bits",
        about="Help weak slow-mode frames decode with the header bits both ends know."),
    "robust_dd_retry": dict(
        group="Receiver", title="Second decode on weak frames",
        about="Re-decode a failed slow-mode frame with its own channel estimate."),
    "whiten": dict(
        group="Receiver", title="Suppress a strong carrier", status="experimental",
        about="Flatten a strong carrier (a tuning tone or a birdie) before decoding."),
    # ---- turn-taking
    "turnaround": dict(
        group="Turn-taking", title="Turnaround time", unit="s", default_label="0.5 s",
        about="Pause before answering. Both ends use the larger."),
    "listen_guard": dict(
        group="Turn-taking", title="Reply patience", unit="s", default_label="1.0 s",
        about="Extra wait for a reply before taking the turn back."),
    "detected_ack": dict(
        group="Turn-taking", title="Short acknowledgements",
        about="A 0.5 s acknowledgement instead of 2 s. Agreed at connect: used only when both stations have it on."),
    # ---- channel courtesy
    "lbt": dict(
        group="Channel courtesy", title="Listen before calling",
        about="Wait for a busy frequency to clear before calling."),
    # ---- troubleshooting
    "allow_voice_mode": dict(
        group="Troubleshooting", title="Allow a voice mode",
        about="Key outside a data mode. Most rigs then send silence."),
    # ---- log notes
    "tag": dict(group="Log notes", title="Label",
                about="A note in the session log."),
    "watts": dict(group="Log notes", title="Transmit power", unit="W",
                  about="Log only; does not set power."),
    "distance_m": dict(group="Log notes", title="Path length", unit="m",
                       about="Recorded in the log only."),
}

#: Operator groups, in display order, with one line each. Titles and lines in an operator's words, not the
#: project's (fresh-eyes UI review 2026-12-08, owner GO): no "rung", "T/2" or "Doppler" on the operator view.
OPERATOR_GROUPS: list[tuple[str, str]] = [
    ("Link and rate", "How fast to send, and when to slow down."),
    ("Transmit", "How this station keys its rig."),
    ("Receiver", "Receive side only: safe to change at one end."),
    ("Turn-taking", "Handing the channel back and forth."),
    ("Channel courtesy", "Sharing the band with other stations."),
    ("Troubleshooting", "Only when something is wrong."),
    ("Log notes", "Written to the log only."),
]
BENCH_GROUP = "Bench and research"

#: Help-text markers that make a flag bench-only. A test asserts no catalogued option
#: carries one, so an unshipped flag cannot be promoted to the operator view by accident.
BENCH_MARKERS = ("NOT shipped", "bench only", "for bench A/B", "DEFAULT OFF pending")

#: Kept for the GROUPS-staleness test and dev mode: the raw grouping of every option.
GROUPS: list[tuple[str, str, list[str]]] = [
    ("Ladder and rate", "Which rungs the session may use and how it climbs and falls.",
     ["allow_cross_fs", "robust_establish", "top_rung", "doppler", "max_burst", "max_keydowns",
      "no_progress_s", "fade_hold_s", "ceiling_upshift"]),
    ("Transmit", "Drive and keying.", ["calibrate_drive"]),
    ("Receiver", "Receive-side only: safe to change at one end.",
     ["t2", "taps", "known_bits", "robust_dd_retry", "whiten", "whiten_fallback",
      "whiten_fallback_trigger", "acq_gate", "acq_gate_audit", "continuous_rx",
      "crawl_detector", "crawl_detector_scope", "anchor_slot_cap", "expected_end_decode",
      "reply_sized_search", "scheduled_end"]),
    ("Turn timing and acknowledgement", "How the two stations hand the turn over.",
     ["turnaround", "listen_guard", "detected_ack"]),
    ("Channel courtesy", "Listen before calling.", ["lbt"]),
    ("Rig control", "Hamlib details beyond the Station view.", ["rig_conf"]),
    ("Log tags", "Written into the session log only; nothing on air changes.",
     ["tag", "watts", "distance_m"]),
    ("Safety overrides", "Each one turns a bring-up check off.",
     ["allow_voice_mode"]),
]
SAFETY_GROUP = "Safety overrides"


def _station_fingerprint() -> str:
    try:
        return hashlib.sha256(STATION.read_bytes()).hexdigest()[:16]
    except OSError:
        return "missing"


def probe_failure(text: str) -> str:
    """The operator's line from a failed options probe: the exception's own message (a traceback's last line), without
    its module path. The tail of the whole traceback, shown before, cut a code line mid-way and buried the reason
    (2026-12-07: a broken options file read on the Options tab as a wall of red source code)."""
    lines = [ln.strip() for ln in (text or "").strip().splitlines() if ln.strip()]
    if not lines:
        return "options probe failed"
    last = re.sub(r"^[A-Za-z_][\w.]*(Error|Exception): ", "", lines[-1])
    return last[:300]


def load_spec(timeout: float = 120.0, use_cache: bool = True) -> list[dict]:
    """The station's options. Cached in the data dir per station-source hash."""
    fp = _station_fingerprint()
    cache = datadir.ensure() / f"station_options_{fp}.json"
    if use_cache:
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    r = subprocess.run([sys.executable, str(PROBE), "--describe"], capture_output=True,
                       text=True, timeout=timeout, cwd=str(GUI.parents[1]))
    if r.returncode != 0:
        raise RuntimeError(probe_failure(r.stderr or r.stdout))
    spec = json.loads(r.stdout.strip().splitlines()[-1])
    try:
        cache.write_text(json.dumps(spec), encoding="utf-8")
    except OSError:
        pass
    return spec


def configurable(spec: list[dict]) -> list[dict]:
    return [o for o in spec if o["dest"] not in OWNED]


def visible(spec: list[dict], dev: bool = False) -> list[dict]:
    """The options this console shows: the catalogue, plus everything else in dev mode."""
    conf = configurable(spec)
    return conf if dev else [o for o in conf if o["dest"] in CATALOG]


def grouped(spec: list[dict], dev: bool = False) -> list[tuple[str, str, list[dict]]]:
    """Operator groups from the catalogue; with ``dev`` a final "Bench and research" group
    holds every other option the station has (raw flag and help)."""
    by_dest = {o["dest"]: o for o in configurable(spec)}
    out = []
    for name, blurb in OPERATOR_GROUPS:
        opts = [by_dest[d] for d, e in CATALOG.items() if e["group"] == name and d in by_dest]
        if opts:
            out.append((name, blurb, opts))
    if dev:
        rest = [o for d, o in by_dest.items() if d not in CATALOG]
        if rest:
            out.append((BENCH_GROUP, "Not operator options: unshipped, bench-only or "
                        "diagnostic. Shown because the console runs with --dev.", rest))
    return out


def entry(o: dict) -> dict:
    """The catalogue entry, or a raw one built from the station's own help (dev only)."""
    return CATALOG.get(o["dest"]) or {"title": o["flag"], "about": o["help"], "raw": True}


# --------------------------------------------------------------------------- values
def default_value(o: dict):
    """The UI value that means "station default" for this option."""
    k = o["kind"]
    if k in ("store_true", "store_false"):
        return bool(o["default"])
    if k == "bool_optional":
        return "" if o["default"] is None else bool(o["default"])
    return "" if o["default"] is None else str(o["default"])


def is_changed(o: dict, value) -> bool:
    if value is None:
        return False
    k = o["kind"]
    if k == "bool_optional" and o["default"] is None:
        return value in ("on", "off")
    if k in ("store_true", "store_false", "bool_optional"):
        return bool(value) != bool(o["default"])
    v = str(value).strip()
    return v != "" and v != ("" if o["default"] is None else str(o["default"]))


def _negative(flag: str) -> str:
    return "--no-" + flag[2:]


def extra_argv(spec: list[dict], values: dict, dev: bool = False) -> list[str]:
    """Only the VISIBLE options changed from the station's default, as station flags. An
    option this console does not show is never emitted, so a value left over from dev mode
    cannot ride along invisibly in an operator session."""
    argv: list[str] = []
    for o in visible(spec, dev):
        v = values.get(o["dest"])
        if not is_changed(o, v):
            continue
        k, flag = o["kind"], o["flag"]
        if k == "store_true":
            argv.append(flag)
        elif k == "store_false":
            argv.append(flag)
        elif k == "bool_optional":
            on = (v == "on") if o["default"] is None else bool(v)
            argv.append(flag if on else _negative(flag))
        else:
            argv += [flag, str(v).strip()]
    return argv


def changed(spec: list[dict], values: dict, dev: bool = False) -> list[dict]:
    return [o for o in visible(spec, dev) if is_changed(o, values.get(o["dest"]))]


def validate(args: list[str], timeout: float = 120.0) -> tuple[bool, str]:
    """Parse ``args`` with the station's real parser (no run). ``(ok, error)``."""
    r = subprocess.run([sys.executable, str(PROBE), "--validate", "--role", "responder",
                        *args], capture_output=True, text=True, timeout=timeout,
                       cwd=str(GUI.parents[1]))
    if r.returncode != 0:
        return False, (r.stderr or r.stdout).strip()[-300:]
    res = json.loads(r.stdout.strip().splitlines()[-1])
    return bool(res["ok"]), str(res.get("error") or "")


def load_values() -> dict:
    v = datadir.load_state().get("station_options")
    return dict(v) if isinstance(v, dict) else {}


def save_values(values: dict) -> None:
    datadir.save_state(station_options=values)
