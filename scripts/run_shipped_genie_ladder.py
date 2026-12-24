#!/usr/bin/env python3
"""Does the SHIPPED coherent ladder lose the same 8 dB the mid-ladder family does?

The question
------------
``scripts/run_sync_loss_ladder.py`` ran a ladder of genie receivers on the **mid-ladder
DS-spread family** at R=8 and found **+7.5…+8.8 dB of recoverable receiver work at every
channel point** — flat over Doppler 0.1→1 Hz and delay spread 0.5→2 ms — with **zero
irreducible outage** (``genie_channel`` and the no-passband control land identically;
``docs/bench_results/sync_loss_under_fading_2026-09-22.md``).

That has only ever been measured on the spread family. Rung 3 — the anchor every session
opens on — has never been asked what a genie receiver reaches on it. This harness asks,
on rungs **3, 11 and 0** (the anchor, a mid rung, the top), **through**
:class:`arq.phy.RungLink`: the deployable's own path, not a hand-built link. That is the
consolidation rule (``CLAUDE.md``), and it is load-bearing here rather than decorative —
the last time a caller wired its own PHY the station flew a waveform that was not on the
ladder at all, and a genie ladder run against a hand-built link would measure that link's
deficiency, not the ladder's.

Two answers, both valuable, neither preferred:

* the shipped rungs lose ~8 dB too → the ladder's declared floors are **this receiver**,
  not physics, and the whole ladder moves when it is fixed;
* they lose much less → the mid-ladder family has a **specific** problem (its 8.06 s
  frame? the spreading? ``ota_m=64``?) and the next fix is narrowed considerably.

What is NOT claimed, and the thing that must not be misread
------------------------------------------------------------
Rung 0's ``snr_floor_db = 12.0`` is a **goodput crossover**, not an error-free floor —
``arq/rate_control.py`` says so in its own comment, and 55% of its frames fail at
+12 dB@4k. Nothing below quotes a ladder ``snr_floor_db`` as a floor. Every floor here is
measured by this harness at its own stated criterion, on its own grid, per channel.

The arms, each handed one more thing than the last, cumulatively
-----------------------------------------------------------------
Every arm but the last decodes **the same received audio array**, so they are paired
frame by frame, not merely seed by seed.

====================  =====================================================
``passband``          as shipped: :meth:`arq.phy.RungLink.receive_burst` with
                      ``n_frames=1``. Own CFAR-free acquisition, own coarse
                      CFO + wrap resolver, own ``fine_cfo`` stage (ON for the
                      coherent rungs, unlike the mid-ladder harness), own fine
                      timing, drift tracker on, and the noise variance
                      :meth:`modem.otalink.OTALink._noise_var_for` derives from
                      the gap-measured SNR.
``noise_var``         the **exact realised** complex noise variance at the
                      decoder input, measured as ``mean|y − y_clean|²`` on this
                      very frame. Everything else shipped.
``no_tracker``        ``track_timing`` off. Carried because the published spread
                      table has this row; it is not one of the five terms.
``genie_timing``      the true frame start handed in, so acquisition and the
                      fine-timing search are removed entirely.
``genie_cfo``         the true carrier offset handed in. It is **0.0 Hz by
                      construction**: no dial offset is applied and the CCIR
                      profiles carry ``doppler_shift_hz = 0``, so anything the
                      receiver estimates is estimator error.
``genie_channel``     the equalizer's per-symbol taps ``h[k, l]`` handed in via
                      :meth:`modem.turbo_qam.QAMTurboLink.demodulate`'s own
                      ``genie_hser`` argument — a **shipped** diagnostic entry
                      point, so no subclass is needed on this family. Removes
                      channel *estimation* while keeping the fade's amplitude
                      nulls.
``symbol_rate``       no passband chain at all — the fade applied directly to the
                      symbol stream at 2000 Bd, noise added there. Paired on the
                      message only; its fade is a different realisation at a
                      different sample rate. This is the spread ladder's
                      ``chip_rate`` arm, renamed because these rungs are not
                      spread.
====================  =====================================================

``passband`` minus ``genie_channel`` **on ccir_moderate** is what a better receiver could
recover. What survives every genie — ``genie_channel`` on moderate against the same arm on
AWGN — is **irreducible Rayleigh outage**, which no receiver fix reaches.

The second leg: what KIND of timing error
------------------------------------------
Leg OFFSET displaces the frame start of an otherwise fully-genie receiver by a whole number
of symbols, either way, on AWGN well above the rung's waterfall. It is there because the
arm ladder can only say *that* timing costs dB, and the equalizer's channel model makes a
falsifiable prediction about the sign: it is **causal**, ``y[k] = Σ_l h[k,l]·x[k−l]`` over
``l = 0…n_taps−1``, so a start that is too EARLY is absorbed (the energy moves to tap ``d``)
while a start that is too LATE asks for a negative delay that no tap count can represent.
An asymmetric cliff at +1 symbol says the timing dB are a receiver anchoring past the first
arrival, not estimator jitter — a different defect with a different fix. A symmetric
degradation would falsify that reading. The ladder's own ``timing_err_late_frac`` and
``timing_err_late_median`` say which way the shipped receiver actually errs.

How each genie is made honest
-----------------------------
* **True frame start.** ``lead + 2·span·sps + preamble_symbols·sps`` — TX RRC group delay
  plus RX matched-filter delay plus the ``ls·m`` = 256-symbol acquisition preamble. Not
  asserted from theory: :func:`selftest` checks it against the shipped acquisition on AWGN
  at +20 dB@4k, where the two agree to 0 samples at all three rungs.
* **Deterministic fade.** :func:`channel_sim.profiles._watterson_real` with ``channel=None``
  builds a fresh ``WattersonChannel(seed=…, continuous=False)`` per call, so the same seed
  and input length give a bit-identical realisation. That is what lets the noiseless twin
  of a noisy frame exist at all.
* **Exact noise variance and exact channel** both come from that twin: the noise is
  ``y − y_clean`` at the decoder's own sampling instants (white, so one variance serves
  every arm — de-rotation by any CFO is unit-modulus and cannot change it), and the taps
  are the least-squares fit of ``y_clean[k] = Σ_l h[k,l]·x[k−l]`` over short blocks against
  the true transmitted symbols. The fit's residual is reported per point
  (``genie_resid_db``); read it before reading the arm it belongs to.
* **The mirror is asserted, not trusted.** Arms 2–4 reconstruct the shipped receive path
  and change one thing. :func:`selftest` decodes a ``passband_mirror`` arm — the
  reconstruction with *nothing* changed — and requires it to agree with
  :meth:`RungLink.receive_burst` frame for frame.

Nothing here ships
------------------
A diagnostic. It builds no rung, edits no ladder, adds no waveform: ``arq/rate_control.py``,
``arq/phy.py``, ``arq/link.py`` and ``modem/`` are untouched and ``DEFAULT_LADDER`` is still
19 rungs.

Evidence class: ``passband-sim`` (every arm but ``symbol_rate``, which is ``sim``).
Nothing here has been on the air.

Usage
-----
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        python scripts/run_shipped_genie_ladder.py --frames 32 --jobs 4
    python scripts/run_shipped_genie_ladder.py --selftest       # seconds, no sweep
    python scripts/run_shipped_genie_ladder.py --rungs 3 --frames 8   # a pilot
    python scripts/run_shipped_genie_ladder.py --leg offset     # the sign of the timing loss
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

from arq.phy import RungLink
from arq.rate_control import DEFAULT_LADDER
from channel_sim.awgn import add_snr4k_noise, snr4k_noise_var, tx_power
from channel_sim.profiles import _watterson_real, two_path_profile
from channel_sim.watterson import ChannelProfile, WattersonChannel
from modem.passband import SHIPPED_SYMBOL_RATE

#: The symbol rate the shipped coherent ladder runs at. Imported, never written: it sets
#: the Es/N0 → SNR@4k conversion and therefore the x-axis of every curve below, and it is
#: the rate the ``symbol_rate`` arm applies its fade at
#: (``scripts/tests/test_shipped_symbol_rate.py``).
SYMBOL_RATE = SHIPPED_SYMBOL_RATE

#: The three rungs. The anchor every session opens on (3), a mid rung (11), and the top (0).
#: All three are ``turbo`` mode and share one passband geometry; they differ in
#: constellation, code rate, equalizer window and frame length (1.452 / 0.588 / 0.315 s of
#: modulated stream), and frame length is the variable that interacts with a fade.
DEFAULT_RUNGS: tuple[int, ...] = (3, 11, 0)

#: Arms, in the order things are removed. Cumulative: each includes everything above it.
#: ``no_tracker`` is carried only so this table lines up row for row with the published
#: spread one; it is not one of the five terms the question is about.
ARMS: tuple[str, ...] = (
    "passband",
    "noise_var",
    "no_tracker",
    "genie_timing",
    "genie_cfo",
    "genie_channel",
    "symbol_rate",
)

#: Reference arms decoded on the same audio but NOT part of the cumulative list above (2026-10-04).
#: ``shipped_rx`` is the receiver the station flies today (``RungLink(rung)``, per-frame alignment
#: + peak gate); ``passband`` is the causal fit the genies build on. Placed first so the stage
#: table's headline ("recoverable receiver work") is measured from the deployable receiver.
REFERENCE_ARMS: tuple[str, ...] = ("shipped_rx",)
RUN_ARMS: tuple[str, ...] = REFERENCE_ARMS + ARMS

#: Least-squares block for the genie channel fit, in symbols. 32 symbols is 16 ms at
#: 2000 Bd against a ~0.85 s coherence time at 0.5 Hz — the fade is constant across a block
#: to far better than the fit's own residual — while still over-determining ``n_taps`` = 6
#: (which needs 2L−1 = 11). The fit is against a NOISELESS observation, so unlike the
#: shipped ``dd_window`` (64 symbols) there is no noise-averaging requirement to trade
#: against; the block is short purely to track the fade.
GENIE_BLOCK = 32

#: The sanity point. Every rung must decode every frame on every arm here; a harness that
#: has not decoded a known-good input cannot be trusted with anything else (CLAUDE.md
#: measurement discipline — this repo has printed FER 1.000 across a whole sweep twice for
#: want of exactly this row). +24 dB@4k rather than the spread ladder's +20 because rung 0
#: is 16-QAM r3/4 and its own waterfall is far higher than a spread BPSK rung's.
SANITY_SNR_DB = 24.0

#: SNR@4k grid per rung, in 2 dB steps, wide enough to bracket BOTH the shipped passband
#: arm and the genie arms on BOTH channels — a grid that stopped at either hides the
#: other's curve. Each was set from a pilot sweep (8 frames/point, 4 dB grid) at that rung.
#: Rung 0 is 16-QAM r3/4 and needs ~12 dB more than rung 3's BPSK r1/2, which is the
#: ladder's whole point; its top end runs to +36 because the pilot showed the SHIPPED arm
#: still delivering 5/8 there on `ccir_moderate` — an error floor, not a waterfall, and a
#: grid that stopped at +26 would have reported "no floor" without showing why.
LADDER_SNRS: dict[int, tuple[float, ...]] = {
    3: tuple(float(s) for s in range(-10, 17, 2)),
    11: tuple(float(s) for s in range(-8, 19, 2)),
    0: tuple(float(s) for s in range(4, 37, 2)),
}

#: Leg OFFSET: deliberate frame-start displacements, in SYMBOLS, applied to an otherwise
#: fully-genie receiver. It exists to test one specific reading of the timing stage.
#:
#: The equalizer's channel model is **causal**: ``y[k] = Σ_l h[k,l]·x[k−l]`` for
#: ``l = 0…n_taps−1``. A frame start that is too EARLY makes the receiver read ``x[k−d]``,
#: which that model represents exactly (the energy moves to tap ``d``). A frame start that
#: is too LATE makes it read ``x[k+d]`` — a NEGATIVE delay, which the model cannot
#: represent at any ``n_taps``. So the prediction is a hard asymmetry: early is nearly
#: free while late is fatal, with the cliff between 0 and +1 symbol. Swept on AWGN at a
#: high SNR so a failure is the displacement and cannot be blamed on noise.
OFFSET_SYMBOLS: tuple[int, ...] = (-4, -3, -2, -1, 0, 1, 2, 3, 4)

#: SNR@4k for the offset leg, per rung: comfortably above each rung's own AWGN waterfall
#: (measured at −4.7 / −0.9 / +7.1 dB for rungs 3 / 11 / 0), so every failure there is the
#: displacement.
OFFSET_SNR_DB: dict[int, float] = {3: 8.0, 11: 12.0, 0: 20.0}

#: Leg DELAY: delay spread at fixed 0.5 Hz Doppler, in ms, with 0.0 meaning flat Rayleigh
#: (both taps co-located). At 2000 Bd one symbol is 0.5 ms, so this sweep crosses the
#: one-symbol boundary deliberately.
#:
#: It is the falsification test for the reading leg OFFSET suggests. If the shipped
#: receiver's late anchor is it locking onto whichever of two resolvable paths is
#: momentarily stronger, then the effect must **appear with the second path** and must be
#: absent when the two paths are not separated by a whole symbol: flat Rayleigh and
#: 0.25 ms (half a symbol) should show the shipped arm tracking the genie arm, and 1.0 ms
#: (two symbols) should show it collapsing. A loss that is flat across this sweep —
#: present at zero delay spread — falsifies the reading, and whatever the dB are they are
#: then not this.
DELAY_MS: tuple[float, ...] = (0.0, 0.25, 0.5, 1.0, 2.0)
DELAY_DOPPLER_HZ = 0.5
DELAY_ARMS: tuple[str, ...] = ("shipped_rx", "passband", "genie_timing", "genie_channel")

#: The delivery fraction a floor is declared at. The same 0.55 the spread ladder used, so
#: the two tables' dB are differences on one basis and can be read against each other.
#: ``run_midladder_rungs.FLOOR_DELIVERY_FRACTION`` calibrated it: the unspread R=1 control
#: delivers 0.563 at 0 dB@4k on ccir_moderate through the passband chain, which is where
#: rung 3's published 0.0 dB sits.
DELIVERY_FRACTION = 0.55


def channel_profile(delay_ms: float, doppler_hz: float) -> ChannelProfile:
    """A two-path equal-power CCIR-shaped profile at this (delay, Doppler).

    ``two_path_profile`` is the constructor ``channel_sim.profiles`` registers
    ``ccir_good``/``ccir_moderate``/``ccir_poor`` through, so ``(1.0, 0.5)`` here IS
    ``ccir_moderate`` — built by name rather than looked up only so a future split leg can
    move one variable at a time without a fixture per point.
    """
    return two_path_profile(f"two_path_{delay_ms:g}ms_{doppler_hz:g}hz", delay_ms,
                            doppler_hz)


CHANNELS: dict[str, ChannelProfile | None] = {
    "awgn": None,
    "moderate": channel_profile(1.0, 0.5),
}
#: Channels a run may ask for with ``--channels`` (added 2026-10-22: `good` is rungs 0/1/11's own
#: G1 regime, `rung0_fading_excess_2026-10-22.md`). The default run is unchanged.
AVAILABLE_CHANNELS: dict[str, ChannelProfile | None] = {
    **CHANNELS, "good": channel_profile(0.5, 0.1)}


# --------------------------------------------------------------------------- #
# The link, built ONCE per worker process through the deployable's own entry point.
# --------------------------------------------------------------------------- #
_LINKS: dict[int, RungLink] = {}


def rung_link(rate_idx: int) -> RungLink:
    """:class:`arq.phy.RungLink` for this rung, cached per process.

    The consolidation rule in one line: a rung index goes in, a radio-ready link comes out,
    and this harness never chooses a constellation, a code rate, an equalizer geometry or a
    preamble. Cached because construction builds an LDPC code and a BP decoder, which is
    seconds, and every frame at a rung wants the same object.
    """
    if rate_idx not in _LINKS:
        # The receiver this ladder was measured on and that its offset leg reasons about: the
        # strictly causal channel fit. Since the 2026-09-27 owner gate the bare `RungLink`
        # carries the per-frame alignment (`tap_lead_max=4`, fallback), which absorbs the
        # late-anchor asymmetry the offset leg exists to show (`adaptive_alignment_2026-09-27.md`),
        # so the causal fit is asked for explicitly; the acquisition gate is the shipped one.
        link = RungLink(rate_idx, tap_lead_max=0)
        if link.is_robust:
            raise ValueError(
                f"rung {rate_idx} ({link.name}) is not a coherent rung; this ladder's "
                f"genie arms are the coherent receiver's stages")
        _LINKS[rate_idx] = link
    return _LINKS[rate_idx]


def shipped_link(rate_idx: int) -> RungLink:
    """The bare :class:`arq.phy.RungLink` -- the receiver the station flies TODAY (per-frame
    channel-estimate alignment with fallback, the peak-relative acquisition gate). Added
    2026-10-04: every other arm here is the causal-fit receiver (:func:`rung_link`), so without
    this one the ladder measures what the PRE-2026-09-27 station left on the table."""
    if rate_idx not in _SHIPPED_LINKS:
        _SHIPPED_LINKS[rate_idx] = RungLink(rate_idx)
    return _SHIPPED_LINKS[rate_idx]


_SHIPPED_LINKS: dict[int, RungLink] = {}


# --------------------------------------------------------------------------- #
# Receiver plumbing. Each mirrors one step of `OTALink.receive_burst`; the mirroring is
# asserted rather than trusted — see `selftest`.
# --------------------------------------------------------------------------- #
def downconvert(ota, audio: np.ndarray) -> np.ndarray:
    """Real audio → complex baseband, exactly as :meth:`OTALink._detect` does it."""
    pm = ota.pm
    t = np.arange(audio.size)
    return audio * (2.0 * np.exp(-2j * np.pi * pm.carrier_hz * t / pm.audio_fs))


def matched_filter_at_cfo(ota, bb: np.ndarray, cfo_hz: float) -> np.ndarray:
    """De-rotate by ``cfo_hz`` then matched-filter — the full-length branch of
    :meth:`OTALink._complete_acquire`, with the CFO supplied instead of estimated.

    Full length on purpose. The shipped path windows the filter to the span it will consume
    (``need_symbols``) and zero-pads the rest; a genie arm samples at the TRUE frame start,
    which a badly-acquired window need not cover, and a zero there would read as a decode
    failure caused by the harness. The two agree exactly over the consumed symbols
    (:func:`selftest` check 3).
    """
    pm = ota.pm
    bb_c = bb * np.exp(-1j * 2 * np.pi * cfo_hz * np.arange(bb.size) / pm.audio_fs)
    return np.convolve(bb_c, pm.rrc)


def true_frame_start(ota, lead_samples: int) -> int:
    """Matched-filter index of turbo-stream symbol 0, from the emitter's own geometry.

    ``lead_samples`` of keying silence, then the TX RRC's ``span·sps`` group delay, then the
    RX matched filter's identical delay, then the ``ls·m`` = 256-symbol acquisition
    preamble. Checked against the shipped acquisition in :func:`selftest`, where the two
    agree to 0 samples on AWGN at +24 dB@4k on all three rungs.
    """
    pm = ota.pm
    return int(lead_samples + 2 * pm.span * pm.sps + ota.preamble_symbols * pm.sps)


def genie_taps(y_clean: np.ndarray, x_full: np.ndarray, offset: int, n: int, n_taps: int,
               block: int = GENIE_BLOCK) -> tuple[np.ndarray, float]:
    """Per-symbol channel taps by LS from a noiseless observation of the true symbols.

    Solves ``y_clean[k] = Σ_l h[k,l]·x_full[offset + k − l]`` over overlapping blocks of
    ``block`` symbols, which is the same model and tap convention
    :meth:`modem.turbo_qam.QAMTurboLink._dd_channel` fits — so the result drops straight
    into ``demodulate(genie_hser=…)``. Two things make it a genie rather than an estimator:
    the observation carries no noise, and ``x_full`` is the transmitted sequence rather than
    a decision.

    Returns ``(hser, residual_db)`` where the residual is
    ``10·log10(Σ|y_clean − ŷ|² / Σ|y_clean|²)`` — the fraction of received energy the tap
    model fails to explain, which bounds how much of any genie-arm failure could be the
    genie's own fault. Report it; do not assume it. On a static channel the fit recovers the
    taps to ~1e-10 (``scripts/tests/test_run_shipped_genie_ladder.py``), so what it measures
    on a fading path is the ``block``-long hold, not estimation error.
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
def make_frame(link: RungLink, profile: ChannelProfile | None, snr4k_db: float,
               msg_seed: int, fade_seed: int, noise_seed: int):
    """One transmitted frame, its faded noiseless twin, and the noisy version.

    The frame is keyed by :meth:`RungLink.transmit_burst`, brackets included — the
    deployable's own emitter, so the lead silence the SNR estimator reads is the silence the
    station actually transmits.

    The noise reference is taken on the KEYED samples **before** the fade, the R3
    transmit-power convention every published FER curve in this repo uses. Normalising to
    the faded power would divide the outage out of the very measurement being made (7.6 dB
    at FER 0.05).
    """
    msg = np.random.default_rng(msg_seed).integers(0, 2, link.k)
    keyed = link.transmit_burst([msg])
    lead_n = int(round(link.LEAD_SILENCE_S * link.fs))
    clean = (keyed if profile is None
             else _watterson_real(profile, keyed, link.fs, fade_seed))
    sigma2 = snr4k_noise_var(tx_power(keyed), snr4k_db, link.fs, band="real")
    noise = np.sqrt(sigma2) * np.random.default_rng(noise_seed).standard_normal(keyed.size)
    return msg, lead_n, clean, clean + noise


