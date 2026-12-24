"""A8's ID half in the DEPLOYABLE: the station keys a CW ID and cannot be talked out of it.

Owner gate 2026-09-27 (`docs/reference/prd_station_identification.md`, "Implementation status";
`docs/devlog.md` "Owner gates taken 2026-09-27" item 4): a CW identifier, no wire change, every
600 s and at session end, keyed only while the station holds the turn; the station refuses to
key without a real callsign; no flag drops the ID.

What is pinned here, each against the station's own code rather than a restatement:

* the cadence -- the first key-down anchors the interval (its CONNECT/CONNECT_ACK carries the
  callsign on the wire), a key-down that would end past the interval carries the ID in front,
  the ID is at the burst's own peak, and a session that keyed ends with a closing ID;
* the refusal -- no callsign or a placeholder stops ``main`` and ``live`` before anything is
  built, opened or keyed;
* no flag -- the parser has no option that names the ID, and ``live`` ignores any attribute a
  caller invents to turn it off;
* the peer still decodes -- a rung-3 burst behind the ID decodes through the station's own
  receive (the CW-tone excision ``build`` installs), and FAILS without it, which is why the
  excision exists; the excision is the identity on a window with no ID in it.

The paired channel sweep behind the last point is ``scripts/run_station_id_tolerance.py``.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

import radio.hardware as hw  # noqa: E402
from radio.hardware import MockRig  # noqa: E402
from radio.station_id import excise_cw_tone  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
STATION = REPO / "scripts" / "stations" / "station_v0_03.py"
CALL = "JA1CALL"
ID = f"DE {CALL}"


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("station_v0_03_cw_id", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


# ---- the timer -------------------------------------------------------------------------- #

def test_first_keydown_anchors_and_the_id_falls_due_one_interval_later(st):
    clk = _Clock()
    sid = st.StationId(CALL, clock=clk)
    assert sid.text == f"DE {CALL}"
    assert not sid.due_before(2.0), "the opening key-down is identified by its CONNECT payload"
    assert sid.timer.count == 0 and sid.timer.last == 1000.0
    per = sid.duration_s + sid.gap_s
    clk.t += 600.0 - per - 2.0 - 0.5          # this key-down would end 0.5 s inside the interval
    assert not sid.due_before(2.0)
    clk.t += 1.0                              # ... and now 0.5 s past it: identify FIRST
    assert sid.due_before(2.0)
    burst = 0.3 * np.sin(np.arange(4800) * 0.7)
    keyed = sid.prepend(burst, 48000.0)
    assert sid.timer.count == 1 and sid.timer.last == clk.t
    assert not sid.due_before(2.0), "an ID just keyed resets the interval"
    # [ID][gap][burst], the burst untouched and last, the ID at the burst's own peak.
    n_id = sid.render(48000.0, 1.0).size
    assert keyed.size == burst.size + n_id + int(round(sid.gap_s * 48000.0))
    np.testing.assert_array_equal(keyed[-burst.size:], burst)
    assert np.max(np.abs(keyed[:n_id])) == pytest.approx(np.max(np.abs(burst)), rel=1e-3)


def _paris_units(text: str) -> int:
    """Morse units of ``text`` counted by hand from the table: dit 1, dah 3, 1 between elements, 3 between
    characters, 7 between words (the PARIS standard), independent of the station's own counter."""
    from radio.station_id import MORSE
    words = text.split(" ")
    return 7 * (len(words) - 1) + sum(
        3 * (len(w) - 1) + sum(sum(1 if e == "." else 3 for e in MORSE[c]) + len(MORSE[c]) - 1 for c in w)
        for w in words)


def test_id_airtime_is_what_the_owner_gate_priced(st):
    """The ID keys PARIS timing at 20 WPM (a unit 1.2 / 20 s) plus one edge, for any call. The owner gate priced the
    owner's ID, 93 units ("DE" and a six-character call): 5.585 s, 0.93 % of a continuously keyed hour at one ID per
    600 s. Stated as units, not as the call, so the public snapshot's placeholder call tests the same arithmetic."""
    sid = st.StationId(CALL)
    assert sid.duration_s == pytest.approx(_paris_units(sid.text) * 1.2 / 20.0 + 0.005, abs=1e-9)
    priced = 93 * 1.2 / 20.0 + 0.005
    assert priced == pytest.approx(5.585, abs=1e-9)
    assert (priced + sid.gap_s) / 600.0 < 0.01


