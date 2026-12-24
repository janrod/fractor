#!/usr/bin/env python3
"""Does a surface winner survive the STATION CHAIN, or only the bare link?

The FER surface prices rungs through ``build_qam_link`` -- modulate, channel, demodulate,
with the frame handed to the receiver already located. The deployable does not have that.
It keys audio through ``RungLink``: a passband modem, a real acquisition preamble that has
to *find* the frame, and a carrier offset to estimate and remove. That gap has killed a
surface winner before -- ``wide-16qam`` won the surface and then went **0/6** through the
chain -- which is why a surface result is a hypothesis about the deployable rather than a
property of it.

C2b's AWGN column makes ``lean-64qam-r34`` the decisive goodput winner from +14 dB up
(3988 bps, 1.70x the error-free pick, 100% of bootstrap resamples). This asks the next
question, and it needs no radio: **does it still decode once it has to acquire?**

The candidate is injected as an extra ``OperatingPoint`` **in-process only**. Nothing is
written to ``arq.rate_control``; ``DEFAULT_LADDER`` on disk is untouched and no ``rate_idx``
moves, so this is a bench instrument and not a ladder change. The same trick is what the
2026-09-07 OLLA experiment used to re-add the wide rungs.

Usage::

    python scripts/run_candidate_through_chain.py --candidates lean-64qam-r34 --trials 24
    python scripts/run_candidate_through_chain.py --cfo-hz 8 --snr=+14,+16,+18
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from arq import rate_control  # noqa: E402
from arq.rate_control import OperatingPoint  # noqa: E402
from scipy.signal import hilbert  # noqa: E402

from channel_sim import get_profile  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from channel_sim.watterson import WattersonChannel  # noqa: E402


def _campaign():
    """The candidate rung definitions, from the surface campaign itself.

    Imported rather than restated: the point is to fly *the same config* the surface
    measured, and a second copy of the geometry is how the two quietly diverge.
    """
    spec = importlib.util.spec_from_file_location(
        "_camp", _REPO / "scripts" / "run_goodput_selection_campaign.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_camp"] = mod
    spec.loader.exec_module(mod)
    return mod


def inject(candidate_names: list[str], tap_lead: int = 0) -> dict[str, int]:
    """Append candidates to the in-memory ladder; return name -> rate_idx.

    ``tap_lead`` is C2b's second column. ``QAMTurboConfig.tap_lead`` already exists and
    defaults to 0 -- the strictly causal fit that biases the receiver into the one
    direction its own estimator cannot represent -- and it is threaded to both the
    channel estimate and the equalizer, so setting it here is self-consistent.
    Making a non-zero value the DEFAULT is the owner gate; measuring it is not.
    """
    camp = _campaign()
    by_name = {r.name: r for r in camp.RUNGS}
    missing = [n for n in candidate_names if n not in by_name]
    if missing:
        raise SystemExit(f"unknown candidate(s): {missing}\n"
                         f"available: {sorted(by_name)}")
    idx = {}
    for name in candidate_names:
        rung = by_name[name]
        cfg = rung.config()
        if tap_lead:
            cfg.tap_lead = int(tap_lead)
        op = OperatingPoint(
            name=f"bench-{name}", mode="turbo", info_bps=0.0, snr_floor_db=99.0,
            regimes=(), turbo_config=cfg, robust_config=None,
            max_doppler_hz=None, hardware_class=None, goodput_only=True,
            fer_key=None, block_bits=None, frame_airtime_s=None,
            note="in-process bench injection; never on the wire",
        )
        rate_control.DEFAULT_LADDER = tuple(rate_control.DEFAULT_LADDER) + (op,)
        idx[name] = len(rate_control.DEFAULT_LADDER) - 1
    # arq.phy resolves the ladder at call time through arq.rate_control, but rebind any
    # module that captured it at import so the injection is visible everywhere.
    import arq.phy as phy
    if hasattr(phy, "DEFAULT_LADDER"):
        phy.DEFAULT_LADDER = rate_control.DEFAULT_LADDER
    return idx


def run(rate_idx: int, snrs, trials: int, cfo_hz: float, seed: int,
        profile: str | None = None) -> list[dict]:
    from arq.phy import RungLink

    link = RungLink(rate_idx)
    fs = float(link.fs)
    k = link.k
    rows = []
    for snr in snrs:
        ok = 0
        for t in range(trials):
            rng = np.random.default_rng((seed, t, int(snr * 10) + 1000))
            msg = rng.integers(0, 2, k).astype(int)
            audio = link.transmit_burst([msg])
            # A carrier offset the receiver must estimate and remove. The station meets
            # one on every contact; the surface never does.
            #
            # Via the ANALYTIC signal, and that is not a nicety. Multiplying a REAL
            # passband signal by a complex exponential and taking `.real` produces the
            # sum of an up-shifted and a down-shifted copy -- the image cancels the
            # wanted signal and nothing decodes. This harness did exactly that in its
            # first draft and reported 0/4 for `lean-16qam-r35`, an in-ladder rung, at
            # +22 dB; the known-good control is what caught it.
            if cfo_hz:
                n = np.arange(audio.size)
                analytic = hilbert(np.asarray(audio, dtype=float))
                audio = (analytic * np.exp(2j * np.pi * cfo_hz * n / fs)).real.astype(np.float32)
            # The SNR reference is the TRANSMIT power, measured BEFORE the channel
            # (channel_sim.awgn R3). Referencing the faded power would renormalise every
            # frame to its own fade and divide the outage out of the curve.
            p_tx = tx_power(audio)
            if profile is not None:
                # Through the analytic signal for the same reason the CFO is: a complex
                # channel applied to a real waveform leaves a cancelling image.
                faded = WattersonChannel(get_profile(profile), fs=fs, rng=rng).apply(
                    hilbert(np.asarray(audio, dtype=float)))
                audio = np.real(faded).astype(np.float32)
            rx, _s2 = add_snr4k_noise(audio, p_tx, snr, fs, rng)
            got, _info = link.receive_burst(np.asarray(rx, dtype=np.float32), 1)
            bits = (np.asarray(got[0].bits)[:k]
                    if (got and got[0].bits is not None) else None)
            if bits is not None and np.array_equal(bits, msg):
                ok += 1
        rows.append({"snr4k_db": snr, "trials": trials, "decoded": ok,
                     "fer": 1.0 - ok / trials})
    return rows


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--candidates", default="lean-64qam-r34,wide-16qam-r78,lean-16qam-r35")
    p.add_argument("--snr", default="10,12,14,16,18,20,22,26")
    p.add_argument("--trials", type=int, default=24)
    p.add_argument("--cfo-hz", type=float, default=8.0,
                   help="carrier offset the receiver must remove (station sim uses 8 Hz)")
    p.add_argument("--seed", type=int, default=20260923)
    p.add_argument("--tap-lead", type=int, default=0,
                   help="C2b's second column: fit channel lags -P..L-1-P instead of 0..L-1")
    p.add_argument("--profile", default=None,
                   help="Watterson profile (good/moderate/poor/...); omit for AWGN")
    p.add_argument("--out", default="results/candidate_chain.json")
    args = p.parse_args(argv)

    names = [n.strip() for n in args.candidates.split(",") if n.strip()]
    snrs = [float(x) for x in args.snr.split(",")]
    idx = inject(names, args.tap_lead)

    out = []
    for name in names:
        rows = run(idx[name], snrs, args.trials, args.cfo_hz, args.seed, args.profile)
        out.append({"candidate": name, "cfo_hz": args.cfo_hz,
                    "profile": args.profile or "awgn",
                    "tap_lead": args.tap_lead, "rows": rows})
        print(f"\n=== {name}   through RungLink (passband + own acquisition + "
              f"{args.cfo_hz:g} Hz CFO, tap_lead={args.tap_lead}), "
              f"{args.profile or 'AWGN'}")
        print(f"{'SNR@4k':>8}{'decoded':>9}{'FER':>8}")
        for r in rows:
            print(f"{r['snr4k_db']:>8.1f}{r['decoded']:>5}/{r['trials']:<3}{r['fer']:>8.3f}")
        best = min((r["fer"] for r in rows), default=1.0)
        if best >= 1.0:
            print("  -> NEVER decodes through the chain. The surface win does not survive.")
        elif best > 0.10:
            print(f"  -> best FER {best:.3f}: never reaches the ladder's FER <= 0.10 gate.")
        else:
            lo = min(r["snr4k_db"] for r in rows if r["fer"] <= 0.10)
            print(f"  -> reaches FER <= 0.10 at {lo:+.1f} dB@4k.")

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
    print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
