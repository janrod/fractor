"""TNC — the modem wrapped for real transmission: WAV I/O and a loopback.

A :class:`Tnc` owns a radio-ready :class:`~modem.otalink.OTALink` (LDPC + turbo
framing + passband audio + Schmidl-Cox acquisition + clock tracking) and adds the
two things a real link needs around it:

- **Keying envelope + WAV I/O.** ``transmit`` brackets the burst with leading and
  trailing silence (the radio keys up, sends, unkeys); the leading gap is also what
  the receiver measures the noise floor in. ``to_wav`` / ``from_wav`` move that
  audio through the 16-bit PCM file a sound card actually plays and records.
- **In-memory loopback.** ``loopback`` runs message → TX audio → a channel → RX
  decode with no files or hardware, so the whole path is an automated test. The
  channel is any ``audio -> audio`` callable; :func:`make_hf_channel` builds a
  faithful one (audio-rate multipath echo, a real SSB carrier-frequency offset,
  sound-card clock drift, and AWGN at a target SNR @ 4 kHz) — the same distortions
  the OTA tests inject, packaged for reuse.

Frame geometry (``meta``) is passed from TX to RX here. On a real link the receiver
reconstructs it from the protocol's fixed frame format; carrying it explicitly
keeps this layer about I/O and the channel, not re-deriving framing.

Only :mod:`modem.otalink` (turbo) is wired so far: it has the acquisition a two-
radio link needs (a real dial/TCXO offset would otherwise wreck the coherent
equalizer). The non-coherent floor mode has its passband chain
(:mod:`modem.fsk_passband`) but not yet acquisition; it plugs in here once that
exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from scipy.signal import hilbert

from channel_sim.awgn import snr4k_noise_var, tx_power
from modem.otalink import OTALink, OTARxInfo
from modem.turbo_link import TurboLinkResult

from .wav import read_wav, write_wav

__all__ = ["Tnc", "make_hf_channel", "ssb_cfo"]

Channel = Callable[[np.ndarray], np.ndarray]


def ssb_cfo(audio: np.ndarray, cfo_hz: float, fs: float) -> np.ndarray:
    """A faithful real-passband carrier-frequency offset.

    A dial/TCXO difference between two SSB radios rigidly translates the whole
    received passband: shift the analytic signal by ``cfo_hz`` and take the real
    part. This is exactly the impairment :meth:`OTALink.acquire` estimates and
    removes.
    """
    if cfo_hz == 0.0:
        return audio
    t = np.arange(audio.size)
    return np.real(hilbert(audio) * np.exp(2j * np.pi * cfo_hz * t / fs))


def _resample_ppm(audio: np.ndarray, ppm: float) -> np.ndarray:
    """Resample as if the RX sound card ran ``ppm`` faster than the TX's."""
    if ppm == 0.0:
        return audio
    eps = ppm * 1e-6
    n = audio.size
    idx = np.arange(int(n / (1.0 + eps))) * (1.0 + eps)
    idx = idx[idx <= n - 1]
    return np.interp(idx, np.arange(n), audio)


def make_hf_channel(
    fs: float,
    *,
    cfo_hz: float = 0.0,
    echo_ms: float = 0.0,
    echo_gain: float = 0.5,
    clock_ppm: float = 0.0,
    snr4k_db: float | None = None,
    seed: int = 0,
) -> Channel:
    """Build an ``audio -> audio`` HF channel for the loopback.

    Applies, in order: a static 2-ray multipath echo (``echo_ms`` late at
    ``echo_gain``), a real SSB CFO (``cfo_hz``), a sound-card clock offset
    (``clock_ppm``), and real AWGN at ``snr4k_db`` in the 4 kHz reference band. The
    noise power is calibrated from the burst (non-silent) samples at input, so a
    keyed frame with leading/trailing silence is measured correctly.

    The echo filter is normalised to **unit energy** (``h = [1, g]/sqrt(1+g²)``),
    which makes this deterministic 2-path a unit-average-gain channel exactly as
    :class:`channel_sim.watterson.WattersonChannel` is with ``normalize_power=True``
    — so the SNR label holds at the output as well as the input. Un-normalised, the
    echo added a real array gain the label did not know about: +0.97 dB at the
    default ``echo_gain=0.5`` and +2.58 dB at 0.9 (P1 D-15). The power reference
    stays where it is — **pre-channel**, on the active samples — because referencing
    the noise to post-channel power is the convention the P1 consolidation removed
    from sixteen sweeps (engineering review 2026-09-05 R3).
    """
    rng = np.random.default_rng(seed)

    def channel(audio: np.ndarray) -> np.ndarray:
        x = np.asarray(audio, dtype=float)
        sig_power = tx_power(x)          # active (keyed) samples, BEFORE the channel
        if echo_ms > 0.0:
            d = int(round(echo_ms * 1e-3 * fs))
            h = np.zeros(d + 1)
            h[0], h[d] = 1.0, echo_gain
            h /= np.sqrt(1.0 + echo_gain ** 2)   # unit energy: no free array gain
            x = np.convolve(x, h)
        x = ssb_cfo(x, cfo_hz, fs)
        x = _resample_ppm(x, clock_ppm)
        if snr4k_db is not None:
            sigma2 = snr4k_noise_var(sig_power, snr4k_db, fs, band="real")
            x = x + np.sqrt(sigma2) * rng.standard_normal(x.size)
        return x

    return channel


