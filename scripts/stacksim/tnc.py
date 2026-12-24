#!/usr/bin/env python3
"""Run the TNC (`scripts/stations/fractor_tnc.py --radio`), unmodified, on the stack-sim medium. `stack-sim`.

The same two substitutions at the operating-system boundary as `scripts/stacksim/station.py`, which this loads for
them: `sounddevice` is :mod:`stacksim.netsd`, and the rig is Hamlib's Dummy through the station's own `HamlibRig`,
tuned to ``STACKSIM_DIAL`` once rigctld is up, its PTT reported to the medium. Then the TNC's own `main` runs, and its
radio engine builds sessions with the station's code as on a real rig.

    STACKSIM_MEDIUM=127.0.0.1:8765 STACKSIM_NAME=A python scripts/stacksim/tnc.py --radio --port 8300 -- \\
        --audio-device 0,1 --rig-model 1 --rig-port /dev/null --set-mode PKTUSB --tx-peak 0.066
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("stacksim_station_shim", _HERE / "station.py")
_shim = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_shim)               # installs netsd as `sounddevice` and the rig hooks; runs no station

import fractor_tnc  # noqa: E402  (scripts/stations is on sys.path, put there by the shim)

if __name__ == "__main__":
    raise SystemExit(fractor_tnc.main(sys.argv[1:]))
