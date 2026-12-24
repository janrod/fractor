#!/usr/bin/env python3
"""Decode our own waveform through **real HF noise**, not AWGN.

**The assumption this tests.** Every SNR figure in this repo — the −20 dB floor,
the FER surface, the rate-control criterion, the whole ladder — is measured
against additive *white Gaussian* noise. Real HF noise is neither white nor
Gaussian: it is atmospheric and impulsive, it carries other people's carriers,
and its statistics change with the hour and the band. Nothing here had ever
decoded a frame through the real thing.

The passive sounding campaign left 1.6 GB of GPS-disciplined IQ from real HF
receivers. That recording is a noise sample, and this harness uses it as one: our
frames are modulated normally, then added to a band of genuinely captured
spectrum instead of to `numpy`'s Gaussian.

**The control is what makes it a measurement.** Each point is run twice on the
same frames with the same seeds — once through captured noise, once through AWGN
scaled to the **same in-band power** through the **same band-limiting filter**.
The only difference between the arms is the noise's statistics, which is the
question. An unpaired comparison against the shipped AWGN curves would confound
statistics with bandwidth and level.

    python3 scripts/run_real_noise_bench.py --captures results/sounding_24h \
        --rungs v4-5,3 --snrs 0 2 4 6 --trials 40

**What this is not.** It is not a real-path result: nothing was transmitted, and
the channel here is additive only — no fading, no delay spread. It isolates one
variable, the noise. Fading over measured paths is
`channel_sim/measured.py`; both together is the active leg's job.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arq.phy import RungLink  # noqa: E402
from channel_sim.awgn import tx_power  # noqa: E402
from radio.sdr_rx import read_iq_wav  # noqa: E402

AUDIO_FS = 48000.0
CARRIER_HZ = 1500.0          # PassbandModem's carrier — where our signal sits
SIGNAL_BW_HZ = 3000.0        # a 2400 Bd root-raised-cosine fits inside 3 kHz
REF_BW_HZ = 4000.0           # the repo's SNR@4k reference (channel_sim.awgn)

# Offset from the time station's carrier at which to take the noise sample. The
# carrier and its skirts dominate +/-1500 Hz (measured peak/median 33 dB there
# against 16 dB at this offset), and sampling them would make the "noise" a
# coherent tone — which the QRM work already covers and is not this question.
NOISE_OFFSET_HZ = 3000.0


@dataclass(frozen=True)
class NoiseSample:
    """A band of real captured spectrum, as unit-power complex baseband."""

    baseband: np.ndarray
    source: str
    kurtosis: float
    """4.0 for complex Gaussian noise. Higher means impulsive."""
    flatness: float
    """Geometric/arithmetic mean of the PSD. 1.0 is white; lower is structured."""
    peak_over_median_db: float
    """Is there a *signal* in this band, or only noise?

    Decides what the result means. Natural HF noise is impulsive but incoherent
    and sits near 10-15 dB here; a strong co-channel carrier stands tens of dB
    clear, and decoding through one is a QRM measurement — a question this repo
    already answers separately (`modem.otalink` prewhitening, `whiten_qrm`) and
    not the one this bench asks."""


def _complex_kurtosis(z: np.ndarray) -> float:
    """E[|z|^4]/E[|z|^2]^2 — exactly 2.0 for a circular complex Gaussian.

    Not `scipy.stats.kurtosis`, which is the real-valued definition and would
    quietly answer a different question about a complex array.
    """
    p = np.abs(z) ** 2
    return float(np.mean(p**2) / np.mean(p) ** 2)


def _peak_over_median_db(z: np.ndarray, bw_hz: float = SIGNAL_BW_HZ) -> float:
    """Peak-over-median PSD inside the band — the coherent-interferer check."""
    seg = 1 << 13
    n = (z.size // seg) * seg
    if n < seg:
        return float("nan")
    P = (np.abs(np.fft.fft(z[:n].reshape(-1, seg) * np.hanning(seg), axis=1)) ** 2
         ).mean(axis=0)
    f = np.fft.fftfreq(seg, 1.0 / AUDIO_FS)
    P = P[np.abs(f) <= bw_hz / 2.0]
    med = float(np.median(P))
    return float(10.0 * np.log10(float(P.max()) / med)) if med > 0 else float("inf")


def _flatness(z: np.ndarray, bw_hz: float = SIGNAL_BW_HZ) -> float:
    """Wiener entropy **inside the occupied band**.

    Over the whole FFT it would be identically zero: the sample is band-limited,
    so most bins are exactly zero and the geometric mean collapses. That is a
    property of the filter, not of the noise, and reporting it would be a
    measurement of nothing.
    """
    P = np.abs(np.fft.fft(z)) ** 2
    f = np.fft.fftfreq(z.size, 1.0 / AUDIO_FS)
    P = P[np.abs(f) <= bw_hz / 2.0]
    return float(np.exp(np.mean(np.log(P + 1e-300))) / np.mean(P))


def extract_noise(wav: Path, n_samples: int, offset_hz: float = NOISE_OFFSET_HZ,
                  bw_hz: float = SIGNAL_BW_HZ) -> NoiseSample:
    """A real-spectrum noise sample at `AUDIO_FS`, unit power, clear of the carrier.

    Mixes the capture down by `offset_hz` so the band that becomes our signal's
    band is one the time station's carrier does not occupy, low-passes to
    `bw_hz`, and resamples to the audio rate. What comes out is whatever was on
    the air there: atmospheric noise, static crashes, and other people's signals.
    """
    iq, fs = read_iq_wav(str(wav))
    if iq.size < 1000:
        raise ValueError(f"{wav} holds only {iq.size} samples")
    t = np.arange(iq.size) / fs
    shifted = iq * np.exp(-2j * np.pi * offset_hz * t)

    # Low-pass by zeroing out of band, which is exact and needs no filter design.
    F = np.fft.fft(shifted)
    f = np.fft.fftfreq(shifted.size, 1.0 / fs)
    F[np.abs(f) > bw_hz / 2.0] = 0.0
    bb = np.fft.ifft(F)

    ratio = Fraction(AUDIO_FS / fs).limit_denominator(2000)
    bb = resample_poly(bb, ratio.numerator, ratio.denominator)
    if bb.size < n_samples:
        reps = int(np.ceil(n_samples / bb.size))
        bb = np.tile(bb, reps)
    bb = bb[:n_samples]
    power = float(np.mean(np.abs(bb) ** 2))
    if power <= 0:
        raise ValueError(f"{wav} produced zero-power noise at +{offset_hz:g} Hz")
    bb = bb / np.sqrt(power)
    return NoiseSample(bb, wav.parent.name, _complex_kurtosis(bb), _flatness(bb),
                       _peak_over_median_db(bb))


def gaussian_twin(n: int, rng: np.random.Generator,
                  bw_hz: float = SIGNAL_BW_HZ) -> np.ndarray:
    """AWGN through the same band-limiting as the real sample, unit power.

    Band-limiting the control is not a detail. Comparing band-limited real noise
    against full-band white noise would confound the noise's *statistics* — the
    question — with its *bandwidth*, and the bandwidth effect is much larger.
    """
    z = rng.standard_normal(n) + 1j * rng.standard_normal(n)
    F = np.fft.fft(z)
    f = np.fft.fftfreq(n, 1.0 / AUDIO_FS)
    F[np.abs(f) > bw_hz / 2.0] = 0.0
    z = np.fft.ifft(F)
    return z / np.sqrt(float(np.mean(np.abs(z) ** 2)))


def to_audio(bb: np.ndarray) -> np.ndarray:
    """Complex baseband -> real passband at the modem's own carrier."""
    t = np.arange(bb.size) / AUDIO_FS
    return np.real(bb * np.exp(2j * np.pi * CARRIER_HZ * t))


