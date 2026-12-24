#!/usr/bin/env python3
"""Instrument the CFO wrap resolver: does its discriminant separate the candidates?

Why this exists
---------------
``docs/bench_results/sync_loss_under_fading_2026-09-22.md`` decomposed the mid-ladder
spread family's 8 dB gap between the shipped receiver and a genie one on
``ccir_moderate`` and found **~4 dB of it in the carrier-offset stage**, with a
signature: the estimate error is bimodal, median 0.36–2.25 Hz but p90 ≈ 125 Hz, which
is ``fs/ls`` = 2000/16 **exactly** — one Schmidl–Cox alias step. The receiver's own
tolerance is a cliff between 1.0 Hz (32/32) and 1.5 Hz (0/32) at −4 dB@4k, in the same
place on AWGN and on ``ccir_moderate``.

A raw Schmidl–Cox reading cannot *be* 125 Hz wrong: it is
``angle(P)·fs/(2π·ls·sps)`` and ``angle`` is bounded to ±π, so the raw estimate is
confined to ±``fs/(2·ls·sps)`` = ±62.5 Hz at this geometry. A 125 Hz error therefore
has to be **added downstream**, and only one stage adds multiples of 125 Hz:
:meth:`modem.otalink.OTALink._resolve_cfo_wrap`. So the measurement below is of that
resolver's discriminant, not of the estimator's precision.

What the resolver does, and the two hypotheses on the table
-----------------------------------------------------------
``_resolve_cfo_wrap`` de-rotates a window of baseband by each candidate
``cfo + k·fs/(ls·sps)``, re-filters it, and ranks candidates by the **peak of a coherent
correlation against the transmitted turbo PN preamble** (:meth:`OTALink._fine_timing`).
Its shipped docstring quotes a best/2nd margin of 4.9× at rung 3 / +20 dB@4k, falling to
2.81× at −3 dB — both measured on **AWGN**. Nobody has measured it on a fading path.

Two mechanisms could break it there, and they make opposite predictions:

**(H1) time variation.** The discriminant's coherent integration is over the
``preamble_len``-symbol PN correlation, and the window de-rotated around it spans
``(preamble_symbols + preamble_len + 16)·sps`` samples. If the channel moves across that
span the coherent sum decays, exactly the defect fixed in ``a49e119`` for the sibling
stage ``_refine_cfo`` (whose fix was to segment at ``fine_cfo_baseline_s`` = 0.75 s and
accumulate non-coherently). H1 predicts the margin degrades **with Doppler** and is
intact on a static frequency-selective channel.

**(H2) frequency selectivity.** The correlation is against the *transmitted* PN, but the
received preamble has been convolved with a multipath channel. At 2000 chips/s a
0.5–2 ms delay spread is 1–4 chips, so the PN autocorrelation peak splits across taps
and the peak drops. H2 predicts the margin degrades **with delay spread at any Doppler
including zero**, and is intact on a flat fading channel however fast.

The split leg of the sync-loss ladder (``results/sync_loss_split.json``) found the
recoverable loss **flat at +7.5…+8.8 dB across 0.1–1.0 Hz Doppler and 0.5–2 ms delay**,
which already weakens H1. The legs below discriminate them directly.

The legs
--------
``selftest``  Seconds, no sweep. Asserts (a) the probe reproduces the shipped
              resolver's decision **exactly** on the same ``(bb, acq)``, so the
              instrument is measuring the deployed code and not a paraphrase of it;
              (b) the true-CFO bookkeeping is right — a ``dial_offset_hz`` of +100 Hz
              really does land at ``k = +1``; (c) the sanity gate, 32/32 at
              +20 dB@4k on AWGN.
``margin``    The headline: best/2nd margin, wrap fraction and the decode gain a
              perfect resolver would buy, on ``awgn`` and ``ccir_moderate`` across
              0…−10 dB@4k. Paired — both decode arms see the same audio.
``mech``      H1 vs H2. Five channels at fixed SNR: AWGN; flat Rayleigh at 0.5 and
              1.0 Hz (time-varying, not selective); static two-tap at 1 ms and 2 ms
              (selective, not moving); and ``ccir_moderate`` (both).
``m``         The ``ota_m`` prediction. Raising ``m`` lengthens the acquisition
              preamble, which sharpens the raw Schmidl–Cox estimate — but it also
              pushes the turbo PN preamble (and hence the de-rotation window) further
              from the coarse timing. Under H1 the wrap fraction should get **worse**
              as ``m`` rises even as the raw estimate improves; under H2 it should be
              flat in ``m``.

Everything is paired on identical ``(message, fade, noise)`` seeds across arms and
across channels, so an arm-to-arm difference is the thing changed and not a draw.

Nothing here ships
------------------
A diagnostic. No rung, no ladder edit, no waveform: ``arq/rate_control.py``,
``arq/phy.py`` and ``arq/link.py`` are untouched and ``DEFAULT_LADDER`` is still
19 rungs. The geometry is ``run_midladder_rungs``'s, imported rather than restated
(R=8, 2000 chips/s, ``ota_m=64``, ``fine_cfo=False``), so these rows are comparable
with that family's published ones.

Evidence class: ``passband-sim``. Nothing here has been on the air.

Usage
-----
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        python scripts/run_cfo_wrap_margin.py --selftest
    python scripts/run_cfo_wrap_margin.py --leg margin --frames 32 --jobs 8
    python scripts/run_cfo_wrap_margin.py --leg mech --frames 32 --jobs 8
    python scripts/run_cfo_wrap_margin.py --leg m --frames 32 --jobs 8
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
from channel_sim.profiles import _watterson_real, dial_offset_hz, two_path_profile
from channel_sim.watterson import ChannelProfile, WattersonTap
from modem.otalink import OTALink
from modem.passband import SHIPPED_SYMBOL_RATE

import scripts.run_midladder_rungs as MID
from scripts.run_midladder_rungs import AUDIO_FS, LEAD_SILENCE_S, TAIL_SILENCE_S

#: The chip rate this diagnostic runs at — imported, not restated, because it sets the
#: Es/N0 → SNR@4k conversion (``scripts/tests/test_shipped_symbol_rate.py``).
CHIP_RATE = SHIPPED_SYMBOL_RATE

#: The mid-ladder family's operating point, verbatim from ``run_sync_loss_ladder``:
#: R=8 (frame T = 8.06 s), ``m=64`` (the 0.512 s preamble that removed acquisition as
#: the binding term), fine CFO off (its whole-frame baseline fits the fade).
PRIMARY_SPREAD = 8
OTA_M = 64
FINE_CFO = False

#: Candidate wrap indices the probe *scores*. The shipped decision uses only
#: ``cfo_wrap_candidates`` of them (1 → k ∈ {−1, 0, +1}); the wider scan is recorded so
#: the discriminant's shape either side of the shipped set is visible.
PROBE_K = (-2, -1, 0, 1, 2)

#: The sanity point. A harness that has not decoded a known-good input cannot be
#: trusted with anything else (CLAUDE.md; this repo has printed FER 1.000 across a whole
#: sweep twice for want of exactly this row).
SANITY_SNR_DB = 20.0

MARGIN_SNRS: tuple[float, ...] = (0.0, -2.0, -4.0, -6.0, -8.0, -10.0)
MECH_SNRS: tuple[float, ...] = (-4.0, -8.0)
M_VALUES: tuple[int, ...] = (16, 32, 64, 128)


# --------------------------------------------------------------------------- #
# Channels. One tap = flat (time-varying, not selective); zero Doppler = static
# (selective, not moving). Together they separate H1 from H2.
# --------------------------------------------------------------------------- #
def flat_profile(doppler_hz: float) -> ChannelProfile:
    """A single Rayleigh tap at zero delay — flat fading, no delay spread.

    ``WattersonChannel(normalize_power=True)`` keeps the average power, so this is a
    pure time-varying complex gain: it moves the channel without splitting the PN
    autocorrelation peak, which is precisely the H1-only condition.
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
    for the whole frame: the H2-only condition.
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
# The probe. A subclass, so the measured decision is the DEPLOYED one.
# --------------------------------------------------------------------------- #
class WrapProbeOTA(OTALink):
    """An :class:`OTALink` that records — and can override — its wrap decision.

    :meth:`_resolve_cfo_wrap` here re-implements nothing: it calls the shipped method
    for the returned value, and separately scores the candidate grid with the shipped
    method's own inner steps so the recorded correlations are the ones the shipped
    ranking saw. ``selftest`` asserts the two agree on the same ``(bb, acq)``, which is
    what licenses reading the probe's numbers as the receiver's.

    ``force_k`` makes the genie arm: hand the resolver the correct wrap index and the
    arm differs from the shipped one in that alone.
    """

    true_cfo_hz: float = 0.0
    force_k: bool = False
    probe: dict | None = None

    def _wrap_correlations(self, bb: np.ndarray, acq) -> dict:
        """Score every candidate in :data:`PROBE_K` exactly as the shipped scan does.

        Mirrors :meth:`OTALink._resolve_cfo_wrap` line for line — same window
        (``lo0``/``span``), same de-rotation phase reference, same ``np.convolve`` with
        ``pm.rrc``, same :meth:`_fine_timing` call — and is asserted equal to it in
        ``selftest``. Returns ``ran=False`` for a capture too short to rank on, which is
        the shipped early return.
        """
        pm, cfg = self.pm, self.turbo.cfg
        sps = pm.sps
        step = 2.0 * self._cfo_capture_hz()
        lo0 = max(0, acq.timing - 8 * sps)
        span = (self.preamble_symbols + cfg.preamble_len + 16) * sps
        seg = bb[lo0:lo0 + span]
        if seg.size < span // 2:
            return {"ran": False, "step_hz": step}
        t = np.arange(seg.size)
        corr: dict[int, float] = {}
        for k in PROBE_K:
            cand = acq.cfo_hz + k * step
            mf_k = np.convolve(seg * np.exp(-1j * 2 * np.pi * cand * t / pm.audio_fs),
                               pm.rrc)
            _s, c = self._fine_timing(mf_k, acq.timing - lo0)
            corr[k] = float(c)
        return {"ran": True, "step_hz": step, "corr": corr}

    def _resolve_cfo_wrap(self, bb: np.ndarray, acq, meta: dict | None = None) -> tuple[float, bool]:
        # ``meta`` (the frame the shipped scan ranks on since `cfo_wrap_ref="known"`, 2026-10-08)
        # is accepted and ignored: this probe measures the PN-PREAMBLE rule's alias margin, which
        # is what its published numbers are.
        pm = self.pm
        step = 2.0 * self._cfo_capture_hz()
        scan = self._wrap_correlations(bb, acq)
        n = int(self.cfg.cfo_wrap_candidates)
        shipped_set = [k for k in PROBE_K if -n <= k <= n]
        correct_k = int(round((self.true_cfo_hz - float(acq.cfo_hz)) / step))
        rec: dict = {
            "ran": bool(scan["ran"]),
            "acq_cfo_hz": float(acq.cfo_hz),
            "correct_k": correct_k,
            "step_hz": float(step),
        }
        if scan["ran"]:
            corr = scan["corr"]
            ranked = sorted(shipped_set, key=lambda k: corr[k], reverse=True)
            best, second = ranked[0], ranked[1]
            rec["corr"] = {str(k): corr[k] for k in PROBE_K}
            rec["best_k"] = int(best)
            rec["margin"] = (corr[best] / corr[second]) if corr[second] > 0 else float("inf")
            rec["c_correct_over_best"] = (corr[correct_k] / corr[best]
                                          if correct_k in corr and corr[best] > 0
                                          else float("nan"))
            chosen = best
        else:
            chosen = 0
        if self.force_k:
            chosen = correct_k
        rec["chosen_k"] = int(chosen)
        self.probe = rec
        # Unused by the probe, but kept identical to the shipped signature/contract.
        assert pm is self.pm
        return float(acq.cfo_hz + chosen * step), chosen == 0


