"""HackRF interference generator for the two-station bench — a controlled, band-plan-gated jammer.

WHY THIS EXISTS
---------------
C1 (the fade cliff, `docs/reference/prd_c1_fade_cliff_trigger.md`) needs to be priced on the
hardware bench, and pricing it needs *loss the SNR estimator cannot see*. A software channel model
would beg the question. A real narrowband interferer supplies that loss without a model, and gives
rung-dependent impairment for free: the crawl rungs sit on a 120 Hz tone comb, the mid-ladder rungs
on 700/1400 Hz combs, the coherent rungs span 2648 Hz, so one carrier lands on each family
differently by construction (see the pulse-timing section for how the *gap* estimator is blinded).

This module drives a HackRF Pro (Great Scott Gadgets, `hackrf_transfer`/`hackrf_info` from brew) as
that interferer. Three modes: a continuous narrowband carrier, a pulsed/gated carrier (the important
one — it hides from the gap-based N0 estimate), and band-limited noise (a control).

THE SAFETY MODEL, WHICH IS THE POINT
------------------------------------
A HackRF has no CAT, no dial readback, and no interlock. `bench_rigs.Rig.assert_dial_legal()` reads
the dial back off a real radio and runs `radio.band_plan.check_transmit` before every key-down; a
HackRF bypasses ALL of it, and this repo has already keyed 14.050 and 14.300 MHz from a one-off
script (see `radio/band_plan.py`'s module docstring — this module exists because of that). So the
transmit path here reimplements the interlock the rigs get for free:

  1. **Band plan, absolute.** The whole emission (its lowest edge and its width) is run through
     `radio.band_plan.check_transmit` before a single sample goes out. Any problem refuses. There is
     no override for this check.
  2. **Bench frequency, override-loud.** The dial must be the bench dial (28.580 MHz). A dial
     anywhere else is refused with a shout unless `--allow-off-bench` is passed explicitly — that is
     the guard against a typo putting the carrier in another band.
  3. **Hard-bounded transmission.** Every transmit passes `hackrf_transfer -n <num_samples>`, a
     sample count the HackRF firmware enforces itself: even if this process is SIGKILLed, the carrier
     stops on its own. On top of that a watchdog kills the child at the requested duration, and
     SIGINT/SIGTERM and any exception drop through a `finally` that terminates it — the equivalent of
     the rigs' fail-closed PTT (dropped in a `finally`, verified down).
  4. **One transmitter at a time.** An exclusive `flock` refuses to start if another instance is
     already transmitting, so two runs cannot key the HackRF at once.
  5. **It prints the plan first.** Frequency, occupied band, gain, duration, and the band-plan
     verdict are printed before anything is keyed; `--dry-run` prints exactly that and stops.

THE ANTENNA / VSWR NOTE (why low gain is non-negotiable)
--------------------------------------------------------
The antenna is a 70 cm whip. At 28.58 MHz a wavelength is 10.5 m, so the whip is ~0.067 wavelength —
a tiny fraction of a quarter wave. Its radiation resistance is a fraction of an ohm against a large
capacitive reactance, so the match to 50 ohm is severe and most of the forward power is reflected
back into the HackRF's PA. That is acceptable **here, and only here**, because we deliberately keep
the TX VGA gain low (default 0 dB, capped at `MAX_TX_GAIN_DB`) and the +14 dB RF amp OFF: at these
drive levels the reflected power the PA has to dissipate is well within what it tolerates, and the
job only needs enough radiated field to reach bench radios a metre or two away — which a grossly
inefficient antenna still delivers at close range. Do not raise the gain to "get more range"; there
is no more range wanted, and the mismatch makes every added dB of drive land back on the PA. If a
stronger interferer is ever needed, add it as attenuated conducted coupling into the victim
receiver, not as more HackRF drive into this whip.

HOW TO CHOOSE THE PULSE TIMING SO IT HIDES FROM THE N0 ESTIMATOR
----------------------------------------------------------------
This is the whole reason mode `pulse` exists. Read `modem/snr.py` and
`modem/split_baud.py:_measure_noise` first; the summary:

* The gap method measures the noise floor sigma^2 in the transmitter's **lead silence** — the keyed
  gap immediately before each burst — and reports SNR@4k as 10*log10((P - sigma^2) / (N0*4k)), where
  N0 comes from that same gap (`modem.snr.estimate_snr4k_db`, `lead_noise_gap`, `grown_noise_gap`).
* The guaranteed lead silence is **0.3 s for the coherent rungs** (`arq/phy.py` `LEAD_SILENCE_S`) and
  **0.2 s for the split-baud crawl/mid rungs** (`SplitBaudConfig.lead_silence_s`). The gap can grow
  backwards past the lead, but only through samples that stay statistically consistent with it — the
  instant it hits interferer energy it stops (`grown_noise_gap`, `NOISE_GAP_CONSISTENCY_K`).

The consequences for a jammer:

* **Interferer ON during the gap  -> it is measured as noise.** sigma^2 rises, the reported SNR falls,
  and the estimator is telling the truth. This is *visible* loss — not what C1 needs.
* **Interferer OFF during the whole gap and ON during the payload -> it is invisible.** sigma^2 is the
  clean floor, but the payload symbols are corrupted; the P - sigma^2 subtraction even credits the
  interferer power to *signal*, so the reported SNR reads healthy-or-high while frames fail. That is
  precisely the fade-cliff condition: loss the SNR genuinely cannot see.

So to blind the estimator:

  - Make the OFF interval **at least the lead silence** you are targeting, plus a margin for the
    receiver's onset estimate and the grown-gap reach: use `--off-s >= 0.35` to cover the 0.3 s
    coherent lead, `>= 0.25` for a robust-only session. When an OFF window happens to align with a
    burst's gap, the entire measured window is then clean.
  - Make the ON interval **at least one payload length** so a burst that starts during ON is impaired
    end to end. Coherent payloads are ~1.5-2 s (rung 3 keys ~2.0 s); crawl/mid payloads are 13-26 s.
    Use `--on-s` accordingly (small for coherent, large to catch a crawl frame).
  - The HackRF is **not synchronised** to the bench transmitter, so the ON/OFF phase drifts against
    the burst cadence. That is a feature: over a session the alignment sweeps through every phase, so
    a controlled *fraction* of bursts meet the hidden condition and fail with a healthy SNR reading —
    uncontrolled, un-modelled loss, which is exactly what C1 wants to avoid inventing. To bias toward
    the hidden case, set the **period** (`--on-s + --off-s`) near the measured turn cadence from
    `two_station_exchange.py` (turnaround ~0.5 s + frame airtime) so OFF tends to land in the gap.

Note the *in-burst* estimators are a separate, narrower channel: the crawl rungs also measure SNR by
projecting decoded-symbol energy onto the tone subspace (`modem.snr.fsk_inburst_snr4k`), so a carrier
sitting between comb tones reads there as in-burst noise (visible) while one on a tone corrupts the
symbol (hidden-ish). The gap report is the one the pulse mode is built to fool; the comb interaction
is the rung-dependent bonus.

Evidence class: this is an `RF-bench` instrument. It is ungated per CLAUDE.md (building a harness to
answer a question is the Research step), but it TRANSMITS, so the safety design above is the
load-bearing part, not the modes.

USAGE
-----
    # See the plan and the band-plan verdict without transmitting:
    python hackrf_interferer.py --mode pulse --on-s 2.0 --off-s 0.4 --duration 120 --dry-run

    # Continuous carrier 1.5 kHz into the passband, minimum gain, 60 s:
    python hackrf_interferer.py --mode cw --offset 1500 --duration 60

Run from this directory or the repo root; it puts the repo root on sys.path itself.
"""
from __future__ import annotations

