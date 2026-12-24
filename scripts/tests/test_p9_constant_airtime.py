"""Guards on the constant-airtime P9 harness — the claims every FER number in it rests on.

``docs/bench_results/p9_constant_airtime_2026-09-28.md`` compares (order, repetition, block,
code) arms at a HELD key-down airtime behind the shipped acquisition preamble. Each of those
holds is a property of the arm table and the builder, not of the measurement, so they are
asserted here rather than printed:

* every arm in a family keys the same airtime (to one payload symbol), and every arm is inside
  the 64 s robust cap — otherwise an "order" difference is an airtime difference, the exact
  confound P9's own row records having fallen into;
* every payload comb keys at exactly 1/T and is orthogonal and inside Nyquist — halving the
  baud without moving the spacing was the second discarded measurement;
* the L192 arms fly the ionosphere-validated preamble sample for sample;
* the calibration arms ARE the shipped rungs, byte for byte (F0 is a gate on *those*);
* the LDPC payload round-trips through the split-baud chain;
* the bisection resolves to 0.5 dB under a contiguous-pass rule and never reads a lucky deep
  point below a failing one as a floor.

Evidence class: none — geometry and logic assertions, not measurements.
"""

from __future__ import annotations

import sys
from pathlib import Path

from dataclasses import replace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_p9_constant_airtime import (  # noqa: E402
    ARMS, CAL_ARMS, FAMILIES, GATE_FER, MAX_DB, MIN_DB, STEP_DB, Arm, build, ebn0_db,
    LEGACY_R18_PAYLOAD, floor_of, next_point,
)

from arq.phy import MAX_ROBUST_FRAME_AIRTIME_S  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from modem.split_baud import SplitBaudLink, rung_config  # noqa: E402

GRID_ARMS = [a for a in ARMS if a.exact_rung is None]


@pytest.mark.parametrize("arm", GRID_ARMS, ids=[a.key for a in GRID_ARMS])
def test_payload_comb_is_at_1_over_T_orthogonal_and_inside_nyquist(arm: Arm):
    link = build(arm)
    fsk = link.fsk
    assert fsk.m == arm.m
    assert fsk.sps == arm.sps
    assert abs(fsk.tone_spacing / fsk.effective_baud - 1.0) < 1e-9
    gram = np.abs(fsk._tones @ fsk._tones.conj().T) / fsk.sps
    assert np.abs(gram - np.eye(fsk.m)).max() < 1e-9
    assert fsk.tone_hz[-1] < link.cfg.fs / 2
    # phase-continuous: every tone completes whole cycles per symbol
    cycles = fsk.tone_hz * fsk.sps / link.cfg.fs
    assert np.allclose(cycles, np.round(cycles), atol=1e-6)


@pytest.mark.parametrize("arm", [a for a in GRID_ARMS if a.preamble_len == 192],
                         ids=[a.key for a in GRID_ARMS if a.preamble_len == 192])
def test_l192_arms_fly_the_shipped_preamble_sample_for_sample(arm: Arm):
    # The family's L192 preamble -- what P9 swept behind. Rung 6 itself keys L384 since the
    # owner gate of 2026-09-28, so the reference pins the preamble P9 measured.
    ref = SplitBaudLink(replace(rung_config(6, message_len=96, fs=4000.0), preamble_len=192))
    link = build(arm)
    assert link.effective_pre_baud == ref.effective_pre_baud
    assert link._pre_fsk.m == 2 and link._pre_fsk.tone_spacing == 120.0
    assert np.array_equal(link.pattern, ref.pattern)
    assert link.preamble_samples == ref.preamble_samples
    assert np.allclose(link._pre_tones, ref._pre_tones, atol=1e-12)
    assert link.acq_timing_grid_drift_samples == 0


def test_every_arm_is_inside_the_robust_cap_and_families_hold_their_airtime():
    # Rung 6's key-down AS P9 MEASURED IT (L192, 45.804 s); it keys L384 since 2026-09-28.
    # Its payload too is the pre-re-point one (rung 6 flies P9's m=8 arm since 2026-10-02).
    r18 = build(CAL_ARMS[1]).total_airtime_s
    for fam, arms in FAMILIES.items():
        for a in arms:
            air = build(a).total_airtime_s
            assert air <= MAX_ROBUST_FRAME_AIRTIME_S, (a.key, air)
            if "r18air" in a.key:
                # rung 6's own key-down. `sps = floor(payload_s*fs/n_symbols)` loses at most
                # n_symbols samples (<= 0.31 s here, <= 0.03 dB of energy per bit).
                assert abs(air - r18) <= max(a.sps, a.n_symbols) / 4000.0 + 1e-9, (a.key, air, r18)
                assert abs(air - r18) <= 0.35, (a.key, air, r18)
            elif "cap" in a.key:
                assert 62.9 <= air <= MAX_ROBUST_FRAME_AIRTIME_S, (a.key, air)