_PROBE_OTAS: dict[tuple, WrapProbeOTA] = {}


def build_probe_ota(spread: int, m: int, fine: bool = FINE_CFO) -> WrapProbeOTA:
    """A probe link built from ``run_midladder_rungs.build_ota``'s own objects.

    The turbo link, the :class:`~modem.passband.PassbandModem` and the
    :class:`~modem.otalink.OTALinkConfig` are taken from the cached family instance
    rather than re-specified, so a drift in that family's geometry cannot silently
    produce a probe measuring a different receiver.
    """
    key = (spread, int(m), bool(fine))
    if key not in _PROBE_OTAS:
        base = MID.build_ota(spread, bool(fine), int(m))
        ota = WrapProbeOTA(base.turbo, base.pm, base.cfg)
        _PROBE_OTAS[key] = ota
    return _PROBE_OTAS[key]


# --------------------------------------------------------------------------- #
# One frame.
# --------------------------------------------------------------------------- #
def make_frame(ota, profile: ChannelProfile | None, snr4k_db: float, dial_hz: float,
               msg_seed: int, fade_seed: int, noise_seed: int):
    """One transmitted frame, faded, dial-shifted, and noised.

    Mirrors ``run_sync_loss_ladder.make_frame`` (same R3 transmit-power noise
    convention — the reference is taken on the KEYED samples **before** the fade, as
    every published FER curve in this repo does) and adds the SSB dial offset, applied
    to the signal before the receiver's own noise. ``dial_hz = 0`` leaves the path
    bit-identical to that harness's.
    """
    msg = np.random.default_rng(msg_seed).integers(0, 2, MID.code().k)
    audio, meta = ota.transmit(msg)
    lead = np.zeros(int(LEAD_SILENCE_S * AUDIO_FS))
    tail = np.zeros(int(TAIL_SILENCE_S * AUDIO_FS))
    keyed = np.concatenate([lead, audio, tail])
    faded = (keyed if profile is None
             else _watterson_real(profile, keyed, AUDIO_FS, fade_seed))
    shifted = dial_offset_hz(lambda a: a, AUDIO_FS, offset_hz=float(dial_hz))(faded)
    sigma2 = snr4k_noise_var(tx_power(keyed), snr4k_db, AUDIO_FS, band="real")
    noise = np.sqrt(sigma2) * np.random.default_rng(noise_seed).standard_normal(keyed.size)
    return msg, meta, int(meta["n"]), shifted + noise


