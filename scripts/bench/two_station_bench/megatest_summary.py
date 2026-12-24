"""One table across every megatest block: what each session proved, per direction.

Reads a megatest root written by `megatest_run.sh` (``<root>/<BLOCK>_s<i>/``) — or any directory of
two_station_exchange.py OUTDIRs — and reports, per session and direction:

  * delivery: bytes and BIT-EXACT, verified from the responder console's ``received: b'...'`` line against the
    payload file (the forensic JSONL carries only ``delivered_bytes``; a count is not a bit-exact claim);
  * clean close (``done`` and not ``gave_up``) for both stations;
  * the lateness_report verdict per station (the WS2 gate), re-run here so the table cannot go stale;
  * CONNECT attempts the initiator needed (the idle blind-gap cost, 2026-09-14 night);
  * turn_timing medians (reply latency) and decode-pass counts — ``decode_passes`` == 3 is fix A's anchor pass;
  * decision-3 fields when present (any ``anchor_first*`` key in turn_timing / rx records);
  * the ``rx`` records' ``span_anchor`` counts per station (``carrier_edge`` = the idle carrier-edge span, b-wide,
    2026-09-17) and the responder's FIRST reply latency (its CONNECT_ACK key-down), megatest block D's on-air check;
  * the drive-step record when the block used one.

Usage:  python megatest_summary.py <megatest_root> [--payload FILE] [--json OUT]
Exit 0 always (a report, not a gate); the gate verdicts are in the table.
"""
from __future__ import annotations

import argparse
import ast
import glob
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
PY = os.path.join(REPO, ".venv", "bin", "python")


def jsonl(path):
    out = []
    if not os.path.exists(path):
        return out
    for line in open(path, errors="replace"):
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def received_bytes(console_path):
    got = None
    if os.path.exists(console_path):
        for line in open(console_path, errors="replace"):
            if line.startswith("received: "):
                try:
                    got = ast.literal_eval(line[len("received: "):].strip())
                except (ValueError, SyntaxError):
                    got = b"<unparseable>"
    return got


def med(vals):
    vals = [v for v in vals if isinstance(v, (int, float))]
    return round(statistics.median(vals), 3) if vals else None


def _count(values):
    out = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return out


def lateness_verdicts(sess_dir):
    """Re-run the gate tool; map station log name -> verdict line."""
    try:
        out = subprocess.run([PY, os.path.join(HERE, "lateness_report.py"), sess_dir],
                             capture_output=True, text=True, timeout=300).stdout
    except Exception as exc:          # a report, not a gate: record why it is missing
        return {"_error": str(exc)}
    verdicts, current = {}, None
    for line in out.splitlines():
        s = line.strip()
        if s.endswith(".jsonl:") or ".jsonl:" in s.split(" ")[0]:
            current = s.split(":")[0]
        elif s.startswith("-> ") and current:
            verdicts[current] = s[3:]
    return verdicts