class AcquisitionMiss(Exception):
    """The one expected failure: the shipped receiver did not find the frame.

    Raised where :meth:`arq.phy.RungLink.receive_burst` signals a miss (``info is None``,
    or a ``None`` result slot). Named so a measurement loop can count it **and nothing
    else** — a bare ``except`` counting an API error as a frame error has faked a whole
    sweep twice in this repo, baseline included.
    """


def run_frame(rate_idx: int, profile: ChannelProfile | None, snr4k_db: float,
              msg_seed: int, fade_seed: int, noise_seed: int,
              arms: tuple[str, ...]) -> dict:
    """Decode one frame through every requested arm and report what each did.

    The passband arms all consume the SAME ``noisy`` array, so a difference between two of
    them is the thing removed between them and cannot be a different channel draw.
    ``symbol_rate`` is the exception and is labelled as such: it has no passband chain, so
    its fade is a different realisation at a different sample rate, and it is paired on the
    message only.

    No bare ``except`` anywhere. The shipped path's own miss is caught as
    :class:`AcquisitionMiss` and counted; everything else propagates and kills the sweep,
    which is the only way a broken harness announces itself.
    """
    link = rung_link(rate_idx)
    ota, pm, turbo = link.ota, link.ota.pm, link.ota.turbo
    cfg, meta = turbo.cfg, link._meta
    n, sps = int(meta["n"]), int(pm.sps)

    msg, lead_n, clean, noisy = make_frame(link, profile, snr4k_db, msg_seed, fade_seed,
                                           noise_seed)
    out: dict = {"snr4k_db": snr4k_db, "rate_idx": rate_idx, "arms": {}}

    # --- the genie sampling grid, shared by arms 4-6 ------------------------ #
    start_true = true_frame_start(ota, lead_n)
    pos_true = start_true + sps * np.arange(n)
    bb_noisy = downconvert(ota, noisy)
    y_g = ota._interp(matched_filter_at_cfo(ota, bb_noisy, 0.0), pos_true)
    y_clean = ota._interp(matched_filter_at_cfo(ota, downconvert(ota, clean), 0.0),
                          pos_true)
    # White noise through a linear filter stays white, and de-rotating by any CFO is a
    # unit-modulus multiply, so this one variance is exact for every arm's sampling grid.
    noise_var_true = float(np.mean(np.abs(y_g - y_clean) ** 2))
    out["noise_var_true"] = noise_var_true

    # --- shipped acquisition, shared by arms 1-4 ---------------------------- #
    # `_gate_and_acquire` is the front end `receive_burst` runs: detect, (no gate — gate_k
    # is None on every RungLink call), coarse CFO + wrap resolve, fine timing, the
    # `fine_cfo` refinement (ON for the coherent family), and the gap SNR estimate.
    mf_s, info = ota._gate_and_acquire(noisy, meta, n, None, n)
    acq_failed = mf_s is None
    if info is not None and not acq_failed:
        out["timing_err_samples"] = int(info.frame_start - start_true)
        out["timing_err_symbols"] = (info.frame_start - start_true) / sps
        out["cfo_hz"] = float(info.cfo_hz)
        out["snr4k_report_db"] = float(info.snr4k_db)
        out["snr_demod_db"] = float(info.snr_demod_db)

    def _mirror(noise_var, track: bool, pos_override=None) -> dict:
        """The shipped per-frame decode with exactly one thing changed.

        Reproduces :meth:`OTALink.receive_burst`'s loop body for ``n_frames=1``: the frame
        starts at ``info.frame_start``, the drift tracker is adopted only when it scores
        better on the known symbols, and the decode is the rung's own turbo link.
        """
        if acq_failed:
            raise AcquisitionMiss("acquisition gated or failed")
        pos = info.frame_start + sps * np.arange(n)
        if track:
            a, b = ota._track_timing(mf_s, info.frame_start, meta)
            tracked = pos + (a + b * np.arange(n))
            if ota._timing_score(mf_s, tracked, meta) > ota._timing_score(mf_s, pos, meta):
                pos = tracked
        if pos_override is not None:
            pos = pos_override
        if pos[-1] >= mf_s.size - 1:
            raise AcquisitionMiss("recovered frame runs past the end of the audio")
        y = ota._interp(mf_s, pos)
        nv = ota._noise_var_for(y, info, noise_var)
        res = turbo.demodulate(y, meta, noise_var=nv)
        return {"decoded": int(not np.any(res.message_bits != msg)), "acq_miss": 0}

    def _decode(arm: str) -> dict:
        """One arm. Returns ``{decoded, acq_miss}`` and, where it has one, a diagnostic."""
        if arm == "shipped_rx":
            results, rx_info = shipped_link(link.rate_idx).receive_burst(noisy, 1)
            if rx_info is None or results[0].bits is None:
                return {"decoded": 0, "acq_miss": 1}
            return {"decoded": int(not np.any(results[0].bits != msg)), "acq_miss": 0}

        if arm == "passband":
            # THE DEPLOYABLE'S OWN PATH, called as the station calls it. `receive_burst`
            # never raises (its contract), so a miss arrives as `info is None` or a `None`
            # result slot; both are counted as an acquisition miss and nothing else is.
            results, rx_info = link.receive_burst(noisy, 1)
            if rx_info is None or results[0].bits is None:
                return {"decoded": 0, "acq_miss": 1}
            return {"decoded": int(not np.any(results[0].bits != msg)), "acq_miss": 0}

        if arm == "passband_mirror":
            # Selftest only: the reconstruction with NOTHING changed. If this disagrees
            # with `passband`, arms 2-4 are measuring the mirror's defects.
            return _mirror(None, track=True)

        if arm == "noise_var":
            return _mirror(noise_var_true, track=True)

        if arm == "no_tracker":
            return _mirror(noise_var_true, track=False)

        if arm == "genie_timing":
            # Genie start, shipped CFO. Re-filtered full length at the CFO the receiver
            # estimated, because the shipped `mf_s` is windowed around the acquired start
            # and the true start can fall outside that window when acquisition is wrong.
            if acq_failed:
                raise AcquisitionMiss("acquisition gated or failed")
            mf = matched_filter_at_cfo(ota, bb_noisy, float(info.cfo_hz))
            res = turbo.demodulate(ota._interp(mf, pos_true), meta,
                                   noise_var=noise_var_true)
            return {"decoded": int(not np.any(res.message_bits != msg)), "acq_miss": 0}

        if arm == "genie_cfo":
            res = turbo.demodulate(y_g, meta, noise_var=noise_var_true)
            return {"decoded": int(not np.any(res.message_bits != msg)), "acq_miss": 0}

        if arm == "genie_channel":
            # `genie_hser` is a SHIPPED argument of QAMTurboLink.demodulate (its
            # data-aided/perfect-CSI diagnostic bound), so this family needs no subclass:
            # the arm differs from its neighbour in the channel estimate and nothing else.
            stream, _ = turbo.modulate(msg)
            x_full = np.concatenate([ota._preamble, np.asarray(stream, dtype=complex)])
            hser, resid = genie_taps(y_clean, x_full, ota.preamble_symbols, n, cfg.n_taps)
            res = turbo.demodulate(y_g, meta, noise_var=noise_var_true, genie_hser=hser)
            return {"decoded": int(not np.any(res.message_bits != msg)),
                    "acq_miss": 0, "genie_resid_db": resid}

        if arm == "symbol_rate":
            rng = np.random.default_rng(fade_seed ^ 0x5EED)
            stream, smeta = turbo.modulate(msg)
            x = np.asarray(stream, dtype=complex)
            px = tx_power(x)
            if profile is not None:
                x = WattersonChannel(profile, fs=SYMBOL_RATE, rng=rng).apply(x)
            y, nv = add_snr4k_noise(x, px, snr4k_db, SYMBOL_RATE, rng)
            res = turbo.demodulate(y, smeta, noise_var=nv)
            return {"decoded": int(not np.any(res.message_bits != msg)), "acq_miss": 0}

        raise ValueError(f"unknown arm {arm!r}")

    for arm in arms:
        try:
            out["arms"][arm] = _decode(arm)
        except AcquisitionMiss:
            # The ONE expected failure. Every other exception propagates.
            out["arms"][arm] = {"decoded": 0, "acq_miss": 1}
    return out