def true_frame_start(ota, lead_samples: int) -> int:
    """Matched-filter index of turbo-stream symbol 0, from the emitter's own geometry.

    ``lead_samples`` of keying silence, then the TX RRC's ``span·sps`` group delay, then
    the RX matched filter's identical delay, then the ``ls·m``-symbol acquisition
    preamble — the same expression ``run_sync_loss_ladder.true_frame_start`` uses, and
    ``selftest`` asserts the two agree with the shipped acquisition on AWGN at +20 dB.
    """
    pm = ota.pm
    return int(lead_samples + 2 * pm.span * pm.sps + ota.preamble_symbols * pm.sps)


def _decode_at_cfo(ota, bb: np.ndarray, coarse: int, cfo_hz: float, meta: dict,
                   n: int, msg: np.ndarray, start_true: int | None = None) -> int:
    """De-rotate at ``cfo_hz``, fine-time, track, decode — the shipped tail of
    :meth:`OTALink.receive` with the carrier offset supplied.

    The same structure ``run_sync_loss_ladder``'s ``multilag_cfo`` arm uses, and for the
    same reason: two arms that differ in the CFO and in nothing else. ``start_true``
    replaces the recovered frame start with the emitter's, which is that harness's
    ``genie_timing`` — needed here because its ``genie_cfo`` arm is **cumulative** and
    sits on top of genie timing, so a wrap arm read against it must too.
    """
    pm = ota.pm
    sps = pm.sps
    bb_c = bb * np.exp(-1j * 2 * np.pi * cfo_hz * np.arange(bb.size) / pm.audio_fs)
    mf = np.convolve(bb_c, pm.rrc)
    if start_true is None:
        start, _corr = ota._fine_timing(mf, coarse)
        pos = start + sps * np.arange(n)
        a, b = ota._track_timing(mf, start, meta)
        pos_t = pos + (a + b * np.arange(n))
        if ota._timing_score(mf, pos_t, meta) > ota._timing_score(mf, pos, meta):
            pos = pos_t
    else:
        pos = start_true + sps * np.arange(n)
    if pos[-1] >= mf.size - 1:
        return 0
    res = ota.turbo.demodulate(ota._interp(mf, pos), meta, noise_var=None)
    return int(not np.any(res.message_bits != msg))


