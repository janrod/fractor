"""Guards on the M-ary order sweep's geometry — the claims every FER number rests on.

``docs/bench_results/mary_order_sweep_2026-09-22.md`` reports a floor per payload FSK
order at a **held** info rate, airtime and acquisition preamble. Every one of those is a
property of the arm table rather than of the measurement, so they are asserted here and
not merely printed by ``--leg geometry``:

* the acquisition preamble is **bit-identical** on every arm, including the fs=8000 ones
  (the ionosphere-validated L192 m=2 comb is the whole safety argument for this family);
* every payload tone comb is inside Nyquist and **exactly orthogonal** where the arm says
  it is (a non-orthogonal comb would make an order gain a crosstalk artefact);
* the info rate and airtime really are held, so an arm-to-arm floor difference is an
  *order* difference and not a rate one.

Evidence class: none — these are geometry assertions, not measurements.
"""

from __future__ import annotations

import sys
from pathlib import Path

from dataclasses import replace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_mary_order_sweep import ARMS, build, floor_of, leg_geometry  # noqa: E402

from modem.split_baud import SplitBaudLink, rung_config  # noqa: E402


@pytest.mark.parametrize("arm", ARMS, ids=[a.key for a in ARMS])
def test_every_arm_flies_the_shipped_acquisition_preamble(arm):
    """The preamble is the shipped rung-4 one, sample for sample (2x oversampled at 8 kHz).

    This is the family's safety argument: the L192 m=2 preamble is the only component in
    this project with `real-HF` evidence (12 frames bit-exact to 8294 km, 2026-09-21), and
    the sweep varies the payload behind it. At fs=8000 the harness pins ``pre_baud`` to
    ``4000/168`` so the drift-free snap lands on ``sps = 336`` — twice 168 — rather than on
    the 332 (24.096 Bd) a bare ``pre_baud=24.0`` request would have chosen.
    """
    # The family's L192 preamble. Rung 4 itself keys L48 since owner gate 9 (2026-09-28,
    # `per_rung_preamble_2026-09-28.md`); these arms were swept, and fly, behind L192.
    ref = SplitBaudLink(replace(rung_config(4, message_len=96, fs=4000.0), preamble_len=192))
    link = build(arm)
    step = int(round(arm.fs / 4000.0))
    assert link.effective_pre_baud == ref.effective_pre_baud
    assert link._pre_fsk.m == 2 and link._pre_fsk.tone_spacing == 120.0
    assert np.array_equal(link.pattern, ref.pattern)
    assert link.preamble_samples == ref.preamble_samples * step
    assert np.allclose(link._pre_tones[::step], ref._pre_tones, atol=1e-12)
    assert link.acq_timing_grid_drift_samples == 0


@pytest.mark.parametrize("arm", ARMS, ids=[a.key for a in ARMS])
def test_payload_comb_is_inside_nyquist_and_orthogonal_where_claimed(arm):
    """Tones fit below fs/2, and a ``spacing_mult`` of an integer gives an exact identity Gram.

    Non-coherent M-FSK tones are orthogonal for ``spacing = k/T``; the sweep's narrow arms
    key at exactly 1/T, which is the whole reason 16 and 32 tones fit at ``fs = 4000`` where
    the shipped 120 Hz comb caps the order at 8.
    """
    fsk = build(arm).payload.fsk
    tones = fsk.tone_hz
    assert tones.size == arm.payload_m
    assert tones[0] == pytest.approx(arm.f0)
    assert 300.0 <= tones[0] < 300.0 + arm.baud      # snapped up, still in the SSB passband
    assert tones[-1] < arm.fs / 2
    gram = np.abs(fsk._tones @ fsk._tones.conj().T) / fsk.sps
    off = float(np.abs(gram - np.eye(arm.payload_m)).max())
    if float(arm.spacing / fsk.effective_baud).is_integer():
        assert off < 1e-9
    # Orthogonality needs spacing >= 1/T on every arm, integer multiple or not.
    assert fsk.tone_spacing >= fsk.effective_baud - 1e-9
    # Phase continuity: `phase_continuous` means every tone completes whole cycles in one
    # symbol, which is what removes the baud-rate splatter ladder that sets this family's
    # -26 dB width. It needs f0 AND the spacing on the 1/T grid, so the shipped 120 Hz comb
    # cannot have it at any f0.
    cycles = tones * fsk.sps / arm.fs
    step = float(np.abs(np.angle(np.exp(2j * np.pi * cycles))).max())
    assert (step < 1e-9) is bool(
        arm.phase_continuous and float(arm.spacing / fsk.effective_baud).is_integer())


