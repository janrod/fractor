"""SplitBaudLink (modem.split_baud) — the productionized robust crawl waveform.

Two classes of test, both numerical (CLAUDE.md — validate against the measured
reference, not "does it run"):

1. **Fast unit tests** — geometry, the RX-repair drift-free invariant, and the
   RungLink-facing API shape. (Byte-faithfulness to the WS4.2 prototype,
   ``scripts/run_robust_mode_campaign.py``, was retired with that prototype on 2026-10-11:
   it was built on the deleted floor family's ``FloorOTALink``.)

2. **Slow floor-reproduction tests** (``@pytest.mark.slow``) — reproduce the
   parity-probe / control-frame-depth floors on ``ccir_moderate`` at a MODEST seed
   count (the ≥100-seed shipped confirmation is a separate Stage-0 run), at BOTH the
   probe fs (2000) and the deployed floor-rung fs (4000), confirming fs-invariance of
   the SNR@4k floor (the FSK floor normalizes noise by ``fs/4000``).

Measured references (own-acquisition, ccir_moderate, passband-sim):
  * rung-4 (b50 R1): error-free (FER ≤ 0.1) at −11 dB@4k
      (results/parity_probe.json, FER 0.025 @ −11)
  * rung-5 (b50 R3): error-free at −17 dB@4k
      (results/control_frame_depth.json data-k96, FER 0.090 @ −17)
  * rung-6 (b25 R3): error-free at −20 dB@4k
      (results/control_frame_depth.json data-k96, FER 0.030 @ −20)

The tolerance for a modest seed count is FER ≤ 0.2 at the floor (the probe read
≤ 0.1 at 40/100 seeds; a 35-seed re-run sits within a grid step of that — the
Stage-a "within a grid step of the probe" criterion). A separate "one step below the
floor is NOT error-free" assertion pins that the class reproduces a real floor, not a
uniformly-passing decoder.
"""

from __future__ import annotations

import numpy as np
import pytest

from dataclasses import replace

from modem.conv_floor_link import ConvFloorLink
from modem.fsk_acquisition import FSKAcquirer
from modem.split_baud import (
    ROBUST_CRAWL_RUNGS,
    SplitBaudConfig,
    SplitBaudLink,
    SplitBaudRxInfo,
    _analytic,
    _drift_free_pre_baud,
    rung_config,
)

# The probe fs and the deployed floor-rung fs (arq/rate_control.py runs fs=4000).
PROBE_FS = 2000.0
PROD_FS = 4000.0

# Modest seed count for the floor-reproduction tests (the box is shared; the
# ≥100-seed confirmation is a separate Stage-0 run).
FLOOR_SEEDS = 35
# At the measured floor SNR a modest re-run must stay error-free within a grid step.
FLOOR_FER_TOL = 0.20
# The error-free threshold the probe declared floors against (FER ≤ 0.1); a step
# below the floor must clear it with margin (the floor is real, not a uniformly-
# passing decoder). The margin is per-rung because the FER slope differs (rung-4 is
# gentle — probe FER 0.225 one 3 dB step below; rungs 5/6 are steep — ≥ 0.87).


# =========================================================================== #
# Fast unit tests: geometry, the RX repair, byte-faithfulness, API shape.
# =========================================================================== #
def test_default_config_is_rung16():
    """The class defaults to the rung-4 PAYLOAD (k9_r13, b50, R1) behind the family's L192
    preamble. Rung 4 itself keys L48 since owner gate 9 (2026-09-28) -- through `rung_config`,
    which reads `ROBUST_CRAWL_RUNGS`; the class default is deliberately not moved, because every
    caller that builds a `SplitBaudConfig` directly (P9's arms, the control links) means L192."""
    link = SplitBaudLink()
    assert link.cfg.conv_code == "k9_r13"
    assert link.cfg.payload_baud == 50.0
    assert link.cfg.repeat == 1
    assert link.cfg.preamble_len == 192


@pytest.mark.parametrize("fs", [PROBE_FS, PROD_FS])
@pytest.mark.parametrize("rung", [4])   # 6 (2026-10-02) and 5 (2026-10-11) left the default payload on their re-points
def test_acquirer_timing_grid_is_drift_free(rung, fs):
    """The RX repair: the preamble baud is snapped so the acquirer's timing grid
    does not drift (acq_timing_grid_drift_samples == 0). This is the defect that made
    the throwaway's C5 detect=0.0; reproducing drift 0 is the merge criterion."""
    link = SplitBaudLink(rung_config(rung, fs=fs))
    assert link.acq_timing_grid_drift_samples == 0
    # And the drift-free snap holds independently for the requested pre-baud.
    _pre_baud, sps, hop = _drift_free_pre_baud(24.0, fs)
    assert sps % hop == 0
    assert link._pre_fsk.sps == sps


