"""The sounding harness identifies — and the data it keys is unchanged by it.

A8 ID half, owner gate 2026-09-24, option A (`docs/reference/prd_station_identification.md`):
a separate CW identifier keyed before and after every session, and at least every
`ID_INTERVAL_S` within one. The requirement that shaped the option is corpus comparability:
`frame_bits` is scored bit-for-bit at the receiver, so the data must be keyed exactly as it
was for the 63 sessions before this existed. These tests hold both halves:

* the ID goes through the data's own keying path and the band-plan interlock, on the dial
  the rig READS BACK, and nothing keys without a callsign;
* the data audio, and the payload bits under it, are bit-identical with the ID present.

Nothing touches a radio: the rig, the sound card, the receiver fan-out and the clock are
all fakes, and the clock is virtual, so a session with several interval IDs runs in seconds.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import scripts.run_active_sounding as ras  # noqa: E402
from scripts.active_sounding_plan import build_plan  # noqa: E402

LEGAL_HZ = 14_105_000
DRIVES = (1.0, 0.5, 0.25, 0.1)


@pytest.fixture
def no_callsign(monkeypatch):
    """No flag, no environment, no `.env` — the case a keyed run must refuse."""
    monkeypatch.delenv("FRACTOR_CALLSIGN", raising=False)
    monkeypatch.setattr(ras, "load_dotenv", lambda *a, **k: {})


def _must_not_open(*a, **k):
    raise AssertionError("a radio was opened")


# --- refusal without a callsign --------------------------------------------------------- #


@pytest.mark.parametrize("extra", [[], ["--preflight-only"], ["--antenna-check"]])
def test_nothing_keys_without_a_callsign(no_callsign, monkeypatch, extra):
    """Exit 9 before any radio is opened, on every path that can key — the session, the
    preflight tone and the antenna check alike."""
    monkeypatch.setattr(ras, "_open_radio", _must_not_open)
    monkeypatch.setattr(ras, "start_receivers", _must_not_open)
    rc = ras.main(["--rungs", "0", "--repeats", "1", "--freq-hz", str(LEGAL_HZ),
                   "--i-have-the-owner-gate", "--receivers", "tokyo", *extra])
    assert rc == 9


def test_the_placeholder_callsign_is_refused_too(no_callsign, monkeypatch):
    """`N0CALL` is what `.env.example` ships; it is not an identity."""
    monkeypatch.setattr(ras, "_open_radio", _must_not_open)
    monkeypatch.setattr(ras, "start_receivers", _must_not_open)
    assert ras.main(["--rungs", "0", "--repeats", "1", "--freq-hz", str(LEGAL_HZ),
                     "--i-have-the-owner-gate", "--callsign", "N0CALL"]) == 9


def test_a_block_longer_than_the_interval_is_refused(no_callsign, monkeypatch):
    monkeypatch.setattr(ras, "_open_radio", _must_not_open)
    monkeypatch.setattr(ras, "start_receivers", _must_not_open)
    monkeypatch.setattr(ras, "ID_INTERVAL_S", 0.2)
    assert ras.main(["--rungs", "0", "--repeats", "1", "--freq-hz", str(LEGAL_HZ),
                     "--i-have-the-owner-gate", "--callsign", "JA1CALL"]) == 9


# --- the ID's own keying path ----------------------------------------------------------- #


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += max(float(s), 0.0)


class _Rig:
    """Reports a dial, records PTT against the virtual clock, exposes no meters."""

    def __init__(self, clk, dial_hz):
        self.clk, self.dial = clk, dial_hz
        self.ptt_log: list[tuple[bool, float]] = []

    def get_frequency(self):
        return self.dial

    def ptt(self, on):
        self.ptt_log.append((bool(on), self.clk.t))

    def get_level(self, name):
        return None


class _Dev:
    def __init__(self, clk):
        self.clk = clk
        self.played: list[tuple[np.ndarray, float, float]] = []

    def play(self, audio, rate):
        self.played.append((np.array(audio, copy=True), float(rate), self.clk.t))
        self.clk.t += audio.size / float(rate)


def test_the_id_is_checked_on_the_READ_BACK_dial_and_refused_before_ptt(monkeypatch):
    """The standing rule: the band plan runs on the dial the rig reports at the moment of
    keying. A rig sitting on the FT8 watering hole must not carry the ID, and PTT must never
    assert."""
    clk = _Clock()
    sid = ras.render_station_id("JA1CALL", 0.45)
    rig, dev = _Rig(clk, 14_074_000), _Dev(clk)
    seen = []
    real = ras.check_transmit
    monkeypatch.setattr(ras, "check_transmit",
                        lambda *a, **k: seen.append(a[0]) or real(*a, **k))
    with pytest.raises(RuntimeError, match="FT8"):
        ras.key_station_id(rig, dev, sid)
    assert seen == [14_074_000.0]
    assert rig.ptt_log == [] and dev.played == []

    rig.dial = None
    with pytest.raises(RuntimeError, match="read back"):
        ras.key_station_id(rig, dev, sid)
    assert rig.ptt_log == []


def test_the_id_keys_through_the_data_keying_path(monkeypatch):
    """PTT on, the rendered ID played at the ladder's audio rate, PTT off — via
    `_key_and_play`, the same helper every data block goes through."""
    clk = _Clock()
    sid = ras.render_station_id("JA1CALL", 0.45)
    rig, dev = _Rig(clk, LEGAL_HZ), _Dev(clk)
    via = []
    real_kp = ras._key_and_play
    monkeypatch.setattr(ras, "_key_and_play",
                        lambda *a, **k: via.append(a[2]) or real_kp(*a, **k))
    rec = ras.key_station_id(rig, dev, sid)
    assert len(via) == 1 and via[0] is sid["audio"]
    assert [on for on, _ in rig.ptt_log] == [True, False]
    assert np.array_equal(dev.played[0][0], sid["audio"])
    assert dev.played[0][1] == ras.AUDIO_FS
    assert rec["dial_hz"] == LEGAL_HZ and rec["text"] == "DE JA1CALL"
    assert np.max(np.abs(sid["audio"])) == pytest.approx(0.45, rel=1e-3)


# --- a whole session under a virtual clock ---------------------------------------------- #


def _run_session(monkeypatch, tmp_path, callsign, interval_s, rig_dial=LEGAL_HZ + 1000):
    clk = _Clock()
    rig, dev = _Rig(clk, rig_dial), _Dev(clk)
    checks: list[tuple[float, float]] = []
    real = ras.check_transmit
    monkeypatch.setattr(ras, "check_transmit",
                        lambda *a, **k: checks.append((a[0], a[1])) or real(*a, **k))
    monkeypatch.setattr(ras, "time", SimpleNamespace(monotonic=clk, time=clk,
                                                     sleep=clk.sleep))
    monkeypatch.setattr(ras, "ID_INTERVAL_S", interval_s)
    # The meter-sampling branch of `_key_and_play` polls on a second thread, which under a
    # virtual clock makes key-down length depend on thread scheduling. Route every key
    # through its synchronous branch — same PTT, same play, same `_unkey` — so the schedule
    # is deterministic and the planned-vs-keyed comparison below is exact.
    real_kp = ras._key_and_play
    monkeypatch.setattr(ras, "_key_and_play",
                        lambda r, d, audio, fs=None, meters=None: real_kp(r, d, audio, fs))
    monkeypatch.setattr(ras, "_open_radio", lambda args, max_key_s: (rig, dev))
    monkeypatch.setattr(ras, "_release", lambda r: None)
    monkeypatch.setattr(ras, "start_receivers", lambda *a, **k: [
        {"label": "stub", "state": "ok", "proc": SimpleNamespace(wait=lambda timeout: 0)}])
    out = tmp_path / callsign
    rc = ras.main(["--rungs", "0", "--repeats", "1", "--freq-hz", str(LEGAL_HZ),
                   "--drive-steps", ",".join(str(d) for d in DRIVES),
                   "--i-have-the-owner-gate", "--no-preflight-tone",
                   "--callsign", callsign, "--receivers", "stub",
                   "--out-dir", str(out)])
    assert rc == 0
    manifest = json.loads((out / "manifest.json").read_text())
    return manifest, rig, dev, checks


def _expected_data_audio(tx_peak=0.45):
    """What the harness keyed for each block BEFORE the ID existed, computed independently:
    each block's own audio (`build_block_audio`: since T-pp, 2026-10-11, every block carries its
    own payloads), normalised to unit peak, times `--tx-peak x drive`."""
    plan = build_plan([0], repeats=1, drive_steps=DRIVES)
    by_block = ras.build_block_audio(plan)
    out = []
    for t, (a, _k, _fs) in zip(plan.transmissions, by_block):
        out.append((a / float(np.max(np.abs(a)))) * (tx_peak * t.drive))
    return out


def test_a_session_identifies_on_schedule_and_the_data_is_bit_identical(
        monkeypatch, tmp_path, no_callsign):
    """The corpus-comparability requirement, end to end.

    An interval short enough to force re-identification mid-session (the real one is
    600 s; this plan is ~22 s of blocks) must produce open / interval / close IDs exactly
    where :func:`planned_id_blocks` said it would — the schedule the receiver record span
    was sized from — while every data key-down is sample-for-sample what the harness keyed
    before the ID existed, whatever the callsign.
    """
    interval = 20.0
    m1, rig1, dev1, checks1 = _run_session(monkeypatch, tmp_path, "JA1CALL", interval)
    sid_meta = m1["station_id"]
    sid = ras.render_station_id("JA1CALL", 0.45)

    positions = [k["position"] for k in sid_meta["keyed"]]
    assert positions[0] == "open" and positions[-1] == "close"
    assert "interval" in positions, positions
    assert [k["before_block"] for k in sid_meta["keyed"][:-1]] == \
        sid_meta["planned_before_blocks"]

    ids = [p for p in dev1.played if np.array_equal(p[0], sid["audio"])]
    data = [p for p in dev1.played if not np.array_equal(p[0], sid["audio"])]
    assert len(ids) == len(positions)

    # Data: exactly the pre-ID stream, same count, same samples, same rate.
    expected = _expected_data_audio()
    assert len(data) == len(expected) == len(m1["blocks"])
    for (got, rate, _), want in zip(data, expected):
        assert rate == 48000.0
        assert np.array_equal(got, want)

    # Schedule: no data block ends more than the interval after the last ID started.
    id_starts = [t for _, _, t in ids]
    for audio, rate, start in data:
        last = max(s for s in id_starts if s <= start)
        assert start + audio.size / rate - last <= interval + 1e-9
    # Not asserted: ID starts within the interval of each other. The rule (`ID_INTERVAL_S`) bounds an emission's end
    # from the ID covering it; the next ID is decided before the next block, after any silence, so two IDs sit up to that
    # silence further apart (20.011 s here with a 7-character call; within 20 s with a 6-character one, by luck).

    # Interlock: each ID was checked against the dial the RIG reported (1 kHz off the
    # requested one here), with the ID's own ~100 Hz width, not the data's.
    id_checks = [c for c in checks1 if c[1] < 500.0]
    assert [d for d, _ in id_checks].count(float(rig1.dial)) == len(ids)
    assert all(k["dial_hz"] == rig1.dial for k in sid_meta["keyed"])

    # A different callsign changes the IDs and nothing else.
    m2, _, dev2, _ = _run_session(monkeypatch, tmp_path, "W1AW", interval)
    sid2 = ras.render_station_id("W1AW", 0.45)
    data2 = [p for p in dev2.played if not np.array_equal(p[0], sid2["audio"])]
    assert len(data2) == len(data)
    for (a, _, _), (b, _, _) in zip(data, data2):
        assert np.array_equal(a, b)
    # and the manifest's block records — what every decode script indexes — agree.
    strip = ("utc_key_on", "utc_key_off", "keyed_s_measured", "meter_samples")
    assert [{k: v for k, v in b.items() if k not in strip} for b in m1["blocks"]] == \
           [{k: v for k, v in b.items() if k not in strip} for b in m2["blocks"]]


def test_an_aborted_session_does_not_key_a_closing_id(monkeypatch, tmp_path, no_callsign):
    """Ctrl-C means stop transmitting; keying again after it is the worse failure."""
    clk = _Clock()
    rig, dev = _Rig(clk, LEGAL_HZ), _Dev(clk)
    calls = {"n": 0}
    real_kp = ras._key_and_play

    def kp(*a, **k):
        calls["n"] += 1
        if calls["n"] == 3:                  # open ID, block 0, then abort in block 1
            raise KeyboardInterrupt
        return real_kp(*a, **k)

    monkeypatch.setattr(ras, "_key_and_play", kp)
    monkeypatch.setattr(ras, "time", SimpleNamespace(monotonic=clk, time=clk,
                                                     sleep=clk.sleep))
    monkeypatch.setattr(ras, "_open_radio", lambda args, max_key_s: (rig, dev))
    monkeypatch.setattr(ras, "_release", lambda r: None)
    monkeypatch.setattr(ras, "start_receivers", lambda *a, **k: [
        {"label": "stub", "state": "ok", "proc": SimpleNamespace(wait=lambda timeout: 0)}])
    out = tmp_path / "abort"
    ras.main(["--rungs", "0", "--repeats", "1", "--freq-hz", str(LEGAL_HZ),
              "--i-have-the-owner-gate", "--no-preflight-tone", "--callsign", "JA1CALL",
              "--receivers", "stub", "--out-dir", str(out)])
    m = json.loads((out / "manifest.json").read_text())
    assert m.get("aborted") is True
    assert [k["position"] for k in m["station_id"]["keyed"]] == ["open"]


def test_the_watchdog_bound_covers_the_id(capsys, no_callsign):
    """The ID is a key-down of its own; a callsign long enough to outlast the plan's
    longest frame must raise the bound, or the watchdog un-keys it mid-callsign."""
    ras.main(["--dry-run", "--rungs", "0", "--repeats", "1", "--callsign", "JA1CALL/100"])
    line = [l for l in capsys.readouterr().out.splitlines() if "watchdog" in l][0]
    bound = float(line.split("watchdog un-keys at")[1].split("s")[0])
    id_s = ras.cw_duration_s(ras.id_text("JA1CALL/100"))
    assert bound >= 1.5 * id_s + 5.0 - 0.05            # the bound is printed to 0.1 s


# --- the payload itself ----------------------------------------------------------------- #

#: SHA-256 over `frame_bits` for a spread of rungs and indices, computed on the tree BEFORE
#: the station ID was added (`18d2e88`). If this moves, every capture in the corpus stops
#: being scoreable against a new session — which is exactly what option B would have done
#: and why the owner refused it.
_FRAME_BITS_SHA256 = "809ef4b5d1680eaaedc9de406890fcb88da15217ed58f70a95f437fb92a5eaec"


def test_the_payload_bits_are_the_corpus_bits():
    """The corpus's payloads, pinned when these were v4 rungs 0, 8, 16 and 19: in v5 numbering they are 0, 3, 4
    and 7, and a v5 rung seeds with its v4 index, so the same bits come back (2026-11-06: seeding with the v5
    number had made every pre-v5 frame unscoreable)."""
    h = hashlib.sha256()
    for rung, k in ((0, 1000), (3, 972), (4, 96), (7, 972), ("mid-200-m8", 972)):
        for i in range(3):
            h.update(np.asarray(ras.frame_bits(rung, k, i), dtype=np.uint8).tobytes())
    assert h.hexdigest() == _FRAME_BITS_SHA256


@pytest.mark.parametrize("extra", [["--antenna-check"], ["--preflight-only"]])
def test_a_tone_path_needs_the_owner_gate_even_under_no_tx(monkeypatch, extra):
    """`--no-tx` stops the DATA, not the tone paths: `--antenna-check` and `--preflight-only`
    key the radio regardless. The owner-gate check read `--no-tx` alone until 2026-09-27, so
    `--no-tx --antenna-check` keyed without the owner's go. Exit 3, no radio opened."""
    monkeypatch.setenv("FRACTOR_CALLSIGN", "JA1CALL")
    monkeypatch.setattr(ras, "_open_radio", _must_not_open)
    monkeypatch.setattr(ras, "start_receivers", _must_not_open)
    rc = ras.main(["--rungs", "0", "--repeats", "1", "--freq-hz", str(LEGAL_HZ),
                   "--receivers", "tokyo", "--no-tx", *extra])
    assert rc == 3
