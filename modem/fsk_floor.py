"""Non-coherent narrowband FSK floor mode — the deep-SNR waveform.

Why this exists (the PHY rethink, docs/archive/floor_mode_rethink.md). The coherent
single-carrier turbo PHY (`modem/turbo_link.py`) is the project's mid-rate
workhorse and reaches −20 dB @ 4 kHz on *stable* paths. But on fast fading
(flutter) at deep SNR it hits a hard **CSI-bootstrap wall**
(docs/archive/fast_fading_analysis.md §9): every way to decode the first symbols needs a
channel estimate over the 8.8 ms ISI, and pilot-only CSI is a razor's width too
poor — there is no coherent foothold. The live flutter floor stalls at ~−6 dB.

Non-coherent FSK sidesteps that wall entirely. It is **energy detection per
tone** — it needs *no channel estimate*, so the fading just scales tone energy
and the delay spread just colours the tone slightly; neither breaks detection.
This is exactly how weak-signal HF actually reaches deep SNR (WSPR −28 dB, JT65
−24 dB, FT8 −21 dB, all non-coherent M-FSK). Measured here (BFSK + the project's
LDPC, `scripts/run_floor_mode_validation.py`): floor ≈ −20 dB @ 4 kHz on AWGN,
≈ −18 dB on a stable path, and — the point — **≈ −16 to −17 dB on 10 Hz flutter,
~10 dB better than the coherent turbo's −6 dB there**. Flutter stops being
special: the stable and flutter floors are within a couple dB, where the coherent
loop lost ~13 dB to flutter.

Design. Orthogonal FSK at a low baud (so the per-symbol energy integration gives
the processing gain a floor mode needs). Non-coherent square-law demod → per-bit
soft LLRs → the existing LDPC. On a *fading* channel the diversity that carries
the deep floor comes from **coding + interleaving across independent fades**, not
from the tone spacing: in BFSK energy detection the wrong bin holds only noise, so
widening the tone spacing decorrelates the two hypotheses' fades but adds *no*
per-bit diversity (a subtlety confirmed in review — see docs/archive/floor_mode_rethink.md
§review). Time diversity is free on fast fading (10 Hz flutter time-decorrelates
the 83 ms symbols); on a *static* multipath channel the tones are frozen for the
whole frame (a non-ergodic outage channel), which is what per-symbol frequency
*hopping* fixes. Only orthogonality constrains the spacing (≥ 1/T ≈ baud); the
default keeps the two tones inside a ~3 kHz SSB channel.

Baud trades processing gain (lower helps on AWGN) against **Doppler smearing** —
over a dwell T, Gaussian Doppler (2σ = Doppler) leaks tone energy out of the bin
(≈ −1.8 dB at 83 ms / baud 12 for 10 Hz; the smear-optimal point is T·(2σ) ≈ 0.2,
i.e. baud ≈ 24) — and against tone-transition ISI at long delay spread. ≈ 12 baud
is a good floor point for 10 Hz flutter; a genuinely lower floor at *useful*
throughput wants baud ≈ 24 + M-ary + a lower-rate code (docs/archive/floor_mode_rethink.md).

Scope: an oversampled real-tone modem (works at ``fs`` ≥ a few kHz), quoted
directly in "dB @ 4 kHz". BFSK is implemented and validated to −20 dB @ 4 kHz on
10 Hz flutter (with R=4 interleaved repetition, ~1.5 info bps). M-ary is the
natural throughput extension (BICM, done at *fixed* bps) and is a parameter hook.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["NoncoherentFSK"]

REF_BW = 4000.0  # the "dB @ 4 kHz" reference bandwidth (design.md §7 Phase 0.3)


@dataclass
class NoncoherentFSK:
    """Non-coherent orthogonal M-FSK modem for the deep-SNR floor mode.

    Binary (``M=2``) is the plain BFSK floor; ``M=4/8`` (BICM) carries the same
    −20 dB floor at higher throughput (M-ary orthogonal signaling is more power-
    efficient per bit — done at *fixed* info rate by lowering the code rate, the
    way FT8 uses 8-FSK). ``log2(M)`` bits per symbol, Gray-mapped to the tones.

    Parameters
    ----------
    baud:
        Symbols per second. Low for deep-SNR processing gain; keep the symbol
        period below the fading coherence time (≈ 100 ms at 10 Hz) and near the
        Doppler-smear optimum T·(2σ) ≈ 0.2 (≈ 24 baud for 10 Hz).
    fs:
        Sample rate (Hz); ``fs/baud`` is rounded to samples/symbol.
    f0:
        Lowest tone frequency (Hz).
    tone_spacing:
        Spacing between adjacent tones (Hz). Only orthogonality constrains it
        (≥ 1/T ≈ baud); wider spacing adds **no** per-bit diversity for energy
        detection (wrong bins are noise-only). Keep ``M`` tones in the SSB channel.
    m:
        FSK order (power of two). 2 = BFSK, 8 = FT8-style.
    """

    baud: float = 12.0
    fs: float = 8000.0
    f0: float = 1200.0
    tone_spacing: float = 400.0
    m: int = 2
    # PARKED: frequency hopping is unreachable from the deployable (reachability register
    # ``freq_hopping``; review 2026-09-05 R8 r12). ``n_hops`` defaults to 1 here and in
    # ``modem/floor_link.py``, no rung on ``arq.rate_control.DEFAULT_LADDER`` raises it, and
    # ``scripts/run_freq_hop_diversity.py`` is the only caller in the repo that does. The
    # mechanism is built and measured; what is missing is a band plan — hopping spends occupied
    # bandwidth an SSB channel does not have to spare, and setting ``hop_step`` against a real
    # channelised band is a design decision nobody has made. Kept, not deleted, because the
    # diversity it buys is exactly the non-ergodic-outage answer described below. Flip the
    # register row in the commit that puts a hopping rung on the ladder.
    #
    # HALF OF THAT REASON EXPIRED on 2026-09-21 (re-read by the dead-code audit; the park
    # STANDS, on the other half). A band plan now exists and the deployable enforces it:
    # ``radio/band_plan.py`` gates every keying path via ``check_transmit`` and derives the
    # usable dials per band. So "nobody has written a band plan"
    # is no longer true. What still blocks hopping is the bandwidth arithmetic, and it got
    # TIGHTER rather than looser: the single-channel waveform already measures 3082 Hz at
    # −26 dB against the FCC §97.307 cap of 2800 (CLAUDE.md's master plan, item 1), so there
    # is no spectrum to spend on hop bands — ``hop_step`` defaults to ``m·tone_spacing`` and
    # ``n_hops`` multiplies the occupied width by roughly ``n_hops``. Hopping is now blocked
    # on the SAME decision as everything else here: narrow the waveform first.
    #
    # Frequency hopping (docs/archive/floor_mode_rethink.md): each symbol's whole tone-set is
    # shifted by a per-symbol PN offset among ``n_hops`` bands spaced ``hop_step`` Hz apart.
    # This adds *frequency* diversity, which — unlike interleaved repetition (time
    # diversity) — still works on a slow channel where the whole burst sits in one fade
    # (the non-ergodic outage that makes stable < AWGN). ``n_hops = 1`` disables it.
    n_hops: int = 1
    hop_step: float | None = None  # default = m·tone_spacing (non-overlapping hop bands)
    hop_seed: int = 0x40FF

    def __post_init__(self) -> None:
        self.sps = int(round(self.fs / self.baud))
        if self.sps < 2:
            raise ValueError("baud too high for fs (need >= 2 samples/symbol)")
        if self.m < 2 or (self.m & (self.m - 1)) != 0:
            raise ValueError("m must be a power of two >= 2")
        self.bits_per_symbol = int(np.log2(self.m))
        # Effective baud after rounding samples/symbol.
        self.effective_baud = self.fs / self.sps
        self._hop_step = (self.m * self.tone_spacing if self.hop_step is None
                          else float(self.hop_step))
        t = np.arange(self.sps)
        # One (M, sps) tone table per hop band (band h shifted by h·hop_step).
        self._tone_banks = np.stack([
            np.stack([
                np.exp(2j * np.pi * (self.f0 + i * self.tone_spacing
                                     + h * self._hop_step) * t / self.fs)
                for i in range(self.m)
            ]) for h in range(max(1, self.n_hops))
        ])  # (n_hops, M, sps)
        self._tones = self._tone_banks[0]  # band 0 == the classic fixed-tone table
        self._ref_banks = np.conj(self._tone_banks)  # matched filters per band
        self._ref = self._ref_banks[0]
        # Gray-coded symbol -> bit labels (M, bits_per_symbol), MSB first.
        gray = np.arange(self.m) ^ (np.arange(self.m) >> 1)
        b = self.bits_per_symbol
        self._symbits = np.array(
            [[(g >> (b - 1 - k)) & 1 for k in range(b)] for g in gray], dtype=int
        )
        # inverse map: bit-label tuple -> tone index
        self._label_to_tone = {tuple(self._symbits[s]): s for s in range(self.m)}

    def _hops_for(self, n_sym: int) -> np.ndarray:
        """Per-symbol hop-band index (reproducible from the seed; empty→band 0)."""
        if self.n_hops <= 1:
            return np.zeros(n_sym, dtype=int)
        return np.random.default_rng(self.hop_seed).integers(0, self.n_hops, n_sym)

    @property
    def tone_hz(self) -> np.ndarray:
        """The M tone frequencies (Hz) of hop band 0 -- the only band when ``n_hops == 1``."""
        return self.f0 + self.tone_spacing * np.arange(self.m)

    def symbol_indices(self, bits: np.ndarray) -> np.ndarray:
        """Bits -> the tone index each symbol carries (Gray map, MSB first; pads to a whole symbol).

        The modulator's own map, so a receiver that re-encodes a decoded frame knows which tone every
        symbol occupied (:func:`modem.snr.fsk_inburst_snr4k`)."""
        bits = np.asarray(bits).astype(int)
        b = self.bits_per_symbol
        pad = (-bits.size) % b
        groups = np.concatenate([bits, np.zeros(pad, int)]).reshape(-1, b)
        return np.array([self._label_to_tone[tuple(g)] for g in groups])

    # ------------------------------------------------------------------ #
    def modulate(self, bits: np.ndarray) -> np.ndarray:
        """Bits -> complex-baseband M-FSK tones (unit-power). Pads to a whole symbol."""
        idx = self.symbol_indices(bits)
        if self.n_hops <= 1:
            return self._tones[idx].reshape(-1)
        hops = self._hops_for(idx.size)  # per-symbol hop band
        return self._tone_banks[hops, idx].reshape(-1)

    def demodulate_llr(self, y: np.ndarray, n_bits: int, noise_var: float,
                       soft: str = "maxlog") -> np.ndarray:
        """Received samples -> per-bit soft LLRs (non-coherent, BICM). ``LLR > 0``
        ⇒ bit 0, matching the LDPC.

        Per symbol: energy in each of the M tone bins (magnitude^2 of the matched
        filter — non-coherent, no channel estimate), scaled to a log-likelihood by
        ``2/(sps·noise_var)``. Per-bit LLR combines the tone metrics over the two
        label subsets:

        - ``soft="maxlog"`` (default): max over tones with bit = 0 minus max over
          tones with bit = 1. Cheap and scale-invariant under min-sum.
        - ``soft="full"``: the exact BICM metric, log-sum-exp over each subset
          instead of max. This matters at **high M**: the max-log metric subtracts
          a max taken over ~M/2 *noise-only* bins whose expected value grows with M,
          biasing the LLR — the log-sum-exp average does not have that penalty. For
          M ≥ 16 on the fading floor, ``"full"`` is the correct choice (and it is
          the true non-coherent soft metric the deep-SNR literature uses). At M = 8
          the two are within noise of each other. Measured throughput ladder in
          docs/archive/floor_mode_rethink.md uses ``"full"``.
        """
        if soft not in ("maxlog", "full"):
            raise ValueError("soft must be 'maxlog' or 'full'")
        b = self.bits_per_symbol
        n_sym = (n_bits + b - 1) // b
        e = self.tone_energies(y, n_sym)
        z = e * (2.0 / (self.sps * noise_var + 1e-12))  # tone log-likelihoods
        llr = np.empty((n_sym, b))
        if soft == "maxlog":
            for k in range(b):
                zero = self._symbits[:, k] == 0
                llr[:, k] = z[:, zero].max(1) - z[:, ~zero].max(1)
        else:  # full: stable log-sum-exp over each label subset
            def _lse(a: np.ndarray) -> np.ndarray:
                mx = a.max(1, keepdims=True)
                return mx[:, 0] + np.log(np.exp(a - mx).sum(1))
            for k in range(b):
                zero = self._symbits[:, k] == 0
                llr[:, k] = _lse(z[:, zero]) - _lse(z[:, ~zero])
        return llr.reshape(-1)[:n_bits]

    def tone_energies(self, y: np.ndarray, n_sym: int) -> np.ndarray:
        """``(n_sym, M)`` matched-filter tone energies ``|<symbol, tone>|^2``, symbol by symbol
        from ``y[0]`` (de-hopped per symbol when hopping). The one place the demodulator and the
        receiver's payload-timing search compute them, so the two cannot disagree."""
        y = np.asarray(y, dtype=complex)
        seg = y[: n_sym * self.sps].reshape(n_sym, self.sps)
        if self.n_hops <= 1:
            return np.abs(seg @ self._ref.T) ** 2
        hops = self._hops_for(n_sym)
        refs = self._ref_banks[hops]  # (n_sym, M, sps)
        return np.abs(np.einsum("ns,nms->nm", seg, refs)) ** 2

    # ------------------------------------------------------------------ #
    def occupied_bw_hz(self) -> float:
        """Approximate occupied bandwidth (Hz): tone+hop span plus a baud of skirt."""
        return ((self.n_hops - 1) * self._hop_step
                + (self.m - 1) * self.tone_spacing + self.baud)

    # ------------------------------------------------------------------ #
    # Decision-directed coherent detection (B(ii), 2026-10-12)
    #
    # The baseline is coded M-ary orthogonal modulation decoded iteratively: non-coherent decode,
    # channel from the decisions, coherent re-demodulation ("De-modulation of MOK", US6977974;
    # docs/reference/prior_art_phy.md §7.1). The improvement is the channel model. The tones
    # restart at phase 0 each symbol and a wide comb (0.7-1.1 kHz) sees a different multipath
    # phase per tone, so the channel is fitted ACROSS the tone set as a few delay taps, the
    # coherent family's DD fit applied to a tone comb. Measured: rungs 4/7/8/9 floors
    # 0.8-2.7 dB deeper on `moderate` (`sim`), +17% frames on the real-HF corpus as a CRC-arbitrated
    # fallback (docs/bench_results/genie_phase_robust_2026-10-12.md, dd_robust_corpus_2026-10-12.md).

    def dd_channel(self, r: np.ndarray, tones: np.ndarray, delays_s: np.ndarray,
                   window_s: float, ridge: float = 0.05) -> np.ndarray:
        """Channel ``h[n, m]`` for every symbol and tone, fitted to the decided tones.

        ``r`` is the ``(n_sym, M)`` complex matched-filter output (hop band 0), ``tones`` the
        decided tone of each symbol. Model: ``h(f, t) = sum_p g_p(t) exp(-j 2 pi f tau_p)`` over
        ``delays_s``. ``g(t)`` is a ridge least-squares fit to ``r[n, tones[n]]`` over the
        symbols within ``window_s / 2`` of ``n`` (a box window). The ridge is ``ridge`` x the
        mean diagonal of the window's normal matrix, which keeps a sparse window well posed.
        """
        r = np.asarray(r, dtype=complex)
        tones = np.asarray(tones, dtype=int)
        n_sym = r.shape[0]
        tau = np.asarray(delays_s, dtype=float)
        basis = np.exp(-2j * np.pi * self.tone_hz[:, None] * tau[None, :])       # (M, P)
        a = basis[tones]                                                          # (n, P)
        d = r[np.arange(n_sym), tones]
        R = np.einsum("np,nq->npq", np.conj(a), a)
        v = np.conj(a) * d[:, None]
        half = max(1, int(round(window_s * self.effective_baud / 2.0)))
        cR = np.concatenate([np.zeros((1,) + R.shape[1:], complex), np.cumsum(R, axis=0)])
        cv = np.concatenate([np.zeros((1, v.shape[1]), complex), np.cumsum(v, axis=0)])
        idx = np.arange(n_sym)
        lo = np.clip(idx - half, 0, n_sym)
        hi = np.clip(idx + half + 1, 0, n_sym)
        Rw = cR[hi] - cR[lo]
        vw = cv[hi] - cv[lo]
        lam = ridge * np.real(np.trace(Rw, axis1=1, axis2=2))[:, None, None] / tau.size + 1e-9
        g = np.linalg.solve(Rw + lam * np.eye(tau.size)[None], vw[..., None])[..., 0]
        return g @ basis.T

    def coherent_llr(self, r: np.ndarray, h: np.ndarray, n0: float) -> np.ndarray:
        """Per-bit LLRs from coherent detection with channel ``h``: tone metric
        ``(2 Re(h* r) - |h|^2) / n0`` (the Gaussian log-likelihood of each tone's own bin, ``n0``
        the complex noise variance of one matched-filter output), exact log-sum-exp BICM over
        the Gray labels. ``LLR > 0`` means bit 0, as :meth:`demodulate_llr`."""
        metric = (2.0 * np.real(np.conj(h) * r) - np.abs(h) ** 2) / n0

        def _lse(a: np.ndarray) -> np.ndarray:
            mx = a.max(axis=1, keepdims=True)
            return mx[:, 0] + np.log(np.exp(a - mx).sum(axis=1))

        b = self.bits_per_symbol
        llr = np.empty((metric.shape[0], b))
        for k in range(b):
            zero = self._symbits[:, k] == 0
            llr[:, k] = _lse(metric[:, zero]) - _lse(metric[:, ~zero])
        return llr.reshape(-1)

    def noise_var_for_snr4k(self, snr4k_db: float, signal_power: float) -> float:
        """Complex-noise variance for a target SNR in the 4 kHz reference band.

        SNR@4k = signal_power / (N0 · 4000); complex-noise variance = N0 · fs, so
        var = signal_power · (fs / 4000) / 10^(snr4k/10). Same "dB @ 4 kHz"
        calibration used across the project (`channel_sim.awgn`).
        """
        return signal_power * (self.fs / REF_BW) / 10 ** (snr4k_db / 10)
