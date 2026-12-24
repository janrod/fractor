#!/usr/bin/env python3
"""What the mid-ladder family's timing error *is* — jitter, or something structured?

Why this exists
---------------
``docs/bench_results/sync_loss_under_fading_2026-09-22.md`` measured
``timing_err_nonzero_frac`` — the fraction of frames whose recovered start is not the
true one — at R=8 spread BPSK, 2000 chips/s, ``ota_m=64``, 32 frames/point:

    SNR@4k        +0    −2    −4    −6    −8   −10
    awgn        0.00  0.00  0.03  0.19  0.28  0.38
    ccir_mod    0.56  0.59  0.59  0.72  0.75  0.84

and drew the conclusion that timing is "a separate failure, endemic on a fading path at
every SNR", worth ~2 dB. The sibling CFO investigation
(``docs/bench_results/cfo_wrap_falsified_2026-09-22.md``) then put the residual on
``ccir_moderate`` at ~5.8 dB with CFO handled, *most of it timing*.

But a **fraction** is not a defect. ``timing_err_nonzero_frac`` counts any frame whose
start moved more than half a chip, and at +0 dB@4k on ``ccir_moderate`` delivery is
30/32 *while 56% of frames are counted wrong*. Either most of those errors are inside
what the receiver tolerates, or the two numbers cannot both be true. **An error rate is
only meaningful against a tolerance**, and the tolerance had never been measured. So
this is a characterisation first and a fix second, in that order, with no fix licensed
until the mechanism is located (the standing rule this workstream earned by losing two
rung families and two hypotheses to skipping it).

What is instrumented
--------------------
Three stages, separated, on the same audio:

* **coarse acquisition** — ``modem.acquisition.estimate_cfo_timing`` (Schmidl–Cox on
  the repeated preamble), recorded as ``acq.timing`` minus the emitter's own
  preamble-start index. Its known weakness is a **timing plateau**: the metric is flat
  over the repeated-preamble length, which is why a short control frame cannot resolve
  its own start (``prd_turn_protocol.md`` M3b).
* **fine timing** — ``OTALink._fine_timing``, a coherent correlation against the turbo
  stream's unique PN preamble, searched over ``[coarse − 4, coarse + preamble_symbols
  + 8]`` chips. It is scored twice: from the *shipped* coarse estimate, and from the
  *true* one, which attributes an error to whichever of the two stages produced it.
  The second call runs on a **full-length** matched filter, never the windowed one
  ``_complete_acquire`` builds, because that window is placed around the coarse
  estimate and is all zeros where a badly-wrong coarse sent it (a genie-coarse probe on
  the windowed array reports a spurious ``lo`` every time).
* **the decoder's tolerance** — genie timing displaced by a known offset, swept across
  the cliff, which is the only thing that says whether a 2-chip error is an error.

Plus, per frame, the **instantaneous channel state across the preamble**: the faded
noiseless envelope over the acquisition preamble relative to the frame's own mean, and
the same over the turbo PN preamble that fine timing correlates against. A deep fade
across the preamble is the obvious suspect for an acquisition miss and has not been
checked.

``info.frame_start`` does not depend on ``fine_cfo``
----------------------------------------------------
``_fine_timing`` runs inside ``_complete_acquire``, **before** ``_refine_cfo``, and the
residual-CFO stage explicitly preserves ``info.frame_start``. So the timing
distributions here are the same ones the published table measured at
``fine_cfo=False``, and the seeds below are ``run_sync_loss_ladder``'s own
(``50000 + 1000·i`` over ``LADDER_SNRS``) so the ``dist`` leg **reproduces that table
row for row**. The decode arms run at ``fine_cfo=True``, the deployed default and the
CFO investigation's recommendation, so the timing term is read on top of the CFO fix
rather than underneath it.

The legs
--------
``selftest``  Seconds, no sweep. (a) the sanity row — 32/32 at +20 dB@4k on AWGN with
              zero timing error; (b) the hand-built shipped arm reproduces the literal
              ``OTALink.receive`` decision on every frame it is checked against, which
              is what licenses reading these arms as the receiver; (c) the emitter's
              ``true_frame_start`` is the one the shipped receiver finds on a clean
              channel; (d) the genie-coarse probe is computed on a full-length filter.
``dist``      The headline. Timing-error **distributions** (not fractions) on ``awgn``
              and ``ccir_moderate`` across 0…−10 dB@4k, split by stage, with the
              per-frame preamble channel state and five paired decode arms.
``tol``       The cliff. Genie timing displaced by −6…+6 chips, decoded, on both
              channels at two SNRs. Both signs, because the channel estimate is
              **causal** (taps 0…n_taps−1), so a late anchor pushes the first path to a
              negative delay it cannot represent while an early one has room.
``mech``      Which channel property produces which mode. ``ccir_moderate`` is two
              equal-power taps 1 ms apart, and 1 ms at 2000 chips/s is **exactly two
              chips** — so a flat channel (moving, not selective) and a static two-tap
              channel (selective, not moving) separate "the receiver anchored on the
              other tap" from "the receiver lost the preamble".
``lead``      Price the candidate fix through the SHIPPED acquisition rather than a
              genie one: a fixed 1–3 chip anchor lead, and a first-arrival rule taking
              the earliest correlation within alpha of the peak
              (:func:`first_arrival`; alpha = 1.0 returns ``_fine_timing``'s own index,
              asserted in ``selftest``).
``rung``      The no-regression evidence, and the leg that decides it. Rungs 0, v4-4 and 3
              through :class:`arq.phy.RungLink`, ``awgn`` and ``ccir_moderate``, dial 0
              and +37 Hz, each rung's declared floor +4/0/−2 dB. The lead is applied by
              wrapping the instance's ``_fine_timing`` — the one line the fix would
              change — so the arms differ in the anchor and nothing else.

Everything is paired on identical ``(message, fade, noise)`` seeds across arms and
channels, so an arm-to-arm difference is the thing changed and not a draw.

Nothing here ships
------------------
A diagnostic. No rung, no ladder edit, no waveform: ``arq/rate_control.py``,
``arq/phy.py``, ``arq/link.py`` and ``modem/`` are untouched. The geometry is
``run_midladder_rungs``'s, imported rather than restated.

Evidence class: ``passband-sim``. Nothing here has been on the air.

Usage
-----
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        python scripts/run_timing_under_fading.py --selftest
    python scripts/run_timing_under_fading.py --leg dist --frames 32 --jobs 4
    python scripts/run_timing_under_fading.py --leg tol  --frames 32 --jobs 4
    python scripts/run_timing_under_fading.py --leg mech --frames 32 --jobs 4
    python scripts/run_timing_under_fading.py --leg lead --frames 32 --jobs 4
    python scripts/run_timing_under_fading.py --leg rung --frames 32 --jobs 4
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

from channel_sim.awgn import snr4k_noise_var, tx_power
from channel_sim.profiles import _watterson_real, two_path_profile
from channel_sim.watterson import ChannelProfile, WattersonTap
from modem.passband import SHIPPED_SYMBOL_RATE

import scripts.run_midladder_rungs as MID
from scripts.run_midladder_rungs import AUDIO_FS, LEAD_SILENCE_S, TAIL_SILENCE_S

#: The chip rate this diagnostic runs at — imported, not restated, because it sets the
#: Es/N0 → SNR@4k conversion (``scripts/tests/test_shipped_symbol_rate.py``).
CHIP_RATE = SHIPPED_SYMBOL_RATE

#: The mid-ladder family's operating point, verbatim from ``run_sync_loss_ladder``:
#: R=8 (frame T = 8.06 s), ``m=64`` (the 0.512 s preamble that removed acquisition as
#: the binding term).
PRIMARY_SPREAD = 8
OTA_M = 64

#: The decode arms run with the residual-CFO stage ON — ``OTALinkConfig``'s own default,
#: and ``cfo_wrap_falsified_2026-09-22.md``'s recommendation (+4.1 dB AWGN / +1.1 dB
#: moderate over the family's stale ``FINE_CFO = False``). The *timing* numbers are
#: unaffected either way: ``_fine_timing`` runs before ``_refine_cfo``.
FINE_CFO = True

#: The sanity point. A harness that has not decoded a known-good input cannot be trusted
#: with anything else (CLAUDE.md; this repo has printed FER 1.000 across a whole sweep
#: twice for want of exactly this row).
SANITY_SNR_DB = 20.0

#: ``run_sync_loss_ladder.LADDER_SNRS`` — reproduced so the seed bases below match that
#: harness's, which makes the ``dist`` leg a reproduction of its published table and not
#: merely a re-measurement of it.
LADDER_SNRS: tuple[float, ...] = tuple(float(s) for s in range(-16, 1))

#: The SNRs the published ``timing_err_nonzero_frac`` row was printed at.
DIST_SNRS: tuple[float, ...] = (0.0, -2.0, -4.0, -6.0, -8.0, -10.0)

#: Imposed timing offsets for the tolerance leg, in CHIPS relative to the emitter's own
#: frame start. Both signs: the pilot-LS channel estimate spans taps 0…``n_taps``−1 and
#: is causal, so an anchor placed LATE pushes the first path to a negative delay the
#: estimate cannot represent, while an early anchor merely wastes taps. ±2 chips is
#: ``ccir_moderate``'s own second tap (1 ms at 2000 chips/s).
TOL_OFFSETS_CHIPS: tuple[float, ...] = (
    -6.0, -4.0, -3.0, -2.0, -1.5, -1.0, -0.5, -0.25, 0.0,
    0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0,
)

#: Two SNRs for the tolerance leg: one where the genie arm is essentially clean, so a
#: failure is the imposed offset and nothing else, and one on the waterfall where the
#: margin is gone and a tolerated-but-not-free offset shows up.
TOL_SNRS: tuple[float, ...] = (0.0, -6.0)

#: The mechanism leg's SNR. Well above the family's floor so a failure is structural.
MECH_SNRS: tuple[float, ...] = (0.0, -4.0)

#: The candidate anchors the ``lead`` leg prices. ``lead0`` is the shipped receiver;
#: ``leadN`` pulls the anchor N chips early unconditionally; ``fa_<alpha>`` resolves the
#: earliest arrival within ``alpha`` of the correlation peak (:func:`first_arrival`).
LEAD_ARMS: tuple[str, ...] = ("lead0", "lead1", "lead2", "lead3",
                              "fa_0.5", "fa_0.7", "fa_0.85")

RESULTS = Path(__file__).resolve().parent.parent / "results"


# --------------------------------------------------------------------------- #
# Channels. One tap = flat (time-varying, not selective); zero Doppler = static
# (selective, not moving). Together they say which property makes which mode.
# --------------------------------------------------------------------------- #
def flat_profile(doppler_hz: float) -> ChannelProfile:
    """A single Rayleigh tap at zero delay — flat fading, no delay spread.

    ``WattersonChannel(normalize_power=True)`` keeps the average power, so this is a
    pure time-varying complex gain: it moves the channel without giving the PN
    correlation a second peak to choose between.
    """
    return ChannelProfile(
        name=f"flat_{doppler_hz:g}hz",
        taps=(WattersonTap(delay_s=0.0, gain_db=0.0, doppler_spread_hz=doppler_hz),),
        description="single Rayleigh tap: time-varying, frequency-flat",
    )


def static_sel_profile(delay_ms: float) -> ChannelProfile:
    """Two equal-power taps with **zero** Doppler — frequency-selective, not moving.

    ``channel_sim.watterson`` returns a static complex gain per tap at
    ``doppler_spread_hz == 0``, so the channel is one fixed two-ray transfer function
    for the whole frame.
    """
    return two_path_profile(f"static_{delay_ms:g}ms", delay_ms, 0.0,
                            "two equal-power taps, static: selective, not moving")


CHANNELS: dict[str, ChannelProfile | None] = {
    "awgn": None,
    "moderate": two_path_profile("two_path_1ms_0.5hz", 1.0, 0.5),
}

MECH_CHANNELS: dict[str, ChannelProfile | None] = {
    "awgn": None,
    "flat_0.5hz": flat_profile(0.5),
    "flat_1.0hz": flat_profile(1.0),
    "static_1ms": static_sel_profile(1.0),
    "static_2ms": static_sel_profile(2.0),
    "moderate": CHANNELS["moderate"],
}


# --------------------------------------------------------------------------- #
# Geometry helpers — the emitter's own truth, not the receiver's opinion of it.
# --------------------------------------------------------------------------- #
def true_coarse_timing(ota, lead_samples: int) -> int:
    """Matched-filter index of the **acquisition preamble's** first sample.

    ``lead_samples`` of keying silence, then the TX RRC's ``span·sps`` group delay, then
    the RX matched filter's identical delay. This is what ``acq.timing`` is estimating.
    """
    pm = ota.pm
    return int(lead_samples + 2 * pm.span * pm.sps)


def true_frame_start(ota, lead_samples: int) -> int:
    """Matched-filter index of turbo-stream symbol 0 — ``run_sync_loss_ladder``'s own
    expression, one acquisition preamble past :func:`true_coarse_timing`."""
    return true_coarse_timing(ota, lead_samples) + ota.preamble_symbols * ota.pm.sps


def build_ota(spread: int = PRIMARY_SPREAD, m: int = OTA_M, fine: bool = FINE_CFO):
    """The family's own link, from ``run_midladder_rungs.build_ota``.

    Taken rather than re-specified so a drift in that family's geometry cannot silently
    produce a diagnostic measuring a different receiver (the consolidation rule).
    """
    return MID.build_ota(int(spread), bool(fine), int(m))


# --------------------------------------------------------------------------- #
# One frame.
# --------------------------------------------------------------------------- #
def make_frame(ota, profile: ChannelProfile | None, snr4k_db: float,
               msg_seed: int, fade_seed: int, noise_seed: int):
    """One transmitted frame, its faded noiseless twin, and the noisy version.

    Byte-for-byte ``run_sync_loss_ladder.make_frame``: the noise reference is taken on
    the KEYED samples **before** the fade (the R3 transmit-power convention every
    published FER curve in this repo uses), and the seed arguments are consumed in the
    same order, so identical seeds give identical audio in both harnesses.
    """
    msg = np.random.default_rng(msg_seed).integers(0, 2, MID.code().k)
    audio, meta = ota.transmit(msg)
    lead = np.zeros(int(LEAD_SILENCE_S * AUDIO_FS))
    tail = np.zeros(int(TAIL_SILENCE_S * AUDIO_FS))
    keyed = np.concatenate([lead, audio, tail])
    clean = (keyed if profile is None
             else _watterson_real(profile, keyed, AUDIO_FS, fade_seed))
    sigma2 = snr4k_noise_var(tx_power(keyed), snr4k_db, AUDIO_FS, band="real")
    noise = np.sqrt(sigma2) * np.random.default_rng(noise_seed).standard_normal(keyed.size)
    return msg, meta, int(meta["n"]), lead.size, audio.size, clean, clean + noise


def downconvert(ota, audio: np.ndarray) -> np.ndarray:
    """``OTALink._detect``'s first half: real passband → complex baseband."""
    pm = ota.pm
    x = np.asarray(audio, dtype=float)
    t = np.arange(x.size)
    return x * (2.0 * np.exp(-2j * np.pi * pm.carrier_hz * t / pm.audio_fs))


