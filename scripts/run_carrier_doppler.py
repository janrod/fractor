#!/usr/bin/env python3
"""Measure a real HF path from a standard time station's carrier (PRD §5.1).

The passive leg of the channel-sounding campaign
(`docs/reference/prd_channel_sounding.md`): record a continuously-transmitted,
atomic-referenced carrier on a GPS-disciplined public KiwiSDR, and read the
path off it — bulk Doppler shift, Doppler spread, fading statistics, coherence
time. No transmission, no licence exposure, and it debugs the whole extraction
pipeline on free signals before the active leg keys a transmitter.

    # what the directory says is available, and which receivers to use
    python3 scripts/kiwi_directory.py --fetch --grid PM95tq --gps-only

    # record 5 minutes of BPM on 10 MHz from a chosen receiver, then measure
    python3 scripts/run_carrier_doppler.py --server kiwi.example.net --station bpm10 \\
        --seconds 300

    # re-measure a capture already on disk (no network)
    python3 scripts/run_carrier_doppler.py --replay capture.wav

Two settings are load-bearing and both are about not measuring the receiver
instead of the channel (PRD §8.1):

* **AGC off.** `kiwirecorder`'s ``-g/--agc-gain`` turns AGC off when given a
  fixed gain. With AGC on, the recorded envelope is the gain control's response
  and every fading statistic is fiction — the single most likely way to get a
  clean, confident, meaningless answer here.
* **Noise blanker off.** It is off by default in `kiwirecorder` and this harness
  never enables it; a blanker reshapes exactly the envelope excursions that
  carry the fading statistics.
"""
from __future__ import annotations

import argparse
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from radio.sdr_rx import (  # noqa: E402
    capture_continuity,
    gps_timestamps,
    read_iq_wav,
)
from modem.carrier_channel import (  # noqa: E402
    carrier_gain,
    carrier_presence_db,
    find_carrier_hz,
    max_resolvable_spread_hz,
    measure_carrier_channel,
    spread_is_resolvable,
)

KIWIRECORDER = Path.home() / "Dev" / "kiwiclient" / "kiwirecorder.py"

# Gain-process rate, and why it is not the module default of 200 Hz: WWV/WWVH
# carry their time code on a 100 Hz subcarrier, whose AM sidebands sit at +/-100
# Hz from the carrier. A +/-100 Hz passband folds that modulation into the
# "fading" we measure. 100 Hz here means +/-50 Hz, clear of the subcarrier.
#
# What that costs: a Gaussian spectrum of 2-sigma width fd occupies about
# +/-1.5*fd (3 sigma), so +/-50 Hz holds spreads to fd ~ 33 Hz. That covers
# every path these passive legs reach (mid-latitude and trans-equatorial, where
# fd is order 0.1-3 Hz) but leaves little margin at the ~30 Hz auroral class.
# An auroral path wants --gain-fs raised, which means a station with no 100 Hz
# subcarrier to collide with — RWM or BPM, not WWV/WWVH.
DEFAULT_GAIN_FS = 100.0


@dataclass(frozen=True)
class Station:
    """A continuously-transmitting standard-frequency carrier."""

    name: str
    freq_hz: float
    site: str
    lat: float
    lon: float
    """Transmitter position. The path being measured runs from HERE to the
    receiver, so this — not the operator's QTH — is the origin of the distance
    axis. One transmitter heard on many receivers is a distance ladder of real
    paths, obtained without transmitting anything (PRD §5)."""
    shared: bool
    """True when other time stations transmit on this same frequency.

    A shared channel gives a *superposition* of paths, not one path: two
    carriers at slightly different Doppler beat against each other and the
    estimators will report something confident and meaningless. Prefer an
    unshared frequency; if you use a shared one, say so in the results.
    """

    modulation_hz: float | None = None
    """Spacing of the station's own modulation sidebands, if it has any near the
    carrier.

    Measured, not assumed, and it inverted the expectation. **RWM's 10 Hz pulse
    train puts sidebands only 3.8 dB below its carrier** (2026-09-18, Taldom ->
    Tokyo), so a +/-50 Hz passband admits +/-10, 20, 30 and 40 Hz and the spread
    estimate reads 13 Hz of pure modulation. BPM on the same night measured
    -45 dB at 10 Hz — clean. So the frequency chosen for being *unshared* is the
    contaminated one, and the shared frequency is the usable one.

    WWV/WWVH carry a 100 Hz time-code subcarrier, which is what the default
    +/-50 Hz passband was already sized to clear.
    """


