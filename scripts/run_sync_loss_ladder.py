#!/usr/bin/env python3
"""Where do the 7 dB go between AWGN and ``ccir_moderate`` on a long spread frame?

The question, and why it needs a ladder rather than another waveform
-------------------------------------------------------------------
Two independent mid-ladder rung families have now been built for the −11…−1 dB@4k
hole and both died at the same wall:

* **Coherent DS-spread BPSK** (``scripts/run_midladder_rungs.py``): R=8 declares
  **−11 dB@4k on AWGN** and **−4 dB on ccir_moderate**. Seven dB.
* **Differential DS-spread** (``scripts/run_differential_rungs.py``,
  ``docs/bench_results/differential_midladder_2026-09-22.md``): DQPSK R=32 declares
  −10 AWGN / −6 moderate. Four dB, at half the rate.

The differential family was built to remove the coherent channel estimate, on the
hypothesis that the estimate was the fading loss. It lost the same way, so that
hypothesis is falsified, and the loss is known to sit **after acquisition**
(``dqpsk-r32`` at −8 dB@4k on moderate delivers 0.32 excluding its acquisition
misses, against 1.00 at chip rate on the same frames). Two families have been built
against an unlocated mechanism. This harness locates it before a third is.

The method is not new — it worked once already
----------------------------------------------
``run_midladder_rungs``'s docstring records a ladder of genie receivers that located
the **AWGN** loss exactly: every arm flat until genie timing, which was 24/24 at every
SNR. That led to a named defect (a Schmidl–Cox CFO wrap of exactly one alias step,
fs/ls = 125 Hz), commit a49e119, and +5 dB on AWGN for no wire change. **That ladder
had never been run on a fading channel.** This runs it there, and adds the two arms
that only mean something under fading (genie CFO, genie channel).

The arms, each removing exactly one more thing, cumulatively
------------------------------------------------------------
Every arm but the last decodes **the same received audio array**, so they are paired
frame by frame, not merely seed by seed.

======================  ====================================================
``passband``            as shipped: own Schmidl–Cox acquisition, own CFO, own
                        fine timing, drift tracker on, and — because
                        :meth:`OTALink.receive` forwards ``noise_var=None`` —
                        ``TurboLink._estimate_noise``'s hardwired 10 dB
                        symbol-rate fallback.
``+noise_var``          the **exact realised** complex noise variance at the
                        decoder input, measured as ``mean|y − y_clean|²`` on
                        this very frame (not a model of it).
``+no_tracker``         ``track_timing`` off — the arm the AWGN ladder had.
``+genie_timing``       the true frame start handed in, so acquisition and the
                        fine-timing search are removed entirely.
``+genie_cfo``          the true carrier offset handed in. It is **0.0 Hz by
                        construction** here: no dial offset is applied and the
                        CCIR profiles carry ``doppler_shift_hz = 0``, so
                        anything the receiver estimates is estimator error.
``+genie_channel``      the equalizer's per-symbol taps ``h[k, l]`` handed in,
                        removing channel *estimation* while keeping the fade's
                        amplitude nulls. Obtained by least squares from the
                        **noiseless** faded observation of the same realisation
                        against the **true** transmitted chips (below).
``chip_rate``           no passband chain at all — the fade applied directly to
                        the chip stream, which is ``run_midladder_rungs`` leg A.
                        Paired on the message only; its fade is a different
                        realisation at a different sample rate.
======================  ====================================================

``passband`` minus ``+genie_channel`` **on ccir_moderate** is what a better receiver
could recover; what survives every genie — ``+genie_channel`` on moderate against the
same arm on AWGN — is **irreducible Rayleigh outage**, because a frame spanning too
little of a fade has no time diversity and no receiver fix reaches it. Those two
numbers are the deliverable.

The other three legs
--------------------
* **leg CFO** — the residual-CFO *tolerance*: everything genie except a deliberately
  left offset, swept 0…2 Hz. It says what precision the frame length demands, which
  is the bar any CFO estimator has to clear.
* **leg FIX** — the shipped path against the shipped path with ONE estimator swapped
  (:func:`multilag_cfo`) and against the genie upper bound, so "what would fixing it
  be worth" is measured rather than projected. Nothing in ``modem/`` is touched.
* **leg SPLIT** — ``ccir_moderate`` is 1 ms **and** 0.5 Hz; this moves one at a time
  (Doppler at fixed delay, delay at fixed Doppler) so a fix aimed at the wrong one of
  the two is not designed on a bundled number.

How each genie is made honest
-----------------------------
* **True frame start.** ``lead + 2·span·sps + preamble_symbols·sps`` — TX RRC delay
  plus RX matched-filter delay plus the acquisition preamble. It is not asserted from
  theory: :func:`selftest` checks it against the shipped acquisition on AWGN at
  +20 dB@4k, where the two agree to **0 samples**.
* **Deterministic fade.** :func:`channel_sim.profiles._watterson_real` with
  ``channel=None`` builds a fresh ``WattersonChannel(seed=…, continuous=False)`` per
  call, so the same seed and the same input length give a bit-identical realisation
  (:func:`selftest` asserts ``max|Δ| = 0``). That is what lets the noiseless twin of a
  noisy frame exist at all.
* **Exact noise variance and exact channel** both come from that twin: the noise is
  ``y − y_clean`` at the decoder's own sampling instants (white, so one variance
  serves every arm — de-rotation by any CFO is unit-modulus and cannot change it), and
  the taps are the least-squares fit of ``y_clean[k] = Σ_l h[k,l]·x[k−l]`` over short
  blocks against the true chips. The fit's residual is reported per point
  (``genie_resid_db``); it runs **−42 dB** at R=8 on ccir_moderate — a self-noise
  ceiling ~40 dB below the SNRs this ladder operates at, so it cannot explain any
  arm-to-arm difference reported.

Nothing here ships
------------------
This is a diagnostic. It builds no rung, edits no ladder, and adds no waveform:
``arq/rate_control.py``, ``arq/phy.py`` and ``arq/link.py`` are untouched and
``DEFAULT_LADDER`` is still 19 rungs. It reuses ``run_midladder_rungs``'s geometry
verbatim (``spread_config``, ``build_ota``, the R=8 baseline in
``results/midladder_finecfo_m64.json``) so its rows are comparable with that family's
published ones rather than a re-derivation of them.

Evidence class: ``passband-sim`` (every arm but ``chip_rate``, which is ``sim``).
Nothing here has been on the air.

Usage
-----
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        python scripts/run_sync_loss_ladder.py --frames 32 --jobs 8
    python scripts/run_sync_loss_ladder.py --selftest      # seconds, no sweep
    python scripts/run_sync_loss_ladder.py --leg split     # Doppler / delay only
    python scripts/run_sync_loss_ladder.py --second-spread 16   # R=16 as well
"""

from __future__ import annotations

# Pin the BLAS thread pools BEFORE importing numpy: the sweep fans out with
# multiprocessing and NumPy otherwise starts its own pool inside every worker
# (CLAUDE.md measurement discipline — 2.4x on an identical workload).
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from channel_sim.awgn import add_snr4k_noise, snr4k_noise_var, tx_power
from channel_sim.profiles import _watterson_real, two_path_profile
from channel_sim.watterson import ChannelProfile, WattersonChannel
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from modem.passband import rx_convolve, SHIPPED_SYMBOL_RATE
from modem.turbo_link import TurboLink

