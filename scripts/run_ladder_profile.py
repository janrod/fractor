#!/usr/bin/env python3
"""The ladder's DELIVERED shape across the whole SNR spectrum, as a table.

Why this exists
---------------
Every comparison this project has made against the incumbents has been at an extreme —
a peak rate, a floor, a single point. Those are the numbers a datasheet carries and they
are the ones that went wrong: the peak-rate "MET vs PACTOR-4" compared our *raw* rate
against their *delivered* one (retracted 2026-09-22), and the "−26 dB floor" was a
genie-sync bound on rungs no session can select (retracted the same day). A protocol is
not a peak and a floor; it is a curve, and the curve is where the incumbents actually
compete — `comparison.md` says so outright, and the 2026-09-21 ionospheric contact
measured **−9…−22 dB@4k at every receiver**, which is nowhere near either extreme.

So this prints the shape: at each SNR, what the station would actually select, what it
would actually deliver after errors, and how that compares to capacity — with the places
we have **no data** printed as gaps rather than filled in with optimism.

What the columns mean, and what they do not
-------------------------------------------
``delivered`` is ``info_bps × (1 − FER)`` — the rung's rate discounted by how often the
frame fails, on the channel column named. It is **not** goodput: it charges no
retransmission airtime, no turnaround, no keying bracket and no ACK. The pedestal audit
prices those separately (`docs/reference/prd_pedestal_2026-09-21.md`) and they cost a
further ~3.8×. Delivered is therefore an **upper bound on goodput**, and it is the
like-for-like quantity against PACTOR-4's published 5512 bps "after all protocol
overhead"... which is itself a keyed-audio rate, not a session rate. Both sides flatter
themselves the same way, which is what makes the comparison fair.

``% Shannon`` is delivered over the capacity of the rung's own occupied bandwidth at that
SNR. SNR@4k references noise in 4 kHz, so power relative to the noise actually inside a
bandwidth ``B`` is scaled by ``4000/B``. This is the only cross-system figure here that
needs no incumbent's axis and no jurisdiction, which is why the par target is written in
it (`CLAUDE.md` THE GOAL, G1).

``FER`` comes from `arq.rate_control.expected_fer` over the shipped surface, whose grid is
**+4…+26 dB@4k on `good` and `moderate` only**. Below +4 dB, and for every rung the
surface has no key for, there is no FER and the row says so. Do not read a blank as zero.

**Health warning that outlives this script.** The surface's fading columns were measured
on a receiver carrying a two-symbol timing defect (`docs/bench_results/
shipped_rung_genie_ladder_2026-09-22.md`). Every FER below is therefore measuring that
defect as well as the channel, and the ``moderate`` column especially. The tap-lead work
(`docs/reference/prd_tap_alignment_2026-09-22.md`) is what decides the receiver the
surface should be regenerated against.

Usage
-----
    python scripts/run_ladder_profile.py                 # the table
    python scripts/run_ladder_profile.py --channel good
    python scripts/run_ladder_profile.py --markdown      # for pasting into CLAUDE.md
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arq.airtime import PRICINGS, priced_bits  # noqa: E402
from arq.phy import session_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER, RateController, expected_fer  # noqa: E402

#: Occupied bandwidth per family, −26 dB, measured off generated audio.
#: The coherent family is one geometry; the split-baud rungs each have their own.
#:
#: **Re-measured 2026-09-22 over 20 frames at nperseg 8192.** The originals were single-burst
#: readings, and `modem.spectrum.occupied_bandwidth`'s own docstring warns that too few
#: averages bias the width NARROW — the peak rides high on PSD noise and pushes every
#: threshold crossing inward. Rung 4 was the one that bit: 595.0 Hz reproduces exactly at
#: one burst (594.7) against 850.1 properly averaged, a 43% under-report, because its 14.6 s
#: frame gives only ~14 Welch segments. Rung 6's 45.8 s frame gives ~44 and it barely moved
#: (286.1 -> 287.1). CLAUDE.md already required this — "measure occupied bandwidth from
#: waveform geometry over tens of thousands of symbols, never from one burst" — and this
#: table predated the rule being applied here.
BW_COHERENT_HZ = 2648.0
#: Each value is the MEAN over 8 payload seeds (rng 100..107) x 20 frames, nperseg 8192 —
#: a defined statistic, not one reading. Rungs 4/6/7 are deterministic to <0.1%, but
#: rung 5 swings 8.1% with the payload bits (600.1..649.9), so a single-seed number there
#: is not reproducible and the mean is what the table declares.
BW_SPLIT_BAUD_HZ = {4: 600.1, 5: 619.1, 6: 643.1, 7: 1219.0,
                    8: 1634.3, 9: 880.0, 14: 688.6}
#: Rung 14 measured 2026-10-14 when it was appended (owner gate; rung 7's 32-FSK at half baud): 688.6 Hz
#: at -26 dB, the mean over 20 frames (seeds 100..119, range 682.6..714.4), 575.0 Hz at 99%, nperseg
#: 8192; a rung-7 frame measured alongside reads 1214.8 (table 1219.0). Half rung 7's comb, as
#: halving the spacing predicts; legal everywhere (US -26 dB <= 2800, JA 99% <= 3000).
#: Rung 5 re-measured 2026-10-11 for its re-point onto the comb (16-FSK R1, 8.33 baud, same L192):
#: 619.1 Hz at -26 dB, 550.2 Hz at 99% (P9 harness `--leg bandwidth`, 20 frames; was 612.5 / 919
#: on the BFSK payload). `docs/bench_results/rung17_repoint_2026-10-11.md`.
#: Rung 6 re-measured 2026-10-02 for its P9 re-point (owner gate the same day; m=8 R2 payload at
#: 4000/564 baud behind the same L384): 643.1 Hz at -26 dB, deterministic across seeds 100..107
#: (643.07 on every seed; the m=8 continuous-phase payload comb spans 8 x 7.09 Hz and the L384
#: preamble's splatter still sets the edges, matching P9's 619-643 Hz on its L384 arms). 99% width
#: 429.0 Hz. Legal everywhere with margin (US -26 dB <= 2800, JA 99% <= 3000). Superseded below:
#: Rung 6 re-measured 2026-09-28 when its preamble went L192 -> L384 (owner gate the same day):
#: 422.7 Hz, the mean over seeds 100..107 (data-dependent at L384, 404.8..428.7), with L192
#: re-measured alongside as a control (287.1, reproduced exactly). Twice the phase-
#: discontinuous 120 Hz preamble comb is what WIDENS it: at 25 baud the payload's own lines are
#: narrow, so the preamble's splatter sets the -26 dB edges (P9 saw the same: 619-643 Hz on
#: its L384 arms). 99% width 512.6 Hz, from 388.9. Legal everywhere with margin.
#: Rung 4 re-measured 2026-09-28 when its preamble went L192 -> L48 (owner gate 9,
#: `per_rung_preamble_2026-09-28.md`): 618.8 Hz, the mean over this table's seeds 100..107 (it
#: is data-dependent at L48: seeds 0..7 read 600.1 on every seed), with L192 re-measured
#: alongside as a control (850.1, reproduced exactly). The preamble's phase-discontinuous
#: 120 Hz comb is what set the old -26 dB edges; a quarter as much of it narrows the whole
#: key-down's width by ~230 Hz. Re-measured at the v8 flip (2026-11-11) on rung 4's 448-bit DATA block, the same
#: statistic (8 seeds x 20 frames, `test_declared_bandwidth_matches_the_emitter`): 600.1 Hz, the preamble a smaller
#: share of the longer frame.
#: Rungs 8/9 measured 2026-09-23 to the same statistic, with rung 7 re-measured
#: alongside as a control (reproduced 1219.0 Hz to 0.1%). Rung 8 is deterministic
#: across the 8 seeds (0.0% spread), rung 9 swings 1.2% (871.1..881.3). Both follow
#: their comb geometry -- 8 tones at 200 Hz spacing plus symbol-clock splatter for
#: rung 8, 100 Hz for rung 9 -- and both sit well inside the 2648 Hz coherent width
#: they would otherwise have been priced at.

#: The one incumbent figure that is manufacturer-stated rather than inferred: SCS P4dragon
#: manual §3.3, "Max. 5512 bps (compression off, @ ca. +17 dB on AWGN channel, after all
#: protocol overhead)", in 2400 Hz @ −40 dB. VARA's per-level SNRs are a conversion
#: assumption this project wrote (`results/incumbent_reference.json`), so they are carried
#: as a separate, explicitly-marked column and never used as a target.
P4_BPS, P4_SNR_DB, P4_BW_HZ = 5512.0, 17.0, 2400.0

SNR_GRID = (26, 24, 22, 20, 18, 16, 14, 12, 10, 8, 6, 4, 2, 0,
            -2, -4, -6, -8, -10, -11, -13, -15, -17, -20, -22, -26)


def capacity_bps(snr4k_db: float, bw_hz: float) -> float:
    """Shannon capacity in ``bw_hz``, given an SNR referenced to noise in 4 kHz."""
    s = 10.0 ** (snr4k_db / 10.0) * (4000.0 / bw_hz)
    return bw_hz * math.log2(1.0 + s)


def rung_bandwidth_hz(idx: int) -> float:
    """−26 dB occupied bandwidth of a rung, by family.

    Raises rather than falling back for an unlisted split-baud rung. The previous
    ``BW_CRAWL_HZ.get(idx, BW_COHERENT_HZ)`` returned the COHERENT 2648 Hz for any rung
    missing from the table, so rung 7 — a 4 kHz split-baud comb 1218.8 Hz wide — was
    silently priced at 2648 Hz the moment it was appended, corrupting the ``pct_shannon``
    column that is the G1 metric. A lookup with a plausible default is not a lookup; it is
    a wrong answer with no way to notice.
    """
    if DEFAULT_LADDER[idx].mode == "robust":
        try:
            return BW_SPLIT_BAUD_HZ[idx]
        except KeyError:
            raise KeyError(
                f"rung {idx} is split-baud but has no measured −26 dB bandwidth. Measure it "
                f"over >=20 frames at nperseg 8192 and add it to BW_SPLIT_BAUD_HZ — do NOT "
                f"let it fall back to the coherent {BW_COHERENT_HZ} Hz."
            ) from None
    return BW_COHERENT_HZ


#: The Doppler that puts `arq.rate_control._channel_for` on each measured curve
#: (`_GOOD_MAX_DOPPLER_HZ` 0.25, `_SURFACE_MAX_DOPPLER_HZ` 0.5). The controller picks its
#: channel from Doppler, not from a name, so modelling a channel column means handing it a
#: Doppler that lands there.
CHANNEL_DOPPLER_HZ = {"good": 0.1, "moderate": 0.5}


def _controller(pricing: str = "block") -> RateController:
    """The controller the DEPLOYABLE builds — `arq.link.AdaptiveLink` line for line.

    Session rungs only, ``criterion="goodput"``. ``pricing`` is the one departure and it is
    default-off: ``"block"`` is what `AdaptiveLink` constructs; ``"payload"`` ranks on
    delivered payload bits instead (backlog P2, `payload_bit_pricing_2026-09-27.md`).
    """
    return RateController(
        ladder=tuple(DEFAULT_LADDER[i] for i in sorted(session_rungs())),
        criterion="goodput", pricing=pricing)


_CTL = {"block": _controller("block")}
_BY_NAME = {p.name: i for i, p in enumerate(DEFAULT_LADDER)}


def _ctl(pricing: str) -> RateController:
    if pricing not in _CTL:
        _CTL[pricing] = _controller(pricing)
    return _CTL[pricing]


def payload_fraction(op) -> float:
    """Delivered payload bits per block bit at this point (:func:`arq.airtime.payload_bits` / k).

    0.889 on a k=972 block, 0.927 on k=1458, 0.417 on the k=96 crawl rungs (the compact frame's
    five bytes). Under ``--pricing payload`` the ``delivered`` column and the %-of-Shannon
    derived from it are multiplied by this, so the table counts what a session delivers rather
    than what the code block carries.
    """
    k = op.block_bits or 972
    return priced_bits(k, "payload") / k


def best_at(snr4k_db: float, channel: str, pricing: str = "block"):
    """The rung the station would select, and what it would deliver, at this SNR.

    **Selection calls the shipped entry point** — ``RateController.select_stateless``, the
    method `AdaptiveLink` actually ranks on — rather than re-deriving a rule here. It used to
    re-derive one (a hard floor gate plus a rank on ``info_bps × (1 − FER)``), and that
    silently disagreed with the deployable at exactly the depths this table exists to
    describe: at −12 and −13 dB@4k it reported rung 5 at 5.1 bps while the station selects
    rung 4 at 15.4 — a 3× understatement of the ladder's own shape. The mechanism is
    `RateController._eligible`: a rung priced on a measured FER curve skips the floor test,
    and rung 4's crawl-surface curve keeps delivering below its nominal −11.0 dB floor, which
    the 2026-09-21 ionospheric contact independently confirmed by decoding it 1.8 dB under
    that floor. Exactly the CLAUDE.md failure mode — two codebases describing one behaviour
    with no test between them.

    Re-deriving it is also genuinely hard to get right, which is the second reason not to: the
    eligibility rule is grid-aware (`_priced_on_curve`), because below +4 dB `expected_fer`
    clamps to the grid-bottom value rather than returning ``None``. A first attempt at this
    fix ranked on ``goodput_bps`` alone and had rung v4-4 delivering 1434 bps at −26 dB — 9908%
    of Shannon — off the clamp. The guard against that lives in the controller; use it.

    The ``delivered`` column keeps its own definition (``info_bps × (1 − FER)``, charging
    errors but no airtime): see the module docstring for why that is deliberately an upper
    bound on goodput. So two different questions get two different rules on purpose —
    *which rung* is the station's, *how much it delivers* is the like-for-like bound.
    """
    doppler = CHANNEL_DOPPLER_HZ[channel]
    op = _ctl(pricing).select_stateless(snr4k_db, fast_fading=False, doppler_hz=doppler)
    if op is None:
        return None
    idx = _BY_NAME[op.name]
    fer = expected_fer(op, snr4k_db, channel)
    raw = op.info_bps * (payload_fraction(op) if pricing == "payload" else 1.0)
    delivered = raw * (1.0 - fer) if fer is not None else raw
    return (idx, op, delivered, fer)


def rows(channel: str, pricing: str = "block"):
    out = []
    for snr in SNR_GRID:
        got = best_at(float(snr), channel, pricing)
        if got is None:
            out.append({"snr": snr, "rung": None})
            continue
        idx, op, delivered, fer = got
        bw = rung_bandwidth_hz(idx)
        out.append({
            "snr": snr, "rung": idx, "name": op.name,
            "raw_bps": op.info_bps * (payload_fraction(op) if pricing == "payload" else 1.0),
            "fer": fer, "delivered_bps": delivered, "bw_hz": bw,
            "pct_shannon": 100.0 * delivered / capacity_bps(float(snr), bw),
            "measured": fer is not None, "pricing": pricing,
        })
    return out


def render(rs, channel: str, markdown: bool, pricing: str = "block") -> str:
    p4 = 100.0 * P4_BPS / capacity_bps(P4_SNR_DB, P4_BW_HZ)
    rate = "raw bps" if pricing == "block" else "payload bps"
    lines = []
    if markdown:
        lines += [f"| SNR@4k | rung | {rate} | FER | delivered | % Shannon | vs P4 |",
                  "|---|---|---|---|---|---|---|"]
    else:
        lines += [f"{'SNR@4k':>7} {'rung':>5} {rate:>11} {'FER':>6} "
                  f"{'delivered':>10} {'%Shan':>6} {'vs P4':>6}"]
    for r in rs:
        if r["rung"] is None:
            cells = [f"{r['snr']:+d}", "—", "—", "—", "**nothing**", "—", "—"]
        else:
            fer = f"{r['fer']:.2f}" if r["measured"] else "no data"
            deliv = f"{r['delivered_bps']:.0f}" + ("" if r["measured"] else "*")
            cells = [f"{r['snr']:+d}", str(r["rung"]), f"{r['raw_bps']:.0f}", fer,
                     deliv, f"{r['pct_shannon']:.1f}%", f"{r['pct_shannon']/p4:.2f}x"]
        lines.append("| " + " | ".join(cells) + " |" if markdown
                     else f"{cells[0]:>7} {cells[1]:>5} {cells[2]:>11} {cells[3]:>6} "
                          f"{cells[4]:>10} {cells[5]:>6} {cells[6]:>6}")
    lines.append("")
    if pricing == "payload":
        lines.append("PRICING: PAYLOAD BITS. The rate column is info_bps x 8*max_payload_bytes(k)/k "
                     "(0.905 at k=972, 0.938 at k=1458, 0.083 at the k=96 crawl rungs) and the "
                     "controller ranked on the same numerator. DEFAULT-OFF; the shipped table "
                     "is --pricing block.")
    lines.append(f"* = no FER on the shipped surface at this point; the rung's RAW rate is "
                 f"shown and the real delivered figure is lower by an unmeasured amount.")
    lines.append(f"PACTOR-4's one manufacturer-stated point: {P4_BPS:.0f} bps @ "
                 f"+{P4_SNR_DB:.0f} dB AWGN in {P4_BW_HZ:.0f} Hz = {p4:.1f}% of Shannon. "
                 f"The 'vs P4' column is this row's efficiency over that.")
    lines.append(f"Channel: {channel}. Delivered charges errors but NOT retransmission "
                 f"airtime, turnaround, the keying bracket or the ACK (a further ~3.8x).")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--channel", default="moderate", choices=("good", "moderate"))
    ap.add_argument("--markdown", action="store_true")
    ap.add_argument("--json", default=None, help="also write the rows as JSON")
    ap.add_argument("--pricing", default="block", choices=PRICINGS,
                    help="what the selector and the delivered column count: block bits (the "
                         "shipped default) or delivered payload bits (backlog P2, default-off)")
    args = ap.parse_args(argv)
    rs = rows(args.channel, args.pricing)
    print(render(rs, args.channel, args.markdown, args.pricing))
    if args.json:
        Path(args.json).write_text(json.dumps(rs, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