def station_gain_fs(station: "Station", default: float) -> float:
    """Passband for this station's gain process, narrow enough to exclude its
    own modulation.

    A sideband at +/-M Hz needs the half-band below about 0.7*M to be excluded
    with margin. The cost is the fastest fading still measurable: a +/-6 Hz band
    holds a Gaussian spectrum of 2-sigma width up to about 4 Hz, so a genuinely
    auroral path would be clipped and must be measured on a clean carrier.
    """
    if not station.modulation_hz:
        return default
    return min(default, 1.4 * station.modulation_hz)


# Frequencies are the stations' published carriers; positions are the transmitter
# sites, to a fraction of a degree — enough for a distance axis binned in hundreds
# of km, and not offered as anything finer.
_BPM = (34.95, 109.54)      # Pucheng, Shaanxi
_RWM = (56.73, 37.63)       # Taldom, near Moscow
_WWV = (40.68, -105.04)     # Fort Collins, Colorado
_WWVH = (21.99, -159.76)    # Kekaha, Kauai
_HLA = (36.39, 127.37)      # Daejeon

STATIONS: dict[str, Station] = {
    "hla5": Station("HLA", 5.000e6, "Daejeon, South Korea", *_HLA, True),
    "bpm5": Station("BPM", 5.000e6, "Pucheng, China", *_BPM, True),
    "bpm10": Station("BPM", 10.000e6, "Pucheng, China", *_BPM, True),
    "bpm15": Station("BPM", 15.000e6, "Pucheng, China", *_BPM, True),
    "rwm4996": Station("RWM", 4.996e6, "Taldom, Russia", *_RWM, False, 10.0),
    "rwm9996": Station("RWM", 9.996e6, "Taldom, Russia", *_RWM, False, 10.0),
    "rwm14996": Station("RWM", 14.996e6, "Taldom, Russia", *_RWM, False, 10.0),
    "wwvh5": Station("WWVH", 5.000e6, "Kauai, Hawaii", *_WWVH, True, 100.0),
    "wwvh10": Station("WWVH", 10.000e6, "Kauai, Hawaii", *_WWVH, True, 100.0),
    "wwvh15": Station("WWVH", 15.000e6, "Kauai, Hawaii", *_WWVH, True, 100.0),
    "wwv20": Station("WWV", 20.000e6, "Fort Collins, Colorado", *_WWV, False, 100.0),
    "wwv25": Station("WWV", 25.000e6, "Fort Collins, Colorado", *_WWV, False, 100.0),
}


def record_command(server: str, freq_hz: float, seconds: float, out_dir: Path,
                   agc_gain: int, port: int = 8073,
                   station_label: str = "fractor") -> list[str]:
    """The kiwirecorder invocation for one capture.

    ``-m iq`` with ``-w`` gives complex baseband with GNSS timestamps applied at
    the receiver, so the proxy hosts' network jitter cannot corrupt timing.
    ``-g`` is what turns AGC off; it is not optional here (module docstring).
    """
    return [
        sys.executable, str(KIWIRECORDER),
        "-s", server, "-p", str(port),
        "-f", f"{freq_hz / 1e3:.3f}",     # kiwirecorder takes kHz
        "-m", "iq", "-w",
        "-g", str(agc_gain),              # fixed gain => AGC off
        "-q",                             # it prints a line per 512-sample block
        "--tlimit", str(int(seconds)),
        "--station", station_label,
        # Absolute: kiwirecorder runs with its own directory as cwd, so a relative
        # path here writes the capture next to the tool instead of into results/.
        "-d", str(Path(out_dir).resolve()),
    ]