import scripts.run_midladder_rungs as MID
from scripts.run_midladder_rungs import (
    AUDIO_FS,
    LEAD_SILENCE_S,
    TAIL_SILENCE_S,
    build_link,
    build_ota,
    code,
    spread_config,
)

#: The chip rate this diagnostic runs at. Written once, imported from the modem, because
#: it sets the Es/N0 → SNR@4k conversion and therefore the x-axis of every curve below
#: (`scripts/tests/test_shipped_symbol_rate.py`).
CHIP_RATE = SHIPPED_SYMBOL_RATE

#: The mid-ladder family's acquisition geometry. ``m=64`` (0.512 s preamble) is the value
#: ``run_midladder_rungs`` leg E measured as removing acquisition as the binding term, and
#: it is what ``results/midladder_finecfo_m64.json`` — the baseline these rows are quoted
#: against — was produced with. ``fine_cfo`` is off for the same reason that file's was:
#: on a fading path the whole-frame fine stage fits the fade rather than a CFO
#: (``run_midladder_rungs`` docstring, defect 2).
OTA_M = 64
FINE_CFO = False

#: Arms, in the order they are removed. Cumulative: each includes everything above it.
ARMS: tuple[str, ...] = (
    "passband",
    "noise_var",
    "no_tracker",
    "genie_timing",
    "genie_cfo",
    "genie_channel",
    "chip_rate",
)

#: Leg FIX: the shipped path, the shipped path with a multi-lag CFO estimate swapped in,
#: and the genie upper bound the two are read against. Not part of the cumulative ladder —
#: ``multilag_cfo`` removes nothing, it *replaces* something, which is a different kind of
#: arm and is kept in its own leg so the ladder's arithmetic stays a subtraction.
FIX_ARMS: tuple[str, ...] = ("passband", "multilag_cfo", "genie_cfo")

#: Least-squares block for the genie channel fit, in chips. 32 chips is 16 ms at
#: 2000 chips/s against a 0.85 s coherence time at 0.5 Hz — the fade is constant across a
#: block to far better than the fit's own residual — while still being long enough to
#: over-determine ``n_taps`` = 6. The fit is against a NOISELESS observation, so unlike
#: the shipped ``dd_window`` (512 chips) there is no noise-averaging requirement to trade
#: against; the block is short purely to track the fade.
GENIE_BLOCK = 32

#: The ladder's primary operating point. R=8 is the best-understood mid-ladder rung and
#: the one whose AWGN genie ladder is published; its frame is 8.06 s, which is what makes
#: it interact with a 0.85 s fade in the first place.
PRIMARY_SPREAD = 8

#: SNR@4k grid for the arm ladder at the primary rung, in 1 dB steps. Deliberately wider
#: than any single arm's waterfall — the shipped passband arm declares −4 dB on moderate
#: while the genie arms reach −12, so a grid that stopped at either would hide the other's
#: curve — and finer than the 2 dB the rung families are quoted on, because a stage
#: boundary here is a *difference* of two floors and a 2 dB grid quantises it to 0 or 2.
LADDER_SNRS: tuple[float, ...] = tuple(float(s) for s in range(-16, 1))


def ladder_snrs(spread: int) -> tuple[float, ...]:
    """:data:`LADDER_SNRS`, shifted by the spreading gain this rung has over R=8.

    DS spreading conserves Eb/N0 and buys 10·log10(R) of SNR@4k (``modem.robust_mode``),
    so R=16's curves sit 3 dB below R=8's. Shifting the grid keeps both rungs' waterfalls
    inside it rather than spending half the sweep on points that decode nothing.
    """
    shift = 10.0 * np.log10(spread / PRIMARY_SPREAD)
    return tuple(round(s - shift) for s in LADDER_SNRS)

#: The sanity point. +20 dB@4k on AWGN must decode every frame on every arm; a harness
#: that has not decoded a known-good input cannot be trusted with anything else
#: (CLAUDE.md measurement discipline, and this repo has printed FER 1.000 across a whole
#: sweep twice for want of exactly this row).
SANITY_SNR_DB = 20.0

#: ``ccir_moderate`` is 1 ms / 0.5 Hz and bundles delay spread with fade rate. These split
#: it: Doppler at fixed 1 ms delay, delay at fixed 0.5 Hz Doppler. At 2000 chips/s a 1 ms
#: echo is exactly two chips and an R=8 frame is 8.06 s, so a 0.5 Hz fade (≈0.85 s
#: coherence time) is spanned about nine times over.
SPLIT_DOPPLER_HZ: tuple[float, ...] = (0.1, 0.2, 0.5, 1.0)
SPLIT_DELAY_MS: tuple[float, ...] = (0.5, 1.0, 2.0)
SPLIT_SNRS: tuple[float, ...] = (-16.0, -14.0, -12.0, -10.0, -8.0, -6.0, -4.0, -2.0, 0.0)
SPLIT_ARMS: tuple[str, ...] = ("passband", "genie_channel", "chip_rate")


# --------------------------------------------------------------------------- #
# Channel construction — one profile object per (delay, Doppler) point.
# --------------------------------------------------------------------------- #
def channel_profile(delay_ms: float, doppler_hz: float) -> ChannelProfile:
    """A two-path equal-power CCIR-shaped profile at this (delay, Doppler).

    ``two_path_profile`` is the same constructor ``channel_sim.profiles`` registers
    ``ccir_good``/``ccir_moderate``/``ccir_poor`` through, so ``(1.0, 0.5)`` here IS
    ``ccir_moderate`` — built by name rather than looked up only so that the split legs
    can move one variable at a time without a fixture per point.
    """
    return two_path_profile(f"two_path_{delay_ms:g}ms_{doppler_hz:g}hz", delay_ms,
                            doppler_hz)


CHANNELS: dict[str, ChannelProfile | None] = {
    "awgn": None,
    "moderate": channel_profile(1.0, 0.5),
}


# --------------------------------------------------------------------------- #
# The genie-channel link. Six lines, and every one of them is a refusal to estimate.
# --------------------------------------------------------------------------- #
class GenieChannelLink(TurboLink):
    """A :class:`TurboLink` whose channel estimate is supplied, not estimated.

    Both estimation entry points — the pilot-cluster LS that seeds the turbo loop
    (:meth:`TurboLink._interp_channel`) and the decision-directed refinement run between
    iterations (:meth:`TurboLink._refine_channel`) — return the frozen ``genie_hser``.
    Everything else in :meth:`TurboLink.demodulate` is shipped code, which is the point:
    the arm must differ from its neighbour in the channel estimate and in nothing else.
    """

    genie_hser: np.ndarray | None = None

    def _interp_channel(self, y, known_val, known_mask, n):  # noqa: D102 - see class
        return self.genie_hser

    def _refine_channel(self, y, xbar, n):                   # noqa: D102 - see class
        return self.genie_hser


_GENIE_LINKS: dict[int, GenieChannelLink] = {}


def genie_link(spread: int) -> GenieChannelLink:
    """The genie-channel twin of ``build_link(spread)`` — same code, same config."""
    if spread not in _GENIE_LINKS:
        c = code()
        _GENIE_LINKS[spread] = GenieChannelLink(
            c, Interleaver(c.n, seed=1), BPDecoder(c.H, max_iter=25, alpha=0.8),
            spread_config(spread))
    return _GENIE_LINKS[spread]