def matched_filter_at_cfo(ota, bb: np.ndarray, cfo_hz: float) -> np.ndarray:
    """De-rotate by ``cfo_hz`` and matched-filter — full length, never windowed.

    ``_complete_acquire`` windows the filter around the *coarse* estimate to save work.
    That is correct for the shipped receiver and wrong for a genie-coarse probe: where
    the coarse estimate is badly off, the window is placed around it and the array is
    exactly zero at the true frame start, so a probe scored on it reports the search
    window's lower bound every time rather than a timing error.
    """
    pm = ota.pm
    y = bb * np.exp(-1j * 2 * np.pi * cfo_hz * np.arange(bb.size) / pm.audio_fs)
    return np.convolve(y, pm.rrc)


def preamble_channel_state(clean: np.ndarray, ota, lead_n: int, audio_n: int) -> dict:
    """Instantaneous channel state across the two preambles, from the noiseless fade.

    The transmitted waveform is near-constant-envelope over windows this long, so the
    received *noiseless* power over a window divided by the frame's own mean is a direct
    read of |h|² there — no channel-tap extraction needed, and it is the quantity the
    suspect names ("a deep fade across the preamble").

    Returns, in dB relative to the frame's own mean keyed power:

    ``acq_gain_db``   over the ``ls·m``-chip acquisition preamble (Schmidl–Cox's input)
    ``pn_gain_db``    over the ``preamble_len``-chip turbo PN (fine timing's input)
    ``acq_swing_db``  max−min over eight equal sub-windows of the acquisition preamble:
                      how much the channel MOVED across it, which is what decorrelates
                      the repeated-preamble autocorrelation (a static filter cancels,
                      because the same filter applies to both halves of the lag).
    """
    pm = ota.pm
    sps = pm.sps
    lo = lead_n + pm.span * sps                     # TX group delay only: `clean` is pre-MF
    acq_hi = lo + ota.preamble_symbols * sps
    pn_hi = acq_hi + ota.turbo.cfg.preamble_len * sps
    keyed = clean[lead_n:min(clean.size, lead_n + int(audio_n))]
    ref = float(np.mean(keyed ** 2))
    if ref <= 0.0:
        return {"acq_gain_db": float("nan"), "pn_gain_db": float("nan"),
                "acq_swing_db": float("nan")}

    def _db(seg: np.ndarray) -> float:
        p = float(np.mean(seg ** 2))
        return 10.0 * np.log10(p / ref) if p > 0 else -99.0

    acq = clean[lo:acq_hi]
    sub = np.array_split(acq, 8)
    subs = [_db(s) for s in sub]
    return {"acq_gain_db": _db(acq),
            "pn_gain_db": _db(clean[acq_hi:pn_hi]),
            "acq_swing_db": float(max(subs) - min(subs))}


