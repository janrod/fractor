"""Passband real-audio chain — the WAV the radio actually transmits.

Turns the complex-baseband symbol stream into a **real audio signal** in the SSB
passband, and back. This is what a radio's sound-card interface plays/records
(docs/ota_test_plan.md), and it is what finally makes "SNR @ 4 kHz" a *measured*
quantity rather than an accounting one (real noise in a real audio bandwidth).

Geometry: 2000-baud single-carrier BPSK on a ~1500 Hz audio carrier at 48 kHz —
the MIL-STD-188-110 serial-tone lineage (design.md §4.2). 48000/2000 = 24 gives
clean integer oversampling. RRC pulse shaping; the RX is downconvert → matched
filter → symbol-rate decimation.

**Why 2000 and not the 2400 this project shipped until 2026-09-21.** 47 CFR
§97.3(a)(8) defines amateur bandwidth as the **−26 dB** width and §97.307 caps
data at 2.8 kHz on 160-10 m. Measured over 20 000 symbols of continuous
modulation, 2400 baud at β = 0.35 is **3082 Hz** at −26 dB — illegal in the USA
by 282 Hz — while 2000 baud is **2648 Hz**, which also clears IARU Region 1's
voluntary 2700 Hz and Japan's 3000 Hz 占有周波数帯幅 (2334 Hz at 99% power).
The symbol rate is the only lever that clears all three: lowering β instead
raises PAPR (9.29 dB at β = 0.15 against 6.84 here), and an SSB PA is
peak-limited, so that is link margin spent to keep 16.7% of throughput. The
16.7% is not lost outright either — SNR@4k is referenced to 4 kHz, so the same
power in less bandwidth measured **+0.69 dB** of sensitivity at rung 3
(docs/reference/decision_occupied_bandwidth_2026-09-21.md).

The radios' SSB filters (and any audio-path colouring) simply become part of the
channel the turbo equalizer already estimates and equalizes — so a tight spectral
fit is not required for correctness, only for not wasting power outside the
passband. Nothing about the equalizer/coding changes; this is I/O + a mixer.
"""

from __future__ import annotations

from dataclasses import dataclass


import numpy as np
from scipy.signal import oaconvolve

from .reference_bpsk import root_raised_cosine

__all__ = ["PassbandModem", "SHIPPED_SYMBOL_RATE", "phase_ramp"]

#: The symbol rate the project actually transmits, and the single place it is written.
#:
#: 2000 Bd since the 2026-09-21 narrowing decision: 47 CFR §97.3(a)(8) measures amateur
#: bandwidth at −26 dB and §97.307 caps HF data at 2.8 kHz, which the previous 2400 Bd
#: geometry failed at 3082 Hz. 2000 Bd at β 0.35 measures 2648 Hz
#: (`docs/reference/decision_occupied_bandwidth_2026-09-21.md`).
#:
#: **Import this rather than writing the number.** It is not cosmetic in a sweep: the
#: symbol rate sets the Es/N0 → SNR@4k conversion, so it IS the x-axis of any FER curve,
#: and a surface emitted at 2400 is 0.79 dB pessimistic for the waveform we transmit. It
#: also sets the Watterson channel's sample rate and the bps each candidate is ranked on.
#: Nine harnesses under `scripts/` had written 2400.0 by hand;
#: `scripts/tests/test_shipped_symbol_rate.py` now enumerates every one of them with a
#: verdict, so a tenth cannot appear silently.
SHIPPED_SYMBOL_RATE = 2000.0


#: Receive-side convolutions go through :func:`rx_convolve`. ``False`` is the direct ``np.convolve`` everywhere it
#: is used: the reference the validation harness (`scripts/validate_fast_convolve.py --direct`) sets in-process to
#: compare the two on identical inputs.
FAST_RX_CONVOLVE = True


#: Longest receive mixer :meth:`PassbandModem.down_mixer` keeps, in samples (16 MB at 48 kHz, 21.8 s).
_MIXER_CACHE_MAX = 1 << 20
_MIXER: tuple = (None, np.zeros(0, dtype=complex))     # ((carrier_hz, audio_fs), phasor from t = 0)


#: Samples per block of :func:`phase_ramp`.
_RAMP_BLOCK = 512