# --------------------------------------------------------------------------- #
# Receiver plumbing. Each of these mirrors one step of `OTALink.receive`; the
# mirroring is asserted rather than trusted — see `selftest`.
# --------------------------------------------------------------------------- #
def downconvert(ota, audio: np.ndarray) -> np.ndarray:
    """Real audio → complex baseband, exactly as :meth:`OTALink._detect` does it."""
    pm = ota.pm
    t = np.arange(audio.size)
    return audio * (2.0 * np.exp(-2j * np.pi * pm.carrier_hz * t / pm.audio_fs))


def matched_filter_at_cfo(ota, bb: np.ndarray, cfo_hz: float) -> np.ndarray:
    """De-rotate by ``cfo_hz`` then matched-filter — the full-length branch of
    :meth:`OTALink._complete_acquire`, with the CFO supplied instead of estimated."""
    pm = ota.pm
    bb_c = bb * np.exp(-1j * 2 * np.pi * cfo_hz * np.arange(bb.size) / pm.audio_fs)
    return rx_convolve(bb_c, pm.rrc)   # the shipped filter, not a copy of it


def multilag_cfo(ota, bb: np.ndarray, coarse_timing: int, cfo0: float) -> float:
    """Hierarchical multi-lag CFO from the SAME preamble the shipped estimator reads.

    **This is a diagnostic, not a proposal that has been gated.** It exists to answer one
    question the arm ladder raises and cannot answer by itself: is the shipped CFO error
    a *fixable estimator* or a floor set by the channel? Nothing in ``modem/`` is touched.

    ``modem.acquisition.estimate_cfo_timing`` reads the repeated preamble at **one** lag,
    ``ls·sps`` = 384 samples = 8 ms, and converts the correlation's phase to a frequency
    by dividing by ``2π·lag/fs``. That divisor is what sets both properties of the
    estimate: the unambiguous range ``±fs/(2·lag)`` = ±62.5 Hz, and the precision, since
    a given phase error maps to a frequency error inversely proportional to the lag. The
    preamble is ``m``·``ls`` long, so with m=64 there are lags up to 32× longer available
    in the same samples, already transmitted and currently unread.

    So: start from the shipped single-lag estimate and refine at lags ``2·ls``, ``4·ls``,
    … ``(m/2)·ls``, each step resolving its own ambiguity against the previous estimate
    (each doubling halves the alias spacing, and the previous estimate is good to well
    inside it). The last step's baseline is 0.256 s, i.e. 32× the precision of the
    shipped one for the same transmitted preamble and one extra pass over it.

    The cost this cannot dodge, and the reason it has to be *measured* rather than
    assumed: a longer lag is also a longer time over which the fade decorrelates the two
    halves of the correlation. At 0.5 Hz the coherence time is ~0.85 s and the longest
    lag here is 0.256 s of it. Whether that trade nets out is leg FIX.
    """
    pm, cfg = ota.pm, ota.cfg
    ls = int(cfg.ls * pm.sps)
    mf0 = rx_convolve(bb, pm.rrc)   # the trace `estimate_cfo_timing` itself ran on
    d, f = int(coarse_timing), float(cfo0)
    j = 2
    while j <= cfg.m // 2:
        lag, span = j * ls, (cfg.m - j) * ls
        if d + span + lag > mf0.size:
            break
        p = np.vdot(mf0[d:d + span], mf0[d + lag:d + lag + span])  # Σ conj(a)·b
        # Unwrap the measured phase onto the branch nearest what `f` already predicts.
        predicted = 2.0 * np.pi * f * lag / pm.audio_fs
        delta = float(np.angle(np.exp(1j * (np.angle(p) - predicted))))
        f += delta / (2.0 * np.pi * lag / pm.audio_fs)
        j *= 2
    return f


def true_frame_start(ota, lead_samples: int) -> int:
    """Matched-filter index of turbo-stream symbol 0, from the emitter's own geometry.

    ``lead_samples`` of keying silence, then the TX RRC's ``span·sps`` group delay, then
    the RX matched filter's identical delay, then the ``ls·m``-symbol acquisition
    preamble. Checked against the shipped acquisition in :func:`selftest`, where the two
    agree to 0 samples on AWGN at +20 dB@4k.
    """
    pm = ota.pm
    return int(lead_samples + 2 * pm.span * pm.sps + ota.preamble_symbols * pm.sps)


def genie_taps(y_clean: np.ndarray, x_full: np.ndarray, offset: int, n: int, n_taps: int,
               block: int = GENIE_BLOCK) -> tuple[np.ndarray, float]:
    """Per-symbol channel taps by LS from a noiseless observation of the true chips.

    Solves ``y_clean[k] = Σ_l h[k,l]·x_full[offset + k − l]`` over overlapping blocks of
    ``block`` chips, which is the same model and the same tap convention
    :meth:`TurboLink._dd_channel` fits — so the result drops straight into the equalizer.
    Two things make it a genie rather than an estimator: the observation carries no
    noise, and ``x_full`` is the transmitted sequence rather than a decision.

    Returns ``(hser, residual_db)`` where the residual is
    ``10·log10(Σ|y_clean − ŷ|² / Σ|y_clean|²)`` — the fraction of the received energy the
    tap model fails to explain, which bounds how much of any arm-5 failure could be the
    genie's own fault. Report it; do not assume it.

    What that residual **is**, measured: the ``block``-long hold, not estimation error —
    the fit sees no noise, and on a static channel it recovers the taps to 1e-10
    (``scripts/tests/test_run_sync_loss_ladder.py``). It runs −42 dB at R=8 on
    ccir_moderate, i.e. a self-noise ceiling ~40 dB below the −16…0 dB@4k the ladder
    operates at, so it cannot be the explanation for any arm-to-arm difference reported.
    """
    hser = np.zeros((n, n_taps), dtype=complex)
    half = block // 2
    for bs in range(0, n, block):
        lo, hi = bs, min(bs + block, n)
        rows = np.arange(max(0, lo - half), min(n, hi + half))
        a = np.stack([x_full[offset + rows - l] for l in range(n_taps)], axis=1)
        hser[lo:hi] = np.linalg.lstsq(a, y_clean[rows], rcond=None)[0][None, :]
    k = np.arange(n)
    recon = np.zeros(n, dtype=complex)
    for l in range(n_taps):
        recon += hser[:, l] * x_full[offset + k - l]
    num = float(np.sum(np.abs(y_clean - recon) ** 2))
    den = float(np.sum(np.abs(y_clean) ** 2))
    return hser, 10.0 * np.log10(num / den) if den > 0 else float("nan")


# --------------------------------------------------------------------------- #
# One frame, every arm, on one received audio array.
# --------------------------------------------------------------------------- #
def make_frame(ota, profile: ChannelProfile | None, snr4k_db: float, msg_seed: int,
               fade_seed: int, noise_seed: int):
    """One transmitted frame, its faded noiseless twin, and the noisy version.

    The noise reference is taken on the KEYED samples **before** the fade — the R3
    transmit-power convention ``channel_sim.profiles.make_profile`` and every published
    FER curve in this repo use. Normalising to the faded power would divide the outage
    out of the very measurement being made (7.6 dB at FER 0.05).
    """
    msg = np.random.default_rng(msg_seed).integers(0, 2, code().k)
    audio, meta = ota.transmit(msg)
    lead = np.zeros(int(LEAD_SILENCE_S * AUDIO_FS))
    tail = np.zeros(int(TAIL_SILENCE_S * AUDIO_FS))
    keyed = np.concatenate([lead, audio, tail])
    clean = (keyed if profile is None
             else _watterson_real(profile, keyed, AUDIO_FS, fade_seed))
    sigma2 = snr4k_noise_var(tx_power(keyed), snr4k_db, AUDIO_FS, band="real")
    noise = np.sqrt(sigma2) * np.random.default_rng(noise_seed).standard_normal(keyed.size)
    return msg, meta, int(meta["n"]), lead.size, clean, clean + noise