def _decode_at(ota, mf: np.ndarray, start: float, meta: dict, n: int,
               msg: np.ndarray, track: bool) -> int:
    """Decode from a given frame start — the shipped tail of :meth:`OTALink.receive`.

    ``track`` runs the pilot-aided drift tracker with its own self-validating gate, as
    the deployed receiver does; the genie arms keep it on so they differ from the
    shipped arm in the frame start alone.
    """
    sps = ota.pm.sps
    k = np.arange(n)
    pos = start + sps * k
    if track:
        a, b = ota._track_timing(mf, start, meta)
        pos_t = pos + (a + b * k)
        if ota._timing_score(mf, pos_t, meta) > ota._timing_score(mf, pos, meta):
            pos = pos_t
    if pos[-1] >= mf.size - 1 or pos[0] < 0:
        return 0
    res = ota.turbo.demodulate(ota._interp(mf, pos), meta, noise_var=None)
    return int(not np.any(res.message_bits != msg))


def run_frame(spread: int, m: int, profile: ChannelProfile | None, snr4k_db: float,
              msg_seed: int, fade_seed: int, noise_seed: int,
              decode: bool = True) -> dict:
    """Instrument one frame: both timing stages, the preamble channel state, five arms.

    The arms all consume the SAME ``noisy`` array, so a difference between two of them
    is the thing changed between them.

    ``shipped``    the deployed receiver's own CFO and timing
    ``gc``         fine timing re-run from the TRUE coarse estimate (shipped CFO)
    ``gt``         the emitter's frame start (shipped CFO)
    ``tc``         the true carrier offset, shipped timing
    ``gt_tc``      the emitter's frame start AND the true carrier offset — the ceiling

    Only :class:`ValueError` is caught, and only around the one call that legitimately
    raises it (``_complete_acquire``'s acquisition miss). An API error counted as a
    frame error has faked a whole sweep twice in this repo (CLAUDE.md).
    """
    ota = build_ota(spread, m)
    pm = ota.pm
    sps = pm.sps
    msg, meta, n, lead_n, audio_n, clean, noisy = make_frame(
        ota, profile, snr4k_db, msg_seed, fade_seed, noise_seed)
    coarse_true = true_coarse_timing(ota, lead_n)
    start_true = true_frame_start(ota, lead_n)

    out: dict = {"snr4k_db": float(snr4k_db), "spread": int(spread), "m": int(m)}
    out.update(preamble_channel_state(clean, ota, lead_n, audio_n))

    bb = downconvert(ota, noisy)
    acq = ota._detect_bb(bb)
    out["coarse_err_chips"] = (acq.timing - coarse_true) / sps
    out["cfar_ratio"] = float(acq.cfar_ratio)
    out["acq_cfo_hz"] = float(acq.cfo_hz)

    # The shipped receiver, through its own code path. `_complete_acquire` resolves the
    # CFO wrap, windows the matched filter and runs `_fine_timing`; `_refine_cfo` then
    # re-derotates at the residual it finds and re-filters. That pair IS
    # `OTALink.receive`'s head, and running BOTH is what makes the `shipped` arm the
    # deployed receiver — the residual-CFO stage is worth +4.1 dB on AWGN at this
    # geometry (`cfo_wrap_falsified_2026-09-22.md`), so an arm that skips it is a
    # different receiver wearing the name.
    cfo_coarse = float(acq.cfo_hz)      # pre-refinement: what fine timing actually saw
    try:
        mf_s, info = ota._complete_acquire(bb, acq, n)
        if info is not None:
            cfo_coarse = float(info.cfo_hz)     # wrap-resolved, still pre-refinement
            if ota.cfg.fine_cfo:
                mf_s, info.cfo_hz = ota._refine_cfo(noisy, mf_s, meta, info, n)
    except ValueError:              # the one expected failure: frame past end of audio
        mf_s, info = None, None
    if info is None:
        out["acq_miss"] = 1
        out["fine_err_chips"] = float("nan")
        out["rx_cfo_hz"] = float("nan")
    else:
        out["acq_miss"] = 0
        out["fine_err_chips"] = (info.frame_start - start_true) / sps
        out["rx_cfo_hz"] = float(info.cfo_hz)
    out["coarse_cfo_hz"] = cfo_coarse

    # Fine timing given a PERFECT coarse estimate, on a FULL-LENGTH filter at the CFO the
    # shipped fine-timing stage actually ran at — the wrap-resolved coarse estimate, NOT
    # the refined one: `_fine_timing` runs inside `_complete_acquire`, before
    # `_refine_cfo`, so refining first would measure a stage the receiver does not have.
    # The difference between this and `fine_err_chips` attributes the error to coarse
    # acquisition; what survives here is fine timing's own.
    mf_probe = matched_filter_at_cfo(ota, bb, cfo_coarse)
    fs_gc, _c = ota._fine_timing(mf_probe, coarse_true)
    out["fine_err_given_true_coarse_chips"] = (fs_gc - start_true) / sps

    # And with the true carrier offset as well (dial 0 Hz, so the truth is 0.0): a
    # timing error that disappears here was caused by the CFO estimate, not by timing.
    mf_full_t = matched_filter_at_cfo(ota, bb, 0.0)
    fs_tc, _c2 = ota._fine_timing(mf_full_t, coarse_true)
    out["fine_err_true_cfo_chips"] = (fs_tc - start_true) / sps

    # Is the true frame start even inside the window fine timing searches? `_fine_timing`
    # scans [coarse − 4·sps, coarse + (preamble_symbols + 8)·sps). Outside it, no fine
    # timing can recover: the miss is coarse acquisition's, full stop.
    lo_w = max(0, acq.timing - 4 * sps)
    hi_w = acq.timing + (ota.preamble_symbols + 8) * sps
    out["true_start_in_window"] = int(lo_w <= start_true < hi_w)

    if not decode:
        return out

    # The genie-timing arms run on a FULL-LENGTH filter at the receiver's own final CFO,
    # so they differ from `shipped` in the frame start and nothing else. `_refine_cfo`
    # builds its output by de-rotating the baseband at `cfo_hz + dcfo` and re-filtering,
    # which is exactly what `matched_filter_at_cfo` does — the only difference is the
    # window, and the genie arms need the parts of the recording the window omits.
    cfo_ref = cfo_coarse if info is None else float(info.cfo_hz)
    mf_full_s = matched_filter_at_cfo(ota, bb, cfo_ref)

    arms: dict[str, int] = {}
    arms["shipped"] = (0 if info is None else
                       _decode_at(ota, mf_s, info.frame_start, meta, n, msg, True))
    arms["gc"] = _decode_at(ota, mf_full_s, fs_gc, meta, n, msg, True)
    arms["gt"] = _decode_at(ota, mf_full_s, start_true, meta, n, msg, True)
    arms["tc"] = (0 if info is None else
                  _decode_at(ota, mf_full_t, info.frame_start, meta, n, msg, True))
    arms["gt_tc"] = _decode_at(ota, mf_full_t, start_true, meta, n, msg, True)
    out["arms"] = arms
    return out