@pytest.mark.parametrize("fs", [PROBE_FS, PROD_FS])
def test_preamble_baud_snaps_to_drift_free(fs):
    """Requested pre-baud 24 snaps to a drift-free effective baud (near 24)."""
    link = SplitBaudLink(rung_config(4, fs=fs))
    assert link.requested_pre_baud == 24.0
    assert abs(link.effective_pre_baud - 24.0) < 1.5  # a ~1 Hz shift, immaterial


@pytest.mark.parametrize("fs", [PROBE_FS, PROD_FS])
def test_geometry_and_airtime(fs):
    """Emitter-truth geometry: preamble at pre-baud, payload at payload-baud, and
    total airtime = lead + preamble + payload + tail (fs-invariant in seconds)."""
    link = SplitBaudLink(rung_config(4, message_len=96, fs=fs))
    assert link.message_bits == 96
    # Preamble is L48 at the preamble sps since owner gate 9 (2026-09-28, sized per rung:
    # per_rung_preamble_2026-09-28.md); payload at the payload sps.
    assert link.preamble_samples == 48 * link._pre_fsk.sps
    assert link.payload_samples == link.n_symbols * link.fsk.sps
    # rung-4 airtime is 8.56 s at L48 (14.60 s at the L192 it carried until then), fs-invariant.
    assert link.total_airtime_s == pytest.approx(8.556, abs=0.05)
    l192 = SplitBaudLink(replace(rung_config(4, message_len=96, fs=fs), preamble_len=192))
    assert l192.total_airtime_s == pytest.approx(14.604, abs=0.05)
    # The transmitted burst is exactly the summed geometry.
    audio = link.transmit(np.zeros(link.message_bits, dtype=int))
    assert audio.size == pytest.approx(link.total_airtime_s * fs, abs=1)


def test_rung_configs_match_prd_table():
    """The shipped rung table matches prd_robust_mode.md §4.1 (baud/R/preamble)."""
    assert ROBUST_CRAWL_RUNGS[4]["payload_baud"] == 50.0
    assert ROBUST_CRAWL_RUNGS[4]["repeat"] == 1
    # Rung 5 since its 2026-10-11 re-point: 16-FSK R1 at 4000/480 baud, 1/T tones, f0 = 36/T.
    assert ROBUST_CRAWL_RUNGS[5]["payload_baud"] == pytest.approx(4000.0 / 480.0)
    assert ROBUST_CRAWL_RUNGS[5]["repeat"] == 1
    assert ROBUST_CRAWL_RUNGS[5]["payload_m"] == 16
    assert ROBUST_CRAWL_RUNGS[5]["preamble_len"] == 192
    # Rung 6 since its 2026-10-02 re-point: P9's m=8 R2 payload at 4000/564 baud, 1/T tones,
    # f0 = 43/T (phase-continuous), behind the L384 preamble.
    assert ROBUST_CRAWL_RUNGS[6]["payload_baud"] == pytest.approx(4000.0 / 564.0)
    assert ROBUST_CRAWL_RUNGS[6]["repeat"] == 2
    assert ROBUST_CRAWL_RUNGS[6]["payload_m"] == 8
    assert ROBUST_CRAWL_RUNGS[6]["preamble_len"] == 384
    # Floors are monotone deeper with the airtime-heavier rungs.
    floors = [ROBUST_CRAWL_RUNGS[r]["design_snr_db"] for r in (4, 5, 6)]
    assert floors == sorted(floors, reverse=True)


def test_every_robust_rung_declares_its_measured_preamble():
    """Owner gate 9 (2026-09-28): the preamble is sized per rung, and every rung declares it
    with evidence (`docs/bench_results/per_rung_preamble_2026-09-28.md`). Rung 4 flipped to L48
    on the rule plus its on-air no-loss A/B; rung 6 to L384 on the owner gate that followed (its
    own L192 fails the rule at its floor); 7/8/9 are STAGED (a shorter preamble is measured but
    flies as an A/B pair first) and 5 keeps L192 (the rule's pick). A change
    to any of these is a waveform change and belongs in that doc's table first."""
    # Rung 14 (2026-10-14) keeps rung 7's L192: gate 9's amended rule (2026-10-12) passes a
    # preamble when the rung's measured floor, which counts acquisition misses, meets FER <= 0.10,
    # and its Step 0 floor (-15.27 dB@4k) was measured with its own acquisition.
    assert {r: ROBUST_CRAWL_RUNGS[r]["preamble_len"] for r in ROBUST_CRAWL_RUNGS} == {
        4: 48, 5: 192, 6: 384, 7: 192, 8: 192, 9: 192, 14: 192}