def direction(sess_dir, tag, want):
    inits = glob.glob(os.path.join(sess_dir, f"{tag}_*_init.jsonl"))
    resps = glob.glob(os.path.join(sess_dir, f"{tag}_*_resp.jsonl"))
    if not inits or not resps:
        return None
    ini, rsp = jsonl(inits[0]), jsonl(resps[0])
    name = lambda p: os.path.basename(p).split("_")[1]
    got = received_bytes(resps[0] + ".out")
    sess = lambda recs: next((r for r in reversed(recs) if "delivered_bytes" in r), {})
    si, sr = sess(ini), sess(rsp)
    tt = lambda recs: [r for r in recs if r.get("event") == "turn_timing"]
    passes = {}
    for r in tt(rsp) + tt(ini):
        passes[r.get("decode_passes")] = passes.get(r.get("decode_passes"), 0) + 1
    anchor_first = {}
    for r in ini + rsp:
        for k, v in r.items():
            if k.startswith("anchor_first"):
                anchor_first[(k, json.dumps(v))] = anchor_first.get((k, json.dumps(v)), 0) + 1
    connects = sum(1 for r in ini if r.get("event") == "tx" and "CONNECT" in (r.get("frames") or []))
    anchors = lambda recs: {str(k): v for k, v in sorted(
        _count(r.get("span_anchor") for r in recs if r.get("event") == "rx" and r.get("span_anchor")).items())}
    first_reply = next((r.get("reply_latency_s") for r in tt(rsp) if r.get("reply_latency_s") is not None), None)
    return {
        "dir": f"{name(inits[0])}->{name(resps[0])}",
        "bytes": None if got is None else len(got),
        "bit_exact": None if got is None else (got == want),
        "clean_init": bool(si.get("done")) and not si.get("gave_up"),
        "clean_resp": bool(sr.get("done")) and not sr.get("gave_up"),
        "connect_attempts": connects,
        "keydowns": (si.get("keydowns"), sr.get("keydowns")),
        "reply_latency_med": (med([r.get("reply_latency_s") for r in tt(ini)]),
                              med([r.get("reply_latency_s") for r in tt(rsp)])),
        "decode_passes": {str(k): v for k, v in sorted(passes.items(), key=lambda kv: str(kv[0]))},
        "anchor_first": {f"{k}={v}": n for (k, v), n in anchor_first.items()},
        "span_anchors": (anchors(ini), anchors(rsp)),
        "first_reply_latency_resp": first_reply,
        "resp_snr_med": med([r.get("snr4k_db") for r in rsp if r.get("event") == "rx"]),
        "init_snr_med": med([r.get("snr4k_db") for r in ini if r.get("event") == "rx"]),
        "init_log": os.path.basename(inits[0]), "resp_log": os.path.basename(resps[0]),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--payload", default=os.path.expanduser("~/fractor-bench-data/winlink_sized_payload.txt"))
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    want = open(a.payload, "rb").read()
    print(f"payload {len(want)} B sha256 {hashlib.sha256(want).hexdigest()[:16]}")

    sessions = sorted(d for d in glob.glob(os.path.join(a.root, "*")) if os.path.isdir(d)
                      and glob.glob(os.path.join(d, "*_init.jsonl")))
    rows = []
    payload_cache = {a.payload: want}
    for d in sessions:
        # Each megatest block may fly a different payload (blocks C and I use incompressible ASCII), so take the
        # session's own MSG=<path> from the CODE_REF.txt megatest_run.sh writes; fall back to --payload.
        sess_payload = a.payload
        ref = os.path.join(d, "CODE_REF.txt")
        if os.path.exists(ref):
            m = re.search(r"\bMSG=(\S+)", open(ref, errors="replace").read())
            if m and os.path.exists(m.group(1)):
                sess_payload = m.group(1)
        if sess_payload not in payload_cache:
            payload_cache[sess_payload] = open(sess_payload, "rb").read()
        sess_want = payload_cache[sess_payload]
        verdicts = lateness_verdicts(d)
        ds = None
        if os.path.exists(os.path.join(d, "drive_step.jsonl")):
            ds = jsonl(os.path.join(d, "drive_step.jsonl"))[-1:]
        for tag in ("A", "B"):
            r = direction(d, tag, sess_want)
            if r is None:
                continue
            r.update(session=os.path.basename(d), leg=tag,
                     gate_init=verdicts.get(r["init_log"]), gate_resp=verdicts.get(r["resp_log"]),
                     drive_step=ds[0] if ds else None)
            rows.append(r)

    hdr = f"{'session':<22}{'leg':<4}{'direction':<16}{'bytes':>6} {'exact':<6}{'clean':<6}{'CONN':>5} {'latency i/r':<14}{'passes':<34}gate init | resp"
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        clean = "yes" if r["clean_init"] and r["clean_resp"] else "NO"
        lat = f"{r['reply_latency_med'][0]}/{r['reply_latency_med'][1]}"
        gi = "PASS" if (r["gate_init"] or "").startswith("PASS") else (r["gate_init"] or "?")[:40]
        gr = "PASS" if (r["gate_resp"] or "").startswith("PASS") else (r["gate_resp"] or "?")[:40]
        print(f"{r['session']:<22}{r['leg']:<4}{r['dir']:<16}{str(r['bytes']):>6} {str(r['bit_exact']):<6}{clean:<6}"
              f"{r['connect_attempts']:>5} {lat:<14}{json.dumps(r['decode_passes']):<34}{gi} | {gr}")
        if r["anchor_first"]:
            print(f"{'':<26}anchor_first: {r['anchor_first']}")
        print(f"{'':<26}span_anchor init {r['span_anchors'][0]} | resp {r['span_anchors'][1]}; "
              f"first reply latency (resp) {r['first_reply_latency_resp']}")
        if r["drive_step"]:
            print(f"{'':<26}drive_step: {json.dumps(r['drive_step'])[:150]}")
    n = len(rows)
    exact = sum(1 for r in rows if r["bit_exact"])
    clean = sum(1 for r in rows if r["clean_init"] and r["clean_resp"])
    gates = sum(1 for r in rows if (r["gate_init"] or "").startswith("PASS") and (r["gate_resp"] or "").startswith("PASS"))
    pass3 = sum(r["decode_passes"].get("3", 0) for r in rows)
    edge = sum(r["span_anchors"][0].get("carrier_edge", 0) + r["span_anchors"][1].get("carrier_edge", 0) for r in rows)
    first = [r["first_reply_latency_resp"] for r in rows]
    print(f"\n{n} directions: bit-exact {exact}/{n}, clean close {clean}/{n}, gate PASS (both stations) {gates}/{n}, "
          f"windows decoded on pass 3: {pass3}, carrier-edge spans: {edge}, first reply latency (resp) median {med(first)}")
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(rows, fh, indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