def first_arrival(ota, mf: np.ndarray, coarse: int, alpha: float) -> int:
    """``_fine_timing``'s scan, resolved to the EARLIEST arrival instead of the peak.

    The fix this diagnostic proposes, in one line. ``OTALink._fine_timing`` takes the
    ``argmax`` of the PN correlation, and on a two-ray channel with equal average tap
    powers the argmax is the *later* ray in about half the frames (measured below). A
    late anchor is the one direction the turbo link's channel estimate cannot represent:
    ``TurboLink._dd_channel`` fits taps ``0…n_taps−1`` strictly causally
    (``A = stack([xbar[rows − l] for l in range(L)])``), so a path arriving *before* the
    anchor needs a negative lag and becomes interference, while a path arriving after it
    is just another tap.

    **Baseline copied:** anchoring a causal equalizer on the first significant path
    rather than the strongest is the settled answer in every RAKE/DFE receiver, and it is
    why MIL-STD-188-110 and STANAG receivers allocate pre-cursor span. **The improvement:
    the threshold is set from this repo's own measured tolerance plateau** (−3…+1 chips
    at ``n_taps=6``), and the lookback is bounded by ``n_taps−1`` because nothing earlier
    than that can be represented either.

    ``alpha = 1.0`` returns exactly ``_fine_timing``'s index — asserted in ``selftest``,
    which is what makes this a modification of the shipped scan rather than a rewrite.
    """
    pm, cfg = ota.pm, ota.turbo.cfg
    sps = pm.sps
    tpre = ota.turbo._pn(cfg.preamble_len, 0).astype(complex)
    centre = coarse + ota.preamble_symbols * sps
    lo = max(0, coarse - 4 * sps)
    hi = centre + 8 * sps
    stride = sps * np.arange(cfg.preamble_len)
    n_s = min(int(hi), int(mf.size) - int(stride[-1])) - int(lo)
    if n_s <= 0:
        return lo
    idx = (lo + np.arange(n_s))[:, None] + stride[None, :]
    c = np.abs(mf[idx] @ tpre.conj())
    k = int(np.argmax(c))
    if alpha >= 1.0:
        return lo + k
    # Only look back as far as the channel estimate could carry the skipped path.
    back = max(0, k - (ota.turbo.cfg.n_taps - 1) * sps)
    seg = c[back:k + 1]
    cand = np.nonzero(seg >= alpha * c[k])[0]
    return lo + back + int(cand[0])


def run_lead(spread: int, m: int, profile: ChannelProfile | None, snr4k_db: float,
             msg_seed: int, fade_seed: int, noise_seed: int) -> dict:
    """The shipped receiver, then the same receiver with the anchor pulled early.

    Every arm shares one acquisition, one CFO estimate and one matched filter, so the
    only thing that differs between them is where the frame is declared to start. The
    ``lead0`` arm IS ``run_frame``'s ``shipped``, which is asserted equal to the literal
    ``OTALink.receive`` in ``selftest``.
    """
    ota = build_ota(spread, m)
    sps = ota.pm.sps
    msg, meta, n, lead_n, _an, _clean, noisy = make_frame(
        ota, profile, snr4k_db, msg_seed, fade_seed, noise_seed)
    coarse_true = true_coarse_timing(ota, lead_n)
    start_true = true_frame_start(ota, lead_n)
    bb = downconvert(ota, noisy)
    acq = ota._detect_bb(bb)
    out: dict = {"snr4k_db": float(snr4k_db)}
    try:
        mf, info = ota._complete_acquire(bb, acq, n)
        cfo_coarse = float(info.cfo_hz)
        if ota.cfg.fine_cfo:
            mf, info.cfo_hz = ota._refine_cfo(noisy, mf, meta, info, n)
    except ValueError:
        for a in LEAD_ARMS:
            out[a] = 0
            out[f"err_{a}"] = float("nan")
        out["fine_err_chips"] = float("nan")
        return out
    out["fine_err_chips"] = (info.frame_start - start_true) / sps
    # The first-arrival anchor is resolved on the SAME filter the shipped scan used —
    # de-rotated at the pre-refinement CFO, because that is the stage `_fine_timing`
    # runs at. It is then decoded on the refined filter, like every other arm.
    mf_probe = matched_filter_at_cfo(ota, bb, cfo_coarse)
    for a in LEAD_ARMS:
        if a.startswith("lead"):
            start = info.frame_start - int(a[4:]) * sps
        else:                                   # first-arrival, alpha in the name
            start = first_arrival(ota, mf_probe, acq.timing, float(a.split("_")[1]))
        out[f"err_{a}"] = (start - start_true) / sps
        out[a] = _decode_at(ota, mf, start, meta, n, msg, True)
    return out