# --------------------------------------------------------------------------- #
# Sweep drivers
# --------------------------------------------------------------------------- #
def _point(task: tuple) -> dict:
    """One (rung, channel, SNR) point: ``n_frames`` frames through every arm."""
    rate_idx, chan_key, profile, snr, n_frames, base, arms = task
    rows = [run_frame(rate_idx, profile, snr,
                      msg_seed=base + 11 * i,
                      fade_seed=base + 101 * i + 7,
                      noise_seed=base + 211 * i + 13,
                      arms=arms)
            for i in range(n_frames)]
    agg = {"rate_idx": rate_idx, "channel": chan_key, "snr4k_db": snr, "n": n_frames,
           "arms": {}}
    for arm in arms:
        agg["arms"][arm] = {
            "decoded": sum(r["arms"][arm]["decoded"] for r in rows),
            "acq_miss": sum(r["arms"][arm]["acq_miss"] for r in rows),
            # Per-frame outcomes, kept because the arms are paired on the SAME received
            # audio: a difference of counts between two arms is a weak statement, while the
            # discordant pairs behind it support an exact test (:func:`mcnemar_p`).
            "outcomes": [r["arms"][arm]["decoded"] for r in rows],
        }
    resid = [r["arms"][a]["genie_resid_db"] for r in rows for a in arms
             if "genie_resid_db" in r["arms"][a]]
    if resid:
        agg["genie_resid_db"] = float(np.median(resid))
    terr = [r["timing_err_symbols"] for r in rows if "timing_err_symbols" in r]
    if terr:
        t = np.asarray(terr, dtype=float)
        agg["timing_err_symbols_absmax"] = float(np.max(np.abs(t)))
        agg["timing_err_nonzero_frac"] = float(np.mean(np.abs(t) > 0.5))
        # SIGNED, because the sign is the mechanism and ``|err|`` hides it: the equalizer's
        # channel model is causal, so an EARLY start is absorbed as a tap delay and a LATE
        # start asks it for a negative delay it cannot represent (leg OFFSET tests exactly
        # this). An error distribution that is one-sided late is a different defect from one
        # that is symmetric noise, and they want different fixes.
        agg["timing_err_symbols_median"] = float(np.median(t))
        agg["timing_err_late_frac"] = float(np.mean(t > 0.5))
        agg["timing_err_early_frac"] = float(np.mean(t < -0.5))
        late = t[t > 0.5]
        agg["timing_err_late_median"] = float(np.median(late)) if late.size else float("nan")
    cfo = np.abs([r["cfo_hz"] for r in rows if "cfo_hz" in r])
    if cfo.size:
        agg["cfo_abs_median_hz"] = float(np.median(cfo))
        agg["cfo_abs_p90_hz"] = float(np.percentile(cfo, 90))
        agg["cfo_abs_max_hz"] = float(np.max(cfo))
        # A wrap is a whole alias step of fs/(ls*sps) = 2000/16 = 125 Hz, not a big
        # residual: it has to be counted apart from ordinary estimator error or the two
        # average into a meaningless number.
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


