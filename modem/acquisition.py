"""Preamble-based frame sync + carrier-frequency-offset acquisition.

The one genuinely new algorithm block that over-the-air operation needs and the
offline sim didn't (docs/ota_test_plan.md): two independent radios have a
carrier-frequency offset (SSB dial + TCXO error, tens of Hz at HF) that rotates
the constellation and destroys the coherent turbo equalizer unless corrected,
plus an unknown frame-start (timing). This is design.md Phase 1.3.

Method (Schmidl–Cox style, robust and CFO-immune for timing): the frame begins
with a **repeated preamble** — ``M`` copies of a length-``Ls`` PN sequence. At
the RX the adjacent-block autocorrelation

    P(d) = Σ_{m} Σ_k conj(y[d+mLs+k]) · y[d+(m+1)Ls+k]

peaks (relative to the received energy) when ``d`` is the preamble start — this
timing metric is immune to CFO because it correlates the signal with a
delayed copy of *itself*. The CFO then falls straight out of the phase:

    CFO = angle(P) / (2π · Ls / fs)          (unambiguous for |CFO| < fs/(2Ls))

Short ``Ls`` widens the unambiguous range; many repeats ``M`` average down the
noise. Ls=16, M=16 at 2400 sps gives a ±75 Hz capture range with ~0.1 Hz accuracy.
That is **less** than the ±150 Hz dial offset two HF radios can present
(``channel_sim/profiles.py`` enforces ±150): outside ±75 Hz the estimate wraps
silently to a wrong value at a healthy metric (+120 Hz reads −32.9 Hz at 0.982).
``OTALink`` resolves the wrap by scanning the ±1 alias candidates
(``OTALinkConfig.cfo_wrap_candidates``, P2 2.7); ``Ls`` is not widened because
the timing plateau grows with it. A residual sub-Hz CFO is absorbed by the
decision-directed channel tracker (it looks like a very slow fade).

Not yet handled (follow-on, flagged): **sample-clock offset** (a slow symbol-
timing drift across a long frame from the two sound cards' ppm difference) — a
timing-tracking loop is the next acquisition increment.
"""

from __future__ import annotations

import numpy as np

from fec.wire_rng import wire_rng  # W-v5 B1: wire constants from frozen tables

__all__ = [
    "make_repeated_preamble",
    "estimate_cfo_timing",
    "apply_cfo",
    "AcquisitionResult",
]


def make_repeated_preamble(ls: int, m: int, seed: int = 0xACE1) -> np.ndarray:
    """``m`` repeats of a length-``ls`` PN BPSK sequence (±1)."""
    rng = wire_rng(seed)
    s = (1 - 2 * rng.integers(0, 2, ls)).astype(complex)
    return np.tile(s, m)


def _sliding_sum(x: np.ndarray, w: int) -> np.ndarray:
    """Sum of each length-``w`` window; out[d] = sum(x[d:d+w]). Length N-w+1."""
    c = np.concatenate([[0], np.cumsum(x)])
    return c[w:] - c[:-w]


class AcquisitionResult:
    def __init__(self, timing: int, cfo_hz: float, metric: float,
                 metric_median: float = 0.0):
        self.timing = timing
        self.cfo_hz = cfo_hz
        # Normalized Schmidl-Cox correlation peak, ≈[0, 1]. It exceeds 1 where the
        # leading sub-block carries more energy than the second (a burst edge or an
        # impulse) — measured 1.1391 — because R is the sliding energy of the second
        # block only. The bound is not load-bearing: the detection statistic is
        # `metric / metric_median`, which is scale-free.
        self.metric = metric
        # OS-CFAR noise reference: median of the metric trace over the cells that
        # SURVIVED the energy gate (nonzero metric), with the peak neighbourhood
        # excluded (docs/reference/prd_acquisition_gate.md §4.1/§4.4). peak/median is
        # scale-free and self-calibrates across window lengths and non-AWGN band
        # noise, where any absolute threshold on `metric` would not. Ranking only
        # surviving cells (never the guard-zeroed ones) keeps the reference finite
        # under sparse/impulsive noise; a too-sparse window returns metric_median =
        # metric so cfar_ratio ≈ 1 (the gate fires — safe on mostly-silence/impulses).
        self.metric_median = metric_median

    @property
    def cfar_ratio(self) -> float:
        """Peak over trimmed-median — THE detection statistic. One definition: the ROC
        that calibrates k and the gate that enforces k must compute the same number."""
        return self.metric / max(self.metric_median, 1e-12)

    def __repr__(self):
        return f"AcquisitionResult(timing={self.timing}, cfo_hz={self.cfo_hz:.3f})"