#: The shipped-ladder regression set. Rungs 0/v4-4/3 are the three the reachability and
#: no-regression checks in this repo use (a49e119's own set), each swept at its declared
#: floor and ±2 dB around it, on both channels and both dials.
REGRESSION_RUNGS: tuple[int, ...] = (0, 11, 3)
REGRESSION_DIALS_HZ: tuple[float, ...] = (0.0, 37.0)
REGRESSION_OFFSETS_DB: tuple[float, ...] = (4.0, 0.0, -2.0)


def run_rung_frame(rate_idx: int, profile: ChannelProfile | None, snr4k_db: float,
                   dial_hz: float, lead_chips: int,
                   msg_seed: int, fade_seed: int, noise_seed: int) -> int:
    """One shipped-ladder frame through :class:`arq.phy.RungLink`, anchor pulled early.

    ``lead_chips = 0`` is the deployed receiver, untouched. A non-zero lead is applied by
    wrapping the instance's ``_fine_timing`` — the single line the proposed fix changes —
    so the two arms differ in the anchor and in nothing else, on the same audio.
    """
    from arq.phy import RungLink
    from channel_sim.profiles import dial_offset_hz

    link = _rung_link(rate_idx)
    rng = np.random.default_rng(msg_seed)
    msg = rng.integers(0, 2, link.k).astype(int)
    audio = link.transmit_burst([msg])
    faded = (audio if profile is None
             else _watterson_real(profile, audio, link.fs, fade_seed))
    shifted = dial_offset_hz(lambda a: a, link.fs, offset_hz=float(dial_hz))(faded)
    sigma2 = snr4k_noise_var(tx_power(audio), snr4k_db, link.fs, band="real")
    noisy = shifted + np.sqrt(sigma2) * np.random.default_rng(noise_seed).standard_normal(
        audio.size)

    ota = link.ota
    base = ota._fine_timing
    if lead_chips:
        sps = ota.pm.sps

        def _led(mf, coarse, _b=base, _s=sps, _l=int(lead_chips)):
            s, c = _b(mf, coarse)
            return max(0, s - _l * _s), c
        ota._fine_timing = _led
    try:
        res, _info = link.receive_burst(noisy, 1)
    except ValueError:              # acquisition miss / frame past end of audio
        return 0
    finally:
        ota._fine_timing = base
    if not res or res[0].bits is None:
        return 0
    return int(len(res[0].bits) == len(msg) and not np.any(res[0].bits != msg))


_RUNG_LINKS: dict[int, object] = {}


def _rung_link(rate_idx: int):
    """One cached :class:`~arq.phy.RungLink` per rung per worker process."""
    from arq.phy import RungLink
    if rate_idx not in _RUNG_LINKS:
        _RUNG_LINKS[rate_idx] = RungLink(int(rate_idx))
    return _RUNG_LINKS[rate_idx]


def run_tolerance(spread: int, m: int, profile: ChannelProfile | None,
                  snr4k_db: float, offset_chips: float,
                  msg_seed: int, fade_seed: int, noise_seed: int) -> int:
    """Decode one frame from ``start_true + offset_chips``, everything else genie.

    The true carrier offset is used so the only thing wrong is the timing anchor. The
    grid is in chips because that is the unit the error distribution lands in, and
    ``ccir_moderate``'s second tap is exactly 2 of them.
    """
    ota = build_ota(spread, m)
    sps = ota.pm.sps
    msg, meta, n, lead_n, _an, _clean, noisy = make_frame(
        ota, profile, snr4k_db, msg_seed, fade_seed, noise_seed)
    mf = matched_filter_at_cfo(ota, downconvert(ota, noisy), 0.0)
    start = true_frame_start(ota, lead_n) + offset_chips * sps
    return _decode_at(ota, mf, start, meta, n, msg, True)


# --------------------------------------------------------------------------- #
# Aggregation
# --------------------------------------------------------------------------- #
def _quantiles(v: np.ndarray) -> dict:
    v = v[np.isfinite(v)]
    if v.size == 0:
        return {}
    a = np.abs(v)
    return {
        "median": float(np.median(v)),
        "abs_median": float(np.median(a)),
        "abs_p90": float(np.percentile(a, 90)),
        "abs_max": float(np.max(a)),
        "nonzero_frac": float(np.mean(a > 0.5)),
        "within_half_chip": float(np.mean(a <= 0.5)),
        "within_3_chips": float(np.mean(a <= 3.0)),
        "beyond_8_chips": float(np.mean(a > 8.0)),
    }


def _histogram(v: np.ndarray) -> dict:
    """Counts in the bins the mechanism is expected to live in.

    ``near`` (|e| ≤ 0.5 chip) is the true start; ``tap`` (0.5 < |e| ≤ 3) is the width a
    two-tap channel can legitimately move the correlation peak by; ``far`` is everything
    else, which no channel geometry at this delay spread explains.
    """
    v = v[np.isfinite(v)]
    a = np.abs(v)
    return {"n": int(v.size),
            "near": int(np.count_nonzero(a <= 0.5)),
            "tap_late": int(np.count_nonzero((v > 0.5) & (v <= 3.0))),
            "tap_early": int(np.count_nonzero((v < -0.5) & (v >= -3.0))),
            "far": int(np.count_nonzero(a > 3.0))}


def _agg_rows(rows: list[dict], key: str) -> dict:
    return {"dist": _quantiles(np.array([r[key] for r in rows], dtype=float)),
            "hist": _histogram(np.array([r[key] for r in rows], dtype=float))}


def _point(task: tuple) -> dict:
    """One (channel, SNR) point: ``n_frames`` frames, instrumented and decoded."""
    spread, m, chan_key, profile, snr, n_frames, base, decode = task
    rows = [run_frame(spread, m, profile, snr,
                      msg_seed=base + 11 * i,
                      fade_seed=base + 101 * i + 7,
                      noise_seed=base + 211 * i + 13,
                      decode=decode)
            for i in range(n_frames)]
    agg: dict = {"channel": chan_key, "snr4k_db": float(snr), "n": n_frames,
                 "spread": spread, "m": m}
    for key in ("coarse_err_chips", "fine_err_chips",
                "fine_err_given_true_coarse_chips", "fine_err_true_cfo_chips"):
        agg[key] = _agg_rows(rows, key)
    agg["acq_miss"] = int(sum(r["acq_miss"] for r in rows))
    agg["true_start_in_window"] = int(sum(r["true_start_in_window"] for r in rows))
    if decode:
        for arm in ("shipped", "gc", "gt", "tc", "gt_tc"):
            agg[arm] = int(sum(r["arms"][arm] for r in rows))
    # Channel state, split by whether fine timing landed near the truth. This is the
    # correlation the suspect names: is a wrong start a deep fade across the preamble?
    fine = np.array([r["fine_err_chips"] for r in rows], dtype=float)
    for label, sel in (("near", np.abs(fine) <= 3.0), ("far", np.abs(fine) > 3.0)):
        idx = [i for i, s in enumerate(sel) if bool(s) and np.isfinite(fine[i])]
        if not idx:
            agg[f"chan_{label}"] = {}
            continue
        agg[f"chan_{label}"] = {
            "n": len(idx),
            "acq_gain_db": float(np.median([rows[i]["acq_gain_db"] for i in idx])),
            "pn_gain_db": float(np.median([rows[i]["pn_gain_db"] for i in idx])),
            "acq_swing_db": float(np.median([rows[i]["acq_swing_db"] for i in idx])),
            "cfar_ratio": float(np.median([rows[i]["cfar_ratio"] for i in idx])),
        }
    agg["rows"] = rows
    return agg