def test_calibration_arms_are_the_shipped_rungs_byte_for_byte():
    for a, rung in ((CAL_ARMS[0], 7), (CAL_ARMS[1], 6)):
        link = build(a)
        # The rung as P9 measured it: its L192 preamble (rung 6 keys L384 since 2026-09-28).
        ref = SplitBaudLink(replace(rung_config(rung, message_len=a.k, fs=4000.0),
                                    preamble_len=192,
                                    **(LEGACY_R18_PAYLOAD if rung == 6 else {})))
        msg = np.random.default_rng(3).integers(0, 2, a.k)
        assert np.array_equal(link.transmit(msg), ref.transmit(msg))
        assert abs(link.total_airtime_s - ref.total_airtime_s) < 5e-3
        if rung == 7:
            assert abs(link.total_airtime_s - DEFAULT_LADDER[rung].frame_airtime_s) < 5e-3


def test_ebn0_reproduces_the_published_rung_efficiencies():
    """`deep_mary_rungs_2026-09-22.md`: rung 6 11.94 dB at -20, rung 7 7.50 dB at -11."""
    r18 = build(CAL_ARMS[1])
    r19 = build(CAL_ARMS[0])
    assert abs(ebn0_db(96, r18.payload_samples / 4000.0, -20.0) - 11.94) < 0.05
    assert abs(ebn0_db(972, r19.payload_samples / 4000.0, -11.0) - 7.50) < 0.05


def test_payload_bytes_follow_the_frame_layer():
    """Frame v7: an 88-bit DATA header and the CRC, and the compact frame's 5 bytes on exactly k = 96 (the
    study ran under v4's 72-bit header, 1 byte at k = 96; its record keeps those numbers)."""
    by_k = {a.k: a.payload_bytes for a in ARMS}
    assert by_k[77] == 0 and by_k[96] == 5 and by_k[100] == 0
    assert by_k[192] == 11 and by_k[972] == 108


def test_ldpc_payload_round_trips_through_the_split_baud_chain():
    arm = next(a for a in ARMS if a.key == "ldpc-r18air-m2-R3")
    link = build(arm)
    assert link.message_bits == 100 and link.payload.code.n == 240
    msg = np.random.default_rng(5).integers(0, 2, 100)
    audio = link.transmit(msg)
    rng = np.random.default_rng(6)
    audio = np.concatenate([np.zeros(4000), audio, np.zeros(2000)]) + rng.normal(0, 1e-2, audio.size + 6000)
    out, info = link.receive(audio)
    assert np.array_equal(out, msg)
    assert abs(info.timing - (4000 + 800)) <= link._pre_fsk.sps // 4


# --------------------------------------------------------------------------- #
# The threshold method.
# --------------------------------------------------------------------------- #
def _bisect(true_curve, start: float) -> dict[float, float]:
    ev: dict[float, float] = {}
    for _ in range(40):
        nxt = next_point(ev, start)
        if nxt is None:
            break
        ev[nxt] = true_curve(nxt)
    else:
        raise AssertionError("bisection did not terminate")
    return ev


def test_bisection_resolves_a_monotone_curve_to_half_a_db():
    # FER crosses 0.10 at exactly -21.3 dB: 0.05 above, 0.5 below.
    curve = lambda s: 0.05 if s >= -21.3 else 0.5  # noqa: E731
    ev = _bisect(curve, start=-20.0)
    fp, ff, cross = floor_of(ev)
    assert fp == -21.0 and ff == -21.5
    assert -21.5 < cross < -21.0
    assert all(abs(s / STEP_DB - round(s / STEP_DB)) < 1e-9 for s in ev)


def test_bisection_steps_up_when_the_start_fails_and_gives_up_at_max():
    ev = _bisect(lambda s: 1.0, start=-20.0)
    fp, ff, cross = floor_of(ev)
    assert fp is None and cross is None
    assert max(ev) == MAX_DB


def test_bisection_walks_down_to_min_when_nothing_fails():
    ev = _bisect(lambda s: 0.0, start=-20.0)
    fp, ff, cross = floor_of(ev)
    assert fp == MIN_DB and ff is None and cross is None


def test_floor_is_contiguous_so_a_lucky_deep_point_is_never_a_floor():
    ev = {-19.0: 0.02, -20.0: 0.05, -20.5: 0.2, -21.0: 0.05, -22.0: 0.6}
    fp, ff, _ = floor_of(ev)
    assert fp == -20.0 and ff == -20.5
    assert next_point(ev, -20.0) is None       # already resolved to 0.5 dB
    assert GATE_FER == 0.10 and MIN_DB < MAX_DB
