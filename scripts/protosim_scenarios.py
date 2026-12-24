"""The standing protosim scenario matrix the session A/Bs share (`sim`).

The default scenarios on the faithful channel (``fer_source = "chain"``, burst 16) plus static paths on both regimes with
a KNOWN Doppler (only then does the selector price FER curves and meet goodput crossovers), payloads 3 kB and 20 kB.
Moved here 2026-12-07 from `run_smoothing_protosim.py`, deleted with the smoothing it measured (BACKLOG T2).
"""
from __future__ import annotations

from dataclasses import replace


def scenarios():
    from arq import protosim as ps
    out = [replace(s, fer_source="chain", max_burst=16) for s in ps.default_scenarios()]
    for ch, dop, snrs in (("good", 0.1, (4.0, 6.0, 8.0, 10.0, 14.0, 18.0, 22.0)),
                          ("moderate", 0.5, (2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0))):
        for n in snrs:
            for pb in (3000, 20000):
                out.append(replace(ps.Scenario.static(f"{ch}{n:+.0f}-{pb}B", n, payload_bytes=pb),
                                   surface_channel=ch, doppler=dop, fer_source="chain", max_burst=16))
    return out