def run_offset_frame(rate_idx: int, profile: ChannelProfile | None, snr4k_db: float,
                     d_symbols: int, msg_seed: int, fade_seed: int,
                     noise_seed: int) -> int:
    """Decode one frame with everything genie EXCEPT a deliberate frame-start displacement.

    Genie CFO (0.0 Hz), exact noise variance, true frame start **plus ``d_symbols``**, and
    nothing else wrong. A negative ``d`` starts early; a positive ``d`` starts late. See
    :data:`OFFSET_SYMBOLS` for what the asymmetry between the two signs would mean.
    """
    link = rung_link(rate_idx)
    ota, meta = link.ota, link._meta
    n, sps = int(meta["n"]), int(ota.pm.sps)
    msg, lead_n, clean, noisy = make_frame(link, profile, snr4k_db, msg_seed, fade_seed,
                                           noise_seed)
    start = true_frame_start(ota, lead_n)
    pos_true = start + sps * np.arange(n)
    mf = matched_filter_at_cfo(ota, downconvert(ota, noisy), 0.0)
    mf_c = matched_filter_at_cfo(ota, downconvert(ota, clean), 0.0)
    nv = float(np.mean(np.abs(ota._interp(mf, pos_true) - ota._interp(mf_c, pos_true)) ** 2))
    pos = pos_true + d_symbols * sps
    if pos[-1] >= mf.size - 1 or pos[0] < 0:
        raise AcquisitionMiss("displaced frame runs past the end of the audio")
    res = link.ota.turbo.demodulate(ota._interp(mf, pos), meta, noise_var=nv)
    return int(not np.any(res.message_bits != msg))