def test_the_robust_rungs_pin_k9_r13():
    """The tripwire for the ConvFloorLink doc sentence (RESULTS/STATUS/ARCHITECTURE).

    `ConvFloorLink` is on the ladder; the −30 dB *recipe* is not. Every crawl rung builds one
    at `k9_r13` (K=9, rate 1/3), while the −28/−29/−30 dB deep-floor headline was measured
    with `k15_r12`. If a rung ever moves to the K=15 code, this fails and the four doc sites
    that say so have to be revisited in the same commit — which is the point.
    """
    for rung in (4, 5, 6):
        assert rung_config(rung).conv_code == "k9_r13"


def test_rung_config_rejects_unknown_rung():
    with pytest.raises(ValueError):
        rung_config(99)


def test_consumes_conv_floor_link_and_acquirer_as_is():
    """The class composes ConvFloorLink + FSKAcquirer without touching them (the
    consolidation rule — no new PHY, only a new parameterization)."""
    link = SplitBaudLink()
    assert isinstance(link.payload, ConvFloorLink)
    assert isinstance(link.acq, FSKAcquirer)
    assert link.payload.cfg.conv_code == "k9_r13"


def test_roundtrip_high_snr_bitexact():
    """At a comfortable SNR the whole chain (own acquisition) decodes bit-exact."""
    link = SplitBaudLink(rung_config(4, message_len=96, fs=PROBE_FS))
    rng = np.random.default_rng(0)
    msg = rng.integers(0, 2, link.message_bits)
    tx = link.transmit(msg)
    nv = link.noise_var_for_snr4k(6.0, 1.0)
    noise = np.sqrt(nv / 2) * rng.standard_normal(tx.size)  # real passband AWGN
    out, info = link.receive(tx + noise)
    assert np.array_equal(out, msg)
    assert isinstance(info, SplitBaudRxInfo)
    # Own acquisition landed on the preamble (lead-silence sample count).
    assert abs(info.timing - int(round(link.cfg.lead_silence_s * PROBE_FS))) \
        <= link._pre_fsk.sps


@pytest.mark.parametrize("cfo_hz", [0.0, 15.0, -35.0])
def test_cfo_transfers_from_preamble_to_payload(cfo_hz):
    """The two-baud handoff: the preamble estimates the CFO and it de-rotates the
    payload directly (a Hz offset is baud-independent). A ±60 Hz dial offset still
    decodes bit-exact at a comfortable SNR."""
    link = SplitBaudLink(rung_config(4, message_len=96, fs=PROBE_FS))
    rng = np.random.default_rng(3)
    msg = rng.integers(0, 2, link.message_bits)
    tx = link.transmit(msg)
    nv = link.noise_var_for_snr4k(6.0, 1.0)
    audio = tx + np.sqrt(nv / 2) * rng.standard_normal(tx.size)
    # Apply the dial CFO to the real passband audio via its analytic signal.
    from modem.split_baud import _analytic
    t = np.arange(audio.size)
    shifted = np.real(_analytic(audio) * np.exp(2j * np.pi * cfo_hz * t / PROBE_FS))
    out, info = link.receive(shifted)
    assert np.array_equal(out, msg)
    assert abs(info.cfo_hz - cfo_hz) < 2.0  # recovered to within the design tolerance


def test_snr_estimate_has_nan_guard():
    """SNR@4k is NaN when there is too little leading silence (the guard the link-
    layer telemetry needs — no fabricated SNR on the wire, CLAUDE.md)."""
    link = SplitBaudLink(rung_config(4, message_len=96, fs=PROBE_FS))
    # A record with essentially no leading gap: timing < 4·pre_sps -> NaN.
    assert np.isnan(link._estimate_snr(np.zeros(10 * link.fsk.sps), timing=0))


# =========================================================================== #
# Slow floor-reproduction tests + fs-invariance (the Stage-a merge criterion).
# =========================================================================== #
def _fer_ccir_moderate(link: SplitBaudLink, snr4k_db: float, seeds: int) -> float:
    """Own-acquisition FER on ccir_moderate at one SNR@4k (never genie)."""
    from channel_sim.profiles import make_profile
    fe = 0
    for s in range(seeds):
        rng = np.random.default_rng(2000 + s)
        msg = rng.integers(0, 2, link.message_bits)
        tx = link.transmit(msg)
        ch = make_profile("ccir_moderate", fs=link.cfg.fs, snr4k_db=snr4k_db,
                          seed=100 + s)
        out, _ = link.receive(ch(tx))
        fe += int(not np.array_equal(out, msg))
    return fe / seeds