def run_frame(spread: int, m: int, profile: ChannelProfile | None, snr4k_db: float,
              dial_hz: float, msg_seed: int, fade_seed: int, noise_seed: int) -> dict:
    """Probe the resolver on one frame and decode it twice: shipped k, then correct k.

    Only :class:`ValueError` is caught, and only around the calls that can legitimately
    raise it (``OTALink``'s acquisition miss / frame-past-end-of-audio). An API error
    counted as a frame error has faked a whole sweep twice in this repo (CLAUDE.md).
    """
    ota = build_probe_ota(spread, m)
    ota.true_cfo_hz = float(dial_hz)
    msg, meta, n, noisy = make_frame(ota, profile, snr4k_db, dial_hz,
                                     msg_seed, fade_seed, noise_seed)
    lead_n = int(LEAD_SILENCE_S * AUDIO_FS)
    start_true = true_frame_start(ota, lead_n)
    bb, acq = ota._detect(np.asarray(noisy, dtype=float))

    ota.force_k = False
    ota.probe = None
    shipped_cfo, _ = ota._resolve_cfo_wrap(bb, acq)
    rec = dict(ota.probe or {})

    ota.force_k = True
    genie_cfo, _ = ota._resolve_cfo_wrap(bb, acq)
    ota.force_k = False

    out: dict = {"snr4k_db": float(snr4k_db), "m": int(m), "dial_hz": float(dial_hz),
                 "probe": rec, "shipped_cfo_hz": float(shipped_cfo),
                 "genie_cfo_hz": float(genie_cfo)}
    out["wrapped"] = int(rec.get("chosen_k", 0) != rec.get("correct_k", 0))

    # Five arms, all on the SAME audio, so a difference between two of them is the thing
    # changed. The first three keep the shipped timing recovery; the last two swap in the
    # emitter's frame start, which is what makes them comparable with the sync-loss
    # ladder's CUMULATIVE `genie_cfo` row (that arm sits on top of genie timing).
    #
    #   shipped        the deployed receiver
    #   genie_wrap     correct wrap BRANCH, raw Schmidl-Cox precision kept
    #   true_cfo       the exact carrier offset — branch AND precision
    #   gt_genie_wrap  genie timing + correct branch
    #   gt_true_cfo    genie timing + exact offset  == the ladder's `genie_cfo`
    arms = (("shipped", shipped_cfo, None),
            ("genie_wrap", genie_cfo, None),
            ("true_cfo", float(dial_hz), None),
            ("gt_genie_wrap", genie_cfo, start_true),
            ("gt_true_cfo", float(dial_hz), start_true))
    for arm, f, st in arms:
        try:
            out[arm] = _decode_at_cfo(ota, bb, acq.timing, f, meta, n, msg, st)
        except ValueError:
            out[arm] = 0

    # The residual-CFO stage, A/B'd through the LITERAL shipped receive path. This is a
    # config flag, not a code change: ``OTALinkConfig.fine_cfo``. It matters here because
    # the mid-ladder family set ``FINE_CFO = False`` in 77b0816 on the finding that the
    # stage "fits the fade rather than a CFO" — and a49e119 then bounded that stage's
    # baseline by the coherence time (``fine_cfo_baseline_s`` = 0.75 s) and accumulated
    # it non-coherently, which is exactly the defect the family measured. The family's
    # switch has never been re-measured against the fixed stage.
    for arm, fine in (("recv_off", False), ("recv_fine", True)):
        link = build_probe_ota(spread, m, fine)
        link.true_cfo_hz = float(dial_hz)
        link.force_k = False
        try:
            res, _info = link.receive(noisy, meta)
            out[arm] = int(not np.any(res.message_bits != msg))
        except ValueError:
            out[arm] = 0
    return out