def _lead_point(task: tuple) -> dict:
    """One (channel, SNR) point for the anchor leg: ``n_frames`` frames, every anchor."""
    spread, m, chan_key, profile, snr, n_frames, base = task
    rows = [run_lead(spread, m, profile, snr,
                     msg_seed=base + 11 * i,
                     fade_seed=base + 101 * i + 7,
                     noise_seed=base + 211 * i + 13)
            for i in range(n_frames)]
    agg: dict = {"channel": chan_key, "snr4k_db": float(snr), "n": n_frames}
    for a in LEAD_ARMS:
        agg[a] = int(sum(r[a] for r in rows))
        e = np.array([r[f"err_{a}"] for r in rows], dtype=float)
        agg[f"hist_{a}"] = _histogram(e)
    # Paired disagreement against the shipped anchor: how many frames each arm WINS and
    # how many it LOSES. A net gain that hides losses is not the same result.
    for a in LEAD_ARMS[1:]:
        agg[f"win_{a}"] = int(sum(1 for r in rows if r[a] and not r["lead0"]))
        agg[f"lose_{a}"] = int(sum(1 for r in rows if r["lead0"] and not r[a]))
    agg["rows"] = rows
    return agg


def _rung_point(task: tuple) -> dict:
    """One (rung, channel, dial, SNR) point: the shipped anchor and the early one."""
    rate_idx, chan_key, profile, dial, snr, n_frames, base, leads = task
    out: dict = {"rate_idx": rate_idx, "channel": chan_key, "dial_hz": float(dial),
                 "snr4k_db": float(snr), "n": n_frames}
    per: dict[int, list[int]] = {}
    for lead in leads:
        per[lead] = [run_rung_frame(rate_idx, profile, snr, dial, lead,
                                    msg_seed=base + 11 * i,
                                    fade_seed=base + 101 * i + 7,
                                    noise_seed=base + 211 * i + 13)
                     for i in range(n_frames)]
        out[f"lead{lead}"] = int(sum(per[lead]))
    for lead in leads[1:]:
        out[f"win_lead{lead}"] = int(sum(1 for a, b in zip(per[lead], per[leads[0]])
                                         if a and not b))
        out[f"lose_lead{lead}"] = int(sum(1 for a, b in zip(per[lead], per[leads[0]])
                                          if b and not a))
    return out


def leg_rung(n_frames: int, jobs: int, leads: tuple[int, ...] = (0, 2)) -> list[dict]:
    """Price the proposed anchor on the SHIPPED ladder — the no-regression evidence."""
    from arq.rate_control import DEFAULT_LADDER
    tasks = []
    k = 0
    for rate_idx in REGRESSION_RUNGS:
        floor = float(DEFAULT_LADDER[rate_idx].snr_floor_db)
        for chan_key, profile in CHANNELS.items():
            for dial in REGRESSION_DIALS_HZ:
                for off in REGRESSION_OFFSETS_DB:
                    tasks.append((rate_idx, chan_key, profile, float(dial),
                                  floor + off, n_frames, 80000 + 1000 * k, leads))
                    k += 1
    return _run(_rung_point, tasks, jobs)


def _tol_point(task: tuple) -> dict:
    spread, m, chan_key, profile, snr, off, n_frames, base = task
    ok = sum(run_tolerance(spread, m, profile, snr, off,
                           msg_seed=base + 11 * i,
                           fade_seed=base + 101 * i + 7,
                           noise_seed=base + 211 * i + 13)
             for i in range(n_frames))
    return {"channel": chan_key, "snr4k_db": float(snr), "offset_chips": float(off),
            "decoded": int(ok), "n": int(n_frames)}


def _run(fn, tasks, jobs: int) -> list[dict]:
    t0 = time.time()
    if jobs > 1:
        with Pool(jobs, maxtasksperchild=4) as pool:
            rows = pool.map(fn, tasks, chunksize=1)
    else:
        rows = [fn(t) for t in tasks]
    print(f"    ({len(tasks)} points in {time.time() - t0:.0f}s)", file=sys.stderr)
    return rows


# --------------------------------------------------------------------------- #
# Legs
# --------------------------------------------------------------------------- #
def leg_dist(spread: int, m: int, n_frames: int, jobs: int) -> list[dict]:
    """Timing-error distributions on ``awgn`` and ``ccir_moderate`` across SNR.

    Seed bases are ``run_sync_loss_ladder.leg_ladder``'s — ``50000 + 1000·i`` with ``i``
    the index into ``LADDER_SNRS`` — so these rows reproduce that harness's published
    ``timing_err_nonzero_frac`` rather than merely agreeing with them in spirit.
    """
    tasks = []
    for chan_key, profile in CHANNELS.items():
        for snr in DIST_SNRS:
            i = LADDER_SNRS.index(float(snr))
            tasks.append((spread, m, chan_key, profile, float(snr), n_frames,
                          50000 + 1000 * i, True))
    return _run(_point, tasks, jobs)


def leg_tol(spread: int, m: int, n_frames: int, jobs: int) -> list[dict]:
    """The tolerance cliff: genie timing displaced by a known offset, both signs."""
    tasks = []
    for chan_key, profile in CHANNELS.items():
        for snr in TOL_SNRS:
            for j, off in enumerate(TOL_OFFSETS_CHIPS):
                tasks.append((spread, m, chan_key, profile, float(snr), float(off),
                              n_frames, 90000 + 1000 * j))
    return _run(_tol_point, tasks, jobs)


def leg_lead(spread: int, m: int, n_frames: int, jobs: int) -> list[dict]:
    """Price the early anchor through the SHIPPED acquisition, not a genie one."""
    tasks = []
    for chan_key, profile in CHANNELS.items():
        for snr in DIST_SNRS:
            i = LADDER_SNRS.index(float(snr))
            tasks.append((spread, m, chan_key, profile, float(snr), n_frames,
                          50000 + 1000 * i))
    return _run(_lead_point, tasks, jobs)


def leg_mech(spread: int, m: int, n_frames: int, jobs: int) -> list[dict]:
    """Which channel property makes which mode — flat vs static-selective."""
    tasks = []
    for chan_key, profile in MECH_CHANNELS.items():
        for snr in MECH_SNRS:
            i = LADDER_SNRS.index(float(snr))
            tasks.append((spread, m, chan_key, profile, float(snr), n_frames,
                          50000 + 1000 * i, True))
    return _run(_point, tasks, jobs)