# (rung, floor SNR@4k, one-step-below SNR@4k, min FER expected below floor) from the
# measured frontier. The below-floor minimum reflects the probe's actual FER slope:
# rung-4 is gentle (0.225 one 3 dB step below), rungs 5/6 are steep (≥ 0.87).
_FLOOR_POINTS = [
    (4, -11.0, -14.0, 0.12),   # parity_probe.json: FER 0.025 @ -11, 0.225 @ -14
    # Rung 5 re-pointed 2026-10-11 onto the comb (16-FSK R1): crawl surface FER 0.095 @ -18.0,
    # 0.65 @ -21.0 (400 blocks, rung17_repoint_2026-10-11.md).
    (5, -18.0, -21.0, 0.40),
    # Rung 6 re-pointed 2026-10-02 at P9's m=8 R2 payload: FER 0.062 @ -22.5 (128 seeds,
    # p9_constant_airtime_2026-09-28.md); 3 dB below it is well past the waterfall.
    (6, -22.5, -25.5, 0.40),
]


@pytest.mark.slow
@pytest.mark.parametrize("fs", [PROBE_FS, PROD_FS])
@pytest.mark.parametrize("rung,floor_db,below_db,below_fer_min", _FLOOR_POINTS)
def test_reproduces_measured_floor(rung, floor_db, below_db, below_fer_min, fs):
    """The class reproduces the probe's error-free floor at BOTH fs (fs-invariance),
    and one step below the floor is NOT error-free (the floor is real).

    This is the Stage-a criterion: rung-4/5/6 floors within a grid step of the
    probe, at the probe fs and the production fs. Modest seed count; the ≥100-seed
    confirmation sets the shipped snr_floor_db (prd_robust_mode.md §7)."""
    link = SplitBaudLink(rung_config(rung, message_len=96, fs=fs))
    fer_floor = _fer_ccir_moderate(link, floor_db, FLOOR_SEEDS)
    assert fer_floor <= FLOOR_FER_TOL, (
        f"rung{rung} @ {floor_db} dB (fs={fs}): FER {fer_floor} > {FLOOR_FER_TOL} "
        f"— floor not reproduced")


@pytest.mark.slow
@pytest.mark.parametrize("rung,floor_db,below_db,below_fer_min", _FLOOR_POINTS)
def test_floor_is_real_not_uniform_pass(rung, floor_db, below_db, below_fer_min):
    """One 3 dB step below the measured floor must NOT be error-free (FER above the
    rung's expected below-floor minimum), so the floor test is not passing on a
    decoder that decodes everything. Checked once at the probe fs (the FER-vs-SNR
    shape is fs-invariant)."""
    link = SplitBaudLink(rung_config(rung, message_len=96, fs=PROBE_FS))
    fer_below = _fer_ccir_moderate(link, below_db, FLOOR_SEEDS)
    assert fer_below >= below_fer_min, (
        f"rung{rung} @ {below_db} dB: FER {fer_below} < {below_fer_min} "
        f"— floor not resolved (decoder passes below its measured floor)")


@pytest.mark.slow
def test_fs_invariance_of_floor_verdict():
    """The error-free floor verdict is identical at fs=2000 and fs=4000 for every
    rung — the FSK floor normalizes noise by fs/4000, so the SNR@4k floor is
    fs-invariant (R4 from the review: confirm, don't assume)."""
    for rung, floor_db, _below, _min in _FLOOR_POINTS:
        f2000 = _fer_ccir_moderate(
            SplitBaudLink(rung_config(rung, message_len=96, fs=PROBE_FS)),
            floor_db, FLOOR_SEEDS)
        f4000 = _fer_ccir_moderate(
            SplitBaudLink(rung_config(rung, message_len=96, fs=PROD_FS)),
            floor_db, FLOOR_SEEDS)
        assert (f2000 <= FLOOR_FER_TOL) == (f4000 <= FLOOR_FER_TOL), (
            f"rung{rung} @ {floor_db} dB: fs-invariance broken "
            f"(FER {f2000} @ 2000 vs {f4000} @ 4000)")