def _offset_point(task: tuple) -> dict:
    """One (channel, displacement) offset point."""
    rate_idx, chan_key, profile, snr, d, n_frames, base = task
    ok = 0
    for i in range(n_frames):
        try:
            ok += run_offset_frame(rate_idx, profile, snr, d,
                                   msg_seed=base + 11 * i,
                                   fade_seed=base + 101 * i + 7,
                                   noise_seed=base + 211 * i + 13)
        except AcquisitionMiss:
            pass        # the one expected failure; everything else propagates
    return {"rate_idx": rate_idx, "channel": chan_key, "snr4k_db": snr,
            "offset_symbols": d, "decoded": ok, "n": n_frames}


def leg_offset(rate_idx: int, n_frames: int, jobs: int) -> list[dict]:
    """How a fully-genie receiver tolerates a frame start displaced either way, on AWGN."""
    snr = OFFSET_SNR_DB[rate_idx]
    tasks = [(rate_idx, "awgn", None, snr, int(d), n_frames, 80000 + 1000 * i)
             for i, d in enumerate(OFFSET_SYMBOLS)]
    t0 = time.time()
    if jobs > 1:
        with Pool(jobs, maxtasksperchild=4) as pool:
            rows = pool.map(_offset_point, tasks, chunksize=1)
    else:
        rows = [_offset_point(t) for t in tasks]
    print(f"    ({time.time() - t0:.0f} s wall on {jobs} workers)")
    return rows