def noise_power_for_snr4k(sig_power: float, snr4k_db: float,
                          bw_hz: float = SIGNAL_BW_HZ) -> float:
    """Total noise power that puts a `bw_hz`-wide sample at `snr4k_db`.

    SNR@4k is `P_sig / (N0 * 4000)`, and a band-limited sample of total power
    `Pn` in `bw_hz` has `N0 = Pn / bw_hz`. So the power to aim for is
    `P_sig * (bw_hz / 4000) / 10**(snr4k/10)` — which keeps this harness on the
    repo's published axis instead of inventing a private one.
    """
    return sig_power * (bw_hz / REF_BW_HZ) / 10.0 ** (snr4k_db / 10.0)


def run_point(rung: int, snr4k_db: float, trials: int, noise: NoiseSample,
              seed: int) -> dict:
    """One rung at one SNR: FER through real noise and through its AWGN twin."""
    link = RungLink(rung)
    errs = {"real": 0, "awgn": 0}
    for i in range(trials):
        # +1000 because the operating points go negative and a seed tuple must
        # not: rung 3's threshold is near -5 dB, which is the region of interest.
        rng = np.random.default_rng((seed, _v4(rung), int(snr4k_db * 10) + 1000, i))
        bits = rng.integers(0, 2, link.k).astype(int)
        audio = link.transmit_burst([bits])
        p_sig = tx_power(audio)
        target = noise_power_for_snr4k(p_sig, snr4k_db)

        # Paired: the same frame, the same offset into the capture, one draw of
        # AWGN — only the noise statistics differ between the two arms.
        start = int(rng.integers(0, max(1, noise.baseband.size - audio.size)))
        real_bb = noise.baseband[start:start + audio.size]
        if real_bb.size < audio.size:
            real_bb = np.tile(real_bb, int(np.ceil(audio.size / real_bb.size)))[:audio.size]
        arms = {"real": real_bb, "awgn": gaussian_twin(audio.size, rng)}
        for name, bb in arms.items():
            n_audio = to_audio(bb)
            n_audio *= np.sqrt(target / float(np.mean(n_audio**2)))
            y = audio + n_audio
            # `receive_burst` never raises on a bad reception by contract, so any
            # exception here is a wiring error and must not be swallowed — a bare
            # `except Exception` around this call scored a TypeError as FER 1.000
            # in both arms and looked like a result.
            results, _info = link.receive_burst(y, n_frames=1)
            got = results[0].bits if results else None
            ok = got is not None and np.array_equal(np.asarray(got)[:link.k], bits)
            errs[name] += (not ok)
    return {"rung": rung, "rung_name": link.name, "snr4k_db": snr4k_db,
            "trials": trials, "source": noise.source,
            "fer_real": errs["real"] / trials, "fer_awgn": errs["awgn"] / trials,
            "kurtosis": noise.kurtosis, "flatness": noise.flatness,
            "peak_over_median_db": noise.peak_over_median_db}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--captures", default="results/sounding_24h",
                    help="directory of passive-sounding capture folders")
    ap.add_argument("--sources", default=None,
                    help="comma-separated capture folder names; default: a few")
    ap.add_argument("--rungs", default="12,3")
    ap.add_argument("--snrs", type=float, nargs="*", default=[0.0, 2.0, 4.0, 6.0, 8.0])
    ap.add_argument("--trials", type=int, default=40)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--out", default="results/real_noise_bench.json")
    args = ap.parse_args(argv)

    root = Path(args.captures)
    folders = sorted(p for p in root.iterdir() if p.is_dir()) if root.exists() else []
    if args.sources:
        want = {s.strip() for s in args.sources.split(",")}
        folders = [p for p in folders if p.name in want]
    else:
        folders = folders[:3]
    wavs = [w for p in folders for w in sorted(p.glob("*.wav"))[:1]]
    if not wavs:
        print(f"no captures under {root}", file=sys.stderr)
        return 1

    rungs = [int(r) for r in args.rungs.split(",")]
    print(f"{len(rungs)} rungs x {len(args.snrs)} SNR x {len(wavs)} noise sources, "
          f"{args.trials} trials each, paired against a band-matched AWGN twin")

    rows = []
    for wav in wavs:
        # 8 s of noise is far longer than any frame, so trials draw independent
        # offsets into genuinely different spectrum rather than reusing one burst.
        noise = extract_noise(wav, int(AUDIO_FS * 8))
        print(f"\n== {noise.source}")
        print(f"   |z|^4/|z|^2^2 = {noise.kurtosis:.2f} (2.00 = complex Gaussian), "
              f"spectral flatness {noise.flatness:.3f} (1.0 = white), "
              f"peak/median {noise.peak_over_median_db:.1f} dB")
        print(f"   {'rung':<18} {'SNR@4k':>7} {'FER real':>9} {'FER awgn':>9} {'delta':>7}")
        for rung in rungs:
            for snr in args.snrs:
                r = run_point(rung, snr, args.trials, noise, args.seed)
                rows.append(r)
                d = r["fer_real"] - r["fer_awgn"]
                print(f"   {r['rung_name']:<18} {snr:>7.1f} {r['fer_real']:>9.3f} "
                      f"{r['fer_awgn']:>9.3f} {d:>+7.3f}")
                sys.stdout.flush()

    real = np.array([r["fer_real"] for r in rows])
    awgn = np.array([r["fer_awgn"] for r in rows])
    d = real - awgn
    se = d.std(ddof=1) / np.sqrt(d.size) if d.size > 1 else float("nan")
    print(f"\npaired FER difference (real − AWGN) over {d.size} points: "
          f"{d.mean():+.4f} ± {se:.4f}")
    print(f"real noise worse at {int((d > 0).sum())} of {d.size} points")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(
        {"evidence": "sim (real captured HF noise, additive only — no fading)",
         "trials": args.trials, "rows": rows,
         "paired_mean_delta": float(d.mean()), "paired_se": float(se)}, indent=2))
    print(f"wrote {args.out}")
    return 0


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    sys.exit(main())