# =========================================================================== #
# `payload_m` — the payload's FSK order, decoupled from the preamble's.
#
# WS-P (docs/reference/prd_midladder_split_acq_2026-09-22.md) needed a higher-rate
# payload behind the SAME acquisition preamble that carries this project's only
# `real-HF` evidence (12 frames bit-exact to 8294 km, 2026-09-21). `SplitBaudConfig.m`
# fed both halves, so raising the payload's order used to raise the preamble's. These
# tests hold the two invariants that makes the new field safe: the shipped rungs are
# bit-identical, and the preamble is untouched at any payload order.
# =========================================================================== #
@pytest.mark.parametrize("fs", [PROBE_FS, PROD_FS])
@pytest.mark.parametrize("rung", [4])   # 6 (2026-10-02) and 5 (2026-10-11) left the default payload on their re-points
def test_payload_m_default_leaves_shipped_rungs_bit_identical(rung, fs):
    """A shipped rung never sets `payload_m`, so its emitted audio must not move.

    The floors in `robust_crawl_floor_confirm.md` were measured on this waveform; a
    field that changed it by default would silently invalidate all three.
    """
    link = SplitBaudLink(rung_config(rung, message_len=96, fs=fs))
    assert link.cfg.payload_m is None
    assert link.payload_m == link.cfg.m == 2
    assert link.payload.fsk.m == 2
    msg = np.random.default_rng(4).integers(0, 2, link.message_bits)
    # Same config with the order stated explicitly -> byte-for-byte the same burst.
    explicit = SplitBaudLink(replace(link.cfg, payload_m=2))
    assert np.array_equal(link.transmit(msg), explicit.transmit(msg))


@pytest.mark.parametrize("payload_m", [2, 4, 8])
def test_payload_m_leaves_the_preamble_untouched(payload_m):
    """The preamble's order, baud, pattern and tones do not move with `payload_m`.

    This is the whole safety argument for the WS-P family: it lightens the payload and
    leaves the acquisition that has real-path evidence exactly as it was.
    """
    base = SplitBaudLink(SplitBaudConfig(fs=PROD_FS))
    link = SplitBaudLink(SplitBaudConfig(fs=PROD_FS, payload_m=payload_m))
    assert link._pre_fsk.m == base._pre_fsk.m == 2
    assert link.effective_pre_baud == base.effective_pre_baud
    assert link.preamble_samples == base.preamble_samples
    assert np.array_equal(link.pattern, base.pattern)
    assert np.array_equal(link._pre_tones, base._pre_tones)
    assert link.acq_timing_grid_drift_samples == 0
    # And the payload really did change order (except in the m=2 identity case).
    assert link.payload.fsk.m == payload_m


def test_payload_m_raises_the_rate_and_round_trips():
    """An M-ary payload carries log2(M) bits/symbol and still decodes through own acq."""
    cfg = SplitBaudConfig(message_len=384, payload_baud=80.0, conv_code="k7_r14",
                          fs=PROD_FS)
    binary = SplitBaudLink(cfg)
    mary = SplitBaudLink(replace(cfg, payload_m=8))
    assert mary.info_bps == pytest.approx(3.0 * binary.info_bps, rel=1e-9)
    rng = np.random.default_rng(1)
    msg = rng.integers(0, 2, mary.message_bits)
    tx = mary.transmit(msg)
    nv = mary.noise_var_for_snr4k(6.0, 1.0)
    out, _info = mary.receive(tx + np.sqrt(nv / 2) * rng.standard_normal(tx.size))
    assert np.array_equal(out, msg)


# =========================================================================== #
# `payload_tone_spacing` — the payload's tone comb, decoupled from the preamble's.
#
# The same safety argument as `payload_m`, for the same reason: the M-ary order sweep
# (docs/bench_results/mary_order_sweep_2026-09-22.md) needed 16/32/64 tones inside
# Nyquist at fs=4000, which the shipped 120 Hz comb cannot hold — and 120 Hz is 2.1x
# wider than orthogonality needs at the mid-ladder payload baud. Narrowing it must
# move the payload and nothing else.
# =========================================================================== #
@pytest.mark.parametrize("fs", [PROBE_FS, PROD_FS])
@pytest.mark.parametrize("rung", [4])   # 6 (2026-10-02) and 5 (2026-10-11) left the default payload on their re-points
def test_payload_tone_spacing_default_leaves_shipped_rungs_bit_identical(rung, fs):
    """A shipped rung never sets `payload_tone_spacing`, so its audio must not move."""
    link = SplitBaudLink(rung_config(rung, message_len=96, fs=fs))
    assert link.cfg.payload_tone_spacing is None
    assert link.payload_tone_spacing == link.cfg.tone_spacing == 120.0
    msg = np.random.default_rng(5).integers(0, 2, link.message_bits)
    explicit = SplitBaudLink(replace(link.cfg, payload_tone_spacing=120.0))
    assert np.array_equal(link.transmit(msg), explicit.transmit(msg))