# Absolute floor for the lag fits to run at all. This is NOT the quality gate: it
# is rate-dependent, and a narrow passband (needed for a station with its own
# modulation) legitimately yields a few hundred snapshots of a perfectly good
# record. The quality gate is MIN_FADES below, which is rate-independent.
# The floor exists because a truncated record once produced "Doppler shift
# 9.221 Hz" from 5 snapshots, with no outward sign of being nonsense.
MIN_SNAPSHOTS = 200

# Independent fades (duration / coherence time) below which no spread estimate is
# worth reporting. modem.carrier_channel.spread_precision measures the p10-p90 band
# at 0.15-1.26x the estimate at five fades — i.e. it can read 0.0 for a genuinely
# fading path — so five is a floor and not a target.
MIN_FADES = 5.0

# Largest offset from nominal that can be ionospheric Doppler rather than another
# signal in the passband. Doppler is (v/c)*f_carrier, and ionospheric reflectors
# move at up to a few hundred m/s, so at HF a genuine shift is a few Hz — 10 Hz
# at 5 MHz would need 600 m/s. Anything further out is an interferer.
#
# Measured why this is not hypothetical: the Fairbanks 5.000 MHz captures are
# dominated by a signal 39 Hz below nominal. With a +/-50 Hz passband admitting
# it, find_carrier_hz picked it as "the carrier" and the shift estimate reported
# -3.83 Hz at 115 sigma — the most dramatic number in the campaign, and an
# artifact.
MAX_PLAUSIBLE_SHIFT_HZ = 10.0


def shift_agrees_with_peak(peak_hz: float | None, shift_hz: float | None,
                           spread_hz: float | None) -> bool:
    """Do the two independent estimates of the carrier's offset agree?

    The spectral peak and the lag-domain shift measure the same quantity by
    different means, so a disagreement means something OTHER than the carrier is
    in the passband — an interferer strong enough to rotate the autocorrelation
    without necessarily dominating the spectrum.

    The scale is the spread: a skewed Doppler spectrum legitimately puts its mode
    and its centroid apart by a fraction of its own width. Measured on real
    captures, the credible ones agree to 0.03-0.34 Hz against spreads of
    0.14-2.0 Hz (0.02-0.17x), while a contaminated one disagreed by 3.79 Hz
    against a 0.42 Hz spread — nine times its own width.

    This is the same "two methods must agree" check that made the first clean
    result believable, applied as a gate rather than read by eye.
    """
    if peak_hz is None or shift_hz is None:
        return True                     # nothing to cross-check
    scale = max(0.5, 2.0 * (spread_hz or 0.0))
    return abs(peak_hz - shift_hz) <= scale

# Carrier-to-floor below which the capture is treated as empty. An actual empty
# channel measured 10.9 dB (RWM 9.996 MHz into Tokyo, no propagation); a present
# carrier stands tens of dB clear, so 20 dB separates them with room to spare.
MIN_PRESENCE_DB = 20.0

# Coefficient of variation of a Rayleigh envelope: sqrt(4/pi - 1). This is the
# AGC check PRD §8.1 asks for, and it works because it is a *shape* statistic
# with a closed-form value — a gain control flattens the envelope and drives the
# cv toward 0 while leaving every other number looking entirely ordinary.
# Measured on the first good capture (BPM 10 MHz into Tokyo, 180 s, AGC off):
# cv = 0.497 against the theoretical 0.523.
RAYLEIGH_CV = float(np.sqrt(4.0 / np.pi - 1.0))