# --------------------------------------------------------------------------- #
# Selftest
# --------------------------------------------------------------------------- #
def selftest(spread: int = PRIMARY_SPREAD, m: int = OTA_M, frames: int = 8) -> int:
    """Sanity first: the instrument must decode a known-good input before anything else."""
    ota = build_ota(spread, m)
    sps = ota.pm.sps
    print("selftest: sanity — +20 dB@4k on AWGN, every arm, zero timing error")
    for i in range(frames):
        r = run_frame(spread, m, None, SANITY_SNR_DB,
                      msg_seed=700 + 11 * i, fade_seed=1, noise_seed=800 + 211 * i)
        assert r["acq_miss"] == 0, f"acquisition missed a +20 dB AWGN frame: {r}"
        assert abs(r["fine_err_chips"]) < 0.5, f"timing error at +20 dB AWGN: {r}"
        assert r["true_start_in_window"] == 1, r
        for arm, ok in r["arms"].items():
            assert ok == 1, f"arm {arm} failed the sanity frame {i}: {r}"
    print(f"  {frames}/{frames} frames, all five arms, timing error 0 chips")

    print("selftest: the hand-built shipped arm reproduces OTALink.receive")
    # Checked where the receiver is actually stressed — at +20 dB every arm delivers and
    # the comparison proves nothing. `awgn −6` is the point where the residual-CFO stage
    # carries several frames, so an arm that skipped it would show up here.
    prof = CHANNELS["moderate"]
    checked = agree = 0
    for chan, snr in ((prof, 0.0), (prof, -4.0), (None, -6.0)):
        for i in range(4):
            seeds = (1000 + 11 * i, 2000 + 101 * i, 3000 + 211 * i)
            msg, meta, n, lead_n, _an, _clean, noisy = make_frame(ota, chan, snr, *seeds)
            r = run_frame(spread, m, chan, snr, *seeds)
            try:
                res, info = ota.receive(noisy, meta, true_message=msg)
                lit = int(not np.any(res.message_bits != msg))
            except ValueError:
                lit, info = 0, None
            if info is not None:
                assert (info.frame_start - true_frame_start(ota, lead_n)) / sps == \
                    r["fine_err_chips"], (chan, snr, i, info.frame_start, r)
                checked += 1
            assert lit == r["arms"]["shipped"], (
                f"{snr} dB frame {i}: literal receive {lit} != hand-built shipped "
                f"{r['arms']['shipped']}")
            agree += 1
    assert checked >= 6, f"only {checked} frames reached the literal receive path"
    print(f"  {agree}/{agree} decisions agree; {checked} frame starts identical")

    print("selftest: the timing errors reproduce run_sync_loss_ladder's own")
    # The published `timing_err_nonzero_frac` table comes from that harness. Same
    # geometry, same seeds, same receiver stage — so the per-frame frame_start must be
    # identical, or one of the two instruments is not measuring what it claims.
    import scripts.run_sync_loss_ladder as SL
    sib = SL.build_ota(spread, SL.FINE_CFO, SL.OTA_M)
    base = 50000 + 1000 * LADDER_SNRS.index(0.0)
    same = 0
    for i in range(6):
        seeds = (base + 11 * i, base + 101 * i + 7, base + 211 * i + 13)
        _m2, meta2, n2, lead2, _c2, noisy2 = SL.make_frame(sib, prof, 0.0, *seeds)
        bb2 = SL.downconvert(sib, noisy2)
        mf2, info2 = sib._complete_acquire(bb2, sib._detect_bb(bb2), n2)
        mine = run_frame(spread, m, prof, 0.0, *seeds, decode=False)
        theirs = (info2.frame_start - SL.true_frame_start(sib, lead2)) / sib.pm.sps
        assert theirs == mine["fine_err_chips"], (i, theirs, mine["fine_err_chips"])
        same += 1
    print(f"  {same}/{same} frame starts identical to the sibling harness")

    print("selftest: the genie-coarse probe runs on a FULL-LENGTH filter")
    # A windowed filter reports the search-window lower bound wherever the coarse
    # estimate is badly wrong. Assert the full-length probe does not: take a frame whose
    # shipped coarse estimate is off by more than the fine search can absorb, and check
    # the genie-coarse probe recovers a start inside ±3 chips.
    found = False
    for i in range(24):
        r = run_frame(spread, m, prof, 0.0, 5000 + 11 * i, 6000 + 101 * i,
                      7000 + 211 * i, decode=False)
        if abs(r["coarse_err_chips"]) > 8.0:
            found = True
            assert abs(r["fine_err_given_true_coarse_chips"]) <= 3.0, (
                "genie-coarse probe did not recover a badly-coarse frame — is it "
                f"reading a windowed filter? {r}")
    print(f"  {'checked' if found else 'no badly-coarse frame in 24 draws (vacuous)'}")

    print("selftest: first_arrival(alpha=1) IS OTALink._fine_timing, and lead0 IS shipped")
    for i in range(4):
        seeds = (1000 + 11 * i, 2000 + 101 * i, 3000 + 211 * i)
        _m3, _meta3, n3, _l3, _a3, _c3, noisy3 = make_frame(ota, prof, -4.0, *seeds)
        bb3 = downconvert(ota, noisy3)
        acq3 = ota._detect_bb(bb3)
        mf3 = matched_filter_at_cfo(ota, bb3, float(acq3.cfo_hz))
        ref, _cc = ota._fine_timing(mf3, acq3.timing)
        assert first_arrival(ota, mf3, acq3.timing, 1.0) == ref, i
        # alpha < 1 may only move the anchor EARLIER, never later.
        for al in (0.85, 0.7, 0.5):
            assert first_arrival(ota, mf3, acq3.timing, al) <= ref, (i, al)
        r3 = run_frame(spread, m, prof, -4.0, *seeds)
        rl = run_lead(spread, m, prof, -4.0, *seeds)
        assert rl["lead0"] == r3["arms"]["shipped"], (i, rl["lead0"], r3["arms"])
    print("  4/4 frames: alpha=1 exact, lower alpha never later, lead0 == shipped")

    print("selftest: the tolerance arm is genie at offset 0")
    ok = sum(run_tolerance(spread, m, None, SANITY_SNR_DB, 0.0,
                           700 + 11 * i, 1, 800 + 211 * i) for i in range(frames))
    assert ok == frames, f"tolerance arm at offset 0 delivered {ok}/{frames}"
    print(f"  {ok}/{frames}")
    print("selftest OK")
    return 0


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #
def _print_dist(rows: list[dict]) -> None:
    print("\n  timing error, fine (chips) — the recovered start minus the emitter's")
    print(f"  {'chan':<11} {'SNR':>5} {'n':>3} | {'near':>5} {'+tap':>5} {'-tap':>5} "
          f"{'far':>4} | {'|e|med':>7} {'|e|p90':>8} | {'miss':>4} {'inwin':>5} | "
          f"{'ship':>4} {'gc':>3} {'gt':>3} {'tc':>3} {'gttc':>4}")
    for r in rows:
        h = r["fine_err_chips"]["hist"]
        d = r["fine_err_chips"]["dist"]
        print(f"  {r['channel']:<11} {r['snr4k_db']:5.0f} {r['n']:3d} | "
              f"{h['near']:5d} {h['tap_late']:5d} {h['tap_early']:5d} {h['far']:4d} | "
              f"{d.get('abs_median', float('nan')):7.3f} "
              f"{d.get('abs_p90', float('nan')):8.2f} | "
              f"{r['acq_miss']:4d} {r['true_start_in_window']:5d} | "
              f"{r.get('shipped', -1):4d} {r.get('gc', -1):3d} {r.get('gt', -1):3d} "
              f"{r.get('tc', -1):3d} {r.get('gt_tc', -1):4d}")

    print("\n  coarse acquisition error (chips) vs fine, and what a true coarse recovers")
    print(f"  {'chan':<11} {'SNR':>5} | {'coarse |e|med':>13} {'coarse p90':>11} "
          f"{'coarse far':>11} | {'fine far':>9} {'fine|gc far':>12} "
          f"{'fine|truecfo far':>17}")
    for r in rows:
        c, f = r["coarse_err_chips"], r["fine_err_chips"]
        g, t = r["fine_err_given_true_coarse_chips"], r["fine_err_true_cfo_chips"]
        print(f"  {r['channel']:<11} {r['snr4k_db']:5.0f} | "
              f"{c['dist'].get('abs_median', float('nan')):13.3f} "
              f"{c['dist'].get('abs_p90', float('nan')):11.2f} "
              f"{c['hist']['far']:11d} | {f['hist']['far']:9d} "
              f"{g['hist']['far']:12d} {t['hist']['far']:17d}")

    print("\n  channel state at the preamble (median dB re. the frame's own mean power)")
    print(f"  {'chan':<11} {'SNR':>5} | {'near n':>6} {'acq':>7} {'pn':>7} {'swing':>7} "
          f"{'cfar':>9} | {'far n':>5} {'acq':>7} {'pn':>7} {'swing':>7} {'cfar':>9}")
    for r in rows:
        a, b = r.get("chan_near", {}), r.get("chan_far", {})
        def _f(d, k, w=7, p=2):
            return f"{d[k]:{w}.{p}f}" if k in d else " " * (w - 1) + "-"
        print(f"  {r['channel']:<11} {r['snr4k_db']:5.0f} | "
              f"{a.get('n', 0):6d} {_f(a,'acq_gain_db')} {_f(a,'pn_gain_db')} "
              f"{_f(a,'acq_swing_db')} {_f(a,'cfar_ratio',9,1)} | "
              f"{b.get('n', 0):5d} {_f(b,'acq_gain_db')} {_f(b,'pn_gain_db')} "
              f"{_f(b,'acq_swing_db')} {_f(b,'cfar_ratio',9,1)}")


