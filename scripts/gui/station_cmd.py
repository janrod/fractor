"""The operator UI's station command line — the station's defaults, and only the flags an
operator owns.

`prd_alpha_operator_ui_and_installer.md` §1.2 and falsifier F7. The engineering cockpit
mirrors ten CLI flags one for one and has drifted from them: its "T/2 rx" checkbox can only
*add* ``--t2``, while the station's ``--t2`` defaults ON, so unchecking it changes nothing.
The operator view avoids the class rather than fixing instances of it. Its own vocabulary,
``OPERATOR_FLAGS``, is identity, wiring and payload. Every other station option comes from the
Options tab (`station_options.py`), which reads the option list from the station's own parser
and emits only what the operator CHANGED — so with nothing changed, every receiver and
protocol default is whatever the station ships (falsifier F7).
"""
from __future__ import annotations

import sys
from pathlib import Path

from config_store import StationConfig
from radio.inbox import MESSAGE_FILE_MAX_BYTES
from radio.station_id import NoCallsignError, normalise_callsign

REPO = Path(__file__).resolve().parents[2]
TNC = REPO / "scripts" / "stations" / "fractor_tnc.py"
#: VARA's command port, which Pat's `varahf` transport dials by default (data port = +1).
TNC_PORT = 8300
#: The station's local API (station_api.DEFAULT_PORT): the operator console's band display subscribes to it.
STATION_API_PORT = 8310

#: Every flag the operator UI may emit. Identity, wiring, payload, logging — nothing else.
OPERATOR_FLAGS = frozenset({
    "--role", "--callsign", "--log", "--message", "--message-file", "--target", "--inbox",
    "--session-id", "--serve", "--api-port", "--drive-table",
    "--audio-device", "--auto-audio",
    "--vox", "--ptt-rts", "--ptt-dtr",
    "--rig-model", "--rig-port", "--rig-baud", "--ptt-type", "--ptt-port", "--civaddr",
    "--set-mode", "--tx-peak",
})

#: The largest payload one contact sends: the station's own `--message-file` bound (200 kB, the
#: largest transfer proven two-way on the bench, `radio.inbox.MESSAGE_FILE_MAX_BYTES`).
MAX_PAYLOAD_BYTES = MESSAGE_FILE_MAX_BYTES

class PayloadError(ValueError):
    pass


def check_payload(data: bytes) -> bytes:
    """A payload the station will take with ``--message-file``: non-empty, at most
    :data:`MAX_PAYLOAD_BYTES`. Any bytes: the file path carries binary, so nothing is refused for
    being binary (revision 1's text-only rule went with ``--message``)."""
    if not data:
        raise PayloadError("nothing to send")
    if len(data) > MAX_PAYLOAD_BYTES:
        raise PayloadError(f"{len(data):,} bytes is over the {MAX_PAYLOAD_BYTES:,}-byte limit for one "
                           "contact (the largest transfer proven on the bench)")
    return data


def check_target(call: str) -> str:
    """The partner's callsign for the addressed CONNECT (`--target`), validated by the station's own
    rule (`radio.station_id.normalise_callsign`); "" calls anyone listening on the session id."""
    if not (call or "").strip():
        return ""
    try:
        return normalise_callsign(call)
    except NoCallsignError as e:
        raise PayloadError(f"partner callsign: {e}") from None


def wiring_argv(cfg: StationConfig) -> list[str]:
    """The rig, PTT, audio and drive flags from the Station view."""
    argv: list[str] = []
    if cfg.audio_device.strip():
        argv += ["--audio-device", cfg.audio_device.strip()]
    else:
        argv += ["--auto-audio"]

    m = cfg.ptt_method or "rig"
    if m == "vox":
        argv += ["--vox"]
    elif m in ("serial-rts", "serial-dtr"):
        argv += [f"--ptt-{m.split('-')[1]}", (cfg.ptt_port or cfg.rig_port).strip()]
    else:
        argv += ["--rig-model", cfg.rig_model.strip(), "--rig-port", cfg.rig_port.strip(),
                 "--ptt-type", m]
        if cfg.rig_baud.strip():
            argv += ["--rig-baud", cfg.rig_baud.strip()]
        if cfg.ptt_port.strip():
            argv += ["--ptt-port", cfg.ptt_port.strip()]
        if cfg.civaddr.strip():
            argv += ["--civaddr", cfg.civaddr.strip()]
        if cfg.set_mode.strip():
            argv += ["--set-mode", cfg.set_mode.strip()]
    if cfg.tx_peak.strip():
        argv += ["--tx-peak", cfg.tx_peak.strip()]
    return argv


def daemon_argv(cfg: StationConfig, *, log_path: Path, inbox_dir: Path, drive_table: Path,
                answering: bool, port: int = TNC_PORT, api_port: int = STATION_API_PORT,
                python: str | None = None, extra: list[str] | None = None, console: bool = False) -> list[str]:
    """The always-on station (owner 2026-12-06, the WSJT-X model): the TNC daemon (`fractor_tnc.py --radio`) started
    with the UI, its API on ``api_port`` for the console, its VARA ports for Pat, received mail filed in ``inbox_dir``,
    the drive from ``drive_table`` (calibrated once per band, no runtime ramp), answering calls from the start when
    ``answering``. The station flags after ``--`` are the operator's wiring and options, as for every station."""
    extra = list(extra or [])
    clash = sorted({a for a in extra if a.startswith("--")} & OPERATOR_FLAGS)
    if clash:
        raise ValueError(f"station options may not set {', '.join(clash)}")
    own = [python or sys.executable, str(TNC), "--radio", "--port", str(int(port)), "--host", "127.0.0.1",
           "--api-port", str(int(api_port)), "--inbox", str(inbox_dir)] + (["--listen"] if answering else []) \
        + (["--console"] if console else [])     # answer only while a console is attached (option C, 2026-12-11)
    return (own + ["--", "--callsign", cfg.callsign.strip(), "--log", str(log_path),
                   "--drive-table", str(drive_table)] + wiring_argv(cfg) + extra)


def config_problems(cfg: StationConfig) -> list[str]:
    """What stops the UI from even building a command line (distinct from the station's
    interlocks, which judge the dial and are shown on the readiness panel)."""
    p = []
    if not cfg.callsign.strip():
        p.append("no callsign (Station → Identity)")
    if not cfg.antenna.strip():
        p.append("no antenna declared (Station → Antenna)")
    m = cfg.ptt_method or "rig"
    if m != "vox" and not (cfg.rig_port.strip() or cfg.ptt_port.strip()):
        p.append("no rig/PTT port (Station → Rig)")
    if m not in ("vox", "serial-rts", "serial-dtr") and not cfg.rig_model.strip():
        p.append("no Hamlib rig model (Station → Rig)")
    return p