def phase_ramp(f_hz: float, fs: float, lo: int, hi: int) -> np.ndarray:
    """``exp(−j2π·f·t/fs)`` at absolute sample indices ``t = lo … hi−1``: the receive path's CFO derotation.

    By blocks: ``exp(−jω(lo + bB))·exp(−jωk)`` for ``k < B``, so ``n`` complex exponentials become ``n`` complex
    multiplies and about ``2√n`` exponentials (WS-R algorithms first, 2026-11-06: 13.7x on 250 000 samples, M2
    Max). The two rounded factors give the phase to the rounding the direct form already carries in ``ω·t``
    (≈1e-12 at CFO frequencies, `modem/tests/test_passband.py`); every receiver decision over the shipped and wide
    corpora is unchanged (`scripts/validate_fast_convolve.py`)."""
    n = int(hi) - int(lo)
    if n <= 0:
        return np.zeros(0, dtype=complex)
    w = -2j * np.pi * float(f_hz) / float(fs)
    nb = -(-n // _RAMP_BLOCK)
    inner = np.exp(w * np.arange(_RAMP_BLOCK))
    outer = np.exp(w * (int(lo) + _RAMP_BLOCK * np.arange(nb)))
    return (outer[:, None] * inner[None, :]).reshape(-1)[:n]


def rx_convolve(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """``np.convolve(a, b)`` ('full' mode), by overlap-add FFT when that is cheaper.

    Profiled on the 0 dB bench case (2026-09-29): the receive matched filter -- a whole-window
    baseband against the 481-tap RRC, done directly -- was ~0.37 s of a 1.25 s burst decode. The
    FFT form computes the same sum to floating-point rounding (not bit-identical); the harness
    asserts identical DECISIONS (decoded bits, frame timing, CFO) against the direct form. Short
    inputs keep the direct form, where it is faster and exact.
    """
    a = np.asarray(a)
    b = np.asarray(b)
    if not FAST_RX_CONVOLVE or a.size < 4096 or b.size < 32:
        return np.convolve(a, b)
    # Promote to double first: scipy.fft keeps float32 input in SINGLE precision, and the capture
    # audio is float32 -- the FFT form then carried ~1e-6 relative error (np.convolve promotes
    # against the float64 taps and is exact to ~1e-16). Harmless at the SNRs that matter, but it
    # flipped a knife-edge frame in test_g4_a_dead_rung_is_left_and_never_re_commanded (2026-09-30).
    a = a.astype(np.result_type(a.dtype, np.float64), copy=False)
    b = b.astype(np.result_type(b.dtype, np.float64), copy=False)
    return oaconvolve(a, b)


@dataclass
class PassbandModem:
    """Complex-baseband symbols ↔ real SSB-passband audio.

    Parameters
    ----------
    symbol_rate:
        Symbols (or chips) per second.
    audio_fs:
        Audio sample rate (48 kHz for a typical sound card). Must be an integer
        multiple of ``symbol_rate``.
    carrier_hz:
        Audio carrier (passband centre), Hz. ~1500 keeps a 2000-baud RRC signal
        inside a ~3 kHz SSB channel.
    rolloff, span:
        RRC roll-off and one-sided span in symbols.
    """

    symbol_rate: float = SHIPPED_SYMBOL_RATE
    audio_fs: float = 48000.0
    carrier_hz: float = 1500.0
    rolloff: float = 0.35
    span: int = 10

    def __post_init__(self) -> None:
        ratio = self.audio_fs / self.symbol_rate
        self.sps = int(round(ratio))
        if abs(ratio - self.sps) > 1e-9:
            raise ValueError("audio_fs must be an integer multiple of symbol_rate")
        self._rrc = root_raised_cosine(self.sps, self.span, self.rolloff)
        self._filter_delay = self.span * self.sps

    @property
    def rrc(self) -> np.ndarray:
        return self._rrc

    def down_mixer(self, lo: int, hi: int) -> np.ndarray:
        """``2·exp(−j2π·f_c·t/f_s)`` at absolute sample indices ``t = lo … hi−1``: the receive downconverter
        (×2 undoes the real signal's half amplitude).

        Every element is the same expression of its own ``t``, so a slice of a longer phasor is bit-identical to
        computing the span afresh; the receive path asks for it two or three times per window, so it is kept
        (WS-R algorithms first, 2026-11-06: 3.7 ms per 250 000 samples on an M2 Max). Spans beyond
        ``_MIXER_CACHE_MAX`` samples are computed and not kept. One phasor serves every modem with the same
        carrier and rate (every rung shares them), which bounds the memory to one array."""
        global _MIXER
        key = (self.carrier_hz, self.audio_fs)
        cached_key, cached = _MIXER
        if cached_key == key and hi <= cached.size:
            return cached[lo:hi]
        if hi > _MIXER_CACHE_MAX:
            t = np.arange(lo, hi)
            return 2.0 * np.exp(-2j * np.pi * self.carrier_hz * t / self.audio_fs)
        t = np.arange(max(hi, min(2 * cached.size, _MIXER_CACHE_MAX)) if cached_key == key else hi)
        _MIXER = (key, 2.0 * np.exp(-2j * np.pi * self.carrier_hz * t / self.audio_fs))
        return _MIXER[1][lo:hi]

    def to_audio(self, symbols: np.ndarray) -> np.ndarray:
        """Complex ±1 symbols -> real passband audio (unit-ish RMS)."""
        symbols = np.asarray(symbols, dtype=complex)
        up = np.zeros(symbols.size * self.sps, dtype=complex)
        up[:: self.sps] = symbols
        bb = np.convolve(up, self._rrc)  # complex baseband, RRC-shaped
        t = np.arange(bb.size)
        audio = np.real(bb * np.exp(2j * np.pi * self.carrier_hz * t / self.audio_fs))
        return audio

    def from_audio(self, audio: np.ndarray, n_symbols: int) -> np.ndarray:
        """Real passband audio -> complex symbol-rate samples (matched-filtered).

        Downconvert (×2 for the real-signal half-amplitude), RRC matched filter,
        sample at symbol centres. The image at −2·carrier is rejected by the RRC.
        """
        audio = np.asarray(audio, dtype=float)
        bb = audio * self.down_mixer(0, audio.size)
        mf = rx_convolve(bb, self._rrc)
        idx = 2 * self._filter_delay + self.sps * np.arange(n_symbols)
        return mf[idx]

    def occupied_band_hz(self) -> tuple[float, float]:
        """Approximate (low, high) −3 dB band edges of the passband signal."""
        half_bw = 0.5 * self.symbol_rate * (1.0 + self.rolloff)
        return (self.carrier_hz - half_bw, self.carrier_hz + half_bw)
