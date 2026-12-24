"""The UI's configuration home is the station's `.env` (`prd_alpha_operator_ui_and_installer.md` §4.1),
and the token gate for a UI served beyond localhost (§4.7.1). Ported from revision 1's
`test_operator_core.py`; the jurisdiction, licence-class and inbox keys added 2026-11-21.
"""
from __future__ import annotations

import asyncio
import re
import sys
from dataclasses import fields
from pathlib import Path

GUI = Path(__file__).resolve().parents[1]
REPO = GUI.parents[1]
sys.path.insert(0, str(GUI))
sys.path.insert(0, str(REPO))

import auth  # noqa: E402
import config_store  # noqa: E402
from radio.station_env import parse_dotenv  # noqa: E402


# --------------------------------------------------------------------------- config_store
def test_update_preserves_comments_and_unknown_keys():
    text = ("# my notes\nFRACTOR_CALLSIGN=N0CALL  # change me\n\nOTHER_THING=keep\n"
            "FRACTOR_RIG_PORT=/dev/a\n")
    out = config_store.update_text(text, {"FRACTOR_CALLSIGN": "JA1XYZ",
                                          "FRACTOR_ANTENNA_BAND": "15m"})
    assert "# my notes" in out and "OTHER_THING=keep" in out
    vals = parse_dotenv(out)
    assert vals["FRACTOR_CALLSIGN"] == "JA1XYZ"
    assert vals["FRACTOR_ANTENNA_BAND"] == "15m"
    assert vals["FRACTOR_RIG_PORT"] == "/dev/a"


def test_duplicated_key_is_rewritten_everywhere():
    """parse_dotenv keeps the LAST occurrence; a writer that fixed only the first would leave
    the station reading the stale one."""
    out = config_store.update_text("FRACTOR_CALLSIGN=A1A\nFRACTOR_CALLSIGN=B2B\n",
                                   {"FRACTOR_CALLSIGN": "JA1XYZ"})
    assert parse_dotenv(out)["FRACTOR_CALLSIGN"] == "JA1XYZ"


def test_values_with_spaces_or_hash_round_trip_through_the_station_parser():
    out = config_store.update_text("", {"FRACTOR_AUDIO_DEVICE": "USB Audio CODEC #2"})
    assert parse_dotenv(out)["FRACTOR_AUDIO_DEVICE"] == "USB Audio CODEC #2"


def test_save_load_round_trip_from_the_example(tmp_path):
    example = tmp_path / ".env.example"
    example.write_text((REPO / ".env.example").read_text())
    env = tmp_path / ".env"
    cfg = config_store.StationConfig(callsign="JA1XYZ", antenna="15m", rig_model="3073",
                                     rig_port="/dev/cu.x", tx_peak="0.066", jurisdiction="US",
                                     licence_class="general", inbox="/tmp/in")
    config_store.save(cfg, env, example)
    text = env.read_text()
    assert "The station's file is `station.env`" in text, "the example's comments must survive"
    back = config_store.load(env)
    assert (back.callsign, back.antenna, back.tx_peak) == ("JA1XYZ", "15m", "0.066")
    assert (back.jurisdiction, back.licence_class, back.inbox) == ("US", "general", "/tmp/in")
    assert not back.needs_wizard


def test_jurisdiction_written_on_the_examples_own_line(tmp_path):
    """The example ships FRACTOR_JURISDICTION= with its explanation; the writer fills that line
    rather than appending a second one under its own banner."""
    example = tmp_path / ".env.example"
    example.write_text((REPO / ".env.example").read_text())
    env = tmp_path / ".env"
    config_store.save(config_store.StationConfig(callsign="JA1XYZ", jurisdiction="JA"), env, example)
    assert len(re.findall(r"^FRACTOR_JURISDICTION=", env.read_text(), re.M)) == 1


def test_every_station_read_key_is_in_the_example():
    """A key the UI writes for the station must be one `.env.example` documents."""
    example = parse_dotenv((REPO / ".env.example").read_text())
    ui_only = {"FRACTOR_PTT_METHOD", "FRACTOR_CIVADDR", "FRACTOR_SET_MODE", "FRACTOR_TX_PEAK"}
    for key in config_store.KEYS.values():
        if key not in ui_only:
            assert key in example, key


def test_empty_values_stay_unset_for_the_station():
    """An empty FRACTOR_ANTENNA_BAND or FRACTOR_JURISDICTION must not be exported: unset is the
    station's refuse (antenna) or all-five-plans (jurisdiction), and the UI must not invent either."""
    env = config_store.station_env(config_store.StationConfig(callsign="JA1XYZ"))
    assert "FRACTOR_ANTENNA_BAND" not in env and "FRACTOR_JURISDICTION" not in env
    assert env["FRACTOR_CALLSIGN"] == "JA1XYZ"


def test_config_fields_never_hold_none_or_numbers():
    """A NiceGUI select with empty options writes None into its bound field; ui.number writes
    floats. Found by revision 1's first headless launch: a None rig_port crashed rig_signature()."""
    cfg = config_store.StationConfig()
    cfg.rig_port = None
    cfg.rig_model = 3073
    assert cfg.rig_port == "" and cfg.rig_model == "3073"
    assert {f.name for f in fields(cfg)} == set(config_store.KEYS)


# --------------------------------------------------------------------------- auth
async def _ok_app(scope, receive, send):
    if scope["type"] == "http":
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def _asgi(gate, scope):
    sent = []

    async def receive():
        return {"type": "http.request"}

    async def send(m):
        sent.append(m)
    asyncio.run(gate(scope, receive, send))
    return sent


def test_token_gate_refuses_without_token_and_sets_cookie_with_it():
    gate = auth.TokenGate(_ok_app, "secret")
    base = {"type": "http", "headers": [], "query_string": b""}
    assert _asgi(gate, base)[0]["status"] == 403
    assert _asgi(gate, {**base, "query_string": b"token=wrong"})[0]["status"] == 403
    sent = _asgi(gate, {**base, "query_string": b"token=secret"})
    assert sent[0]["status"] == 200
    assert any(h[0] == b"set-cookie" and b"fractor_token=secret" in h[1]
               for h in sent[0]["headers"])
    sent = _asgi(gate, {**base, "headers": [(b"cookie", b"fractor_token=secret")]})
    assert sent[0]["status"] == 200


def test_token_gate_closes_an_unauthenticated_websocket():
    gate = auth.TokenGate(_ok_app, "secret")
    sent = _asgi(gate, {"type": "websocket", "headers": [], "query_string": b""})
    assert sent == [{"type": "websocket.close", "code": 1008}]


def test_loopback_detection():
    assert auth.is_loopback("127.0.0.1") and auth.is_loopback("localhost")
    assert not auth.is_loopback("0.0.0.0")