def report(iq: np.ndarray, fs: float, gain_fs: float, nominal_hz: float = 0.0,
           cont: dict | None = None) -> int:
    """Measure one capture and print it. Returns a process exit status."""
    m = measure_carrier_channel(iq, fs, nominal_hz, gain_fs=gain_fs)
    peak = find_carrier_hz(iq, fs, search_hz=gain_fs / 2)
    presence = carrier_presence_db(iq, fs, nominal_hz, search_hz=gain_fs / 2)
    g, _dt = carrier_gain(iq, fs, nominal_hz, gain_fs=gain_fs)
    env = np.abs(g)

    print(f"  capture        {iq.size} samples @ {fs:.0f} Hz = {iq.size / fs:.1f} s")
    print(f"  gain process   {m.n_snapshots} snapshots @ {m.gain_fs_hz:.1f} Hz")
    print(f"  carrier peak   {peak:+.3f} Hz from nominal, {presence:.1f} dB over the floor")
    print(f"  Doppler shift  {_fmt(m.doppler_shift_hz, 'Hz', 3)}")
    print(f"  Doppler spread {_fmt(m.doppler_spread_hz, 'Hz (2-sigma)', 3)}")
    print(f"  coherence time {_fmt(m.coherence_time_s, 's', 3)}")
    print(f"  Rician K       {_fmt(m.rician_k_db, 'dB', 1)}"
          "   (< ~-3 dB reads as Rayleigh, see modem.carrier_channel.rician_k)")
    cv = env.std() / max(env.mean(), 1e-12)
    print(f"  envelope       mean {env.mean():.4f}  cv {cv:.3f} "
          f"(Rayleigh {RAYLEIGH_CV:.3f})")
    if cont is not None:
        state = {True: "contiguous", False: "HAS GAPS", None: "unknown"}[cont["contiguous"]]
        print(f"  continuity     {state}: {cont['n_stamps']} GNSS stamps span "
              f"{cont['span_s']:.1f} s for {cont['data_s']:.1f} s of audio"
              if cont["span_s"] is not None else "  continuity     no GNSS stamps")

    if cont is not None and cont["contiguous"] is False:
        print("\n  NO MEASUREMENT — the GNSS stamps span more wall time than there is"
              "\n  audio, so the record has hidden gaps and the lag spacing is wrong.")
        return 1
    if cv < 0.25 * RAYLEIGH_CV:
        print("\n  WARNING: the envelope is far flatter than Rayleigh. The usual cause is"
              "\n  receiver AGC left on, which measures the gain control and not the path"
              "\n  (PRD §8.1). Check that -g/--agc-gain was passed to the capture.")
    if (m.doppler_spread_hz is not None
            and not spread_is_resolvable(m.doppler_spread_hz, gain_fs)):
        print(f"\n  NO MEASUREMENT — {m.doppler_spread_hz:.1f} Hz is past the "
              f"{max_resolvable_spread_hz(gain_fs):.0f} Hz this\n  {gain_fs:.0f} Hz gain "
              f"process can resolve, so the number is the analysis band and not\n  the "
              f"channel. An empty channel still yields a gain process, and white noise\n"
              f"  decorrelates in one sample.")
        return 1
    if presence < MIN_PRESENCE_DB:
        print(f"\n  NO CARRIER — {presence:.1f} dB over the floor, below the "
              f"{MIN_PRESENCE_DB:.0f} dB gate. Every number above is noise.")
        return 1
    if m.n_snapshots < MIN_SNAPSHOTS:
        print(f"\n  NO MEASUREMENT — {m.n_snapshots} snapshots is below the "
              f"{MIN_SNAPSHOTS} the fit needs.")
        return 1
    fades = (m.duration_s / m.coherence_time_s) if m.coherence_time_s else None
    if fades is not None and fades < MIN_FADES:
        print(f"\n  NOT REPORTABLE — {fades:.1f} independent fades, below {MIN_FADES:.0f}. "
              f"\n  At that count the estimate's band spans 0.15-1.26x and can read 0.0 "
              f"on a fading path.")
        return 1
    if m.doppler_shift_hz is None and m.doppler_spread_hz is None:
        print("\n  NO MEASUREMENT — too short, too weak, or no carrier present.")
        return 1
    if abs(peak) > gain_fs / 4:
        print(f"\n  WARNING: carrier is {peak:+.1f} Hz off nominal, near the passband edge."
              "\n  Check the dial and the station's frequency before trusting this.")
    return 0