def run_cfo_tolerance(spread: int, profile: ChannelProfile | None, snr4k_db: float,
                      residual_hz: float, msg_seed: int, fade_seed: int,
                      noise_seed: int) -> int:
    """Decode one frame with everything genie EXCEPT a deliberately left residual CFO.

    Genie timing, exact noise variance, and the true carrier offset **minus**
    ``residual_hz`` removed — so the decoder sees exactly ``residual_hz`` of uncorrected
    offset and nothing else is wrong. That locates the tolerance cliff the frame length
    sets, which is the quantity the Schmidl–Cox estimate has to beat. A residual is a
    unit-modulus rotation, so the noise variance is the same one the zero-residual arm
    measures.
    """
    ota = build_ota(spread, FINE_CFO, OTA_M)
    msg, meta, n, lead_n, clean, noisy = make_frame(
        ota, profile, snr4k_db, msg_seed, fade_seed, noise_seed)
    pos = true_frame_start(ota, lead_n) + ota.pm.sps * np.arange(n)
    y0 = ota._interp(matched_filter_at_cfo(ota, downconvert(ota, noisy), 0.0), pos)
    yc = ota._interp(matched_filter_at_cfo(ota, downconvert(ota, clean), 0.0), pos)
    nv = float(np.mean(np.abs(y0 - yc) ** 2))
    # Removing (−residual) leaves exactly +residual uncorrected.
    y = ota._interp(matched_filter_at_cfo(ota, downconvert(ota, noisy), -residual_hz), pos)
    res = ota.turbo.demodulate(y, meta, noise_var=nv)
    return int(not np.any(res.message_bits != msg))


def run_frame(spread: int, profile: ChannelProfile | None, snr4k_db: float,
              msg_seed: int, fade_seed: int, noise_seed: int,
              arms: tuple[str, ...]) -> dict:
    """Decode one frame through every requested arm and report what each did.

    The passband arms all consume the SAME ``noisy`` array, so a difference between two
    of them is the thing removed between them and cannot be a different channel draw.
    ``chip_rate`` is the exception and is labelled as such: it has no passband chain, so
    its fade is a different realisation at a different sample rate, and it is paired on
    the message only.

    Only :class:`ValueError` is caught, and only around the calls that can legitimately
    raise it (``OTALink``'s acquisition miss / frame-past-end-of-audio). An API error
    counted as a frame error has faked a whole sweep twice in this repo.
    """
    ota = build_ota(spread, FINE_CFO, OTA_M)
    link, pm, cfg = ota.turbo, ota.pm, ota.turbo.cfg
    sps = pm.sps

    msg, meta, n, lead_n, clean, noisy = make_frame(
        ota, profile, snr4k_db, msg_seed, fade_seed, noise_seed)
    out: dict = {"snr4k_db": snr4k_db, "spread": spread, "arms": {}}

    # --- the genie sampling grid, shared by arms 4-6 ------------------------ #
    start_true = true_frame_start(ota, lead_n)
    pos_true = start_true + sps * np.arange(n)
    bb_noisy = downconvert(ota, noisy)
    mf_g = matched_filter_at_cfo(ota, bb_noisy, 0.0)
    y_g = ota._interp(mf_g, pos_true)
    y_clean = ota._interp(matched_filter_at_cfo(ota, downconvert(ota, clean), 0.0),
                          pos_true)
    # White noise through a linear filter stays white, and de-rotating by any CFO is a
    # unit-modulus multiply, so this one variance is exact for every arm's sampling grid.
    noise_var_true = float(np.mean(np.abs(y_g - y_clean) ** 2))
    out["noise_var_true"] = noise_var_true

    # --- shipped acquisition, shared by arms 1-3 ---------------------------- #
    acq_failed = False
    try:
        mf_s, info = ota._complete_acquire(bb_noisy, ota._detect_bb(bb_noisy), n)
    except ValueError:      # the one expected failure: acquisition missed the frame
        acq_failed = True
        mf_s, info = None, None

    if info is not None:
        out["timing_err_samples"] = int(info.frame_start - start_true)
        out["timing_err_symbols"] = (info.frame_start - start_true) / sps
        out["cfo_hz"] = float(info.cfo_hz)

    def _decode(arm: str) -> dict:
        """One arm. Returns ``{decoded, acq_miss}`` and, where it has one, a diagnostic."""
        if arm in ("passband", "noise_var", "no_tracker"):
            if acq_failed:
                return {"decoded": 0, "acq_miss": 1}
            nv = None if arm == "passband" else noise_var_true
            track = arm != "no_tracker"
            pos = info.frame_start + sps * np.arange(n)
            if track:
                a, b = ota._track_timing(mf_s, info.frame_start, meta)
                pos_t = pos + (a + b * np.arange(n))
                if ota._timing_score(mf_s, pos_t, meta) > ota._timing_score(mf_s, pos, meta):
                    pos = pos_t
            if pos[-1] >= mf_s.size - 1:
                return {"decoded": 0, "acq_miss": 1}
            res = link.demodulate(ota._interp(mf_s, pos), meta, noise_var=nv)
            return {"decoded": int(not np.any(res.message_bits != msg)), "acq_miss": 0}

        if arm == "multilag_cfo":
            # The shipped receive path with ONE estimator swapped: same acquisition
            # timing search, same tracker, same (absent) noise variance, same decoder.
            if acq_failed:
                return {"decoded": 0, "acq_miss": 1}
            f = multilag_cfo(ota, bb_noisy, info.coarse_timing, float(info.cfo_hz))
            mf = matched_filter_at_cfo(ota, bb_noisy, f)
            start, _corr = ota._fine_timing(mf, info.coarse_timing)
            pos = start + sps * np.arange(n)
            a, b = ota._track_timing(mf, start, meta)
            pos_t = pos + (a + b * np.arange(n))
            if ota._timing_score(mf, pos_t, meta) > ota._timing_score(mf, pos, meta):
                pos = pos_t
            if pos[-1] >= mf.size - 1:
                return {"decoded": 0, "acq_miss": 1}
            res = link.demodulate(ota._interp(mf, pos), meta, noise_var=None)
            return {"decoded": int(not np.any(res.message_bits != msg)), "acq_miss": 0,
                    "multilag_cfo_hz": f}

        if arm == "genie_timing":
            # Genie start, shipped CFO: re-filter at the acquired offset, sample truth.
            if acq_failed:
                return {"decoded": 0, "acq_miss": 1}
            y = ota._interp(mf_s, pos_true)
            res = link.demodulate(y, meta, noise_var=noise_var_true)
            return {"decoded": int(not np.any(res.message_bits != msg)), "acq_miss": 0}

        if arm == "genie_cfo":
            res = link.demodulate(y_g, meta, noise_var=noise_var_true)
            return {"decoded": int(not np.any(res.message_bits != msg)), "acq_miss": 0}

        if arm == "genie_channel":
            stream, _ = link.modulate(msg)
            x_full = np.concatenate([ota._preamble, np.asarray(stream, dtype=complex)])
            hser, resid = genie_taps(y_clean, x_full, ota.preamble_symbols, n, cfg.n_taps)
            gl = genie_link(spread)
            gl.genie_hser = hser
            res = gl.demodulate(y_g, meta, noise_var=noise_var_true)
            return {"decoded": int(not np.any(res.message_bits != msg)),
                    "acq_miss": 0, "genie_resid_db": resid}

        if arm == "chip_rate":
            cl = build_link(spread)
            rng = np.random.default_rng(fade_seed ^ 0x5EED)
            stream, cmeta = cl.modulate(msg)
            x = np.asarray(stream, dtype=complex)
            px = tx_power(x)
            if profile is not None:
                x = WattersonChannel(profile, fs=CHIP_RATE, rng=rng).apply(x)
            y, nv = add_snr4k_noise(x, px, snr4k_db, CHIP_RATE, rng)
            res = cl.demodulate(y, cmeta, noise_var=nv)
            return {"decoded": int(not np.any(res.message_bits != msg)), "acq_miss": 0}

        raise ValueError(f"unknown arm {arm!r}")

    for arm in arms:
        out["arms"][arm] = _decode(arm)
    return out