def _print_tol(rows: list[dict]) -> None:
    chans = sorted({r["channel"] for r in rows})
    snrs = sorted({r["snr4k_db"] for r in rows}, reverse=True)
    print("\n  decoded /n against an imposed timing offset (genie timing + offset, true CFO)")
    head = "  " + f"{'offset':>7}" + "".join(
        f" {c[:4]}@{s:+.0f}".rjust(11) for c in chans for s in snrs)
    print(head)
    for off in TOL_OFFSETS_CHIPS:
        cells = []
        for c in chans:
            for s in snrs:
                m = [r for r in rows if r["channel"] == c and r["snr4k_db"] == s
                     and r["offset_chips"] == off]
                cells.append(f"{m[0]['decoded']:d}/{m[0]['n']:d}".rjust(11) if m
                             else "-".rjust(11))
        print(f"  {off:7.2f}" + "".join(cells))


def _print_lead(rows: list[dict]) -> None:
    print("\n  decoded /n by timing anchor, through the shipped acquisition (paired)")
    head = f"  {'chan':<10} {'SNR':>5} {'n':>3}" + "".join(
        f"{a:>9}" for a in LEAD_ARMS)
    print(head)
    for r in rows:
        print(f"  {r['channel']:<10} {r['snr4k_db']:5.0f} {r['n']:3d}"
              + "".join(f"{r[a]:9d}" for a in LEAD_ARMS))
    print("\n  paired win/lose against the shipped anchor (lead0)")
    print(f"  {'chan':<10} {'SNR':>5}" + "".join(f"{a:>11}" for a in LEAD_ARMS[1:]))
    for r in rows:
        print(f"  {r['channel']:<10} {r['snr4k_db']:5.0f}"
              + "".join(f"{r['win_' + a]:5d}/{r['lose_' + a]:<5d}"
                        for a in LEAD_ARMS[1:]))
    print("\n  where each anchor lands (frames near / +tap / −tap / far, per arm)")
    for a in LEAD_ARMS:
        cells = []
        for r in rows:
            h = r[f"hist_{a}"]
            cells.append(f"{h['near']:2d}/{h['tap_late']:2d}/{h['tap_early']:2d}/"
                         f"{h['far']:2d}")
        print(f"  {a:<8} " + " ".join(f"{c:>12}" for c in cells))
    print("  " + " " * 9 + " ".join(
        f"{r['channel'][:4] + str(int(r['snr4k_db'])):>12}" for r in rows))


def _print_rung(rows: list[dict]) -> None:
    print("\n  shipped ladder through arq.phy.RungLink: shipped anchor vs 2-chip lead")
    print(f"  {'rung':>4} {'chan':<10} {'dial':>5} {'SNR':>6} {'n':>3} | "
          f"{'lead0':>6} {'lead2':>6} | {'win':>4} {'lose':>5}")
    for r in rows:
        print(f"  {r['rate_idx']:4d} {r['channel']:<10} {r['dial_hz']:5.0f} "
              f"{r['snr4k_db']:6.1f} {r['n']:3d} | {r['lead0']:6d} {r['lead2']:6d} | "
              f"{r.get('win_lead2', 0):4d} {r.get('lose_lead2', 0):5d}")
    w = sum(r.get("win_lead2", 0) for r in rows)
    l = sum(r.get("lose_lead2", 0) for r in rows)
    same = sum(1 for r in rows if r["lead0"] == r["lead2"])
    print(f"\n  {same}/{len(rows)} operating points identical; "
          f"{w} frames won, {l} lost, net {w - l:+d} over "
          f"{sum(r['n'] for r in rows)} paired frames")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--leg", choices=("dist", "tol", "mech", "lead", "rung"),
                    default=None)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--frames", type=int, default=32,
                    help="frames per point; >=32, paired across arms on identical seeds")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--spread", type=int, default=PRIMARY_SPREAD)
    ap.add_argument("--ota-m", type=int, default=OTA_M)
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args(argv)

    if a.selftest:
        return selftest(a.spread, a.ota_m)
    if a.leg is None:
        ap.error("pass --leg or --selftest")
    if a.frames < 32:
        print(f"warning: {a.frames} frames/point is below the 32 this workstream "
              f"requires; the row is a hypothesis, not a result", file=sys.stderr)
    jobs = max(1, min(int(a.jobs), 4))   # two other agents share this box

    print(f"leg {a.leg}: R={a.spread}, m={a.ota_m}, {a.frames} frames/point, "
          f"{jobs} jobs, fine_cfo={FINE_CFO}", file=sys.stderr)
    if a.leg == "dist":
        rows = leg_dist(a.spread, a.ota_m, a.frames, jobs)
        _print_dist(rows)
    elif a.leg == "mech":
        rows = leg_mech(a.spread, a.ota_m, a.frames, jobs)
        _print_dist(rows)
    elif a.leg == "lead":
        rows = leg_lead(a.spread, a.ota_m, a.frames, jobs)
        _print_lead(rows)
    elif a.leg == "rung":
        rows = leg_rung(a.frames, jobs)
        _print_rung(rows)
    else:
        rows = leg_tol(a.spread, a.ota_m, a.frames, jobs)
        _print_tol(rows)

    RESULTS.mkdir(exist_ok=True)
    out = a.out or RESULTS / f"timing_under_fading_{a.leg}_r{a.spread}.json"
    out.write_text(json.dumps({"leg": a.leg, "spread": a.spread, "m": a.ota_m,
                               "frames": a.frames, "fine_cfo": FINE_CFO,
                               "chip_rate": CHIP_RATE, "rows": rows}, indent=1))
    print(f"\nwrote {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