#: The ``gate="peak"`` bar as a fraction of the window's PEAK sliding energy: cells with
#: ``R < ENERGY_GATE_FLOOR_FRAC * max(R)`` have their timing metric zeroed. −13 dB. What it
#: must veto is the self-correlation peak at the burst's keying edge: the cells whose second
#: block holds only the last symbols of the burst (or its RRC tail) read a metric above the
#: preamble plateau's ≈1 — 1.2 with 1% of the peak energy inside, 1e6 in digital silence
#: (`acq_gate_validation_2026-09-27.md`) — and win the argmax once the noise floor no longer
#: fills them (≳ +18 dB@4k on a SHORT frame, or any near-silent bench window). 0.02 was
#: picked first on that document's `eps` and `silence` legs and lost 3 blocks of ~23 000 on
#: the ladder leg: rungs 0/v4-1 at ≥ +18 dB@4k, where the end-of-burst cell of a 0.44 s frame
#: carries 2.0–3.4% of the peak energy and still reads 1.05–1.11 against a 0.99 plateau.
#: 0.05 clears it — every falsifier V0–V6 holds, block-identical to the legacy gate on `good`
#: and AWGN, 665/14 over the ladder, 36/0 on 1437 real frame slots
#: (`acq_gate_validation_2026-09-28.md`) — and is the shipped value. It gates only a preamble
#: more than 13 dB under its own frame's energy peak: on the CCIR two-tap profiles a bar of
#: 0.07·max at +20 dB cost 0/48 preambles and 0.14·max cost 3/48
#: (`chain_surface_aligned_2026-09-27.md` "gatek"), and below ~+10 dB@4k it is under the
#: noise floor and inert, so the low end of every rung is untouched by construction.
ENERGY_GATE_FLOOR_FRAC: float = 0.05


ACQ_GATES: tuple[str, ...] = ("legacy", "peak", "cs")

#: The shipped rule since the 2026-09-28 landing of the conditional 2026-09-27 owner gate:
#: peak-relative at `ENERGY_GATE_FLOOR_FRAC`. ``"legacy"`` stays selectable
#: (`OTALinkConfig.acq_gate`, `RungLink(acq_gate="legacy")`) -- it is the receiver every
#: decodes.json up to 2026-09-27 and every `FER_SURFACE_CHAIN_LEGACY` row was made with.
DEFAULT_ACQ_GATE: str = "peak"