def _fmt(v: float | None, unit: str, places: int) -> str:
    if v is None:
        return "unknown"
    if not np.isfinite(v):
        return "0 (Rayleigh)" if v < 0 else "unbounded"
    return f"{v:+.{places}f} {unit}" if v < 0 else f"{v:.{places}f} {unit}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--replay", help="measure an existing IQ .wav instead of recording")
    ap.add_argument("--server", help="KiwiSDR host (from scripts/kiwi_directory.py)")
    ap.add_argument("--port", type=int, default=8073)
    ap.add_argument("--station", choices=sorted(STATIONS), help="which time station")
    ap.add_argument("--freq-hz", type=float, help="carrier frequency, overriding --station")
    ap.add_argument("--seconds", type=float, default=300.0)
    ap.add_argument("--agc-gain", type=int, default=60,
                    help="fixed receiver gain; giving this is what disables AGC")
    ap.add_argument("--gain-fs", type=float, default=DEFAULT_GAIN_FS)
    ap.add_argument("--out-dir", default="results/carrier_doppler")
    ap.add_argument("--list", action="store_true", help="list the known stations and exit")
    ap.add_argument("--dry-run", action="store_true", help="print the capture command only")
    args = ap.parse_args(argv)

    if args.list:
        print(f"{'key':<10} {'station':<6} {'MHz':>8}  {'lat':>7} {'lon':>8}  site")
        for key, st in sorted(STATIONS.items(), key=lambda kv: kv[1].name):
            shared = "  (shared frequency — superposed paths)" if st.shared else ""
            print(f"{key:<10} {st.name:<6} {st.freq_hz / 1e6:>8.3f}  "
                  f"{st.lat:>7.2f} {st.lon:>8.2f}  {st.site}{shared}")
        return 0

    if args.replay:
        iq, fs = read_iq_wav(args.replay)
        print(f"{args.replay}")
        return report(iq, fs, args.gain_fs,
                      cont=capture_continuity(args.replay, fs, iq.size))

    if not args.server:
        ap.error("give --server (or --replay a capture, or --list)")
    if args.freq_hz is None and not args.station:
        ap.error("give --station or --freq-hz")
    freq = args.freq_hz if args.freq_hz is not None else STATIONS[args.station].freq_hz
    if args.station and STATIONS[args.station].shared:
        print(f"NOTE: {args.station} shares its frequency with other time stations; "
              "the result is a superposition of paths, not one path.")

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cmd = record_command(args.server, freq, args.seconds, out, args.agc_gain, port=args.port,
                         station_label=args.station or f"{freq / 1e6:.3f}MHz")
    print(" ".join(cmd))
    if args.dry_run:
        return 0
    if not KIWIRECORDER.exists():
        print(f"kiwirecorder not found at {KIWIRECORDER} — clone jks-prv/kiwiclient", file=sys.stderr)
        return 2

    before = set(out.glob("*.wav"))
    proc = subprocess.run(cmd, cwd=KIWIRECORDER.parent)
    if proc.returncode != 0:
        print(f"kiwirecorder exited {proc.returncode}", file=sys.stderr)
        return proc.returncode
    new = sorted(set(out.glob("*.wav")) - before)
    if not new:
        print("no capture was written", file=sys.stderr)
        return 1
    status = 0
    for wav in new:
        print(f"\n{wav}")
        iq, fs = read_iq_wav(wav)
        status |= report(iq, fs, args.gain_fs,
                         cont=capture_continuity(wav, fs, iq.size))
    return status


if __name__ == "__main__":
    sys.exit(main())
