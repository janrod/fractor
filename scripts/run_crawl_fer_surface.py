"""Crawl-rung FER surface: FER(rung 4/5/6, channel, SNR@4k) below +4 dB, own acquisition.

The coherent rungs are priced on a measured FER surface (`arq/fer_surface.py`, emitted by
`scripts/run_goodput_selection_campaign.py`). The crawl rungs were admitted at a single declared
floor plus `RateController.margin_db` and ranked by raw bps, which with an accurate in-burst SNR
report held rung 6 where rung 5 still delivers (owner gate 2026-09-17, option (b),
`docs/bench_results/ws2_on_air_2026-09-14.md`). This harness measures the curve that replaces
that floor, and emits it as `arq/fer_surface_crawl.py` in the coherent surface's format.

Per (channel, rung, SNR@4k, block): 1 s of noise, then one crawl frame through the channel, then
0.5 s of noise, decoded by `RungLink.receive_burst` (the shipped split-baud FSK acquirer, never a
genie). A block succeeds iff the decoded bits equal the sent bits. Channels, all at an 8 Hz SSB
dial offset:

* ``static``   `radio.tnc.make_hf_channel` (no multipath).
* ``good`` / ``moderate`` / ``poor`` / ``flutter``   `channel_sim.profiles.make_profile`
  (`ccir_good` 0.5 ms/0.1 Hz, `ccir_moderate` 1 ms/0.5 Hz, `ccir_poor` 2 ms/1 Hz,
  `flutter_10hz` 0.5 ms/10 Hz), an independent realisation per block, composed with
  `dial_offset_hz`.

Noise is referenced to the TRANSMIT power before the fade (the convention the coherent surface
uses). Blocks are seeded from (channel, SNR value, block index) only, not from the rung, so every
rung at an operating point sees the same seed sequence (common random numbers, as the coherent
campaign does). Evidence class: sim.

Usage:
    run_crawl_fer_surface.py --out DIR [--blocks N] [--procs P] [--channels ...] [--rungs ...]
    run_crawl_fer_surface.py --out DIR --emit-surface arq/fer_surface_crawl.py
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse
import datetime as _dt
import json
import subprocess
import sys
from multiprocessing import get_context
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CFO_HZ = 8.0
LEAD_NOISE_S = 1.0
TAIL_NOISE_S = 0.5
CHANNEL_PROFILE = {"good": "ccir_good", "moderate": "ccir_moderate", "poor": "ccir_poor",
                   "flutter": "flutter_10hz"}
CHANNELS = ("static", "good", "moderate", "poor", "flutter")
CHANNEL_KEY = {c: i for i, c in enumerate(CHANNELS)}
# Measured SNR range (dB@4k), 0.5 dB steps near each waterfall, 1 dB above it. Every (channel,
# rung) starts at its rung's `RUNG_BOTTOM_DB` and is extended downward in 0.5 dB steps until its
# two deepest points both measure FER 1.0 (checked again on emission), so the value below a
# curve's range is a measurement. The static/moderate floors reach 1.0 at the starting bottoms;
# the slow `good` channel (0.1 Hz, a fade longer than a frame) does not: r16 still delivered
# 11.5 % at -19 dB and r17 4.2 % at -22 dB (sim), so it needs the extension.
GRID_FLOOR_DB = -35.0
GRID_DB = tuple([float(x) for x in np.arange(GRID_FLOOR_DB, -7.5, 0.5)]
                + [-7.0, -6.0, -5.0, -4.0, -2.0, 0.0, 2.0, 4.0])
# Rungs 7/8/9 added 2026-09-24. They carry `fer_key=None` in the ladder, so with no row
# here their FLOOR is their only selection mechanism -- which is what made rung 7's re-declared
# -10.0 sit one dB from rung 4's -11.0 and demand knife-edge SNR discrimination
# (`run_station_sim`'s deep-band tolerance derived to 0.5 dB). Measuring the row is the fix:
# selection then happens on the measured curve rather than on a one-dB floor difference.
# Bottoms are ~9-10 dB below each rung's declared floor, and `_grid_for` extends downward
# anyway until the two deepest points both read FER 1.0.
RUNG_BOTTOM_DB = {4: -19.0, 5: -22.0, 6: -27.0, 7: -20.0, 8: -12.0, 9: -17.0, 14: -22.0}
# The `OperatingPoint.fer_key` of each crawl rung (its ladder name), asserted in the tests. Kept
# literal so emission does not import `arq.rate_control`, which imports the emitted module.
FER_KEY = {4: "turn-layer-r4-448", 5: "robust-crawl-deep", 6: "robust-crawl-hold",
           7: "robust-mid-57bps", 8: "robust-mid-198bps", 9: "robust-mid-99bps",
           14: "robust-deep-28bps"}


def _grid_for(rung: int, have: dict | None = None) -> list[float]:
    """The measured grid of one (channel, rung): from the deeper of the rung's starting bottom and
    the deepest point already in its checkpoint ``have``, up to +4 dB."""
    lo = RUNG_BOTTOM_DB[rung]
    if have:
        lo = min([lo] + [float(k) for k in have if k != "meta"])
    return [g for g in GRID_DB if g >= lo]


def _seed(channel: str, snr: float, block: int) -> int:
    return 7_000_000 + 1_000_003 * CHANNEL_KEY[channel] + 10_007 * int(round(snr * 10 + 400)) \
        + block


def _channel(channel: str, fs: float, snr: float, seed: int):
    if channel == "static":
        from radio.tnc import make_hf_channel
        return make_hf_channel(fs, cfo_hz=CFO_HZ, snr4k_db=snr, seed=seed)
    from functools import partial

    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    base = make_profile(CHANNEL_PROFILE[channel], fs, snr4k_db=snr, seed=seed, single_shot=True)
    return compose(base, partial(dial_offset_hz, fs=fs, offset_hz=CFO_HZ))


_LINKS: dict = {}


def job(task):
    channel, rung, snr, block = task
    from arq.phy import RungLink
    L = _LINKS.get(rung)
    if L is None:
        L = _LINKS[rung] = RungLink(rung)
    seed = _seed(channel, snr, block)
    rng = np.random.default_rng(seed)
    m = rng.integers(0, 2, L.k)
    x = np.concatenate([np.zeros(int(LEAD_NOISE_S * L.fs)), L.transmit_burst([m]),
                        np.zeros(int(TAIL_NOISE_S * L.fs))])
    # The dial offset is applied after the noise in `compose`; a frequency shift of white noise
    # is white noise of the same power, so the SNR label holds.
    y = _channel(channel, L.fs, snr, seed)(x)
    rx, _info = L.receive_burst(y, 1)
    ok = bool(rx and rx[0].bits is not None and np.array_equal(np.asarray(rx[0].bits), m))
    return channel, rung, snr, block, ok


def _git_rev() -> str:
    if os.environ.get("CRAWL_SURFACE_CODE_REF"):       # a frozen, non-git copy of a tree
        return os.environ["CRAWL_SURFACE_CODE_REF"]
    root = Path(__file__).resolve().parents[1]
    try:
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root,
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"],
                               cwd=root, capture_output=True, text=True).stdout.strip()
        return rev + ("+dirty" if dirty else "")
    except Exception:
        return "unknown"


def _ckpt(out: Path, channel: str, rung: int) -> Path:
    return out / f"blocks_{channel}_r{rung}.json"


def _needs(have: dict, grid: list[float], blocks: int, pilot: int) -> dict[float, int]:
    """Blocks still owed per point. Every point gets ``pilot``; a point gets ``blocks`` when it,
    or a grid neighbour, is on the waterfall (0 < FER < 1 at what it has), since those are the
    points that set a crossover. A point flat at 0 or 1 with flat neighbours keeps ``pilot``."""
    fer = {s: (1 - np.mean(have[f"{s:.1f}"]) if have.get(f"{s:.1f}") else None) for s in grid}
    owed = {}
    for i, s in enumerate(grid):
        n = len(have.get(f"{s:.1f}", []))
        target = pilot
        near = [fer[grid[j]] for j in (i - 1, i, i + 1) if 0 <= j < len(grid)]
        if any(f is None or 0.0 < f < 1.0 for f in near):
            target = blocks
        owed[s] = max(0, target - n)
    return owed


def run(out: Path, channels, rungs, blocks: int, procs: int, pilot: int) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for channel in channels:
        for rung in rungs:
            path = _ckpt(out, channel, rung)
            have = json.loads(path.read_text()) if path.exists() else {}
            have.pop("meta", None)
            # Iterate to a fixed point: filling a point can put its neighbour on the waterfall
            # (so the neighbour is owed `blocks`), and a bottom that does not measure FER 1.0 at
            # its two deepest points is extended 0.5 dB down.
            while True:
                grid = _grid_for(rung, have)
                if not _run_stages(path, have, channel, rung, grid, blocks, procs, pilot):
                    lo = [1 - np.mean(have[f"{s:.1f}"]) for s in grid[:2]]
                    if min(lo) >= 1.0:
                        break
                    deeper = grid[0] - 0.5
                    if deeper < GRID_FLOOR_DB:
                        raise RuntimeError(f"{channel} r{rung}: FER {lo} at {grid[:2]} dB; "
                                           f"lower GRID_FLOOR_DB")
                    have[f"{deeper:.1f}"] = []
            for s in grid:
                v = have[f"{s:.1f}"]
                print(f"  {channel:8s} r{rung} {s:+6.1f} dB  FER {1 - np.mean(v):.3f} "
                      f"({len(v) - sum(v)}/{len(v)})", flush=True)


def _run_stages(path: Path, have: dict, channel: str, rung: int, grid: list[float],
                blocks: int, procs: int, pilot: int) -> bool:
    """One pilot + one full pass over ``grid``; appends to ``have`` and checkpoints. True if any
    block was run."""
    ran = False
    for stage in ("pilot", "full"):
        owed = ({s: max(0, pilot - len(have.get(f"{s:.1f}", []))) for s in grid}
                if stage == "pilot" else _needs(have, grid, blocks, pilot))
        tasks = [(channel, rung, s, b) for s in grid
                 for b in range(len(have.get(f"{s:.1f}", [])),
                                len(have.get(f"{s:.1f}", [])) + owed[s])]
        if not tasks:
            continue
        ran = True
        print(f"{channel} r{rung} {stage}: {len(tasks)} blocks", flush=True)
        with get_context("spawn").Pool(procs, maxtasksperchild=50) as pool:
            res = pool.map(job, tasks, chunksize=4)
        for _c, _r, s, b, ok in sorted(res, key=lambda t: (t[2], t[3])):
            have.setdefault(f"{s:.1f}", []).append(bool(ok))
        path.write_text(json.dumps({"meta": {"git": _git_rev(), "cfo_hz": CFO_HZ,
                                             "channel": channel, "rung": rung,
                                             "date": _dt.date.today().isoformat()},
                                    **have}))
    return ran


def load(out: Path, blocks: int) -> dict:
    """{(channel, rung): {snr: ok-array}} truncated to ``blocks`` per point."""
    pts = {}
    for p in sorted(out.glob("blocks_*_r*.json")):
        d = json.loads(p.read_text())
        meta = d.pop("meta")
        pts[(meta["channel"], meta["rung"])] = {float(k): np.asarray(v[:blocks], bool)
                                                for k, v in d.items()}
        pts[(meta["channel"], meta["rung"])]["_git"] = meta["git"]
    return pts


def emit_surface(dst: Path, out: Path, blocks: int, pilot: int) -> int:
    pts = load(out, blocks)
    # Emit the rungs actually measured in `out`, not a hard-coded (16, 17, 18). The mid-ladder
    # rungs 7/8/9 carry `fer_key=None` until they have a row here, which leaves their FLOOR
    # as their only selection mechanism -- the thing that made rung 7's -10.0 sit one dB from
    # rung 4's -11.0 and drive the deep-band SNR tolerance to 0.5 dB.
    rungs = sorted({r for _c, r in pts})
    if not rungs:
        print(f"no measured rungs under {out}")
        return 1
    channels = [c for c in CHANNELS if all((c, r) in pts for r in rungs)]
    missing = [(c, r) for c in CHANNELS for r in rungs
               if (c, r) not in pts and c in CHANNELS]
    if missing and not channels:
        print(f"no channel is complete across rungs {rungs}; missing {missing}")
        return 1
    gits = sorted({v["_git"] for v in pts.values()})
    lines = [
        f'"""Measured frame-error surface for the robust rungs '
        f'{"/".join(str(r) for r in rungs)} — FER(rung, channel, SNR@4k).',
        "",
        "GENERATED by ``scripts/run_crawl_fer_surface.py --emit-surface``. Do not edit by hand;",
        "re-run the harness and regenerate, so this file and the measurement cannot drift apart.",
        "",
        "The crawl-rung counterpart of :mod:`arq.fer_surface` (whose grid stops at +4 dB@4k). Same",
        "format, same consumer (:func:`arq.rate_control.expected_fer`), same rule: a rung is ranked",
        "on expected delivered goodput read off its measured curve (owner gate 2026-09-17, crawl-rung",
        "selection option (b), `docs/bench_results/ws2_on_air_2026-09-14.md`).",
        "",
        f"Measured {_dt.date.today().isoformat()} at {', '.join(gits)}: {blocks} frames at every point on or",
        f"next to a waterfall (0 < FER < 1), {pilot} (or more) at points flat at FER 0 or 1 with flat neighbours;",
        "own acquisition (`RungLink.receive_burst`, the shipped split-baud FSK acquirer), 1 s of noise",
        "before and 0.5 s after each frame, an 8 Hz SSB dial offset on every channel, noise referenced",
        "to the transmit power before the fade. Common random numbers across rungs. ``static`` is",
        "`radio.tnc.make_hf_channel`; the fading channels are `channel_sim.profiles.make_profile`",
        "(``good`` 0.5 ms / 0.1 Hz, ``moderate`` 1 ms / 0.5 Hz, ``poor`` 2 ms / 1 Hz, ``flutter``",
        "0.5 ms / 10 Hz), one independent realisation per frame. Evidence class: sim.",
        "",
        "Below a rung's measured range the value is its deepest measured FER, and emission refuses",
        "unless that is 1.0 at the rung's two deepest points, so the clamp below the grid is a",
        "measurement, not an extrapolation. Raw blocks: ~/fractor-bench-data/2026-09-17_crawl_surface/.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        '__all__ = ["FER_SURFACE", "SNR_GRID_DB", "CHANNELS"]',
        "",
        f"SNR_GRID_DB: tuple[float, ...] = {tuple(GRID_DB)!r}",
        f"CHANNELS: tuple[str, ...] = {tuple(channels)!r}",
        "",
        "# {rung name: {channel: (FER at each SNR in SNR_GRID_DB, ...)}}",
        "FER_SURFACE: dict[str, dict[str, tuple[float, ...]]] = {",
    ]
    for rung in rungs:
        lines.append(f"    {FER_KEY[rung]!r}: {{")
        for c in channels:
            d = pts[(c, rung)]
            grid = _grid_for(rung, {f"{s:.1f}": None for s in d if s != "_git"})
            owed = _needs({f"{s:.1f}": list(d[s]) for s in grid}, grid, blocks, pilot)
            if any(owed.values()):
                print(f"{c} r{rung}: blocks still owed at {[s for s, n in owed.items() if n]}")
                return 1
            fer = {s: 1.0 - float(d[s].mean()) for s in grid}
            if fer[grid[0]] < 1.0 or fer[grid[1]] < 1.0:
                print(f"{c} r{rung}: FER {fer[grid[0]]:.3f}/{fer[grid[1]]:.3f} at the two deepest "
                      f"points {grid[0]}/{grid[1]} dB, not 1.0; extend RUNG_BOTTOM_DB")
                return 1
            vals = tuple(round(fer.get(g, 1.0), 4) for g in GRID_DB)
            lines.append(f"        {c!r}: {vals!r},")
        lines.append("    },")
    lines.append("}")
    dst.write_text("\n".join(lines) + "\n")
    print(f"Wrote {dst}: {len(rungs)} rungs {rungs} x {len(channels)} channels "
          f"x {len(GRID_DB)} SNR points")
    return 0