def energy_gate_bar(R: np.ndarray, *, gate: str = DEFAULT_ACQ_GATE) -> float:
    """The sliding-energy bar below which the timing metric is zeroed (0.0 = no gate).

    ``gate="peak"`` — THE SHIPPED RULE since 2026-09-28 — is ``ENERGY_GATE_FLOOR_FRAC *
    max(R)``, validated across the coherent ladder, `poor`/flutter, impulsive noise,
    near-silent windows and every coherent real capture with the falsifiers written first
    (`acq_gate_validation_2026-09-27.md` at 0.02, where two fired on three short-frame blocks;
    `acq_gate_validation_2026-09-28.md` at 0.05, where none fired). ``gate="legacy"`` is
    ``0.5 * median(R)`` unless ``median(R) < 0.02 * max(R)``, then ``0.5 * max(R)``: the
    detector every on-air decode in the sounding corpus up to 2026-09-27 and every
    `FER_SURFACE_CHAIN_LEGACY` row was made with, kept selectable so those stay reproducible.
    ``gate="cs"`` has NO bar (returns 0.0): it bounds the metric instead — see
    :func:`estimate_cfo_timing`. Measured on the twelve ladder cells around the three blocks
    0.02 lost and NOT taken further: with no bar it trades single blocks either way on `good`
    fading (G vs L 2/2, C vs F 1/3) where the 0.05 bar is block-identical to the legacy rule.

    Why the legacy rule was a defect (`chain_surface_aligned_2026-09-27.md` part B): its
    max-relative branch was written for a DIGITALLY SILENT recording ("median ≈ 0"), but a
    listen window that is two-thirds noise floor at +15 dB@4k also satisfies it — the median
    IS the floor and the floor is below 2% of the frame's peak energy. On that branch a
    fading preamble only has to sit more than 3 dB below its own frame's energy peak to be
    zeroed, and the argmax lands in the payload: 0/96 frames grossly mis-acquired at
    +8 dB@4k on ``ccir_moderate`` and 20–40% from +12 dB up, every one on the max branch,
    none on the median branch; it never happens on AWGN because AWGN has no dip. The other
    half of the same line — ``0.5 * median(R)`` — is below the keying edge's partial-window
    energy once the floor is ~30 dB down, and admits the 0/0 edge peak (22/48 frames on
    AWGN at +26 dB). So one line carried two opposite failures.

    Why the replacement is peak-relative and NOT the ``k·median(R)`` that document proposed
    (measured there on a listen window that is two-thirds noise, +12…+26 dB@4k only): the
    median of ``R`` is the noise floor only while noise fills most of the window. A window
    cut tightly around a burst (`decode_sounding_session.block_audio`: airtime + 1 s, so a
    20 s burst is 95% of it) has a median AT the signal level, and any ``k ≥ 1`` bar then
    zeros the whole trace and the argmax lands at sample 0 — `test_estimate_cfo_accurate`
    fails at once. And at the low end a floor-level preamble is only ``1 + SNR_mf`` times the
    floor (2.5× at 0 dB@4k, rung 3's own floor), so ``k = 4`` gates the anchor exactly where
    a session opens. A peak-relative bar has neither failure: it is inert below ~+15 dB@4k
    (the bar falls under the floor), and above it a preamble only has to be within 20 dB of
    its own frame's peak. Against impulsive noise it is no worse than the legacy rule
    anywhere and better above a +20 dB (5 ms) crash, where the legacy rule flipped to its
    max branch and vetoed everything but the crash.
    """
    if gate not in ACQ_GATES:
        raise ValueError(f"acquisition gate {gate!r} is not one of {ACQ_GATES}")
    if gate == "cs":
        return 0.0
    rmax = float(R.max())
    if rmax <= 0.0:
        return 0.0
    if gate == "legacy":
        rmed = float(np.median(R))
        return 0.5 * rmed if rmed > 0.02 * rmax else 0.5 * rmax
    return ENERGY_GATE_FLOOR_FRAC * rmax