def leg_delay(rate_idx: int, n_frames: int, jobs: int) -> list[dict]:
    """Delay spread at fixed Doppler, shipped arm against genie timing. See :data:`DELAY_MS`."""
    snr = OFFSET_SNR_DB[rate_idx]
    tasks = [(rate_idx, f"{d:g}ms", channel_profile(d, DELAY_DOPPLER_HZ), snr, n_frames,
              90000 + 1000 * i, DELAY_ARMS)
             for i, d in enumerate(DELAY_MS)]
    rows = _run(tasks, jobs)
    for r, d in zip(rows, DELAY_MS):
        r["delay_ms"] = float(d)
    return rows


def print_delay(rows: list[dict], n_frames: int, rate_idx: int) -> None:
    """Does the shipped receiver's late anchor arrive with the second path?"""
    snr = rows[0]["snr4k_db"] if rows else float("nan")
    print(f"\n  leg DELAY — delay spread at {DELAY_DOPPLER_HZ} Hz Doppler, "
          f"{snr:+.0f} dB@4k (1 symbol = 0.50 ms at {SYMBOL_RATE:.0f} Bd)")
    print("    delay (ms)      " + " ".join(f"{r['delay_ms']:6.2f}" for r in rows))
    print("    (symbols)       " + " ".join(
        f"{r['delay_ms'] * SYMBOL_RATE / 1000.0:6.2f}" for r in rows))
    for arm in DELAY_ARMS:
        print(f"    {arm:15s} " + " ".join(
            f"{r['arms'][arm]['decoded']:3d}/{n_frames:<2d}" for r in rows))
    print("    late frac       " + " ".join(
        f"{r.get('timing_err_late_frac', float('nan')):6.2f}" for r in rows))
    print("    late med (sym)  " + " ".join(
        f"{r.get('timing_err_late_median', float('nan')):6.2f}" for r in rows))


def leg_sanity(rate_idx: int, n_frames: int, jobs: int, arms: tuple[str, ...]) -> dict:
    """+24 dB@4k on AWGN, every arm. Read this before anything else in the file."""
    rows = _run([(rate_idx, "awgn", None, SANITY_SNR_DB, n_frames, 40000, arms)], jobs)
    row = rows[0]
    row["sanity_ok"] = all(row["arms"][a]["decoded"] == n_frames for a in arms)
    return row


def leg_ladder(rate_idx: int, n_frames: int, jobs: int, arms: tuple[str, ...],
               snrs: tuple[float, ...]) -> list[dict]:
    """The paired arm ladder on AWGN and ccir_moderate across ``snrs``."""
    tasks = []
    for chan_key, profile in CHANNELS.items():
        for i, snr in enumerate(snrs):
            tasks.append((rate_idx, chan_key, profile, float(snr), n_frames,
                          50000 + 1000 * i, arms))
    return _run(tasks, jobs)


