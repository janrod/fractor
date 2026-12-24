"""Choose the radio, get the wiring: the connection fields filled from what the radio is.

An operator picks "Icom IC-7300"; they should not then have to know it is Hamlib model 3073,
115200 baud, CI-V 0x94 and PKTUSB. Two sources, in this order:

1. **Proven on this project's bench** (:data:`PROVEN`): settings that have flown, with the
   gotchas that cost a debug session each (IC-7300 is silent below 115200; FTX-1F is 38400).
2. **Hamlib's own capability table** (``rigctl -m N --dump-caps``, no radio needed): the
   top of its serial-speed range, its CI-V default when it states one, a data mode from its
   mode list, and CAT PTT when Hamlib can key the rig.

Every filled value stays editable, and :func:`profile_for` says where each came from, so
the operator can tell a measured fact from a table default.
"""
from __future__ import annotations

from dataclasses import dataclass, field

#: Data modes in preference order (Hamlib canonical names; the IC-7300's "USB-D" is PKTUSB).
DATA_MODE_PREFERENCE = ("PKTUSB", "PKTLSB", "FM-D")

#: Radios Fractor has flown, by Hamlib model number.
PROVEN: dict[int, dict] = {
    3073: {"name": "Icom IC-7300", "rig_baud": "115200", "civaddr": "0x94",
           "set_mode": "PKTUSB", "ptt_method": "rig",
           "note": ""},
    1051: {"name": "Yaesu FTX-1F", "rig_baud": "38400", "civaddr": "",
           "set_mode": "PKTUSB", "ptt_method": "rig",
           "note": "", "min_hamlib": "4.7"},       # RIG_MODEL_FTX1 first appears in Hamlib 4.7.0
    2014: {"name": "Lab599 TX-500", "rig_baud": "", "civaddr": "", "set_mode": "",
           "ptt_method": "rig",
           "note": ""},
}


@dataclass
class Profile:
    values: dict = field(default_factory=dict)     # StationConfig field -> value
    source: dict = field(default_factory=dict)     # field -> "proven" | "hamlib" | "default"
    note: str = ""


def hamlib_version(rigctl_version: str | None) -> str:
    """"4.6.5" from ``rigctl --version``'s first line ("rigctl Hamlib 4.6.5 ..."); "" when unreadable."""
    import re  # noqa: PLC0415
    m = re.search(r"Hamlib\s+(\d+(?:\.\d+)+)", rigctl_version or "")
    return m.group(1) if m else ""


def hamlib_gap(model, models, rigctl_version: str | None = None) -> str:
    """Why the installed Hamlib cannot drive ``model``, or "" when it can or its table is unknown.

    The console offers its proven radios whatever Hamlib is installed, and a distribution's Hamlib can predate one:
    Ubuntu 26.04 ships 4.6.5, which has no FTX-1 (added in 4.7.0). Its table has a model 1051, but that is the Guohe
    Q900, so a model the console knows a minimum for is also checked against the installed version (BACKLOG A6,
    ``packaging_a6_hamlib465_gatekeeper_2026-12-14.md``)."""
    if not models:
        return ""
    try:
        n = int(model)
    except (TypeError, ValueError):
        return ""
    ver = hamlib_version(rigctl_version)
    need = (PROVEN.get(n) or {}).get("min_hamlib")
    row = next((m for m in models if int(getattr(m, "number", -1)) == n), None)
    if need and ver and _version_tuple(ver) < _version_tuple(need):
        # The number can be in an older table as another radio: 4.6.5's model 1051 is the Guohe Q900, so a table
        # check alone passed the FTX-1 there (A6, 2026-12-14).
        name = " ".join(x for x in (getattr(row, "mfg", ""), getattr(row, "model", "")) if x) if row else ""
        other = f"; its model {n} is the {name}" if name else ""
        return f"not in this Hamlib ({ver}){other}; needs Hamlib {need} or later"
    if row is not None:
        return ""
    gap = f"not in this Hamlib ({ver})" if ver else "not in this Hamlib"
    return gap + (f"; needs Hamlib {need} or later" if need else "")


def _version_tuple(v: str) -> tuple[int, ...]:
    """(4, 6, 5) from "4.6.5"; the parts that are not numbers end it."""
    out = []
    for part in str(v).split("."):
        if not part.isdigit():
            break
        out.append(int(part))
    return tuple(out)


def profile_for(model: int, caps=None) -> Profile:
    """Connection settings for Hamlib model ``model``. ``caps`` is a discovery.RigCaps."""
    p = Profile()
    proven = PROVEN.get(int(model))
    if proven:
        for k in ("rig_baud", "civaddr", "set_mode", "ptt_method"):
            p.values[k] = proven[k]
            p.source[k] = "proven"
        p.note = proven["note"]
        return p
    if caps is not None and caps.serial_max:
        p.values["rig_baud"], p.source["rig_baud"] = str(caps.serial_max), "hamlib"
    else:
        p.values["rig_baud"], p.source["rig_baud"] = "", "default"
    if caps is not None and caps.civ_default is not None:
        p.values["civaddr"], p.source["civaddr"] = hex(caps.civ_default), "hamlib"
    else:
        p.values["civaddr"], p.source["civaddr"] = "", "default"
    modes = list(getattr(caps, "modes", []) or [])
    mode = next((m for m in DATA_MODE_PREFERENCE if m in modes), "")
    p.values["set_mode"] = mode
    p.source["set_mode"] = "hamlib" if mode else "default"
    can_ptt = bool(getattr(caps, "can_set_ptt", False))
    p.values["ptt_method"] = "rig" if (caps is None or can_ptt) else "rts"
    p.source["ptt_method"] = "hamlib" if caps is not None else "default"
    if caps is not None and not mode:
        p.note = "No data mode in Hamlib: set it on the rig."
    elif caps is not None and not can_ptt:
        p.note = "No CAT PTT in Hamlib: using RTS."
    return p


def summary(cfg) -> str:
    """One line: what the station will be told about the rig."""
    m = cfg.ptt_method
    if m == "vox":
        return "VOX, no CAT"
    if m in ("serial-rts", "serial-dtr"):
        return f"{m.split('-')[1].upper()} line only (no CAT) on {cfg.ptt_port or cfg.rig_port or '—'}"
    if not cfg.rig_model:
        return "—"
    parts = [f"Hamlib {cfg.rig_model}",
             f"{cfg.rig_baud} baud" if cfg.rig_baud else "default baud",
             f"CI-V {cfg.civaddr}" if cfg.civaddr else None,
             cfg.set_mode or "rig's current mode",
             {"rig": "CAT PTT", "rts": "RTS PTT + CAT", "dtr": "DTR PTT + CAT",
              "cm108": "CM108 PTT + CAT"}.get(m, m)]
    return " · ".join(p for p in parts if p)