#: Decode arms, in the order the tables print them. The first five differ only in what
#: the carrier-offset (and, for the ``gt_`` pair, timing) stage is handed; the last two
#: are the literal shipped receive path with ``fine_cfo`` off and on.
ARMS: tuple[str, ...] = ("shipped", "genie_wrap", "true_cfo",
                         "gt_genie_wrap", "gt_true_cfo", "recv_off", "recv_fine")


# --------------------------------------------------------------------------- #
# Sweep drivers.
# --------------------------------------------------------------------------- #
def _point(task: tuple) -> dict:
    spread, m, chan, profile, snr, dial, n_frames, base = task
    rows = [run_frame(spread, m, profile, snr, dial,
                      base + 1000 * i, base + 2000 * i + 7, base + 3000 * i + 13)
            for i in range(n_frames)]
    return aggregate(chan, m, snr, dial, rows)


def aggregate(chan: str, m: int, snr: float, dial: float, rows: list[dict]) -> dict:
    """Collapse one operating point. Margins are reported as the MEDIAN and the 10th
    percentile: the mean of a ratio whose denominator can approach zero is not a
    statistic, and it is the low tail that decides a wrap."""
    ran = [r for r in rows if r["probe"].get("ran")]
    marg = np.array([r["probe"]["margin"] for r in ran if np.isfinite(r["probe"]["margin"])])
    cc = np.array([r["probe"]["c_correct_over_best"] for r in ran])
    # The Schmidl-Cox residual ON THE CORRECT BRANCH: what is left once the wrap is
    # granted. This is the quantity the 1.0-1.5 Hz tolerance cliff is measured against
    # (sync_loss_under_fading_2026-09-22.md), and mixing it with the branch error is
    # what made the raw estimate look 125 Hz wrong.
    err = np.abs([r["probe"]["acq_cfo_hz"] + r["probe"]["correct_k"] * r["probe"]["step_hz"]
                  - r["dial_hz"] for r in rows])
    agg = {
        "channel": chan, "m": int(m), "snr4k_db": float(snr), "dial_hz": float(dial),
        "n": len(rows), "scan_ran": len(ran),
        "wrap_frac": float(np.mean([r["wrapped"] for r in rows])),
    }
    for a in ARMS:
        agg[a] = int(sum(r[a] for r in rows))
    if marg.size:
        agg["margin_median"] = float(np.median(marg))
        agg["margin_p10"] = float(np.percentile(marg, 10))
        agg["margin_min"] = float(marg.min())
    if cc.size:
        agg["c_correct_over_best_median"] = float(np.median(cc))
    if err.size:
        agg["cfo_err_median_hz"] = float(np.median(err))
        agg["cfo_err_p90_hz"] = float(np.percentile(err, 90))
        #: Fraction of frames whose branch-corrected residual is past the measured
        #: 1.0 Hz tolerance (32/32 at 1.0 Hz, 0/32 at 1.5 Hz, both channels).
        agg["cfo_over_1hz_frac"] = float(np.mean(err > 1.0))
    return agg