@pytest.mark.parametrize("spacing", [28.571428571428573, 43.01075268817204, 57.142857142857146])
def test_payload_tone_spacing_leaves_the_preamble_untouched(spacing):
    """The preamble's tones, order, baud and pattern do not move with the payload's comb."""
    base = SplitBaudLink(SplitBaudConfig(fs=PROD_FS))
    link = SplitBaudLink(SplitBaudConfig(fs=PROD_FS, payload_tone_spacing=spacing))
    assert link._pre_fsk.tone_spacing == base._pre_fsk.tone_spacing == 120.0
    assert link._pre_fsk.m == base._pre_fsk.m == 2
    assert link.effective_pre_baud == base.effective_pre_baud
    assert link.preamble_samples == base.preamble_samples
    assert np.array_equal(link.pattern, base.pattern)
    assert np.array_equal(link._pre_tones, base._pre_tones)
    assert link.acq_timing_grid_drift_samples == 0
    assert link.payload.fsk.tone_spacing == spacing


def test_narrow_comb_carries_a_64_ary_payload_inside_nyquist():
    """m=64 at the orthogonal-minimum comb fits fs=8000; at the shipped 120 Hz it does not.

    The geometry wall the sweep had to clear: `m` tones from f0 reach
    `f0 + spacing*(m-1)`, so 64 tones at 120 Hz spacing span 7560 Hz. At the minimum
    orthogonal spacing (1/T = the payload baud) the same comb spans 1800 Hz.
    """
    cfg = SplitBaudConfig(message_len=972, payload_baud=8000.0 / 280, payload_m=64,
                          payload_tone_spacing=8000.0 / 280, fs=8000.0)
    link = SplitBaudLink(cfg)
    tones = link.payload.fsk.tone_hz
    assert tones.size == 64
    assert tones[0] == pytest.approx(300.0)
    assert tones[-1] == pytest.approx(2100.0)
    assert tones[-1] < cfg.fs / 2
    # Orthogonal: the spacing is exactly 1/T, so the tone table's Gram matrix is diagonal.
    ref = link.payload.fsk._tones
    gram = np.abs(ref @ ref.conj().T) / link.payload.fsk.sps
    assert np.allclose(gram - np.eye(64), 0.0, atol=1e-9)
    # And at the shipped comb the same order would not fit inside Nyquist.
    assert 300.0 + 120.0 * 63 > cfg.fs / 2


# The coherent fine-CFO stage (defect fix 2026-09-22).
#
# The acquirer's coarse metric is per-symbol tone energy, so its frequency resolution
# is the preamble symbol's ~24 Hz matched-filter lobe while its grid step is 2.5 Hz —
# an estimate an order of magnitude less accurate than it looks. These tests hold the
# four properties the fix has to have: it estimates to the physics limit, it does not
# touch detection or timing, it does not touch the emitted waveform, and it keeps the
# ±60 Hz capture range.
# =========================================================================== #
_FINE_SNR_DB = 6.0


def _awgn_at_offset(link, cfo_hz, seed, snr4k_db=_FINE_SNR_DB):
    """One keyed burst at a dial offset, through AWGN; returns (msg, audio)."""
    rng = np.random.default_rng(seed)
    msg = rng.integers(0, 2, link.message_bits)
    tx = link.transmit(msg)
    nv = link.noise_var_for_snr4k(snr4k_db, 1.0)
    audio = tx + np.sqrt(nv / 2) * rng.standard_normal(tx.size)
    if cfo_hz == 0.0:
        return msg, audio
    t = np.arange(audio.size)
    return msg, np.real(_analytic(audio) * np.exp(2j * np.pi * cfo_hz * t / link.cfg.fs))


@pytest.mark.parametrize("fs", [PROBE_FS, PROD_FS])
@pytest.mark.parametrize("rung", [4])   # 6 (2026-10-02) and 5 (2026-10-11) left the default payload on their re-points
def test_payload_f0_default_leaves_shipped_rungs_bit_identical(rung, fs):
    """A shipped rung never sets `payload_f0`, so its emitted audio must not move."""
    link = SplitBaudLink(rung_config(rung, message_len=96, fs=fs))
    assert link.cfg.payload_f0 is None
    assert link.payload_f0 == link.cfg.f0 == 300.0
    msg = np.random.default_rng(6).integers(0, 2, link.message_bits)
    explicit = SplitBaudLink(replace(link.cfg, payload_f0=300.0))
    assert np.array_equal(link.transmit(msg), explicit.transmit(msg))


