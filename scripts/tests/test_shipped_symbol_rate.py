#!/usr/bin/env python3
"""Every harness that names a symbol rate is enumerated here, with a verdict.

The narrowing to 2000 Bd (2026-09-21, `docs/reference/decision_occupied_bandwidth_2026-09-21.md`)
left **eighteen** harnesses under `scripts/` with `2400.0` written by hand, and a symbol
rate is never a detail in a sweep: it sets the Es/N0 → SNR@4k conversion, so it *is* the
x-axis of any FER curve, and it sets the Watterson channel's sample rate and the bps each
candidate is ranked on. A surface emitted at 2400 is **0.79 dB pessimistic** for the
waveform this project transmits.

Two of those eighteen were live defects rather than stale reproductions:

* `run_goodput_selection_campaign.py` generates `arq/fer_surface.py`, the table rate
  control selects on.
* `extract_sounding_channel.py` builds a **reference transmitter** and correlates real
  recordings against it, so a stale rate there does not bias a number — it fails to align
  at all, and every channel parameter taken from a real capture is then wrong.

This test is the guard that stops a nineteenth appearing silently, in the shape the
coherent FER surface lacked for twelve orphan keys and the crawl surface has always had:
an exact set-equality check with a verdict per row. Adding a harness that names a symbol
rate turns this red until its row is written.

`FOLLOWS` must equal `modem.passband.SHIPPED_SYMBOL_RATE`. `PINNED` must stay at the
retired 2400.0 **and say why**, because flipping one silently invalidates the published
result it reproduces.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[1]

#: Names a module-level constant is allowed to use for a symbol rate.
RATE_NAMES = ("SYMBOL_RATE", "SR", "CHIP_RATE")

#: Harnesses that feed a shipped artefact, so they must track what we transmit.
FOLLOWS: dict[str, str] = {
    "run_goodput_selection_campaign.py":
        "generates arq/fer_surface.py — the table rate control selects on",
    "run_surface_through_chain.py":
        "generates arq/fer_surface_chain.py and fer_surface_chain_aligned.py — the honest-pricing columns",
    "run_g1_long_codeword.py":
        "measures lever (b) of the G1 path against FER_SURFACE_BASEBAND's convention (BACKLOG N4)",
    "extract_sounding_channel.py":
        "builds the reference transmitter that real recordings are correlated against",
    "run_highrate_wide_rungs.py":
        "measures the wide-16qam-r45/r56/r78 surface keys, whose reopening condition is "
        "a re-measure through the station chain",
    "run_rolloff_sweep.py":
        "already read PassbandModem().symbol_rate rather than writing a number",
    "run_highrate_ldpc_validation.py":
        "the purpose-built QC-LDPC validation. Moved PINNED -> FOLLOWS 2026-09-23: it was "
        "re-measured at the shipped 2000 Bd and RESULTS.md's 'Speed - the coherent ceiling' "
        "section restated from the re-run (4629/5838/6568 where it held 5554/7005/7881), so "
        "it no longer reproduces a 2400 Bd result",
    "run_midladder_rungs.py":
        "the mid-ladder family is designed AT the shipped rate (CHIP_RATE)",
    "run_ladder_audit.py":
        "audits every rung's occupied bandwidth and Shannon efficiency off the emitted "
        "waveform, so its geometry must be the one we transmit",
    "run_sync_loss_ladder.py":
        "the genie-receiver ladder diagnoses the mid-ladder family, so it must run at "
        "the same chip rate that family is designed at or its rows are not comparable",
    "run_shipped_genie_ladder.py":
        "runs that same genie ladder on the SHIPPED coherent rungs through "
        "arq.phy.RungLink, so its no-passband control must apply its fade at the rate "
        "those rungs transmit at",
    "run_chase_burst_shape.py":
        "the D4 prior (prd_pedestal_2026-09-21 §D4) measures the SHIPPED coherent anchor "
        "through arq.phy.RungLink, so its delivered-byte arms must run at the rate that "
        "anchor transmits at",
    "run_d1_bracket_repricing.py":
        "the D1 gate's measurement (prd_pedestal_2026-09-21 §D1): the keying bracket it "
        "charges ends in an RRC runout of 2*span*sps/fs, which IS a function of the symbol "
        "rate — the constant it replaced was 0.40833 s, the sps-20 (2400 Bd) value",
    "run_cfo_wrap_margin.py":
        "the wrap-resolver instrument reads the same receiver at the same geometry, and "
        "its alias step is fs/(ls*sps) — a different chip rate is a different step",
    "run_timing_under_fading.py":
        "the timing instrument reads the same receiver at the same geometry, and its "
        "error axis is CHIPS — a different chip rate is a different chip",
    "run_midladder_split_acq.py":
        "the WS-P mid-ladder family's kill gate is a bps-against-Shannon comparison in the "
        "bandwidth the 2000 Bd narrowing bought, and its −26 dB budget is that geometry's",
    "run_differential_rungs.py":
        "the differential mid-ladder family is designed AT the shipped rate (CHIP_RATE), "
        "and its kill gate is a bps-against-Shannon comparison the rate sets",
}

#: Harnesses that reproduce a published result measured at 2400 Bd. Flipping one does not
#: improve it — it stops the published number reproducing. Re-measure deliberately, move
#: the row, and restate the result with its new operating point.
PINNED: dict[str, str] = {
    "run_breakpoint_sweep.py": "Phase 2 go/no-go breakpoint curve",
    "run_ceiling_fading_validation.py": "the speed-ceiling result in RESULTS.md",
    "run_chase_64qam.py": "the Chase two-look measurement",
    "run_csi_wall_diagnosis.py": "the CSI-wall diagnosis",
    "run_delay_spread_bench.py": "WS5.1/5.2 delay-spread isolation (results/*.json)",
    "run_doppler_validation.py": "the Doppler estimator validation",
    "run_equalizer_geometry_sweep.py": "the lean/safe equalizer-geometry finding",
    "run_fading_turbo_validation.py": "the fading turbo validation curve",
    "run_fast_fading_diagnosis.py": "fast_fade_ws5.md",
    "run_frac_spaced_qam.py": "frac_spaced_station.md, the T/2 owner gate's evidence",
    "run_measured_vs_gaussian.py": "measured_vs_gaussian_2026-09-19.md",
    "run_monkey_sweep.py": "the monkey sweep corpus",
    "run_outage_diagnosis.py": "the rung-3 fading-outage diagnosis",
    "run_qam_ladder.py": "the QAM ladder curve in RESULTS.md",
}

RETIRED_RATE = 2400.0


def _declared_rates(path: Path) -> dict[str, ast.expr]:
    """Module-level `NAME = <expr>` assignments whose name looks like a symbol rate.

    Parsed rather than imported: importing every harness would run their module-level
    BLAS pinning and pull in hardware-guarded dependencies, and this test must be able to
    see a file that does not import cleanly.
    """
    tree = ast.parse(path.read_text())
    out: dict[str, ast.expr] = {}
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for t in targets:
            # `SR, REF, DELAY = 2400.0, 4000.0, 8.8e-3` — take the matching element.
            if isinstance(t, ast.Tuple) and isinstance(node.value, ast.Tuple):
                for name_node, val in zip(t.elts, node.value.elts):
                    if isinstance(name_node, ast.Name) and name_node.id in RATE_NAMES:
                        out[name_node.id] = val
            elif isinstance(t, ast.Name) and t.id in RATE_NAMES and node.value is not None:
                out[t.id] = node.value
    return out


def _harnesses_naming_a_rate() -> dict[str, dict[str, ast.expr]]:
    found = {}
    for path in sorted(SCRIPTS.glob("*.py")):
        rates = _declared_rates(path)
        if rates:
            found[path.name] = rates
    return found


def test_every_harness_naming_a_symbol_rate_has_a_verdict():
    """The set-equality guard. A new harness turns this red until its row is written."""
    found = set(_harnesses_naming_a_rate())
    registered = set(FOLLOWS) | set(PINNED)
    unregistered = found - registered
    assert not unregistered, (
        "these harnesses declare a symbol rate but have no row in this file — add each to "
        f"FOLLOWS (it feeds a shipped artefact) or PINNED (it reproduces a 2400 Bd result): "
        f"{sorted(unregistered)}"
    )
    stale = registered - found
    assert not stale, f"rows for harnesses that no longer declare a rate: {sorted(stale)}"


@pytest.mark.parametrize("name", sorted(FOLLOWS))
def test_a_following_harness_tracks_the_shipped_rate(name):
    """It must reference the constant, not re-state the number — that is how it drifted."""
    rates = _harnesses_naming_a_rate()[name]
    src = {n: ast.unparse(v) for n, v in rates.items()}
    assert any("SHIPPED_SYMBOL_RATE" in s or "PassbandModem" in s for s in src.values()), (
        f"{name} feeds a shipped artefact ({FOLLOWS[name]}) but writes its symbol rate as a "
        f"literal: {src}. Import modem.passband.SHIPPED_SYMBOL_RATE instead."
    )


@pytest.mark.parametrize("name", sorted(PINNED))
def test_a_pinned_harness_stays_at_the_retired_rate(name):
    """Pinned means pinned: it reproduces a number measured at 2400 Bd."""
    rates = _harnesses_naming_a_rate()[name]
    values = [v.value for v in rates.values() if isinstance(v, ast.Constant)]
    assert RETIRED_RATE in values, (
        f"{name} is registered as reproducing a 2400 Bd result ({PINNED[name]}) but no "
        f"longer declares {RETIRED_RATE}. If it was re-measured deliberately, move its row "
        f"to FOLLOWS and restate the published result with its new operating point."
    )


def test_the_shipped_rate_is_the_one_the_modem_transmits():
    """The constant and the emitter must assert against each other, not agree by habit."""
    from modem.passband import PassbandModem

    assert PassbandModem().symbol_rate == SHIPPED_SYMBOL_RATE == 2000.0
