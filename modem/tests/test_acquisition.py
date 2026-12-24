"""Tests for preamble-based frame-sync + CFO acquisition (OTA prerequisite)."""

from __future__ import annotations

import numpy as np
import pytest

from modem.acquisition import (
    apply_cfo,
    estimate_cfo_timing,
    make_repeated_preamble,
)


def _frame(rng, guard=200, ndata=2000, ls=16, m=16):
    pre = make_repeated_preamble(ls, m)
    data = (1 - 2 * rng.integers(0, 2, ndata)).astype(complex)
    return np.concatenate([np.zeros(guard), pre, data]), guard


def test_apply_cfo_roundtrip():
    rng = np.random.default_rng(0)
    x = rng.standard_normal(500) + 1j * rng.standard_normal(500)
    y = apply_cfo(apply_cfo(x, 37.0, 2400.0), -37.0, 2400.0)
    assert np.allclose(x, y, atol=1e-9)


@pytest.mark.parametrize("cfo", [0.0, 5.0, -20.0, 50.0, -70.0])
def test_estimate_cfo_accurate(cfo):
    rng = np.random.default_rng(1)
    fs = 2400.0
    frame, guard = _frame(rng)
    y = apply_cfo(frame, cfo, fs)
    y = y + 0.05 * (rng.standard_normal(y.size) + 1j * rng.standard_normal(y.size))
    r = estimate_cfo_timing(y, 16, 16, fs)
    assert abs(r.cfo_hz - cfo) < 1.0  # within 1 Hz across the full ±75 Hz range
    assert abs(r.timing - guard) <= 2  # frame start located


def test_timing_metric_is_normalized_and_peaks():
    rng = np.random.default_rng(2)
    frame, guard = _frame(rng)
    y = frame + 0.05 * (rng.standard_normal(frame.size) + 1j * rng.standard_normal(frame.size))
    r = estimate_cfo_timing(y, 16, 16, 2400.0)
    assert 0.0 <= r.metric <= 1.0 + 1e-6
    assert r.metric > 0.8  # strong correlation at the preamble


def test_unambiguous_range_matches_formula():
    # |CFO| < fs/(2*Ls); at Ls=16, fs=2400 -> ±75 Hz. Just below should resolve.
    rng = np.random.default_rng(3)
    fs = 2400.0
    frame, _ = _frame(rng)
    for cfo in (72.0, -72.0):
        y = apply_cfo(frame, cfo, fs)
        r = estimate_cfo_timing(y, 16, 16, fs)
        assert abs(r.cfo_hz - cfo) < 2.0


def test_rejects_too_short():
    with pytest.raises(ValueError):
        estimate_cfo_timing(np.zeros(10, complex), 16, 16, 2400.0)


def test_impulse_does_not_veto_weak_preamble():
    """The energy guard is median-relative: one static crash must not zero the true
    preamble's metric (prd_acquisition_gate.md review F5 — the old max-relative guard
    guaranteed a miss whenever an impulse >~2x floor-energy shared the window)."""
    rng = np.random.default_rng(5)
    ls, m, fs = 16, 16, 2400.0
    pre = make_repeated_preamble(ls, m)
    noise = (rng.standard_normal(4000) + 1j * rng.standard_normal(4000)) / np.sqrt(2)
    rx = noise.copy()
    rx[1000:1000 + pre.size] += 1.0 * pre          # preamble at ~0 dB per-sample
    rx[3000:3060] += 8.0 * (rng.standard_normal(60) + 1j * rng.standard_normal(60))  # crash
    acq = estimate_cfo_timing(rx, ls, m, fs)
    assert abs(acq.timing - 1000) < ls, f"impulse vetoed the preamble (timing={acq.timing})"


def test_metric_median_is_low_on_noise_and_beaten_by_preamble():
    """The CFAR pair: on noise the peak/median ratio stays small; with a preamble the
    peak clears the trace median by a wide margin. (The shipped k comes from the ROC
    sweep; this pins the mechanism, not the threshold.)"""
    rng = np.random.default_rng(6)
    ls, m, fs = 16, 16, 2400.0
    noise = (rng.standard_normal(6000) + 1j * rng.standard_normal(6000)) / np.sqrt(2)
    a_noise = estimate_cfo_timing(noise, ls, m, fs)
    assert a_noise.metric_median > 0.0
    ratio_noise = a_noise.metric / a_noise.metric_median

    pre = make_repeated_preamble(ls, m)
    sig = noise.copy()
    sig[2000:2000 + pre.size] += 2.0 * pre
    a_sig = estimate_cfo_timing(sig, ls, m, fs)
    ratio_sig = a_sig.metric / a_sig.metric_median
    assert ratio_sig > 3 * ratio_noise, (ratio_noise, ratio_sig)


