#!/usr/bin/env python3
"""Does a SHORT split-baud frame survive the station chain, or only the bare link? (Gate step 1.)

`prd_short_payload_frame.md` measured, through `SplitBaudLink` directly, that a 61-bit frame
with an L48 preamble on rung 7's geometry holds the rung's -11.0 dB floor in 3.54 s against
25.56 s, and is MORE robust than a full frame below it. That was waveform-level: the receiver
was handed exactly the transmitted audio, aligned. The deployable does not get that. A surface
winner has died in this gap before -- `wide-16qam` won the FER surface and went 0/6 through the
chain -- and "a short frame cannot resolve timing" is precisely how `modem/control_link.py`
failed. So the gate's first step is this, and it needs no radio.

What the chain adds, each a real station element the waveform sweep skipped:

* **`RungLink`**, the deployable's single PHY entry point, with its own keying bracket --
  built via its existing `message_len` override (the same one robust control already uses),
  with the preamble re-cut in-process only. Nothing is written to the ladder; no `rate_idx`
  moves. This is a bench instrument.
* **The rate boundary.** Keyed at the robust family's 4 kHz, carried at the 48 kHz a sound
  card runs, captured at 48 kHz and brought back down by the station's own
  `arq.phy.resample_rational` -- the boundary R1 once found miswired.
* **An unknown arrival time.** The frame lands at a uniform random offset inside a listen
  window several times its length, noise throughout, and acquisition has to FIND it. This is
  the stress that matters: a short frame carries a short preamble.
* **The dial offset** the crawl surface itself uses (8 Hz), and `ccir_moderate` fading.

Noise is referenced to the FRAME's power, not the window's. Embedding a frame in a long silent
window and then adding noise "at SNR" computes power over the silence and sets the noise too
low -- the SNR would read several dB optimistic and nothing would say so.

Three outcomes are counted, not two, because `RungLink._receive_floor` marks every decode
`converged=True` and does no CRC: **bit-exact**, **wrong bits returned** (which only a frame CRC
upstairs could catch -- the false-decode risk a shorter block raises and P7 never measured), and
**nothing**.

FALSIFIERS, written before the sweep.
  F0 (harness): the shipped rung-19 frame (972 bits, L192) must reproduce its published crossing
     through this chain -- >= 20/24 at -11.0 dB (published FER 0.080). If not, ABORT: a harness
     that cannot decode a known-good input proves nothing.
  F1 (the route): if the short L48 frame through the chain is significantly worse than its own
     waveform-level result at the same SNR (Fisher p < 0.05), the chain is what kills it, and the
     deployable route is dead however good the waveform number was.

Evidence class: `passband-sim`.

    python scripts/run_short_frame_chain.py --trials 24
"""
from __future__ import annotations

import argparse
import dataclasses
import os
import sys
from functools import partial
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from arq.phy import RungLink, resample_rational  # noqa: E402
from channel_sim.awgn import add_snr4k_noise  # noqa: E402
from channel_sim.profiles import compose, dial_offset_hz, make_profile  # noqa: E402
from modem.split_baud import SplitBaudLink  # noqa: E402
from scipy.stats import fisher_exact  # noqa: E402

CARD_FS = 48000.0      # the sound card's one rate; the robust family runs at 4000
CFO_HZ = 8.0           # scripts/run_crawl_fer_surface.py's own dial offset
WINDOW_X = 3.0         # listen window as a multiple of the frame's key-down
GUARD_S = 0.5          # the frame never starts or ends flush against the window edge

# The waveform-level result this chain is compared against (prd_short_payload_frame.md, 24
# seeds, `ccir_moderate`), so F1 is a comparison and not a recollection.
WAVEFORM_LEVEL = {("short 61, L48", -11.0): 19, ("short 61, L48", -14.0): 5,
                  ("short 135, L48", -11.0): 21, ("short 135, L48", -14.0): 6,
                  ("CAL shipped 972, L192", -11.0): 24, ("CAL shipped 972, L192", -14.0): 1}


def build(message_len: int, preamble_len: int) -> RungLink:
    """Rung 7 through `RungLink`, re-cut in-process only. The ladder is not touched."""
    link = RungLink(7, message_len=message_len)
    if link.ota.cfg.preamble_len != preamble_len:
        link.ota = SplitBaudLink(dataclasses.replace(link.ota.cfg, preamble_len=preamble_len))
    assert link.k == message_len, (link.k, message_len)
    return link


