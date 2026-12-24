"""The console's API client against the real station API (`scripts/stations/station_api.py`): a plain command answers
with its reply, a deferred one (check, ptt_test, calibrate) with its result event, and a station that is down answers
with an error, not an exception. Found 2026-12-06: Send failed on the bench because this module was never shipped,
while the page tests passed on an injected fake."""
from __future__ import annotations

import importlib.util
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "gui"))

import station_client  # noqa: E402
import session_ctl  # noqa: E402


def _api(on_command):
    spec = importlib.util.spec_from_file_location("station_api_client_t", ROOT / "scripts/stations/station_api.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.StationApi(port=0, on_command=on_command).start()


def test_a_call_gets_its_reply():
    got = []
    api = _api(lambda m: (got.append(m) or True, {"target": m.get("target")}))
    try:
        r = station_client.command("call", port=api.port, target="AB1CD", b64="aGk=")
        assert r["ok"] is True and r["target"] == "AB1CD"
        assert got[0]["cmd"] == "call" and got[0]["b64"] == "aGk="
    finally:
        api.close()


def test_a_deferred_command_answers_with_its_result_event():
    holder = {}

    def on_command(m):
        # the daemon queues the job and answers later, as an event carrying the command's id
        threading.Timer(0.2, lambda: holder["api"].publish(
            {"event": "calibrate_result", "cid": m["id"], "ok": True, "band": "10m", "peak": 0.1})).start()
        return True, {"queued": True}
    api = holder["api"] = _api(on_command)
    try:
        r = station_client.command("calibrate", port=api.port)
        assert r == {"ok": True, "band": "10m", "peak": 0.1}
    finally:
        api.close()


def test_a_station_that_is_down_answers_with_an_error():
    r = station_client.command("status", port=1)
    assert r["ok"] is False and "not reachable" in r["error"]


def test_the_controller_uses_the_shipped_client_by_default():
    ctl = session_ctl.SessionController()
    assert getattr(ctl, "command_fn", None) is None
    r = ctl._cmd("status")                      # imports station_client; no station on 8310 in the test
    assert set(r) >= {"ok"}