def test_the_id_tone_is_the_data_carrier_and_passes_the_band_plan_where_data_does(st):
    sid = st.StationId(CALL)
    assert sid.tone_hz == 1500.0
    assert sid.emission_problems(14_118_000.0) == []
    assert sid.emission_problems(14_050_000.0), "CW-exclusive: no data station keys there"


def test_a_burst_longer_than_the_interval_still_gets_an_id_rather_than_a_crash(st):
    clk = _Clock()
    sid = st.StationId(CALL, clock=clk, interval_s=10.0)
    sid.due_before(1.0)
    assert sid.due_before(60.0)


# ---- the refusal ------------------------------------------------------------------------ #

@pytest.mark.parametrize("call", [None, "", "  ", "N0CALL", "n0call", "NOCALL", "MYCALL", "ABC",
                                  "123", "JA1 CALL"])
def test_no_callsign_or_a_placeholder_is_refused(st, call):
    with pytest.raises(st.NoCallsignError):
        st.StationId(call)


@pytest.mark.parametrize("call", ["N0CALL", ""])
def test_main_refuses_before_opening_anything(st, monkeypatch, call, capsys):
    monkeypatch.delenv("FRACTOR_CALLSIGN", raising=False)
    monkeypatch.setattr(st, "load_dotenv", lambda *a, **k: None)
    touched = []
    monkeypatch.setattr(st, "live", lambda *a, **k: touched.append("live"))
    monkeypatch.setattr(st, "serve", lambda *a, **k: touched.append("serve"))
    rc = st.main(["--callsign", call, "--session-id", "7", "--message", "hi"])
    assert rc == st.EXIT_PREFLIGHT and touched == []
    assert "REFUSED" in capsys.readouterr().err


def test_live_refuses_before_building_or_opening(st, monkeypatch):
    monkeypatch.setattr(st, "build", lambda *a, **k: pytest.fail("built a link as N0CALL"))
    monkeypatch.setattr(hw, "SoundDeviceAudio",
                        lambda *a, **k: pytest.fail("opened audio as N0CALL"))
    with pytest.raises(SystemExit) as e:
        st.live(argparse.Namespace(callsign="N0CALL"))
    assert e.value.code == st.EXIT_PREFLIGHT


