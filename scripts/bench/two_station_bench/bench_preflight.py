"""Pre-transmit readiness check for a TX -> RX pair. Reads only; never keys a transmitter.

Run this first after powering the bench up. It catches the things that have cost us runs: a radio on
the wrong frequency or mode, a codec that moved or is missing, a rig still keyed, and a capped radio
whose power cannot be read (the IC-7300 is 100 W on a bench built for <=10 W, so bench_rigs refuses to
key it unless its power reads within the cap).

Env: TX / RX (default tx500 -> ftx1f). Run from the repo root.
"""
import os, sys
sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_rigs import Rig

EXPECT_HZ = os.environ.get("EXPECT_HZ", "28580000")


def check(r, role):
    ok = True
    print(f"-- {r.name} ({role}) --")
    f = r.q("f")
    if f == "rej":
        # Every CAT read fails the same way when the radio is off or the cable is out. Say that once,
        # rather than reporting "mode rejected" and (worse) "KEYED" for what is really an unknown.
        print("   CAT    : unreachable — radio powered off, cable out, or wrong port/baud")
        print("            (a powered-down bench looks exactly like this; power up and re-run)")
        ok = False
    else:
        print(f"   freq   : {f}" + ("" if f == EXPECT_HZ else f"   <-- expected {EXPECT_HZ}"))
        ok &= (f == EXPECT_HZ)
        m = r.q("m")
        print(f"   mode   : {m}")
        t = r.q("t")
        if t == "0":
            print("   PTT    : down")
        elif t == "1":
            print("   PTT    : 1   <-- KEYED, clear it before running anything")
            ok = False
        else:
            print(f"   PTT    : {t}   <-- could not read PTT state")
            ok = False
    w = r.power_w()
    cap = r.cfg.get("cap_w")
    if cap is not None:
        if w is None:
            print(f"   power  : unreadable   <-- capped at {cap:.0f} W, harness will REFUSE to key"); ok = False
        else:
            bad = w > cap
            print(f"   power  : {w:.2f} W (cap {cap:.0f})" + ("   <-- ABOVE CAP" if bad else ""))
            ok &= not bad
    elif w is not None:
        print(f"   power  : {w:.2f} W")
    else:
        print("   power  : not reportable over CAT (front panel only)")
    try:
        i, nin, o, nout = r.codec()
        print(f"   codec  : capture dev {i} ({nin} ch), playback dev {o} ({nout} ch)")
    except SystemExit as e:
        print(f"   codec  : {e}"); ok = False
    for lvl in ("AGC", "PREAMP", "ATT", "RF"):
        v = r.q("l", lvl)
        if v != "rej":
            print(f"   {lvl:<7}: {v}")
    return ok


if __name__ == "__main__":
    tx, rx = os.environ.get("TX", "tx500"), os.environ.get("RX", "ftx1f")
    print(f"Preflight: {tx} -> {rx}, expecting {EXPECT_HZ} Hz\n")
    good = True
    for name, role in ((tx, "transmit"), (rx, "receive")):
        try:
            good &= check(Rig(name), role)
        except SystemExit as e:
            print(f"-- {name} ({role}) --\n   FAILED: {e}"); good = False
        print()
    import shutil
    print(f"   airspyhf_rx: {'found' if shutil.which('airspyhf_rx') else 'NOT FOUND (SDR control runs will fail)'}")
    print("\nRESULT:", "ready" if good else "NOT ready — fix the items marked above before transmitting")
    sys.exit(0 if good else 1)
