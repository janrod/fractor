"""Frame v9 (nibbles 10/11): nothing parses the old wire (`prd_wire_v9_2026-11-26.md` §4 item 1; v9 step 1's F1,
`docs/bench_results/v9_step1_falsifiers_2026-11-26.md`).

The fixture is 720 frames frozen from v8's emitter before the change (`arq/tests/golden/frames_v8.json`; all 720 read
back as v8 Frames on main 396275c): every type, the prefix's extremes, both flag sets, every selectable ``k``, and 24
compact frames at four session ids.
"""

import json
from pathlib import Path

import numpy as np
import pytest

from arq.frame import COMPACT_VERSION, FRAME_VERSION, Frame, VersionMismatch

GOLDEN = Path(__file__).parent / "golden"
_FIX = json.loads((GOLDEN / "frames_v8.json").read_text())["frames"]
_BITS = np.load(GOLDEN / "frames_v8.npz")


def test_the_versions():
    assert (FRAME_VERSION, COMPACT_VERSION) == (10, 11)


def test_the_fixture_is_whole():
    assert len(_FIX) == 720 and sum(e["kind"] == "compact" for e in _FIX) == 24
    assert {e["type"] for e in _FIX} == {"CONNECT", "CONNECT_ACK", "DATA", "ACK", "NAK", "DISCONNECT", "KEEPALIVE",
                                          "BREAK"}


@pytest.mark.parametrize("e", _FIX, ids=lambda e: f"{e['kind']}-{e['type']}-k{e['k']}-{e['i']}")
def test_every_v8_frame_is_a_reported_mismatch(e):
    got = Frame.from_bits(_BITS[f"f{e['i']}"], session_id=e["session_id"])
    seen = 9 if e["kind"] == "compact" else 8
    assert got == VersionMismatch(seen=seen, ours=FRAME_VERSION, crc_ok=True)


def test_a_corrupted_v8_frame_is_noise_not_a_peer():
    e = next(x for x in _FIX if x["kind"] == "full" and x["type"] == "ACK")
    bits = np.array(_BITS[f"f{e['i']}"])
    bits[30] ^= 1
    assert Frame.from_bits(bits) is None


def test_a_v8_compact_frame_without_a_session_seed_is_the_noise_verdict():
    """Unseeded, its CRC cannot be checked: ``None``, as v8 gave its own, so the parser's false-report fraction on
    noise stays at nibble 6's one in 16."""
    e = next(x for x in _FIX if x["kind"] == "compact")
    assert Frame.from_bits(_BITS[f"f{e['i']}"]) is None


def test_the_station_logs_a_v8_peer_once():
    """Three v8 frames in one session: the link names the version, the station logs it once (W-v5 B3's
    `peer_version_mismatch`, `scripts/stations/station_v0_03.py`)."""
    from arq.link import AdaptiveLink
    from arq.phy import RungRx
    from scripts.stations.station_v0_03 import log_peer_version_once
    link = AdaptiveLink()
    full = [x for x in _FIX if x["kind"] == "full" and x["k"] == link.link(3).k][:3]
    assert len(full) == 3
    logged, holder = [], type("Holder", (), {})()
    for x in full:
        assert link._to_frame(RungRx(bits=np.array(_BITS[f"f{x['i']}"]), converged=True), 0, 3) is None
        log_peer_version_once(holder, link, lambda ev, **kw: logged.append((ev, kw)))
    assert link.peer_version_mismatch == 8
    assert logged == [("peer_version_mismatch", {"seen": 8, "ours": FRAME_VERSION})]