# --------------------------------------------------------------------------- #
# Reading the result: where the dB went
# --------------------------------------------------------------------------- #
def arm_floor_db(rows: list[dict], chan: str, arm: str,
                 frac: float = DELIVERY_FRACTION) -> float | None:
    """Lowest SNR@4k whose delivery — and every point above it — is at least ``frac``.

    Requiring every higher point too is what stops one lucky sample declaring a floor below
    the waterfall; the same rule ``run_midladder_rungs.passband_floor_db`` applies.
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

    A grid-valued floor moves only in whole grid steps, so a real 1 dB difference between
    two arms reads as 0 or 2 dB and one frame's luck flips which. This finds the same
    crossing then interpolates it between that point and the one below. **It is still an
    n-frame estimate** (binomial sd ≈ 0.09 at ``frac`` = 0.55, n = 32), so read a stage
    boundary alongside the paired test, never alone.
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

    The arms decode the *same* received audio, so the frames are matched pairs and the only
    information about a difference is in the discordant ones: ``n01`` frames where only
    ``b`` succeeded against ``n10`` where only ``a`` did, tested against
    Binomial(n01+n10, 1/2). Two independent binomial proportions would be the wrong test and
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
    """The paired test behind each stage boundary, at the SNRs where it bites."""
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
    """The paired table, then the per-stage dB, then the numbers that decide."""
    snrs = sorted({r["snr4k_db"] for r in rows})
    summary: dict = {"floors": {}, "stage_db": {}}
    for chan in CHANNELS:
        print(f"\n  ccir_{chan}" if chan != "awgn" else "\n  awgn")
        print("    arm             " + " ".join(f"{s:+6.0f}" for s in snrs)
              + "   floor    best")
        for arm in arms:
            cells, rates = [], []
            for s in snrs:
                hit = [r for r in rows if r["channel"] == chan and r["snr4k_db"] == s]
                cells.append(f"{hit[0]['arms'][arm]['decoded']:3d}/{n_frames:<2d}"
                             if hit else "   -  ")
                if hit:
                    rates.append(hit[0]["arms"][arm]["decoded"] / hit[0]["n"])
            f = arm_floor_db(rows, chan, arm)
            best = max(rates) if rates else float("nan")
            summary["floors"].setdefault(chan, {})[arm] = f
            summary.setdefault("best_delivery", {}).setdefault(chan, {})[arm] = best
            # `best` is the guard against reading a plateau as a waterfall. An arm whose
            # delivery never gets near 1.0 anywhere on the grid has no floor in the sense
            # the word is used here, however the interpolation rounds: it has a residual
            # error rate the grid does not clear, and the "floor" it reports is only the
            # last grid point that happened to sit above the criterion.
            print(f"    {arm:15s} " + " ".join(f"{c:>6s}" for c in cells)
                  + f"   {'none' if f is None else f'{f:+.0f} dB':>6s}   {best:5.2f}")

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
    top = arms[0]
    bottom = "genie_channel" if "genie_channel" in arms else arms[-1]
    if all(fa.get(x) is not None and fm.get(x) is not None for x in (top, bottom)):
        # Sign convention, stated once: every number below is **dB of loss**, so bigger is
        # worse and a recovered dB is positive. (The spread ladder printed two of these
        # negated, which reads as a gain where it is a cost.)
        recoverable = fm[top] - fm[bottom]
        irreducible = fm[bottom] - fa[bottom]
        headline = fm[top] - fa[top]
        summary["decomposition_db"] = {
            "moderate_minus_awgn_as_shipped": headline,
            "recoverable_receiver_work_on_moderate": recoverable,
            "recoverable_receiver_work_on_awgn": fa[top] - fa[bottom],
            "irreducible_with_every_genie": irreducible,
            "extra_receiver_loss_caused_by_fading": recoverable - (fa[top] - fa[bottom]),
        }
        print("\n    the headline gap, decomposed (0.55 delivery; every row is dB of LOSS)")
        print(f"      moderate − AWGN as shipped                  {headline:+5.1f} dB")
        print(f"      recoverable receiver work on moderate       {recoverable:+5.1f} dB")
        print(f"      recoverable receiver work on AWGN           "
              f"{fa[top] - fa[bottom]:+5.1f} dB")
        print(f"      extra receiver loss caused by fading        "
              f"{recoverable - (fa[top] - fa[bottom]):+5.1f} dB")
        print(f"      irreducible with every genie                {irreducible:+5.1f} dB")
        bd = summary.get("best_delivery", {})
        if bd.get("moderate", {}).get(top, 1.0) < 0.9:
            print(f"      *** the shipped arm never exceeds "
                  f"{bd['moderate'][top]:.2f} delivery anywhere on this grid, so its "
                  f"'floor' is a plateau and the recoverable dB above is a LOWER bound ***")
    return summary


def print_sync_diagnostics(rows: list[dict]) -> None:
    """What the shipped synchroniser actually reported, per point.

    The arm table says *that* a stage costs dB; this says *what the stage got wrong*.
    ``|cfo|`` is error, not offset: the true carrier offset is 0.0 Hz by construction (no
    dial offset applied, ``doppler_shift_hz = 0`` in the CCIR profiles). ``wrap`` is the
    fraction of frames whose estimate landed a whole ``fs/(ls·sps)`` = 125 Hz alias step
    away, which is a different failure from a large residual and is counted apart.
    """
    snrs = sorted({r["snr4k_db"] for r in rows})
    print("\n  what the shipped synchroniser reported (true CFO is 0.0 Hz)")
    print("    channel   SNR@4k   |cfo| med   |cfo| p90   wrap    early   late   "
          "late med (sym)   |t err| max")
    for chan in CHANNELS:
        for s in snrs:
            hit = [r for r in rows if r["channel"] == chan and r["snr4k_db"] == s]
            if not hit or "cfo_abs_median_hz" not in hit[0]:
                continue
            r = hit[0]
            nan = float("nan")
            print(f"    {chan:8s} {s:+6.0f}   {r['cfo_abs_median_hz']:9.3f}   "
                  f"{r['cfo_abs_p90_hz']:9.3f}   {r['cfo_wrap_frac']:4.2f}   "
                  f"{r.get('timing_err_early_frac', nan):6.2f}  "
                  f"{r.get('timing_err_late_frac', nan):5.2f}   "
                  f"{r.get('timing_err_late_median', nan):13.2f}   "
                  f"{r.get('timing_err_symbols_absmax', nan):11.2f}")


def print_offset(rows: list[dict], n_frames: int) -> None:
    """The offset leg: is the timing loss a SIGNED one the causal channel model explains?

    A start that is early by ``d`` symbols reads ``x[k−d]``, which the equalizer's causal
    tap model absorbs; one that is late by ``d`` reads ``x[k+d]``, which it cannot
    represent at any tap count. If early is free and late is fatal, the timing stage's dB
    are not "timing jitter" — they are the receiver anchoring past the first arrival, and
    the fix is a first-arrival anchor (or anticausal taps), not a better peak search.
    """
    ds = sorted({r["offset_symbols"] for r in rows})
    snr = rows[0]["snr4k_db"] if rows else float("nan")
    print(f"\n  leg OFFSET — deliberate frame-start displacement, everything else genie, "
          f"AWGN at {snr:+.0f} dB@4k")
    print("    displacement (symbols)  " + " ".join(f"{d:+6d}" for d in ds))
    cells = []
    for d in ds:
        hit = [r for r in rows if r["offset_symbols"] == d]
        cells.append(f"{hit[0]['decoded']:3d}/{n_frames:<2d}" if hit else "   -  ")
    print("    decoded                 " + " ".join(f"{c:>6s}" for c in cells))
    print("    (negative = started EARLY, absorbed as a tap delay;  positive = started "
          "LATE, a negative delay the causal channel model cannot represent)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rungs", default=",".join(str(r) for r in DEFAULT_RUNGS),
                    help="comma-separated ladder indices (coherent rungs only)")
    ap.add_argument("--frames", type=int, default=32,
                    help="frames per point; >=32, paired across arms on identical seeds")
    ap.add_argument("--jobs", type=int, default=4,
                    help="worker processes (4 max on the shared dev box)")
    ap.add_argument("--leg", default="ladder,offset,delay",
                    help="comma-separated: ladder, offset, delay")
    ap.add_argument("--snrs", default=None,
                    help="override the per-rung SNR@4k grid, comma-separated dB")
    ap.add_argument("--selftest", action="store_true",
                    help="verify the genies against the shipped receiver and exit")
    ap.add_argument("--out", default="results/shipped_genie_ladder.json")
    ap.add_argument("--channels", default=",".join(CHANNELS),
                    help=f"comma-separated ladder-leg channels from {sorted(AVAILABLE_CHANNELS)}")
    ap.add_argument("--arms", default=",".join(RUN_ARMS),
                    help="comma-separated subset of the arms; each decodes independently")
    args = ap.parse_args(argv)
    chans = [c.strip() for c in args.channels.split(",") if c.strip()]
    CHANNELS.clear()
    CHANNELS.update({c: AVAILABLE_CHANNELS[c] for c in chans})
    run_arms = tuple(a.strip() for a in args.arms.split(",") if a.strip())
    unknown = set(run_arms) - set(RUN_ARMS)
    if unknown:
        ap.error(f"unknown arms {sorted(unknown)}")

    rungs = [int(t) for t in args.rungs.split(",") if t.strip()]
    if args.selftest:
        return selftest(rungs)

    result: dict = {"symbol_rate": SYMBOL_RATE, "frames_per_point": args.frames,
                    "arms": list(run_arms), "delivery_fraction": DELIVERY_FRACTION,
                    "sanity_snr_db": SANITY_SNR_DB, "legs": {}}

    for rate_idx in rungs:
        link = rung_link(rate_idx)
        tag = f"rung{rate_idx}"
        snrs = (tuple(float(t) for t in args.snrs.split(",")) if args.snrs
                else LADDER_SNRS[rate_idx])
        print(f"\n=== rung {rate_idx}  {link.name}  (k={link.k}, "
              f"{link.burst_frame_period_s:.3f} s of stream, declared "
              f"snr_floor_db {DEFAULT_LADDER[rate_idx].snr_floor_db:+.1f} — a goodput "
              f"crossover, NOT an error-free floor) ===")

        print(f"  sanity: +{SANITY_SNR_DB:.0f} dB@4k on AWGN, every arm")
        sanity = leg_sanity(rate_idx, args.frames, args.jobs, run_arms)
        result["legs"].setdefault("sanity", {})[tag] = sanity
        print("    " + " ".join(f"{a}={sanity['arms'][a]['decoded']}/{sanity['n']}"
                                for a in run_arms))
        if not sanity["sanity_ok"]:
            print("    *** SANITY FAILED — the harness is broken; nothing below means "
                  "anything ***")
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(result, indent=2, default=float))
            return 1
        print("    PASS")

        legs = {t.strip() for t in args.leg.split(",") if t.strip()}
        if "ladder" in legs:
            print("\n  leg LADDER — the paired genie ladder")
            rows = leg_ladder(rate_idx, args.frames, args.jobs, run_arms, snrs)
            summary = print_ladder(rows, run_arms, args.frames)
            summary["paired"] = print_paired_stages(rows, run_arms)
            result["legs"].setdefault("ladder", {})[tag] = {
                "rows": rows, "summary": summary, "snrs": list(snrs)}
            print_sync_diagnostics(rows)

        if "offset" in legs:
            rows = leg_offset(rate_idx, args.frames, args.jobs)
            print_offset(rows, args.frames)
            result["legs"].setdefault("offset", {})[tag] = rows

        if "delay" in legs:
            rows = leg_delay(rate_idx, args.frames, args.jobs)
            print_delay(rows, args.frames, rate_idx)
            result["legs"].setdefault("delay", {})[tag] = rows

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, indent=2, default=float))
    print(f"\nwrote {args.out}")
    return 0


# --------------------------------------------------------------------------- #
def selftest(rungs: list[int] | None = None) -> int:
    """Check every genie against the receiver it is meant to be a genie for.

    Five claims, each of which would silently poison the sweep if it were wrong:

    1. the predicted true frame start equals what the shipped acquisition recovers on AWGN
       at +24 dB@4k (the only regime where acquisition is unambiguous);
    2. the fade is deterministic in its seed, which is what makes a noiseless twin of a
       noisy frame possible at all;
    3. :func:`matched_filter_at_cfo` reproduces the shipped matched filter over the symbols
       the decoder consumes, when handed the CFO the receiver estimated;
    4. the ``passband_mirror`` arm — the reconstruction with nothing changed — agrees with
       :meth:`arq.phy.RungLink.receive_burst`, so arms 2-4 differ from the deployable in the
       one thing each removes and in nothing else;
    5. the genie channel's LS residual is far below the SNRs the ladder operates at.
    """
    rungs = rungs or list(DEFAULT_RUNGS)
    ok = True
    for rate_idx in rungs:
        link = rung_link(rate_idx)
        ota, pm = link.ota, link.ota.pm
        meta, n = link._meta, int(link._meta["n"])
        lead_n = int(round(link.LEAD_SILENCE_S * link.fs))
        start_true = true_frame_start(ota, lead_n)
        print(f"\n  rung {rate_idx} ({link.name})")

        for s in range(3):
            msg, _lead, _clean, noisy = make_frame(link, None, SANITY_SNR_DB,
                                                   msg_seed=700 + s, fade_seed=1,
                                                   noise_seed=800 + s)
            bb = downconvert(ota, noisy)
            mf_s, info = ota._gate_and_acquire(noisy, meta, n, None, n)
            d = int(info.frame_start - start_true)
            print(f"    [1] seed {s}: shipped frame_start {info.frame_start}, predicted "
                  f"{start_true}, delta {d:+d} samples")
            ok &= (d == 0)

            # `_gate_and_acquire` filters only the span it was told would be consumed and
            # zero-pads the rest, so the two agree on the consumed samples and nowhere
            # else. Compare where the decoder actually reads.
            mine = matched_filter_at_cfo(ota, bb, float(info.cfo_hz))
            pos = info.frame_start + pm.sps * np.arange(n)
            err = float(np.max(np.abs(ota._interp(mine, pos) - ota._interp(mf_s, pos))))
            print(f"    [3] seed {s}: matched filter reproduces the shipped front end to "
                  f"{err:.2e} over the {n} consumed symbols")
            ok &= (err < 1e-9)

        # [4] the mirror, on both channels and at a hard SNR where the two could diverge.
        prof = CHANNELS["moderate"]
        for chan_name, profile, snr in (("awgn", None, 0.0), ("moderate", prof, 6.0)):
            agree = 0
            for s in range(6):
                row = run_frame(rate_idx, profile, snr, msg_seed=900 + s,
                                fade_seed=910 + s, noise_seed=920 + s,
                                arms=("passband", "passband_mirror"))
                agree += int(row["arms"]["passband"]["decoded"]
                             == row["arms"]["passband_mirror"]["decoded"])
            print(f"    [4] {chan_name} {snr:+.0f} dB@4k: mirror agrees with "
                  f"RungLink.receive_burst on {agree}/6 frames")
            ok &= (agree == 6)

        row = run_frame(rate_idx, prof, 6.0, msg_seed=1, fade_seed=2, noise_seed=3,
                        arms=("genie_channel",))
        resid = row["arms"]["genie_channel"]["genie_resid_db"]
        print(f"    [5] genie channel residual on ccir_moderate: {resid:.1f} dB of the "
              f"received energy unexplained")
        ok &= bool(resid < -25.0)

    link = rung_link(rungs[0])
    prof = CHANNELS["moderate"]
    probe = np.random.default_rng(0).standard_normal(48000)
    a = _watterson_real(prof, probe, link.fs, 42)
    b = _watterson_real(prof, probe, link.fs, 42)
    c = _watterson_real(prof, probe, link.fs, 43)
    print(f"\n  [2] fade determinism: max|same seed| {np.max(np.abs(a - b)):.2e}, "
          f"max|different seed| {np.max(np.abs(a - c)):.3f}")
    ok &= bool(np.max(np.abs(a - b)) == 0.0 and np.max(np.abs(a - c)) > 0.0)

    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