# --------------------------------------------------------------------------- #
# Sweep drivers
# --------------------------------------------------------------------------- #
def _point(task: tuple) -> dict:
    """One (spread, channel, SNR) point: ``n_frames`` frames through every arm."""
    spread, chan_key, profile, snr, n_frames, base, arms = task
    rows = [run_frame(spread, profile, snr,
                      msg_seed=base + 11 * i,
                      fade_seed=base + 101 * i + 7,
                      noise_seed=base + 211 * i + 13,
                      arms=arms)
            for i in range(n_frames)]
    agg = {"spread": spread, "channel": chan_key, "snr4k_db": snr, "n": n_frames,
           "arms": {}}
    for arm in arms:
        agg["arms"][arm] = {
            "decoded": sum(r["arms"][arm]["decoded"] for r in rows),
            "acq_miss": sum(r["arms"][arm]["acq_miss"] for r in rows),
            # Per-frame outcomes, kept because the arms are paired on the SAME received
            # audio: a difference of counts between two arms is a weak statement, while
            # the discordant pairs behind it support an exact test (:func:`mcnemar_p`).
            # Throwing these away is what forces a "sweep" to be read as independent
            # samples when it is not.
            "outcomes": [r["arms"][arm]["decoded"] for r in rows],
        }
    resid = [r["arms"][a].get("genie_resid_db") for r in rows for a in arms
             if "genie_resid_db" in r["arms"][a]]
    if resid:
        agg["genie_resid_db"] = float(np.median(resid))
    terr = [r["timing_err_symbols"] for r in rows if "timing_err_symbols" in r]
    if terr:
        agg["timing_err_symbols_median"] = float(np.median(terr))
        agg["timing_err_symbols_absmax"] = float(np.max(np.abs(terr)))
        agg["timing_err_nonzero_frac"] = float(np.mean(np.abs(np.array(terr)) > 0.5))
    ml = np.abs([r["arms"]["multilag_cfo"]["multilag_cfo_hz"] for r in rows
                 if "multilag_cfo_hz" in r["arms"].get("multilag_cfo", {})])
    if ml.size:
        agg["multilag_abs_median_hz"] = float(np.median(ml))
        agg["multilag_abs_p90_hz"] = float(np.percentile(ml, 90))
        agg["multilag_wrap_frac"] = float(np.mean(ml > 50.0))
    cfo = np.abs([r["cfo_hz"] for r in rows if "cfo_hz" in r])
    if cfo.size:
        agg["cfo_abs_median_hz"] = float(np.median(cfo))
        agg["cfo_abs_p90_hz"] = float(np.percentile(cfo, 90))
        agg["cfo_abs_max_hz"] = float(np.max(cfo))
        # A wrap is a whole alias step of fs/ls = 2000/16 = 125 Hz, not a big residual:
        # it is the failure mode a49e119 named on AWGN, and it has to be counted apart
        # from ordinary estimator error or the two average into a meaningless number.
        agg["cfo_wrap_frac"] = float(np.mean(cfo > 50.0))
    return agg


def _run(tasks: list, jobs: int) -> list[dict]:
    t0 = time.time()
    if jobs > 1:
        with Pool(jobs, maxtasksperchild=4) as pool:
            rows = pool.map(_point, tasks, chunksize=1)
    else:
        rows = [_point(t) for t in tasks]
    print(f"    ({time.time() - t0:.0f} s wall on {jobs} workers)")
    return rows


def leg_sanity(spread: int, n_frames: int, jobs: int, arms: tuple[str, ...]) -> dict:
    """+20 dB@4k on AWGN, every arm. Read this before anything else in the file."""
    rows = _run([(spread, "awgn", None, SANITY_SNR_DB, n_frames, 40000, arms)], jobs)
    row = rows[0]
    row["sanity_ok"] = all(row["arms"][a]["decoded"] == n_frames for a in arms)
    return row


def leg_ladder(spread: int, n_frames: int, jobs: int, arms: tuple[str, ...],
               snrs: tuple[float, ...] | None = None) -> list[dict]:
    """The paired arm ladder on AWGN and ccir_moderate across ``snrs``."""
    snrs = ladder_snrs(spread) if snrs is None else snrs
    tasks = []
    for chan_key, profile in CHANNELS.items():
        for i, snr in enumerate(snrs):
            tasks.append((spread, chan_key, profile, float(snr), n_frames,
                          50000 + 1000 * i, arms))
    return _run(tasks, jobs)


#: Residual CFO offsets for the tolerance leg, in Hz. An R=8 frame is 8.06 s, so 0.5 Hz
#: is already four cycles of rotation across it; the grid brackets the cliff
#: ``run_midladder_rungs`` measured on AWGN at +10 dB@4k (12/12 at 1.0 Hz, 0/12 at 1.5).
CFO_RESIDUALS_HZ: tuple[float, ...] = (0.0, 0.1, 0.2, 0.5, 0.75, 1.0, 1.5, 2.0)

#: The tolerance leg runs well above the waterfall on purpose: at −4 dB@4k the genie arms
#: deliver ~1.0, so a failure there is the residual CFO and cannot be blamed on SNR.
CFO_TOLERANCE_SNR_DB = -4.0


def _cfo_point(task: tuple) -> dict:
    """One (channel, residual) tolerance point."""
    spread, chan_key, profile, snr, residual, n_frames, base = task
    ok = sum(run_cfo_tolerance(spread, profile, snr, residual,
                               msg_seed=base + 11 * i,
                               fade_seed=base + 101 * i + 7,
                               noise_seed=base + 211 * i + 13)
             for i in range(n_frames))
    return {"spread": spread, "channel": chan_key, "snr4k_db": snr,
            "residual_hz": residual, "decoded": ok, "n": n_frames}