def _burst_in_silence(rng, ls=16, m=16, start=1500, ndata=1200, n=4000, floor=0.0):
    """A keyed burst -- repeated preamble then random payload, as every frame the OTA
    emits -- inside a window that is digitally silent (``floor=0``) or carries a white
    floor ``floor`` (amplitude) below the unit-power signal."""
    pre = make_repeated_preamble(ls, m)
    data = (1 - 2 * rng.integers(0, 2, ndata)).astype(complex)
    rx = np.zeros(n, dtype=complex)
    rx[start:start + pre.size] = pre
    rx[start + pre.size:start + pre.size + ndata] = data
    if floor:
        rx = rx + floor * (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    return rx, pre.size


@pytest.mark.parametrize("floor_db", [None, 40.0, 60.0, 80.0])
@pytest.mark.parametrize("gate", ["legacy", "peak"])
def test_empty_recording_guard_still_suppresses_edge_peak(floor_db, gate):
    """The guard's original purpose: a keyed burst inside true silence (or a window whose
    only floor is 40-80 dB down, a sound-card loopback or a bench capture) must sync to the
    burst, not to a 0/0 edge cell -- the window of a few samples at the burst's keying edge
    whose metric is a signal-times-tail cross term over a tail-squared denominator, and
    which reads 1e6 on a digitally silent frame (`acq_gate_validation_2026-09-27.md`). The
    shipped legacy rule handles it through its max-relative branch; the peak-relative
    candidate zeros every cell below 2% of the window's peak energy, which is what those
    cells are. The burst carries a payload after its preamble, as every OTA frame does; a
    preamble-only burst is a shape the modem never emits, and the cells at the end of a
    preamble followed by silence are a legitimate partial plateau, not this pathology.
    """
    rng = np.random.default_rng(7)
    ls, m, fs = 16, 16, 2400.0
    floor = 0.0 if floor_db is None else 10 ** (-floor_db / 20.0)
    rx, npre = _burst_in_silence(rng, ls, m, floor=floor)
    acq = estimate_cfo_timing(rx, ls, m, fs, gate=gate)
    # The repeated preamble's plateau is ambiguous to ~ls (documented); the guard's job
    # is only that the lock lands ON the preamble, not on an edge cell outside it.
    assert 1500 - ls <= acq.timing <= 1500 + ls, f"edge peak won (timing={acq.timing})"
    assert acq.metric <= 1.05, f"0/0 pathology returned (metric={acq.metric})"


def test_the_gate_rules_are_what_they_say_and_peak_at_0_05_is_the_default():
    """``gate="peak"`` -- THE DEFAULT since 2026-09-28 (`acq_gate_validation_2026-09-28.md`,
    every falsifier V0-V6 holding at ENERGY_GATE_FLOOR_FRAC = 0.05) -- is
    ENERGY_GATE_FLOOR_FRAC*max(R). ``gate="legacy"``, the detector every on-air decode up to
    2026-09-27 and every FER_SURFACE_CHAIN_LEGACY row was made with, is 0.5*median(R) on a
    window with a floor and 0.5*max(R) when the median is under 2% of the peak. ``gate="cs"``
    has no bar. Pinned numerically against the formulas, on both legacy branches; the
    fraction is pinned at the validated value (0.02 lost three short-frame blocks, 0.05 lost
    none -- a different number is a different receiver); an unknown rule is refused."""
    from modem.acquisition import DEFAULT_ACQ_GATE, ENERGY_GATE_FLOOR_FRAC, energy_gate_bar
    assert DEFAULT_ACQ_GATE == "peak" and ENERGY_GATE_FLOOR_FRAC == 0.05
    rng = np.random.default_rng(8)
    R_floor = rng.uniform(0.9, 1.1, 5000)          # a window that is mostly floor ...
    R_floor[2000:2240] = 20.0                      # ... with the signal 13 dB above it
    assert np.median(R_floor) > 0.02 * R_floor.max()
    assert energy_gate_bar(R_floor, gate="legacy") == pytest.approx(0.5 * np.median(R_floor))
    R_quiet = R_floor.copy(); R_quiet[R_quiet < 2.0] *= 1e-3   # median < 2% of max
    assert np.median(R_quiet) < 0.02 * R_quiet.max()
    assert energy_gate_bar(R_quiet, gate="legacy") == pytest.approx(0.5 * R_quiet.max())
    for R in (R_floor, R_quiet):
        assert energy_gate_bar(R, gate="peak") == energy_gate_bar(R)
        assert energy_gate_bar(R, gate="peak") == pytest.approx(0.05 * R.max())
        assert energy_gate_bar(R, gate="cs") == 0.0
    assert energy_gate_bar(np.zeros(100)) == 0.0 and energy_gate_bar(np.zeros(100), gate="legacy") == 0.0
    with pytest.raises(ValueError, match="acquisition gate"):
        energy_gate_bar(R_floor, gate="median")
    # And through the detector: a mostly-quiet window at high SNR where every rule agrees.
    ls, m, fs = 16, 16, 2400.0
    rx, npre = _burst_in_silence(rng, ls, m, floor=0.03)     # floor ~30 dB down
    a = estimate_cfo_timing(rx, ls, m, fs)
    for g in ("legacy", "peak", "cs"):
        b = estimate_cfo_timing(rx, ls, m, fs, gate=g)
        assert abs(b.timing - 1500) <= ls, g
    assert a.timing == estimate_cfo_timing(rx, ls, m, fs, gate="peak").timing


def test_the_cs_metric_is_bounded_and_kills_the_edge_cell_by_construction():
    """The second 2026-09-28 candidate: ``|P|^2/(R1*R2)`` is <= 1 everywhere (Cauchy-Schwarz),
    so the keying-edge cell -- whose legacy metric is a signal-times-tail cross term over a
    tail-squared denominator -- cannot exceed the plateau. Pinned on a burst in digital
    silence with NO bar: the max of the raw cs trace is on the preamble and <= 1 + 1e-9.
    Selectable only: on `good` fading it trades single blocks with the shipped rule
    (`acq_gate_validation_2026-09-28.md`), so it is not the default."""
    from modem.acquisition import _sliding_sum
    rng = np.random.default_rng(10)
    ls, m, fs = 16, 16, 2400.0
    ndata = 1200
    rx, npre = _burst_in_silence(rng, ls, m, ndata=ndata, floor=0.0)
    # A keyed burst's last samples are the pulse-shaping tail, not full-amplitude symbols:
    # ramp the final 50 samples down 40 dB, as the RRC tail does at the audio rate.
    end = 1500 + npre + ndata
    assert rx[end - 1] != 0 and rx[end] == 0
    rx[end - 50:end] *= np.linspace(1.0, 0.01, 50)
    acq = estimate_cfo_timing(rx, ls, m, fs, gate="cs")
    assert acq.metric <= 1.0 + 1e-9 and abs(acq.timing - 1500) <= ls
    span = (m - 1) * ls
    c = np.conj(rx[:-ls]) * rx[ls:]
    P = _sliding_sum(c, span)
    R1 = _sliding_sum(np.abs(rx[:-ls]) ** 2, span); R2 = _sliding_sum(np.abs(rx[ls:]) ** 2, span)
    cs = np.abs(P) ** 2 / (R1 * R2 + 1e-12)
    legacy = np.abs(P) ** 2 / (R2 ** 2 + 1e-12)
    assert cs.max() <= 1.0 + 1e-9
    assert legacy.max() > 10.0                     # the 0/0 edge pathology, un-gated
    assert abs(int(np.argmax(legacy)) - 1500) > ls  # ... which wins the argmax without a bar
    assert abs(int(np.argmax(cs)) - 1500) <= ls    # cs needs no gate to land on the preamble


@pytest.mark.parametrize("gate,keeps", [("legacy", False), ("peak", True), (None, True)])
def test_the_legacy_gate_loses_a_faded_preamble_under_a_strong_frame_and_the_peak_rule_keeps_it(gate, keeps):
    """The defect the peak-relative rule fixes (`chain_surface_aligned_2026-09-27.md` B): on a
    mostly-quiet window at high SNR the legacy detector's max-relative branch zeros any
    preamble more than 3 dB below its own frame's energy peak, and the argmax lands in the
    payload. Here the preamble is 8 dB below the payload (a fade dip on the first symbols),
    the floor 30 dB down: the peak rule keeps it and the legacy rule loses it. The legacy
    row stays so the defect remains visible in the selectable rule, and the ``None`` row pins
    that the DEFAULT is the rule that keeps it (2026-09-28) -- if that row fails, the default
    moved back."""
    rng = np.random.default_rng(9)
    ls, m, fs = 16, 16, 2400.0
    rx, npre = _burst_in_silence(rng, ls, m, start=1500, ndata=1500, n=6000, floor=0.03)
    rx[1500:1500 + npre] *= 10 ** (-8.0 / 20.0)             # the preamble in a dip
    acq = estimate_cfo_timing(rx, ls, m, fs) if gate is None else estimate_cfo_timing(rx, ls, m, fs, gate=gate)
    if keeps:
        assert abs(acq.timing - 1500) <= ls, f"{gate}: the faded preamble was gated (timing={acq.timing})"
    else:
        assert abs(acq.timing - 1500) > ls, f"the legacy defect did not reproduce (timing={acq.timing})"


# --- Task 1.6 (review 2026-08-29): CFAR statistic under sparse/impulsive noise ------ #
# The energy guard zeros ~95 % of the metric trace on an impulsive window; the excluded-
# peak median then landed on a zeroed cell (metric_median == exactly 0) and cfar_ratio
# blew up through the 1e-12 clamp to ~1e10 — the gate AND the Chase feed passed every
# static crash (fresh artifact: noise_impulsive q50 7.5e9–1.3e10; reviewer's repro
# seed 1_000_000*4+0 on a 4 s window). Fix: the OS-CFAR noise reference is the median
# over cells that SURVIVED the energy gate; too few survivors -> ratio comes out LOW
# (gate fires, decode skipped — safe on a mostly-silence/impulse window).


def _impulsive_noise_bb(secs: float, i: int, fs: float) -> np.ndarray:
    """Symbol-rate copy of run_acq_gate_roc.py's noise_impulsive recipe, at ``fs``:
    AWGN floor at 0.01 RMS plus 1–3 static crashes (10–50 ms, 3–20× floor)."""
    rng = np.random.default_rng(1_000_000 * int(secs) + i)
    n = (rng.standard_normal(int(secs * fs)) + 1j * rng.standard_normal(int(secs * fs)))
    n *= 0.01 / np.sqrt(2)
    for _ in range(rng.integers(1, 4)):
        at = int(rng.integers(0, n.size - int(fs)))
        width = int(rng.uniform(0.010, 0.050) * fs)
        amp = rng.uniform(3, 20)
        n[at:at + width] += amp * 0.01 * (
            rng.standard_normal(width) + 1j * rng.standard_normal(width)) / np.sqrt(2)
    return n.astype(complex)


def test_cfar_ratio_finite_and_modest_under_impulsive_noise():
    """Defect scenario (task 1.6, acceptance a): the reviewer's exact impulsive recipe.
    Pre-fix, cfar_ratio explodes to ~1e10 because metric_median collapses to exactly 0.
    Post-fix it must be FINITE and MODEST — assert an order-of-magnitude bound, not an
    exact value (the impulsive leg is fail-open by design; the point is no 1e-12-clamp
    saturation). The reviewer's cited seed is 1_000_000*4+0 on a 4 s window."""
    ls, m, fs = 16, 16, 2400.0
    acq = estimate_cfo_timing(_impulsive_noise_bb(4.0, 0, fs), ls, m, fs)
    assert np.isfinite(acq.metric_median)
    assert np.isfinite(acq.cfar_ratio), acq.cfar_ratio
    # Order-of-magnitude bound: pre-fix this was ~5e10; a healthy statistic on a window
    # with no preamble sits in the ~1–200 range across all impulsive seeds.
    assert acq.cfar_ratio < 1e4, f"cfar_ratio still saturating ({acq.cfar_ratio:.3e})"
    # Sweep the recipe: no seed may blow past a modest bound (was 20/40 > 1e6 pre-fix).
    ratios = [estimate_cfo_timing(_impulsive_noise_bb(4.0, i, fs), ls, m, fs).cfar_ratio
              for i in range(40)]
    assert all(np.isfinite(r) for r in ratios)
    assert max(ratios) < 1e4, f"impulsive sweep max still exploded ({max(ratios):.3e})"


def test_too_few_survivors_gives_low_ratio_not_explosion():
    """The degenerate core of the defect (task 1.6): when the energy gate leaves too few
    surviving reference cells to establish a noise floor, the window cannot be trusted, so
    the ratio must come out LOW (≈1) — the gate fires, the decode is skipped. A single
    ~40 ms impulse in an otherwise digitally-silent window is exactly that case (the
    argmax locks to the impulse, not a preamble)."""
    ls, m, fs = 16, 16, 2400.0
    rng = np.random.default_rng(11)
    rx = np.zeros(4000, dtype=complex)          # digitally silent except one crash
    rx[2000:2100] = 5.0 * (rng.standard_normal(100) + 1j * rng.standard_normal(100))
    acq = estimate_cfo_timing(rx, ls, m, fs)
    assert np.isfinite(acq.cfar_ratio)
    assert acq.cfar_ratio <= 2.0, (
        f"too-few-survivors window must gate (ratio {acq.cfar_ratio:.3e}), not fail open")


def test_real_preamble_at_the_probe_point_keeps_high_ratio_in_awgn():
    """Field-regression regime (task 1.6, acceptance b): a genuine preamble at the probe
    point (realised −3.23 dB@4k; the label was −8 dB before the P1 conversion fix) in
    AWGN must keep a HIGH cfar_ratio through the deployed 48 kHz chain, well clear of the
    AWGN noise ceiling — the fix must not disturb the −8 dB design point the 113/113
    field regression pins (prd_acquisition_gate.md §7). Measured through OTALink._detect,
    the same statistic the gate reads."""
    from arq.frame import Frame, FrameType
    from arq.link import AdaptiveLink
    from channel_sim.awgn import snr4k_noise_var, tx_power

    link = AdaptiveLink()
    ol = link.link(link.anchor).ota
    frame = Frame(type=FrameType.KEEPALIVE, session_id=7, seq=0, payload=b"")
    audio, _ = link.transmit([frame])
    # The probe level, stated honestly (P1 item 1.2, engineering review 2026-09-05 R3).
    # prd_acquisition_gate.md §6.5's *intent* is "3 dB below the deepest live breakpoint" (anchor ~ -5 dB => -8 dB),
    # but the pre-P1 line converted with the symbol rate's 4000/2400 factor on 48 kHz REAL
    # audio and took the power across the keying silence, so this guard has always probed at
    # a realised -3.23 dB@4k on the active-power basis (-4.66 dB against the silence-diluted
    # power). The label is now what is injected: same physical noise, honest number.
    # Moving the probe to a TRUE -8 dB is a design change, not a defect fix -- no k in
    # prd_acquisition_gate.md §6's window passes there (interpolated signal min ~8.6 vs the
    # noise max 27.7), so the gate itself would have to move. Routed to the owner as an open
    # question (P1 D-5); no k is changed here.
    PROBE_SNR4K_DB = -3.23
    sig_p = tx_power(audio)   # ACTIVE power -- the keying silence must not dilute the reference
    sd = float(np.sqrt(snr4k_noise_var(sig_p, PROBE_SNR4K_DB, link.fs, band="real")))
    ratios = []
    for seed in range(4):
        rng = np.random.default_rng(42 + seed)
        pad0 = rng.standard_normal(int(1.0 * link.fs)) * sd
        pad1 = rng.standard_normal(int(1.0 * link.fs)) * sd
        y = np.concatenate([pad0, audio + rng.standard_normal(audio.size) * sd, pad1])
        _bb, acq = ol._detect(y)
        ratios.append(acq.cfar_ratio)
    # AWGN noise ceiling here is ~10 (ROC noise_awgn q50 ≈ 9); a real preamble at this
    # level
    # clears it by a wide margin (fresh artifact: −8 dB signal min 33.06). Assert the
    # protective margin at the shipped gate k (arq.link.ACQ_GATE_K_RECOMMENDED = 30):
    # a −8 dB preamble must stay ABOVE the gate, not merely above the noise.
    assert min(ratios) > 30.0, f"probe-point preamble ratio collapsed ({min(ratios):.2f})"
