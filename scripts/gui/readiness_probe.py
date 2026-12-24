#!/usr/bin/env python
"""Ask the STATION'S OWN code whether it would key on a given dial — and print the answer as JSON.

`prd_alpha_operator_ui_and_installer.md` §4.2 S4 / §4.4: the readiness panel shows the
station's verdicts *before* Start, and must never re-implement them. Until the station grows
a `--preflight-only` mode, this probe is how: it imports the exact functions the station calls
at bring-up and runs them on the dial the rig read back —

* callsign  -> ``radio.station_id.normalise_callsign`` (the station refuses N0CALL with it)
* antenna   -> ``radio.antenna.check_antenna`` (the interlock, owner gate 2026-09-28)
* band plan -> ``station_v0_03._band_plan_problem`` (``check_transmit`` with the station's
               own STATION_OBW_HZ / STATION_EMISSION_SPAN_HZ, not a copy of them), under the
               jurisdiction and licence class the station will be given (revision 2: the probe
               used to judge every dial by the all-five-plans default, so a US operator saw red
               where the station would key, falsifier F3)
* data mode -> ``radio.hardware.is_data_mode`` (the rig preflight's own test)

It runs in a subprocess because importing the station drags numpy and the whole PHY, and the
UI process is deliberately import-light (`procs.py`). It performs no I/O to any rig or sound
card: the dial and mode are inputs, read back by the caller over CAT.

    python scripts/gui/readiness_probe.py --dial 21090000 --mode PKTUSB \
        --callsign JA1XYZ --antenna 15m [--set-mode PKTUSB] [--jurisdiction US --licence-class general]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"


def _station_module():
    spec = importlib.util.spec_from_file_location("_fractor_station_for_probe", STATION)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def verdicts(dial_hz: float | None, mode: str | None, callsign: str | None,
             antenna: str | None, set_mode: str | None = None,
             jurisdiction: str | None = None, licence_class: str | None = None) -> dict:
    sys.path.insert(0, str(REPO))
    from radio.antenna import check_antenna  # noqa: PLC0415
    from radio.hardware import is_data_mode  # noqa: PLC0415
    from radio.station_id import NoCallsignError, normalise_callsign  # noqa: PLC0415

    out: dict = {}
    try:
        out["callsign"] = {"ok": True, "text": normalise_callsign(callsign)}
    except NoCallsignError as e:
        out["callsign"] = {"ok": False, "text": str(e)}

    if dial_hz is None:
        out["antenna"] = {"ok": False, "text": "No dial read back"}
        out["band_plan"] = {"ok": False, "text": "No dial read back (Probe CAT)"}
    else:
        # Pass the setting explicitly (check_antenna reads the environment only when given
        # None), so the probe judges the configuration on screen, not an inherited variable.
        probs = check_antenna(float(dial_hz), antenna or "")
        out["antenna"] = {"ok": not probs,
                          "text": "; ".join(probs) if probs else f"{antenna}"}
        station = _station_module()
        # The same call `_preflight_block` makes: `jurisdiction or None`, the licence class as given.
        bp = station._band_plan_problem(float(dial_hz), (jurisdiction or "").strip() or None,
                                        (licence_class or "").strip() or None)
        plan = (jurisdiction or "").strip().upper() or "every plan"
        out["band_plan"] = {"ok": bp is None,
                            "text": bp or f"{float(dial_hz) / 1e6:.4f} MHz, data OK ({plan})"}

    if mode and is_data_mode(mode):
        out["data_mode"] = {"ok": True, "text": f"{mode}"}
    elif set_mode and is_data_mode(set_mode):
        out["data_mode"] = {"ok": True,
                            "text": f"{mode or '?'}, set to {set_mode} at start"}
    else:
        out["data_mode"] = {"ok": False,
                            "text": f"{mode or 'No mode'}: not a data mode"}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dial", type=float, default=None)
    ap.add_argument("--mode", default=None)
    ap.add_argument("--callsign", default=None)
    ap.add_argument("--antenna", default=None)
    ap.add_argument("--set-mode", default=None)
    ap.add_argument("--jurisdiction", default=None)
    ap.add_argument("--licence-class", default=None)
    a = ap.parse_args(argv)
    print(json.dumps(verdicts(a.dial, a.mode, a.callsign, a.antenna, a.set_mode,
                              a.jurisdiction, a.licence_class)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