import argparse
import atexit
import fcntl
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass

import numpy as np

# .../<repo>/scripts/bench/two_station_bench/hackrf_interferer.py -> four dirnames up is the repo
# root (matches bench_rigs.py). We need it on sys.path to import radio.band_plan and radio.hackrf_iq.
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

from radio.band_plan import check_transmit, classify, declared_jurisdiction  # noqa: E402
from radio.hackrf_iq import complex_to_iq_bytes  # noqa: E402
from radio.station_env import load_dotenv  # noqa: E402

# --------------------------------------------------------------------------- #
# Bench + safety constants.
# --------------------------------------------------------------------------- #
#: The two-station bench dial (28.580 MHz USB) — `bench_preflight.EXPECT_HZ`, and the AirSpy tune in
#: `two_station_exchange.py`. The interferer keys here unless `--allow-off-bench` is given.
BENCH_DIAL_HZ = 28_580_000.0
#: Approx USB passband width used only for the "is this offset even useful" warning (the RX filter is
#: ~300-2700 Hz). Not a safety bound; the band-plan occupied-width limit is the real cap.
BENCH_PASSBAND_HZ = 2700.0

#: HackRF minimum sample rate (the tool refuses below 2 MHz). A narrowband interferer needs nothing
#: like this bandwidth; it is the hardware floor.
MIN_SAMPLE_RATE_HZ = 2_000_000
DEFAULT_SAMPLE_RATE_HZ = 2_000_000