def sweep(tasks: list[tuple], jobs: int) -> list[dict]:
    t0 = time.time()
    if jobs <= 1:
        rows = [_point(t) for t in tasks]
    else:
        with Pool(processes=jobs, maxtasksperchild=1) as pool:
            rows = pool.map(_point, tasks)
    print(f"  ({len(tasks)} points in {time.time() - t0:.0f}s)", file=sys.stderr)
    return rows


def floors(rows: list[dict], key: str = "channel") -> dict:
    """Interpolated SNR@4k floor per (key, arm) at the ladder's own 0.55 criterion.

    The ladder declares a rung's floor as the lowest SNR@4k whose delivery, **and every
    point above it**, is ≥ 0.55 (``run_midladder_rungs``). On a 2 dB grid that quantises
    a floor difference to 0 or 2 dB, so the value returned here is linearly interpolated
    between the bracketing grid points — which buys resolution, not accuracy: with 32
    frames a point the binomial standard error on 0.55 is ±0.088, so read these as ±1 dB
    and read the ORDERING as the result. ``None`` means the criterion was never crossed
    inside the measured grid.
    """
    out: dict = {}
    for k in sorted({str(r[key]) for r in rows}):
        pts = sorted((r for r in rows if str(r[key]) == k),
                     key=lambda r: -r["snr4k_db"])
        for arm in ARMS:
            f = None
            for hi, lo in zip(pts, pts[1:]):
                a, b = hi[arm] / hi["n"], lo[arm] / lo["n"]
                if a >= 0.55 > b:
                    f = hi["snr4k_db"] - (lo["snr4k_db"] - hi["snr4k_db"]) * 0 \
                        + (lo["snr4k_db"] - hi["snr4k_db"]) * (a - 0.55) / (a - b)
                    break
            out.setdefault(k, {})[arm] = None if f is None else round(float(f), 2)
    return out


