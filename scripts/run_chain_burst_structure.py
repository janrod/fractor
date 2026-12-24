#!/usr/bin/env python3
"""Is the chain's error floor per FRAME or per BURST? (backlog P1, follow-up to the chain surface)

`run_surface_through_chain.py` keys ONE frame per key-down and finds every coherent rung on a
flat FER floor of 0.2-0.47 on `ccir_moderate` that no SNR clears. The mechanism it points at --
`OTALink._fine_timing` anchoring on the second of two equal-power paths, a late anchor being
fatal -- happens once per ACQUISITION. The station keys up to 64 frames behind one preamble.
If the floor is per-acquisition, a burst either decodes nearly whole or loses nearly every
frame, and the right price for the controller is a per-BURST erasure with a per-frame FER
close to the surface's; if frames fail independently, the chain row is a per-frame FER and
protosim's independent draw is right. The two are different controllers' worlds.

Measured: `n` frames per key-down through the same chain (RungLink burst, 48 kHz, fade on the
analytic passband, 8 Hz dial, random offset in a 3x window, tx_power-referenced noise), and
for each burst the count of frames decoded bit-exact. Reported per (rung, SNR): mean per-frame
FER, the fraction of bursts losing EVERY frame, the fraction decoding EVERY frame, and the
per-frame FER conditional on the first frame decoding.

Falsifier, written first: if bursts are all-or-nothing (>= 80% of bursts at 0/n or n/n) the
floor is per-acquisition; if the histogram is binomial-like around the single-frame FER, it
is per-frame. Evidence class: `passband-sim`.

`--arms` (2026-09-27) decodes every burst with several RECEIVER-ONLY variants of the same
rung on the identical audio -- `shipped`, `select` and `fallback`
(`tap_lead_max=4`, `adaptive_alignment_2026-09-27.md`) -- so the burst SHAPE can be compared
with the alignment on and off, paired. Falsifiers for that comparison, written before it ran
(`chain_surface_aligned_2026-09-27.md`): with `fallback` on, (a) P(0 of n) on rung 3 at +10 dB
falls below half its shipped value (the late anchor is what loses a whole burst, and the lead
holds it), and (b) the floor stays per-acquisition -- >= 80% of bursts still at 0/n or n/n --
because the alignment changes which bursts are lost, not the shape; if the histogram turns
binomial the loss has moved to per-frame and protosim's independent draw becomes the right
model with the alignment on. The `--arms shipped` run must reproduce the honest-pricing
table's histograms exactly (same seeds).

    python scripts/run_chain_burst_structure.py --rungs 3,v4-4 --snr 10,20 --frames 8 --trials 48
    python scripts/run_chain_burst_structure.py --rungs 3,v4-4 --snr 10,20 --arms shipped,fallback
"""
from __future__ import annotations

import argparse
import os
import sys
from functools import partial
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from arq.phy import RungLink  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from channel_sim.profiles import compose, dial_offset_hz, make_profile  # noqa: E402

CFO_HZ, WINDOW_X, GUARD_S, SEED_BASE = 8.0, 3.0, 0.5, 20260826
#: Receiver-only variants of one rung; every arm decodes the identical burst audio. `shipped`
#: is the PRE-2026-09-27 receiver (causal fit) the published histograms were measured with --
#: since the 2026-09-27 owner gate the bare `RungLink(rung)` carries the fallback alignment,
#: i.e. it IS `fallback`, so `shipped` is spelled out rather than left as `{}`.
#: ... and since owner gate 11 (2026-09-28) the `opt3` front end, so every arm here names the
#: PN-preamble timing it was measured with explicitly (`rung8_flutter_floor_2026-09-28.md`).
_PRE11 = {"fine_timing_ref": "preamble", "tap_lead_fallback_all": False}
ARM_KW: dict[str, dict] = {
    "shipped": {"tap_lead_max": 0, **_PRE11},
    "select": {"tap_lead_max": 4, **_PRE11},
    "fallback": {"tap_lead_max": 4, "tap_lead_fallback": True, **_PRE11},
}


def burst_audio(link: RungLink, snr: float, n: int, seed: int, profile: str | None):
    """One n-frame burst through the chain: (frames, noisy float32 window)."""
    fs = float(link.fs)
    rng = np.random.default_rng(seed)
    frames = [rng.integers(0, 2, link.k) for _ in range(n)]
    tx = link.transmit_burst(frames)
    p_tx = tx_power(tx)
    if profile is None:
        fading = partial(dial_offset_hz, fs=fs, offset_hz=CFO_HZ)(lambda x: x)
    else:
        fading = compose(make_profile(profile, fs, snr4k_db=None, seed=seed, single_shot=True),
                         partial(dial_offset_hz, fs=fs, offset_hz=CFO_HZ))
    faded = fading(tx)
    win_n = int(round(WINDOW_X * tx.size))
    lo = int(GUARD_S * fs)
    hi = max(lo + 1, win_n - faded.size - lo)
    off = int(rng.integers(lo, hi))
    window = np.zeros(win_n)
    window[off:off + faded.size] = faded
    noisy, _ = add_snr4k_noise(window, p_tx, snr, fs, rng=rng)
    return frames, noisy.astype(np.float32)


