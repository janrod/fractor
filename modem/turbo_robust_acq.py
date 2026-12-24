"""Deep-SNR acquisition for the coherent turbo mode: the floor mode's tone
preamble, ported onto the turbo frame.

Why. The turbo OTA link (:mod:`modem.otalink`) acquires timing + CFO with
Schmidl-Cox on a repeated BPSK preamble. That works down to roughly the SNR the
turbo *data* needs, but no deeper: below ~-5 dB SNR@4kHz the normalized
Schmidl-Cox metric stops finding the preamble, so the link is *acquisition*-
limited before it is decode-limited. The non-coherent floor mode already solved
deep-SNR sync a different way -- a known **tone preamble** found by a 2-D
(timing x CFO) energy-spectrogram correlation (:mod:`modem.fsk_acquisition`),
which locates the pattern *below the noise floor* where an energy-onset detector
(and Schmidl-Cox's normalized metric) are blind. This module reuses that
acquisition front-end to synchronize a *coherent turbo* frame.

What it took beyond acquisition. Measured on the real audio chain: the tone
preamble recovers coarse timing + CFO to ~0.2 Hz at -14 dB (where Schmidl-Cox
fails by -6), but coherent turbo with spreading needs the CFO an order of
magnitude tighter -- a 0.15 Hz residual breaks a spread-8 decode that closes at
0.01 Hz, because a spread frame is R symbols long and the residual phase
accumulates across all of it. So acquisition alone is not enough; the frame's
own known (preamble + pilot) symbols provide the long baseline for a **fine-CFO
refinement** (:meth:`OTALink._refine_cfo`, now a standard OTALink step) that
pulls the residual under 0.1 Hz. Tone preamble (coarse timing + CFO) -> wide PN
fine-timing -> fine-CFO -> turbo decode.

Scope. This is the *slow/short-delay* coherent path's deep-SNR front-end: with
sync solved, the depth is set by the turbo equalizer/channel estimator, not
acquisition (1 ms echo, stable: spread-8 ~100 bps closes to a few dB SNR@4kHz,
spread-32 ~27 bps to ~-2 dB). It does **not** make coherent turbo reach -20 dB or
survive fast fading over long delay spread -- that is the CSI-bootstrap wall the
non-coherent floor mode exists for (docs/archive/floor_mode_rethink.md). It removes the
*acquisition* wall so the turbo mode's real (equalizer-limited) depth is what
shows over the air.

PARKED: reached by nothing the station runs — ``scripts/run_turbo_robust_acq_validation.py``
and its tests are the only callers, and this module is not in
``scripts/stations/station_v0_03.py``'s import closure (reachability register
``turbo_robust_acq``; a 14th orphan of exactly the shape the 2026-09-05 review's R8 counted
thirteen of). Superseded in practice, not disproven: the deep rungs the ladder actually
carries are 16/17/18, the **split-baud** crawl (:mod:`modem.split_baud`), which brings its own
low-baud FSK preamble and so needs no separate deep-SNR front-end for the coherent frame. The
measurement above stands and is the reason the split-baud preamble is shaped as it is. Unpark
it only for a coherent deep-SNR rung the crawl cannot serve, and flip the register row in the
same diff.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import hilbert

from .fsk_acquisition import FSKAcquirer, make_preamble_pattern
from .fsk_floor import NoncoherentFSK
from .otalink import OTALink, OTARxInfo
from .passband import rx_convolve
from .turbo_link import TurboLinkResult

__all__ = ["RobustAcqConfig", "RobustAcqOTALink"]


@dataclass(frozen=True)
class RobustAcqConfig:
    """Tone-preamble geometry for deep-SNR turbo acquisition.

    The preamble is a short non-coherent M-FSK burst at the audio rate (a real
    multi-tone signal, like the floor mode's), found by the floor-mode 2-D
    acquirer. Defaults: 8-FSK, 32 symbols at baud 24 on a 48 kHz card -> a ~1.3 s
    preamble whose processing gain locates the pattern well below the noise floor.
    ``cfo_range_hz`` bounds the coarse CFO search (two radios' dial + TCXO error).
    """

    m: int = 8
    length: int = 32
    baud: float = 24.0
    f0: float = 1000.0
    tone_spacing: float = 100.0
    seed: int = 7
    cfo_range_hz: float = 60.0
    cfo_step_hz: float = 2.5


class RobustAcqOTALink:
    """An :class:`OTALink` with a deep-SNR tone-preamble acquisition front-end.

    Wraps an existing :class:`OTALink` (the turbo frame, fine-timing, fine-CFO and
    decode are all reused) and replaces only the coarse acquisition: a tone
    preamble is prepended to the transmitted audio, and on receive the floor-mode
    :class:`FSKAcquirer` supplies coarse timing + CFO where Schmidl-Cox cannot.
    """

    def __init__(self, ota: OTALink, config: RobustAcqConfig | None = None):
        self.ota = ota
        self.cfg = config or RobustAcqConfig()
        self.pm = ota.pm
        self.fs = self.pm.audio_fs
        c = self.cfg
        self._fsk = NoncoherentFSK(
            baud=c.baud, fs=self.fs, f0=c.f0, tone_spacing=c.tone_spacing, m=c.m
        )
        self._pattern = make_preamble_pattern(c.m, c.length, seed=c.seed)
        self._acq = FSKAcquirer(
            self._fsk, self._pattern,
            cfo_range_hz=c.cfo_range_hz, cfo_step_hz=c.cfo_step_hz,
        )
        self._pre_samples = self._pattern.size * self._fsk.sps

    @property
    def preamble_samples(self) -> int:
        """Length of the prepended tone preamble, in audio samples."""
        return self._pre_samples

    # ------------------------------------------------------------------ #
    def transmit(self, message: np.ndarray) -> tuple[np.ndarray, dict]:
        """message -> (real passband audio with a tone preamble, frame metadata)."""
        turbo_audio, meta = self.ota.transmit(message)
        # Real multi-tone preamble at the audio rate (sqrt(2) TX boost matches the
        # real-audio power convention, as in modem.fsk_passband).
        pre = np.sqrt(2.0) * np.real(self._fsk._tones[self._pattern].reshape(-1))
        return np.concatenate([pre, turbo_audio]), meta

    def _wide_fine_timing(self, mf: np.ndarray, centre: int, half_win: int) -> int:
        """Sample-exact turbo-frame start via the unique turbo PN preamble.

        Like :meth:`OTALink._fine_timing` but over a wide window: the floor-mode
        acquirer's timing is quantized to ``sps_fsk // hop_div`` (hundreds of
        samples), far coarser than OTALink's ~80-sample window, so search
        ``+/- half_win`` around the expected PN location.
        """
        pm, tcfg = self.pm, self.ota.turbo.cfg
        sps = pm.sps
        tpre = self.ota.turbo._pn(tcfg.preamble_len, 0).astype(complex)
        lo = max(0, centre - half_win)
        hi = centre + half_win
        best_s, best_c = lo, -1.0
        for s in range(lo, hi):
            idx = s + sps * np.arange(tcfg.preamble_len)
            if idx[-1] >= mf.size:
                break
            c = abs(np.vdot(tpre, mf[idx]))
            if c > best_c:
                best_c, best_s = c, s
        return best_s

    # ------------------------------------------------------------------ #
    def receive(
        self,
        audio: np.ndarray,
        meta: dict,
        noise_var: float | None = None,
        true_message: np.ndarray | None = None,
    ) -> tuple[TurboLinkResult, OTARxInfo]:
        """Real passband audio (tone preamble + turbo frame) -> decoded message.

        Tone-preamble acquisition (coarse timing + CFO) -> wide PN fine-timing ->
        fine-CFO refinement -> turbo decode. Returns the same
        ``(TurboLinkResult, OTARxInfo)`` pair as :meth:`OTALink.receive`.
        """
        ota, pm = self.ota, self.pm
        sps = pm.sps
        audio = np.asarray(audio, dtype=float)

        # 1) Deep-SNR coarse acquisition: timing + CFO from the tone preamble.
        r = self._acq.acquire(hilbert(audio))

        # 2) Downconvert, de-rotate by -CFO, matched filter.
        t = np.arange(audio.size)
        bb = audio * (2.0 * np.exp(-2j * np.pi * pm.carrier_hz * t / self.fs))
        bb_c = bb * np.exp(-1j * 2 * np.pi * r.cfo_hz * t / self.fs)
        mf = rx_convolve(bb_c, pm.rrc)

        # 3) Map the tone-preamble start to the turbo-PN location in the mf domain.
        #    Turbo audio starts at (r.timing + pre_samples) in RAW audio; tx RRC
        #    (to_audio) + rx RRC (mf) each add filter_delay, so turbo-stream symbol
        #    0 sits there + 2*filter_delay; the PN preamble is preamble_symbols on.
        acq_pre0 = r.timing + self._pre_samples + 2 * pm._filter_delay
        centre = acq_pre0 + ota.preamble_symbols * sps
        half_win = self._fsk.sps // 4 + 2 * sps
        frame_start = self._wide_fine_timing(mf, centre, half_win)

        info = OTARxInfo(
            cfo_hz=r.cfo_hz,
            coarse_timing=r.timing,
            frame_start=frame_start,
            metric=r.metric,
        )

        # 4) Fine-CFO refinement (coherent turbo needs sub-0.1 Hz; see OTALink).
        if ota.cfg.fine_cfo:
            mf, info.cfo_hz = ota._refine_cfo(audio, mf, meta, info)

        # 5) Decimate the turbo stream and decode (optional clock-drift tracking).
        n = int(meta["n"])
        k = np.arange(n)
        if ota.cfg.track_timing:
            a, b = ota._track_timing(mf, frame_start, meta)
            info.clock_ppm = b / sps * 1e6
            pos = frame_start + sps * k + (a + b * k)
        else:
            pos = frame_start + sps * k
        if pos[-1] >= mf.size - 1:
            raise ValueError("recovered frame runs past the end of the audio")
        y = ota._interp(mf, pos)
        res = ota.turbo.demodulate(
            y, meta, noise_var=noise_var, true_message=true_message
        )
        return res, info