def test_the_sweep_holds_rate_and_airtime_so_the_lever_is_order():
    """Info rate within 1% and airtime within 1% across all seven arms."""
    g = leg_geometry(list(ARMS))
    bps = [r["info_bps"] for r in g["rows"]]
    airtime = [r["airtime_s"] for r in g["rows"]]
    assert g["all_preambles_bit_identical"]
    assert g["all_inside_nyquist"]
    assert g["all_drift_free"]
    assert max(bps) / min(bps) - 1 < 0.01
    assert max(airtime) / min(airtime) - 1 < 0.01
    assert all(r["under_robust_cap"] for r in g["rows"])


def test_the_shipped_comb_could_not_have_carried_these_orders():
    """Why a payload-only tone spacing was needed at all: 120 Hz caps the order at 8.

    The wall the mid-ladder note named. 16 tones at 120 Hz reach 2100 Hz against a 2000 Hz
    Nyquist at the deployed robust ``fs = 4000``; 64 reach 7860.
    """
    for m, top in ((8, 1140.0), (16, 2100.0), (32, 4020.0), (64, 7860.0)):
        assert 300.0 + 120.0 * (m - 1) == pytest.approx(top)
    assert 300.0 + 120.0 * 7 < 2000.0      # m=8 fits at fs=4000
    assert 300.0 + 120.0 * 15 > 2000.0     # m=16 does not


def test_floor_is_contiguous_from_the_top():
    """A lucky deep point under a failing one is not a floor (crawl boundary-fragility)."""
    assert floor_of({-8.0: 0.0, -9.0: 0.05, -10.0: 0.09, -11.0: 0.4}) == -10.0
    assert floor_of({-8.0: 0.0, -9.0: 0.5, -10.0: 0.02}) == -8.0
    assert np.isnan(floor_of({-8.0: 0.5, -9.0: 0.6}))


def test_the_flight_wav_round_trips_through_a_resampled_capture(tmp_path):
    """Emit -> fade at the declared floor -> 12 kHz capture -> bit-exact decode.

    This is the deliverable, so it is a test and not a claim: the KiwiSDR loop is a single
    self-contained key-down, recorded by a receive-only SDR at its own sample rate and
    decoded offline, with no return path. A Kiwi hands back 12 kHz, so the resample leg is
    part of the path and is exercised here rather than assumed.
    """
    from channel_sim.profiles import make_profile
    from radio.wav import read_wav, write_wav
    from scipy.signal import resample_poly

    from run_mary_order_sweep import arms_for, leg_decode, leg_wav

    arm = arms_for(["m32"])[0]
    tx_path = tmp_path / "flight.wav"
    meta = leg_wav(arm, tx_path)
    assert meta["keydown_s"] < 64.0        # MAX_ROBUST_FRAME_AIRTIME_S
    assert meta["message_bits"] == 972

    audio, fs = read_wav(tx_path)
    assert fs == arm.fs
    faded = make_profile("ccir_moderate", fs=arm.fs, snr4k_db=-9.0, seed=42)(audio)
    cap = tmp_path / "capture12k.wav"
    write_wav(cap, resample_poly(faded, 3, 1), 12000.0)

    got = leg_decode(arm, cap)
    assert got["capture_fs"] == 12000.0 and got["decoded_at_fs"] == arm.fs
    assert got["bit_exact"], got
    assert got["snr4k_inburst_db"] is not None
