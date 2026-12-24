#!/usr/bin/env python3
"""The shipped ladder on ``ccir_poor`` (2 ms / 1 Hz) with ``ccir_moderate`` as a paired control.

**Why.** Every Fractor floor is declared on ``ccir_moderate`` (1 ms / 0.5 Hz). Every Mercury
fading figure is on codec2's MPP, which is 2 ms / 1 Hz — our ``ccir_poor``. The Eb/N0 and
%-of-Shannon comparisons in ``docs/reference/protocol_comparison.md`` and
``prior_art_phy.md`` §1.5–1.6 therefore set Fractor on the easier channel. This re-measures the
ladder's own waveforms on the harder one so the comparison is like-for-like on the channel.

**Falsifier, written before the sweep.** If rung 3 / rung 7 on ``poor`` land at an Eb/N0 no
better than Mercury's best MPP point (DATAC1, 8.86 dB at 92% delivery), the "better than every
Mercury fading point" claim is withdrawn.

**Reuse, deliberately — no new measurement code.**

* Coherent rungs 0–3: ``run_goodput_selection_campaign._measure`` unchanged (same seeds,
  same transmit-power SNR convention, same symbol-rate Watterson), restricted to the nine
  waveforms the ladder flies, on an SNR grid extended down to −4 dB so rung 3 has a floor.
  Symbol-level with known frame timing — the same method as the shipped surface, so it prices
  the waveform, not acquisition.
* Split-baud rungs 7/8/9: ``run_crawl_fer_surface.job`` unchanged (shipped ``RungLink``,
  own acquisition, 8 Hz dial offset, 1 s lead noise). Rungs 4–6 already have a ``poor``
  column in ``arq/fer_surface_crawl.py`` and are not re-run.

Evidence class: sim.

    python scripts/run_poor_channel_ladder.py coherent --out results/poor_ladder/coherent --jobs 2
    python scripts/run_poor_channel_ladder.py robust --out results/poor_ladder/robust --procs 2
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

# The FER-surface key of each coherent ladder rung (rung 3 carries no fer_key; its waveform is
# the campaign's `safe-bpsk-r12`, `_turbo("bpsk")` in arq.rate_control).
COHERENT = ("wide-16qam-r34", "wide-16qam-r35", "wide-16qam-r12", "wide-8psk-r12",
            "wide-qpsk-r12", "safe-16qam-r12", "safe-8psk-r12", "safe-qpsk-r12",
            "safe-bpsk-r12")
GRID = [float(x) for x in range(-4, 27, 2)]
# Starting bottoms for the split-baud rungs, ~5 dB under each declared floor; the crawl
# harness extends downward until the two deepest points both read FER 1.0.
ROBUST_BOTTOM_DB = {7: -16.0, 8: -8.0, 9: -12.0}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("family", choices=("coherent", "robust"))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--procs", type=int, default=2)
    ap.add_argument("--blocks", type=int, default=256)
    ap.add_argument("--pilot", type=int, default=64)
    a = ap.parse_args(argv)
    if a.family == "coherent":
        import run_goodput_selection_campaign as g
        g.RUNGS = [r for r in g.RUNGS if r.name in COHERENT]
        assert len(g.RUNGS) == len(COHERENT), [r.name for r in g.RUNGS]
        return g.main(["--profiles", "moderate", "poor", "--blocks", str(a.blocks),
                       "--jobs", str(a.jobs), "--outdir", str(a.out), "--resume",
                       "--snr-grid", *[str(s) for s in GRID]])
    import run_crawl_fer_surface as c
    c.RUNG_BOTTOM_DB.update(ROBUST_BOTTOM_DB)
    c.run(a.out, ["moderate", "poor"], sorted(ROBUST_BOTTOM_DB), a.blocks, a.procs, a.pilot)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
