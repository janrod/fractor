"""The station's own checks for the console, and the guarded setup PTT test.

`prd_alpha_operator_ui_and_installer.md` §4.4. The verdicts are the station's own
(`readiness_probe.py` runs the station's functions), so they cannot drift from what the station
will do at bring-up. The readiness panel's rows that once combined them were retired by deletion
with the always-on station (UI review A3, 2026-12-10); the PTT test and the dial helpers remain.

**The setup PTT test is a keying path**, so it goes through the same interlock as the station
(standing rule, 2026-09-21: every keying path goes through `check_transmit` on the dial the rig
reads back). Before this module, `discovery.ptt_pulse_cat` keyed the rig with no band-plan or
antenna check at all. Where the PTT method has no CAT (raw RTS/DTR, VOX) the dial cannot be
read back, so the test is allowed only into a declared ``dummy`` load, which radiates nothing.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import discovery
from config_store import StationConfig

GUI_DIR = Path(__file__).resolve().parent
PROBE = GUI_DIR / "readiness_probe.py"

#: How long a passed PTT test stays green. A rig re-cabled since is the case this catches.
PTT_TEST_VALID_S = 12 * 3600.0

CAT_METHODS = ("rig", "rts", "dtr", "cm108")


def rig_signature(cfg: StationConfig) -> str:
    """What a PTT test result is valid for: change any of these and it must be re-run."""
    return "|".join((cfg.ptt_method, cfg.rig_model, cfg.rig_port, cfg.ptt_port, cfg.civaddr))


def ptt_passed(cfg: StationConfig, state: dict | None = None) -> bool:
    """Has a PTT test passed on this rig wiring, ever (UI review U11)? The station answers calls only then: it keys
    nothing unprompted before the operator has seen this rig key and release. VOX has nothing to test. Unlike the
    Rig step's 12-hour freshness this does not expire; a changed rig signature resets it."""
    if (cfg.ptt_method or "rig") == "vox":
        return True
    if state is None:
        import datadir  # noqa: PLC0415
        state = datadir.load_state()
    return state.get("ptt_tested_at") is not None and state.get("ptt_tested_sig") == rig_signature(cfg)


def _int(s: str) -> int | None:
    try:
        return int(s, 0) if s.strip() else None
    except ValueError:
        return None


def read_dial(cfg: StationConfig) -> dict:
    """CAT read-back of the dial and mode. ``{ok, freq_hz, mode, detail}``.

    Opens the rig's serial port for one rigctl command, so the caller must not run it while
    a station holds the port (the UI disables the button while a session runs).
    """
    if cfg.ptt_method not in CAT_METHODS:
        return {"ok": False, "freq_hz": None, "mode": None,
                "detail": f"PTT method {cfg.ptt_method!r} has no CAT, so the dial cannot be "
                          "read back"}
    if not (cfg.rig_model and cfg.rig_port):
        return {"ok": False, "freq_hz": None, "mode": None,
                "detail": "No rig set (Station)"}
    return discovery.probe_cat(cfg.rig_model, cfg.rig_port, _int(cfg.rig_baud),
                               _int(cfg.civaddr))


def dial_problems(cfg: StationConfig, hz: float) -> list[str]:
    """Why the station would refuse to key on ``hz`` under this config: the antenna interlock and the declared
    jurisdiction's band plan, for the station's own emission (`radio.band_plan.STATION_OBW_HZ`). Pure, no rig; the
    frequency selector's check, and `set_dial`'s before any CAT command."""
    from radio.antenna import check_antenna  # noqa: PLC0415
    from radio.band_plan import STATION_EMISSION_SPAN_HZ, STATION_OBW_HZ, check_transmit  # noqa: PLC0415
    return (list(check_antenna(float(hz), cfg.antenna or ""))
            + check_transmit(float(hz), STATION_OBW_HZ, emission_span_hz=STATION_EMISSION_SPAN_HZ,
                             jurisdiction=cfg.jurisdiction.strip() or None,
                             licence_class=cfg.licence_class.strip() or None))