def test_payload_f0_leaves_the_preamble_untouched():
    """Moving the payload's lowest tone does not move the preamble's."""
    base = SplitBaudLink(SplitBaudConfig(fs=PROD_FS))
    link = SplitBaudLink(SplitBaudConfig(fs=PROD_FS, payload_f0=342.857142857))
    assert link._pre_fsk.f0 == base._pre_fsk.f0 == 300.0
    assert np.array_equal(link._pre_tones, base._pre_tones)
    assert link.payload.fsk.f0 == pytest.approx(342.857142857)


def test_an_integer_cycle_comb_is_phase_continuous():
    """`f0` and `tone_spacing` at integer multiples of 1/T remove the symbol-boundary step.

    That step is what radiates this family's -26 dB width. `NoncoherentFSK` keys each symbol
    as exp(2*pi*j*f*t/fs) with t restarting at 0, so every symbol starts at phase 0 while the
    previous tone left off at exp(2*pi*j*cycles). The phase step is therefore
    `-2*pi*frac(cycles)`, it repeats at the baud rate, and it puts a ladder of discrete lines
    at multiples of the baud far outside the tone comb. Measured consequence:
    1601.6 -> 585.9 Hz at -26 dB for the m=8 narrow payload
    (docs/bench_results/mary_order_sweep_2026-09-22.md).
    """
    fs, sps = 4000.0, 70
    baud = fs / sps

    def phase_step_rad(payload_f0: float) -> float:
        """Worst symbol-boundary phase step over the tone set, in radians."""
        link = SplitBaudLink(SplitBaudConfig(
            message_len=96, payload_baud=baud, payload_m=8, fs=fs,
            payload_tone_spacing=baud, payload_f0=payload_f0))
        cycles = link.payload.fsk.tone_hz * link.payload.fsk.sps / fs
        return float(np.abs(np.angle(np.exp(2j * np.pi * cycles))).max())

    assert phase_step_rad(6 * baud) < 1e-9          # 6 cycles/symbol -> continuous
    assert phase_step_rad(300.0) > 1.0              # 5.25 cycles/symbol -> 90 deg a symbol
    # And the shipped 120 Hz comb cannot be made continuous at any f0: 120*T is not integer.
    assert (120.0 * sps / fs) % 1 != 0


@pytest.mark.parametrize("fs", [PROBE_FS, PROD_FS])
@pytest.mark.parametrize("rung", [4])   # 6 (2026-10-02) and 5 (2026-10-11) left the default payload on their re-points
def test_fine_cfo_leaves_the_transmitted_burst_bit_identical(rung, fs):
    """The stage is receiver-only: the emitted audio is byte-for-byte unchanged.

    The crawl preamble carries this project's only `real-HF` evidence (12 frames
    bit-exact to 8294 km, 2026-09-21), so a receiver fix that moved the waveform would
    invalidate it. Asserted, not claimed.
    """
    on = SplitBaudLink(rung_config(rung, message_len=96, fs=fs))
    off = SplitBaudLink(replace(on.cfg, fine_cfo_baseline_s=None))
    assert on.cfg.fine_cfo_baseline_s is not None      # the shipped default is armed
    msg = np.random.default_rng(17).integers(0, 2, on.message_bits)
    assert np.array_equal(on.transmit(msg), off.transmit(msg))
    assert np.array_equal(on._pre_tones, off._pre_tones)
    assert on.preamble_samples == off.preamble_samples


@pytest.mark.parametrize("cfo_hz", [0.0, 1.0, -3.0, 7.0, -15.0, 30.0])
def test_fine_cfo_estimate_lands_within_half_a_resolution_cell(cfo_hz):
    """The estimate tracks the dial offset to well inside the segment's own resolution.

    The bound is the *physics*, not a fitted tolerance: a segment of duration T resolves
    1/T Hz, so half a cell is the most a peak-and-parabola estimator can be asked for.
    At the shipped 0.75 s bound that is ±0.70 Hz, and the stage measures ~0.07 Hz — the
    margin is what makes this a limit rather than a curve fit.
    """
    link = SplitBaudLink(rung_config(4, message_len=96, fs=PROD_FS))
    half_cell = 0.5 * link.acq.fine_resolution_hz
    for seed in range(4):
        msg, audio = _awgn_at_offset(link, cfo_hz, 300 + seed)
        out, info = link.receive(audio)
        assert np.array_equal(out, msg)
        assert abs(info.cfo_hz - cfo_hz) < half_cell