def leg_cfo(spread: int, n_frames: int, jobs: int) -> list[dict]:
    """How much residual CFO this frame length tolerates — the cliff, on both channels."""
    tasks = [(spread, chan, profile, CFO_TOLERANCE_SNR_DB, float(f), n_frames,
              70000 + 1000 * i)
             for chan, profile in CHANNELS.items()
             for i, f in enumerate(CFO_RESIDUALS_HZ)]
    t0 = time.time()
    if jobs > 1:
        with Pool(jobs, maxtasksperchild=4) as pool:
            rows = pool.map(_cfo_point, tasks, chunksize=1)
    else:
        rows = [_cfo_point(t) for t in tasks]
    print(f"    ({time.time() - t0:.0f} s wall on {jobs} workers)")
    return rows


def leg_split(spread: int, n_frames: int, jobs: int,
              arms: tuple[str, ...] = SPLIT_ARMS) -> list[dict]:
    """Doppler at fixed delay, then delay at fixed Doppler — the two `ccir_moderate`
    bundles together. The (1.0 ms, 0.5 Hz) cell is `ccir_moderate` itself and is run
    once, appearing in both series."""
    tasks = []
    seen: set[tuple[float, float]] = set()
    for delay_ms, dop in ([(1.0, d) for d in SPLIT_DOPPLER_HZ]
                          + [(d, 0.5) for d in SPLIT_DELAY_MS]):
        if (delay_ms, dop) in seen:
            continue
        seen.add((delay_ms, dop))
        for i, snr in enumerate(SPLIT_SNRS):
            tasks.append((spread, f"{delay_ms:g}ms_{dop:g}hz",
                          channel_profile(delay_ms, dop), float(snr), n_frames,
                          60000 + 1000 * i, arms))
    return _run(tasks, jobs)


# --------------------------------------------------------------------------- #
# Reading the result: where the dB went
# --------------------------------------------------------------------------- #
DELIVERY_FRACTION = 0.55
"""The delivery fraction a declared floor corresponds to.

Calibrated, not chosen — ``run_midladder_rungs.FLOOR_DELIVERY_FRACTION``: the unspread
R=1 control delivers 0.563 at 0 dB@4k on ccir_moderate through the passband chain and
rung 3's published floor is 0.0 dB, so this fraction IS the basis the shipped ladder's
floors are already quoted on. Every dB below is a difference of floors on that basis, so
the arithmetic is comparable with the ladder it is diagnosing.
"""


def arm_floor_db(rows: list[dict], chan: str, arm: str,
                 frac: float = DELIVERY_FRACTION) -> float | None:
    """Lowest SNR@4k whose delivery — and every point above it — is at least ``frac``.

    Requiring every higher point too is what stops one lucky sample from declaring a
    floor below the waterfall; it is the same rule
    ``run_midladder_rungs.passband_floor_db`` applies.
    """
    pts = sorted((r for r in rows if r["channel"] == chan and arm in r["arms"]),
                 key=lambda r: r["snr4k_db"])
    if not pts:
        return None
    rates = [p["arms"][arm]["decoded"] / p["n"] for p in pts]
    for i in range(len(pts)):
        if all(r >= frac for r in rates[i:]):
            return float(pts[i]["snr4k_db"])
    return None


def interp_floor_db(rows: list[dict], chan: str, arm: str,
                    frac: float = DELIVERY_FRACTION) -> float | None:
    """:func:`arm_floor_db`, refined to sub-grid resolution by linear interpolation.

    The grid-valued floor can only move in whole grid steps, so a real 1 dB difference
    between two arms reads as either 0 or 2 dB and a single frame's luck can flip which.
    This finds the same crossing — the lowest SNR from which delivery and every point
    above it clear ``frac`` — then interpolates the crossing between that point and the
    one below it. **It is still a 32-frame estimate** (binomial sd ≈ 0.09 at
    ``frac`` = 0.55), so read a stage boundary alongside the paired test, never alone.
    """
    pts = sorted((r for r in rows if r["channel"] == chan and arm in r["arms"]),
                 key=lambda r: r["snr4k_db"])
    if not pts:
        return None
    rates = [p["arms"][arm]["decoded"] / p["n"] for p in pts]
    for i in range(len(pts)):
        if all(r >= frac for r in rates[i:]):
            if i == 0:
                return float(pts[0]["snr4k_db"])   # the grid never brackets it
            lo, hi = pts[i - 1]["snr4k_db"], pts[i]["snr4k_db"]
            r0, r1 = rates[i - 1], rates[i]
            if r1 <= r0:
                return float(hi)
            return float(lo + (hi - lo) * (frac - r0) / (r1 - r0))
    return None


def mcnemar_p(a: list[int], b: list[int]) -> tuple[int, int, float]:
    """Exact two-sided McNemar on two arms' paired per-frame outcomes.

    The arms decode the *same* received audio, so the frames are matched pairs and the
    only information about a difference is in the discordant ones: ``n01`` frames where
    only ``b`` succeeded against ``n10`` where only ``a`` did, tested against Binomial(
    n01+n10, 1/2). Two independent binomial proportions would be the wrong test here and
    would throw away most of the power the pairing bought.
    """
    from math import comb

    n01 = sum(1 for x, y in zip(a, b) if not x and y)
    n10 = sum(1 for x, y in zip(a, b) if x and not y)
    n = n01 + n10
    if n == 0:
        return 0, 0, 1.0
    k = min(n01, n10)
    tail = sum(comb(n, i) for i in range(k + 1)) / (2.0 ** n)
    return n01, n10, min(1.0, 2.0 * tail)


def print_paired_stages(rows: list[dict], arms: tuple[str, ...]) -> dict:
    """The paired test behind each stage boundary, at the SNRs where it bites.

    A stage's dB comes from two floors, each a 32-frame estimate; this says whether the
    arms it separates actually differ on the same frames, and by how many of them.
    """
    out: dict = {}
    print("\n  paired per-frame test for each stage (McNemar, exact, same audio)")
    print("    channel   SNR@4k   stage                          only-lower  only-upper"
          "     p")
    for chan in CHANNELS:
        pts = sorted((r for r in rows if r["channel"] == chan),
                     key=lambda r: r["snr4k_db"])
        for lower, upper in zip(arms, arms[1:]):
            for r in pts:
                a = r["arms"][lower].get("outcomes")
                b = r["arms"][upper].get("outcomes")
                if a is None or b is None:
                    continue
                n01, n10, p = mcnemar_p(a, b)
                if n01 + n10 == 0:
                    continue
                out.setdefault(chan, {}).setdefault(f"{lower}->{upper}", []).append(
                    {"snr4k_db": r["snr4k_db"], "only_lower": n10, "only_upper": n01,
                     "p": p})
                if p < 0.05 or n01 + n10 >= 6:
                    print(f"    {chan:8s} {r['snr4k_db']:+6.0f}   "
                          f"{lower + ' -> ' + upper:30s} {n10:10d}  {n01:10d}  {p:8.5f}")
    return out


