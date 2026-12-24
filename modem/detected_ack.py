"""A detected, not decoded, acknowledgement: M known chip sequences in a known timing window.

Reached by the station through `arq.link.DackPhy` behind `--detected-ack` (register row
`detected_ack`, opt_in); off unless both stations ask.

Why (``docs/reference/prd_ack_ir_2026-09-29.md``): an acknowledgement carries ~3 bits in the
common case, and a receiver that knows WHEN the reply is due and WHICH few sequences it can be
only has to decide which one arrived — PACTOR's control signals (CS1–CS6) and VARA's ACK1/2/3
are the proven baselines. Measured through the passband chain (``passband-sim``,
``scripts/run_ack_detection_chain.py``): P(detect) ≥ 0.99 at 256 chips (0.13 s) at 0 dB@4k and
24576 chips (12.3 s) at −20 dB@4k, against today's 1.99 s and 53.9 s coded ACK frames.

Waveform: M binary ±1 PN sequences of ``n_chips`` at the shipped 2000 chip/s, RRC-shaped by
:class:`~modem.passband.PassbandModem` — the coherent family's own passband, so the emission
sits inside the same measured −26 dB width (``a1_emission_through_pa_2026-09-27.md``; unverified
for this waveform specifically).

Detector: downconvert at both half-chip phases, correlate each ``seg``-chip segment of every
code over every lag in the window, sum |·|² over segments (non-coherent across segments, so a
Doppler of a few Hz and a fading channel cost little), argmax over (code, lag, phase). The
threshold is CLOSED FORM, not calibrated: on noise alone each segment statistic normalised by
that segment's own energy is ~Exp(1), so a candidate's sum is ~Gamma(nseg, 1), and the threshold is its
``pfa / n_candidates`` upper quantile (Bonferroni over codes × lags × phases, conservative
because neighbouring lags are correlated). σ² is estimated from the window itself with a
median, which a weak signal barely moves and a strong one only inflates (raising the threshold
where the statistic is huge anyway). ``modem/tests/test_detected_ack.py`` checks the false-alarm
rate against this bound on simulated noise, and that a strong coded frame that is NOT an ACK
never clears it (the defect the first station dry run found, 2026-09-29).
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

import numpy as np

from fec.wire_rng import wire_rng  # W-v5 B1: wire constants from frozen tables
from scipy.stats import gamma

from .passband import PassbandModem

#: Default code count: parity (2) × rate command hold/up/down (3) + NAK + BREAK (PRD design, step 2).
DEFAULT_M = 8
DEFAULT_SEG = 64
#: Fixed seed: both ends must generate the same codes. Changing it is a wire change.
CODE_SEED = 0xAC4

#: The lengths a station may key, each with the SNR@4k at which the passband chain measured
#: P(detect) >= 0.99 for it (`scripts/run_ack_detection_chain.py`, ccir_moderate + 8 Hz, +-0.25 s
#: window). The -5 dB / 1024-chip row is INTERPOLATED (log-linear between the 0 and -10 dB
#: measurements), not measured. A fixed set, so the listener can try each length rather than
#: having to predict which rung its peer's control would have flown.
DESIGN_POINTS: tuple[tuple[float, int], ...] = (
    (0.0, 256), (-5.0, 1024), (-10.0, 4096), (-15.0, 8192), (-20.0, 24576))


def chips_for_floor(floor_db: float) -> int:
    """The shortest design length whose measured SNR is at or below ``floor_db``."""
    for snr, chips in DESIGN_POINTS:
        if snr <= floor_db + 1e-9:
            return chips
    return DESIGN_POINTS[-1][1]


@dataclass
class AckDetection:
    code: int | None        # detected code index, None if nothing cleared the threshold
    stat: float             # best normalised statistic (Gamma(nseg,1) units on noise)
    threshold: float
    lag_s: float            # onset of the best candidate relative to the window start


class DetectedAck:
    """M known ±1 chip sequences of ``n_chips``, plus their detector."""

    def __init__(self, n_chips: int, m: int = DEFAULT_M, seg: int = DEFAULT_SEG,
                 modem: PassbandModem | None = None, seed: int = CODE_SEED):
        if n_chips < seg or n_chips % seg:
            raise ValueError(f"n_chips must be a positive multiple of seg={seg}, got {n_chips}")
        self.n_chips = int(n_chips)
        self.m = int(m)
        self.seg = int(seg)
        self.nseg = self.n_chips // self.seg
        self.pb = modem or PassbandModem()
        # DC-BALANCED per segment: every seg-chip segment carries exactly seg/2 of each sign, so a
        # constant or near-constant input -- the peer's unscrambled padding, which codes to a pure
        # carrier (memory: the CW-ID excision defect), or any tone near 1500 Hz -- correlates to
        # ZERO in every segment instead of steadily at every lag. Plain random +-1 codes were
        # "detected" in 38/60 strong coded rung-3 KEEPALIVEs (2026-09-29).
        rng = wire_rng([int(seed), self.n_chips, self.m])
        half = np.r_[np.ones(self.seg // 2), -np.ones(self.seg - self.seg // 2)]
        self.codes = np.stack([np.concatenate([rng.permutation(half) for _ in range(self.nseg)])
                               for _ in range(self.m)])

    @cached_property
    def airtime_s(self) -> float:
        """Modulated seconds, RRC runout included (the key-down bracket is the link's).

        Still the emitted sample count, as `CLAUDE.md`'s "a price, not a measurement" asks, but computed
        once: the codes and modem are fixed at construction, so the length cannot change. Modulating the
        whole waveform on every read cost the initiator ~0.22 s a control window once turn-layer rule 3's
        reply-shape list read it per window (`arq.link.AdaptiveLink.control_reply_shapes_s`; `stack-sim`
        2026-11-11 onward, `RF-bench` 2026-11-21, BACKLOG 2q)."""
        return self.audio(0).size / self.pb.audio_fs

    def audio(self, code: int) -> np.ndarray:
        """Real passband audio for code ``code`` at the modem's audio rate."""
        if not 0 <= code < self.m:
            raise ValueError(f"code must be in [0, {self.m}), got {code}")
        return self.pb.to_audio(self.codes[code].astype(complex))

    def threshold(self, window_chips: int, pfa: float) -> float:
        """Closed-form threshold for a total false-alarm probability ``pfa`` per window."""
        n_cand = self.m * int(window_chips) * 2
        return float(gamma.isf(float(pfa) / n_cand, self.nseg))

    def detect(self, audio: np.ndarray, window_s: float, pfa: float = 1e-3,
               resume: dict | None = None) -> AckDetection:
        """Search ``audio`` for any code starting within the first ``window_s`` seconds.

        ``resume`` (a dict the caller keeps for ONE window's growing audio, the same ``window_s``) makes the search
        incremental: the lags an earlier call already searched are not searched again, their best kept, and only the
        lags the audio now holds whole are computed (defect fixed 2026-11-25, `RF-bench` s298: ten speculative
        detected-ACK searches in one robust window each computed the full 12 s lag range, ~2-5 s of CPU apiece on a
        laptop, 25 s of CPU in 30 s of audio, so the reply's own decode resolved 3.6 s late; on the CM5 2.41x real
        time). A lag's statistic reads only the samples of its own code span, so a later, longer audio gives the
        same value there; the threshold stays the full window's (the same false-alarm bound). Without ``resume`` the
        search is as before, except that it computes only the lags the audio holds whole (the rest were zeroed)."""
        pb = self.pb
        sps = pb.sps
        w_chips = max(1, int(round(window_s * pb.symbol_rate)))
        segs = self.codes.reshape(self.m, self.nseg, self.seg)
        thr = self.threshold(w_chips, pfa)
        best = AckDetection(code=None, stat=-np.inf, threshold=thr, lag_s=float("nan"))
        audio = np.asarray(audio, dtype=float)
        for phase in (0, sps // 2):
            prev = resume.get(phase) if resume is not None else None
            done = int(prev[0]) if prev is not None else 0
            if prev is not None and prev[1] > best.stat:
                best = AckDetection(code=prev[2], stat=float(prev[1]), threshold=thr, lag_s=float(prev[3]))
            n_sym = max(0, (audio.size - phase) // sps - 2 * pb.span - 2)
            r = pb.from_audio(audio[phase:], n_sym) if n_sym > 0 else np.zeros(0, complex)
            # Only a lag at which the WHOLE code lies inside the received audio can hold an ACK.
            # Past that the zero padding below drives each segment's energy to the floor, and a
            # correlation leaking in from the real samples divided by that floor reads as a huge
            # statistic: a window shorter than the 24576-chip code fired on 60 of 60 noise windows
            # (5 and 7 s), and in deep sessions it keyed false acknowledgements (2026-10-17).
            valid = r.size - self.nseg * self.seg + 1
            hi = min(valid, w_chips)
            if hi <= done:
                continue
            lo = done
            n_lag = hi - lo
            nfft = 1 << int(np.ceil(np.log2(n_lag + self.seg)))
            cc = np.conj(np.fft.fft(segs, nfft, axis=2))                 # (M, nseg, nfft)
            blk = max(1, int(2 ** 22 // (self.m * nfft)))                # bound memory per block
            need = (self.nseg - 1) * self.seg + lo + nfft
            if r.size < need:
                r = np.concatenate([r, np.zeros(need - r.size, complex)])
            # Normalise each segment's correlation by the ENERGY OF THAT SAME SEGMENT at that lag
            # (a sliding sum of |r|^2). On noise |corr|^2 / E ~ Exp(1), as before; on a strong
            # signal that is NOT one of our codes -- the peer's coded full KEEPALIVE, a DATA
            # burst -- E rises with it, so the statistic stays noise-like however strong the
            # signal. A window-wide noise estimate did not: the first station dry run "detected"
            # an ACK inside every coded +8 dB KEEPALIVE (2026-09-29).
            p2 = np.abs(r) ** 2
            csum = np.concatenate([[0.0], np.cumsum(p2)])
            starts = (np.arange(self.nseg)[:, None] * self.seg
                      + np.arange(lo, hi)[None, :])                               # (nseg, n_lag)
            energy = csum[starts + self.seg] - csum[starts]
            # The floor guards a segment of zero padding; the lags computed here read real samples only, whose
            # energy sits ~1e3 above it, so it never binds on them (its median now spans this call's samples).
            floor = max(float(np.median(p2)) * self.seg * 1e-3, 1e-30)
            energy = np.maximum(energy, floor)
            win = np.lib.stride_tricks.sliding_window_view(r[lo:], nfft)[:: self.seg][: self.nseg]
            stat = np.zeros((self.m, n_lag))
            for k0 in range(0, self.nseg, blk):
                k1 = min(self.nseg, k0 + blk)
                corr = np.fft.ifft(np.fft.fft(win[k0:k1], axis=1)[None] * cc[:, k0:k1],
                                   axis=2)[:, :, :n_lag]
                stat += ((np.abs(corr) ** 2) / energy[None, k0:k1]).sum(axis=1)   # (M, n_lag)
            j = np.unravel_index(int(np.argmax(stat)), stat.shape)
            cand = (float(stat[j]), int(j[0]), (lo + int(j[1]) + phase / sps) / pb.symbol_rate)
            if cand[0] > best.stat:
                best = AckDetection(code=cand[1], stat=cand[0], threshold=thr, lag_s=cand[2])
            if resume is not None:
                keep = prev if (prev is not None and prev[1] >= cand[0]) else (None, *cand)
                resume[phase] = (hi, keep[1], keep[2], keep[3])
        if best.stat < thr:
            best.code = None
        return best