@pytest.mark.parametrize("cfo_hz", [0.0, 7.0, -60.0, 60.0])
def test_fine_cfo_moves_no_timing_and_no_detection_statistic(cfo_hz):
    """Detection and timing are the coarse stage's, bit-identical with the stage armed.

    The fix had to buy frequency accuracy without trading detection for it (the coarse
    correlator was already 16/16 at every offset). Here that is exact equality on the
    same audio, not a count: the fine stage reads the timing the coarse stage chose and
    writes only ``cfo_hz``. ±60 Hz is the acquirer's declared capture range.
    """
    on = SplitBaudLink(rung_config(4, message_len=96, fs=PROD_FS))
    off = SplitBaudLink(replace(on.cfg, fine_cfo_baseline_s=None))
    for seed in range(3):
        msg, audio = _awgn_at_offset(on, cfo_hz, 400 + seed)
        _out_on, info_on = on.receive(audio)
        _out_off, info_off = off.receive(audio)
        assert info_on.timing == info_off.timing
        assert info_on.metric == info_off.metric
        # And the frequency is the thing that did move, toward the truth.
        assert abs(info_on.cfo_hz - cfo_hz) <= abs(info_off.cfo_hz - cfo_hz)


def test_fine_cfo_at_a_whole_preamble_bound_is_one_coherent_periodogram():
    """A bound past the preamble collapses to a single segment (a49e119's property).

    The segmented estimator has to *contain* the historical whole-preamble coherent
    sum, so that the bound is a knob over one family rather than two different
    algorithms. Checked against a direct periodogram computed here, not against itself.
    """
    link = SplitBaudLink(replace(rung_config(4, message_len=96, fs=PROD_FS),
                                 fine_cfo_baseline_s=99.0))
    acq = link.acq
    assert acq.fine_segments == 1
    assert acq.fine_segment_symbols == link.cfg.preamble_len
    msg, audio = _awgn_at_offset(link, 3.0, 500)
    info = link.acquire(audio)
    # Direct: dechirp the preamble by the known tones, scan the same ±60 Hz by hand.
    z = _analytic(audio)[info.timing:info.timing + link.preamble_samples]
    z = z * np.conj(link._pre_tones)
    grid = np.arange(-60.0, 60.0001, 0.05)
    t = np.arange(z.size) / PROD_FS
    power = np.abs(np.exp(-2j * np.pi * np.outer(grid, t)) @ z) ** 2
    assert grid[int(np.argmax(power))] == pytest.approx(info.cfo_hz, abs=0.05)


def test_fine_cfo_holds_the_sixty_hertz_capture_range():
    """±60 Hz still acquires and decodes — the design capture range is not narrowed.

    The fine stage searches the same ±``cfo_range_hz`` as the coarse one, so widening
    the estimator must not have cost the range that lets two radios differ by tens of
    hertz (the reason this acquisition is not Schmidl-Cox at all).
    """
    link = SplitBaudLink(rung_config(4, message_len=96, fs=PROD_FS))
    for cfo_hz in (-60.0, -45.0, 45.0, 60.0):
        msg, audio = _awgn_at_offset(link, cfo_hz, 600)
        out, info = link.receive(audio)
        assert np.array_equal(out, msg), cfo_hz
        assert abs(info.cfo_hz - cfo_hz) < 0.5 * link.acq.fine_resolution_hz


def test_rung_18_keys_exactly_the_p9_arm_it_was_repointed_at():
    """Owner gate 2026-10-02: rung 6 IS P9's `pre-r18air-L384-m8-R2`, sample for sample -- the
    arm whose -22.5 dB@4k floor (passband-sim) and 9/12-vs-6/12 bench result justified the
    re-point. If this drifts, the evidence no longer describes the rung that flies."""
    import importlib
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    p9 = importlib.import_module("run_p9_constant_airtime")
    arm = p9.build(p9.ARMS_BY_KEY["pre-r18air-L384-m8-R2"])
    rung = SplitBaudLink(rung_config(6, message_len=96, fs=4000.0))
    msg = np.random.default_rng(18).integers(0, 2, 96)
    a, b = np.asarray(rung.transmit(msg)), np.asarray(arm.transmit(msg))
    assert a.shape == b.shape and np.allclose(a, b)
    assert rung.total_airtime_s == pytest.approx(45.756, abs=1e-3)