def test_a_dry_run_as_n0call_still_runs_it_keys_only_a_mock(st, monkeypatch):
    monkeypatch.setattr(st, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("FRACTOR_CALLSIGN", raising=False)
    monkeypatch.setattr(st, "dry_run", lambda args: 0)
    assert st.main(["--dry-run", "--callsign", "N0CALL"]) == 0


# ---- no flag ----------------------------------------------------------------------------- #

def _parser(st, monkeypatch):
    seen = {}

    def capture(self, argv=None, namespace=None):
        seen["ap"] = self
        raise SystemExit(0)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", capture)
    with pytest.raises(SystemExit):
        st.main([])
    monkeypatch.undo()
    return seen["ap"]


def test_no_cli_flag_names_the_identifier(st, monkeypatch):
    """No `--no-id`, `--id-interval`, `--cw-id`... : nothing an operator can pass reaches it."""
    ap = _parser(st, monkeypatch)
    opts = [o for a in ap._actions for o in a.option_strings]
    assert "--callsign" in opts
    def names_it(words: list[str]) -> bool:
        return any(w in ("id", "cw", "morse", "interval") or w.startswith("ident")
                   or w in ("stationid", "sid") for w in words)

    # The one legitimate "id": the turn protocol's session identity, unrelated to the callsign.
    bad = [o for o in opts if o != "--session-id" and names_it(o.lstrip("-").lower().split("-"))]
    assert bad == [], f"a flag names the station ID: {bad}"
    bad = [a.dest for a in ap._actions
           if a.dest != "session_id" and names_it(a.dest.lower().split("_"))]
    assert bad == [], f"a parser destination names the station ID: {bad}"


# ---- live(): the ID actually keys ------------------------------------------------------- #

class _Card:
    """A sound card that plays into a list and hears silence (see test_preflight_gate)."""

    def __init__(self) -> None:
        self.played: list[tuple[np.ndarray, float]] = []
        self.xruns = 0

    def play(self, audio, fs) -> None:
        self.played.append((np.asarray(audio).copy(), float(fs)))

    def record(self, seconds, fs) -> np.ndarray:
        return np.zeros(int(round(max(seconds, 0.0) * fs)))

    def status_dict(self) -> dict:
        return {}


def _live_args(**over) -> argparse.Namespace:
    base = dict(
        role="initiator", message="CQ", callsign=CALL, session_id=42,
        audio_device=0, auto_audio=False,
        rig_model="3073", rig_port="/dev/cu.mock", rig_baud=None,
        vox=True, ptt_type="rig", ptt_port=None, civaddr=None, set_mode=None,
        legacy_cat=False, ptt_rts=None, ptt_dtr=None,
        pinned=True, no_chase=True, acq_gate=None, acq_gate_audit=0,
        serve=False, t2=False, robust_establish=False, allow_cross_fs=False,
        doppler=0.1, max_burst=1, max_keydowns=3,
        log=None, no_log=True, tag="", watts=None, distance_m=None,
        dry_run=False, dry_run_snr=8.0, allow_voice_mode=False,
        legacy_rx=True,
        # Attributes a caller might INVENT to switch the ID off. live() must not read them.
        no_station_id=True, station_id=False, id_interval=1e9,
    )
    base.update(over)
    return argparse.Namespace(**base)


def _tone_fraction(x: np.ndarray, fs: float, f: float = 1500.0) -> float:
    spec = np.abs(np.fft.rfft(x)) ** 2
    freqs = np.fft.rfftfreq(x.size, 1.0 / fs)
    near = np.abs(freqs - f) <= 30.0
    band = (freqs >= 200.0) & (freqs <= 2800.0)
    return float(spec[near].sum() / spec[band].sum())


def _run_live(st, monkeypatch, tmp_path, rig, interval_s, **over):
    card = _Card()
    monkeypatch.setattr(hw, "SoundDeviceAudio", lambda *a, **k: card)
    monkeypatch.setattr(st, "pick_audio", lambda auto, dev: 0)
    monkeypatch.setattr(st, "VoxRig", lambda: rig)
    monkeypatch.setattr(st, "STATION_ID_INTERVAL_S", interval_s)
    log = tmp_path / "s.jsonl"
    try:
        out = st.live(_live_args(log=str(log), no_log=False, **over))
    except SystemExit as e:
        out = e
    recs = [json.loads(x) for x in log.read_text().splitlines() if x] if log.exists() else []
    return out, card, recs


def test_live_keys_the_periodic_id_in_front_of_the_burst_and_a_closing_id(st, monkeypatch,
                                                                         tmp_path):
    """Interval shrunk to ~0 (a module constant, not a flag) so the schedule runs in 3 turns:
    CONNECT anchors, both retries carry the ID in front, and the session ends with one more."""
    rig = MockRig()
    out, card, recs = _run_live(st, monkeypatch, tmp_path, rig, 1e-3)
    assert len(card.played) == 4, "3 CONNECT key-downs + the closing ID"
    ptt = [e for e in rig.events if e[0] == "ptt"]
    assert ptt[:8] == [("ptt", True), ("ptt", False)] * 4 and ("ptt", True) not in ptt[8:]
    sid = st.StationId(CALL)
    first, fs = card.played[0]
    assert _tone_fraction(first[:int(fs * 1.0)], fs) < 0.2, "the first key-down carries no ID"
    for audio, fs in card.played[1:3]:
        n_id = sid.render(fs, 1.0).size
        assert _tone_fraction(audio[:n_id], fs) > 0.9, "the ID leads the burst"
        assert audio.size > n_id + int(fs * 0.5), "... and the burst follows it"
    closing, fs = card.played[3]
    assert closing.size == sid.render(fs, 1.0).size
    assert _tone_fraction(closing, fs) > 0.9
    ids = [r for r in recs if r["event"] == "station_id"]
    assert [r["position"] for r in ids] == ["periodic", "periodic", "closing"]
    assert all(r["text"] == f"DE {CALL}" for r in ids)
    tx = [r for r in recs if r["event"] == "tx"]
    assert [r["station_id_s"] > 0 for r in tx] == [False, True, True]
    sess = [r for r in recs if r["event"] == "session"][0]
    assert sess["station_ids"] == 3 and sess["closing_id_s"] == pytest.approx(sid.duration_s,
                                                                                abs=0.01)


def test_at_the_real_interval_a_short_session_carries_only_the_closing_id(st, monkeypatch,
                                                                          tmp_path):
    out, card, recs = _run_live(st, monkeypatch, tmp_path, MockRig(), 600.0)
    assert len(card.played) == 4
    assert [r["position"] for r in recs if r["event"] == "station_id"] == ["closing"]


def test_a_station_that_never_keyed_does_not_key_a_closing_id(st, monkeypatch, tmp_path):
    out, card, recs = _run_live(st, monkeypatch, tmp_path, MockRig(), 600.0, max_keydowns=0)
    assert card.played == []
    assert not [r for r in recs if r["event"] == "station_id"]


class _DialRig(MockRig):
    """A rig whose dial reads back; with ``moved_to`` the dial moves once ``after_keys`` key-downs have keyed."""

    def __init__(self, dial, moved_to=None, after_keys=0):
        super().__init__()
        self.dial, self.moved_to, self.after_keys = dial, moved_to, after_keys

    def get_frequency(self):
        keyed = sum(1 for e in self.events if e == ("ptt", True))
        return self.moved_to if self.moved_to is not None and keyed >= self.after_keys else self.dial


def test_the_closing_id_reads_the_dial_back_and_refuses_a_forbidden_one(st, monkeypatch,
                                                                       tmp_path):
    # Legal at the bring-up's gates, moved to 14.050 MHz (CW-exclusive) after the three data key-downs. Until
    # 2026-11-26 this rig sat on 14.050 from the start and keyed its data there: a rig that reads its dial back but
    # gives no preflight report skipped the band plan at bring-up (fixed: the plan runs on every read-back dial).
    rig = _DialRig(14_118_000, moved_to=14_050_000, after_keys=3)
    out, card, recs = _run_live(st, monkeypatch, tmp_path, rig, 600.0)
    assert len(card.played) == 3, "the three data key-downs, and NO closing ID"
    closing = [r for r in recs if r["event"] == "station_id"]
    assert closing and closing[0]["keyed"] is False and "CW-exclusive" in closing[0]["reason"]


def test_a_rig_whose_dial_reads_back_forbidden_keys_nothing_at_all(st, monkeypatch, tmp_path):
    """The band plan runs on the dial a rig reads back even when it gives no preflight report (2026-11-26)."""
    rig = _DialRig(14_050_000)
    out, card, recs = _run_live(st, monkeypatch, tmp_path, rig, 600.0)
    assert card.played == [] and ("ptt", True) not in rig.events
    assert isinstance(out, SystemExit) and out.code == st.EXIT_PREFLIGHT


def test_the_closing_id_refuses_a_rig_that_cannot_report_its_dial(st, monkeypatch, tmp_path):
    out, card, recs = _run_live(st, monkeypatch, tmp_path, _DialRig(None), 600.0)
    assert len(card.played) == 3
    assert [r["keyed"] for r in recs if r["event"] == "station_id"] == [False]


def test_the_closing_id_keys_on_a_legal_read_back_dial(st, monkeypatch, tmp_path):
    out, card, recs = _run_live(st, monkeypatch, tmp_path, _DialRig(14_118_000), 600.0)
    assert len(card.played) == 4
    rec = [r for r in recs if r["event"] == "station_id"][0]
    assert rec["keyed"] is True and rec["dial_hz"] == 14_118_000


def test_the_watchdog_bound_covers_a_keydown_carrying_the_id(st, monkeypatch, tmp_path):
    out, card, recs = _run_live(st, monkeypatch, tmp_path, MockRig(), 600.0)
    start = [r for r in recs if r["event"] == "start"][0]
    sid = st.StationId(CALL)
    assert start["ptt_max_key_s"] >= 1.5 * (15.0 + sid.duration_s + sid.gap_s) + 5.0 - 0.1


# ---- the peer's receiver ---------------------------------------------------------------- #

def _pair(st):
    args = argparse.Namespace(role="initiator", message="X" * 40, pinned=True, no_chase=False,
                              t2=False, acq_gate=None, acq_gate_audit=0,
                              robust_establish=False, allow_cross_fs=False, session_id=42,
                              callsign=CALL, max_burst=1, doppler=0.1)
    link, sess = st.build(args)
    return link, sess


def _connect_window(st, link, sess, *, with_id: bool, snr_noise: float = 0.01, seed: int = 3):
    burst, rung = link.transmit(sess.start().frames)
    fs = link.link(rung).fs
    body = burst
    if with_id:
        sid = st.StationId(CALL)
        sid.timer.anchor()
        body = sid.prepend(burst, fs)
    rng = np.random.default_rng(seed)
    x = np.concatenate([np.zeros(int(0.5 * fs)), body, np.zeros(int(1.0 * fs))])
    return x + snr_noise * rng.standard_normal(x.size), fs


def test_the_peer_decodes_a_burst_behind_the_id_and_only_because_of_the_excision(st):
    """The measured failure the excision exists for, and the fix, on the station's own link.

    A keyed tone is a constant envelope, a perfect Schmidl-Cox plateau: with the ID in the
    decode span the coherent acquisition locks onto the tone and the burst is lost."""
    tx_link, tx_sess = _pair(st)
    x, fs = _connect_window(st, tx_link, tx_sess, with_id=True)
    rx_link, rx_sess = _pair(st)
    assert rx_link.pre_receive is not None, "build() must install the excision"
    # Before the peer's callsign is known nothing is excised (the ID is matched on its own
    # keying pattern); frame v4 delivers it with the CONNECT/CONNECT_ACK.
    heard, _snr, _used = rx_link.receive(x, 8, idle=True, fs=fs)
    assert not any(h is not None for h in heard)
    rx_link, rx_sess = _pair(st)
    rx_sess._peer_callsign = CALL
    heard, _snr, _used = rx_link.receive(x, 8, idle=True, fs=fs)
    assert [h.type.name for h in heard if h is not None] == ["CONNECT"]
    bare, _ = _pair(st)
    bare.pre_receive = None
    heard, _snr, _used = bare.receive(x, 8, idle=True, fs=fs)
    assert not any(h is not None for h in heard), (
        "the pre-A8 receiver now decodes through a CW ID -- the excision may be unnecessary; "
        "re-measure before removing it")


def test_the_excision_is_the_identity_on_a_window_with_no_id(st):
    """Same OBJECT back, so every existing decode is byte-identical."""
    link, sess = _pair(st)
    x, fs = _connect_window(st, link, sess, with_id=False)
    assert excise_cw_tone(x, fs, ID) is x
    rng = np.random.default_rng(0)
    for f_lo, f_hi in ((300.0, 420.0), (400.0, 1800.0)):     # crawl-family tone spans
        t = np.arange(int(4 * 48000)) / 48000.0
        fsk = np.sin(2 * np.pi * np.where((t * 57.0).astype(int) % 2, f_lo, f_hi) * t)
        y = fsk + 0.05 * rng.standard_normal(t.size)
        assert excise_cw_tone(y, 48000.0, ID) is y
    noise = rng.standard_normal(48000 * 3)
    assert excise_cw_tone(noise, 48000.0, ID) is noise
    assert excise_cw_tone(noise, 48000.0, None) is noise


def test_the_excision_removes_the_id(st):
    sid = st.StationId(CALL)
    fs = 48000.0
    cw = sid.render(fs, 1.0)
    rng = np.random.default_rng(1)
    x = np.concatenate([cw, np.zeros(int(fs))]) + 0.01 * rng.standard_normal(cw.size + int(fs))
    y = excise_cw_tone(x, fs, ID)
    assert y is not x
    assert np.sum(y[:cw.size] ** 2) < 1e-3 * np.sum(x[:cw.size] ** 2)


def test_the_listen_ceiling_widens_by_the_peers_id_in_session_only(st):
    link, sess = _pair(st)
    sid = st.StationId(CALL)
    act = sess.start()
    idle = st.dataclasses.replace(act, listen_s=5.0)
    # IDLE: a peer never identifies before its first key-down, and an idle window has no
    # ceiling worth protecting -- unchanged.
    responder_link, responder = st.build(argparse.Namespace(
        role="responder", message="", pinned=True, no_chase=False, t2=False, acq_gate=None,
        acq_gate_audit=0, robust_establish=False, allow_cross_fs=False, session_id=42,
        callsign=CALL, max_burst=1, doppler=0.1))
    assert responder.is_idle
    assert st.rx_action_for_peer_id(idle, responder, sid).listen_s == 5.0
    # In session (the initiator is CONNECTING, not idle): widened by the ID + gap + slack.
    assert not sess.is_idle
    got = st.rx_action_for_peer_id(idle, sess, sid).listen_s
    assert got == pytest.approx(5.0 + max(sid.duration_s, 8.0) + sid.gap_s
                                + st.STATION_ID_RX_SLACK_S)


def test_a_window_that_opens_on_the_id_is_trimmed_to_the_burst_and_nothing_else_is(st):
    """The trim is what recovers a burst behind the ID; it must never cut what precedes a tone."""
    fs = 48000.0
    sid = st.StationId(CALL)
    cw = sid.render(fs, 1.0)
    rng = np.random.default_rng(2)
    lead, gap, burst = int(0.5 * fs), int(sid.gap_s * fs), 0.3 * rng.standard_normal(int(fs))

    def noisy(*parts):
        x = np.concatenate(parts)
        return x + 0.01 * rng.standard_normal(x.size)

    # [noise][ID][gap][burst]: the output starts within one block of the ID's end.
    x = noisy(np.zeros(lead), cw, np.zeros(gap), burst)
    y = excise_cw_tone(x, fs, ID, trim_leading_id=True)
    assert abs((x.size - y.size) - (lead + cw.size)) <= int(0.05 * fs)
    # ... and not for somebody ELSE's ID: only the peer's own keying pattern is removed.
    assert excise_cw_tone(x, fs, "DE JA1XYZ", trim_leading_id=True) is x
    # [burst][ID]: another station's CW AFTER a burst is zeroed, never trimmed.
    x = noisy(burst, burst, burst, burst, np.zeros(gap), cw)
    y = excise_cw_tone(x, fs, ID, trim_leading_id=True)
    assert y.size == x.size and y is not x
    # A steady carrier the window opens on is not the ID: untouched.
    t = np.arange(int(3 * fs)) / fs
    x = noisy(np.sin(2 * np.pi * 1500.0 * t), np.zeros(gap), burst)
    assert excise_cw_tone(x, fs, ID, trim_leading_id=True) is x


def test_the_streaming_ceiling_waits_out_an_id_only_when_the_window_opened_on_one(st):
    """Conditional, because an unconditional widening delayed every ceiling-resolved reply."""
    link, sess = _pair(st)
    connect = sess.start().frames     # initiator, CONNECTING: no longer idle
    assert st.peer_id_ceiling_extension(sess, st.StationId(CALL))(
        np.zeros(48000 * 8), 48000.0) == 0.0
    sess._peer_callsign = CALL        # as frame v4 delivers it
    sid = st.StationId(CALL)
    ext = st.peer_id_ceiling_extension(sess, sid)
    fs = 48000.0
    rng = np.random.default_rng(4)
    head = np.concatenate([np.zeros(int(0.6 * fs)), 0.2 * sid.render(fs, 1.0)])
    for snr_noise in (0.01, 0.1):     # the ID well above, and near, the in-band noise
        x = head + snr_noise * rng.standard_normal(head.size)
        assert ext(x, fs) == pytest.approx(st.peer_id_allowance_s(sess, sid))
    assert ext(0.1 * rng.standard_normal(int(6 * fs)), fs) == 0.0
    burst, rung = link.transmit(connect)
    assert ext(np.concatenate([np.zeros(int(0.5 * fs)), burst]), fs) == 0.0


# ---- regression 2026-09-28: the excision must never touch a data burst ----------------- #

@pytest.mark.parametrize("rung", [r for r in range(0, 9) if r != 1])   # rung 1 deleted 2026-12-10
def test_an_unscrambled_padded_burst_is_not_mistaken_for_the_id(rung):
    """Frames are not scrambled, so a padded block codes to runs of one BPSK symbol: a carrier
    at exactly 1500 Hz. Tone-only excision zeroed ~40 ms of a rung-0 DATA frame at +25 dB and
    the station dry run delivered 0/26 bytes (the GUI argv test). The worst data case -- a
    16-frame burst of all-zero blocks, noiseless -- must come back as the same object, with its
    best correlation against the ID's keying well under the match threshold."""
    from arq.phy import RungLink
    from radio.station_id import ID_MATCH_MIN, _tone_marks, id_template

    link = RungLink(rung)
    n = min(16, getattr(link, "max_burst_frames", 16))
    audio = link.transmit_burst([np.zeros(link.k, dtype=int) for _ in range(n)])
    x = np.concatenate([np.zeros(int(0.5 * link.fs)), audio, np.zeros(int(0.5 * link.fs))])
    assert excise_cw_tone(x, link.fs, ID, trim_leading_id=True) is x
    # The streaming ceiling asks on a PARTIAL window, and a partial match is allowed there (an
    # ID still being keyed): every truncation of the burst must stay unmatched too.
    from radio.station_id import find_id
    step = int(0.25 * link.fs)
    for cut in range(int(2.0 * link.fs), x.size + 1, step):
        assert find_id(x[:cut], link.fs, ID)[2] == [], (rung, cut / link.fs)
    t = id_template(ID)
    m = np.where(_tone_marks(x, link.fs, 1500.0)[1], 1.0, -1.0)
    assert float(np.max(np.correlate(m, t, "valid")) / t.size) < ID_MATCH_MIN - 0.3


def test_an_id_still_being_keyed_when_the_ceiling_fires_is_recognised(st):
    """Measured 2026-09-28: at rung 3 +3 dB@4k the ceiling fires ~5.4 s into the window while
    the 5.8 s ID that began 0.5 s in is still on the air; requiring the whole ID lost 10/24."""
    from radio.station_id import leading_id_end_s
    fs = 48000.0
    sid = st.StationId(CALL)
    cw = sid.render(fs, 1.0)
    rng = np.random.default_rng(5)
    x = np.concatenate([np.zeros(int(0.5 * fs)), cw])[:int(5.4 * fs)]
    x = x + 0.05 * rng.standard_normal(x.size)
    end = leading_id_end_s(x, fs, ID)
    assert end is not None and end == pytest.approx(0.5 + cw.size / fs, abs=0.1)


def test_the_gui_dry_run_argv_delivers_with_the_id_receive_rules_installed(st, monkeypatch,
                                                                         capsys):
    """The exact failure the coordinator caught (`scripts/gui/tests/test_argv.py`), in process:
    the GUI's argv, --dry-run at +25 dB, must deliver bit-exact and print WIRING OK."""
    monkeypatch.setattr(st, "load_dotenv", lambda *a, **k: None)
    rc = st.main(["--role", "initiator", "--callsign", CALL, "--max-burst", "16",
                  "--message", "Hello from the Fractor GUI", "--vox", "--robust-establish",
                  "--doppler", "0.1", "--acq-gate", "30", "--watts", "4", "--distance-m",
                  "300", "--dry-run", "--dry-run-snr", "25", "--session-id", "5", "--no-log"])
    out = capsys.readouterr().out
    assert rc == 0 and "WIRING OK" in out, out[-2000:]


def test_a_station_keying_detected_acks_takes_its_id_early_on_a_full_frame(st):
    """Defect 2026-12-01 (real-time stack-sim -12.5 dB@4k and bench s354): a detected ACK keyed behind the CW ID starts
    its code ~6 s into the peer's window, past the 3 s search, and is missed (a resend each). A station that keys
    detected ACKs therefore identifies on a full frame up to the horizon early; strictly due, it still identifies on
    whatever key-down comes, so no ID is ever late."""
    clk = _Clock()
    sid = st.StationId(CALL, clock=clk)
    assert not sid.on_this_keydown(2.0, detected_ack=False, keys_detected_acks=True)   # anchors
    clk.t += 600.0 - sid.EARLY_ID_HORIZON_S + 10.0         # due within the horizon, not yet strictly
    assert not sid.due_before(43.0)
    assert not sid.on_this_keydown(4.5, detected_ack=True, keys_detected_acks=True)    # never early on a detected ACK
    assert not sid.on_this_keydown(43.0, detected_ack=False, keys_detected_acks=False) # no detected ACKs: as before
    assert sid.on_this_keydown(43.0, detected_ack=False, keys_detected_acks=True)      # early, on the full frame
    clk.t += sid.EARLY_ID_HORIZON_S                         # strictly due: on a detected ACK too
    assert sid.on_this_keydown(4.5, detected_ack=True, keys_detected_acks=True)