def decode_burst(link: RungLink, noisy: np.ndarray, frames: list) -> list[bool]:
    rx, _ = link.receive_burst(noisy, len(frames))
    out = []
    for i, f in enumerate(frames):
        got = rx[i].bits if i < len(rx) and rx[i].bits is not None else None
        out.append(bool(got is not None and np.asarray(got).size >= f.size
                        and np.array_equal(np.asarray(got, dtype=int)[:f.size], f)))
    return out


def burst(link: RungLink, snr: float, n: int, seed: int, profile: str | None) -> list[bool]:
    frames, noisy = burst_audio(link, snr, n, seed, profile)
    return decode_burst(link, noisy, frames)


def summarise(oks: list[list[bool]], n: int) -> dict:
    """Per-point shape statistics from a list of per-burst decode flags."""
    counts = np.zeros(n + 1, dtype=int)
    fails = tot = cond_f = cond_n = 0
    for ok in oks:
        k = sum(ok)
        counts[k] += 1
        fails += n - k
        tot += n
        if ok[0]:
            cond_f += (n - 1) - sum(ok[1:])
            cond_n += n - 1
    trials = len(oks)
    return {"fer": fails / tot, "p0": counts[0] / trials, "pn": counts[n] / trials,
            "fer_given_first": (cond_f / cond_n if cond_n else float("nan")),
            "all_or_nothing": (counts[0] + counts[n]) / trials, "hist": counts.tolist()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rungs", default="3,11")
    ap.add_argument("--snr", default="10,20")
    ap.add_argument("--frames", type=int, default=8)
    ap.add_argument("--trials", type=int, default=48)
    ap.add_argument("--profile", default="ccir_moderate", help="'awgn' for none")
    ap.add_argument("--arms", default="shipped",
                    help="comma list of " + ",".join(ARM_KW) + " -- all decode the same audio")
    args = ap.parse_args(argv)
    prof = None if args.profile == "awgn" else args.profile
    n = args.frames
    arms = [a.strip() for a in args.arms.split(",")]
    print(f"{args.profile}, {n} frames/burst, {args.trials} bursts/point, CFO {CFO_HZ:g} Hz, arms {arms}")
    print(f"{'rung':>5} {'SNR':>5} {'arm':>9} {'frame FER':>10} {'P(0/n)':>8} {'P(n/n)':>8} "
          f"{'FER|first ok':>13} {'0/n+n/n':>8}  histogram of frames decoded per burst (0..n)")
    for rung in [int(x) for x in args.rungs.split(",")]:
        links = {a: RungLink(rung, **ARM_KW[a]) for a in arms}
        for snr in [float(x) for x in args.snr.split(",")]:
            oks = {a: [] for a in arms}
            for t in range(args.trials):
                seed = SEED_BASE + 100003 * int(round(snr * 10)) + t
                frames, noisy = burst_audio(links[arms[0]], snr, n, seed, prof)
                for a in arms:
                    oks[a].append(decode_burst(links[a], noisy, frames))
            for a in arms:
                s = summarise(oks[a], n)
                print(f"{rung:>5} {snr:>+5.0f} {a:>9} {s['fer']:>10.3f} {s['p0']:>8.2f} "
                      f"{s['pn']:>8.2f} {s['fer_given_first']:>13.3f} {s['all_or_nothing']:>8.2f}  {s['hist']}")
            if len(arms) > 1:
                # Paired burst-level shape moves: bursts 0/n under shipped that are not 0/n under
                # each other arm, and the reverse.
                base = oks[arms[0]]
                for a in arms[1:]:
                    rescued = sum(1 for x, y in zip(base, oks[a]) if sum(x) == 0 and sum(y) > 0)
                    lost = sum(1 for x, y in zip(base, oks[a]) if sum(x) > 0 and sum(y) == 0)
                    fw = sum(1 for x, y in zip(base, oks[a]) for u, v in zip(x, y) if v and not u)
                    fl = sum(1 for x, y in zip(base, oks[a]) for u, v in zip(x, y) if u and not v)
                    print(f"        {a} vs {arms[0]}: whole bursts rescued {rescued}, lost {lost}; "
                          f"frames won {fw}, lost {fl}")
        print(f"      {DEFAULT_LADDER[rung].name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