#: Hard cap on a single transmission. A jammer left running is the failure mode; refuse anything
#: longer and make the operator re-invoke. The `-n` sample bound and the watchdog enforce it per run.
MAX_DURATION_S = 300.0

#: TX VGA gain (hackrf_transfer -x, 0-47 dB) cap. Kept low because the PA works into the whip's bad
#: VSWR (see the module docstring). Default is the minimum.
MAX_TX_GAIN_DB = 20
DEFAULT_TX_GAIN_DB = 0

#: IQ fill fraction before the hardware TX gain — headroom so the int8 DAC never clips.
DEFAULT_AMPLITUDE = 0.7

#: The two rungs' guaranteed lead silence, quoted in the plan so the operator can size --off-s.
LEAD_SILENCE_COHERENT_S = 0.3   # arq/phy.py LEAD_SILENCE_S
LEAD_SILENCE_ROBUST_S = 0.2     # modem/split_baud.py SplitBaudConfig.lead_silence_s

#: Extra occupied width (Hz) charged above the tone offset for gate/phase-noise splatter, so the
#: band-plan sees a realistic emission rather than an idealised zero-width line.
CARRIER_SPLATTER_GUARD_HZ = 150.0

#: One well-known lock path so two invocations on the same host cannot both key the HackRF.
LOCK_PATH = os.path.join(tempfile.gettempdir(), "fractor_hackrf_interferer.lock")


# --------------------------------------------------------------------------- #
# The emission plan — pure, so the band-plan verdict is computed the same way in dry-run and for real.
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Emission:
    """The RF the HackRF will actually put out, described for the band plan.

    The HackRF is tuned to ``dial_hz`` (the LO) and the signal is synthesised at a positive baseband
    IF, so the emission occupies ``[dial_hz, dial_hz + span_hz]``: the LO/DC leakage spike sits at the
    dial (0 Hz audio, below the USB passband) and the intended energy sits above it. This is exactly
    the USB-emission model `check_transmit` expects (dial as the lower edge, dial+span as the upper),
    so no coordinate translation is needed.
    """

    dial_hz: float
    span_hz: float          # occupied width above the dial = 99% power bandwidth for our purposes
    top_offset_hz: float    # highest audio offset with intended energy (for the plan printout)

    @property
    def occupied_bw_hz(self) -> float:
        return self.span_hz

    @property
    def hi_hz(self) -> float:
        return self.dial_hz + self.span_hz


