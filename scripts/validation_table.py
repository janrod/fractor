#!/usr/bin/env python3
"""The on-air validation table: which rungs are proven, against which real receivers.

Generated, never hand-written. The project's own rule is that a table of literals is
what it has spent days retracting, and this table in particular was rebuilt by hand on
2026-09-23 from grepped logs -- producing two rungs with false zeros, because the session
that proved them was not among the logs to hand.

Reads every ``results/active_sounding/*/decodes.json`` (written by
``decode_sounding_session.py``) and reports, per rung, at THREE units of evidence:

* **blocks** -- keyed blocks attempted at a receiver that captured, and how many yielded at
  least one bit-exact frame;
* **frames** -- the frames inside those blocks (``repeats`` per block: a coherent burst
  behind one preamble, or consecutive robust key-downs), and how many decoded. Until
  2026-09-27 the decoder scored one acquisition per block, so a block's other frames were
  never looked at; a ``decodes.json`` written before that carries no ``frames_total`` and
  its blocks are counted here as *unscored at frame level* rather than guessed;
* **receiver-sessions** -- (session, receiver) pairs that attempted the rung, and how many
  heard it at least once. This is the unit for "can this path carry this rung at all",
  and the one least inflated by a session that keyed the same rung many times;

plus the deepest in-burst SNR@4k among the decodes.

Three reading rules are enforced here rather than left to the reader:

* **A block only counts as attempted if a receiver captured it.** Roughly half of any
  KiwiSDR roster fails, and a receiver that wrote nothing is evidence about the roster,
  not about the rung. Those rows are reported separately as attrition.
* **``snr4k_inburst_db`` is only meaningful on a decode.** On a failed block it reads the
  band, so the "deepest" column is computed over decodes alone and is blank when a rung
  has none.
* **It is NaN by design on the coherent rungs**, whose evidence is the bit-exact recovery
  rather than a level, so those show a decode count with no depth.

Usage::

    python scripts/validation_table.py
    python scripts/validation_table.py --markdown
    python scripts/validation_table.py --since 20260923
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from arq.rate_control import DEFAULT_LADDER  # noqa: E402


def ladder_facts() -> dict:
    """Name, rate and declared floor per rung, straight from the shipped ladder."""
    out = {}
    for idx, op in enumerate(DEFAULT_LADDER):
        out[idx] = {
            "name": getattr(op, "name", f"rung{idx}"),
            "info_bps": getattr(op, "info_bps", None),
            "floor_db": getattr(op, "snr_floor_db", None),
        }
    return out


def collect(root: Path, since: str | None) -> tuple[dict, dict, int]:
    per = defaultdict(lambda: {"decoded": 0, "attempted": 0, "deepest": None,
                               "sessions": set(), "receivers": set(),
                               "frames_decoded": 0, "frames_attempted": 0,
                               "frame_unscored_blocks": 0,
                               "rs_attempted": set(), "rs_decoded": set()})
    attrition = {"receiver_slots": 0, "no_capture": 0, "truncated": 0,
                 "cw_receivers": 0, "cw_heard": 0}
    sessions = 0
    for path in sorted(root.glob("*/decodes.json")):
        if since and path.parent.name < since:
            continue
        try:
            rec = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        sessions += 1
        if rec.get("index_version") != 5:
            # a decode written before the v5 renumbering numbers its rungs the v4 way (W-v5 B2)
            from active_sounding_plan import v4_spec_to_v5
            for r in rec.get("receivers", []):
                for b in r.get("blocks", []):
                    if "rung" in b:
                        b["rung"] = v4_spec_to_v5(b["rung"])
        for r in rec.get("receivers", []):
            attrition["receiver_slots"] += 1
            if not r.get("capture"):
                attrition["no_capture"] += 1
            cw = r.get("cw_id") or []
            if cw:
                # The CW-ID control (sessions from 2026-09-27): did this receiver hear
                # THIS transmitter at all, independent of whether any rung decoded.
                # The receiver-level verdict (local-null rule) wins when the file has one.
                attrition["cw_receivers"] += 1
                rv = r.get("cw_id_receiver")
                attrition["cw_heard"] += int(rv["heard"] if rv else
                                             any(c.get("heard") for c in cw))
            rs = (rec.get("session"), r.get("receiver"))
            for b in r.get("blocks", []):
                status = b.get("status")
                if status == "no_capture":
                    continue
                if status == "window_outside_recording":
                    attrition["truncated"] += 1
                    continue
                d = per[b["rung"]]
                d["attempted"] += 1
                d["sessions"].add(rec.get("session"))
                d["rs_attempted"].add(rs)
                if "frames_total" in b:
                    d["frames_attempted"] += int(b["frames_total"])
                    d["frames_decoded"] += len(b.get("frames_decoded") or [])
                else:
                    d["frame_unscored_blocks"] += 1
                if b.get("bit_exact"):
                    d["rs_decoded"].add(rs)
                    d["decoded"] += 1
                    d["receivers"].add(r["receiver"])
                    snr = b.get("snr4k_inburst_db")
                    if snr is not None and (d["deepest"] is None or snr < d["deepest"]):
                        d["deepest"] = snr
    return per, attrition, sessions


def sort_key(rung):
    return (0, rung) if isinstance(rung, int) else (1, str(rung))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--root", default="results/active_sounding")
    p.add_argument("--since", default=None, help="only sessions on/after this stamp prefix")
    p.add_argument("--markdown", action="store_true")
    args = p.parse_args(argv)

    root = Path(args.root)
    if not root.exists():
        print(f"no such directory: {root}", file=sys.stderr)
        return 2

    per, attrition, sessions = collect(root, args.since)
    facts = ladder_facts()
    if sessions == 0:
        print(f"no decodes.json under {root} — run decode_sounding_session.py first",
              file=sys.stderr)
        return 1
    if not per:
        # Sessions exist but not one block was both captured and inside its recording.
        # That is a real, reportable state -- a roster that failed -- and it must not be
        # confused with "no evidence collected", nor printed as a table of zeros.
        print(f"no rung was tested across {sessions} session(s): every block was either "
              f"uncaptured or outside its recording\n")
        slots = attrition["receiver_slots"]
        print(f"roster attrition: {attrition['no_capture']}/{slots} receiver-sessions "
              f"captured nothing, {attrition['truncated']} blocks fell outside a recording")
        return 0

    rows = []
    for rung in sorted(per, key=sort_key):
        d = per[rung]
        f = facts.get(rung, {}) if isinstance(rung, int) else {}
        floor = f.get("floor_db")
        deep = d["deepest"]
        margin = (deep - floor) if (deep is not None and floor is not None) else None
        rows.append({
            "rung": rung,
            "name": f.get("name", str(rung)),
            "bps": f.get("info_bps"),
            "floor": floor,
            "decoded": d["decoded"],
            "attempted": d["attempted"],
            # Frame counts are only defined when every block of the rung was scored per
            # frame; a partial sum would read as a (wrong) frame rate.
            "frames_decoded": d["frames_decoded"] if not d["frame_unscored_blocks"] else None,
            "frames_attempted": (d["frames_attempted"] if not d["frame_unscored_blocks"]
                                 else None),
            "frame_unscored_blocks": d["frame_unscored_blocks"],
            "rs_decoded": len(d["rs_decoded"]),
            "rs_attempted": len(d["rs_attempted"]),
            "deepest": deep,
            "margin": margin,
            "receivers": len(d["receivers"]),
            "sessions": len(d["sessions"]),
        })

    def fmt(v, spec, dash="--"):
        """Format, padding the missing-value dash to the same width as a real number,
        so a column of Nones cannot visually merge with its neighbour."""
        if v is not None:
            return format(v, spec)
        width = "".join(c for c in spec.split(".")[0] if c.isdigit())
        return dash.rjust(int(width)) if width else dash

    def frames_cell(r):
        if r["frames_attempted"] is None:
            return f"-- ({r['frame_unscored_blocks']} blk unscored)"
        return f"{r['frames_decoded']}/{r['frames_attempted']}"

    if args.markdown:
        print(f"<!-- generated by scripts/validation_table.py over {sessions} sessions -->\n")
        print("| rung | name | bps | floor | blocks dec/att | frames dec/att | "
              "rx-sessions dec/att | deepest decode | margin | rx |")
        print("|---|---|---|---|---|---|---|---|---|---|")
        for r in rows:
            print(f"| {r['rung']} | `{r['name']}` | {fmt(r['bps'],'.1f')} | "
                  f"{fmt(r['floor'],'+.1f')} | {r['decoded']}/{r['attempted']} | "
                  f"{frames_cell(r)} | {r['rs_decoded']}/{r['rs_attempted']} | "
                  f"{fmt(r['deepest'],'+.1f')} | {fmt(r['margin'],'+.1f')} | {r['receivers']} |")
    else:
        print(f"on-air validation over {sessions} sessions with persisted decodes\n")
        print(f"{'rung':<9}{'name':<24}{'bps':>8}{'floor':>7}{'blocks':>10}"
              f"{'rate':>6}{'frames':>11}{'rate':>6}{'rx-sess':>9}{'rate':>6}"
              f"{'deepest':>9}{'margin':>8}{'rx':>4}")

        def pct(a, b):
            return f"{100*a/b:.0f}%" if (b and a is not None) else "--"

        for r in rows:
            fr = (f"{r['frames_decoded']:>5}/{r['frames_attempted']:<5}"
                  if r["frames_attempted"] is not None else f"{'--':>11}")
            print(f"{str(r['rung'])[:8]:<9}{str(r['name'])[:23]:<24}{fmt(r['bps'],'8.1f')}"
                  f"{fmt(r['floor'],'+7.1f')}{r['decoded']:>5}/{r['attempted']:<4}"
                  f"{pct(r['decoded'], r['attempted']):>6}{fr}"
                  f"{pct(r['frames_decoded'], r['frames_attempted']):>6}"
                  f"{r['rs_decoded']:>4}/{r['rs_attempted']:<4}"
                  f"{pct(r['rs_decoded'], r['rs_attempted']):>6}"
                  f"{fmt(r['deepest'],'+9.1f')}{fmt(r['margin'],'+8.1f')}"
                  f"{r['receivers']:>4}")
        unscored = sum(r["frame_unscored_blocks"] for r in rows)
        if unscored:
            print(f"\n{unscored} blocks come from a decodes.json written before per-frame "
                  f"scoring (2026-09-27); their rungs show no frame count -- re-run "
                  f"decode_sounding_session.py on those sessions.")

        never = [i for i in sorted(facts) if per.get(i, {}).get("decoded", 0) == 0]
        if never:
            print(f"\nnever decoded on air: rungs {', '.join(str(i) for i in never)}")
        slots = attrition["receiver_slots"]
        if slots:
            print(f"\nroster attrition: {attrition['no_capture']}/{slots} receiver-sessions "
                  f"captured nothing ({100*attrition['no_capture']/slots:.0f}%), "
                  f"{attrition['truncated']} blocks fell outside a recording")
        if attrition["cw_receivers"]:
            print(f"CW-ID control: {attrition['cw_heard']}/{attrition['cw_receivers']} "
                  f"receiver-sessions that carried a CW ID heard it")
        print("\nsnr4k_inburst is NaN by design on coherent rungs and reads the BAND on a "
              "failed block, so 'deepest' is over decodes only.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