def print_floors(rows: list[dict], key: str = "channel") -> None:
    fl = floors(rows, key)
    base = ARMS[0]
    hdr = f"{key:>12}  " + "".join(f"{a:>16}" for a in ARMS)
    print("\nfloors at the 0.55 criterion (SNR@4k dB; gain over the shipped arm)")
    print(hdr)
    print("-" * len(hdr))
    for k, d in fl.items():
        cells = []
        for a in ARMS:
            if d[a] is None:
                cells.append(f"{'--':>16}")
            elif a == base or d[base] is None:
                cells.append(f"{d[a]:>16.2f}")
            else:
                cells.append(f"{d[a]:>10.2f} {d[base] - d[a]:>+5.1f}")
        print(f"{k:>12}  " + "".join(cells))


def print_table(rows: list[dict], key: str) -> None:
    arm_hdr = "".join(f"{a:>13}" for a in ARMS)
    hdr = (f"{key:>12} {'SNR@4k':>7} {'wrap':>5} {'marg.med':>8} {'p10':>5} "
           f"{'min':>5} {'errmed':>7} {'errp90':>7} {'>1Hz':>5}{arm_hdr}")
    print(hdr)
    print("-" * len(hdr))
    nan = float("nan")
    for r in rows:
        arms = "".join(f"{r[a]:>9}/{r['n']:<3}" for a in ARMS)
        print(f"{str(r[key]):>12} {r['snr4k_db']:>7.0f} {r['wrap_frac']:>5.2f} "
              f"{r.get('margin_median', nan):>8.2f} "
              f"{r.get('margin_p10', nan):>5.2f} "
              f"{r.get('margin_min', nan):>5.2f} "
              f"{r.get('cfo_err_median_hz', nan):>7.2f} "
              f"{r.get('cfo_err_p90_hz', nan):>7.2f} "
              f"{r.get('cfo_over_1hz_frac', nan):>5.2f}{arms}")