def plan_emission(mode: str, dial_hz: float, offset_hz: float, noise_bw_hz: float) -> Emission:
    """Compute the occupied band for a mode, conservatively (splatter and the DC spike included).

    * ``cw`` / ``pulse``: a tone at ``offset_hz``; the band runs from the dial (DC spike) up to
      ``offset_hz`` plus a splatter guard.
    * ``noise`` / ``pulse-noise``: band-limited noise centred at ``offset_hz`` of width
      ``noise_bw_hz``; the band runs from the dial up to the noise band's upper edge. Gating does
      not widen the occupied band beyond the splatter guard, which the raised-cosine edges hold.
    """
    if mode in ("cw", "pulse"):
        top = float(offset_hz)
        span = top + CARRIER_SPLATTER_GUARD_HZ
    elif mode in ("noise", "pulse-noise"):
        top = float(offset_hz) + float(noise_bw_hz) / 2.0
        span = top + CARRIER_SPLATTER_GUARD_HZ
    else:
        raise ValueError(f"unknown mode {mode!r}")
    return Emission(dial_hz=float(dial_hz), span_hz=span, top_offset_hz=top)


def bench_frequency_problem(dial_hz: float) -> str | None:
    """Reason the dial is not the bench dial, or None. Overridable with --allow-off-bench; the
    band-plan check is not."""
    if abs(float(dial_hz) - BENCH_DIAL_HZ) > 1.0:
        return (f"dial {dial_hz / 1e6:.6f} MHz is not the bench dial "
                f"{BENCH_DIAL_HZ / 1e6:.6f} MHz")
    return None


# --------------------------------------------------------------------------- #
# Baseband signal generation -> HackRF int8 IQ bytes (reuses radio.hackrf_iq.complex_to_iq_bytes).
# --------------------------------------------------------------------------- #
def _cw_block(offset_hz: float, sample_rate: int, amplitude: float) -> np.ndarray:
    """A one-second complex exponential at ``offset_hz``. One second holds an integer number of
    cycles when ``offset_hz`` is an integer, so tiling it with ``hackrf_transfer -R`` is seamless."""
    n = int(sample_rate)
    t = np.arange(n) / float(sample_rate)
    return amplitude * np.exp(2j * np.pi * float(offset_hz) * t)


