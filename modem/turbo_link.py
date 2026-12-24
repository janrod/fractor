"""End-to-end fading turbo link: pilot-tracked, decision-directed turbo eq.

The culminating Phase 2 integration (docs/design.md §7 Phase 2.3–2.5): couples
the channel simulator, LDPC codec, interleaver, time-varying turbo equalizer,
and — the piece that makes fast fading work — **decision-directed channel
tracking**.

Pipeline
--------
TX: message -> LDPC encode -> interleave -> BPSK -> frame [preamble | (pilot |
    data-block) × … | pilot] -> channel (symbol-rate Watterson) -> AWGN.

RX (turbo):
  0. Initial channel: LS estimate at every pilot cluster, linear-interpolated to
     a per-symbol channel (bootstraps the loop over the whole frame — essential
     for fast fading, where a start-only preamble estimate would be stale by
     mid-frame).
  repeat:
    1. time-varying MMSE soft-IC equalize the whole frame (pilots supply perfect
       a priori, which sharpens the interference cancellation);
    2. deinterleave the data-symbol LLRs -> LDPC decode;
    3. **re-estimate the channel** from the *soft* symbols over the whole frame
       (every symbol is now a soft pilot -> a dense estimate that tracks fast
       fading far better than the sparse pilots alone);
    4. re-interleave the decoder extrinsic -> equalizer a priori.

The design choices behind this (recorded in docs/devlog.md): time-varying
equalizer via per-block filter redesign; statistics-agnostic *linear*
interpolation for the bootstrap (a Wiener interpolator using the known Gaussian
Doppler autocorrelation is the documented next refinement); decision-directed
soft-LS as the workhorse tracker.

Scope: runs at symbol rate (fs = symbol_rate), not through the RRC/oversampled
chain — an intentional simplification to validate the equalization + tracking
*algorithm* on fading multipath. This means results are quoted in Eb/N0 (or
Es/N0), not the "dB @ 4 kHz" convention, which needs fs ≥ 4 kHz; see
docs/archive/phase2_gate_memo.md for the relationship and the gap to PACTOR-4's
−20 dB @ 4 kHz figure.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .channel_est import estimate_channel_ls
from .robust_mode import despread_llr, spread
from .turbo_eq import equalize_time_varying
from .turbo_eq_fs import equalize_time_varying_fs
from .turbo_qam import FALLBACK_NOISE_FRACTION
import modem.decode_budget as decode_budget

__all__ = ["TurboLinkConfig", "TurboLink", "TurboLinkResult"]


def _wiener_smooth(obs: np.ndarray, doppler_hz: float, sample_rate: float) -> np.ndarray:
    """Wiener-filter a noisy tap time-series using the Gaussian Doppler PSD.

    Gain(f) = S_h(f)/(S_h(f)+N0) with S_h Gaussian of 2σ width ``doppler_hz``
    (the known Watterson Doppler spectrum) and N0 estimated from the out-of-band
    power (which is pure estimation noise). Passes the fade, rejects the noise.
    """
    obs = np.asarray(obs, dtype=complex)
    m = obs.shape[0]
    if m < 8 or doppler_hz <= 0:
        return obs
    S = np.fft.fft(obs)
    f = np.fft.fftfreq(m, d=1.0 / sample_rate)
    sig = doppler_hz / 2.0
    Ph = np.exp(-(f**2) / (2.0 * sig**2))  # Gaussian Doppler PSD shape
    oob = np.abs(f) > 3.0 * sig
    # |S_k|² is exponentially distributed for white noise, and the median of an
    # exponential is ln2 = 0.6931 of its MEAN — so the raw median under-states the
    # noise floor by 1/ln2 = 1.443x (1.59 dB) and the Wiener gain below passes more
    # estimation noise than the design intends. The median (not the mean) is kept
    # because it is robust to a single tap-domain outlier; the ln2 restores the scale.
    n0 = np.median(np.abs(S[oob]) ** 2) / np.log(2.0) if oob.sum() > 8 else 0.0
    psig = np.maximum(np.abs(S) ** 2 - n0, 0.0)
    gain = Ph * psig / (Ph * psig + n0 + 1e-12)
    return np.fft.ifft(S * gain)


@dataclass(frozen=True)
class TurboLinkConfig:
    """Frame + equalizer + tracking geometry.

    ``n_taps`` must cover the channel's delay spread in symbols; ``pilot_len``
    must exceed ``n_taps`` for a well-posed pilot LS (a few × is better). Pilot
    spacing (``data_block + pilot_len``) should stay within the Doppler
    coherence time so interpolation tracks.
    """

    n_taps: int = 8
    # Symbol (chip) rate of the stream, Hz. This link runs at symbol rate, so it is
    # also the sample rate. Every Doppler-dependent estimator below converts a
    # Doppler in Hz into symbols through it; leaving it hardcoded made those
    # estimators silently ignore any baud but 2400. Default preserves every
    # published result byte for byte. Flagged, not fixed here:
    # scripts/run_baud_sweep.py sweeps the baud without setting this field.
    symbol_rate: float = 2400.0
    half_window: int = 12
    pilot_len: int = 24
    data_block: int = 40
    preamble_len: int = 200
    n_turbo: int = 8
    eq_block: int = 8  # symbols per equalizer filter redesign
    pn_seed: int = 0xA5A5
    ridge: float = 1e-2  # regularizes the pilot LS
    spread_factor: int = 1  # direct-sequence chips per coded symbol (robust mode)
    spread_seed: int = 0x5EED
    # Decision-directed channel estimation. dd_window is the *half*-window (in
    # chips) of the soft-LS integration; size it to the coherence time (large on
    # slow paths — more coherent integration averages more noise, the key lever
    # at low per-chip SNR). None -> a conservative max(2*n_taps, 16).
    dd_window: int | None = None
    # Sparse denoising: after the LS estimate, zero taps below this fraction of
    # the peak tap magnitude. A physical N-ray channel is ~sparse in delay, so
    # this removes noise on the empty taps (0.0 disables).
    dd_tap_threshold: float = 0.0
    # Channel estimator: "dd" = fixed-window soft-LS (dd_window); "wiener" =
    # Doppler-matched Wiener smoother (optimal noise/tracking trade-off using the
    # known Gaussian Doppler PSD — best when Doppler > 0, needs doppler_hz).
    estimator: str = "dd"
    doppler_hz: float = 1.0  # expected Doppler spread (Hz) for the Wiener smoother
    # Basis-expansion (CE-BEM) fast-fading estimator (estimator="bem"): tracks
    # each active tap's trajectory in a Doppler-matched exponential basis over the
    # whole frame. bem_peaks/bem_dilate size the sparse delay support the sliding-
    # correlation PDP hands it; bem_ridge regularizes the joint LS.
    bem_peaks: int = 2       # strongest delay-profile peaks to keep as ray centres
    bem_dilate: int = 2      # ± taps around each peak (fractional-delay spread)
    bem_ridge: float = 1e-3  # ridge on the BEM coefficient LS
    # Beachhead bootstrap (docs/archive/fast_fading_analysis.md §6): if > 0, the channel
    # estimator is fed only the coded bits with |LLR| >= this threshold, hard-
    # promoted to pilots (the rest excluded), instead of all soft symbols. Grows
    # a trusted region outward from the pilots — attacks the fast-fading deep-SNR
    # bootstrap trap. 0 = classic soft decision-directed.
    beachhead_llr: float = 0.0
    # Adaptive tap selection (docs/bench_results/coherent_depth_ota.md). When True,
    # the effective tap count is chosen per frame from the pilot delay-power profile:
    # over-provisioning n_taps injects empty-tap estimation noise into the equalizer
    # (~2 dB loss measured on a near-flat real-RF channel). This keeps the causal PDP
    # prefix up to the last tap above auto_taps_threshold × peak power, so it matches a
    # near-flat channel (few taps) yet stays safe on real multipath (a long PDP keeps
    # its taps). n_taps is the *maximum*; off by default (identical to fixed n_taps).
    auto_taps: bool = False
    auto_taps_threshold: float = 0.1  # keep taps ≥ this fraction of the peak tap power
    auto_taps_min: int = 2   # floor on the effective tap count: RRC + fractional timing
    # always spill the peak into ≥2 taps, so a single physical tap still wants 2.
    # Tap LEAD of the channel estimate, in chips. The estimator fits lags
    # ``−tap_lead … n_taps−1−tap_lead`` instead of ``0 … n_taps−1``, so it can hold energy
    # arriving BEFORE the frame anchor — the centre-referenced span MIL-STD-188-110 and
    # STANAG 4285 use, which this modem shipped without. RECEIVER-ONLY and default 0 (= the
    # strictly causal fit, bit-identical output). See the sibling
    # ``modem.turbo_qam.QAMTurboConfig.tap_lead`` for the measurement that motivates it and
    # ``docs/reference/prd_tap_alignment_2026-09-22.md`` §2 option A for the gate. Moving
    # this default is a separate owner gate and has NOT been taken.
    tap_lead: int = 0

    def __post_init__(self):
        if self.data_block % self.spread_factor != 0:
            raise ValueError("data_block must be a multiple of spread_factor "
                             "(so each coded symbol's chips stay in one block)")
        if not 0 <= self.tap_lead < self.n_taps:
            raise ValueError(
                f"tap_lead {self.tap_lead} outside [0, n_taps={self.n_taps}): a lead of P "
                f"spends P of the span, so it cannot reach or exceed the tap count")
        if self.tap_lead:
            # The lead is implemented in the soft-LS estimator (`_dd_channel`) and the
            # pilot LS, and NOT in the Wiener / BEM / Kalman trackers or in `auto_taps`'
            # causal-prefix rule. Those would keep fitting lags 0…L−1 while the equalizer
            # read them as −P…L−1−P, which mis-equalizes silently rather than failing —
            # exactly the class of defect this repo has been bitten by. So: refuse, rather
            # than half-apply an indexing contract.
            if self.estimator != "dd":
                raise ValueError(
                    f"tap_lead is implemented for estimator='dd' only, not "
                    f"{self.estimator!r}: the other trackers index taps causally and would "
                    f"be read with a lead they were not fitted at")
            if self.auto_taps:
                raise ValueError(
                    "tap_lead and auto_taps are incompatible: auto_taps keeps the CAUSAL "
                    "prefix of the delay-power profile, which a led estimate's leading "
                    "taps are not")


@dataclass
class TurboLinkResult:
    message_bits: np.ndarray
    iterations: int
    converged: bool
    ber_history: list[float] = field(default_factory=list)
    # First-iteration coded-bit LLRs, straight off the equalizer and before any decoder
    # feedback -- the *channel* observation of this codeword. Chase combining sums these
    # across retransmissions (fec.harq.ChaseCombiner); combining later-iteration posteriors
    # instead would count the same parity checks twice. QAMTurboResult carries the same
    # field for the same reason (modem/turbo_qam.py); without it the station's ChaseRx sees
    # None and silently never combines. docs/reference/prd_turn_protocol.md M4.
    channel_llr: np.ndarray | None = None


class TurboLink:
    """Fading turbo link bound to an LDPC code, interleaver, and BP decoder.

    ``code``/``interleaver``/``decoder`` are duck-typed as in
    :func:`modem.turbo_eq.turbo_equalize_decode`.
    """

    def __init__(self, code, interleaver, decoder, config: TurboLinkConfig | None = None):
        self.code = code
        self.il = interleaver
        self.dec = decoder
        self.cfg = config or TurboLinkConfig()
        # Effective tap count used by every estimator; == cfg.n_taps unless auto_taps
        # picks a smaller support per frame (set in demodulate). Instance state so the
        # estimator helpers stay parameter-free; reset at the top of each demodulate.
        self._n_taps = self.cfg.n_taps

    # ------------------------------------------------------------------ #
    def _pn(self, count: int, offset: int, rng_seed: int | None = None) -> np.ndarray:
        rng = np.random.default_rng(self.cfg.pn_seed + offset)
        return (1 - 2 * rng.integers(0, 2, count)).astype(float)

    def build_frame(self, data_syms: np.ndarray):
        """Interleave BPSK data with a preamble and periodic pilot clusters.

        Returns ``(stream, known_mask, known_val, data_pos)``.
        """
        cfg = self.cfg
        stream: list[float] = []
        known: list[bool] = []
        kval: list[float] = []
        dpos: list[int] = []
        off = 0

        pre = self._pn(cfg.preamble_len, off)
        off += 1
        stream += pre.tolist()
        known += [True] * cfg.preamble_len
        kval += pre.tolist()

        i = 0
        while i < len(data_syms):
            pil = self._pn(cfg.pilot_len, off)
            off += 1
            stream += pil.tolist()
            known += [True] * cfg.pilot_len
            kval += pil.tolist()
            for s in data_syms[i : i + cfg.data_block]:
                dpos.append(len(stream))
                stream.append(float(s))
                known.append(False)
                kval.append(0.0)
            i += cfg.data_block

        pil = self._pn(cfg.pilot_len, off)
        stream += pil.tolist()
        known += [True] * cfg.pilot_len
        kval += pil.tolist()

        return (
            np.array(stream, dtype=complex),
            np.array(known, dtype=bool),
            np.array(kval, dtype=float),
            np.array(dpos, dtype=int),
        )

    def modulate(self, message: np.ndarray):
        """message -> (transmit stream, frame metadata).

        With ``spread_factor > 1`` each coded BPSK symbol is direct-sequence
        spread to R chips before framing; the frame (and channel/equalizer) then
        operate on chips, and the receiver despreads chip LLRs back to coded-bit
        LLRs (robust low-SNR mode — docs/archive/robust_mode_analysis.md).
        """
        ci = self.il.interleave(self.code.encode(message))
        data_syms = 1.0 - 2.0 * ci.astype(np.float64)
        R = self.cfg.spread_factor
        if R > 1:
            data_syms = spread(data_syms, R, self.cfg.spread_seed)
        stream, known, kval, dpos = self.build_frame(data_syms)
        return stream, {"known": known, "kval": kval, "data_pos": dpos, "n": len(stream)}

    # ------------------------------------------------------------------ #
    def _select_taps(self, y, known_val, known_mask):
        """Effective tap count from the pilot delay-power profile (adaptive taps).

        Estimate the channel at each pilot cluster with the full ``cfg.n_taps``, average
        the per-tap power across clusters, and keep the *causal prefix* up to the last
        tap whose power exceeds ``auto_taps_threshold × peak``. Over-provisioning taps
        injects empty-tap estimation noise into the equalizer (~2 dB loss on a near-flat
        channel — docs/bench_results/coherent_depth_ota.md); this matches the estimator
        to the actual delay spread while a genuine multipath PDP keeps all its taps.
        """
        cfg = self.cfg
        idx = np.where(known_mask)[0]
        runs = np.split(idx, np.where(np.diff(idx) != 1)[0] + 1)
        # The run-length test is the estimator's real requirement, 2L-1, not the stale
        # `cfg.n_taps + 2` heuristic (see `_min_run_for` and the sibling
        # `QAMTurboLink._interp_channel`). Under the weak test every pilot cluster inside
        # L ∈ [ceil((pilot_len+2)/2), pilot_len-2] passed the gate, failed to solve, and
        # `estimate_channel_ls` returned NaN — so the averaged PDP was NaN, `pdp >= thr`
        # was false everywhere, and a real ray was silently discarded. That made the
        # selector NON-MONOTONIC in n_taps: at pilot_len 24 on a 2-ray channel, asking for
        # 13-21 taps returned 2 while asking for 9 returned 9. Explicit loop rather than a
        # comprehension so a non-finite snapshot can be dropped before the average.
        need = self._min_run_for(cfg.n_taps)
        snaps = []
        for run in runs:
            if len(run) < need:
                continue
            # No `lead=` here on purpose: `auto_taps` and `tap_lead` are mutually
            # exclusive (`TurboLinkConfig.__post_init__`), so this path is always causal.
            h = estimate_channel_ls(y[run], known_val[run], cfg.n_taps, ridge=cfg.ridge)
            if not np.all(np.isfinite(h)):
                continue
            snaps.append(h)
        if not snaps:
            return cfg.n_taps
        pdp = np.mean(np.abs(np.asarray(snaps)) ** 2, axis=0)  # (n_taps,)
        # Noise floor from the high-delay tail (empty when n_taps over-provisions the
        # delay spread — the case this feature targets). A tap is a real ray only if it
        # clears BOTH a fraction of the peak AND several × the noise floor, so at low SNR
        # the rising per-tap noise can't masquerade as taps. Floored at auto_taps_min.
        tail = pdp[max(1, cfg.n_taps // 2):]
        nf = float(np.median(tail)) if tail.size else 0.0
        thr = max(cfg.auto_taps_threshold * pdp.max(), 4.0 * nf)
        significant = np.where(pdp >= thr)[0]
        L = int(significant.max()) + 1 if significant.size else 1
        return min(cfg.n_taps, max(cfg.auto_taps_min, L))

    def _interp_channel(self, y, known_val, known_mask, n):
        """LS at each pilot cluster, linearly interpolated to per-symbol taps.

        The length test is the estimator's actual requirement, ``2L - 1``, and it has to
        be: an earlier version asked for ``L + 2``, which is weaker for every ``L > 3``.
        A pilot run then passed the test, failed to solve, and ``estimate_channel_ls``
        returned NaN — which ``np.interp`` spread across the whole frame, so the receiver
        produced noise. Measured: 96.7% of ``hser`` non-finite and the frame lost, on a
        clean channel at any SNR, for every ``n_taps`` in [13, 22] at ``pilot_len=24``.
        Mirrors :meth:`modem.turbo_qam.QAMTurboLink._interp_channel`.
        """
        cfg = self.cfg
        idx = np.where(known_mask)[0]
        runs = np.split(idx, np.where(np.diff(idx) != 1)[0] + 1)
        need = self._min_run_for(self._n_taps)
        centres, snaps = [], []
        for run in runs:
            if len(run) < need:
                continue
            h = estimate_channel_ls(y[run], known_val[run], self._n_taps, ridge=cfg.ridge,
                                     lead=cfg.tap_lead)
            # Belt and braces: a snapshot that came back non-finite must never reach the
            # interpolator, where one NaN poisons every symbol of the frame.
            if not np.all(np.isfinite(h)):
                continue
            centres.append(run.mean())
            snaps.append(h)
        if not snaps:
            raise ValueError(
                f"no training run is long enough to estimate {self._n_taps} taps: needs "
                f"{need} known symbols in a row, longest run is "
                f"{max((len(r) for r in runs), default=0)}. Raise preamble_len/pilot_len "
                f"or lower n_taps — silently estimating fewer taps would misreport the "
                f"channel.")
        # A single surviving cluster is degenerate but well defined: `np.interp` then
        # returns that snapshot at every symbol, i.e. a constant channel over the frame.
        # It is the geometry `scripts/run_turbo_robust_acq_validation.py:61` (n_taps=24,
        # pilot_len=24) runs on — the preamble cluster alone — so it is admitted rather
        # than raised on, and `test_every_scripts_turbo_link_geometry_can_estimate_its_taps`
        # is where that site is recorded.
        centres = np.array(centres)
        snaps = np.array(snaps)
        hser = np.zeros((n, self._n_taps), dtype=complex)
        xs = np.arange(n)
        for l in range(self._n_taps):
            hser[:, l] = np.interp(xs, centres, snaps[:, l].real) + 1j * np.interp(
                xs, centres, snaps[:, l].imag
            )
        return hser

    def _dd_channel(self, y, xbar, n):
        """Decision-directed per-block weighted soft-LS channel estimate.

        The integration half-window (``dd_window``) should match the coherence
        time: large on slow paths, so many chips are averaged — the dominant
        lever for estimating the channel at low per-chip SNR. Sparse
        tap-thresholding then removes noise on the (physically empty) delay taps.

        Fits lags ``−P … L−1−P`` for ``P = cfg.tap_lead``; ``P = 0`` (the default) makes
        ``range(-0, L-0)`` exactly ``range(L)``, i.e. the strictly causal fit every
        published result was measured with. The equalizer must be handed the same lead
        (``equalize_time_varying(tap_lead=)``) or the estimate is mis-indexed silently.
        """
        cfg = self.cfg
        L = self._n_taps
        P = cfg.tap_lead  # tap lead in chips; 0 = the causal default, identical output
        bwin = cfg.dd_window if cfg.dd_window is not None else max(2 * L, 16)
        thr = cfg.dd_tap_threshold
        hser = np.zeros((n, L), dtype=complex)
        for bs in range(0, n, bwin):
            centre = min(bs + bwin // 2, n - 1)
            # ``hi`` stops P short of the end: a led row reads xbar[row + P], one chip per
            # lead into the future. ``lo`` already clears the most positive lag L−1−P.
            lo, hi = max(L, centre - bwin), min(n - P, centre + bwin)
            rows = np.arange(lo, hi)
            if rows.size < L:
                hser[bs : min(bs + bwin, n)] = hser[max(0, bs - 1)]
                continue
            A = np.stack([xbar[rows - l] for l in range(-P, L - P)], axis=1)
            w = np.abs(xbar[rows]) + 1e-3  # weight by soft-symbol reliability
            h = np.linalg.lstsq(A * w[:, None], y[rows] * w, rcond=None)[0]
            if thr > 0.0:  # sparse denoising: keep only significant delay taps
                h = np.where(np.abs(h) >= thr * np.max(np.abs(h)), h, 0.0)
            hser[bs : min(bs + bwin, n)] = h[None, :]
        return hser

    def _kalman_channel(self, y, xbar, n):
        """Causal (forward-backward) joint-Kalman tap tracker for fast fading.

        BEM fits the whole frame's basis coefficients at once, so it needs the
        frame's symbols reliable *together* — the reason the decision-directed
        loop cannot bootstrap on flutter at deep SNR (docs/archive/fast_fading_analysis.md
        §4-5). A Kalman filter instead grows the estimate *causally*: it models
        each active tap as a Gauss-Markov (AR-1) process matched to the Doppler
        (``a = exp(-2(πσ_f/R_chip)²)``, the lag-1 correlation of the Gaussian
        Doppler spectrum), predicts it forward, and corrects with each chip. The
        crucial ingredient for the turbo loop is **reliability-weighted
        measurement noise**: known pilots (|xbar|≈1) get tight measurements and
        drive a hard lock; unreliable soft data (|xbar|≪1) inflates the
        measurement variance so a wrong decision cannot corrupt the track. The
        lock therefore propagates outward from the pilots — exactly what a
        whole-frame fit cannot do. A backward pass is averaged in for smoothing.

        Joint over the ``_bem_support`` active taps: state h (m,), covariance
        P (m×m); measurement y[t] = H·h + v with H = [xbar[t-l]]_{l∈support}.
        """
        cfg = self.cfg
        L = self._n_taps
        cols = self._bem_support(y, xbar, n, L)
        m = len(cols)
        fd = max(cfg.doppler_hz, 0.1)
        a = float(np.exp(-2.0 * (np.pi * (fd / 2.0) / cfg.symbol_rate) ** 2))  # AR-1 coeff
        # Stationary per-tap power from a robust whole-frame estimate of the peak.
        ppow = max(float(np.mean(np.abs(y) ** 2)) / max(m, 1), 1e-3)
        Q = (1.0 - a * a) * ppow
        R0 = max(self._noise, 1e-6) if hasattr(self, "_noise") else 0.1
        # Precompute the regressor matrix X[t, j] = xbar[t - cols[j]] and the
        # per-chip measurement-noise inflation once (the recursion stays per-chip,
        # but all array indexing is hoisted out of the loop).
        X = np.stack(
            [np.concatenate([np.zeros(l, dtype=complex), xbar])[:n] for l in cols],
            axis=1,
        )  # (n, m)
        rinfl = R0 + ppow * np.mean(1.0 - np.clip(np.abs(X), 0.0, 1.0) ** 2, axis=1)
        Im = np.eye(m)
        QI = Q * Im
        a2 = a * a

        def sweep(order):
            h = np.zeros(m, dtype=complex)
            P = Im * ppow
            H = np.zeros((n, m), dtype=complex)
            for t in order:
                h = a * h
                P = a2 * P + QI  # predict
                Hrow = X[t]
                PHc = P @ Hrow.conj()
                S = float(np.real(Hrow @ PHc)) + rinfl[t]
                K = PHc / S
                h = h + K * (y[t] - Hrow @ h)
                P = P - np.outer(K, Hrow @ P)
                H[t] = h
            return H

        Hf = sweep(range(L, n))
        Hb = sweep(range(n - 1, L - 1, -1))
        Hc = 0.5 * (Hf + Hb)
        hser = np.zeros((n, L), dtype=complex)
        for j, l in enumerate(cols):
            hser[:, l] = Hc[:, j]
        return hser

    def _bem_support(self, y, xbar, n, L):
        """Active delay taps via a fading-robust sliding-correlation PDP.

        A coherent correlation of ``y`` with ``xbar`` at each lag *cancels* for a
        fading tap (the gain averages to zero over many fades), so instead we
        correlate coherently only within sub-coherence windows (gain ~ constant →
        the sum builds up ∝ window length for an active tap) and combine the
        window powers non-coherently (immune to the fade sign). The delay-power
        profile then peaks at the physical rays; we keep the ``bem_peaks``
        strongest, dilated by ±``bem_dilate`` to catch fractional-delay energy.
        This is what makes the fast-fading channel *sparse* enough for the BEM
        below to be well-posed at deep per-chip SNR.
        """
        cfg = self.cfg
        w = max(8, int(round(0.5 * cfg.symbol_rate / max(cfg.doppler_hz, 0.1))))
        w = min(w, max(8, n // 8))
        nb = n // w
        if nb < 2:
            return np.arange(L)
        P = np.zeros(L)
        yv = y[: nb * w]
        for l in range(L):
            xl = np.concatenate([np.zeros(l, dtype=complex), xbar])[:n][: nb * w]
            cw = (yv * np.conj(xl)).reshape(nb, w).sum(axis=1)
            P[l] = np.mean(np.abs(cw) ** 2)
        P = np.maximum(P - np.median(P), 0.0)
        peaks = np.argsort(P)[::-1][: cfg.bem_peaks]
        supp = set()
        for k in peaks:
            for d in range(-cfg.bem_dilate, cfg.bem_dilate + 1):
                if 0 <= k + d < L:
                    supp.add(int(k + d))
        return np.array(sorted(supp)) if supp else np.arange(L)

    def _bem_channel(self, y, xbar, n):
        """Basis-expansion (CE-BEM) channel estimate for fast fading.

        The fixed-window / Wiener estimators average the fade; at flutter the tap
        moves *within* any coherence-sized window, so a constant-per-window model
        is biased no matter the SNR. The basis-expansion model instead writes each
        active tap's whole-frame trajectory as a small set of complex exponentials
        spanning the known Doppler band (``doppler_hz``):

            h[t, l] = Σ_q c[l, q] · exp(j2π f_q t / R_chip),   f_q ∈ [−f_d, f_d]

        and jointly least-squares-fits the coefficients ``c`` over the *entire*
        frame. This integrates every chip coherently (beating the noise) while
        representing the motion (no block bias) — the right tool for tracking a
        fast fade at deep per-chip SNR. It is only well-posed on the sparse
        support (a handful of active taps × ~2·f_d·T+1 coeffs), which
        :meth:`_bem_support` supplies. See docs/archive/fast_fading_analysis.md.
        """
        cfg = self.cfg
        L = self._n_taps
        cols = self._bem_support(y, xbar, n, L)  # sparse support, detected once
        fd = max(cfg.doppler_hz, 0.1)
        xl = {l: np.concatenate([np.zeros(l, dtype=complex), xbar])[:n] for l in cols}

        # Segment the frame into ~2-coherence blocks so the per-block basis order
        # Q stays small (a whole-frame basis over a long spread frame is both slow
        # and ill-conditioned). Each block gets its own low-order Doppler basis.
        coh = max(16, int(round(cfg.symbol_rate / fd)))
        seg = min(n, max(2 * coh, 4 * L))
        hser = np.zeros((n, L), dtype=complex)
        for bs in range(0, n, seg):
            be = min(bs + seg, n)
            m = be - bs
            if m < 2 * L:  # too short to fit; hold the previous block
                hser[bs:be] = hser[max(0, bs - 1)]
                continue
            Q = 2 * int(np.ceil(m * fd / cfg.symbol_rate)) + 3
            f = np.linspace(-fd, fd, Q)
            tb = np.arange(m)
            B = np.exp(2j * np.pi * np.outer(tb, f) / cfg.symbol_rate)  # (m, Q)
            D = np.concatenate([B * xl[l][bs:be, None] for l in cols], axis=1)
            gram = D.conj().T @ D + cfg.bem_ridge * np.eye(D.shape[1])
            c = np.linalg.solve(gram, D.conj().T @ y[bs:be]).reshape(len(cols), Q)
            for j, l in enumerate(cols):
                hser[bs:be, l] = B @ c[j]
        return hser

    def _wiener_channel(self, y, xbar, n):
        """Doppler-matched Wiener-smoothed channel estimate.

        (1) Fine-grid, short-window soft-LS gives *time-resolved but noisy* tap
        observations. (2) Each tap's time-series is Wiener-filtered with a gain
        matched to the known Gaussian Doppler PSD (`doppler_hz`): it passes the
        fade dynamics (|f| ≲ Doppler) and rejects the out-of-band estimation
        noise — i.e. it integrates exactly as long as the channel stays coherent,
        no longer. This is the principled generalisation of the fixed window:
        automatically near-optimal at every Doppler (design.md's Kalman-tracking
        open question, in Wiener form).
        """
        cfg = self.cfg
        L = self._n_taps
        half = max(2 * L, 30)
        step = max(L, 8)
        centres = np.arange(half, max(half + 1, n - half), step)
        H = np.zeros((centres.size, L), dtype=complex)
        for i, c in enumerate(centres):
            rows = np.arange(c - half, c + half)
            A = np.stack([xbar[rows - l] for l in range(L)], axis=1)
            w = np.abs(xbar[rows]) + 1e-3
            H[i] = np.linalg.lstsq(A * w[:, None], y[rows] * w, rcond=None)[0]

        grid_sr = cfg.symbol_rate / step  # chip rate / grid step = grid sample rate (Hz)
        for l in range(L):
            H[:, l] = _wiener_smooth(H[:, l], cfg.doppler_hz, grid_sr)
        if cfg.dd_tap_threshold > 0.0:
            pk = np.max(np.abs(H), axis=1, keepdims=True)
            H = np.where(np.abs(H) >= cfg.dd_tap_threshold * pk, H, 0.0)

        hser = np.zeros((n, L), dtype=complex)
        xs = np.arange(n)
        for l in range(L):
            hser[:, l] = np.interp(xs, centres, H[:, l].real) + 1j * np.interp(
                xs, centres, H[:, l].imag
            )
        return hser

    def demodulate(
        self, y: np.ndarray, meta: dict, noise_var: float | None = None,
        true_message=None,
    ) -> TurboLinkResult:
        cfg = self.cfg
        y = np.asarray(y, dtype=complex)
        known, kval, dpos = meta["known"], meta["kval"], meta["data_pos"]
        n = meta["n"]
        self._n_taps = cfg.n_taps
        if cfg.auto_taps:
            self._n_taps = self._select_taps(y, kval.astype(complex), known)
        if noise_var is None:
            noise_var = self._estimate_noise(y, known, kval)
        self._noise = noise_var  # exposed to the Kalman tracker for R0

        R = cfg.spread_factor
        seed = cfg.spread_seed
        hser = self._interp_channel(y, kval.astype(complex), known, n)
        la_data_chips = np.zeros(dpos.size)  # a priori on data *chips*
        res = TurboLinkResult(np.zeros(self.code.k, dtype=int), 0, False)

        for it in range(1, cfg.n_turbo + 1):
            if not decode_budget.spend(dpos.size):
                break   # SP-3: the window's budget is spent; this frame fails and is Chase-held
            la_stream = np.where(known, 30.0 * np.sign(kval + 1e-9), 0.0)
            la_stream[dpos] = la_data_chips
            le = equalize_time_varying(
                y, hser, noise_var, la_stream, half_window=cfg.half_window,
                block=cfg.eq_block, tap_lead=cfg.tap_lead,
            )
            # Despread chip LLRs -> coded-symbol LLRs (coherent combining).
            le_data = le[dpos]
            le_coded = despread_llr(le_data, R, seed) if R > 1 else le_data
            la_dec = self.il.deinterleave(le_coded)
            if it == 1:
                # Before any decoder feedback: this is the channel's own view of the
                # codeword, and the only thing safe to sum across retransmissions.
                res.channel_llr = np.array(la_dec, dtype=float)
            out = self.dec.decode(la_dec)
            res.message_bits = np.asarray(self.code.message_bits(out.bits)).astype(int)
            res.iterations = it
            res.converged = bool(out.success)
            if true_message is not None:
                res.ber_history.append(float(np.mean(res.message_bits != true_message)))
            if out.success:
                break
            # Decoder extrinsic -> coded-symbol a priori -> spread to chip a priori.
            la_coded = self.il.interleave(out.llr - la_dec)
            la_data_chips = spread(la_coded, R, seed) if R > 1 else la_coded
            xbar = self._soft_symbols(out.llr, known, kval, dpos)
            hser = self._refine_channel(y, xbar, n)
        return res

    def demodulate_fs(
        self, y0: np.ndarray, y1: np.ndarray, meta: dict,
        noise_var: float | None = None, true_message=None,
    ) -> TurboLinkResult:
        """Fractionally-spaced (T/2) counterpart of :meth:`demodulate` — receiver only.

        Identical frame, code, spreading, pilots, decoder and turbo schedule; the *only*
        change is the equalizer front end. ``y0`` is the matched-filter output sampled at the
        recovered symbol centre and ``y1`` a half-symbol earlier (both causal in x[n]); each
        is an ordinary symbol-rate stream through its own polyphase channel, so the existing
        pilot-LS and decision-directed estimators run per branch and
        :func:`modem.turbo_eq_fs.equalize_time_varying_fs` — signature-compatible with the
        symbol-spaced :func:`~modem.turbo_eq.equalize_time_varying`, LLR return included —
        equalizes them jointly.

        Why it matters here rather than only on the QAM ladder: a symbol-spaced equalizer has
        a *fractional-delay resonance*. A two-path channel whose second path lands near a
        half-symbol delay digs a spectral null the symbol-rate observation cannot invert,
        which is not an exotic case on HF — it is where an arbitrary ionospheric delay lands
        half the time. Sampling two phases per symbol restores the excess bandwidth the
        symbol-rate sampler aliases away, so the joint equalizer is flat across fractional
        delay (Gitlin–Weinstein; the MIL-STD-188-110B / STANAG-4285 baseline, and why
        PACTOR-4 and STANAG 4539 are fractionally spaced). Measured on real sound-card
        recordings with a half-symbol echo injected, the symbol-spaced receiver delivered
        0/24 and T/2 delivered 22/24 (docs/bench_results/soundcard_frac_spaced.md).

        **The transmitter is untouched**, so a station running this and one running
        :meth:`demodulate` emit a bit-identical stream and interoperate — the same property
        that let the wide equalizer geometry ship
        (``test_taps_and_window_are_receiver_only``). Cost: one extra branch through the
        channel estimate and the equalizer.
        """
        cfg = self.cfg
        y0 = np.asarray(y0, dtype=complex)
        y1 = np.asarray(y1, dtype=complex)
        if y0.shape != y1.shape:
            raise ValueError(f"branch length mismatch: {y0.shape} vs {y1.shape}")
        known, kval, dpos = meta["known"], meta["kval"], meta["data_pos"]
        n = meta["n"]
        # ONE tap count for both branches: equalize_time_varying_fs stacks the per-branch
        # channels into a single filter, so they must share a support length.
        self._n_taps = cfg.n_taps
        if cfg.auto_taps:
            self._n_taps = self._select_taps(y0, kval.astype(complex), known)
        if noise_var is None:
            # Both phases see the same noise power; averaging halves the estimator variance.
            noise_var = 0.5 * (self._estimate_noise(y0, known, kval)
                               + self._estimate_noise(y1, known, kval))
        self._noise = noise_var

        R = cfg.spread_factor
        seed = cfg.spread_seed
        kvalc = kval.astype(complex)
        hser0 = self._interp_channel(y0, kvalc, known, n)
        hser1 = self._interp_channel(y1, kvalc, known, n)
        la_data_chips = np.zeros(dpos.size)
        res = TurboLinkResult(np.zeros(self.code.k, dtype=int), 0, False)

        for it in range(1, cfg.n_turbo + 1):
            if not decode_budget.spend(dpos.size):
                break   # SP-3: the window's budget is spent; this frame fails and is Chase-held
            la_stream = np.where(known, 30.0 * np.sign(kval + 1e-9), 0.0)
            la_stream[dpos] = la_data_chips
            le = equalize_time_varying_fs(
                [y0, y1], [hser0, hser1], noise_var, la_stream,
                half_window=cfg.half_window, block=cfg.eq_block, tap_lead=cfg.tap_lead,
            )
            le_data = le[dpos]
            le_coded = despread_llr(le_data, R, seed) if R > 1 else le_data
            la_dec = self.il.deinterleave(le_coded)
            if it == 1:
                res.channel_llr = np.array(la_dec, dtype=float)
            out = self.dec.decode(la_dec)
            res.message_bits = np.asarray(self.code.message_bits(out.bits)).astype(int)
            res.iterations = it
            res.converged = bool(out.success)
            if true_message is not None:
                res.ber_history.append(float(np.mean(res.message_bits != true_message)))
            if out.success:
                break
            la_coded = self.il.interleave(out.llr - la_dec)
            la_data_chips = spread(la_coded, R, seed) if R > 1 else la_coded
            xbar = self._soft_symbols(out.llr, known, kval, dpos)
            hser0 = self._refine_channel(y0, xbar, n)
            hser1 = self._refine_channel(y1, xbar, n)
        return res

    def snapshot_period_symbols(self, meta) -> float:
        """The time between this frame's channel snapshots as the Doppler tracker must read them, in symbols: the
        frame's length over the pilot clusters :meth:`channel_snapshots` can estimate.

        The tracker stacks a burst's frames and lags them as if every snapshot were one period apart, across frame
        joins too, and a burst's frames sit back to back. The mean gap between cluster centres (what
        :meth:`channel_snapshots` returns, right within one frame) is not that period where the clusters are
        irregular: rung 0's gaps run 18-138 symbols and read the Doppler 8% low, B1's 5.8% low on the chain
        (`docs/bench_results/b1_stepA_doppler_spacing_2026-12-11.md`)."""
        known = np.asarray(meta["known"])
        idx = np.where(known)[0]
        runs = np.split(idx, np.where(np.diff(idx) != 1)[0] + 1)
        n = sum(1 for r in runs if len(r) >= self._min_run_for(self._n_taps))
        return float(known.size) / n if n else 0.0

    def channel_snapshots(self, y: np.ndarray, meta: dict):
        """Per-pilot-cluster channel tap estimates and their spacing (in symbols).

        Mirrors :meth:`modem.turbo_qam.QAMTurboLink.channel_snapshots` so the deployed BPSK
        link can also feed :class:`modem.doppler.DopplerTracker`. Returns ``(snaps,
        dt_symbols)`` with ``snaps`` shape ``(K, n_taps)``; ``dt_s = dt_symbols / baud``.
        """
        known, kval = meta["known"], meta["kval"]
        y = np.asarray(y, dtype=complex)
        kvalc = np.asarray(kval).astype(complex)
        idx = np.where(known)[0]
        runs = np.split(idx, np.where(np.diff(idx) != 1)[0] + 1)
        # The run-length test is the estimator's real requirement, 2L-1, not the stale
        # `self._n_taps + 2` heuristic — the two disagree for every L > 3, and this BPSK path
        # was left on the weak one after its QAM sibling (`QAMTurboLink.channel_snapshots`) was
        # fixed to `_min_run_for`/2L-1. The weak test is wrong in BOTH directions: at the
        # deployed L=2 it demands 4 pilots where the LS solve needs only 3 (2·2−1), silently
        # dropping usable clusters and thinning the Doppler feed; at widened taps (L>3) it
        # ADMITS underdetermined runs, wasting an LS solve that `estimate_channel_ls` returns
        # NaN for. The isfinite guard below already stops a NaN row reaching the Doppler
        # estimator, so this is correctness+efficiency, not a safety hole.
        need = self._min_run_for(self._n_taps)
        centres, snaps = [], []
        for run in runs:
            if len(run) < need:
                continue
            h = estimate_channel_ls(y[run], kvalc[run], self._n_taps, ridge=self.cfg.ridge,
                                     lead=self.cfg.tap_lead)
            if not np.all(np.isfinite(h)):
                continue
            centres.append(run.mean())
            snaps.append(h)
        if len(snaps) < 2:
            raise ValueError("not enough pilot clusters for channel snapshots")
        centres = np.asarray(centres)
        return np.asarray(snaps), float(np.mean(np.diff(centres)))

    @staticmethod
    def _min_run_for(n_taps: int) -> int:
        """Shortest training run an ``L``-tap LS channel fit is determined on.

        A run of length ``m`` yields ``m - L + 1`` equations in ``L`` unknowns, so least
        squares needs ``m >= 2L - 1``. Anything shorter is underdetermined and
        :func:`estimate_channel_ls` returns NaN. Mirrors
        :meth:`modem.turbo_qam.QAMTurboLink._min_run_for`.
        """
        return 2 * n_taps - 1

    def _soft_symbols(self, dec_llr, known, kval, dpos) -> np.ndarray:
        """Decoder output -> the soft symbol stream the channel estimator re-fits against.

        Two modes, per ``beachhead_llr`` (docs/archive/fast_fading_analysis.md §6): the deep-SNR /
        fast-fading bootstrap fails when *soft* decisions feed the estimator — mediocre
        symbols bias it and confident-wrong ones poison it. BEACHHEAD therefore trusts only
        the coded bits the decoder is confident about (``|LLR| >= beachhead_llr``), promotes
        them to *hard* pilots and EXCLUDES the rest (weight 0), so the trusted region grows
        outward from the pilots as the CSI firms up. Classic soft decision-directed (0.0)
        makes every symbol a soft pilot — the workhorse on slow/stable paths, where the
        bootstrap is not the barrier.
        """
        cfg = self.cfg
        coded_llr = self.il.interleave(dec_llr)
        if cfg.beachhead_llr > 0.0:
            trusted = np.abs(coded_llr) >= cfg.beachhead_llr
            data_syms = np.where(trusted, np.sign(coded_llr), 0.0)
        else:
            data_syms = np.tanh(np.clip(coded_llr, -30, 30) / 2.0)
        R, seed = cfg.spread_factor, cfg.spread_seed
        soft_chips = spread(data_syms, R, seed) if R > 1 else data_syms
        xbar = np.where(known, kval, 0.0).astype(complex)
        xbar[dpos] = soft_chips
        return xbar

    def _refine_channel(self, y, xbar, n) -> np.ndarray:
        """Re-estimate the channel of ONE received branch from the soft symbols.

        Branch-local by construction, which is what lets the fractionally-spaced receiver
        reuse it verbatim: each polyphase phase is an ordinary symbol-rate stream through
        its own channel, so T/2 estimation is this same estimator run per branch rather
        than a new one (:meth:`demodulate_fs`).
        """
        est = self.cfg.estimator
        if est == "kalman":
            return self._kalman_channel(y, xbar, n)
        if est == "bem":
            return self._bem_channel(y, xbar, n)
        if est == "wiener":
            return self._wiener_channel(y, xbar, n)
        return self._dd_channel(y, xbar, n)

    @staticmethod
    def _estimate_noise(y, known, kval):
        """Last-resort noise variance when no caller supplied one.

        NOT an estimator: it hardwires ``FALLBACK_NOISE_FRACTION`` (the QAM sibling's
        constant — one home for one number), i.e. a fixed 10 dB symbol-rate SNR, and is
        right only where the path happens to sit there. Measured against the value derived
        from the receiver's own measured SNR (rung 0, ccir_good): −6.9 dB at SNR@4k 0 dB,
        −1.2 dB at 8 dB, +6.3 dB at 16 dB, +14.2 dB at 24 dB. The r1/2 LDPC absorbs an LLR
        scale error that large; a higher-rate code would not. ``OTALink.receive_burst``
        now derives the variance from ``info.snr4k_db`` and this runs only when there was
        no measurable keying gap (P2 2.10(b)).
        """
        return float(np.mean(np.abs(y) ** 2)) * FALLBACK_NOISE_FRACTION
