"""Full over-the-air link: one path from bits to real audio and back.

This is the bridge item (docs/archive/acquisition_progress.md §Next.1): compose the
already-validated pieces into a single end-to-end chain that a real pair of
radios could actually run, and fold the acquisition preamble into the frame.

    TX:  message
         -> TurboLink.modulate            (LDPC + interleave + spread + framing,
                                            symbol/chip stream, docs/turbo_link)
         -> [repeated acquisition preamble | turbo stream]   (one symbol stream)
         -> PassbandModem.to_audio        (RRC + upconvert -> real SSB audio,
                                            the WAV the FTX-1F transmits)

    channel (external): SSB filters + HF multipath + Doppler + a carrier-
                        frequency offset from two independent radios' dials/TCXOs
                        + real AWGN. All of it is *real audio*.

    RX:  PassbandModem downconvert + matched filter   (complex baseband)
         -> estimate_cfo_timing            (Schmidl-Cox on the repeated preamble:
                                            coarse frame timing + CFO, Hz)
         -> de-rotate by -CFO              (kills the constellation spin that
                                            would otherwise wreck the coherent
                                            turbo equalizer)
         -> fine symbol timing             (correlate the *unique* turbo PN
                                            preamble -> sample-exact frame start,
                                            free of the repeated preamble's
                                            Ls-symbol periodic ambiguity)
         -> decimate to symbol rate
         -> TurboLink.demodulate           (turbo equalize + LDPC decode)

Why two timing steps. The repeated preamble gives a CFO-immune *coarse* timing
(a broad correlation plateau) and the CFO itself, but its self-similarity makes
it ambiguous to ±Ls symbols and its plateau peak sits several symbols off the
true frame start. The turbo frame already begins with a long *non-repeating* PN
preamble; correlating against that (after CFO removal) pins the frame start to a
single sample. Nothing new is transmitted for fine timing — it reuses a preamble
the frame already had.

What the equalizer absorbs for free. The radios' SSB crystal filters, the audio
path colouring, and the HF multipath all appear at the RX as one linear channel
in *symbols* after matched-filter decimation; the turbo link's channel estimator
already estimates and equalizes exactly that. So this module adds I/O, a mixer,
and synchronization — not a new equalizer.

Sample-clock drift. Two independent sound cards run a few ppm apart, so the RX
symbol-sampling instant creeps across a long frame (hundreds of ppm ⇒ more than
a full symbol of drift by the end — enough to break the link on its own). The
receiver estimates this with a *pilot-aided linear timing tracker* (``track_
timing``): it walks the frame's known runs (preamble + pilots) left to right,
each local timing search seeded by the running estimate so the between-run drift
stays under half a symbol (unambiguous), then least-squares-fits the timing ramp
and resamples the data at the drifted instants. A single clock *ratio* is the
right model — ppm is effectively constant over one frame. Random sub-symbol
jitter (a Gardner loop's domain) is beyond this linear model and not separately
tracked.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

import numpy as np
from scipy.signal import hilbert

import modem.decode_budget as decode_budget
from .acquisition import DEFAULT_ACQ_GATE, estimate_cfo_timing, make_repeated_preamble
from .passband import PassbandModem, phase_ramp, rx_convolve
from .snr import (PACTOR4_REF_BW, SNR_REPORT_TOL_COHERENT_DB, estimate_snr4k_db, grown_noise_gap,
                  min_report_gap_samples)
from .turbo_link import TurboLink, TurboLinkResult

#: The vectorised timing search; False is the per-candidate loop it replaced, decision-identical (decode speed,
#: `decode_speed_2026-09-29.md`), kept as the reference a comparison sets in-process.
_TRACK_VECTOR = True

__all__ = ["OTALinkConfig", "OTALink", "OTARxInfo"]

# Guard carried on EACH side of the span a windowed matched filter must reproduce
# exactly, in symbols. The receive path indexes the matched-filter output by ABSOLUTE
# sample, so the filter may only be narrowed where nothing reads; this is the safety
# margin around what does. It covers, with room to spare: the fine-timing search (from
# 4 symbols before the coarse timing to 8 symbols past the nominal frame start), the
# timing tracker's +/-half-symbol per-run search and its least-squares drift ramp, the
# T/2 path's half-symbol-early phase, and `_interp`'s +1 sample. 128 symbols is ~16x
# the fine-timing slack and far wider than the sample-clock drift this project has
# measured (<=50 ppm/pair, re-anchored every frame). Deliberately generous: a wider
# guard costs a few percent of an already-small window, while too narrow a guard puts
# silent zeros inside the consumed span.
_MF_GUARD_SYMBOLS = 128


def _subtract_tones(bb: np.ndarray, max_tones: int = 8,
                    min_over_median_db: float = 10.0) -> tuple[np.ndarray, int]:
    """Remove steady carriers from a window by exact tone subtraction.

    A steady carrier is self-similar at every lag, so it floors the whole Schmidl-Cox
    trace and pins the CFAR ratio to ~1 — measured 0/20 CONNECT detections under a
    carrier even 10 dB *below* the signal. Bin-nulling the spectrum is not
    enough here: over a multi-second window the un-tapered carrier leaks far past the
    nulled bins, and the detector is far more tone-sensitive than the equalizer that
    module serves. So: find the strongest spectral line, refine its frequency by
    parabolic interpolation, project out the complex exponential exactly, repeat.
    Leakage-free by construction; on a tone-free window the strongest "line" is one
    frequency of broadband noise/PN whose projected energy is negligible, and the
    ``min_over_median_db`` guard skips subtraction entirely.

    ``max_tones`` 4 -> 8, 2026-09-21, and the reason is a measurement, not a preference.
    The loop is GREEDY and NOT monotone: it subtracts any line clearing the guard without
    asking whether the subtraction helped, so a middle value can be worse than either
    neighbour. Measured at one carrier (2000 Bd, C/S +10 dB, 1660.13 Hz), the post-escalation
    CFAR ratio ran **61.6 / 1.65 / 118.0 / 581.5** at max_tones 2 / 4 / 6 / 8 — the shipped 4
    was a hole. Narrowing the waveform to 2000 baud turned that from a curiosity into a
    regression: swept over 319 carrier frequencies from 500 to 2600 Hz at C/S +10 dB, a CONNECT
    was **gated at 77 of 319 frequencies (24%) with max_tones 4, and at 0 of 319 with 6, 8, 12
    or 16**; at 2400 baud every setting including 4 gated 0 of 319. The false-accept side is
    unchanged in the safe direction: a carrier-squatted EMPTY window (9 frequencies x 2 carrier
    levels x 3 noise seeds) stayed correctly gated at **54 of 54** for every setting and both
    bauds, so nothing was bought by letting more windows through. 8 rather than 6 for margin
    past the non-monotone hole, and because 6 clears the worst measured point by 118 where 8
    clears it by 582. The cost is bounded and falls only on windows that ALREADY fired the
    gate: the loop still stops at the first line under ``min_over_median_db``, so a tone-free
    window pays exactly one FFT as before.
    """
    y = np.asarray(bb, dtype=complex).copy()
    n = y.size
    t = np.arange(n)
    removed = 0
    for _ in range(int(max_tones)):
        spec = np.fft.fft(y)
        p = np.abs(spec)
        k = int(np.argmax(p))
        med = float(np.median(p))
        if med <= 0.0 or 20.0 * np.log10(p[k] / med) < min_over_median_db:
            break
        # Frequency refinement by direct projection maximisation: a parabola on the
        # raw (un-windowed) sinc peak is biased, and the biased residual after
        # subtraction still floors the metric at high carrier levels. Two zoom
        # stages over ±0.6 bin land within ~1e-3 bin — residual < −60 dB.
        f0 = k / n
        span = 0.6 / n
        for _zoom in range(2):
            cand = f0 + np.linspace(-span, span, 13)
            proj = [abs(np.vdot(np.exp(2j * np.pi * fc * t), y)) for fc in cand]
            f0 = float(cand[int(np.argmax(proj))])
            span /= 6.0
        osc = np.exp(2j * np.pi * f0 * t)
        amp = np.vdot(osc, y) / n                                # exact LS projection
        y -= amp * osc
        removed += 1
    return y, removed


def _grid_periodogram(grid: np.ndarray, ks: np.ndarray, ps: np.ndarray, symbol_rate: float) -> np.ndarray:
    """``|Σ_k ps[k]·exp(−j2π·g·ks[k]/Rs)|²`` at every point ``g`` of a uniform ``grid``.

    The grid is uniform, so the point ``i = bJ + j`` factors as ``exp(−j2π(g₀ + bJΔ)k/Rs)·exp(−j2π·jΔ·k/Rs)``: two
    small tables of exponentials and one matrix product instead of ``points × |ks|`` exponentials (WS-R
    algorithms first, 2026-11-06). The factors round where the direct exponent would; every decision over the
    shipped and wide corpora is unchanged (`scripts/validate_fast_convolve.py`)."""
    points = int(grid.size)
    if points == 1:
        return np.abs(np.exp(-2j * np.pi * grid[0] * ks / symbol_rate) @ ps)[None] ** 2
    step = (float(grid[-1]) - float(grid[0])) / (points - 1)
    J = int(math.ceil(math.sqrt(points)))
    nb = -(-points // J)
    w = -2j * np.pi * np.asarray(ks, dtype=float) / symbol_rate               # (K,)
    U = np.exp(np.outer(float(grid[0]) + J * step * np.arange(nb), w)) * ps    # (nb, K): block starts, weighted
    V = np.exp(np.outer(step * np.arange(J), w))                              # (J, K): offsets in a block
    return (np.abs(U @ V.T) ** 2).reshape(-1)[:points]


def _cfo_grid_points(span_hz: float, baseline_s: float, oversample: float,
                     floor_points: int) -> int:
    """Grid points a residual-CFO search over ``+/-span_hz`` needs for this baseline.

    The search maximizes a periodogram of the known symbols' phases; its main lobe is
    ``1/baseline_s`` wide, so a step coarser than ``1/(oversample*baseline_s)`` can step
    over the lobe and the argmax lands on noise (see :class:`OTALinkConfig`). Returns an
    ODD count so the search centre is on the grid — the property that makes a zero
    residual return exactly 0.0 — and never fewer than ``floor_points``, so a frame short
    enough that the shipped constant already satisfies the rule keeps its historical grid.
    """
    if oversample <= 0.0 or baseline_s <= 0.0:
        return int(floor_points)
    pts = int(math.ceil(2.0 * float(span_hz) * float(oversample) * float(baseline_s)))
    pts += 1 if pts % 2 == 0 else 2          # odd, and strictly above the ceil
    return max(int(floor_points), pts)


def _cfo_segments(kk: np.ndarray, baseline_s: float | None,
                  symbol_rate: float) -> list[np.ndarray]:
    """Split known-symbol indices into consecutive spans of at most ``baseline_s``.

    The residual-CFO estimator reads a carrier offset off the known symbols' phase
    ramp; on a fading path that reading is only valid while the channel's own phase is
    still (:class:`OTALinkConfig`, ``fine_cfo_baseline_s``). Bins are equal-width in
    symbol index, so every segment spans at most the bound. ``None`` (or a bound the
    frame already fits inside) returns ONE segment holding every index, i.e. exactly
    the historical whole-frame coherent estimator.

    A segment carrying one lone known symbol has no phase ramp to read: its periodogram
    is flat, and if EVERY segment were flat the argmax would land on the first grid
    point -- a confident wrong answer of ``-span`` Hz. Singletons are therefore merged
    into their neighbour. The ladder's pilots come in clusters of 20, so this is a guard
    against a future geometry, not a case that has been seen.
    """
    n = kk.size
    if baseline_s is None or baseline_s <= 0.0 or n == 0:
        return [np.arange(n)]
    span = float(baseline_s) * float(symbol_rate)
    if kk[-1] - kk[0] <= span:
        return [np.arange(n)]
    bins = np.floor((kk - kk[0]) / span).astype(int)
    edges = np.flatnonzero(np.diff(bins)) + 1
    merged: list[np.ndarray] = []
    for s in (p for p in np.split(np.arange(n), edges) if p.size):
        if merged and (s.size < 2 or merged[-1].size < 2):
            merged[-1] = np.concatenate([merged[-1], s])
        else:
            merged.append(s)
    return merged


@dataclass(frozen=True)
class OTALinkConfig:
    """Acquisition-preamble geometry (in symbols/chips at the modem rate).

    ``ls`` (sub-sequence length) and ``m`` (repeat count) set the Schmidl-Cox
    trade-off: the unambiguous CFO range is ``fs/(2*ls)`` and more repeats
    average down the timing/CFO noise. Ls=16, M=16 at the shipped 2000 baud gives
    **±62.5 Hz** (``OTARxInfo.cfo_capture_hz``) — which is **less than the dial offset
    this project models**: ``channel_sim.profiles.dial_offset_hz`` documents and
    enforces ±150 Hz for two SSB radios' dial + TCXO error. Outside
    the capture range the estimate *wraps* — at 2400 baud a true +120 Hz read −32.9 Hz
    with an unchanged metric (0.982) and CFAR ratio (249), i.e. silently and
    confidently wrong. ``cfo_wrap_candidates`` resolves that receiver-side; the
    geometry itself is not widened because ``ls`` is a wire parameter (both ends must
    agree), so changing it retires every archived station and bench capture.
    ``preamble_seed`` seeds the repeated PN sequence.

    **Why ls stayed 16 through the 2026-09-21 narrowing to 2000 baud, measured.** The
    raw capture range shrank with the baud (±75 → ±62.5 Hz), which looks like it widens
    an existing deficiency. It does not, because the receiver has resolved wraps since
    ``cfo_wrap_candidates`` shipped: the range that actually decodes is
    ``(2*candidates + 1) * capture``, and the measured cliff lands exactly there. Rung 3,
    8 seeds per point, SNR@4k +20 and 0 dB, dial swept past the modelled range:

    ===================  ==============  ====================================
    geometry             resolved bound  decodes / fails
    ===================  ==============  ====================================
    2400 Bd, ls 16       ±225 Hz         8/8 to ±210, 0/8 at ±230
    **2000 Bd, ls 16**   **±187.5 Hz**   **8/8 to ±170, 0/8 at ±190**
    2000 Bd, ls 12       ±250 Hz         8/8 to ±230, 2-3/8 at ±250
    ===================  ==============  ====================================

    So 2000/ls16 covers the ±150 Hz the profiles enforce, with 37.5 Hz of margin
    (75 Hz at 2400 Bd — the margin halved, it did not vanish). Inside ±150 Hz the three
    geometries are not measurably different: over 9 dial offsets × {+20, 0, −3} dB × 8
    seeds, ls 16/m 16 delivered 215/216, ls 12/m 16 213/216, ls 12/m 21 209/216. ls 12
    would buy range only by changing the **wire**, and it buys nothing this link needs.

    **If more range is ever wanted, the lever is ``cfo_wrap_candidates``, not ``ls``** —
    it is receiver-only, so one end may raise it alone. Measured at 2000 Bd / ls 16,
    rung 3, 8 seeds: candidates 2 (resolved ±312.5 Hz) decodes 8/8 at ±190, ±230 and
    ±280 Hz at SNR@4k +20, 0 and −3 dB, where candidates 1 decodes 0/8 at every one of
    them. The default stays 1 because ±187.5 Hz already covers the modelled impairment
    and each extra candidate costs another wrap scan per acquisition.
    """

    ls: int = 16
    m: int = 16
    preamble_seed: int = 0xACE1
    # Prewhitening front end for co-channel-carrier (QRM) robustness. A steady in-band
    # carrier is self-similar at every lag, so it raises a tall Schmidl-Cox plateau the
    # timing detector's argmax picks over the preamble; acquisition — not the equalizer —
    # is the carrier bottleneck (the detector is far more tone-sensitive; §_subtract_tones).
    # Frequency-domain whitening flattens the interferer's spectral spike before acquisition
    # *and* decode — the optimal front end for a known preamble in colored (carrier+noise)
    # interference, and, unlike exact tone subtraction, it handles a REAL spectrally-spread
    # drifting carrier and one sitting on the signal centre. Measured on a real transceiver
    # carrier: raw acquisition holds to −3 dB SIR (already past the sim's 0 dB excision
    # baseline); whitening extends it to ≤ −15 dB SIR, with no clean-channel or deep-SNR
    # regression (docs/bench_results/qrm_bench_ftx1f.md). Off by default pending the fading/HF
    # question (whitening also flattens channel selectivity the equalizer estimates); the
    # owner sets the engage policy (always-on vs tone-triggered).
    whiten_qrm: bool = False
    whiten_smooth_hz: float = 50.0  # PSD-smoothing width: >> carrier width, << signal BW
    # Coarse detector's energy-gate rule (`modem.acquisition.energy_gate_bar`): "peak", the
    # peak-relative bar at `ENERGY_GATE_FLOOR_FRAC` -- the default since 2026-09-28, when the
    # conditional 2026-09-27 owner gate's validation passed at 0.05 (every falsifier V0-V6
    # holds; `acq_gate_validation_2026-09-28.md`) -- or "legacy", the median/max bar every
    # decodes.json up to 2026-09-27 and every `FER_SURFACE_CHAIN_LEGACY` row was made with,
    # which grossly mis-acquires 20-40% of fading frames from +12 dB@4k up on the anchor
    # (`chain_surface_aligned_2026-09-27.md` B). RECEIVER-ONLY; `RungLink(acq_gate="legacy")`
    # rebuilds the old receiver.
    acq_gate: str = DEFAULT_ACQ_GATE
    # Pilot-aided linear sample-clock / timing-drift tracking (two sound cards
    # differ by a few ppm). Estimates a per-symbol timing ramp from the known
    # runs and resamples the data at the drifted instants. Harmless at zero drift
    # (fits ~0 slope), so it is on by default.
    track_timing: bool = True
    # Fine residual-CFO refinement from the known (preamble+pilot) symbols.
    # Schmidl-Cox pins CFO only to ~0.1-0.5 Hz; a spread turbo frame is R symbols
    # longer, so even a few-tenths-Hz residual accumulates enough phase across the
    # frame to break the coherent equalizer (measured: a 0.15 Hz residual kills a
    # spread-8 decode that closes at 0.01 Hz). The known symbols span the whole
    # frame -> a long baseline that resolves the residual far finer than the short
    # acquisition preamble can. On by default; harmless (~0 Hz) with no residual.
    fine_cfo: bool = True
    fine_cfo_range_hz: float = 0.6  # +/- fine residual search span
    fine_cfo_points: int = 121  # grid points (0.01 Hz step at the default range)
    # Wide coarse pre-stage for the residual-CFO search. The 0.6 Hz fine span
    # above assumes Schmidl-Cox pins the coarse CFO to ~0.1-0.5 Hz. Over a real
    # RF link that assumption breaks: the coarse estimate on a noisy preamble
    # (and, on the HackRF bench, an out-of-band coarse pilot read across a
    # sample-clock offset) leaves a *several*-Hz residual -- measured ~+5.3 Hz on
    # a 915 MHz HackRF->HackRF capture -- far wider than the fine grid can clean
    # up, so the residual accumulates phase across the frame and breaks the
    # coherent decode (measured: FER 0.30 -> 0.03 at +30 dB SNR@4k once the
    # residual is captured; docs/bench_results). A cheap wide coarse grid first
    # brings the residual inside the fine span, then the fine stage resolves it to
    # <0.1 Hz. At zero residual the coarse stage returns exactly 0.0 and the fine
    # stage is bit-identical to the single-stage search, so the validated
    # symbol-rate results are unchanged. Set the range to 0 to disable the stage.
    fine_cfo_coarse_range_hz: float = 12.0  # +/- wide pre-search span (0 disables)
    fine_cfo_coarse_points: int = 241  # 0.1 Hz step at the default range -- a FLOOR, see below
    # Grid sizing, and the defect it fixes. Both residual-CFO stages are periodogram
    # argmaxes over the known symbols' phases, and that periodogram's main lobe is
    # ``1/T`` wide, T being the baseline the known symbols span. The two point counts
    # above are constants, so they encode a frame length: 241 points over +-12 Hz is a
    # 0.1 Hz step, which at rung 3's T = 1.21 s (lobe 0.83 Hz) is ~8x oversampled and at
    # a spread R=8 frame's T = 8.06 s (lobe 0.124 Hz) is *under* one point per lobe --
    # the argmax then lands on a noise sidelobe and the whole frame is derotated by a
    # wrong number. The signature is a broken decode that does not improve with SNR:
    # measured through the passband chain on AWGN with a whole-frame baseline, 24 frames
    # a point, R=8 (T = 8.06 s) scores 12/24 at +10 dB@4k and 12/24 at 0 dB against 24/24
    # at both once the grid is sized, and R=16 (T = 16.1 s) 6/24 and 9/24 against 24/24.
    # Both counts are therefore treated as FLOORS and the grid is sized per frame to
    # ``oversample`` points per lobe. A frame short enough that
    # the floor already meets the rule keeps its historical grid exactly, so every
    # rung 0-3 result and every archived capture is bit-identical (the crossover at the
    # shipped constants is T ~ 2.5 s coarse / T ~ 25 s fine).
    #
    # Where this binds, stated plainly: the baseline is whichever is shorter, the frame
    # or ``fine_cfo_baseline_s`` below, and at the shipped 0.75 s bound BOTH grids stay at
    # their floors -- so on the default path this rule is a guard, not the active lever.
    # It binds for a caller that lengthens or disables that bound -- which is how the
    # measurement above was taken, the two fixes being separated on purpose.
    cfo_grid_oversample: float = 4.0  # grid points per 1/T main lobe (0 keeps the floors)
    # Baseline bound for the residual-CFO estimator, in seconds (None = the whole frame).
    #
    # The stage's premise is that the known symbols' phase ramp is the residual CFO. On a
    # fading path that premise expires at the coherence time: over 8 s of a 0.5 Hz path the
    # pilot phases carry the channel's own wander, the periodogram maximum is displaced by
    # it, and derotating by the result wrecks a frame that would otherwise decode (measured
    # on ccir_moderate at +20 dB@4k, 32 frames a point: R=8 scores 18/32 with the stage on
    # against 29/32 with it off, R=16 15/32 against 30/32 -- the stage was a net loss on
    # fading, which is why the mid-ladder family shipped it disabled).
    # Bounding the baseline restores the premise: the known symbols are cut into
    # consecutive segments no longer than this, each segment's periodogram is formed
    # separately, and the segments are accumulated NON-coherently (sum of |.|^2). Every
    # segment still contributes its energy, so noise still averages down, but no segment is
    # long enough for the fade to masquerade as a carrier offset, and the fade's tilt --
    # random in sign from segment to segment -- averages out of the peak rather than moving
    # it. With one segment (a frame shorter than the bound) the metric is the historical
    # coherent sum to the last bit, so the shipped rungs are untouched.
    #
    # 0.75 s is the coherence time of the fastest path the coherent family claims (CCIR
    # moderate, 0.5 Hz: ~0.85 s at 50% correlation), rounded down, and it is also where the
    # measured optimum sits. Swept at R=8, m=64, 32 frames/point against a fine-OFF control,
    # bounds {0.25, 0.5, 0.75, 1.0, 2.0, whole frame}: on ccir_moderate at +20/0/-4/-6 dB@4k
    # the whole-frame stage scores 18/16/9/15 of 32 against the control's 29/29/17/11, and
    # 0.75 s scores 29/31/21/20 -- at or above the control at every point. On AWGN at
    # -6/-8/-10 dB@4k the control is 20/16/6, the whole-frame stage 26/26/18 and 0.75 s
    # 27/26/19, so the bound keeps the AWGN gain the stage exists for. Shorter bounds give
    # the fade less to hide in but resolve the offset less well (0.25 s: 24/20/14 on that
    # AWGN row); longer ones start fitting the fade again (2.0 s: 21/21/16/18 on fading).
    fine_cfo_baseline_s: float | None = 0.75
    # Wrap-candidate resolution for the coarse CFO. Schmidl-Cox reads the CFO from one
    # autocorrelation lag, so it is unambiguous only within +-fs/(2*ls*sps) = +-62.5 Hz at
    # the deployed 2000-baud geometry (+-75 Hz at the 2400 Bd shipped until 2026-09-21),
    # while `channel_sim.profiles.dial_offset_hz` models +-150 Hz.
    # Beyond it the estimate aliases by k*fs/(ls*sps) = k*125 Hz and the frame does not
    # decode, with no diagnostic: metric ~0.98 and cfar_ratio ~250 on every wrong row.
    # This is the number of wrap steps k searched EITHER SIDE of the coarse estimate; the
    # frame's own non-repeating PN preamble is the likelihood (its fine-timing correlation
    # peak), so nothing new is transmitted and the change is receiver-only -- it
    # interoperates with every archived station and every recorded capture.
    # 0 = today's single-hypothesis behaviour, exactly. Measured (rung 3, SNR@4k 20 dB):
    # correct on 6/6 dial offsets in +-150 Hz at a 4.9x argmax margin, still 2.81x at
    # SNR@4k -3 dB, below rung 3's own waterfall. Re-measured at 2000 baud (2026-09-21,
    # 8 seeds x 9 offsets x {+20, 0, -3} dB): 215/216 across +-150 Hz, and the decode
    # cliff sits exactly at the (2*candidates+1)*capture = +-187.5 Hz the geometry
    # predicts. The ls=12 arm that would have widened it was measured and rejected --
    # see the OTALinkConfig docstring.
    #
    # Cost, paid once per ACQUISITION (once per key-down, not per frame) -- and it is a
    # ratio that does NOT travel between machines, so both measurements are recorded with
    # their platform. The scan is dominated by `_fine_timing`'s per-sample Python loop
    # while the decode it is measured against is dominated by NumPy/BLAS, so the two do
    # not scale together. On the project's cloud container: 0.32-0.40x of one single-frame
    # `receive_burst` (that box: 199/138/126 ms for rungs 3/1/0), ~2% of a 16-frame rung-0
    # burst. On an Apple-silicon dev box: 0.55x/0.93x/0.88x at rungs 3/1/0 (74.8/39.5/44.9
    # ms baselines) and 10.0% of a 16-frame rung-0 burst, 5.8% at rung 3. Absolute cost is
    # 37-42 ms in both; it is the denominator that moved. Real-time feasibility is a Pi/C
    # question either way and cannot be answered from a Python timing (CLAUDE.md).
    cfo_wrap_candidates: int = 1
    # The keying silence the CALLER guarantees before every burst, in seconds. OTALink emits no
    # silence of its own; `arq.phy.RungLink` brackets each transmission with LEAD_SILENCE_S and
    # passes it here. Receiver-only: it bounds the SNR estimator's noise gap to silence that is
    # known to be silence (`modem.snr.lead_noise_gap`), because audio handed to the receiver
    # often starts earlier -- on a previous burst's tail -- and that is not noise. Default equals
    # RungLink's 0.30 s; a caller with a longer lead loses nothing but a little averaging.
    lead_silence_s: float = 0.3
    # Which known symbols fix the frame start (owner gate 11, 2026-09-28, the `pilotT` half of
    # `opt3`; `docs/bench_results/rung8_flutter_floor_2026-09-28.md`). ``"preamble"`` is the
    # receiver before that gate: `_fine_timing` correlates the 120-symbol turbo PN preamble
    # alone over ``coarse − 4 … coarse + preamble_symbols + 8`` symbols. That is a
    # front-loaded sync — the one thing every deep-fading HF waveform in
    # `docs/reference/prior_art_phy.md` §11 avoids (FT8's three Costas arrays, STANAG 4285's
    # sync every 106.67 ms, MIL-STD's mini-probes) — and on a 10 Hz `flutter` path whose
    # coherence time is 37 ms it fails two ways on ~4% of frames: the Schmidl-Cox plateau
    # puts the coarse estimate 47–84 symbols EARLY on ~1.5% of frames, which parks the true
    # start outside that window, and on ~2.5% the preamble sits in a −5…−8 dB fade with its
    # phase turning inside the run and the true correlation ranks 13th–4048th.
    # ``"known"`` scores EVERY known symbol of the frame — the preamble plus the 47 pilot
    # runs 34 ms apart, ``Σ_runs |Σ_{k∈run} kval_k · mf[s + sps·k]|``, the per-run-coherent /
    # across-run-non-coherent statistic `_timing_score` already uses to gate the drift
    # tracker — over a window ``fine_timing_extra_symbols`` wider on its upper edge, on the
    # symbol grid and then to the sample around the best. A preamble in a fade is then one
    # run among 48 and cannot decide the frame on its own. Measured (`passband-sim`, rung 3
    # `flutter`, 256 blocks/cell): gross mis-timings 10–12 → 0–1 per 256 at every SNR,
    # pooled +14…+26 FER 0.064 → 0.022 (52 won / 3 lost), and with the list-decoding
    # fallback beneath it 0.001 (69/0); never loses a knee cell on `awgn`/`moderate`/`good`/
    # `poor` (0/0, 12/8, 15/13, 14/1); 1.02× median receive CPU. RECEIVER-ONLY: the frame
    # geometry is unchanged, one end of a link may run it alone. A call that has no
    # ``meta`` (the CFO-wrap scan's short segment, `acquire()` without one) keeps the
    # preamble rule; a frame that does not fit inside the filter handed in falls back to
    # the preamble correlation over the same widened window.
    fine_timing_ref: str = "known"
    # Extra symbols on the fine-timing window's UPPER edge under ``"known"``: the class-A
    # coarse errors above are 47–84 symbols early, so the true start lands up to 84 symbols
    # past the old window's edge; 136 covers that with margin at every coherent rung and
    # costs ~4% more candidates on the symbol grid. Unused under ``"preamble"``.
    fine_timing_extra_symbols: int = 136
    # Which known symbols RANK the CFO-wrap hypotheses (`_resolve_cfo_wrap`). ``"preamble"`` is
    # the scan as shipped: each alias ``cfo + k·2·capture`` is scored by the turbo PN preamble's
    # fine-timing peak over a ~140-symbol segment -- the front-loaded sync gate 11 retired for
    # timing, still deciding the frequency. On a fading path a fade over those ~70 ms leaves the
    # three aliases scoring noise and the scan picks a wrong one, which loses the whole frame:
    # at `ccir_moderate`, a true 8 Hz dial, 5-12% of frames came back ±125 Hz out (exactly one
    # alias), 0 of them decoded, and it was the dominant failure of the BPSK rungs from -3 dB up
    # (`docs/bench_results/p_mid_cfo_wrap_2026-10-08.md`). ``"known"`` ranks them with
    # `_fine_timing_known` over the whole frame -- every pilot run, per-run coherent and
    # non-coherent across runs, so a 125 Hz alias (1.25 turns inside a 20-symbol run) cancels
    # in every run while the true one adds -- the frequency half of what gate 11 did for time.
    # RECEIVER-ONLY. Needs a frame ``meta``; without one the scan keeps the preamble rule.
    # DEFAULT "known" since 2026-10-08 (owner overnight mandate; a defect fix -- the scan's
    # intent is to pick the alias the frame supports): all three falsifiers held -- 97 knee
    # cells of rungs 0-3 13 won / 0 lost, the ±150 Hz dial range 216/216 (was 214/216), 0.96-1.19x
    # median receive CPU. ``cfo_wrap_ref="preamble"`` rebuilds the scan before it.
    cfo_wrap_ref: str = "known"

    def __post_init__(self):
        if self.cfo_wrap_ref not in ("known", "preamble"):
            raise ValueError(f"cfo_wrap_ref must be 'known' or 'preamble', got {self.cfo_wrap_ref!r}")
        if self.fine_timing_ref not in ("known", "preamble"):
            raise ValueError(
                f"fine_timing_ref {self.fine_timing_ref!r}: 'known' (every known symbol, the "
                f"shipped rule since gate 11) or 'preamble' (the PN preamble alone)")
        if self.fine_timing_extra_symbols < 0:
            raise ValueError("fine_timing_extra_symbols must be >= 0")


@dataclass
class OTARxInfo:
    """What the receiver recovered about synchronization, for diagnostics."""

    cfo_hz: float
    coarse_timing: int
    frame_start: int  # matched-filter sample index of turbo-stream symbol 0
    # Schmidl-Cox correlation peak, ≈[0, 1]. It exceeds 1 where the leading sub-block
    # carries more energy than the second (a burst edge or an impulse) — measured
    # 1.1391 — because R is the sliding energy of the second block only. The bound is
    # not load-bearing: the detection statistic is `cfar_ratio` = metric/metric_median,
    # which is scale-free.
    metric: float
    clock_ppm: float = 0.0  # estimated TX/RX sample-clock offset (ppm)
    snr4k_db: float = float("nan")  # REPORTED SNR @ 4 kHz (NaN if no gap, or a gap too short)
    # The same gap estimate for the equalizer's noise variance, kept even when the gap is shorter
    # than `modem.snr.min_report_gap_samples` and the report is withheld (NaN only with no gap).
    snr_demod_db: float = float("nan")
    metric_median: float = 0.0  # CFAR noise reference (trace median, peak excluded)
    gated: bool = False  # True: the detection gate fired; nothing was demodulated
    # Half-width of the Schmidl-Cox CFO capture range, ``audio_fs / (2*ls*sps)`` Hz — the
    # bound outside which ``cfo_hz`` is an alias rather than the offset (62.5 Hz at the
    # deployed 2000-baud geometry, against the +-150 Hz `channel_sim.profiles.dial_offset_hz`
    # models; the wrap scan extends the range that actually DECODES to +-187.5 Hz).
    # Reported so a caller or a log can see the bound instead of re-deriving it.
    cfo_capture_hz: float = float("nan")
    # True when the wrap-candidate scan ran AND agreed with k = 0, i.e. the coarse estimate
    # needed no unwrapping. False when the scan selected a non-zero k (a wrap was found and
    # corrected -- ``cfo_hz`` is then the unwrapped value) and False when the scan did not
    # run at all (``cfo_wrap_candidates = 0``). It is therefore an "unambiguous as read"
    # flag, not a "a wrap was fixed" flag; the two False cases are deliberately not
    # separated because no caller in this repo distinguishes them.
    cfo_wrap_resolved: bool = False
    # Per-decoded-frame channel snapshots for the live Doppler estimate: a list of
    # ``(snaps (K, n_taps), dt_s)`` from :meth:`QAMTurboLink.channel_snapshots`, one entry per
    # frame that carried a usable pilot run. The link layer feeds these to a rolling
    # :class:`modem.doppler.DopplerTracker` so on-air rung selection can measure the fading rate
    # instead of relying on an operator-declared Doppler. Empty for the floor/robust families.
    channel_snaps: list = field(default_factory=list)

    @property
    def cfar_ratio(self) -> float:
        """Peak over trimmed-median — the detection statistic (one definition; see
        AcquisitionResult.cfar_ratio)."""
        return self.metric / max(self.metric_median, 1e-12)



class _LeadProof:
    """Burst-level ordering of gate 11's lead list (2026-10-05, owner choice "reorder").

    With ``tap_lead_fallback_all`` every failed slot paid ``1 + tap_lead_max`` turbo decodes. A
    streaming receiver fails slots by design -- wrong-rung passes of its plan, empty slots past a
    burst, long listen windows decoding nothing -- so receive CPU exploded (a par_bench session
    24 s -> >35 min). An LLR-magnitude "frame present" gate was measured and falsified (an empty
    slot read up to 44 against a real weak frame's 2.3, `results/opt3_gate`). Policies:

    * ``"proven"`` (the multi-rung receiver's first sweep): every slot decodes at the shipped lead;
      the first slot that converges PROVES the rung, after which earlier failed slots are retried at
      the alternate leads and later slots get the full list. A burst that proves nothing defers
      (``info.lead_alts_deferred``).
    * ``"sweep"`` (`AdaptiveLink.receive`'s second sweep, only when no pass decoded anything): the
      shipped lead already failed on every slot, so it is never repeated. Only the alternates run, on
      the first ``SWEEP_PROBE_SLOTS`` slots; if one converges the rung is proven and the remaining
      slots get the alternates too, otherwise the burst is abandoned. Two slots, not one: a burst
      whose slot 0 was lost to a fade while later slots needed an alternate lead was the measured
      loss of a slot-0-only rule.
    * ``"full"``: the whole list on every failed slot (gate 11 as approved; direct callers)."""

    SWEEP_PROBE_SLOTS = 4

    def __init__(self, ota: "OTALink"):
        self.turbo = ota.turbo
        policy = getattr(ota, "lead_policy", "full")
        self.on = bool(getattr(ota.turbo.cfg, "tap_lead_fallback_all", False)) \
            and policy in ("proven", "sweep")
        self.sweep = policy == "sweep"
        self.proven = False
        self.deferred: list = []
        self.probed = 0

    def decode(self, i: int, results: list, fn):
        """Decode slot ``i`` with ``fn()`` under the current mode; append; settle deferrals."""
        if not self.on:
            results.append(fn())
            return
        if self.sweep:
            if not self.proven and self.probed >= self.SWEEP_PROBE_SLOTS:
                results.append(None)          # abandoned: the shipped lead failed here already
                return
            mode = "alt"
            self.probed += 0 if self.proven else 1
        else:
            mode = "all" if self.proven else "first"
        self.turbo.lead_list = mode
        try:
            res = fn()
        finally:
            self.turbo.lead_list = "all"
        results.append(res)
        if self.proven:
            return
        if getattr(res, "converged", False):
            self.proven = True
            for j, fj in self.deferred:
                self.turbo.lead_list = "alt"
                try:
                    rj = fj()
                finally:
                    self.turbo.lead_list = "all"
                if getattr(rj, "converged", False):
                    results[j] = rj
            self.deferred.clear()
        elif not self.sweep:
            self.deferred.append((i, fn))

    def finish(self, info) -> None:
        info.lead_alts_deferred = bool(self.on and not self.sweep and not self.proven
                                       and self.deferred)


class OTALink:
    """A :class:`TurboLink` wrapped for transmission as real passband audio.

    Owns the turbo link (coding + framing + turbo equalizer) and the passband
    modem (RRC + up/downconversion), and adds the acquisition preamble and the
    receive-side synchronization that a two-radio link needs.
    """

    def __init__(
        self,
        turbo: TurboLink,
        passband: PassbandModem | None = None,
        config: OTALinkConfig | None = None,
    ):
        self.turbo = turbo
        self.pm = passband or PassbandModem()
        self.cfg = config or OTALinkConfig()
        # Gate 11's lead list per burst (`_LeadProof`): "full" (default -- gate 11 as approved, and
        # what every direct caller and harness measures) runs the whole list on every failed slot;
        # "proven" spends the alternates only on a rung a decoded slot has proven. Only the
        # station's multi-rung receiver (`arq.link.AdaptiveLink`) sets "proven", because only it
        # has wrong-rung passes to waste CPU on and a second sweep to recover what it defers.
        self.lead_policy = "full"
        self._preamble = make_repeated_preamble(
            self.cfg.ls, self.cfg.m, self.cfg.preamble_seed
        ).astype(complex)

    @property
    def preamble_symbols(self) -> int:
        """Length of the prepended repeated acquisition preamble, in symbols."""
        return self.cfg.ls * self.cfg.m

    # ------------------------------------------------------------------ #
    def transmit(self, message: np.ndarray) -> tuple[np.ndarray, dict]:
        """message -> (real passband audio, turbo frame metadata).

        The metadata is the same object :meth:`TurboLink.demodulate` consumes;
        it is returned so a caller (or a test harness) can decode after the
        channel. On a real link the receiver knows the frame geometry from the
        protocol, so it reconstructs this itself — here we pass it through.
        """
        stream, meta = self.turbo.modulate(message)
        full = np.concatenate([self._preamble, np.asarray(stream, dtype=complex)])
        audio = self.pm.to_audio(full)
        return audio, meta

    # ------------------------------------------------------------------ #
    def transmit_burst(self, messages) -> tuple[np.ndarray, dict]:
        """Several frames behind ONE acquisition preamble, for a single key-down.

        The preamble is a fixed cost — 256 symbols, 0.107 s — so paying it per frame hurts
        most exactly where the block is shortest, i.e. at the fast rungs the speed claim
        depends on. At the top selectable rung a block is 0.224 s, so a per-frame preamble
        burns **32% of every frame**; amortising it over a burst is worth ~1.32x there
        (``docs/archive/project_tracker.md``, the speed roadmap).

        All frames share one geometry, so one ``meta`` describes them all.
        """
        streams, meta = [], None
        for m in messages:
            stream, meta = self.turbo.modulate(np.asarray(m, dtype=int))
            streams.append(np.asarray(stream, dtype=complex))
        if meta is None:
            raise ValueError("transmit_burst needs at least one message")
        full = np.concatenate([self._preamble] + streams)
        return self.pm.to_audio(full), meta

    def _gate_and_acquire(self, audio: np.ndarray, meta: dict, n_stream: int,
                          gate_k: float | None, need_symbols: int | None = None):
        """The front end below, remembered for the last call: decision-identical.

        `AdaptiveLink.receive`'s lead-list sweep re-decodes a window whose passes all failed, with alternate equaliser
        leads, which only the turbo demodulator reads (`_LeadProof`, `turbo_qam.py`); the acquisition before it ran
        again on identical inputs. A 190 s coherent window took 8.5 s of CPU, 4.7 s of it in this front end over four
        calls, two of them repeats (stack-sim 2026-11-11, `m2_s2_L/B_slow_1.npy`). The key is the audio buffer's identity,
        size and a strided content sum, and every argument; a hit returns copies, since callers fill ``info``.
        """
        a = np.asarray(audio)
        key = (a.__array_interface__["data"][0] if a.size else 0, a.size, a.dtype.str,
               float(a.ravel()[::max(1, a.size // 97)].sum()) if a.size else 0.0,
               id(meta), int(n_stream), gate_k, need_symbols, bool(self.cfg.fine_cfo))
        memo = getattr(self, "_acq_memo", None)
        if memo is not None and memo[0] == key:
            self.acq_memo_hits = getattr(self, "acq_memo_hits", 0) + 1
            mf, info = memo[1]
            return (None if mf is None else mf.copy()), copy.deepcopy(info)
        mf, info = self._gate_and_acquire_uncached(audio, meta, n_stream, gate_k, need_symbols)
        self._acq_memo = (key, (None if mf is None else mf.copy(), copy.deepcopy(info)))
        return mf, info

    def _gate_and_acquire_uncached(self, audio: np.ndarray, meta: dict, n_stream: int,
                                   gate_k: float | None, need_symbols: int | None = None):
        """Shared burst front end: detect, gate (with tone-subtraction rescue), acquire.

        The one implementation both burst paths (:meth:`receive_burst`,
        :meth:`receive_burst_fs`) run before their per-frame decode loop. Extracting it kills
        a drift class the 2026-08-29 review flagged and had already bitten: the two paths
        carried the gate/escalation/CFO/SNR block by copy-paste, and the fs (T/2) copy had
        silently fallen out of parity — it never called :meth:`_slot_extent_skip`, so it
        turbo-decoded every empty tail slot at T/2's ~1.44x cost and fed their noise
        ``channel_llr`` to Chase (review §10 cleanup / Tier-2 "T/2 path … silently lacks
        ``_slot_extent_skip``"). One helper means one gate decision for both paths.

        Returns ``(mf, info)`` on a passed window (``mf`` matched-filter output ready for the
        per-frame loop, ``info`` with ``cfo_hz``/``frame_start``/``snr4k_db`` filled), or
        ``(None, info)`` with ``info.gated=True`` when the CFAR gate fires after escalation —
        the caller then returns ``([None]*n_frames, info)`` without demodulating anything
        (docs/reference/prd_acquisition_gate.md).
        """
        bb, acq = self._detect(audio)
        if self._gate_fires(acq, gate_k):
            # Escalation before declaring silence: a steady carrier floors the whole
            # Schmidl-Cox trace (ratio ≈ 1 — measured 0/20 CONNECT detections under a
            # carrier even 10 dB below the signal), so a fired gate may mean "tone", not
            # "empty". Subtract spectral lines and re-detect; if a preamble emerges, keep
            # the tone-free baseband for the decode too (the carrier breaks the equalizer
            # as well — the excision principle). Clean windows never pay this: the plain
            # detect either passed already or found no line above the guard. Measured:
            # 20/20 CONNECT detections restored at C/S −10…+10 dB; C/S ≥ +20 (SIR −20,
            # undecodable regardless) remains gated — a documented boundary, not a loss.
            bb_clean, n_tones = _subtract_tones(bb)
            if n_tones:
                acq2 = self._detect_bb(bb_clean)
                if not self._gate_fires(acq2, gate_k):
                    bb, acq = bb_clean, acq2
                    # Downstream stages (_refine_cfo, _estimate_snr) re-read `audio`, so
                    # reconstruct the tone-free passband too — otherwise the equalizer
                    # decodes the carrier the escalation just removed and the reported
                    # SNR is measured on the interferer (review: finder A3).
                    t_r = np.arange(bb.size)
                    audio = np.real(bb * np.exp(
                        2j * np.pi * self.pm.carrier_hz * t_r / self.pm.audio_fs))
                else:
                    acq = acq2
            if self._gate_fires(acq, gate_k):
                info = OTARxInfo(cfo_hz=acq.cfo_hz, coarse_timing=acq.timing,
                                 frame_start=-1, metric=acq.metric,
                                 metric_median=acq.metric_median, gated=True,
                                 cfo_capture_hz=self._cfo_capture_hz())
                return None, info
        mf, info = self._complete_acquire(bb, acq, need_symbols, meta)
        if self.cfg.fine_cfo:
            mf, info.cfo_hz = self._refine_cfo(audio, mf, meta, info, need_symbols)
        info.snr4k_db, info.snr_demod_db = self._snr_estimates(audio, info.coarse_timing, n_stream)
        return mf, info

    def receive_burst(self, audio: np.ndarray, meta: dict, n_frames: int,
                      noise_var: float | None = None, gate_k: float | None = None,
                      burst_len_of=None):
        """Decode ``n_frames`` frames from ONE acquisition.

        Synchronise once on the leading preamble, then walk the burst frame by frame. Timing
        is re-tracked per frame against that frame's own known symbols, anchored at its own
        start, so clock drift accumulating across a long key-down is followed rather than
        assumed away — the thing that decides whether one acquisition can actually serve a
        whole burst.

        ``gate_k`` (None = off) arms the CFAR acquisition gate: if the Schmidl-Cox peak is
        below ``gate_k`` × the metric-trace median, the window is declared empty and no
        demodulation runs — ``([None]*n_frames, info)`` with ``info.gated=True`` comes back
        after only the detect pass (docs/reference/prd_acquisition_gate.md).

        Returns ``(results, info)`` with one result per frame; a frame that runs past the end
        of the recording comes back as ``None`` rather than raising, since a truncated
        recording is a normal thing for a receiver to encounter.
        """
        sps = self.pm.sps
        audio = np.asarray(audio, dtype=float)
        if self.cfg.whiten_qrm:
            audio = self._whiten(audio)
        n_stream = int(meta["n"])
        mf, info = self._gate_and_acquire(audio, meta, n_stream, gate_k,
                                          n_stream * int(n_frames))
        if mf is None:
            return [None] * int(n_frames), info
        k = np.arange(n_stream)
        skip = self._slot_extent_skip(mf, info.frame_start, n_stream, int(n_frames))
        results = []
        proof = _LeadProof(self)
        ppm_adopted: list[float] = []
        for i in range(int(n_frames)):
            if skip[i] or decode_budget.spent_out():      # SP-3: a spent window decodes no further slot
                results.append(None)
                continue
            base = info.frame_start + i * n_stream * sps
            pos = base + sps * k
            if self.cfg.track_timing:
                a, b = self._track_timing(mf, base, meta)
                tracked = pos + (a + b * k)
                if self._timing_score(mf, tracked, meta) > self._timing_score(mf, pos, meta):
                    pos = tracked
                    # Sample-clock offset from the adopted per-symbol slope, matching
                    # `receive` exactly. This was never written on the burst path, so
                    # `info.clock_ppm` read 0.0 for every burst while the docs claimed
                    # otherwise. A burst carries several frames, and the per-burst figure
                    # is the honest one, so the mean over adopted frames is reported
                    # rather than the last frame's noisier slope.
                    ppm_adopted.append(b / sps * 1e6)
            if pos[-1] >= mf.size - 1:
                results.append(None)
                continue
            y = self._interp(mf, pos)
            nv_i = self._noise_var_for(y, info, noise_var)
            proof.decode(i, results, lambda y=y, nv_i=nv_i: self.turbo.demodulate(
                y, meta, noise_var=nv_i))
            self._stop_past_burst(results, skip, burst_len_of)
            # Live-Doppler feed for the rolling DopplerTracker, gated on this slot's decode (see the helper).
            self._feed_channel_snaps(info, results, y, meta, sps)
        proof.finish(info)
        if ppm_adopted:
            info.clock_ppm = float(np.mean(ppm_adopted))
        return results, info

    def _noise_var_for(self, y: np.ndarray, info: OTARxInfo,
                       noise_var: float | None) -> float | None:
        """Per-frame noise variance for the equalizer, from the SNR already measured.

        The receive path measures the working SNR off the recording's own keying gap
        (:meth:`_estimate_snr`) and then hands the equalizer no noise variance at all, so
        the turbo links fall back to ``mean|y|² × FALLBACK_NOISE_FRACTION`` — a hardwired
        10 dB symbol-rate SNR, which is not an estimator. Measured against the derived
        value on rung 0 / ``ccir_good`` it is −6.9 dB out at SNR@4k 0 dB and **+14.2 dB out
        at 24 dB**. The r1/2 LDPC absorbs an LLR scale error of that size (2.10(a)/(b)
        measured FER-identical at rungs 0/v4-1/v4-2 × 8/12/16/20 dB); the purpose-built
        high-rate QC-LDPC rungs will not, which is why the correction lands now rather
        than with the code that needs it.

        Conversion. ``snr4k_db`` counts the noise in the 4 kHz reference band while the
        equalizer sees it in the symbol band, so the symbol-rate SNR is
        ``snr4k_db + 10log10(ref_bw/baud)`` (+3.01 dB at the shipped 2000 baud, +2.22 dB
        at the 2400 baud retired 2026-09-21 — the 0.79 dB between them is the sensitivity
        the narrowing buys, measured +0.69 dB end to end at rung 3), and with
        ``mean|y|² = S + N`` the noise power is ``mean|y|²/(1 + snr_sym)``. It is computed
        per frame because a burst fades across a key-down while ``snr4k_db`` is measured
        once, on the leading gap.

        This is deliberately *not* wired at ``arq.phy.RungLink.receive_burst``: this scope
        is the only one holding both ``info.snr4k_db`` and the decimated ``y``, so keeping
        the derivation here leaves ``arq/phy.py``'s ``recv(...)`` line out of the diff.

        Falls back — returns ``noise_var`` unchanged, i.e. ``None`` — when the caller
        supplied one, when the recording had no usable gap (``snr4k_db`` is NaN) or when
        the burst power did not exceed the noise floor (``-inf``): ``np.isfinite`` covers
        both, and the callee's fallback then runs exactly as before. It also inherits
        ``_estimate_snr``'s bias, which is why it lands only with the in-band N0
        measurement (P2 2.11): on a real SSB receive filter the flat-to-Nyquist form read
        +9.5 dB high, and this would have propagated that straight into the LLR scale.

        It reads ``info.snr_demod_db``, not the reported ``snr4k_db``: a gap shorter than
        :func:`modem.snr.min_report_gap_samples` withholds the report but still gives the
        equalizer its estimate, so decoding does not change with the report rule (2026-09-15).
        """
        snr_db = info.snr_demod_db if np.isfinite(info.snr_demod_db) else info.snr4k_db
        if noise_var is not None or not np.isfinite(snr_db):
            return noise_var
        baud = float(self.pm.audio_fs) / float(self.pm.sps)
        snr_sym_db = float(snr_db) + 10.0 * np.log10(PACTOR4_REF_BW / baud)
        nv = float(np.mean(np.abs(y) ** 2)) / (1.0 + 10.0 ** (snr_sym_db / 10.0))
        return nv if np.isfinite(nv) and nv > 0.0 else None

    @staticmethod
    def _stop_past_burst(results: list, skip: np.ndarray, burst_len_of) -> None:
        """Mark every slot past the burst's announced length as not ours (no decode).

        Every frame v4 carries ``burst_len``, the frame count of THIS key-down, and slot i of
        one acquisition is frame i of the burst, so once any frame decodes the slots at and
        beyond ``burst_len`` hold no frame of ours. The listen window is sized for the longest
        possible burst, and near the floor `_slot_extent_skip`'s energy test (rightly) refuses
        to call a slot empty, so without this each such slot ran a failing turbo decode to its
        iteration limit. ``burst_len_of(i, result)`` is the link's parse (``None``: no claim).
        """
        if burst_len_of is None or not results or results[-1] is None:
            return
        i = len(results) - 1
        b = burst_len_of(i, results[-1])
        if b is not None and i < int(b) < skip.size:
            skip[int(b):] = True

    def _slot_extent_skip(self, mf: np.ndarray, frame_start: int, n_stream: int,
                          n_frames: int) -> np.ndarray:
        """Which slots are decisively empty air after the burst ended?

        The listen window is sized for the *longest possible* burst, so most windows carry
        1–2 frames followed by slots of plain noise — and each noise slot costs a full
        turbo decode (~70 ms; the field's 8.4 s turn cadence was mostly this,
        docs/reference/prd_acquisition_gate.md). Per-slot energy bounds the burst extent —
        with a guard that makes it fail safe at depth: energies are compared against the
        window's own floor, and slots are skipped only when the window is clearly bimodal
        (some slots ≫ floor, this slot ≈ floor). A deep-SNR burst has per-slot energy at
        the floor *everywhere*, the bimodality test fails, and every slot decodes exactly
        as today — this bound never makes the deep-SNR presence decision, which belongs to
        the (IDLE-only) CFAR gate.
        """
        sps = self.pm.sps
        e = np.zeros(n_frames)
        for i in range(n_frames):
            a = frame_start + i * n_stream * sps
            b = a + n_stream * sps
            if a >= mf.size:
                e[i] = 0.0
                continue
            e[i] = float(np.mean(np.abs(mf[a:min(b, mf.size)]) ** 2))
        floor = float(np.median(e[e > 0])) if np.any(e > 0) else 0.0
        skip = np.zeros(n_frames, dtype=bool)
        if floor <= 0.0 or float(e.max()) < 3.0 * floor:
            return skip                      # not bimodal: decode everything (deep SNR / all-burst)
        # Tail-only: the burst is contiguous from slot 0, so only slots AFTER the last
        # energetic one are empty air. Skipping interior below-bar slots would drop a
        # mid-burst fade's decode attempt AND its Chase LLR — the exact look combining
        # needs (review: finders A4/B3/C4). A full-burst window with one up-faded slot
        # keeps every interior frame under this rule.
        hot = np.flatnonzero(e >= 1.5 * floor)
        last_hot = int(hot[-1]) if hot.size else 0
        skip[last_hot + 1:] = True
        return skip

    # ------------------------------------------------------------------ #
    def _detect(self, audio: np.ndarray):
        """The cheap first half of acquisition: enough to decide *presence*.

        Downconvert + one matched filter + Schmidl-Cox — everything the full
        :meth:`acquire` computes before the CFO de-rotation. Returns
        ``(bb, acq)``: the complex baseband (reused by :meth:`_complete_acquire`,
        so a passing window duplicates no work) and the
        :class:`~modem.acquisition.AcquisitionResult` whose ``metric`` /
        ``metric_median`` pair is the CFAR detection statistic
        (docs/reference/prd_acquisition_gate.md §4.1).

        """
        pm = self.pm
        audio = np.asarray(audio, dtype=float)

        # Downconvert to complex baseband (×2 undoes the real-signal halving).
        bb = audio * pm.down_mixer(0, audio.size)
        return bb, self._detect_bb(bb)

    def _whiten(self, audio: np.ndarray) -> np.ndarray:
        """Frequency-domain prewhitening: flatten the received PSD so a narrowband
        interferer's spectral spike is soft-nulled before acquisition and decode.

        A carrier concentrates its power in a few bins far above the signal+noise floor;
        dividing the spectrum by a *smoothed* magnitude attenuates that spike while leaving
        the spread signal essentially intact. Unlike exact tone subtraction (`_subtract_tones`)
        this handles a real, spectrally-spread, drifting carrier — measured to move the
        real-carrier acquisition cliff from −3 dB to ≤ −15 dB SIR (qrm_bench_ftx1f.md). The
        divide is by a real, even magnitude, so it is ~zero-phase and does not shift timing;
        on a tone-free window the smoothed PSD is ~flat, so it is ~identity (no regression,
        measured 8/8 clean at +20…−6 dB and no deep-SNR acquisition loss). The smoothing width
        is set in Hz (``whiten_smooth_hz``): wide vs the carrier line, narrow vs the signal
        band, so it soft-notches ~one smoothing width around the carrier (a few % of the band,
        which the FEC absorbs)."""
        x = np.asarray(audio, dtype=float)
        n = x.size
        if n < 8:
            return x
        ya = hilbert(x)  # analytic signal: shape the spectrum where the energy actually is
        X = np.fft.fft(ya)
        P = np.abs(X) ** 2
        w = max(9, int(round(self.cfg.whiten_smooth_hz * n / self.pm.audio_fs)) | 1)
        k = np.ones(w) / w
        # circular smoothing of the PSD (the noise+interference floor estimate)
        Ps = np.convolve(np.concatenate([P[-w:], P, P[:w]]), k, "same")[w:-w]
        Xw = X / np.sqrt(Ps + 1e-9 * float(P.max()))
        return np.real(np.fft.ifft(Xw))

    def _detect_bb(self, bb: np.ndarray):
        """Schmidl-Cox on an already-downconverted baseband (the re-detect path)."""
        pm, cfg = self.pm, self.cfg
        # Coarse timing + CFO from the repeated preamble (at the audio rate: the
        # sub-sequence spans ls*sps samples). CFO-immune, so run before de-rotate.
        mf0 = rx_convolve(bb, pm.rrc)
        return estimate_cfo_timing(mf0, cfg.ls * pm.sps, cfg.m, pm.audio_fs,
                                   gate=cfg.acq_gate)

    def would_gate(self, audio: np.ndarray, gate_k: float) -> bool:
        """The full gate decision — detect, tone-subtraction escalation, re-detect —
        without any demodulation. The audit path judges the gate with THIS, not with the
        raw first-pass ratio: under a steady carrier the raw ratio is ≈1 on every window
        while the deployed ladder rescues it, and a raw-ratio audit would report the gate
        as wrongly dropping decodable bursts until an operator disabled it
        (review: finder A6)."""
        bb, acq = self._detect(audio)
        if not self._gate_fires(acq, gate_k):
            return False
        bb_clean, n_tones = _subtract_tones(bb)
        if n_tones:
            acq = self._detect_bb(bb_clean)
        return self._gate_fires(acq, gate_k)

    def _gate_fires(self, acq, gate_k: float | None) -> bool:
        """CFAR presence test: peak below ``gate_k`` × trace median → nothing there."""
        if gate_k is None:
            return False
        return acq.cfar_ratio < float(gate_k)

    def _cfo_capture_hz(self) -> float:
        """Half-width of the Schmidl-Cox unambiguous CFO range, in Hz.

        The estimator reads the CFO from the phase of one autocorrelation lag of
        ``ls*sps`` samples (``modem.acquisition.estimate_cfo_timing``), so it is
        one-to-one only while that phase stays inside ±π: ``audio_fs/(2*ls*sps)``.
        """
        return float(self.pm.audio_fs) / (2.0 * self.cfg.ls * self.pm.sps)

    def _resolve_cfo_wrap(self, bb: np.ndarray, acq, meta: dict | None = None) -> tuple[float, bool]:
        """Pick the CFO wrap hypothesis the known preamble actually supports.

        Schmidl-Cox is ambiguous by whole multiples of ``fs/(ls*sps)`` (150 Hz at the
        deployed geometry, twice :meth:`_cfo_capture_hz`), and the dial offsets this
        project models reach ±150 Hz — so a real two-radio path can and does land on the
        wrong branch, silently: measured at a true +120 Hz the receiver reports −32.9 Hz
        with ``metric`` 0.982 and ``cfar_ratio`` 249, indistinguishable from a good
        acquisition.

        The discriminant costs nothing new to transmit. The turbo frame already opens with
        a *non-repeating* PN preamble and the receiver already correlates against it for
        fine timing; that correlation peak is the likelihood of the de-rotated baseband
        under each hypothesis ``cfo + k·fs/(ls·sps)``. This is the standard known-sequence
        coarse-frequency resolution of STANAG 4285 / MIL-STD-188-110, reusing a sequence
        the waveform already sends.

        Windowed on purpose: only ``(preamble_symbols + turbo preamble + 16)·sps`` samples
        around the coarse timing are de-rotated and re-filtered per candidate, which is
        what keeps the scan at 0.32–0.40x of one single-frame ``receive_burst`` instead of
        0.74–0.80x. The window is a *ranking* device only — the winning ``k`` is then run
        through the ordinary full-capture path below, so a ``k = 0`` win reproduces
        today's output bit-for-bit rather than approximately.

        Measured (rung 3, ±150 Hz dial, SNR@4k 20 dB): correct on 6/6 offsets, best/2nd
        margin 4.9x, falling to 2.81x at SNR@4k −3 dB — below rung 3's own waterfall, so
        the scan outlives the decode it protects. A wrong ``k`` produces a frame that
        fails to decode, which is exactly what happens today.

        Returns ``(cfo_hz, resolved)`` where ``resolved`` is True only when the scan chose
        ``k = 0`` (see :class:`OTARxInfo`).
        """
        pm, cfg = self.pm, self.turbo.cfg
        sps = pm.sps
        n = int(self.cfg.cfo_wrap_candidates)
        step = 2.0 * self._cfo_capture_hz()
        # The window must hold the whole fine-timing search: it starts 8 symbols before the
        # coarse timing and the search runs to `centre + 8*sps` with a `preamble_len`-symbol
        # correlation tail, so the span is that plus the acquisition preamble.
        lo0 = max(0, acq.timing - 8 * sps)
        whole = (meta is not None and self.cfg.cfo_wrap_ref == "known"
                 and self.cfg.fine_timing_ref == "known")
        if whole:
            # The whole frame plus the known-symbol timing window and the filter's runout, so
            # `_fine_timing_known` scores every pilot run (it falls back to the PN rule itself
            # if the recording is truncated).
            span = (self.preamble_symbols + int(meta["n"]) + 16
                    + int(self.cfg.fine_timing_extra_symbols)) * sps + pm.rrc.size
        else:
            span = (self.preamble_symbols + cfg.preamble_len + 16) * sps
        seg = bb[lo0:lo0 + span]
        if seg.size < span // 2:      # a capture too short to rank on; keep the coarse value
            return float(acq.cfo_hz), False
        best_k, best_c = 0, -1.0
        for k in range(-n, n + 1):
            cand = acq.cfo_hz + k * step
            mf_k = rx_convolve(seg * phase_ramp(cand, pm.audio_fs, 0, seg.size), pm.rrc)
            _s, c = self._fine_timing(mf_k, acq.timing - lo0, meta if whole else None)
            if c > best_c:
                best_c, best_k = c, k
        return float(acq.cfo_hz + best_k * step), best_k == 0

    def _mf_bounds(self, n_bb: int, lo_read: int, hi_read: int) -> tuple[int, int]:
        """Baseband slice ``[lo, hi)`` whose convolution reproduces the full matched
        filter EXACTLY on absolute indices ``[lo_read, hi_read]``.

        ``np.convolve(bb, rrc)[n] = sum_j bb[j]*rrc[n-j]`` depends on
        ``bb[n-ntaps+1 .. n]``, so carrying ``ntaps-1`` samples of extra baseband below
        ``lo_read`` makes every output at or above ``lo_read`` a full-overlap sum over
        the same taps, in the same order, as the full-length convolution -- bit-identical
        by construction rather than approximately. Anything outside the returned slice
        reads back as zero, which is why callers size ``[lo_read, hi_read]`` generously
        (see ``_MF_GUARD_SYMBOLS``).
        """
        ntaps = self.pm.rrc.size
        lo = max(0, int(lo_read) - (ntaps - 1))
        hi = min(int(n_bb), int(hi_read) + 1)
        # Too small to be worth windowing -- and below ~2x the filter length np.convolve
        # swaps operand roles (it makes the SHORTER input the kernel), which need not sum
        # in the same order as the full-length call. Fall back to the whole capture.
        if hi - lo <= 2 * ntaps:
            return 0, int(n_bb)
        return lo, hi

    def _mf_place(self, seg_mf: np.ndarray, lo: int, hi: int, n_bb: int) -> np.ndarray:
        """Place a windowed convolution into a full-length, ABSOLUTELY indexed array.

        The receive path indexes the matched filter absolutely (``pos = frame_start +
        sps*k``) and also branches on ``mf.size`` -- ``_fine_timing``'s search bound,
        ``_slot_extent_skip``'s slot bound, and the ``pos[-1] >= mf.size - 1`` miss test
        -- so a windowed result must keep BOTH the absolute positions and the full length
        the unwindowed convolution had. Only the provably-exact interior is written; the
        partial-overlap edge of ``seg_mf`` is left as zeros rather than filled with a
        wrong partial sum, so a span mistake surfaces as an obvious dropout instead of a
        plausible-but-wrong decode.
        """
        ntaps = self.pm.rrc.size
        n_full = int(n_bb) + ntaps - 1
        out = np.zeros(n_full, dtype=seg_mf.dtype)
        a = 0 if lo == 0 else lo + ntaps - 1      # lo == 0: the filter ramp-in IS exact
        b = n_full if hi == n_bb else hi          # hi == n_bb: the filter tail IS exact
        out[a:b] = seg_mf[a - lo:b - lo]
        return out

    def _complete_acquire(self, bb: np.ndarray, acq, need_symbols: int | None = None,
                          meta: dict | None = None) -> tuple[np.ndarray, OTARxInfo]:
        """The expensive second half: de-rotate, re-filter, fine timing.

        ``need_symbols`` declares how many symbols past the recovered frame start the
        caller will actually consume (``n_frames * n_stream``). Given it, the matched
        filter runs over the burst span plus guard instead of the entire recording: a
        listen window is sized for the longest possible burst, so on the bench captures
        only 6-16% of it is ever read (rungs 0-3, one frame per key-down, ~7 s windows).
        ``None`` -- every caller outside this module -- keeps the full-length filter.

        ``meta`` is the frame description whose known symbols fix the frame start under
        ``cfg.fine_timing_ref == "known"`` (:meth:`_fine_timing`); ``None`` keeps the
        preamble-only rule, which is what a caller without a frame in hand gets.
        """
        pm = self.pm
        cfo_hz, wrap_resolved = float(acq.cfo_hz), False
        if int(self.cfg.cfo_wrap_candidates) > 0:
            cfo_hz, wrap_resolved = self._resolve_cfo_wrap(bb, acq, meta)
        # Remove the CFO, then re-matched-filter the de-rotated baseband (a
        # rotating signal smears through a matched filter; de-rotate first).
        lo, hi = 0, bb.size
        if need_symbols is not None:
            sps = pm.sps
            guard = _MF_GUARD_SYMBOLS * sps
            # The span assumed consumed, in absolute mf samples. Below: `_fine_timing`
            # searches from `coarse - 4*sps`. Above: fine timing can place the frame
            # start as late as `coarse + (preamble_symbols + 8)*sps` -- plus the widened
            # window's `fine_timing_extra_symbols` under the known-symbol rule, which is
            # why that term is added here rather than absorbed by the guard (128 < 8 + 136)
            # -- its correlation reads a further `preamble_len` symbols, and the decode
            # loop then walks `need_symbols` symbols from that start. The guard absorbs
            # the +8, the tracker's drift ramp and `_interp`'s +1, on both sides.
            lo, hi = self._mf_bounds(
                bb.size,
                acq.timing - guard,
                acq.timing + guard
                + (self.preamble_symbols + self.turbo.cfg.preamble_len
                   + self._fine_timing_extra(meta) + int(need_symbols)) * sps,
            )
        if lo == 0 and hi == bb.size:
            bb_c = bb * phase_ramp(cfo_hz, pm.audio_fs, 0, bb.size)
            mf = rx_convolve(bb_c, pm.rrc)
        else:
            # ABSOLUTE indices: the same phase as the full form
            bb_c = bb[lo:hi] * phase_ramp(cfo_hz, pm.audio_fs, lo, hi)
            mf = self._mf_place(rx_convolve(bb_c, pm.rrc), lo, hi, bb.size)

        # Fine timing: the unique turbo PN preamble (and, under the known-symbol rule,
        # every pilot run of the frame) against symbol-rate decimations near the coarse
        # estimate. Unique -> no periodic ambiguity.
        frame_start, _corr = self._fine_timing(mf, acq.timing, meta)
        info = OTARxInfo(
            cfo_hz=cfo_hz,
            coarse_timing=acq.timing,
            frame_start=frame_start,
            metric=acq.metric,
            metric_median=acq.metric_median,
            cfo_capture_hz=self._cfo_capture_hz(),
            cfo_wrap_resolved=wrap_resolved,
        )
        return mf, info

    def acquire(self, audio: np.ndarray, need_symbols: int | None = None,
                meta: dict | None = None) -> tuple[np.ndarray, OTARxInfo]:
        """Downconvert, synchronize, and return matched-filtered baseband.

        Returns ``(mf, info)`` where ``mf`` is the CFO-corrected matched-filter
        output (audio-rate complex baseband) and ``info.frame_start`` is the
        matched-filter sample index of turbo-stream symbol 0. Split out from
        :meth:`receive` so the sync result can be inspected on its own.

        ``need_symbols`` and ``meta`` are forwarded to :meth:`_complete_acquire`; the
        defaults filter the whole recording and time on the preamble alone, exactly as
        before gate 11.
        """
        bb, acq = self._detect(audio)
        return self._complete_acquire(bb, acq, need_symbols, meta)

    def _fine_timing_extra(self, meta: dict | None) -> int:
        """Symbols the fine-timing window's upper edge is widened by for this call: the
        config's ``fine_timing_extra_symbols`` under the known-symbol rule with a frame in
        hand, else 0 (the preamble rule's historical window)."""
        if meta is None or self.cfg.fine_timing_ref != "known":
            return 0
        return int(self.cfg.fine_timing_extra_symbols)

    def _fine_timing(self, mf: np.ndarray, coarse: int,
                     meta: dict | None = None) -> tuple[int, float]:
        """Sample-exact turbo-frame start from the frame's known symbols.

        Dispatch (``OTALinkConfig.fine_timing_ref``): with a frame ``meta`` in hand and the
        shipped ``"known"`` rule, :meth:`_fine_timing_known` scores every known symbol of
        the frame over the widened window; otherwise — ``"preamble"``, or no ``meta`` (the
        CFO-wrap scan's short segment, a bare :meth:`acquire`) — :meth:`_fine_timing_pn`
        correlates the PN preamble alone over the historical window, bit-identical to the
        receiver before gate 11. Returns ``(best_s, best_c)`` either way.
        """
        if meta is None or self.cfg.fine_timing_ref != "known":
            return self._fine_timing_pn(mf, coarse)
        return self._fine_timing_known(mf, coarse, meta)

    def _fine_timing_known(self, mf: np.ndarray, coarse: int, meta: dict) -> tuple[int, float]:
        """Frame start from EVERY known symbol of the frame, non-coherently across runs.

        ``Score(s) = Σ_runs |Σ_{k∈run} kval_k · mf[s + sps·k]|`` — :meth:`_timing_score`'s
        own per-run-coherent / across-run-non-coherent statistic (the channel phase holds
        within a 20-symbol pilot run and turns across the frame, so a whole-frame coherent
        sum would cancel), evaluated on the symbol grid over the widened window and then
        refined to the sample around the best. The preamble is one run among 48 at rung 3,
        so a preamble in a fade cannot decide the frame on its own; the pilots 34 ms apart
        see the channel at 47 more instants. Measured and designed in
        ``docs/bench_results/rung8_flutter_floor_2026-09-28.md`` (`pilotT`); see
        ``OTALinkConfig.fine_timing_ref`` for the numbers.

        Falls back to the PN correlation over the same widened window when the whole frame
        cannot fit inside the filter handed in (a truncated recording): the pilot statistic
        would then read zeros where the frame's tail should be and prefer any start that
        keeps more of the frame inside the array.
        """
        pm = self.pm
        sps = pm.sps
        extra = int(self.cfg.fine_timing_extra_symbols)
        known = np.asarray(meta["known"], dtype=bool)
        kval = np.asarray(meta["kval"], dtype=complex)
        jk = np.where(known)[0]
        n = int(meta["n"])
        centre = coarse + self.preamble_symbols * sps
        lo = max(0, coarse - 4 * sps)
        hi = min(centre + (8 + extra) * sps, int(mf.size) - 2 - sps * (n - 1))
        if jk.size == 0 or hi <= lo:
            return self._fine_timing_pn(mf, coarse, extra)
        runs = np.split(jk, np.where(np.diff(jk) != 1)[0] + 1)
        starts = np.cumsum([0] + [r.size for r in runs[:-1]])
        kv = np.conj(kval[jk])

        def score(cands: np.ndarray) -> np.ndarray:
            idx = cands[:, None] + sps * jk[None, :]
            per_run = np.add.reduceat(mf[idx] * kv[None, :], starts, axis=1)
            return np.abs(per_run).sum(axis=1)

        grid = np.arange(lo, hi, sps)
        sc = score(grid)
        s0 = int(grid[int(np.argmax(sc))])
        fine = np.arange(max(lo, s0 - sps), min(hi, s0 + sps) + 1)
        sf = score(fine)
        k = int(np.argmax(sf))
        return int(fine[k]), float(sf[k])

    def _fine_timing_pn(self, mf: np.ndarray, coarse: int, extra: int = 0) -> tuple[int, float]:
        """Sample-exact turbo-frame start via the unique PN preamble.

        The turbo stream opens with ``preamble_len`` non-repeating PN symbols
        (TurboLink's own preamble). Its symbol-0 matched-filter peak lies about
        ``preamble_symbols*sps`` after the acquisition preamble; search a window
        there for the decimation phase that best correlates with the known PN.
        ``extra`` widens the window's upper edge by that many symbols (0 = the
        historical window, bit-identical to every published result).

        Returns ``(best_s, best_c)``. The peak correlation is returned as well as the
        index because it is the natural likelihood of the de-rotated baseband under the
        known preamble — which is what :meth:`_resolve_cfo_wrap` compares across CFO
        wrap hypotheses. Nothing extra is computed for it; it was already the loop's
        running maximum and was previously discarded.

        Vectorised over the candidate offsets (2026-09-13). The scan was a Python ``for``
        over ~5360 offsets, each rebuilding ``sps*arange(preamble_len)`` and calling
        ``np.vdot`` on 60-120 points: ~84% of its own cost was interpreter bytecode, not
        the arithmetic beneath it, and it was the hottest single subsystem of a receive
        (rust/PROFILE.md). One strided gather plus one matmul replaces the loop; measured
        paired and interleaved in one process, BLAS pinned, at rung 3 / one frame / T/2 /
        4 calls per decode, that is 48.1 -> 3.8 ms of kernel and 159 -> 115 ms of whole
        ``receive_burst`` (12.7x and 1.39x, load ~2.1 on an M-series laptop).

        The **offset** it returns is exact — identical to the loop on every call of the
        three bench captures, on both receive paths. The peak correlation agrees to about
        one ULP (max 7.1e-15 absolute, 3.8e-16 relative, 8 of 24 calls bitwise equal): BLAS
        sums a matrix-vector product in a different order than 5360 separate ``zdotc``
        calls, and no vectorised formulation reproduces per-call ``vdot`` bitwise — matmul,
        einsum, multiply-and-sum and shifted-slice accumulation each match it on only
        16-47% of offsets. That float is only ranked against other candidates by
        :meth:`_resolve_cfo_wrap`, whose measured best/2nd margin is 3.9x at rung 3, so a
        1-ULP perturbation cannot change the branch taken. Three semantics do the work:

        * ``np.vdot(tpre, x)`` conjugates its FIRST argument, so the matmul must carry
          ``tpre.conj()``; the other order returns plausible magnitudes that are wrong.
        * the loop ``break``s — it does not ``continue`` — at the first offset whose last
          correlation tap falls past the end of ``mf``, so the offsets actually scored are
          the prefix ``[lo, min(hi, mf.size - sps*(preamble_len-1)))``.
        * ties keep the FIRST maximum (``c > best_c`` is strict), and ``np.argmax``
          likewise returns the first occurrence. Exact ties are reachable here because the
          correlation is quantised by a +-1 PN, so this is asserted in the tests, not
          assumed.

        Peak allocation is the gather: ``n_s x preamble_len`` (<= 5360 x 120 at the
        deployed geometry) as int64 indices plus the same count of complex128, ~16 MB at
        rung 3 and ~8 MB at rungs 0/v4-2. Chunking the offsets would bound it further if a
        future geometry widened the window; at this one it is not worth the seam.
        """
        pm, cfg = self.pm, self.turbo.cfg
        sps = pm.sps
        tpre = self.turbo._pn(cfg.preamble_len, 0).astype(complex)
        centre = coarse + self.preamble_symbols * sps
        lo = max(0, coarse - 4 * sps)  # generous: coarse plateau can lag the peak
        hi = centre + (8 + int(extra)) * sps
        stride = sps * np.arange(cfg.preamble_len)
        # The loop's `break`, in closed form: score s while `s + stride[-1] < mf.size`.
        n_s = min(int(hi), int(mf.size) - int(stride[-1])) - int(lo)
        if n_s <= 0:                     # nothing scored; the loop's untouched initialiser
            return lo, -1.0
        idx = (lo + np.arange(n_s))[:, None] + stride[None, :]
        c = np.abs(mf[idx] @ tpre.conj())
        k = int(np.argmax(c))            # first maximum, as the strict `>` above kept
        return lo + k, float(c[k])

    @staticmethod
    def _interp(mf: np.ndarray, pos: np.ndarray) -> np.ndarray:
        """Linear interpolation of the complex matched-filter output at ``pos``.

        Fractional-sample decimation for the drifted symbol instants; linear
        interpolation of the already-matched-filtered (band-limited) signal is
        more than adequate at 20 samples/symbol.
        """
        pos = np.clip(np.asarray(pos, dtype=float), 0.0, mf.size - 2)
        i0 = np.floor(pos).astype(int)
        frac = pos - i0
        return mf[i0] * (1.0 - frac) + mf[i0 + 1] * frac

    def _timing_score(self, mf: np.ndarray, pos: np.ndarray, meta: dict) -> float:
        """Known-symbol correlation at ``pos`` — a timing quality score to gate the
        drift tracker (trust a tracked ramp only if it lands the pilots better than the
        fixed grid). Summed as per-run coherent magnitudes: the channel phase is stable
        *within* a pilot run but rotates across the frame, so a whole-frame coherent sum
        would cancel — summing |Σ| per run is phase-robust and rewards correct timing
        (each run sums to |h|·len at its true instants, to noise when mistimed)."""
        known = np.asarray(meta["known"], dtype=bool)
        kval = np.real(np.asarray(meta["kval"]))
        jk = np.where(known)[0]
        if jk.size == 0:
            return 0.0
        # Every run at once: one interpolation over all known symbols, then each run's coherent sum over its
        # contiguous segment (WS-R algorithms first, 2026-11-06; was one call per run). Summed in run order.
        starts = np.flatnonzero(np.r_[True, np.diff(jk) != 1])
        p = np.clip(pos[jk], 0.0, mf.size - 2)
        per_run = np.abs(np.add.reduceat(kval[jk] * self._interp(mf, p), starts))
        total = 0.0
        for v in per_run:
            total += float(v)
        return float(total)

    def _track_timing(self, mf: np.ndarray, s0: int, meta: dict) -> tuple[float, float]:
        """Linear (offset, slope) of the symbol-timing ramp from known runs.

        Walks the frame's known-symbol runs (preamble + pilots) left to right;
        for each run it searches the timing offset over ±half a symbol *around
        the running estimate*, so the per-run drift stays unambiguous (the clock
        ratio is small — the drift between adjacent pilot clusters is well under
        a symbol). A sub-sample parabolic refine sharpens each run, then a
        least-squares line gives ``(a, b)``: sampling instant = s0 + k·sps +
        (a + b·k). ``b`` is the drift slope in samples/symbol (b/sps = clock ppm).
        """
        sps = self.pm.sps
        known = np.asarray(meta["known"], dtype=bool)
        # Real part of the (possibly complex, for QAM) known symbols — the preamble/
        # pilots are BPSK ±1 PN in every constellation, so their timing reference is
        # real; ``np.real`` keeps this complex-safe (a plain float cast warns on QAM).
        kval = np.real(np.asarray(meta["kval"]))
        jk = np.where(known)[0]
        if jk.size == 0:
            return 0.0, 0.0
        runs = np.split(jk, np.where(np.diff(jk) != 1)[0] + 1)
        half = sps / 2.0
        grid = np.linspace(-half, half, sps + 1)
        step = grid[1] - grid[0]

        off = 0.0
        jc: list[float] = []
        offs: list[float] = []
        for run in runs:
            v = kval[run]
            nominal = s0 + run * sps
            cand = off + grid
            if _TRACK_VECTOR:
                # Every candidate offset in one call: row i is exactly the loop's `nominal + d_i`.
                pos = nominal[None, :] + cand[:, None]
                metric = np.abs(np.sum(v[None, :] * np.real(self._interp(mf, pos)), axis=1))
            else:
                metric = np.array(
                    [abs(np.sum(v * np.real(self._interp(mf, nominal + d)))) for d in cand]
                )
            ki = int(np.argmax(metric))
            best = cand[ki]
            if 0 < ki < cand.size - 1:  # parabolic sub-sample refine
                y0, y1, y2 = metric[ki - 1], metric[ki], metric[ki + 1]
                denom = y0 - 2 * y1 + y2
                if denom != 0.0:
                    best = cand[ki] + 0.5 * (y0 - y2) / denom * step
            off = best
            jc.append(float(run.mean()))
            offs.append(float(best))

        if len(jc) < 2:
            return (offs[0] if offs else 0.0), 0.0
        A = np.vstack([np.ones(len(jc)), np.array(jc)]).T
        a, b = np.linalg.lstsq(A, np.array(offs), rcond=None)[0]
        return float(a), float(b)

    def _refine_cfo(
        self, audio: np.ndarray, mf: np.ndarray, meta: dict, info: OTARxInfo,
        need_symbols: int | None = None,
    ) -> tuple[np.ndarray, float]:
        """Fine residual-CFO estimate from the known symbols; refined (mf, cfo).

        With the frame start already located, decimate the known (preamble +
        pilot) symbols from the coarse-CFO-corrected matched filter, strip their
        known values, and grid-search the small residual CFO ``d`` that maximizes
        the coherent sum ``|sum_k y_k * conj(kval_k) * exp(-j2*pi*d*k/Rs)|``. The
        known symbols are spread across the whole frame, so this baseline resolves
        ``d`` to well under 0.1 Hz — the precision a spread coherent frame needs
        (see :class:`OTALinkConfig`). A sub-Hz CFO shift does not move the
        matched-filter timing, so ``info.frame_start`` stays valid; only the slow
        phase rotation is corrected, by re-derotating the baseband and
        re-matched-filtering.
        """
        known = np.asarray(meta["known"], dtype=bool)
        jk = np.where(known)[0]
        if jk.size < 2:
            return mf, info.cfo_hz
        kval = np.asarray(meta["kval"], dtype=complex)
        sps = self.pm.sps
        pos = info.frame_start + sps * jk
        keep = pos < mf.size - 1
        pos, jk = pos[keep], jk[keep]
        if jk.size < 2:
            return mf, info.cfo_hz
        p = self._interp(mf, pos) * np.conj(kval[jk])
        kk = jk.astype(float)
        # Coherence-bounded segmentation (`fine_cfo_baseline_s`) and per-frame grid
        # sizing (`cfo_grid_oversample`) both key off the baseline the known symbols
        # actually span, which is a property of this frame, not of the config.
        segs = _cfo_segments(kk, self.cfg.fine_cfo_baseline_s, self.pm.symbol_rate)
        baseline_s = max((kk[s][-1] - kk[s][0]) for s in segs) / self.pm.symbol_rate

        def _search(center: float, rng: float, floor_points: int) -> float:
            """Grid-search the residual CFO maximizing the pilot periodogram,
            around ``center`` over ``+/-rng`` Hz.

            Coherent over each baseline-bounded segment, accumulated non-coherently
            across segments (one segment = the historical whole-frame coherent sum,
            with an identical argmax). The grid is sized to the segment baseline, so
            it keeps ``cfo_grid_oversample`` points per ``1/T`` main lobe and never
            drops below the configured floor (:class:`OTALinkConfig`).
            """
            points = _cfo_grid_points(rng, baseline_s, self.cfg.cfo_grid_oversample,
                                      floor_points)
            grid = center + np.linspace(-rng, rng, points)
            metric = np.zeros(points)
            for sl in segs:
                metric += _grid_periodogram(grid, kk[sl], p[sl], self.pm.symbol_rate)
            return float(grid[int(np.argmax(metric))])

        # Wide coarse pre-stage brings a several-Hz RF residual within the fine
        # span; returns 0.0 exactly when the true residual is 0, leaving the fine
        # stage identical to the historical single-stage search.
        center = 0.0
        if self.cfg.fine_cfo_coarse_range_hz > 0.0:
            center = _search(
                0.0, self.cfg.fine_cfo_coarse_range_hz, self.cfg.fine_cfo_coarse_points
            )
        dcfo = _search(center, self.cfg.fine_cfo_range_hz, self.cfg.fine_cfo_points)
        if dcfo == 0.0:
            return mf, info.cfo_hz
        # Windowed on the same construction as :meth:`_complete_acquire`, and on firmer
        # ground: `info.frame_start` is already exact here, and this method's own
        # contract is that a sub-Hz shift does not move matched-filter timing -- so the
        # span the caller will consume is known to the sample rather than merely bounded.
        # `need_symbols=None` keeps the full-length filter for outside callers.
        lo, hi = 0, audio.size
        if need_symbols is not None:
            guard = _MF_GUARD_SYMBOLS * self.pm.sps
            lo, hi = self._mf_bounds(
                audio.size,
                info.frame_start - guard,
                info.frame_start + guard + int(need_symbols) * self.pm.sps,
            )
        full = (lo, hi) == (0, audio.size)
        seg = audio if full else audio[lo:hi]   # ABSOLUTE indices below: the same phase as the full form
        bb = seg * self.pm.down_mixer(lo, hi)
        bb_c = bb * phase_ramp(info.cfo_hz + dcfo, self.pm.audio_fs, lo, hi)
        mf_new = rx_convolve(bb_c, self.pm.rrc)
        if not full:
            mf_new = self._mf_place(mf_new, lo, hi, audio.size)
        return mf_new, info.cfo_hz + dcfo

    def _estimate_snr(self, audio: np.ndarray, coarse: int, n_stream: int) -> float:
        """SNR @ 4 kHz from a leading silence gap, if the recording has one.

        Uses the samples before the burst (located from the coarse frame timing,
        so it is robust to an unknown recording offset) as the noise gap and an
        interior slice of the burst as signal. Returns NaN if there isn't enough
        leading silence to measure a noise floor.

        The gap starts from the silence the transmitter *guarantees* (``cfg.lead_silence_s``)
        and grows backwards only while it stays statistically consistent with that silence
        (:func:`modem.snr.grown_noise_gap`). Taking everything before the onset, as this did,
        counted a previous burst's tail as noise -- a streaming span or legacy window often
        starts on one -- and read +25 dB@4k as +10.3 dB (sim, prior tail + 4 s gap), mis-scaling
        the equalizer's noise variance (:meth:`_noise_var_for`) by the same factor.

        This is the REPORTED value: NaN when the gap is shorter than
        :func:`modem.snr.min_report_gap_samples` (see :meth:`_snr_estimates`).
        """
        return self._snr_estimates(audio, coarse, n_stream)[0]

    def _snr_estimates(self, audio: np.ndarray, coarse: int, n_stream: int) -> tuple[float, float]:
        """``(reported, demodulator)`` SNR @ 4 kHz from the leading gap (:meth:`_estimate_snr`).

        Both are the same gap-method estimate; the reported one is withheld (NaN) when the noise
        slice holds fewer samples than :func:`modem.snr.min_report_gap_samples` at the coherent
        tolerance -- 151 ms at B = 2000 Hz. On air a window that opened 7 ms / 27 ms before the burst
        reported ~+8 dB high (megatest 2026-09-15 block E, SSB-pair). The demodulator keeps the
        estimate: decoding needs a noise variance and is unchanged by the report rule.
        """
        nan = (float("nan"), float("nan"))
        pm = self.pm
        sps, fd = pm.sps, pm._filter_delay
        onset = max(0, coarse - 2 * fd)  # raw-audio burst onset (mf adds fd delay)
        if onset < 8 * sps:  # too little leading silence to trust a noise estimate
            return nan
        # N0 is measured in the WAVEFORM's own -3 dB band rather than assumed flat to Nyquist
        # (P2 2.11). For an RRC |H(1/2T)| = 1/sqrt(2) at every roll-off, so the -3 dB
        # bandwidth IS the symbol rate (modem/spectrum.py) -> 300-2700 Hz here. Identical
        # to the flat form on white noise (<=0.1 dB), +9.5 dB better through a real SSB
        # receive filter at fs 48000, which is what `snr_q` reports on air. The same band
        # carries the gap-growth consistency test.
        band = (pm.carrier_hz - pm.symbol_rate / 2.0, pm.carrier_hz + pm.symbol_rate / 2.0)
        noise_slice = grown_noise_gap(audio, onset, lead_silence_s=self.cfg.lead_silence_s,
                                      audio_fs=pm.audio_fs, edge_guard=2 * sps,
                                      noise_band_hz=band)
        if noise_slice.stop - noise_slice.start < 2 * sps:
            return nan
        sig_lo = onset + 4 * sps
        sig_hi = min(audio.size, onset + (self.preamble_symbols + n_stream) * sps)
        if sig_hi - sig_lo < 8 * sps:
            return nan
        est = estimate_snr4k_db(audio, noise_slice, slice(sig_lo, sig_hi), pm.audio_fs,
                                noise_band_hz=band)
        min_gap = min_report_gap_samples(noise_band_hz=band, audio_fs=pm.audio_fs,
                                         tol_db=SNR_REPORT_TOL_COHERENT_DB,
                                         lead_silence_s=self.cfg.lead_silence_s, edge_guard=2 * sps)
        report = est if noise_slice.stop - noise_slice.start >= min_gap else float("nan")
        return report, est

    # ------------------------------------------------------------------ #
    def receive(
        self,
        audio: np.ndarray,
        meta: dict,
        noise_var: float | None = None,
        true_message: np.ndarray | None = None,
    ) -> tuple[TurboLinkResult, OTARxInfo]:
        """Real passband audio -> decoded message (+ sync diagnostics).

        Wires acquisition to the turbo receiver: synchronize, decimate the turbo
        stream at the recovered frame start, and hand symbol-rate samples to
        :meth:`TurboLink.demodulate`.
        """
        pm = self.pm
        sps = pm.sps
        audio = np.asarray(audio, dtype=float)
        n_stream = int(meta["n"])
        mf, info = self.acquire(audio, n_stream, meta)
        if self.cfg.fine_cfo:
            mf, info.cfo_hz = self._refine_cfo(audio, mf, meta, info, n_stream)
        info.snr4k_db, info.snr_demod_db = self._snr_estimates(audio, info.coarse_timing, n_stream)
        k = np.arange(n_stream)
        pos = info.frame_start + sps * k
        if self.cfg.track_timing:
            a, b = self._track_timing(mf, info.frame_start, meta)
            pos_tracked = pos + (a + b * k)
            # Self-validating gate: apply the drift ramp only if it actually improves
            # the known-symbol correlation. Over a short frame / small clock offset the
            # drift is sub-sample and the LS ramp merely fits pilot noise, which HURTS
            # (measured: coherent floor +2 dB and a high-SNR error floor on real RF).
            # Scoring tracked-vs-fixed pilot correlation gates the tracker out when there
            # is nothing real to track, and keeps it on genuine multi-ppm drift.
            # docs/bench_results/coherent_depth_ota.md.
            if self._timing_score(mf, pos_tracked, meta) > self._timing_score(mf, pos, meta):
                pos = pos_tracked
                info.clock_ppm = b / sps * 1e6
        if pos[-1] >= mf.size - 1:
            raise ValueError("recovered frame runs past the end of the audio")
        y = self._interp(mf, pos)
        res = self.turbo.demodulate(
            y, meta, noise_var=noise_var, true_message=true_message
        )
        return res, info

    def _half_symbol(self) -> int:
        """Half-symbol offset in matched-filter samples; raises unless ``sps`` is even."""
        sps = self.pm.sps
        if sps % 2:
            raise ValueError(f"fractionally-spaced receive needs an even sps, got {sps}")
        return sps // 2

    def _feed_channel_snaps(self, info, results, y, meta, sps) -> None:
        """Append this slot's channel snapshots to ``info.channel_snaps`` for the live DopplerTracker.

        Gated on the slot's own decode. `channel_snapshots` fits LS against the KNOWN pilots, so it
        returns a finite number even for a slot that holds nothing but noise: it fits the noise.
        Measured: a 6-frame burst truncated after 3 frames fed all 6 slots and reported 0.6038 Hz
        against the all-present 0.0298 Hz, a 20x over-estimate, on an ordinary selective-repeat
        outcome. The frame CRC is not visible at this layer (OTALink does not know the frame format),
        so the LDPC syndrome is the strongest signal available. Coherent family only: a link with no
        `channel_snapshots` is skipped, and the tracker drops any NaN rows. ``dt_s = dt_symbols *
        sps / audio_fs``.
        """
        last = results[-1] if results else None
        if last is None or not getattr(last, "converged", False):
            return
        snap_fn = getattr(self.turbo, "channel_snapshots", None)
        if snap_fn is None:
            return
        try:
            s, dt_sym = snap_fn(y, meta)
            # The frame period over its snapshots, not their mean gap: the tracker lags across frame joins
            # (`snapshot_period_symbols`). A NaN-dropped cluster keeps the mean gap, the old reading.
            period = getattr(self.turbo, "snapshot_period_symbols", None)
            p_sym = period(meta) if period is not None else 0.0
            if p_sym > 0 and s.shape[0] == round(len(meta["known"]) / p_sym):
                dt_sym = p_sym
            if s.shape[0] >= 2 and dt_sym > 0:
                info.channel_snaps.append((s, dt_sym * sps / self.pm.audio_fs))
        except Exception:
            pass

    def _demodulate_fs(self, y0, y1, meta, noise_var=None, true_message=None):
        """Dispatch a T/2 demodulation to whichever turbo link this OTALink wraps.

        Both links carry the same fractionally-spaced receiver, reached differently: the BPSK
        :class:`~modem.turbo_link.TurboLink` owns
        :meth:`~modem.turbo_link.TurboLink.demodulate_fs` as a method, while the QAM link's
        lives in :mod:`modem.turbo_qam_fs` as a free function over ``QAMTurboLink``. Preferring
        the method means the deployed BPSK waveform gets T/2 without moving the station to the
        QAM PHY — the whole point, since T/2 is a receiver-only change and a PHY swap is not.
        """
        own = getattr(self.turbo, "demodulate_fs", None)
        if own is not None:
            return own(y0, y1, meta, noise_var=noise_var, true_message=true_message)
        from modem.turbo_qam_fs import demodulate_fs
        return demodulate_fs(self.turbo, y0, y1, meta, noise_var=noise_var,
                             true_message=true_message)

    def receive_fs(
        self,
        audio: np.ndarray,
        meta: dict,
        noise_var: float | None = None,
        true_message: np.ndarray | None = None,
    ):
        """Fractionally-spaced (T/2) receive — same sync/acquisition, T/2 demodulation.

        The symbol-spaced :meth:`receive` decimates the matched-filter output to one sample per
        symbol at the recovered timing, so a *residual* sampling-phase error — unavoidable on
        an independently-clocked, Doppler-shifted link even after tracking — aliases the
        roll-off band and can dig a spectral null the equalizer must invert. This samples the
        *same* matched-filter output at two phases per symbol (the recovered centre and a
        half-symbol earlier, both causal in x[n]) and equalizes them jointly, which is
        insensitive to that residual. Works on either turbo link (see :meth:`_demodulate_fs`);
        requires ``pm.sps`` even. **Receiver-only** — the transmitter is untouched, so a T/2
        station and a symbol-spaced one emit the same stream and interoperate.
        """
        pm = self.pm
        sps = pm.sps
        half = self._half_symbol()
        audio = np.asarray(audio, dtype=float)
        n_stream = int(meta["n"])
        mf, info = self.acquire(audio, n_stream, meta)
        if self.cfg.fine_cfo:
            mf, info.cfo_hz = self._refine_cfo(audio, mf, meta, info, n_stream)
        info.snr4k_db, info.snr_demod_db = self._snr_estimates(audio, info.coarse_timing, n_stream)
        k = np.arange(n_stream)
        pos = info.frame_start + sps * k
        if self.cfg.track_timing:
            a, b = self._track_timing(mf, info.frame_start, meta)
            pos_tracked = pos + (a + b * k)
            if self._timing_score(mf, pos_tracked, meta) > self._timing_score(mf, pos, meta):
                pos = pos_tracked
                info.clock_ppm = b / sps * 1e6
        if pos[-1] >= mf.size - 1:
            raise ValueError("recovered frame runs past the end of the audio")
        y0 = self._interp(mf, pos)
        y1 = self._interp(mf, pos - half)     # half-symbol-early phase, causal in x[n]
        res = self._demodulate_fs(y0, y1, meta, noise_var=noise_var,
                                  true_message=true_message)
        return res, info

    def receive_burst_fs(self, audio: np.ndarray, meta: dict, n_frames: int,
                         noise_var: float | None = None, gate_k: float | None = None,
                         burst_len_of=None):
        """T/2 counterpart of :meth:`receive_burst` — one acquisition, ``n_frames`` decoded.

        The burst receiver is what the live station runs (one key-down carries a whole burst),
        so T/2 only reaches the field through this path. Per-frame timing is re-tracked against
        that frame's own known symbols exactly as in :meth:`receive_burst`, and both polyphase
        phases are taken at the resulting positions. A frame running past the end of the
        recording comes back as ``None`` rather than raising. ``gate_k`` arms the same CFAR
        acquisition gate as :meth:`receive_burst` (shared preamble, shared detect pass).

        Gate, escalation and CFO/SNR are the *same* code the symbol-spaced path runs
        (:meth:`_gate_and_acquire`), and the empty-tail-slot extent bound
        (:meth:`_slot_extent_skip`) is applied here too — before this parity fix the T/2 path
        omitted it, so it turbo-decoded every noise slot at T/2's ~1.44x cost and handed those
        noise ``channel_llr`` to Chase (2026-08-29 review §10; brief 1.9).
        """
        sps = self.pm.sps
        half = self._half_symbol()
        audio = np.asarray(audio, dtype=float)
        if self.cfg.whiten_qrm:
            audio = self._whiten(audio)
        n_stream = int(meta["n"])
        mf, info = self._gate_and_acquire(audio, meta, n_stream, gate_k,
                                          n_stream * int(n_frames))
        if mf is None:
            return [None] * int(n_frames), info
        k = np.arange(n_stream)
        skip = self._slot_extent_skip(mf, info.frame_start, n_stream, int(n_frames))
        results = []
        proof = _LeadProof(self)
        ppm_adopted: list[float] = []
        for i in range(int(n_frames)):
            if skip[i] or decode_budget.spent_out():      # SP-3: a spent window decodes no further slot
                results.append(None)
                continue
            base = info.frame_start + i * n_stream * sps
            pos = base + sps * k
            if self.cfg.track_timing:
                a, b = self._track_timing(mf, base, meta)
                tracked = pos + (a + b * k)
                if self._timing_score(mf, tracked, meta) > self._timing_score(mf, pos, meta):
                    pos = tracked
                    ppm_adopted.append(b / sps * 1e6)   # see receive_burst
            if pos[-1] >= mf.size - 1 or (pos[0] - half) < 0:
                results.append(None)
                continue
            y0 = self._interp(mf, pos)
            y1 = self._interp(mf, pos - half)
            nv_i = self._noise_var_for(y0, info, noise_var)
            proof.decode(i, results, lambda y0=y0, y1=y1, nv_i=nv_i: self._demodulate_fs(
                y0, y1, meta, noise_var=nv_i))
            self._stop_past_burst(results, skip, burst_len_of)
            # The live-Doppler feed, as in `receive_burst` (fix/t2-doppler-feed, 2026-11-14): this path is the
            # station's default receiver since 2026-09-13, and without the feed its DopplerTracker never filled,
            # so the Doppler-gated rungs 0/1/11/15 were reachable only through a declared `--doppler`. The
            # snapshots come from the on-time phase `y0`, the same samples `receive_burst` fits.
            self._feed_channel_snaps(info, results, y0, meta, sps)
        proof.finish(info)
        if ppm_adopted:
            info.clock_ppm = float(np.mean(ppm_adopted))
        return results, info
