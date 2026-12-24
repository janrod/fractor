"""Fade a waveform through a **measured** HF path, and through its Gaussian twin.

The other half of `docs/bench_results/sounding_campaign_2026-09-18.md`. That
campaign measured two things about real paths that `channel_sim.watterson`
cannot represent: the Doppler spectrum is not Gaussian (4-8x a width-matched
control, every path, both carriers), and the lag-domain correlation that follows
from it decays faster than the model predicts — about 20% low at half a
coherence time, where a true Gaussian process matches its own prediction to
within 1%.

Those are statements about the *simulator*, so the way to find out whether they
matter is to run the same waveform through both and compare. This module
supplies the pair:

* :class:`MeasuredFading` replays a captured gain process ``g(t)``.
* :func:`gaussian_twin` builds the Watterson channel of the **same 2-sigma
  width** — same speed, model shape.

They are constructed together by :func:`measured_and_twin` precisely so a caller
cannot compare a measured path against a Gaussian of some other width, which
would measure the width difference and call it a shape difference.

**One tap, and that is structural.** A carrier is one tone, so a captured
process carries fading and never delay spread. Every Doppler-shaped question is
in scope here; equalizer span is not, and needs the active leg
(`docs/reference/prd_channel_sounding.md` §3).

The corpus is built by `scripts/extract_gain_processes.py`, which applies the
campaign's own gates, so no process here comes from a capture the campaign would
have rejected.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.interpolate import CubicSpline

from .watterson import (
    ChannelProfile,
    WattersonChannel,
    WattersonTap,
    fractional_delay,
)

__all__ = [
    "MeasuredFading",
    "MeasuredMultipath",
    "ProcessMeta",
    "gaussian_twin",
    "list_processes",
    "load_process",
    "measured_and_twin",
]

DEFAULT_CORPUS = Path(__file__).parent / "data" / "measured_fading.npz"

_META_FIELDS = ("store_fs", "duration_s", "spread_hz", "shift_hz",
                "coherence_s", "fades", "presence_db", "gaussian_ratio",
                "spread_capture_hz")


@dataclass(frozen=True)
class ProcessMeta:
    """What was measured about a stored process, so a caller can choose one."""

    name: str
    store_fs: float
    duration_s: float
    spread_hz: float
    """Gaussian 2-sigma width, the Watterson convention — what the twin matches."""
    shift_hz: float
    coherence_s: float
    fades: float
    """Independent fades the record holds. A frame-error sweep needs many, and
    duration x spread is what supplies them: 400 s at 2 Hz holds ~800, while the
    same 400 s at 0.06 Hz holds ~24 and cannot support one however long the sweep
    runs."""
    presence_db: float
    gaussian_ratio: float
    """How far this path's spectrum departs from Gaussian, over a width-matched
    control (`modem.carrier_channel.gaussian_shape_residual`). 1.0 would be a
    Gaussian path; the corpus runs 2.0-5.9."""
    spread_capture_hz: float = 0.0
    """The width measured in the original capture, before decimation to the
    storage rate. ``spread_hz`` is the width of the process as STORED and is the
    one the twin matches; they differ by a few percent because decimating and
    re-splining soften the spectrum slightly. Kept so the difference is visible
    rather than silently absorbed."""


class MeasuredFading:
    """Replay a captured gain process as a single-tap fading channel.

    Mirrors :class:`channel_sim.watterson.WattersonChannel`'s contract — complex
    in, complex out, unit average power, and **continuous across calls** so a
    burst and its retransmission see different stretches of the same path rather
    than the same fade twice (the P1 D-4 lesson in `channel_sim.profiles`).

    The stored process runs at a low rate (25 Hz) because the fading is slow; it
    is splined up to the caller's ``fs``, exactly as `watterson` splines its own
    low-rate realisation.

    **Running off the end.** A sweep can ask for more audio than 400 s of capture
    covers. ``on_exhaust="wrap"`` cycles, which repeats the same fading — fine
    for a long sweep whose frames are individually short, wrong for any claim
    about independence across the whole run. ``"error"`` refuses instead, and is
    the right choice when the number of independent fades is the thing being
    counted.
    """

    def __init__(self, g: np.ndarray, store_fs: float, fs: float,
                 meta: ProcessMeta | None = None,
                 on_exhaust: str = "wrap", start_s: float = 0.0):
        self.g = np.asarray(g, dtype=complex)
        if self.g.size < 4:
            raise ValueError("gain process too short to interpolate")
        if store_fs <= 0 or fs <= 0:
            raise ValueError("store_fs and fs must be positive")
        if on_exhaust not in ("wrap", "error"):
            raise ValueError("on_exhaust must be 'wrap' or 'error'")
        self.store_fs = float(store_fs)
        self.fs = float(fs)
        self.meta = meta
        self.on_exhaust = on_exhaust
        self._spline = CubicSpline(np.arange(self.g.size), self.g)
        self._cursor = float(start_s * self.store_fs)

    @property
    def duration_s(self) -> float:
        return self.g.size / self.store_fs

    def reset(self, start_s: float = 0.0) -> None:
        self._cursor = float(start_s * self.store_fs)

    def gains(self, n: int) -> np.ndarray:
        """The next ``n`` tap gains at ``fs``, advancing the cursor."""
        step = self.store_fs / self.fs
        idx = self._cursor + np.arange(n) * step
        end = float(idx[-1]) if n else self._cursor
        if end >= self.g.size - 1:
            if self.on_exhaust == "error":
                raise IndexError(
                    f"measured process exhausted: {self.duration_s:.0f} s stored, "
                    f"{end / self.store_fs:.0f} s requested. Use on_exhaust='wrap' "
                    f"only if repeating the same fading is acceptable.")
            idx = np.mod(idx, self.g.size - 1)
        self._cursor = (self._cursor + n * step) % (self.g.size - 1)
        return np.asarray(self._spline(idx), dtype=complex)

    def apply(self, analytic: np.ndarray) -> np.ndarray:
        """Fade a complex baseband / analytic signal through this path."""
        x = np.asarray(analytic, dtype=complex)
        return x * self.gains(x.size)


class MeasuredMultipath:
    """Several measured processes as the taps of a delay-spread channel.

    **Why this exists.** A captured carrier gives one tap, so a single-tap replay
    carries real fading and no delay spread — and that silently favours the
    ``lean`` framing geometry, which trades equalizer capability for payload and
    has nothing to invert on a flat channel. The first measured-surface run
    showed the top rung beating the off-surface ceiling by 2.0x on a one-tap
    2.05 Hz channel, and part of that could have been the missing multipath
    rather than the Doppler.

    This pairs measured processes as independent rays at a chosen delay, so the
    receiver faces real fading *and* something to equalize. It is still not a
    measured delay profile — the delays are chosen, the CCIR figures being the
    obvious choice — and the taps come from different captures rather than from
    one path's own hops, which a carrier cannot separate. So: the fading is real
    per tap and the geometry is assumed, which is a strictly better channel than
    either a pure Watterson two-path or a one-tap replay, and still not the
    thing itself.

    Power is normalised across taps so an SNR set by a caller holds.
    """

    def __init__(self, taps: list[MeasuredFading], delays_s: list[float], fs: float,
                 gains_db: list[float] | None = None):
        if len(taps) != len(delays_s):
            raise ValueError("one delay per tap")
        if not taps:
            raise ValueError("no taps")
        self.taps = taps
        self.fs = float(fs)
        self.delays_samples = [d * fs for d in delays_s]
        g = [0.0] * len(taps) if gains_db is None else list(gains_db)
        amp = np.asarray([10 ** (v / 20.0) for v in g], dtype=float)
        self.amp = amp / np.sqrt(np.sum(amp ** 2))
        # Calibrate ONCE against what the taps actually deliver, then reset them.
        # Each stored process is unit-power over its whole record, but any finite
        # stretch deviates, and two taps drawn from different captures compound it:
        # a 2 ms pair measured 1.275, a 1.05 dB error on the SNR label. Correcting
        # per call would renormalise every frame to its own fade — the R3 mistake
        # that once made the published curves 5-8 dB optimistic — so the factor is
        # fixed at construction and then left alone.
        probe = int(min(taps[0].g.size / taps[0].store_fs, 60.0) * fs)
        if probe > 16:
            acc = np.zeros(probe, dtype=complex)
            for tap, a in zip(taps, self.amp):
                acc += a * tap.gains(probe)
            p = float(np.mean(np.abs(acc) ** 2))
            if p > 0:
                self.amp = self.amp / np.sqrt(p)
            for tap in taps:
                tap.reset()
        self.delivered_power_probe = probe

    @property
    def delay_spread_s(self) -> float:
        return (max(self.delays_samples) - min(self.delays_samples)) / self.fs

    def apply(self, analytic: np.ndarray) -> np.ndarray:
        x = np.asarray(analytic, dtype=complex)
        out = np.zeros(x.size, dtype=complex)
        for tap, delay, a in zip(self.taps, self.delays_samples, self.amp):
            ray = fractional_delay(x, delay) if delay else x
            out = out + a * tap.gains(x.size) * ray[: x.size]
        return out


def gaussian_twin(meta: ProcessMeta, fs: float, seed: int = 0) -> WattersonChannel:
    """The Watterson channel of the same 2-sigma width — same speed, model shape.

    One tap at zero delay, because a measured carrier process is one tap; a
    two-path twin would differ from the measurement in delay spread as well as
    in spectrum shape and the comparison would confound them.

    The Doppler *shift* is deliberately carried over too. A bulk shift is not
    what is under test — the receiver's CFO tracking removes it — so leaving it
    out of the twin alone would hand the twin an easier channel.
    """
    profile = ChannelProfile(
        name=f"twin_{meta.name}",
        taps=(WattersonTap(delay_s=0.0, doppler_spread_hz=meta.spread_hz,
                           doppler_shift_hz=meta.shift_hz),),
        description=(f"Gaussian twin of {meta.name}: same {meta.spread_hz:.3f} Hz "
                     f"2-sigma width, model shape."),
    )
    return WattersonChannel(profile, fs=fs, seed=seed, normalize_power=True,
                            continuous=True)


def _load_npz(path: str | Path | None = None) -> dict:
    p = Path(path) if path is not None else DEFAULT_CORPUS
    if not p.exists():
        raise FileNotFoundError(
            f"no measured-fading corpus at {p}. Build one with "
            f"scripts/extract_gain_processes.py from a sounding campaign.")
    return dict(np.load(p, allow_pickle=False))


def list_processes(path: str | Path | None = None) -> list[ProcessMeta]:
    """Every process in the corpus, with what was measured about it."""
    data = _load_npz(path)
    out = []
    for key in sorted(k for k in data if k.startswith("meta_")):
        name = key[len("meta_"):]
        vals = np.asarray(data[key], dtype=float)
        out.append(ProcessMeta(name, *(float(v) for v in vals[:len(_META_FIELDS)])))
    return out


def load_process(name: str, fs: float, path: str | Path | None = None,
                 on_exhaust: str = "wrap") -> MeasuredFading:
    """One named process as a fading channel at ``fs``."""
    data = _load_npz(path)
    key = f"g_{name}"
    if key not in data:
        avail = sorted(k[2:] for k in data if k.startswith("g_"))
        raise KeyError(f"unknown process {name!r}; available: {avail}")
    meta = next((m for m in list_processes(path) if m.name == name), None)
    if meta is None:
        raise KeyError(f"process {name!r} has no metadata")
    return MeasuredFading(data[key], meta.store_fs, fs, meta=meta,
                          on_exhaust=on_exhaust)


def measured_and_twin(name: str, fs: float, path: str | Path | None = None,
                      seed: int = 0, on_exhaust: str = "wrap"
                      ) -> tuple[MeasuredFading, WattersonChannel, ProcessMeta]:
    """The measured path and its width-matched Gaussian twin, built together.

    Together on purpose: comparing a measured path against a Gaussian of some
    other width would measure the width difference and report it as a shape
    difference, which is the single most obvious way to get this experiment
    wrong.
    """
    measured = load_process(name, fs, path=path, on_exhaust=on_exhaust)
    assert measured.meta is not None
    return measured, gaussian_twin(measured.meta, fs, seed=seed), measured.meta
