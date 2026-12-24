"""Acquisition for the non-coherent floor mode — joint (timing, CFO) from a tone
preamble, the way weak-signal FSK modes actually sync.

Why not Schmidl-Cox (the turbo mode's acquisition). Schmidl-Cox recovers CFO from
the phase of a repeated-preamble autocorrelation at lag ``Ls``; its unambiguous CFO
range is ``fs/(2·Ls_samples)``. The floor mode's symbols are *long* (low baud for
deep-SNR processing gain: sps ≈ fs/12), so a preamble sub-sequence is thousands of
samples and the CFO range collapses to a fraction of a hertz — useless. Two radios
differ by tens of hertz, so that will not do.

What deep-SNR FSK (FT8, WSPR) does instead, and what this implements: correlate the
received **tone-energy spectrogram** against a known preamble tone pattern jointly
over a **2-D grid of timing and frequency offset**. A CFO shifts every tone by the
same amount, so a fine frequency grid resolves it directly (no phase unwrapping, no
range limit beyond the grid), and the preamble length gives the processing gain to
find the pattern *below the noise floor* — where an energy-onset detector is blind.
A parabolic refine on the correlation-vs-CFO peak takes the estimate below the grid
step (important: at baud 12 a 5 Hz residual costs ~2.6 dB/symbol of matched-filter
loss, so CFO must land within ~1 Hz).

The coarse search is quarter-symbol in timing, and its estimates must not depend on
where the onset falls on that grid: a second stage re-evaluates the metric at exact
symbol spacing within ±one hop, then refines CFO at the chosen timing
(:meth:`FSKAcquirer._refine`). Without it the joint argmax traded CFO for timing (crawl
preamble: up to +9 Hz) and a grid that does not divide ``sps`` landed up to a quarter
symbol late (floor rungs: payload loss, 20/20 -> 5/20 delivered at −19 dB@4k). Timing
to ~sps/64 is all non-coherent energy detection needs — there is no constellation to
spin, so the fine PN-timing stage the coherent turbo link needs has no analogue here.

**How accurately the coarse stage can estimate CFO, and what the optional fine stage
adds.** The metric above is *per-symbol energy*: every window is one preamble symbol
long, so the correlator's frequency response is that symbol's matched-filter lobe,
~1/T_sym wide — about 24 Hz at the split-baud crawl preamble's 23.8 baud. The shipped
``cfo_step_hz`` of 2.5 Hz samples that lobe an order of magnitude finer than it can be
resolved, and the accuracy follows the lobe, not the grid: measured on `ccir_moderate`
at 128 seeds a point and each rung at its own declared floor, the coarse estimate
carries a **standing 0.59–0.91 Hz median error (p90 1.4–2.4 Hz)** on crawl rungs
16/17/18/19. It does track a dial offset — what it does not do is land on it.

``fine_cfo_baseline_s`` adds a second, *coherent* estimator on top, run at the timing
the coarse stage found: multiply the received preamble by the conjugate of the known
preamble waveform (the per-symbol phase restarts cancel exactly, because the reference
is the same tone table the modulator used) and what is left is a single tone at the CFO.
Its resolution is 1/T over whatever baseline is integrated — 0.124 Hz over the crawl's
8.06 s preamble. But an 8 s coherent integration expires at the channel's coherence time
and starts fitting the fade instead of the carrier, which is the defect
``OTALink._refine_cfo`` hit and commit ``a49e119`` fixed. The same answer is used here:
cut the preamble into segments no longer than ``fine_cfo_baseline_s``, take each
segment's periodogram, and accumulate them **non-coherently**. One segment reproduces
the whole-preamble coherent periodogram exactly. Measured at each rung's declared
floor, 128 seeds a point: **0.045–0.060 Hz median**, 11x tighter at rung 7 and 18x at
rung 6, worst case 9.4 Hz against the coarse stage's 54.9, at <=1.05x receive CPU,
with detection and timing untouched.

**What it does not buy, measured in the same run:** no decodes. Over 13 dial offsets
from -60 to +60 Hz, 128 seeds each, the arms total 1632/1632 on rung 4 and differ by
under 0.5 percentage points on the other three, without a shared sign. The crawl payload
runs at 25-57 baud, so even an *uncorrected* 7 Hz -- an IC-7300's +-0.5 ppm at 14 MHz --
is a few percent of a tone lobe. What the fix is for is the ESTIMATE: a caller reading
``info.cfo_hz`` gets a number good to 0.05 Hz instead of 0.7. The bound was swept, not
picked, and both ends lose: ``docs/bench_results/splitbaud_fine_cfo_2026-09-22.md``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from fec.wire_rng import wire_rng  # W-v5 B1: wire constants from frozen tables
from scipy.fft import next_fast_len

from .fsk_floor import NoncoherentFSK

__all__ = ["FskAcqResult", "FSKAcquirer", "make_preamble_pattern"]


def make_preamble_pattern(m: int, length: int, seed: int = 0xF10012) -> np.ndarray:
    """A fixed pseudo-random preamble tone pattern (indices into the M tones).

    A random pattern has a near-thumbtack 2-D autocorrelation over (time, freq),
    which is what the acquisition search needs; a strict Costas array would sharpen
    it further but is not required at these preamble lengths.
    """
    return np.asarray(wire_rng(seed).integers(0, m, length))


@dataclass
class FskAcqResult:
    """Acquisition output: data-independent sync estimate."""

    timing: int  # sample index of preamble symbol 0
    cfo_hz: float
    metric: float  # peak correlation (arbitrary scale)


class FSKAcquirer:
    """Joint timing/CFO acquisition for a :class:`NoncoherentFSK` + tone preamble.

    Precomputes the matched-filter bank over a fine (tone × CFO) frequency grid so
    :meth:`acquire` is a single einsum plus a 2-D search. Reuse one instance across
    frames (the grid depends only on the modem and search parameters).

    Parameters
    ----------
    fsk:
        The floor-mode modem (defines tones, f0, spacing, sps).
    pattern:
        The known preamble tone-index pattern (from :func:`make_preamble_pattern`).
    cfo_range_hz, cfo_step_hz:
        Frequency-offset search span (± range) and grid step. The step sets the
        pre-refine resolution; the parabolic refine takes the estimate sub-step.
    hop_div:
        Timing windows per symbol (``sps // hop_div`` sample hop); 4 → quarter-symbol
        timing grid, ample for energy detection.
    fine_cfo_baseline_s:
        Coherence-bounded segment length (seconds) for the coherent fine-CFO stage
        (module docstring). ``None`` disables it, and the acquirer is then bit-identical
        to the historical one — which is what the floor rungs v4-9–v4-15 fly. A value at or
        above the whole preamble collapses to one segment, i.e. the plain whole-preamble
        coherent periodogram.
    fine_cfo_step_hz:
        Frequency sampling of the fine stage's periodogram (zero-pad length
        ``fs/fine_cfo_step_hz``), parabolic-refined below the step. It samples a lobe
        whose width is ``1/segment``; it is not itself a resolution claim.
    min_energy_spread:
        Reject a candidate start whose window carries the burst in only a few of its
        preamble symbols: its MEDIAN per-symbol energy must be at least this fraction of
        its MEAN (defect fix 2026-09-28, ``per_rung_preamble_2026-09-28.md``). ``0.0``
        disables it and the acquirer is bit-identical to the historical one.

        Why it is needed. The metric is an energy *fraction*, which makes it blind to how
        much of the window is signal. At high SNR, a window lying almost entirely in the
        quiet lead (or tail) whose last (first) few symbols clip the burst and happen to
        match the pattern scores a fraction within 1e-3 of 1 -- the noise symbols carry
        almost no energy -- and it can beat the true alignment. Measured on rung 4 at
        L48, own acquisition, AWGN, 12 seeds a cell: with 10 s of noise before the burst
        it decodes 7/12 at +15 dB and 0/12 at +30; with 3 s, 7/12 at +30. The shipped L192
        preamble has the same defect, later (6/12 at +30 dB, 10 s lead); shortening the
        preamble moves it into SNRs a strong peer, a bench or a close receiver presents.
        A genuine preamble window has signal in every symbol: under Rayleigh fading the
        median of |h|^2 is ~0.69 of its mean, far above any threshold used here, and at low
        SNR noise dominates every symbol so the ratio sits near 1 -- the guard cannot fire
        where the ladder's floors are declared.
    """

    def __init__(
        self,
        fsk: NoncoherentFSK,
        pattern: np.ndarray,
        cfo_range_hz: float = 60.0,
        cfo_step_hz: float = 2.5,
        hop_div: int = 4,
        fine_cfo_baseline_s: float | None = None,
        fine_cfo_step_hz: float = 0.25,
        min_energy_spread: float = 0.0,
    ):
        self.fsk = fsk
        self.min_energy_spread = float(min_energy_spread)
        self.pattern = np.asarray(pattern, dtype=int)
        self.sps = fsk.sps
        self.hop = max(1, self.sps // hop_div)
        self.wps = self.sps // self.hop  # windows per symbol
        n = int(round(cfo_range_hz / cfo_step_hz))
        self.cfos = np.arange(-n, n + 1) * cfo_step_hz
        t = np.arange(self.sps)
        # Matched filters (conj tones) over the (tone i, CFO c) grid: (m, n_cfo, sps).
        freqs = (fsk.f0 + np.arange(fsk.m)[:, None] * fsk.tone_spacing
                 + self.cfos[None, :])  # (m, n_cfo)
        self._grid = np.exp(-2j * np.pi * freqs[:, :, None] * t[None, None, :] / fsk.fs)
        self.cfo_range_hz = float(cfo_range_hz)
        self.fine_cfo_baseline_s = (None if fine_cfo_baseline_s is None
                                    else float(fine_cfo_baseline_s))
        self.fine_cfo_step_hz = float(fine_cfo_step_hz)
        self._fine_ref: np.ndarray | None = None
        if self.fine_cfo_baseline_s is not None:
            self._init_fine()

    # ------------------------------------------------------------------ #
    # The coherent, coherence-bounded fine-CFO stage (optional).
    # ------------------------------------------------------------------ #
    def _init_fine(self) -> None:
        """Precompute the dechirp reference and the segment/periodogram geometry.

        Frequency hopping moves the whole tone set per symbol, so the single-bank
        reference below would not be the transmitted preamble; the stage refuses to arm
        rather than dechirp against the wrong table (``n_hops`` is parked anyway —
        reachability register ``freq_hopping``).
        """
        if getattr(self.fsk, "n_hops", 1) > 1:
            raise ValueError("fine CFO is not defined for a frequency-hopped preamble")
        L, sps, fs = self.pattern.size, self.sps, float(self.fsk.fs)
        baud = fs / sps
        # Segments no longer than the bound, splitting the preamble as evenly as whole
        # symbols allow. A bound at or past the whole preamble gives n_seg == 1, and the
        # stage is then exactly the whole-preamble coherent periodogram (a49e119's property).
        target_symbols = max(1.0, self.fine_cfo_baseline_s * baud)
        n_seg = int(np.clip(round(L / target_symbols), 1, L))
        seg_sym = L // n_seg
        self.fine_segments = n_seg
        self.fine_segment_symbols = seg_sym
        self.fine_segment_s = seg_sym * sps / fs
        self.fine_resolution_hz = 1.0 / self.fine_segment_s
        # Zero-padded DFT: bin spacing fs/nfft == the requested step, and the pad never
        # shortens a segment.
        nfft = max(int(next_fast_len(int(np.ceil(fs / self.fine_cfo_step_hz)))),
                   int(next_fast_len(seg_sym * sps)))
        self._fine_nfft = nfft
        f = np.fft.fftfreq(nfft, d=1.0 / fs)
        idx = np.where(np.abs(f) <= self.cfo_range_hz + 1e-9)[0]
        self._fine_idx = idx[np.argsort(f[idx])]   # ascending in frequency
        self._fine_f = f[self._fine_idx]
        self._fine_bin_hz = fs / nfft
        # The known preamble waveform, conjugated: dechirping by it cancels the tone
        # pattern AND the modulator's per-symbol phase restarts, leaving exp(j2*pi*cfo*t).
        self._fine_ref = np.conj(self.fsk._tones[self.pattern].reshape(-1))

    def _fine_cfo(self, rx: np.ndarray, t0: int) -> float | None:
        """Segmented coherent CFO from the preamble at ``t0``; ``None`` if it cannot run.

        ``None`` when the record does not hold the whole preamble from ``t0`` — the
        caller then keeps the coarse estimate rather than a truncated one.
        """
        assert self._fine_ref is not None
        need = self.fine_segments * self.fine_segment_symbols * self.sps
        if t0 < 0 or t0 + need > rx.size:
            return None
        z = (rx[t0:t0 + need] * self._fine_ref[:need]).reshape(self.fine_segments, -1)
        # Non-coherent accumulation ACROSS segments of each segment's coherent
        # periodogram: the channel's phase wander between segments cannot cancel a
        # sum of squared magnitudes.
        row = (np.abs(np.fft.fft(z, n=self._fine_nfft, axis=1)) ** 2).sum(axis=0)
        row = row[self._fine_idx]
        i = int(np.argmax(row))
        f0 = float(self._fine_f[i])
        if 0 < i < row.size - 1:
            y0, y1, y2 = row[i - 1], row[i], row[i + 1]
            denom = y0 - 2 * y1 + y2
            if denom != 0.0:
                f0 += 0.5 * (y0 - y2) / denom * self._fine_bin_hz
        return f0

    def preamble_symbols(self) -> int:
        return self.pattern.size

    def acquire(self, rx_analytic: np.ndarray) -> FskAcqResult:
        """Estimate (timing, CFO) from the analytic received signal.

        ``rx_analytic`` is the analytic signal of the real recording
        (``scipy.signal.hilbert(audio)``).
        """
        rx = np.asarray(rx_analytic, dtype=complex)
        starts = np.arange(0, rx.size - self.sps, self.hop)
        L = self.pattern.size
        # Window index of preamble symbol k relative to the start window: the nearest window to
        # k*sps samples, NOT k*wps. When sps is not a multiple of hop (the floor rungs: 333 vs
        # 4*83) k*wps slips one sample per symbol, 96 samples over an L96 preamble, which centred
        # the best start ~L/2 samples late (defect fix 2026-09-15). Identical when sps % hop == 0.
        offs = np.rint(np.arange(L) * self.sps / self.hop).astype(int)
        if starts.size < offs[-1] + 1:
            raise ValueError("recording too short for the preamble")
        segs = np.stack([rx[s:s + self.sps] for s in starts])  # (W, sps)
        # E[w, i, c] = |<seg_w, tone[i,c]>|^2
        mf = np.einsum("ws,ics->wic", segs, self._grid)
        E = np.abs(mf) ** 2
        W = starts.size
        max_w0 = W - offs[-1]
        # Correlate the preamble tone track against every (start window, CFO bin),
        # NORMALIZED by the total energy in those windows: corr = the *fraction* of
        # energy landing in the pattern tones. Using a fraction (not a raw energy
        # sum) means a deep fade — a window with lots of energy that does not match
        # the pattern — cannot win a spurious peak; only an actual pattern match can.
        Ep = E[:, self.pattern, :]  # energy at pattern tones: (W, L, c)
        Eall = E.sum(axis=1)        # total energy per window: (W, c)
        num = np.zeros((max_w0, self.cfos.size))
        den = np.zeros((max_w0, self.cfos.size))
        for k in range(L):
            num += Ep[offs[k]:offs[k] + max_w0, k, :]
            den += Eall[offs[k]:offs[k] + max_w0, :]
        corr = num / (den + 1e-12)
        if self.min_energy_spread > 0.0:
            # Per-symbol energy of each candidate window (averaged over the CFO grid: the
            # tone bank spans the same band at every offset), median over mean across the
            # L preamble symbols. A window that holds the burst in only a few symbols has a
            # median at the noise floor; mask it before the argmax.
            e = Eall.mean(axis=1)
            per_sym = np.stack([e[offs[k]:offs[k] + max_w0] for k in range(L)])  # (L, W0)
            spread = np.median(per_sym, axis=0) / (per_sym.mean(axis=0) + 1e-30)
            bad = spread < self.min_energy_spread
            if bad.any() and not bad.all():
                corr = np.where(bad[:, None], -np.inf, corr)
        w0, ci = np.unravel_index(int(np.argmax(corr)), corr.shape)
        timing, cfo = self._refine(rx, int(starts[w0]), int(ci), corr[w0])
        if self._fine_ref is not None:
            # The coarse stage owns TIMING and DETECTION; the fine stage owns only the
            # frequency, searched over the same +-cfo_range so the capture range is unchanged.
            fine = self._fine_cfo(rx, int(timing))
            if fine is not None:
                cfo = fine
        # `metric` stays the coarse peak: it is the detection statistic callers compare, and the
        # refine exists to fix the estimates, not to move a threshold.
        return FskAcqResult(timing=int(timing), cfo_hz=float(cfo),
                            metric=float(corr[w0, ci]))

    def _refine(self, rx: np.ndarray, s0: int, ci: int,
                coarse_row: np.ndarray) -> tuple[int, float]:
        """Fine timing, then CFO at that timing (defect fix 2026-09-15).

        The coarse argmax is joint over a quarter-symbol timing grid and a CFO grid, and a real
        onset sits at an arbitrary phase of the timing grid. Off a symbol boundary every window
        straddles two symbols, and the *fraction* metric can buy that straddle energy back by
        moving CFO: noise-free on the crawl preamble (BFSK, 120 Hz spacing, sps 168) the coarse
        peak sat at +5..+9 Hz for grid phases of -7..-17 samples, 0 Hz only when aligned. So:

        1. re-evaluate the same fraction metric on windows at EXACT symbol spacing
           (``t0 + k*sps``), for ``t0`` within +-hop of the coarse start in ``sps//32`` steps,
           over the coarse CFO bin +-4 bins (+-10 Hz at the shipped 2.5 Hz step, covering the
           largest measured coupling), and keep the best ``t0``;
        2. compute the metric over the full CFO grid at that ``t0`` and parabolic-refine.

        Residual noise-free: <= sps/64 in timing, <= 0.4 Hz in CFO at every grid phase
        (``test_timing_and_cfo_hold_at_every_grid_phase``). Falls back to the coarse answer when
        the recording cannot hold the preamble at any refined start.
        """
        L, sps = self.pattern.size, self.sps
        kk = (np.arange(L) * sps)[:, None] + np.arange(sps)[None, :]   # (L, sps) sample offsets
        c_lo, c_hi = max(0, ci - 4), min(self.cfos.size, ci + 5)
        local = self._grid[:, c_lo:c_hi, :]
        sel = np.arange(L)
        best_val, best_t = -1.0, None
        for d in range(-self.hop, self.hop + 1, max(1, sps // 32)):
            t0 = s0 + d
            if t0 < 0 or t0 + kk[-1, -1] >= rx.size:
                continue
            e = np.abs(np.einsum("ls,ics->lic", rx[t0 + kk], local)) ** 2   # (L, m, c)
            row = e[sel, self.pattern, :].sum(axis=0) / (e.sum(axis=(0, 1)) + 1e-12)
            v = float(row.max())
            if v > best_val:
                best_val, best_t = v, t0
        if best_t is None:
            return s0, self._refine_cfo(coarse_row, ci)
        e = np.abs(np.einsum("ls,ics->lic", rx[best_t + kk], self._grid)) ** 2
        full = e[sel, self.pattern, :].sum(axis=0) / (e.sum(axis=(0, 1)) + 1e-12)
        return best_t, self._refine_cfo(full, int(np.argmax(full)))

    def _refine_cfo(self, corr_row: np.ndarray, ci: int) -> float:
        step = self.cfos[1] - self.cfos[0]
        if 0 < ci < corr_row.size - 1:
            y0, y1, y2 = corr_row[ci - 1], corr_row[ci], corr_row[ci + 1]
            denom = y0 - 2 * y1 + y2
            if denom != 0.0:
                return self.cfos[ci] + 0.5 * (y0 - y2) / denom * step
        return self.cfos[ci]