def set_dial(cfg: StationConfig, hz: float, read_dial_fn=None, set_fn=None) -> dict:
    """One CAT "set to" with no station running (owner 2026-12-06): refused, with nothing sent, where
    :func:`dial_problems` refuses; then the dial is read back and must match within 10 Hz. ``{ok, dial_hz, error}``.
    Opens the rig's port for two rigctl commands, so never while a station holds it."""
    read_dial_fn = read_dial_fn or read_dial
    set_fn = set_fn or discovery.set_freq_cat
    if cfg.ptt_method not in CAT_METHODS or not (cfg.rig_model and cfg.rig_port):
        return {"ok": False, "dial_hz": None, "error": "no CAT: set the radio and its serial port first"}
    bad = dial_problems(cfg, hz)
    if bad:
        return {"ok": False, "dial_hz": None, "error": "not tuned: " + "; ".join(bad)}
    err = set_fn(cfg.rig_model, cfg.rig_port, int(round(hz)), _int(cfg.rig_baud), _int(cfg.civaddr))
    if err:
        return {"ok": False, "dial_hz": None, "error": f"CAT: {err}"}
    d = read_dial_fn(cfg)
    dial = d.get("freq_hz")
    ok = bool(d.get("ok")) and dial is not None and abs(float(dial) - float(hz)) <= 10.0
    return {"ok": ok, "dial_hz": dial, "mode": d.get("mode"),
            **({} if ok else {"error": f"the rig reads back {dial} Hz, not {float(hz):.0f}"})}


def station_verdicts(cfg: StationConfig, dial_hz: float | None, mode: str | None,
                     timeout: float = 60.0) -> dict:
    """Run the station's own checks in a subprocess. Raises RuntimeError if the probe fails."""
    argv = [sys.executable, str(PROBE), "--callsign", cfg.callsign or "",
            "--antenna", cfg.antenna or "", "--mode", mode or ""]
    if dial_hz is not None:
        argv += ["--dial", str(float(dial_hz))]
    if cfg.set_mode.strip():
        argv += ["--set-mode", cfg.set_mode.strip()]
    if cfg.jurisdiction.strip():
        argv += ["--jurisdiction", cfg.jurisdiction.strip()]
    if cfg.licence_class.strip():
        argv += ["--licence-class", cfg.licence_class.strip()]
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                       cwd=str(GUI_DIR.parents[1]))
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[-400:] or "readiness probe failed")
    return json.loads(r.stdout.strip().splitlines()[-1])


# --------------------------------------------------------------------------- PTT test
def guarded_ptt_test(cfg: StationConfig, seconds: float = 0.5,
                     verdicts_fn=station_verdicts, read_dial_fn=read_dial,
                     pulse_cat=discovery.ptt_pulse_cat,
                     pulse_serial=discovery.ptt_pulse_serial) -> tuple[bool, str]:
    """Key PTT for ``seconds`` — only if the station's own interlock would allow it here.

    Returns ``(ok, message)``. Refuses (without keying) when:

    * the PTT method has CAT but the dial cannot be read back;
    * the antenna interlock or the band plan refuses the read-back dial;
    * the PTT method has no CAT (raw RTS/DTR) and the antenna is not declared ``dummy``.
    """
    if cfg.ptt_method == "vox":
        return False, "VOX keys on audio — there is no PTT line to test"
    if cfg.ptt_method in CAT_METHODS:
        d = read_dial_fn(cfg)
        if not d.get("ok") or not d.get("freq_hz"):
            return False, f"not keyed: could not read the dial back ({d.get('detail')})"
        v = verdicts_fn(cfg, float(d["freq_hz"]), d.get("mode"))
        bad = [v[k]["text"] for k in ("antenna", "band_plan") if not v.get(k, {}).get("ok")]
        if bad:
            return False, "not keyed: " + "; ".join(bad)
        err = pulse_cat(cfg.rig_model, cfg.rig_port, _int(cfg.rig_baud), cfg.ptt_method,
                        cfg.ptt_port or None, _int(cfg.civaddr), seconds)
        where = f"{float(d['freq_hz']) / 1e6:.4f} MHz"
        return (err is None,
                f"PTT keyed and released on {where}" if err is None else f"PTT failed: {err}")
    if cfg.ptt_method in ("serial-rts", "serial-dtr"):
        if (cfg.antenna or "").strip().lower() != "dummy":
            return False, ("not keyed: raw serial PTT has no CAT, so the dial cannot be read "
                           "back and the band plan cannot be checked. Test it into a dummy load "
                           "(declare the antenna 'dummy'), or use a CAT PTT method")
        port = cfg.ptt_port or cfg.rig_port
        if not port:
            return False, "not keyed: no serial port configured"
        err = pulse_serial(port, cfg.ptt_method.split("-")[1], seconds)
        return err is None, ("PTT keyed and released (dummy load)" if err is None
                             else f"PTT failed: {err}")
    return False, f"unknown PTT method {cfg.ptt_method!r}"
