"""Numerical smoke tests for the WS5.1 delay-spread bench (scripts/run_delay_spread_bench.py).

These are *smoke* checks, not the measurement (the measurement is the JSON the script emits):
they assert the harness measures the right thing and the physics is oriented correctly on a
handful of seeds — a rung decodes at 2 ms / high SNR, the pre-FEC BER worsens monotonically as
delay spread grows (the cliff), the flown geometry claim matches the ladder, and the JSON
round-trips. Kept small (few seeds, one/two rungs) so the suite stays fast; BLAS pinning is the
script's job (it sets the env before importing numpy).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from arq.rate_control import DEFAULT_LADDER
from scripts.run_delay_spread_bench import (
    COHERENT_RUNGS,
    DELAY_PROFILES,
    DeployableRung,
    main,
    pre_fec_ber,
    sweep_point,
)


def test_flown_geometry_is_n_taps_6_on_every_coherent_rung():
    """The bench's premise: all coherent rungs pin n_taps=6 (the geometry claim in WS5)."""
    for i in COHERENT_RUNGS:
        cfg = DEFAULT_LADDER[i].turbo_config
        assert cfg is not None
        assert cfg.n_taps == 6, f"rung {i} flies n_taps={cfg.n_taps}, expected 6"


def test_pilot_run_caps_the_tap_budget_at_2L_minus_1():
    """The LS 2L-1 pilot-run limit: pilot_len=20 rungs widen to L=10, pilot_len=12 cap at L=6.

    This is the bound WS5.2 must respect — a wider equalizer than the pilot run supports needs
    a dense-pilot *frame* redesign, not just a receiver switch.
    """
    for i in COHERENT_RUNGS:
        cfg = DEFAULT_LADDER[i].turbo_config
        rung = DeployableRung(i)
        assert rung.max_n_taps == (cfg.pilot_len + 1) // 2
        # A request past the cap is silently clamped (and flagged), never underdetermined.
        wide = DeployableRung(i, n_taps=99)
        assert wide.n_taps == rung.max_n_taps
        assert wide.n_taps_capped


def test_n_taps_override_is_receiver_only_and_leaves_the_wire_unchanged():
    """Widening the receiver n_taps must not change the transmitted stream (RungLink precedent)."""
    msg = np.zeros(DeployableRung(12).k, dtype=int)
    a6 = DeployableRung(12, n_taps=6).transmit(msg)
    a10 = DeployableRung(12, n_taps=10).transmit(msg)
    assert a6.shape == a10.shape
    np.testing.assert_allclose(a6, a10, atol=1e-9)


def test_rung_decodes_at_2ms_high_snr():
    """The deployable BPSK rung delivers a majority of 2 ms frames at high SNR.

    Not all: the 2-path equal-power Watterson channel produces deep fades and, because a
    ~1.7 s frame is quasi-static against 1 Hz Doppler, a fraction of seeds land in a null and
    fail regardless of SNR — the outage floor the bench documents. So the check is "the rung
    fundamentally works at 2 ms" (clear majority delivered, low pre-FEC BER), not "every seed".
    """
    rung = DeployableRung(3)  # BPSK, the most robust coherent rung
    r = sweep_point(rung, "watterson_2ms_1hz", 20.0, seeds=16, base_seed=1)
    assert r["delivered"] >= 9, r  # majority over the fading-outage floor
    assert r["pre_fec_ber_mean"] is not None
    assert r["pre_fec_ber_mean"] < 0.2, r  # 2 ms is inside the tap support


def test_cliff_is_monotone_in_delay_at_fixed_snr():
    """Pre-FEC BER worsens (or holds) as delay spread grows 2 -> 8.8 ms — the cliff's direction.

    Measured on BPSK at a mid SNR where 2 ms is comfortable and 8.8 ms is past the tap support.
    Monotone in the *mean* over a small seed batch; the bench proper uses >=50.
    """
    rung = DeployableRung(3)
    bers = []
    for prof in ("watterson_2ms_1hz", "watterson_4ms_1hz", "watterson_8p8ms_1hz"):
        r = sweep_point(rung, prof, 14.0, seeds=10, base_seed=7)
        bers.append(r["pre_fec_ber_mean"])
    assert all(b is not None for b in bers)
    # 8.8 ms must be at least as hard as 2 ms; allow a tiny slack for seed noise on 4 ms.
    assert bers[2] >= bers[0] - 1e-6, bers
    assert bers[2] >= bers[1] - 0.05, bers


def test_pre_fec_ber_convention_and_punctured_kept_positions():
    """LLR<0 => bit1: an all-negative LLR against an all-zero codeword is BER 1; kept-idx honoured."""
    class R:
        channel_llr = np.array([-1.0, -1.0, 1.0, 1.0])

    cw = np.array([0, 0, 0, 0])
    assert pre_fec_ber(R(), cw, None) == pytest.approx(0.5)
    # kept positions {0,1}: both negative -> hard 1 -> both wrong -> BER 1.0
    assert pre_fec_ber(R(), cw, np.array([0, 1])) == pytest.approx(1.0)
    # None LLR (acquisition miss) -> None
    class R2:
        channel_llr = None

    assert pre_fec_ber(R2(), cw, None) is None


def test_json_round_trips(tmp_path: Path):
    """The script writes a JSON the WS5.2 gate can load; a tiny run round-trips."""
    out = tmp_path / "ds.json"
    rc = main([
        "--rungs", "3", "--profiles", "watterson_2ms_1hz", "--snrs", "18",
        "--seeds", "3", "--out", str(out),
    ])
    assert rc == 0
    data = json.loads(out.read_text())
    assert data["evidence_class"] == "sim"
    assert data["flown_n_taps"] == 6
    assert data["rows"]
    row = data["rows"][0]
    for key in ("rung", "delay_ms", "snr4k_db", "fer", "pre_fec_ber_mean", "n_taps"):
        assert key in row
    assert set(DELAY_PROFILES) >= {"watterson_2ms_1hz", "watterson_4ms_1hz", "watterson_8p8ms_1hz"}