def print_ladder(rows: list[dict], arms: tuple[str, ...], n_frames: int) -> dict:
    """The paired table, then the per-stage dB, then the two numbers that decide."""
    snrs = sorted({r["snr4k_db"] for r in rows})
    summary: dict = {"floors": {}, "stage_db": {}}
    for chan in CHANNELS:
        print(f"\n  ccir_{chan}" if chan != "awgn" else "\n  awgn")
        print("    arm             " + " ".join(f"{s:+6.0f}" for s in snrs) + "   floor")
        for arm in arms:
            cells = []
            for s in snrs:
                hit = [r for r in rows if r["channel"] == chan and r["snr4k_db"] == s]
                cells.append(f"{hit[0]['arms'][arm]['decoded']:3d}/{n_frames:<2d}"
                             if hit else "   -  ")
            f = arm_floor_db(rows, chan, arm)
            summary["floors"].setdefault(chan, {})[arm] = f
            print(f"    {arm:15s} " + " ".join(f"{c:>6s}" for c in cells)
                  + f"   {'none' if f is None else f'{f:+.0f} dB'}")

    print("\n  where the dB are, stage by stage (floor at "
          f"{DELIVERY_FRACTION:.2f} delivery, interpolated, {n_frames} frames/point)")
    for chan in CHANNELS:
        print(f"    {chan}:")
        prev = None
        for arm in arms:
            f = interp_floor_db(rows, chan, arm)
            summary.setdefault("interp_floors", {}).setdefault(chan, {})[arm] = f
            gain = None if (f is None or prev is None) else prev - f
            summary["stage_db"].setdefault(chan, {})[arm] = gain
            g = "     " if gain is None else f"{gain:+5.1f}"
            print(f"      {arm:15s} floor {'none' if f is None else f'{f:+5.1f}'} dB"
                  f"   stage {g} dB")
            if f is not None:
                prev = f
    fa = summary.get("interp_floors", {}).get("awgn", {})
    fm = summary.get("interp_floors", {}).get("moderate", {})
    top, bottom = arms[0], arms[-2] if arms[-1] == "chip_rate" else arms[-1]
    if all(fa.get(x) is not None and fm.get(x) is not None for x in (top, bottom)):
        recoverable = fm[top] - fm[bottom]
        irreducible = fa[bottom] - fm[bottom]
        headline = fa[top] - fm[top]
        summary["decomposition_db"] = {
            "awgn_minus_moderate_as_shipped": headline,
            "recoverable_receiver_work_on_moderate": recoverable,
            "irreducible_with_every_genie": irreducible,
            "extra_receiver_loss_caused_by_fading": (fm[top] - fm[bottom]) - (fa[top] - fa[bottom]),
        }
        print(f"\n    the headline gap, decomposed (all at R, 0.55 delivery):")
        print(f"      AWGN − moderate as shipped                  {headline:+5.1f} dB")
        print(f"      of which recoverable receiver work          "
              f"{(fm[top] - fm[bottom]) - (fa[top] - fa[bottom]):+5.1f} dB   "
              f"(the receiver loses {fm[top] - fm[bottom]:.1f} dB on moderate against "
              f"{fa[top] - fa[bottom]:.1f} dB on AWGN)")
        print(f"      of which irreducible with every genie       {irreducible:+5.1f} dB")
    return summary


def print_sync_diagnostics(rows: list[dict]) -> None:
    """What the shipped synchroniser actually reported, per point.

    The arm table says *that* a stage costs dB; this says *what the stage got wrong*.
    ``|cfo|`` is error, not offset: the true carrier offset is 0.0 Hz by construction
    (no dial offset applied, ``doppler_shift_hz = 0`` in the CCIR profiles). ``wrap`` is
    the fraction of frames whose estimate landed a whole ``fs/ls`` = 125 Hz alias step
    away, which is a different failure from a large residual and is counted apart.
    """
    snrs = sorted({r["snr4k_db"] for r in rows})
    print("\n  what the shipped synchroniser reported (true CFO is 0.0 Hz)")
    print("    channel   SNR@4k   |cfo| med   |cfo| p90   |cfo| max   wrap   timing err "
          "(symbols, |max|)")
    for chan in CHANNELS:
        for s in snrs:
            hit = [r for r in rows if r["channel"] == chan and r["snr4k_db"] == s]
            if not hit or "cfo_abs_median_hz" not in hit[0]:
                continue
            r = hit[0]
            print(f"    {chan:8s} {s:+6.0f}   {r['cfo_abs_median_hz']:9.3f}   "
                  f"{r['cfo_abs_p90_hz']:9.3f}   {r['cfo_abs_max_hz']:9.3f}   "
                  f"{r['cfo_wrap_frac']:4.2f}   "
                  f"{r.get('timing_err_symbols_absmax', float('nan')):8.2f}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spread", type=int, default=PRIMARY_SPREAD,
                    help="DS spread factor (the mid-ladder rung R). 8 is the primary arm")
    ap.add_argument("--second-spread", type=int, default=None,
                    help="a second rung for the ladder leg — frame length is the variable "
                         "that interacts with fade rate, so R=16 or 32 is worth a column")
    ap.add_argument("--frames", type=int, default=32,
                    help="frames per point; >=32, paired across arms on identical seeds")
    ap.add_argument("--jobs", type=int, default=min(8, max(1, (os.cpu_count() or 2) - 1)))
    ap.add_argument("--leg", default="ladder,cfo,split",
                    help="comma-separated: ladder, cfo, fix, split")
    ap.add_argument("--selftest", action="store_true",
                    help="verify the genies against the shipped receiver and exit")
    ap.add_argument("--out", default="results/sync_loss_ladder.json")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest(args.spread)

    legs = {t.strip() for t in args.leg.split(",") if t.strip()}
    result: dict = {"chip_rate": CHIP_RATE, "ota_m": OTA_M, "fine_cfo": FINE_CFO,
                    "frames_per_point": args.frames, "arms": list(ARMS),
                    "delivery_fraction": DELIVERY_FRACTION, "legs": {}}

    spreads = [args.spread] + ([args.second_spread] if args.second_spread else [])
    for spread in spreads:
        tag = f"R{spread}"
        print(f"\n=== spread R={spread}  ({MID.info_bps(spread):.1f} bps, "
              f"{MID.frame_seconds(spread):.2f} s frame) ===")

        print(f"  sanity: +{SANITY_SNR_DB:.0f} dB@4k on AWGN, every arm")
        sanity = leg_sanity(spread, args.frames, args.jobs, ARMS)
        result["legs"].setdefault("sanity", {})[tag] = sanity
        cells = " ".join(f"{a}={sanity['arms'][a]['decoded']}/{sanity['n']}" for a in ARMS)
        print(f"    {cells}")
        if not sanity["sanity_ok"]:
            print("    *** SANITY FAILED — the harness is broken; nothing below means "
                  "anything ***")
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(result, indent=2, default=float))
            return 1
        print("    PASS")

        if "ladder" in legs:
            print("\n  leg LADDER — the paired genie ladder")
            rows = leg_ladder(spread, args.frames, args.jobs, ARMS)
            summary = print_ladder(rows, ARMS, args.frames)
            summary["paired"] = print_paired_stages(rows, ARMS)
            result["legs"].setdefault("ladder", {})[tag] = {
                "rows": rows, "summary": summary,
            }
            print_sync_diagnostics(rows)

        if "fix" in legs:
            print("\n  leg FIX — is the CFO error a fixable estimator or a channel floor?")
            rows = leg_ladder(spread, args.frames, args.jobs, FIX_ARMS)
            summary = print_ladder(rows, FIX_ARMS, args.frames)
            summary["paired"] = print_paired_stages(rows, FIX_ARMS)
            result["legs"].setdefault("fix", {})[tag] = {
                "rows": rows, "summary": summary,
            }
            print("\n  |CFO error| (Hz) — shipped single-lag vs multi-lag, same preamble")
            print("    channel   SNR@4k   shipped med   shipped p90   multi med   "
                  "multi p90   multi wrap")
            for chan in CHANNELS:
                for r in sorted((r for r in rows if r["channel"] == chan),
                                key=lambda r: r["snr4k_db"]):
                    if "multilag_abs_median_hz" not in r:
                        continue
                    print(f"    {chan:8s} {r['snr4k_db']:+6.0f}   "
                          f"{r['cfo_abs_median_hz']:11.3f}   {r['cfo_abs_p90_hz']:11.3f}   "
                          f"{r['multilag_abs_median_hz']:9.3f}   "
                          f"{r['multilag_abs_p90_hz']:9.3f}   "
                          f"{r['multilag_wrap_frac']:10.2f}")

        if "cfo" in legs:
            print(f"\n  leg CFO — residual tolerance at {CFO_TOLERANCE_SNR_DB:+.0f} dB@4k "
                  f"(frame {MID.frame_seconds(spread):.2f} s)")
            rows = leg_cfo(spread, args.frames, args.jobs)
            result["legs"].setdefault("cfo", {})[tag] = rows
            print("    channel        "
                  + " ".join(f"{f:5.2f}" for f in CFO_RESIDUALS_HZ) + "  Hz residual")
            for chan in CHANNELS:
                cells = [f"{r['decoded']:2d}/{r['n']:<2d}" for f in CFO_RESIDUALS_HZ
                         for r in rows if r["channel"] == chan and r["residual_hz"] == f]
                print(f"    {chan:12s} " + " ".join(f"{c:>5s}" for c in cells))

        if "split" in legs:
            print("\n  leg SPLIT — Doppler at 1 ms, delay at 0.5 Hz")
            rows = leg_split(spread, args.frames, args.jobs)
            floors: dict = {}
            chans = sorted({r["channel"] for r in rows})
            snrs = sorted({r["snr4k_db"] for r in rows})
            for arm in SPLIT_ARMS:
                print(f"    arm {arm}")
                print("      channel      "
                      + " ".join(f"{s:+6.0f}" for s in snrs) + "   floor (interp)")
                for ch in chans:
                    cells = []
                    for s in snrs:
                        hit = [r for r in rows
                               if r["channel"] == ch and r["snr4k_db"] == s]
                        cells.append(f"{hit[0]['arms'][arm]['decoded']:3d}/{args.frames:<2d}"
                                     if hit else "   -  ")
                    f = interp_floor_db(rows, ch, arm)
                    floors.setdefault(arm, {})[ch] = f
                    print(f"      {ch:12s} " + " ".join(f"{c:>6s}" for c in cells)
                          + f"   {'none' if f is None else f'{f:+.1f} dB'}")
            # The receiver's share at each channel point: how much of the gap between the
            # shipped path and the full genie is recoverable there. A single number for
            # `ccir_moderate` hides that it may be carried entirely by one of the two
            # variables the profile bundles.
            print("      recoverable (passband − genie_channel), per channel point")
            for ch in chans:
                a, b = floors["passband"].get(ch), floors["genie_channel"].get(ch)
                gap = "  n/a" if (a is None or b is None) else f"{a - b:+5.1f}"
                print(f"        {ch:12s} {gap} dB")
            result["legs"].setdefault("split", {})[tag] = {"rows": rows,
                                                           "interp_floors": floors}

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=2, default=float))
    print(f"\nwrote {args.out}")
    return 0


