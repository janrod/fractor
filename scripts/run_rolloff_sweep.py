#!/usr/bin/env python3
"""What does tightening the RRC roll-off actually buy, and what does it cost?

Speed roadmap lever 4 (`docs/archive/project_tracker.md`). The transmit filter is a root-raised
cosine at beta = 0.35 (`modem.passband.PassbandModem.rolloff`), a value inherited from
convention rather than chosen here. An RRC occupies ``symbol_rate * (1 + beta)``, so beta
0.35 -> 0.15 narrows a 2400-baud signal from 3240 Hz to 2760 Hz nominal: ~1.17x the bits per
Hz for one constant, and it brings the occupied band inside a standard SSB channel. That
matters more than a raw throughput gain, because the position Fractor has to defend is
spectral: we chose ~29% more bandwidth than VARA and deliver less per Hz
(`docs/archive/project_tracker.md`).

The tracker calls this "×1.12 spectral efficiency at zero throughput cost". The second half
of that is an assumption, and this script exists to test it rather than repeat it. Matched
RRC at transmitter and receiver is Nyquist-ISI-free at *any* roll-off, so in theory nothing
is lost. Three things can still bite, and all three are measured here:

1. **Truncation.** The RRC impulse response gets longer as beta shrinks, so a filter spanning
   a fixed number of symbols truncates more of it and the ISI-free property degrades. Span is
   swept alongside beta rather than held at its default, because holding it fixed would
   measure the truncation and blame the roll-off.
2. **Peak-to-average ratio.** A tighter filter rings harder, and PAPR is not free on an SSB
   transmitter: it is paid as PA backoff, i.e. less average power for the same peak, i.e.
   worse SNR at the far end. A spectral gain bought with a PAPR rise is partly an accounting
   trick, so the sweep reports PAPR in dB next to the bandwidth.
3. **Decode.** The end-to-end check — the same frames through the real passband chain and a
   Watterson channel — because the first two are proxies and this is the actual question.

Bandwidth is measured from a Welch PSD of real transmitted audio, not from ``(1 + beta)``:
the formula describes an untruncated filter and the link transmits a truncated one. Three
conventions are reported, since the incumbents do not agree: −26 dB (what VARA and ARDOP
quote), 99% power, and −3 dB.

Bandwidth and PAPR are measured by `modem.spectrum`, which is validated against closed-form
RRC properties (`modem/tests/test_spectrum.py`) — notably that the −3 dB width is the symbol
rate at *every* roll-off, since an RRC is 1/sqrt(2) at Nyquist by construction. This script is
also the reproduction harness for the occupied-bandwidth figure quoted in
`docs/archive/capability_audit.md` §4, which until now had none.

Usage:
    python scripts/run_rolloff_sweep.py                 # bandwidth + PAPR only (seconds)
    python scripts/run_rolloff_sweep.py --blocks 32     # ...and end-to-end FER
See docs/RESULTS.md, docs/archive/project_tracker.md (speed roadmap lever 4).
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
from scipy.signal import hilbert

from arq.rate_control import DEFAULT_LADDER
from channel_sim import get_profile
from channel_sim.awgn import add_snr4k_noise, tx_power
from channel_sim.watterson import WattersonChannel
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.spectrum import occupied_bandwidth, papr_db
from modem.turbo_qam import build_qam_link

# The SHIPPED baud, read from the modem rather than retyped: this script is the canonical
# measurement behind `radio.band_plan.STATION_OBW_HZ`, so a hardcoded rate would keep
# measuring a waveform the project no longer transmits. It read 2400.0 until 2026-09-21.
SYMBOL_RATE = PassbandModem().symbol_rate


def measure_fer(link_cfg, beta: float, span: int, profile: str, snr4k_db: float,
                n_blocks: int, seed: int,
                symbol_rate: float = SYMBOL_RATE) -> tuple[float, float]:
    """End-to-end FER through the real passband chain at one roll-off. Returns (fer, info_bps).

    The full chain, not just the filter: acquisition preamble, passband up/down conversion,
    a Watterson channel at the audio rate, and the turbo decoder. A roll-off that looks fine
    on a PSD but breaks timing recovery would show up only here.
    """
    turbo = build_qam_link(link_cfg)
    pm = PassbandModem(symbol_rate=symbol_rate, rolloff=beta, span=span)
    ota = OTALink(turbo, pm, OTALinkConfig())
    P = get_profile(profile)
    errs = 0
    for b in range(n_blocks):
        rng = np.random.default_rng(seed + b)
        m = rng.integers(0, 2, turbo.code.k)
        audio, meta = ota.transmit(m)
        # The SNR reference is the TRANSMIT power, measured before the channel
        # (channel_sim.awgn.tx_power); referencing the faded power divides the
        # flat-fading outage out of the curve (review 2026-09-05 R3).
        p_tx = tx_power(audio)
        # Real passband audio must be bracketed by its analytic signal before the
        # complex tap process: Re{g * x} for real x is Re(g) * x, which drops half the
        # average power `normalize_power=True` promises (measured 2.8 dB on `good`).
        # The pre-P1 faded-power reference divided that loss out of the label; the
        # transmit-power reference exposes it (P1 final review, must-fix 1). This is the
        # same bracket channel_sim.profiles._watterson_real and the OTA harnesses use.
        faded = WattersonChannel(P, fs=pm.audio_fs, rng=rng).apply(
            hilbert(audio.astype(float)))
        faded = np.real(faded)
        # Noise referenced to the same 4 kHz band the ladder's SNR figures use, so the x-axis
        # here means what it means everywhere else in this project. This is REAL audio at
        # pm.audio_fs, so the band is fs/2 -- the pre-P1 line used the SYMBOL rate's factor
        # on 48 kHz audio and ran 7.78 dB easier than its label (review R3, item 1.2).
        y, _n_p = add_snr4k_noise(faded, p_tx, snr4k_db, pm.audio_fs, rng)
        try:
            res, _info = ota.receive(y, meta, true_message=m)
            errs += int(np.any(res.message_bits != m))
        except (AttributeError, TypeError):
            # Harness/API drift must fail loudly — swallowing it once turned an interface
            # change into FER 1.000 at every beta, baseline included (2026-08-28).
            raise
        except Exception:
            errs += 1     # a frame the receiver could not even acquire is a lost frame
    info_bps = turbo.code.k / turbo.frame_symbols() * symbol_rate
    return errs / n_blocks, info_bps


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--betas", nargs="*", type=float,
                    default=[0.35, 0.30, 0.25, 0.20, 0.15, 0.10])
    ap.add_argument("--spans", nargs="*", type=int, default=[10, 16, 24],
                    help="RRC one-sided span in symbols (swept: truncation grows as beta falls)")
    ap.add_argument("--symbols", type=int, default=20000,
                    help="symbols per frame for the PSD measurement")
    ap.add_argument("--baud", type=float, default=SYMBOL_RATE,
                    help="symbol rate to measure (default: the shipped PassbandModem rate). "
                         "Occupied bandwidth scales with it, so a candidate geometry is "
                         "measured here and not inferred.")
    ap.add_argument("--blocks", type=int, default=0,
                    help="end-to-end FER blocks per point (0 = spectrum/PAPR only)")
    ap.add_argument("--baseline-beta", type=float, default=0.35,
                    help="roll-off the 'vs' column compares against (the shipped default)")
    ap.add_argument("--profile", default="good")
    ap.add_argument("--snr", type=float, default=18.0, help="SNR@4k for the FER check, dB")
    ap.add_argument("--seed", type=int, default=20260826)
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    args = ap.parse_args(argv)
    symbol_rate = float(args.baud)
    # The rung's throughput scales EXACTLY with the symbol rate, so a bps/Hz column measured at
    # `--baud` must use the bps THAT baud produces, not the shipped ladder constant. Using the
    # constant made a 2400-baud control read 1.175 bps/Hz — a 2000-baud rate over a 2400-baud
    # bandwidth — instead of 1.409, and so turned a 3% LOSS of spectral efficiency into an
    # apparent 16% gain. At the default baud this is the identity.
    info_bps_at_baud_factor = symbol_rate / PassbandModem().symbol_rate
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    args.outdir.mkdir(parents=True, exist_ok=True)

    top = next(p for p in DEFAULT_LADDER if p.name == "turbo-good-16qam-r35-4344bps")
    info_bps = top.info_bps * info_bps_at_baud_factor
    rng = np.random.default_rng(args.seed)
    # A real 16-QAM symbol stream, not a tone or noise: the PSD of the shaped signal is what
    # occupies the channel, and the top rung is the operating point the bandwidth claim is
    # made at (a spectral-efficiency figure is meaningless without naming its rung).
    syms = (rng.choice([-3, -1, 1, 3], args.symbols)
            + 1j * rng.choice([-3, -1, 1, 3], args.symbols))
    syms = syms / np.sqrt(np.mean(np.abs(syms) ** 2))

    print(f"RRC roll-off sweep — {args.symbols} 16-QAM symbols at {symbol_rate:.0f} baud, "
          f"rung {top.name} ({info_bps:.0f} info bps at this baud)")
    print(f"Nominal occupied band is symbol_rate*(1+beta); measured is a Welch PSD of the "
          f"real transmitted audio.\n")
    print(f"  {'beta':>5} {'span':>4}  {'nominal':>8} {'−26 dB':>8} {'99% pwr':>8} "
          f"{'−3 dB':>7}  {'PAPR':>6}  {'bps/Hz':>7}  {'vs %.2f' % args.baseline_beta:>7}")

    out = {"rung": top.name, "symbol_rate": symbol_rate, "info_bps": info_bps, "symbols": args.symbols,
           "evidence": "sim", "snr_convention": "transmit_power", "points": {}}
    base = None
    for span in args.spans:
        for beta in args.betas:
            pm = PassbandModem(symbol_rate=symbol_rate, rolloff=beta, span=span)
            audio = pm.to_audio(syms)
            bw = occupied_bandwidth(audio, pm.audio_fs)
            pk = papr_db(audio)
            eff = info_bps / bw["bw26_hz"] if bw["bw26_hz"] else float("nan")
            if base is None and span == args.spans[0] \
                    and abs(beta - args.baseline_beta) < 1e-9:
                base = eff
            rel = eff / base if base else float("nan")
            nominal = symbol_rate * (1 + beta)
            print(f"  {beta:>5.2f} {span:>4}  {nominal:>8.0f} {bw['bw26_hz']:>8.0f} "
                  f"{bw['bw99_hz']:>8.0f} {bw['bw3_hz']:>7.0f}  {pk:>5.1f}dB  "
                  f"{eff:>7.3f}  {rel:>6.2f}x")
            out["points"][f"span{span}/beta{beta}"] = {
                **bw, "papr_db": pk, "bps_per_hz": eff, "nominal_hz": nominal}
        print()

    if args.blocks:
        print(f"End-to-end FER through the passband chain — {args.profile} @ "
              f"{args.snr:+.0f} dB SNR@4k, {args.blocks} blocks/point")
        print(f"  {'beta':>5} {'span':>4}  {'FER':>6}")
        for span in args.spans:
            for beta in args.betas:
                fer, _ = measure_fer(top.turbo_config, beta, span, args.profile,
                                     args.snr, args.blocks, args.seed, symbol_rate)
                print(f"  {beta:>5.2f} {span:>4}  {fer:>6.3f}", flush=True)
                out["points"][f"span{span}/beta{beta}"]["fer"] = fer
            print()
    else:
        print("Spectrum and PAPR only. Re-run with --blocks N for the end-to-end check —\n"
              "a narrower spectrum is not a gain until the decoder is shown to survive it.")

    dst = args.outdir / "rolloff_sweep.json"
    dst.write_text(json.dumps(out, indent=2, default=float))
    print(f"Summary written to {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