def make_measured_hf_channel(
    fs: float,
    process: str,
    *,
    partner: str | None = None,
    delay_ms: float = 0.0,
    cfo_hz: float = 0.0,
    clock_ppm: float = 0.0,
    snr4k_db: float | None = None,
    seed: int = 0,
    corpus: str | None = None,
):
    """An ``audio -> audio`` channel that fades through a **measured** HF path.

    The station-level simulator has always run on
    :func:`make_hf_channel`: a *static* two-ray echo plus CFO, clock offset and
    AWGN. Static is the right default for testing timing and framing — it removes
    a variable — but it means the whole stack above the PHY (turn protocol, ARQ,
    rate control, Chase) has never been simulated on a channel that fades at all,
    let alone one that fades the way a real path does.

    This substitutes a captured gain process from
    :mod:`channel_sim.measured` for the static echo, keeping every other element
    and every convention identical, so a run with this channel is comparable with
    one without it.

    Real passband audio is the real part of its analytic signal, and the fading
    model is complex baseband, so the bracketing is Hilbert -> fade -> take the
    real part — the same as `channel_sim.profiles._watterson_real` and
    :func:`ssb_cfo`. The noise reference stays **pre-channel** on the active
    samples (engineering review 2026-09-05 R3).

    ``partner`` adds a second measured ray at ``delay_ms``, because a captured
    carrier is one tap and carries no delay spread
    (`docs/bench_results/measured_surface_2026-09-19.md`).
    """
    from channel_sim.measured import MeasuredMultipath, load_process

    rng = np.random.default_rng(seed)
    tap = load_process(process, fs, path=corpus, on_exhaust="wrap")
    if partner:
        other = load_process(partner, fs, path=corpus, on_exhaust="wrap")
        fading = MeasuredMultipath([tap, other], [0.0, delay_ms / 1000.0], fs)
    else:
        fading = tap

    def channel(audio: np.ndarray) -> np.ndarray:
        x = np.asarray(audio, dtype=float)
        sig_power = tx_power(x)          # active samples, BEFORE the channel
        faded = fading.apply(hilbert(x))
        x = np.real(faded)
        x = ssb_cfo(x, cfo_hz, fs)
        x = _resample_ppm(x, clock_ppm)
        if snr4k_db is not None:
            sigma2 = snr4k_noise_var(sig_power, snr4k_db, fs, band="real")
            x = x + np.sqrt(sigma2) * rng.standard_normal(x.size)
        return x

    return channel


@dataclass
class Tnc:
    """A radio-ready modem with keying, WAV I/O, and a loopback.

    Parameters
    ----------
    ota:
        The radio-ready turbo link (coding + framing + passband + acquisition).
    lead_silence_s, tail_silence_s:
        Silence bracketing the burst (the keying envelope). The leading gap also
        serves the receiver's SNR-from-gap measurement, so keep it ≳ 0.1 s.
    peak:
        WAV headroom: peak maps to this fraction of 16-bit full scale.
    """

    ota: OTALink
    lead_silence_s: float = 0.5
    tail_silence_s: float = 0.1
    peak: float = 0.5

    @property
    def audio_fs(self) -> float:
        return self.ota.pm.audio_fs

    # ------------------------------------------------------------------ #
    def transmit(self, message: np.ndarray) -> tuple[np.ndarray, dict]:
        """message -> (keyed real audio with silence brackets, frame meta)."""
        burst, meta = self.ota.transmit(message)
        fs = self.audio_fs
        lead = np.zeros(int(round(self.lead_silence_s * fs)))
        tail = np.zeros(int(round(self.tail_silence_s * fs)))
        return np.concatenate([lead, burst, tail]), meta

    def receive(
        self, audio: np.ndarray, meta: dict, true_message: np.ndarray | None = None
    ) -> tuple[TurboLinkResult, OTARxInfo]:
        """Recorded real audio -> (decoded result, sync diagnostics)."""
        return self.ota.receive(audio, meta, true_message=true_message)

    # ------------------------------------------------------------------ #
    def to_wav(self, path: str | Path, message: np.ndarray) -> dict:
        """Write the keyed TX audio for ``message`` to a WAV; return frame meta."""
        audio, meta = self.transmit(message)
        write_wav(path, audio, self.audio_fs, self.peak)
        return meta

    def from_wav(
        self, path: str | Path, meta: dict, true_message: np.ndarray | None = None
    ) -> tuple[TurboLinkResult, OTARxInfo]:
        """Read a recorded WAV and decode it against ``meta``."""
        audio, fs = read_wav(path)
        if abs(fs - self.audio_fs) > 1.0:
            raise ValueError(f"WAV rate {fs} != modem rate {self.audio_fs}")
        return self.receive(audio, meta, true_message=true_message)

    def loopback(
        self,
        message: np.ndarray,
        channel: Channel | None = None,
        true_message: np.ndarray | None = None,
    ) -> tuple[TurboLinkResult, OTARxInfo]:
        """message -> TX audio -> ``channel`` -> RX decode, in memory (no files)."""
        audio, meta = self.transmit(message)
        rx = audio if channel is None else channel(audio)
        tm = message if true_message is None else true_message
        return self.receive(rx, meta, true_message=tm)