# --------------------------------------------------------------------------- #
def selftest(spread: int = PRIMARY_SPREAD) -> int:
    """Check every genie against the receiver it is meant to be a genie for.

    Four claims, each of which would silently poison the sweep if it were wrong:

    1. the predicted true frame start equals what the shipped acquisition recovers on
       AWGN at +20 dB@4k (the only regime where acquisition is unambiguous);
    2. the fade is deterministic in its seed, which is what makes a noiseless twin of a
       noisy frame possible at all;
    3. ``matched_filter_at_cfo(…, cfo)`` reproduces the shipped
       ``_complete_acquire`` matched filter when handed the CFO it estimated;
    4. the ``passband`` arm decodes bit-identically to ``OTALink.receive`` — i.e. the
       harness's mirror of the shipped receive path really is the shipped path.
    """
    ota = build_ota(spread, FINE_CFO, OTA_M)
    pm, k_bits = ota.pm, code().k
    lead = np.zeros(int(LEAD_SILENCE_S * AUDIO_FS))
    tail = np.zeros(int(TAIL_SILENCE_S * AUDIO_FS))
    start_true = true_frame_start(ota, lead.size)
    ok = True

    for s in range(3):
        msg = np.random.default_rng(700 + s).integers(0, 2, k_bits)
        audio, meta = ota.transmit(msg)
        keyed = np.concatenate([lead, audio, tail])
        n = int(meta["n"])
        sigma2 = snr4k_noise_var(tx_power(keyed), SANITY_SNR_DB, AUDIO_FS, band="real")
        noisy = keyed + np.sqrt(sigma2) * np.random.default_rng(800 + s).standard_normal(
            keyed.size)

        bb = downconvert(ota, noisy)
        mf_s, info = ota._complete_acquire(bb, ota._detect_bb(bb), n)
        d = int(info.frame_start - start_true)
        print(f"  [1] seed {s}: shipped frame_start {info.frame_start}, predicted "
              f"{start_true}, delta {d:+d} samples")
        ok &= (d == 0)

        # `_complete_acquire` filters only the span it was told would be consumed
        # (`need_symbols`) and zero-pads the rest, so the two agree on the consumed
        # samples and nowhere else. Compare where the decoder actually reads.
        mine = matched_filter_at_cfo(ota, bb, float(info.cfo_hz))
        pos = info.frame_start + pm.sps * np.arange(n)
        err = float(np.max(np.abs(ota._interp(mine, pos) - ota._interp(mf_s, pos))))
        print(f"  [3] seed {s}: matched filter reproduces _complete_acquire to {err:.2e} "
              f"over the {n} consumed symbols")
        ok &= (err < 1e-9)

        res_ref, _ = ota.receive(noisy, meta)
        row = run_frame(spread, None, SANITY_SNR_DB, msg_seed=700 + s,
                        fade_seed=1, noise_seed=800 + s, arms=("passband",))
        mine_ok = row["arms"]["passband"]["decoded"] == 1
        ref_ok = not np.any(res_ref.message_bits != msg)
        print(f"  [4] seed {s}: harness passband {mine_ok}, OTALink.receive {ref_ok}")
        ok &= (mine_ok == ref_ok is True)

    prof = CHANNELS["moderate"]
    probe = np.random.default_rng(0).standard_normal(48000)
    a = _watterson_real(prof, probe, AUDIO_FS, 42)
    b = _watterson_real(prof, probe, AUDIO_FS, 42)
    c = _watterson_real(prof, probe, AUDIO_FS, 43)
    print(f"  [2] fade determinism: max|same seed| {np.max(np.abs(a - b)):.2e}, "
          f"max|different seed| {np.max(np.abs(a - c)):.3f}")
    ok &= bool(np.max(np.abs(a - b)) == 0.0 and np.max(np.abs(a - c)) > 0.0)

    row = run_frame(spread, prof, -8.0, msg_seed=1, fade_seed=2, noise_seed=3,
                    arms=("genie_channel",))
    resid = row["arms"]["genie_channel"]["genie_resid_db"]
    print(f"  [5] genie channel residual at R={spread} on ccir_moderate: {resid:.1f} dB "
          f"of the received energy unexplained")
    ok &= bool(resid < -25.0)

    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