def splice_rows(dst: Path, out: Path, blocks: int, pilot: int, note: str) -> int:
    """Re-emit ONLY the rungs measured under ``out`` into an existing surface file ``dst``.

    For a waveform change on one rung (owner gate 9, 2026-09-28: rung 4's preamble L192 -> L48)
    the other rungs' rows are unchanged measurements, and re-running them to regenerate the file
    whole would be hours of CPU spent reproducing numbers. This emits the measured rungs with the
    same checks as :func:`emit_surface` (to a temporary module), then swaps each one's
    ``FER_KEY`` block in ``dst`` for the new one, byte for byte, and records ``note`` as a comment
    under the header. Every other row, and the grid, is left exactly as it was; the grid and the
    channel list must match or it refuses.
    """
    import importlib.util
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "rows.py"
        rc = emit_surface(tmp, out, blocks, pilot)
        if rc:
            return rc
        new = tmp.read_text()

        def _mod(path):
            sp = importlib.util.spec_from_file_location(f"_s{abs(hash(str(path)))}", path)
            m = importlib.util.module_from_spec(sp)
            sp.loader.exec_module(m)
            return m
        a, b = _mod(tmp), _mod(dst)
        if tuple(a.SNR_GRID_DB) != tuple(b.SNR_GRID_DB) or tuple(a.CHANNELS) != tuple(b.CHANNELS):
            print("grid or channel list differs from the surface being spliced into; refusing")
            return 1
    text = dst.read_text()

    def _block(src: str, key: str) -> tuple[int, int]:
        start = src.index(f"    {key!r}: {{\n")
        end = src.index("\n    },\n", start) + len("\n    },\n")
        return start, end

    for key in sorted(set(a.FER_SURFACE)):
        ns, ne = _block(new, key)
        ds, de = _block(text, key)
        text = text[:ds] + new[ns:ne] + text[de:]
    marker = "\nfrom __future__ import annotations\n"
    comment = "".join(f"# {line}\n" if line else "#\n" for line in note.splitlines())
    text = text.replace(marker, "\n" + comment + marker, 1)
    dst.write_text(text)
    print(f"Spliced {sorted(a.FER_SURFACE)} into {dst}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--blocks", type=int, default=400,
                    help="frames per waterfall point (and its grid neighbours)")
    ap.add_argument("--pilot", type=int, default=100,
                    help="frames per point flat at FER 0 or 1 with flat neighbours")
    ap.add_argument("--procs", type=int, default=6)
    ap.add_argument("--channels", nargs="+", default=list(CHANNELS))
    ap.add_argument("--rungs", nargs="+", type=int, default=[4, 5, 6])
    ap.add_argument("--emit-surface", type=Path, default=None)
    ap.add_argument("--splice-into", type=Path, default=None,
                    help="re-emit only the rungs measured under --out into this existing surface "
                         "file, leaving every other row as it is (see `splice_rows`)")
    ap.add_argument("--note", default="",
                    help="with --splice-into: a comment recorded under the file's header")
    a = ap.parse_args(argv)
    if a.splice_into is not None:
        return splice_rows(a.splice_into, a.out, a.blocks, a.pilot, a.note)
    if a.emit_surface is not None:
        return emit_surface(a.emit_surface, a.out, a.blocks, a.pilot)
    run(a.out, a.channels, a.rungs, a.blocks, a.procs, a.pilot)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
