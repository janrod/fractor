"""Mid-session transmit-drive step for a two-station bench run (megatest block C).

Why: fix A's third decode pass (anchor appended when the last two commanded rungs exclude it) only runs on air
when the responder has sent >= 2 DISTINCT rate reports inside one session. A steady bench path produces one. Stepping
the initiator's codec output level down after the first DATA burst moves the responder's measured SNR, so its next
report commands a different rung — the second distinct report — and the initiator's anchor-rung DISCONNECT then
arrives at a receiver whose pass plan needs the third pass.

How: watch the initiator's forensic JSONL (written by station_v0_03 via two_station_exchange.py). On the Nth `tx`
record whose frames include DATA, wait `--delay` seconds, then set the codec's output level to `--step-db` with the
compiled CoreAudio tool `codec_level`. ALWAYS restore the original level on exit — normal end, timeout, SIGINT or
SIGTERM — and verify the restore by readback. Never mutes, never changes the default device, never touches PTT.

Usage (run alongside the harness, same OUTDIR):
  python drive_step.py --log OUTDIR/A_ftx1f_init.jsonl --codec "USB Audio Device" --step-db -30 --delay 0.5
Exit: 0 step applied and restored; 1 trigger never seen (restored/untouched); 2 codec tool failure; 3 restore failed (LOUD).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time

# The compiled CoreAudio helper. Built from codec_level.swift next to this file:
#   swiftc -O codec_level.swift -o codec_level
# CODEC_LEVEL_BIN overrides the location.
TOOL = os.environ.get("CODEC_LEVEL_BIN") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "codec_level")
if not os.access(TOOL, os.X_OK):
    sys.exit(f"drive_step: codec_level helper not found at {TOOL}; build it with "
             f"`swiftc -O codec_level.swift -o codec_level` in {os.path.dirname(os.path.abspath(__file__))}")


def level(codec: str) -> float:
    out = subprocess.run([TOOL, "get", codec], capture_output=True, text=True, timeout=20)
    if out.returncode != 0:
        raise RuntimeError(f"codec_level get failed rc={out.returncode}: {out.stderr.strip()}")
    vals = [float(v) for v in re.findall(r"ch\d+=(-?\d+\.\d+)dB", out.stdout)]
    if not vals:
        raise RuntimeError(f"no level in {out.stdout!r}")
    return vals[0]


def set_level(codec: str, db: float) -> None:
    out = subprocess.run([TOOL, "set", codec, f"{db:.3f}"], capture_output=True, text=True, timeout=20)
    if out.returncode != 0:
        raise RuntimeError(f"codec_level set {db} failed rc={out.returncode}: {out.stderr.strip()}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", required=True, help="initiator forensic JSONL to watch")
    ap.add_argument("--codec", required=True, help="exact CoreAudio device name of the initiator's codec")
    ap.add_argument("--step-db", type=float, required=True, help="output level to step to (dB)")
    ap.add_argument("--delay", type=float, default=0.5, help="seconds after the trigger tx record")
    ap.add_argument("--nth-data", type=int, default=1, help="trigger on the Nth tx record carrying DATA")
    ap.add_argument("--timeout", type=float, default=900.0, help="give up (and restore) after this many seconds")
    ap.add_argument("--hold", type=float, default=None,
                    help="restore after holding the step this long (default: hold until the log shows a session record)")
    ap.add_argument("--record", default=None, help="append a JSON line describing what was done here")
    a = ap.parse_args()

    if a.step_db > 0 or a.step_db < -60:
        print(f"refusing step {a.step_db} dB: outside [-60, 0]", file=sys.stderr)
        return 2
    try:
        orig = level(a.codec)
    except Exception as exc:
        print(f"drive_step: {exc}", file=sys.stderr)
        return 2
    if a.step_db > orig:
        print(f"refusing step UP ({orig:.3f} -> {a.step_db:.3f} dB): a drive step may only reduce drive "
              f"(overdrive risk)", file=sys.stderr)
        return 2

    state = {"stepped": False, "restored": False}
    rec = {"codec": a.codec, "orig_db": orig, "step_db": a.step_db, "log": a.log}

    def restore(reason: str) -> int:
        if state["restored"]:
            return 0
        state["restored"] = True
        if not state["stepped"]:
            rec.update(outcome=f"not stepped ({reason})")
            return 0
        try:
            set_level(a.codec, orig)
            got = level(a.codec)
        except Exception as exc:
            print(f"!!! drive_step RESTORE FAILED ({exc}) — set {a.codec} back to {orig:.3f} dB BY HAND",
                  file=sys.stderr)
            rec.update(outcome=f"RESTORE FAILED: {exc}")
            return 3
        if abs(got - orig) > 0.5:
            print(f"!!! drive_step restore readback {got:.3f} != {orig:.3f} dB — fix BY HAND", file=sys.stderr)
            rec.update(outcome="RESTORE READBACK MISMATCH", restored_db=got)
            return 3
        rec.update(outcome=f"restored ({reason})", restored_db=got, restored_at=time.time())
        return 0

    def on_signal(signum, _frame):
        rc = restore(f"signal {signum}")
        write_record()
        sys.exit(rc if rc else 128 + signum)

    def write_record():
        # Exactly once per run: the signal handler and the `finally` path both reach here.
        if a.record and not state.get("recorded"):
            state["recorded"] = True
            with open(a.record, "a") as fh:
                fh.write(json.dumps(rec) + "\n")

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    t0 = time.time()
    pos, seen_data, rc = 0, 0, 1
    try:
        while time.time() - t0 < a.timeout:
            if os.path.exists(a.log):
                with open(a.log) as fh:
                    fh.seek(pos)
                    chunk = fh.read()
                    # only consume complete lines
                    cut = chunk.rfind("\n") + 1
                    pos += cut
                for line in chunk[:cut].splitlines():
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if not state["stepped"] and d.get("event") == "tx" and "DATA" in (d.get("frames") or []):
                        seen_data += 1
                        if seen_data == a.nth_data:
                            time.sleep(a.delay)
                            set_level(a.codec, a.step_db)
                            state["stepped"] = True
                            rec.update(stepped_at=time.time(), trigger_t=d.get("t"), trigger_n=d.get("n"),
                                       stepped_db=level(a.codec))
                            print(f"drive_step: {a.codec} {orig:.3f} -> {a.step_db:.3f} dB after tx n={d.get('n')}",
                                  flush=True)
                            t_step = time.time()
                    if state["stepped"] and a.hold is None and "delivered_bytes" in d:
                        rc = 0
                        raise StopIteration
                if state["stepped"] and a.hold is not None and time.time() - t_step >= a.hold:
                    rc = 0
                    raise StopIteration
            time.sleep(0.05)
        rec.update(timeout=True)
    except StopIteration:
        pass
    except Exception as exc:
        print(f"drive_step: {exc}", file=sys.stderr)
        rc = 2
    finally:
        rrc = restore("end")
        write_record()
    return rrc if rrc else (rc if state["stepped"] or rc == 2 else 1)


if __name__ == "__main__":
    sys.exit(main())