def trial(link: RungLink, snr: float, seed: int) -> str:
    rng = np.random.default_rng(seed)
    bits = rng.integers(0, 2, link.k)
    tx4 = link.transmit_burst([bits])                       # 4 kHz, RungLink's own bracket
    tx48 = resample_rational(tx4, float(link.fs), CARD_FS)  # onto the sound card's rate

    # Fade the frame alone, noiseless: noise is set below from the FRAME's power.
    fading = compose(make_profile("ccir_moderate", CARD_FS, snr4k_db=None, seed=seed,
                                  single_shot=True),
                     partial(dial_offset_hz, fs=CARD_FS, offset_hz=CFO_HZ))
    faded = fading(tx48)

    # Place it at an unknown offset inside a longer listen window.
    win_n = int(round(WINDOW_X * tx48.size))
    lo = int(GUARD_S * CARD_FS)
    hi = max(lo + 1, win_n - faded.size - lo)
    off = int(rng.integers(lo, hi))
    window = np.zeros(win_n)
    window[off:off + faded.size] = faded

    # Noise across the whole window, referenced to the transmitted frame's power -- NOT the
    # window's, which silence would dilute.
    frame_power = float(np.mean(tx48 ** 2))
    noisy, _ = add_snr4k_noise(window, frame_power, float(snr), CARD_FS, rng=rng)

    cap4 = resample_rational(noisy, CARD_FS, float(link.fs))   # the station's own boundary
    rx, _info = link.receive_burst(cap4, 1, fs=float(link.fs))
    got = rx[0].bits if rx else None
    if got is None:
        return "none"
    got = np.asarray(got, dtype=int)
    if got.size == bits.size and np.array_equal(got, bits):
        return "exact"
    return "wrong"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trials", type=int, default=24)
    ap.add_argument("--snr", default="-8,-11,-14")
    args = ap.parse_args(argv)
    snrs = [float(x) for x in args.snr.split(",")]
    arms = [("CAL shipped 972, L192", 972, 192), ("short 61, L48", 61, 48),
            ("short 135, L48", 135, 48), ("short 61, L192", 61, 192)]

    print(f"passband-sim chain: RungLink -> 4k->48k -> ccir_moderate + {CFO_HZ:g} Hz -> "
          f"window {WINDOW_X:g}x, random offset -> 48k->4k -> receive_burst; "
          f"{args.trials} trials/point")
    print(f"{'arm':<24}{'key-down':>9}" + "".join(f"{s:>+14.0f}" for s in snrs))
    exact = {}
    for label, msg, pre in arms:
        link = build(msg, pre)
        cells = []
        for snr in snrs:
            tally = {"exact": 0, "wrong": 0, "none": 0}
            for i in range(args.trials):
                tally[trial(link, snr, 50_000 + 1009 * i + int(round(snr * 10)) + msg + pre)] += 1
            exact[(label, snr)] = tally["exact"]
            cells.append(f"{tally['exact']:>2}/{args.trials} w{tally['wrong']}")
        print(f"{label:<24}{link.keydown_airtime_s(1):>8.2f}s" + "".join(f"{c:>14}" for c in cells))

        if label.startswith("CAL") and -11.0 in snrs and exact[(label, -11.0)] < 20:
            print(f"\nF0 FIRED: the shipped frame reads {exact[(label, -11.0)]}/{args.trials} at "
                  f"-11.0 dB against its published FER 0.080. The harness is not validated; "
                  f"every row below would be meaningless. Aborting.")
            return 2

    print("\n'wN' = N decodes returned WRONG bits (no CRC at this layer; only a frame CRC upstairs "
          "would catch them).")
    print("\nF1 -- chain against waveform-level, same SNR (Fisher exact, two-sided):")
    for (label, snr), wl in sorted(WAVEFORM_LEVEL.items()):
        if (label, snr) not in exact or label.startswith("CAL"):
            continue
        ch = exact[(label, snr)]
        p = fisher_exact([[wl, args.trials - wl], [ch, args.trials - ch]])[1]
        verdict = "FIRED -- the chain kills it" if (p < 0.05 and ch < wl) else "holds"
        print(f"  {label:<18} {snr:+.0f} dB   waveform {wl:>2}/24   chain {ch:>2}/{args.trials}"
              f"   p={p:.3f}   {verdict}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