def _pulse_block(offset_hz: float, sample_rate: int, amplitude: float,
                 on_s: float, off_s: float, ramp_s: float) -> np.ndarray:
    """One ON+OFF period of a gated carrier: raised-cosine edges keep the gate splatter narrow, and
    the ramps to zero at both ends mask the phase discontinuity when the period tiles under -R."""
    n_on = int(round(on_s * sample_rate))
    n_off = int(round(off_s * sample_rate))
    n_ramp = min(int(round(ramp_s * sample_rate)), n_on // 2)
    env = np.ones(n_on)
    if n_ramp > 0:
        r = 0.5 * (1.0 - np.cos(np.pi * np.arange(n_ramp) / n_ramp))  # 0 -> 1
        env[:n_ramp] = r
        env[-n_ramp:] = r[::-1]
    t = np.arange(n_on) / float(sample_rate)
    on = amplitude * env * np.exp(2j * np.pi * float(offset_hz) * t)
    return np.concatenate([on, np.zeros(n_off, dtype=complex)])


def _noise_block(center_hz: float, bw_hz: float, sample_rate: int, amplitude: float,
                 block_s: float, seed: int) -> np.ndarray:
    """A band-limited complex-noise block, built in the frequency domain so it is exactly confined to
    ``[center-bw/2, center+bw/2]`` and circularly continuous (seamless under -R). Scaled so its peak
    magnitude is ``amplitude`` of full scale — a crest-factor headroom against int8 clipping."""
    n = int(round(block_s * sample_rate))
    rng = np.random.default_rng(seed)
    freqs = np.fft.fftfreq(n, 1.0 / sample_rate)
    lo, hi = center_hz - bw_hz / 2.0, center_hz + bw_hz / 2.0
    mask = (freqs >= lo) & (freqs <= hi)
    spec = np.zeros(n, dtype=complex)
    k = int(mask.sum())
    if k:
        spec[mask] = rng.standard_normal(k) + 1j * rng.standard_normal(k)
    x = np.fft.ifft(spec)
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak > 0:
        x = x * (amplitude / peak)
    return x


def _pulse_noise_block(center_hz: float, bw_hz: float, sample_rate: int, amplitude: float,
                       on_s: float, off_s: float, ramp_s: float, seed: int) -> np.ndarray:
    """One ON+OFF period of GATED band-limited noise — the mode the C1 estimator question needs.

    `pulse` gates a carrier and `noise` runs continuously; neither can ask the question. A carrier
    is the wrong stimulus because it defeats Schmidl-Cox acquisition outright rather than raising
    the noise floor (`whiten_qrm`'s whole reason for existing), so a CW arm measures acquisition,
    not the SNR estimator — observed on the bench 2026-09-25, where a +6.5 dB pulsed carrier killed
    the link at a drive the same level of *noise* would leave decoding. Continuous noise, on the
    other hand, is always present in the lead silence and so is always measured honestly.

    Gated noise is the one stimulus that can be absent from the 0.3 s lead gap
    (`arq/airtime.py` LEAD_SILENCE_S) and present during the payload, which is exactly the
    fade-cliff condition: a healthy SNR report over dying frames.

    The noise is built for the ON length and tiled, so the block stays seamless under -R; the
    raised-cosine edges keep the gate's own splatter inside the occupied width the band plan was
    checked against.
    """
    n_on = int(round(on_s * sample_rate))
    n_off = int(round(off_s * sample_rate))
    on = _noise_block(center_hz, bw_hz, sample_rate, amplitude, on_s, seed)[:n_on]
    if on.size < n_on:                       # rounding: pad rather than emit a short block
        on = np.concatenate([on, np.zeros(n_on - on.size, dtype=complex)])
    n_ramp = min(int(round(ramp_s * sample_rate)), n_on // 2)
    if n_ramp > 0:
        r = 0.5 * (1.0 - np.cos(np.pi * np.arange(n_ramp) / n_ramp))
        on[:n_ramp] *= r
        on[-n_ramp:] *= r[::-1]
    return np.concatenate([on, np.zeros(n_off, dtype=complex)])


def build_iq_block(args: argparse.Namespace) -> bytes:
    """The one repeatable IQ block for the chosen mode, as HackRF interleaved int8 bytes."""
    sr = int(args.sample_rate)
    if args.mode == "cw":
        z = _cw_block(args.offset, sr, args.amplitude)
    elif args.mode == "pulse":
        z = _pulse_block(args.offset, sr, args.amplitude, args.on_s, args.off_s, args.ramp_ms / 1000.0)
    elif args.mode == "pulse-noise":
        z = _pulse_noise_block(args.offset, args.noise_bw, sr, args.amplitude,
                               args.on_s, args.off_s, args.ramp_ms / 1000.0, args.noise_seed)
    else:  # noise
        z = _noise_block(args.offset, args.noise_bw, sr, args.amplitude, args.noise_block_s,
                         args.noise_seed)
    return complex_to_iq_bytes(z)


# --------------------------------------------------------------------------- #
# The single-instance lock.
# --------------------------------------------------------------------------- #
def acquire_lock() -> "object":
    """Take the exclusive transmit lock, or exit loudly if another instance holds it."""
    fh = open(LOCK_PATH, "w")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        raise SystemExit(
            f"REFUSING: another hackrf_interferer instance is already transmitting "
            f"(lock held on {LOCK_PATH}). Only one transmitter at a time.")
    fh.seek(0)
    fh.truncate()
    fh.write(f"pid={os.getpid()} started={time.time():.0f}\n")
    fh.flush()
    # Release + tidy on any normal exit; the OS releases it on a crash regardless.
    atexit.register(lambda: (_release_lock(fh)))
    return fh


def _release_lock(fh: "object") -> None:
    if getattr(fh, "closed", False):     # idempotent: release() then the atexit hook both call this
        return
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()
        os.unlink(LOCK_PATH)
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# Plan printing + the band-plan gate.
# --------------------------------------------------------------------------- #
def format_plan(args: argparse.Namespace, emission: Emission, num_samples: int,
                problems: list[str], bench_problem: str | None) -> str:
    seg = classify(emission.dial_hz)
    lines = [
        "=" * 72,
        "HackRF interferer — transmit plan",
        "=" * 72,
        f"  mode            : {args.mode}",
        f"  HackRF tuned to : {emission.dial_hz / 1e6:.6f} MHz (LO / DC spike sits here, 0 Hz audio)",
        f"  bench dial      : {BENCH_DIAL_HZ / 1e6:.6f} MHz"
        + ("" if bench_problem is None else "   <-- OFF BENCH"),
        f"  audio offset    : {args.offset:.0f} Hz  -> interferer RF at "
        f"{(emission.dial_hz + args.offset) / 1e6:.6f} MHz",
        f"  occupied band   : {emission.dial_hz / 1e6:.6f} .. {emission.hi_hz / 1e6:.6f} MHz "
        f"({emission.occupied_bw_hz:.0f} Hz, 99% power)",
        f"  segment         : {seg.name if seg else '<< outside every amateur segment >>'}",
        f"  TX VGA gain     : {args.tx_gain} dB (cap {MAX_TX_GAIN_DB} dB; RF amp OFF; whip VSWR — "
        f"see docstring)",
        f"  duration        : {args.duration:.1f} s  (num_samples -n {num_samples}, "
        f"firmware-enforced hard stop)",
        f"  sample rate     : {int(args.sample_rate)} Hz",
        f"  IQ amplitude    : {args.amplitude:.2f} of full scale",
    ]
    if args.mode == "pulse":
        period = args.on_s + args.off_s
        duty = 100.0 * args.on_s / period if period else 0.0
        lines += [
            f"  pulse           : ON {args.on_s:.3f} s / OFF {args.off_s:.3f} s "
            f"(period {period:.3f} s, duty {duty:.0f}%, ramp {args.ramp_ms:.0f} ms)",
            f"  N0-hide check   : lead silence is {LEAD_SILENCE_COHERENT_S:.2f} s coherent / "
            f"{LEAD_SILENCE_ROBUST_S:.2f} s robust; OFF {args.off_s:.3f} s "
            + ("COVERS a coherent gap" if args.off_s >= LEAD_SILENCE_COHERENT_S
               else "is SHORTER than the coherent gap — it will be partly measured as noise"),
        ]
    elif args.mode == "noise":
        lines += [f"  noise           : {args.noise_bw:.0f} Hz wide, block {args.noise_block_s:.1f} s "
                  f"repeated (seed {args.noise_seed})"]
    if args.offset > BENCH_PASSBAND_HZ and args.mode != "noise":
        lines.append(f"  WARNING         : offset {args.offset:.0f} Hz is above the ~{BENCH_PASSBAND_HZ:.0f} Hz "
                     f"USB passband; the victim RX filter may reject it")
    lines.append("-" * 72)
    if bench_problem is not None:
        lines.append(f"  bench freq      : REFUSED — {bench_problem}")
        lines.append("                    (pass --allow-off-bench to key here on purpose)")
    else:
        lines.append("  bench freq      : OK (on the bench dial)")
    if problems:
        lines.append("  BAND PLAN       : REFUSED")
        for p in problems:
            lines.append(f"                    - {p}")
    else:
        lines.append("  BAND PLAN       : PASS")
    lines.append("=" * 72)
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Transmit, fail-closed.
# --------------------------------------------------------------------------- #
def transmit(args: argparse.Namespace, iq: bytes, num_samples: int) -> int:
    """Key the HackRF for the bounded run. The child gets `-n num_samples` (a hard stop the firmware
    honours even if we die); a watchdog and a `finally` terminate it on timeout, signal or error."""
    fd, path = tempfile.mkstemp(suffix=".iq", prefix="hackrf_interf_", dir=args.workdir)
    with os.fdopen(fd, "wb") as f:
        f.write(iq)

    cmd = ["hackrf_transfer", "-t", path,
           "-f", str(int(args.dial)),
           "-s", str(int(args.sample_rate)),
           "-x", str(int(args.tx_gain)),
           "-a", "0",                       # RF amp OFF, always (whip VSWR)
           "-R",                            # repeat the block ...
           "-n", str(int(num_samples))]     # ... but stop at exactly this many samples
    if args.serial:
        cmd += ["-d", args.serial]

    proc: subprocess.Popen | None = None
    stop = threading.Event()

    def _terminate(reason: str) -> None:
        if proc is not None and proc.poll() is None:
            print(f"\n[interferer] stopping TX ({reason})", flush=True)
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()

    def _on_signal(signum, _frame):
        stop.set()
        _terminate(f"signal {signal.Signals(signum).name}")

    old_int = signal.signal(signal.SIGINT, _on_signal)
    old_term = signal.signal(signal.SIGTERM, _on_signal)
    try:
        print(f"[interferer] keying: {' '.join(cmd)}", flush=True)
        proc = subprocess.Popen(cmd)
        # Watchdog: even with -n bounding the child, kill it a little past the requested duration so a
        # stalled transfer cannot hold the carrier. This is the belt to -n's suspenders.
        deadline = time.monotonic() + float(args.duration) + 5.0
        while proc.poll() is None:
            if stop.is_set():
                break
            if time.monotonic() > deadline:
                _terminate("watchdog: past duration + 5 s")
                break
            time.sleep(0.1)
        rc = proc.wait() if proc.poll() is None else proc.returncode
        return int(rc or 0)
    finally:
        _terminate("cleanup")           # fail-closed: never leave the carrier up
        signal.signal(signal.SIGINT, old_int)
        signal.signal(signal.SIGTERM, old_term)
        try:
            os.unlink(path)
        except OSError:
            pass


# --------------------------------------------------------------------------- #
# CLI.
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Band-plan-gated HackRF interferer for the two-station bench.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--mode", required=True, choices=("cw", "pulse", "noise", "pulse-noise"),
                   help="cw: continuous carrier; pulse: gated carrier (kills ACQUISITION, not the "
                        "SNR estimate -- measured on the bench 2026-09-25); noise: continuous "
                        "band-limited noise, always visible in the lead gap; pulse-noise: GATED "
                        "band-limited noise, the only mode that can hide from the 0.3 s N0 gap "
                        "while jamming the payload")
    p.add_argument("--dial", type=float, default=BENCH_DIAL_HZ,
                   help="HackRF LO / bench dial, Hz")
    p.add_argument("--offset", type=float, default=1500.0,
                   help="audio offset of the carrier (cw/pulse) or noise centre (noise), Hz above the dial")
    p.add_argument("--duration", type=float, required=True, help="transmit duration, seconds")
    p.add_argument("--tx-gain", type=int, default=DEFAULT_TX_GAIN_DB,
                   help=f"HackRF TX VGA gain, dB (0-{MAX_TX_GAIN_DB}); keep low, whip VSWR")
    p.add_argument("--amplitude", type=float, default=DEFAULT_AMPLITUDE,
                   help="IQ fill fraction of full scale (headroom before the DAC clips)")
    p.add_argument("--sample-rate", type=float, default=DEFAULT_SAMPLE_RATE_HZ,
                   help="HackRF sample rate, Hz (>= 2 MHz)")
    # pulse
    p.add_argument("--on-s", type=float, default=2.0, help="[pulse] carrier ON per period, s")
    p.add_argument("--off-s", type=float, default=0.4,
                   help="[pulse] carrier OFF per period, s (>= the lead silence to hide from N0)")
    p.add_argument("--ramp-ms", type=float, default=3.0, help="[pulse] raised-cosine gate edge, ms")
    # noise
    p.add_argument("--noise-bw", type=float, default=2400.0, help="[noise] bandwidth, Hz")
    p.add_argument("--noise-block-s", type=float, default=2.0,
                   help="[noise] repeated block length, s")
    p.add_argument("--noise-seed", type=int, default=0, help="[noise] RNG seed")
    # safety / control
    p.add_argument("--serial", default=None, help="HackRF serial (-d), if more than one is attached")
    p.add_argument("--allow-off-bench", action="store_true",
                   help="permit a dial that is NOT the bench dial (guards against a typo)")
    p.add_argument("--workdir", default=None, help="where the temp .iq file is written")
    p.add_argument("--dry-run", action="store_true",
                   help="print the plan and band-plan verdict; transmit nothing")
    return p


def validate(args: argparse.Namespace) -> None:
    """Numeric guards that are refusals regardless of band plan (bad inputs, not bad frequencies)."""
    if args.duration <= 0:
        raise SystemExit("--duration must be positive")
    if args.duration > MAX_DURATION_S:
        raise SystemExit(f"--duration {args.duration:.0f} s exceeds the {MAX_DURATION_S:.0f} s cap "
                         f"(a jammer left running is the failure mode; re-invoke for more)")
    if not (0 <= args.tx_gain <= MAX_TX_GAIN_DB):
        raise SystemExit(f"--tx-gain must be 0..{MAX_TX_GAIN_DB} dB (whip VSWR — keep it low)")
    if args.sample_rate < MIN_SAMPLE_RATE_HZ:
        raise SystemExit(f"--sample-rate must be >= {MIN_SAMPLE_RATE_HZ} Hz (HackRF minimum)")
    if args.offset < 0:
        raise SystemExit("--offset must be >= 0 (the interferer sits in the USB passband above the dial)")
    if not (0.0 < args.amplitude <= 1.0):
        raise SystemExit("--amplitude must be in (0, 1]")
    if args.mode in ("pulse", "pulse-noise") and (args.on_s <= 0 or args.off_s < 0):
        raise SystemExit("--on-s must be > 0 and --off-s >= 0")
    if args.mode in ("noise", "pulse-noise") and args.noise_bw <= 0:
        raise SystemExit("--noise-bw must be > 0")


def main(argv: list[str] | None = None) -> int:
    load_dotenv()                     # FRACTOR_JURISDICTION, as every keying tool reads it
    args = build_parser().parse_args(argv)
    validate(args)

    emission = plan_emission(args.mode, args.dial, args.offset, args.noise_bw)
    problems = check_transmit(emission.dial_hz, emission.occupied_bw_hz,
                              emission_span_hz=emission.span_hz,
                              jurisdiction=declared_jurisdiction())
    bench_problem = bench_frequency_problem(args.dial)
    num_samples = int(round(args.duration * args.sample_rate))

    print(format_plan(args, emission, num_samples, problems, bench_problem))

    # Gate order: band plan is absolute; the bench-frequency gate is overridable but loud.
    if problems:
        print("\nREFUSED by the band plan. Nothing transmitted.", file=sys.stderr)
        return 2
    if bench_problem is not None and not args.allow_off_bench:
        print(f"\nREFUSED: {bench_problem}. Pass --allow-off-bench to key here on purpose "
              f"(the band plan already passed). Nothing transmitted.", file=sys.stderr)
        return 3
    if bench_problem is not None and args.allow_off_bench:
        print(f"\n!! --allow-off-bench: keying OFF the bench dial ({bench_problem}). "
              f"The band plan passed, but confirm this is intended.", flush=True)

    if args.dry_run:
        print("\n--dry-run: transmitting nothing.")
        return 0

    lock = acquire_lock()
    try:
        iq = build_iq_block(args)
        rc = transmit(args, iq, num_samples)
        print(f"[interferer] done (hackrf_transfer rc={rc})")
        return rc
    finally:
        _release_lock(lock)


if __name__ == "__main__":
    raise SystemExit(main())
