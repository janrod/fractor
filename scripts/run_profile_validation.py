#!/usr/bin/env python3
"""Validate the channel + impairment profile suite and plot each fixture (WS0.2).

The acceptance instrument for ``channel_sim.profiles``: for every base profile and
every overlay it measures the **defining statistic** (delay spread / Doppler width /
achieved SNR@4k / impulse duty / carrier C/S / dial shift / clock ratio), compares
it to the label, and prints a PASS/FAIL table. It also renders one diagnostic plot
per base profile (a scattering-function-style delay/Doppler view plus a time trace of
the faded envelope) and one per overlay, to ``plots/profiles/``.

This is the "one plot per profile committed" half of the 0.2 acceptance; the numeric
half lives in ``channel_sim/tests/test_profiles.py`` (run under pytest). Both measure
the same statistics, so a drift between the model and the fixtures shows up in both.

Run::

    python scripts/run_profile_validation.py                 # table + plots
    python scripts/run_profile_validation.py --no-plots      # table only (fast)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Pin BLAS threads before importing numpy (CLAUDE.md: 2.4x on an identical workload).
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import warnings

import numpy as np  # noqa: E402
from scipy import signal as sp_signal  # noqa: E402
from scipy.signal import hilbert  # noqa: E402

from channel_sim.profiles import (  # noqa: E402
    PROFILE_FACTORIES,
    _active_power,
    _watterson_real,
    carrier,
    clock_ppm,
    dial_offset_hz,
    make_profile,
    measure_snr4k_real,
    qrn_impulses,
)

FS = 48000.0

# Under-resolved-Doppler warnings are expected for the slow profiles at these
# record lengths; the statistic we assert on those is delay spread, not width.
warnings.filterwarnings("ignore", category=RuntimeWarning)


# --------------------------------------------------------------------------- #
# Measurement primitives (shared with the test sibling's intent).
# --------------------------------------------------------------------------- #
def _keyed(n_active: int, rng, amp: float = 0.3) -> tuple[np.ndarray, slice]:
    lead, tail = int(FS * 0.5), 4800
    sig = amp * rng.standard_normal(n_active)
    audio = np.concatenate([np.zeros(lead), sig, np.zeros(tail)])
    return audio, slice(lead, lead + n_active)


def measure_delay_ms(name: str, seed: int = 5) -> float:
    profile = PROFILE_FACTORIES[name].profile
    n = 8000
    x = np.zeros(n)
    x[2000] = 1.0
    y = _watterson_real(profile, x, FS, seed)
    env = np.abs(hilbert(y)) ** 2
    idx = np.where(env > 0.05 * env.max())[0]
    return (idx.max() - idx.min()) / FS * 1e3


def measure_doppler_rms(name: str, seed: int = 7) -> float:
    profile = PROFILE_FACTORIES[name].profile
    n = int(FS * 30)
    t = np.arange(n)
    x = np.cos(2 * np.pi * 1500 * t / FS)
    y = _watterson_real(profile, x, FS, seed)
    bb = hilbert(y) * np.exp(-2j * np.pi * 1500 * t / FS)
    f, psd = sp_signal.welch(
        bb, fs=FS, nperseg=1 << 16, return_onesided=False, detrend=False
    )
    o = np.argsort(f)
    f, psd = f[o], psd[o]
    band = np.abs(f) < 25.0
    return float(np.sqrt(np.sum(f[band] ** 2 * psd[band]) / np.sum(psd[band])))


def measure_snr4k(name: str, label_db: float = 10.0, seed: int = 3) -> float:
    rng = np.random.default_rng(1000 + seed)
    audio, act = _keyed(int(FS * 5), rng)
    faded = make_profile(name, FS, snr4k_db=None, seed=seed)(audio)
    noisy = make_profile(name, FS, snr4k_db=label_db, seed=seed)(audio)
    return measure_snr4k_real(audio[act], noisy[act] - faded[act], FS)


def measure_qrn_duty(crash_len_s: float, density_per_s: float, seed0: int = 200) -> float:
    rng = np.random.default_rng(0)
    audio, act = _keyed(int(FS * 10), rng)
    base = make_profile("awgn4k", FS, snr4k_db=100.0, seed=1)
    clean = base(audio)[act]
    crash_sigma = np.sqrt(_active_power(audio) * 10 ** (30 / 10))
    duties = []
    for s in range(12):
        ch = qrn_impulses(
            base, FS, crash_len_s=crash_len_s, density_per_s=density_per_s,
            c_over_s_db=30.0, seed=seed0 + s,
        )
        extra = ch(audio)[act] - clean
        duties.append(float(np.mean(np.abs(extra) > 0.05 * crash_sigma)))
    return float(np.mean(duties))


def measure_carrier_cs(c_over_s_db: float) -> float:
    rng = np.random.default_rng(0)
    audio, act = _keyed(int(FS * 3), rng)
    base = make_profile("awgn4k", FS, snr4k_db=100.0, seed=1)
    tone = carrier(base, FS, c_over_s_db=c_over_s_db, freq_offset_hz=800.0, seed=2)(audio)[act] - base(audio)[act]
    return 10.0 * np.log10(float(np.mean(tone**2)) / _active_power(audio))


def measure_dial_peak(offset_hz: float) -> float:
    n = int(FS * 2)
    t = np.arange(n)
    probe = np.cos(2 * np.pi * 1500 * t / FS)
    audio = np.concatenate([np.zeros(int(FS * 0.3)), probe, np.zeros(2400)])
    act = slice(int(FS * 0.3), int(FS * 0.3) + n)
    base = make_profile("awgn4k", FS, snr4k_db=100.0, seed=1)
    out = dial_offset_hz(base, FS, offset_hz=offset_hz)(audio)[act]
    freqs = np.fft.rfftfreq(out.size, 1.0 / FS)
    return float(freqs[np.argmax(np.abs(np.fft.rfft(out)))])


def measure_clock_ratio(ppm: float) -> float:
    rng = np.random.default_rng(0)
    audio, _ = _keyed(int(FS * 2), rng)
    base = make_profile("awgn4k", FS, snr4k_db=100.0, seed=1)
    return clock_ppm(base, FS, ppm=ppm)(audio).size / audio.size


# --------------------------------------------------------------------------- #
# Plots (one per base profile + one per overlay).
# --------------------------------------------------------------------------- #
def _plot_base_profiles(outdir: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    for name, spec in PROFILE_FACTORIES.items():
        fig, axes = plt.subplots(1, 2, figsize=(10, 3.6))
        rng = np.random.default_rng(11)
        audio, act = _keyed(int(FS * 3), rng)
        faded = make_profile(name, FS, snr4k_db=None, seed=11)(audio)
        env = np.abs(hilbert(faded[act]))
        t = np.arange(env.size) / FS
        axes[0].plot(t, env, lw=0.5)
        axes[0].set(xlabel="time (s)", ylabel="|envelope|",
                    title=f"{name}: faded envelope")
        # Scattering-function view: |h(tau)| from an impulse probe (delay axis).
        if spec.kind == "watterson":
            x = np.zeros(4000)
            x[1000] = 1.0
            h = np.abs(hilbert(_watterson_real(spec.profile, x, FS, 11)))
            tau = (np.arange(h.size) - 1000) / FS * 1e3
            m = (tau > -0.3) & (tau < spec.profile.delay_spread_s * 1e3 + 1.0)
            axes[1].stem(tau[m], h[m], markerfmt=" ", basefmt=" ")
            axes[1].set(xlabel="delay τ (ms)", ylabel="|h(τ)|",
                        title=f"delay spread {spec.profile.delay_spread_s*1e3:.1f} ms")
        else:
            f, psd = sp_signal.welch(faded[act], fs=FS, nperseg=4096)
            axes[1].semilogy(f, psd, lw=0.6)
            axes[1].set(xlabel="freq (Hz)", ylabel="PSD",
                        title="AWGN4k — flat (no multipath)")
        fig.suptitle(f"{name} — {spec.defining_stat}", fontsize=9)
        fig.tight_layout()
        fig.savefig(outdir / f"profile_{name}.png", dpi=110)
        plt.close(fig)


def _plot_overlays(outdir: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rng = np.random.default_rng(21)
    audio, act = _keyed(int(FS * 2), rng)
    base = make_profile("awgn4k", FS, snr4k_db=20.0, seed=1)

    fig, axes = plt.subplots(2, 2, figsize=(10, 6))
    # QRN — time trace showing crashes.
    qrn = qrn_impulses(base, FS, crash_len_s=0.005, density_per_s=5.0, c_over_s_db=15.0, seed=3)
    axes[0, 0].plot(np.arange(act.stop - act.start) / FS, qrn(audio)[act], lw=0.3)
    axes[0, 0].set(title="qrn_impulses (5 ms / 5 Hz, storm knee)", xlabel="time (s)")
    # Carrier — spectrum showing the tone.
    car = carrier(base, FS, c_over_s_db=0.0, freq_offset_hz=1200.0, seed=4)
    f, psd = sp_signal.welch(car(audio)[act], fs=FS, nperseg=8192)
    axes[0, 1].semilogy(f, psd, lw=0.6)
    axes[0, 1].set(title="carrier (C/S 0 dB @ 1200 Hz)", xlabel="freq (Hz)")
    # Dial offset — spectrum of a probe tone, shifted.
    t = np.arange(act.stop - act.start)
    probe = np.concatenate([np.zeros(int(FS * 0.5)), np.cos(2 * np.pi * 1500 * t / FS), np.zeros(4800)])
    do = dial_offset_hz(base, FS, offset_hz=120.0)
    f2, psd2 = sp_signal.welch(do(probe)[act], fs=FS, nperseg=8192)
    axes[1, 0].semilogy(f2, psd2, lw=0.6)
    axes[1, 0].axvline(1620.0, color="r", ls=":", lw=0.8)
    axes[1, 0].set(title="dial_offset_hz (+120 Hz → 1620 Hz)", xlabel="freq (Hz)")
    # Clock ppm — index warp.
    axes[1, 1].plot([-200, -100, 0, 100, 200],
                    [measure_clock_ratio(p) for p in (-200, -100, 0, 100, 200)], "o-")
    axes[1, 1].set(title="clock_ppm length ratio", xlabel="ppm", ylabel="out/in length")
    fig.suptitle("Impairment overlays on awgn4k @ 20 dB", fontsize=10)
    fig.tight_layout()
    fig.savefig(outdir / "overlays.png", dpi=110)
    plt.close(fig)


# --------------------------------------------------------------------------- #
# The PASS/FAIL table.
# --------------------------------------------------------------------------- #
def _row(kind, label, measured, target, tol, unit, rel=False):
    err = abs(measured - target)
    ok = (err / abs(target) <= tol) if rel and target != 0 else (err <= tol)
    verdict = "PASS" if ok else "FAIL"
    return ok, f"  {verdict}  {kind:14s} {label:26s} label={target:8.4f} meas={measured:8.4f} {unit}"


def run_table() -> bool:
    rows = []
    # Delay spread (ms).
    for name, dl in [("ccir_good", 0.5), ("ccir_moderate", 1.0), ("ccir_poor", 2.0),
                     ("watterson_2ms_1hz", 2.0), ("watterson_4ms_1hz", 4.0),
                     ("watterson_8p8ms_1hz", 8.8)]:
        rows.append(_row("delay-spread", name, measure_delay_ms(name), dl, 0.1, "ms"))
    # Doppler width (Hz, 2σ/2). Only flutter is spectrally resolved at feasible
    # record lengths; the slow profiles' defining stat is delay spread above.
    rows.append(_row("doppler-2σ/2", "flutter_10hz", measure_doppler_rms("flutter_10hz"), 5.0, 0.15, "Hz", rel=True))
    # Achieved SNR@4k (dB) — the calibration, the one that matters most.
    for name in ("awgn4k", "ccir_moderate", "ccir_poor", "flutter_10hz", "watterson_8p8ms_1hz"):
        rows.append(_row("snr@4k", name, measure_snr4k(name, 10.0), 10.0, 0.2, "dB"))
    # QRN duty.
    for cl, d in [(0.005, 5.0), (0.001, 20.0), (0.00025, 50.0), (0.02, 2.0)]:
        rows.append(_row("qrn-duty", f"{cl*1e3:.2f}ms/{d:.0f}Hz",
                         measure_qrn_duty(cl, d), cl * d, 0.12, "", rel=True))
    # Carrier C/S.
    for cs in (-20.0, -6.0, 0.0, 10.0, 20.0):
        rows.append(_row("carrier-C/S", f"{cs:+.0f} dB", measure_carrier_cs(cs), cs, 0.1, "dB"))
    # Dial offset.
    for off in (-150.0, -50.0, 50.0, 150.0):
        rows.append(_row("dial-offset", f"{off:+.0f} Hz", measure_dial_peak(off), 1500.0 + off, 2.0, "Hz"))
    # Clock ppm.
    for ppm in (-200.0, -50.0, 50.0, 200.0):
        rows.append(_row("clock-ppm", f"{ppm:+.0f} ppm", measure_clock_ratio(ppm), 1.0 / (1.0 + ppm * 1e-6), 1e-4, "", rel=True))

    print("\n=== channel_sim.profiles — defining-statistic validation (fs=48 kHz) ===")
    all_ok = True
    for ok, line in rows:
        all_ok &= ok
        print(line)
    n_pass = sum(1 for ok, _ in rows if ok)
    print(f"\n{n_pass}/{len(rows)} checks PASS — overall {'PASS' if all_ok else 'FAIL'}")
    return all_ok


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-plots", action="store_true", help="table only, skip plotting")
    ap.add_argument("--outdir", type=Path, default=Path("plots/profiles"))
    args = ap.parse_args()

    ok = run_table()
    if not args.no_plots:
        args.outdir.mkdir(parents=True, exist_ok=True)
        _plot_base_profiles(args.outdir)
        _plot_overlays(args.outdir)
        print(f"\nplots -> {args.outdir}/  (one per base profile + overlays.png)")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