def estimate_cfo_timing(
    rx: np.ndarray, ls: int, m: int, fs: float, search_start: int = 0, *,
    gate: str = DEFAULT_ACQ_GATE,
) -> AcquisitionResult:
    """Estimate frame-start timing and CFO from a repeated preamble.

    Parameters
    ----------
    rx:
        Received symbol-rate samples containing the repeated preamble.
    ls, m:
        Preamble sub-sequence length and repeat count (must match the TX).
    fs:
        Sample rate (symbol/chip rate), Hz.
    search_start:
        First index to consider as the frame start.
    gate:
        The energy-gate bar (see :func:`energy_gate_bar`): ``"peak"``, the shipped rule,
        ``"legacy"``, the pre-2026-09-28 rule, or ``"cs"``, the Cauchy–Schwarz-bounded
        metric ``|P|² / (R₁·R₂)`` with no bar at all — ``R₁`` is the FIRST block's sliding
        energy, so the metric is ≤ 1 everywhere and the keying-edge cell (block 1 in the
        payload, block 2 holding only the burst's tail) reads ``≤ E_overlap / R₁``, a small
        fraction of the plateau, instead of the ``E_signal / E_tail`` blow-up the second-block-
        only normalisation gives it (1.05–1.11 on the three blocks that fired the 0.02 gate's
        falsifiers, 1e6 in digital silence). Same plateau, ``(S/(S+N))²``, as the legacy metric.
    """
    rx = np.asarray(rx, dtype=complex)
    n = rx.shape[0]
    span = (m - 1) * ls  # correlation length
    if n < m * ls + search_start:
        raise ValueError("rx too short for the preamble")

    # c[j] = conj(y[j]) * y[j+Ls]; P(d) = sum of c over [d, d+span).
    c = np.conj(rx[: n - ls]) * rx[ls:]
    energy = np.abs(rx[ls:]) ** 2
    P = _sliding_sum(c, span)
    R = _sliding_sum(energy, span)
    if gate == "cs":
        R1 = _sliding_sum(np.abs(rx[: n - ls]) ** 2, span)
        metric = np.abs(P) ** 2 / (R1 * R + 1e-12)
    else:
        metric = np.abs(P) ** 2 / (R**2 + 1e-12)
    metric[:search_start] = 0.0

    # Energy gate: the normalized metric is ill-conditioned where the window is
    # near-silent — a handful of samples self-correlate to ≈1 (0/0). With a long
    # *silent* leading/trailing gap (a keyed recording with no noise floor) that
    # produces a spurious unity peak at the burst edge. The shipped bar is the peak-relative
    # rule (2026-09-28); see `energy_gate_bar` for the two-sided defect the legacy median/max
    # rule carries on a fading window above ~+12 dB@4k and for the validation that moved the
    # default. Every rule stays selectable per link (`OTALinkConfig.acq_gate`).
    # Known residual, deliberate: energy cannot separate a floor-level preamble from an
    # above-floor coherent hum, so a *strong* in-band tone can win the argmax in
    # ungated calls (the old max-relative bar vetoed that case but broke
    # deep-SNR-with-impulses, which is the mission). The gate-armed paths recover via
    # tone-subtraction escalation; wiring that escalation into ungated in-session
    # acquisition is the recorded follow-up.
    bar = energy_gate_bar(R, gate=gate)
    if bar > 0.0:
        metric[R < bar] = 0.0

    d = int(np.argmax(metric))
    peak = float(metric[d])
    cfo = float(np.angle(P[d]) / (2 * np.pi * ls / fs))
    # OS-CFAR noise reference: median over the cells that SURVIVED the energy gate
    # (nonzero metric), with the peak's ±span and the pre-search region excluded
    # (review 2026-08-29 task 1.6, docs/reference/prd_acquisition_gate.md §4.1/§4.4).
    # The reference MUST be taken over surviving cells only. Under sparse/impulsive
    # band noise the energy gate zeros ~95 % of the trace (one static crash keeps only
    # its own high-energy cluster); a median over the *whole* excluded set then lands
    # on a zeroed cell, metric_median collapses to exactly 0, and cfar_ratio explodes
    # through the 1e-12 clamp to ~1e10 — the gate and the Chase feed pass every static
    # crash on the QRN-heavy bands NVIS lives on. Restricting the reference to
    # survivors is standard ordered-statistic CFAR: rank only the cells that carry a
    # real noise/clutter estimate, never the guard-zeroed ones.
    lo, hi = max(0, d - span), min(metric.size, d + span)
    keep = np.ones(metric.size, dtype=bool)
    keep[lo:hi] = False
    keep[:search_start] = False
    survivors = keep & (metric > 0.0)
    n_survivors = int(np.count_nonzero(survivors))
    # Degenerate case, handled explicitly and SAFELY: too few surviving reference
    # cells (a window that is mostly silence or impulses) cannot establish a noise
    # reference, so the ratio must come out LOW — the gate fires, the decode is
    # skipped, which is the correct call on such a window (any lock landed on an
    # impulse, not a preamble). `min_ref = span` (one preamble-span of reference
    # cells, geometry-tied and window-length-independent) is the floor. Setting
    # metric_median = peak forces cfar_ratio -> ~1.0, safely below any usable k.
    # The digitally-silent recording (median(R) ≈ 0, the max-relative branch above)
    # still keeps its 0/0 edge-peak protection: it takes this same LOW-ratio path,
    # so a keyed burst inside true silence syncs to the burst without a spurious
    # detection on the silent tail.
    # ONE concrete behaviour change from the old fail-open, flagged for the owner (a
    # QRN-band regression risk, so findable here): a GENUINE preamble co-windowed with a
    # strong static crash (an impulse ≥ ~50× the median sliding energy trips the
    # max-relative bar above, which zeros the lower-energy preamble cells) leaves
    # survivors < span, so this path GATES it. The old code fell open and attempted the
    # decode — but that decode was locked to the impulse, not the preamble, so it could
    # not have delivered; the gate makes the (correct) skip explicit rather than lucky.
    if n_survivors >= span:
        med = float(np.median(metric[survivors]))
    else:
        med = peak
    return AcquisitionResult(timing=d, cfo_hz=cfo, metric=peak,
                             metric_median=med)


def apply_cfo(x: np.ndarray, cfo_hz: float, fs: float) -> np.ndarray:
    """Rotate ``x`` by ``cfo_hz`` (use −estimate to de-rotate)."""
    x = np.asarray(x, dtype=complex)
    n = np.arange(x.shape[0])
    return x * np.exp(1j * 2 * np.pi * cfo_hz * n / fs)