# --------------------------------------------------------------------------- #
def selftest(frames: int = 32) -> None:
    """Instrument checks, then the sanity gate. Seconds, no sweep."""
    ota = build_probe_ota(PRIMARY_SPREAD, OTA_M)
    stock = MID.build_ota(PRIMARY_SPREAD, FINE_CFO, OTA_M)
    print(f"geometry: R={PRIMARY_SPREAD} m={OTA_M} chip_rate={CHIP_RATE:.0f} "
          f"sps={ota.pm.sps} capture=±{ota._cfo_capture_hz():.1f} Hz "
          f"step={2 * ota._cfo_capture_hz():.1f} Hz "
          f"cfo_wrap_candidates={ota.cfg.cfo_wrap_candidates}")
    span_s = ((ota.preamble_symbols + ota.turbo.cfg.preamble_len + 16)
              * ota.pm.sps / ota.pm.audio_fs)
    coh_s = ota.turbo.cfg.preamble_len / CHIP_RATE
    print(f"  de-rotation window {span_s:.3f} s; coherent PN correlation {coh_s:.3f} s")

    # (a) the probe reproduces the shipped resolver on the same (bb, acq)
    for dial in (0.0, 100.0):
        ota.true_cfo_hz = dial
        _m, _meta, _n, noisy = make_frame(ota, None, SANITY_SNR_DB, dial, 1, 2, 3)
        bb, acq = ota._detect(noisy)
        ota.force_k = False
        mine, _ = ota._resolve_cfo_wrap(bb, acq)
        theirs, _ = OTALink._resolve_cfo_wrap(stock, bb, acq)
        assert mine == theirs, f"probe {mine} != shipped {theirs} at dial {dial}"
        print(f"  dial {dial:+6.1f} Hz: acq reads {acq.cfo_hz:+8.2f}, "
              f"correct_k={ota.probe['correct_k']:+d}, chosen_k={ota.probe['chosen_k']:+d}, "
              f"resolver {mine:+8.2f}  (probe == shipped)")
        assert ota.probe["correct_k"] == round(dial / (2 * ota._cfo_capture_hz())), \
            "true-CFO bookkeeping wrong"

    # (b) the genie frame start is the one the shipped acquisition finds on a clean path
    ota.true_cfo_hz = 0.0
    _m, meta, n, noisy = make_frame(ota, None, SANITY_SNR_DB, 0.0, 1, 2, 3)
    _mf, info = ota.acquire(noisy, n)
    st = true_frame_start(ota, int(LEAD_SILENCE_S * AUDIO_FS))
    print(f"  genie frame start {st} vs shipped acquisition {info.frame_start} "
          f"(delta {info.frame_start - st} samples)")
    assert info.frame_start == st, "genie timing disagrees with a clean acquisition"

    # (c) the sanity gate
    rows = [run_frame(PRIMARY_SPREAD, OTA_M, None, SANITY_SNR_DB, 0.0,
                      1000 * i, 2000 * i + 7, 3000 * i + 13) for i in range(frames)]
    agg = aggregate("awgn", OTA_M, SANITY_SNR_DB, 0.0, rows)
    print(f"\nSANITY +{SANITY_SNR_DB:.0f} dB@4k awgn, {frames} frames: "
          + ", ".join(f"{a} {agg[a]}/{frames}" for a in ARMS)
          + f"; wrap_frac {agg['wrap_frac']:.2f}, "
          f"margin median {agg.get('margin_median', float('nan')):.2f}")
    for a in ARMS:
        assert agg[a] == frames, f"sanity gate FAILED on {a} — read nothing below"
    print("SANITY PASS")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--leg", default="margin", choices=("margin", "mech", "m"))
    ap.add_argument("--frames", type=int, default=32)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--dial", type=float, default=0.0)
    ap.add_argument("--snrs", default=None,
                    help="comma-separated SNR@4k grid, overriding the leg's default")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if args.selftest:
        selftest(args.frames)
        return
    if args.frames < 32:
        raise SystemExit("--frames must be >= 32 (CLAUDE.md: sweep, don't sample)")

    grid = (tuple(float(s) for s in args.snrs.split(",")) if args.snrs else None)
    if args.leg == "margin":
        tasks = [(PRIMARY_SPREAD, OTA_M, c, p, s, args.dial, args.frames, 10_000)
                 for c, p in CHANNELS.items() for s in (grid or MARGIN_SNRS)]
        key = "channel"
    elif args.leg == "mech":
        tasks = [(PRIMARY_SPREAD, OTA_M, c, p, s, args.dial, args.frames, 20_000)
                 for c, p in MECH_CHANNELS.items() for s in (grid or MECH_SNRS)]
        key = "channel"
    else:
        tasks = [(PRIMARY_SPREAD, m, "moderate", CHANNELS["moderate"], s, args.dial,
                  args.frames, 30_000)
                 for m in M_VALUES for s in (grid or MECH_SNRS)]
        key = "m"

    rows = sweep(tasks, args.jobs)
    rows.sort(key=lambda r: (str(r[key]), -r["snr4k_db"]))
    print(f"\nleg {args.leg}: R={PRIMARY_SPREAD}, {args.frames} frames/point, "
          f"dial {args.dial:+.0f} Hz, evidence class passband-sim")
    print_table(rows, key)
    out = Path(args.out or f"results/cfo_wrap_{args.leg}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=2))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
