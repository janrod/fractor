"""The detected ACK's P(detect) through the station's own gate, against its arrival SNR@4k (measured, `sim`).

Rows from ``scripts/run_dack_station_curve.py`` (2026-12-03, Mac mini, 40 trials a point; 0 false detections in 400
noise-only windows; 256 and 1024 chips a second run, seeds from 100000): `arq.link.DackPhy.detect` with every design
length, P(fa) 1e-3 a window over the 3 s search, the code 0.3-1.2 s into the window, the rig offset removed (the
receiver knows it: BACKLOG 2ac fixed). A simulator that
models drive (`arq.protosim` with ``drive="keyed"``) draws a detected ACK's fate here at the SNR it arrives at, where
the shipped token stand-in draws it from its route rung's FER at the path's label. Record:
`docs/bench_results/dack_drive_gap_2026-12-03.md` (and the drive-model record that carries these rows).

The channel classes are the two measured: ``awgn`` and ``ccir_moderate``. `curve_channel` maps a protosim surface
channel onto them: ``static`` is AWGN; ``good`` and ``moderate`` take the moderate rows (conservative for ``good``);
``poor`` and ``flutter`` take them too, which is OPTIMISTIC there and unmeasured. A length not in the table raises,
and so does an arrival below a row's lowest measured point (on AWGN the short lengths were never measured down to
their cliff); above a row's highest point it holds its last value, since detection only improves with SNR. Nothing
is extrapolated from a neighbour.
"""
from __future__ import annotations

import numpy as np

#: ``{channel: {chips: ((arrival dB@4k, ...), (P(detect), ...))}}``, the ``removed`` condition.
ROWS: dict[str, dict[int, tuple[tuple[float, ...], tuple[float, ...]]]] = {
    "awgn": {
        256: ((-6.0, -4.0, -2.0, 0.0, 2.0), (1.0, 1.0, 1.0, 1.0, 1.0)),
        1024: ((-11.0, -9.0, -7.0, -5.0, -3.0), (1.0, 1.0, 1.0, 1.0, 1.0)),
        4096: ((-16.0, -14.0, -12.0, -10.0, -8.0), (1.0, 1.0, 1.0, 1.0, 1.0)),
        8192: ((-21.0, -19.0, -17.0, -15.0, -13.0), (38 / 40, 1.0, 1.0, 1.0, 1.0)),
        24576: ((-26.0, -24.0, -22.0, -20.0, -18.0), (8 / 40, 39 / 40, 1.0, 1.0, 1.0)),
    },
    "ccir_moderate": {
        256: ((-6.0, -4.0, -2.0, 0.0, 2.0), (34 / 40, 37 / 40, 38 / 40, 1.0, 1.0)),
        1024: ((-11.0, -9.0, -7.0, -5.0, -3.0), (32 / 40, 39 / 40, 1.0, 1.0, 1.0)),
        4096: ((-16.0, -14.0, -12.0, -10.0, -8.0), (34 / 40, 38 / 40, 1.0, 1.0, 1.0)),
        8192: ((-21.0, -19.0, -17.0, -15.0, -13.0), (14 / 40, 32 / 40, 37 / 40, 39 / 40, 1.0)),
        24576: ((-26.0, -24.0, -22.0, -20.0, -18.0), (1 / 40, 5 / 40, 31 / 40, 39 / 40, 1.0)),
    },
}


def curve_channel(surface_channel: str) -> str:
    """The measured class a protosim surface channel draws from (module docstring)."""
    return "awgn" if surface_channel == "static" else "ccir_moderate"


def p_detect(chips: int, arrival_db: float, channel: str) -> float:
    """P(detect) for a ``chips``-long code arriving at ``arrival_db``: linear between measured points, the last held
    above the row, and a ValueError below its lowest point (no extrapolation into what was not measured)."""
    rows = ROWS[channel]
    if int(chips) not in rows:
        raise KeyError(f"no measured station-gate row for {chips} chips on {channel}; measure it with "
                       f"scripts/run_dack_station_curve.py --lengths {chips}")
    grid, p = rows[int(chips)]
    if float(arrival_db) < grid[0] - 1e-9:
        raise ValueError(f"{chips} chips on {channel}: {arrival_db:+.1f} dB@4k is below the lowest measured point "
                         f"({grid[0]:+.1f}); measure lower with scripts/run_dack_station_curve.py")
    return float(np.clip(np.interp(float(arrival_db), grid, p), 0.0, 1.0))
