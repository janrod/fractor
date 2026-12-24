"""The v0.03 architecture doc, asserted against the code it describes.

``docs/reference/station_v0_03.md`` carries a fenced ``pinned`` block of structural facts —
the station version, the ladder shape, the protocol constants, the switch defaults. This test
parses that block and checks every line against the live modules, so the doc and the code
cannot drift apart silently.

Why this exists as a *test* rather than a review habit: this project has been burned twice by
descriptions that coexisted with implementations and nothing between them. The cost model
charged one preamble per burst while the station transmitted one per frame, and every
published goodput figure read optimistic (`CLAUDE.md`, measurement discipline — the fix was
``test_cost_model_burst_structure_matches_what_the_phy_transmits``). Compression was lost for
a whole station generation and no test noticed. A doc that claims to describe the deployable
gets the same treatment: change a pinned constant and this fails until the doc is updated —
which is the point.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from arq.link import AdaptiveLink
from arq.phy import MAX_FRAME_AIRTIME_S, RungLink, session_rungs
from arq.turn import TurnConfig, TurnRole, TurnSession

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs" / "reference" / "station_v0_03.md"
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"


@pytest.fixture(scope="module")
def pinned() -> dict[str, str]:
    text = DOC.read_text(encoding="utf-8")
    m = re.search(r"```pinned\n(.*?)```", text, re.S)
    assert m, "the doc must carry a ```pinned fenced block"
    facts = {}
    for line in m.group(1).strip().splitlines():
        key, _, val = line.partition(":")
        assert _, f"malformed pinned line: {line!r}"
        facts[key.strip()] = val.strip()
    return facts


def test_station_version_matches(pinned):
    src = STATION.read_text(encoding="utf-8")
    m = re.search(r'STATION_VERSION = "([^"]+)"', src)
    assert m and m.group(1) == pinned["station_version"]


def test_frame_format_version_matches(pinned):
    from arq.frame import _VERSION
    assert str(_VERSION) == pinned["frame_format_version"]


def test_ladder_shape_matches(pinned):
    assert session_rungs() == [int(x) for x in pinned["session_rungs"].split(",")]
    assert session_rungs()[0] == int(pinned["anchor_rung"])
    assert float(pinned["max_frame_airtime_s"]) == MAX_FRAME_AIRTIME_S


def test_block_sizes_match(pinned):
    # Builds real links (LDPC construction included) — the doc's k values must be the
    # PHY's, not a transcription.
    assert RungLink(int(pinned["anchor_rung"])).k == int(pinned["anchor_k_bits"])
    assert RungLink(0).k == int(pinned["rung0_k_bits"])


def test_protocol_constants_match(pinned):
    cfg = TurnConfig()
    assert cfg.max_burst_frames == int(pinned["max_burst_frames"])
    assert cfg.turnaround_s == float(pinned["turnaround_seed_s"])
    assert cfg.listen_guard_s == float(pinned["listen_guard_s"])
    assert cfg.max_burst_retries == int(pinned["max_burst_retries"])
    assert TurnSession.SACK_WIDTH == int(pinned["sack_width"])


def test_keying_silence_matches(pinned):
    assert RungLink.LEAD_SILENCE_S == float(pinned["lead_silence_s"])
    assert RungLink.TAIL_SILENCE_S == float(pinned["tail_silence_s"])


def test_switch_defaults_match(pinned):
    def as_bool(v: str) -> bool:
        return {"on": True, "off": False}[v]

    link = AdaptiveLink()
    assert link.adaptive is as_bool(pinned["default_adaptive"])
    assert link.chase_enabled is as_bool(pinned["default_chase"])
    assert link.frac_spaced is as_bool(pinned["default_t2"])
    # Compression: a compressible payload must actually engage it by default.
    sess = TurnSession(TurnRole.INITIATOR, data=b"the quick brown fox " * 40, session_id=1)
    assert sess._compressed is as_bool(pinned["default_compression"])


def _logged_events() -> set[str]:
    """Every event name the station passes to its session log, read from its source: ``log(...)``, and ``blog(...)``,
    the bring-up's forwarder to the session running now (2026-11-25)."""
    import re
    src = (Path(__file__).resolve().parents[2] / "scripts" / "stations" / "station_v0_03.py").read_text()
    return set(re.findall(r"\bb?log\(\s*\"([a-z_]+)\"", src))


def _documented_events() -> set[str]:
    """The event names in the session-log table of `docs/reference/station_v0_03.md`."""
    import re
    doc = (Path(__file__).resolve().parents[2] / "docs" / "reference" / "station_v0_03.md").read_text()
    section = doc.split("## The session log", 1)[1].split("\n## ", 1)[0]
    return set(re.findall(r"^\| `([a-z_]+)`", section, flags=re.M))


def test_every_logged_event_is_documented():
    """BACKLOG O6: a host, a UI or a bug report reads these records, so an event the station logs
    and the doc does not name is a schema change nobody can see."""
    logged, documented = _logged_events(), _documented_events()
    assert len(logged) >= 15, logged                       # the regex still finds the call sites
    assert logged <= documented, f"logged but undocumented: {sorted(logged - documented)}"
    assert documented <= logged, f"documented but never logged: {sorted(documented - logged)}"


def test_every_record_carries_the_schema_version(tmp_path):
    """Each JSONL record names the schema it was written under, so a reader can refuse a version it
    does not know instead of misreading a field."""
    import json

    from scripts.stations.station_v0_03 import LOG_SCHEMA_VERSION, SessionLog
    path = tmp_path / "s.jsonl"
    log = SessionLog(str(path), {"callsign": "N0TEST"})
    log("start", ladder="x")
    log("session", done=True)
    recs = [json.loads(x) for x in path.read_text().splitlines()]
    assert [r["event"] for r in recs] == ["start", "session"]
    assert all(r["schema"] == LOG_SCHEMA_VERSION == 1 for r in recs)
