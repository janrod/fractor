"""The bring-up preflight gate, and the station's PTT-safety exit codes (todo 0.8/0.2/0.4).

The finding these pin (``docs/reference/engineering_review_2026-09-05`` R2, and the
2026-08-28 field day before it): the station checked its radio's mode and, when the
answer was "voice USB", printed a warning and transmitted anyway. An IC-7300 in a voice
mode modulates from the MIC jack, so seventeen seconds of USB audio keyed seventeen
seconds of silence and the log recorded a healthy session. A warning nobody is standing
next to is not a check.

So the gate fails **closed** — the station refuses to key — with two named overrides,
and the classifier behind it is tested against the modes real rigs actually advertise
(measured with ``rigctl --dump-caps``): the old substring rule had a dead ``"DATA"`` key
that could never match and reported ``FM-D``/``AM-D`` (data variants) as voice modes.

The exit codes are here too because they are the same safety contract seen from the
service loop: a station whose transmitter may be latched (3) or whose watchdog has
tripped (4) must STOP, not re-listen in two seconds and key again.
"""

from __future__ import annotations

#: A dial these tests may key. They exercise MODE and PTT policy, so the dial must be
#: legal or the band-plan interlock answers first and the test measures the wrong
#: thing. 14.100 was used here as a don't-care until 2026-09-21 and is the NCDXF
#: beacon chain; this is the published 20 m Fractor channel.
#: A dial every jurisdiction here allows (the 20 m dial the calling-channel table carried until 2026-12-07).
LEGAL_DIAL_HZ = 14_105_000


import argparse
import importlib.util
import json
import os
from pathlib import Path

import numpy as np
import pytest

import radio.hardware as hw
from radio.hardware import MockRig, PreflightReport, is_data_mode

REPO = Path(__file__).resolve().parents[2]
STATION = Path(os.environ.get("FRACTOR_STATION_UNDER_TEST",
                              REPO / "scripts" / "stations" / "station_v0_03.py"))


@pytest.fixture(scope="module")
def st():
    spec = importlib.util.spec_from_file_location("station_v0_03_preflight", STATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _SilentAudio:
    """A sound card that hears nothing — the station keys, then decodes silence.

    Enough to drive live()'s whole lifecycle (open, key-down, capture, teardown)
    without hardware. ``status_dict``/``xruns`` mirror the real card's contract so the
    JSONL xrun fields are exercised on the same path the station uses on air.
    """

    def __init__(self, *_a, play_delay_s: float = 0.0, **_k) -> None:
        self.play_calls = 0
        self.record_calls = 0
        self.xruns = 0
        self._delay = play_delay_s

    def play(self, audio, fs) -> None:
        self.play_calls += 1
        if self._delay:
            import time
            time.sleep(self._delay)

    def record(self, seconds, fs) -> np.ndarray:
        self.record_calls += 1
        return np.zeros(int(round(max(seconds, 0.0) * fs)))

    def status_dict(self) -> dict[str, bool]:
        return {}


def _args(**over) -> argparse.Namespace:
    """A full station Namespace: an initiator on a silent card, VOX PTT, pinned.

    ``--vox`` is the injection point — the test swaps ``st.VoxRig`` for a factory that
    returns the rig under test, exactly as ``test_station_serve.py`` swaps
    ``SerialPttRig``. Pinned + one frame per burst keeps the per-key-down PHY work small.
    """
    base = dict(
        role="initiator", message="CQ", callsign="JA1CALL", session_id=42,
        audio_device=0, auto_audio=False,
        rig_model="3073", rig_port="/dev/cu.mock", rig_baud=None,
        vox=True, ptt_type="rig", ptt_port=None, civaddr=None, set_mode=None,
        ptt_rts=None, ptt_dtr=None,
        pinned=True, no_chase=True, acq_gate=None, acq_gate_audit=0,
        serve=False, t2=False, robust_establish=False, allow_cross_fs=False,
        doppler=0.1, max_burst=1, max_keydowns=2,
        log=None, no_log=True, tag="", watts=None, distance_m=None,
        dry_run=False, dry_run_snr=8.0,
        allow_voice_mode=False,
    )
    base.update(over)
    return argparse.Namespace(**base)


@pytest.fixture
def wired(st, monkeypatch):
    """Wire live()'s hardware to mocks; return a helper that runs one session.

    Returns ``run(rig, **argover) -> (outcome, records, audio)`` where ``outcome`` is
    the return value of ``live()`` or the ``SystemExit`` it raised, and ``records`` is
    the parsed forensic JSONL (the gate's own verdict lands there, and a session that
    refused to transmit must still leave a row).
    """
    def run(rig, tmp_path=None, audio_kw=None, **argover):
        audio = _SilentAudio(**(audio_kw or {}))
        monkeypatch.setattr(hw, "SoundDeviceAudio", lambda *a, **k: audio)
        monkeypatch.setattr(st, "pick_audio", lambda auto, dev: dev if dev is not None else 0)
        monkeypatch.setattr(st, "VoxRig", lambda: rig)
        log_path = None
        if tmp_path is not None:
            Path(tmp_path).mkdir(parents=True, exist_ok=True)
            log_path = str(Path(tmp_path) / "field.jsonl")
            argover.setdefault("log", log_path)
            argover.setdefault("no_log", False)
        args = _args(**argover)
        try:
            outcome: object = st.live(args)
        except SystemExit as e:
            outcome = e
        records = []
        if log_path and Path(log_path).exists():
            records = [json.loads(ln) for ln in Path(log_path).read_text().splitlines() if ln]
        return outcome, records, audio

    return run


def _record(records, event):
    for rec in records:
        if rec.get("event") == event:
            return rec
    return None


# --------------------------------------------------------------------------- #
# 1-3: the voice-mode block, its override, and the false-positive guard
# --------------------------------------------------------------------------- #
def test_voice_mode_makes_live_exit_nonzero_without_keying(st, wired, tmp_path):
    """A rig in a voice mode must stop the station BEFORE it keys — the 2026-08-28 loss.

    Two assertions, and the second is the one that matters: exiting nonzero after a
    key-down would still have transmitted silence into a live band. Nothing may key
    between ``rig.start()`` and the gate.
    """
    rig = MockRig(mode="USB", freq_hz=LEGAL_DIAL_HZ, data_modes=("PKTUSB", "PKTLSB"))
    outcome, records, audio = wired(rig, tmp_path=tmp_path)

    assert isinstance(outcome, SystemExit) and outcome.code == st.EXIT_PREFLIGHT
    assert ("ptt", True) not in rig.events, "the station keyed the transmitter anyway"
    assert audio.play_calls == 0, "audio was played into a voice-mode radio"
    pf = _record(records, "preflight")
    assert pf and pf["blocked"] is True and pf["problems"] == ["voice-mode"]
    assert pf["data_modes"] == ["PKTUSB", "PKTLSB"], "the rig's own data modes must be logged"


def test_allow_voice_mode_lets_it_proceed(st, wired, tmp_path):
    """The named override transmits, and the log still records WHY it was allowed.

    A blocked check with no override is a station an operator cannot use; an override
    that leaves no trace is a session that cannot be read afterwards.
    """
    rig = MockRig(mode="USB", freq_hz=LEGAL_DIAL_HZ, data_modes=("PKTUSB",))
    outcome, records, _ = wired(rig, tmp_path=tmp_path, allow_voice_mode=True)

    assert not isinstance(outcome, SystemExit)
    assert ("ptt", True) in rig.events, "the override did not let the station key"
    pf = _record(records, "preflight")
    assert pf["problems"] == ["voice-mode"]
    assert pf["blocked"] is False
    assert pf["overrides"] == ["allow_voice_mode"]


def test_rig_with_no_data_mode_is_a_note_not_a_block(st, wired, tmp_path):
    """The false-positive guard, and the reason ``\\dump_caps`` is read at all.

    Measured on a TS-2000/TX-500-class rig: ``Mode list: AM CW USB LSB RTTY FM CWR
    RTTYR`` — LSB is the only thing it can be in for HF data, and there is no data mode
    to switch to. Blocking there would refuse to transmit on a correctly configured
    radio, which is why the capability step exists rather than a bare mode test.
    """
    rig = MockRig(mode="USB", freq_hz=LEGAL_DIAL_HZ, data_modes=())
    outcome, records, _ = wired(rig, tmp_path=tmp_path)

    assert not isinstance(outcome, SystemExit)
    pf = _record(records, "preflight")
    assert pf["problems"] == [] and pf["notes"] == ["no-data-mode"]
    assert pf["overrides"] == [], "it proceeded on its own merits, not on an override"


# --------------------------------------------------------------------------- #
# 4: the two failures that must not be reported as a voice mode
# --------------------------------------------------------------------------- #
def test_no_freq_readback_blocks(st, wired, tmp_path):
    """CAT answered but the radio did not: a different fault, a different fix."""
    rig = MockRig(mode="PKTUSB", freq_hz=None)
    outcome, records, _ = wired(rig, tmp_path=tmp_path)

    assert isinstance(outcome, SystemExit) and outcome.code == st.EXIT_PREFLIGHT
    assert ("ptt", True) not in rig.events
    assert _record(records, "preflight")["problems"] == ["no-freq"]





def test_set_mode_mismatch_blocks(st, wired, tmp_path):
    """``--set-mode`` that did not take is a silent failure, so it is a hard block.

    The mode is not re-applied blind (writing to the operator's radio is opt-in and
    logged — ``prd_hamlib_rig.md`` §7); it is re-verified, and a disagreement after one
    retry means the set failed.
    """
    rig = MockRig(mode="LSB", freq_hz=7_100_000, data_modes=(),
                  set_mode_on_start="PKTUSB")
    outcome, records, _ = wired(rig, tmp_path=tmp_path)

    assert isinstance(outcome, SystemExit) and outcome.code == st.EXIT_PREFLIGHT
    assert _record(records, "preflight")["problems"] == ["mode-mismatch"]


def test_no_preflight_is_deleted_and_the_gate_always_runs(st, wired, tmp_path):
    """``--no-preflight`` was deleted 2026-11-25 (owner): it skipped the whole bring-up block, and with it the band
    plan for every data key-down (the station-layer research). The parser refuses it, and an attribute of that name
    a caller might set excuses nothing: a voice-mode rig is still refused and the read is still logged."""
    with pytest.raises(SystemExit) as e:
        st.main(["--no-preflight", "--dry-run"])
    assert e.value.code == 2
    rig = MockRig(mode="USB", freq_hz=LEGAL_DIAL_HZ, data_modes=("PKTUSB",))
    outcome, records, _ = wired(rig, tmp_path=tmp_path, no_preflight=True)
    assert isinstance(outcome, SystemExit) and outcome.code == st.EXIT_PREFLIGHT
    pf = _record(records, "preflight")
    assert pf["skipped"] is False and pf["blocked"] is True and pf["freq_hz"] == LEGAL_DIAL_HZ


# --------------------------------------------------------------------------- #
# 8: the classifier itself
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("mode", ["PKTUSB", "PKTLSB", "PKTFM", "FM-D", "AM-D", "USB-D"])
def test_data_mode_classifier_accepts_the_data_modes(mode):
    assert is_data_mode(mode) is True


@pytest.mark.parametrize("mode", ["USB", "LSB", "CW", "CWR", "AM", "FM", "WFM", "?",
                                  "", None,
                                  # Rig-generated FSK: line audio does not reach the
                                  # modulator, so for THIS gate they are not data modes.
                                  # Counting them made every rig "have a data mode" and
                                  # named RTTY as the mode to set (final review must-fix 1).
                                  "RTTY", "RTTYR"])
def test_data_mode_classifier_rejects_the_voice_modes(mode):
    assert is_data_mode(mode) is False


def test_data_mode_classifier(st):
    """The two defects in the rule this replaces, stated as the table that catches them.

    The old test was ``any(k in mode for k in ("PKT", "RTTY", "DATA"))``. Measured
    against ``rigctl -m 3073 --dump-caps``: no Hamlib canonical mode string contains
    ``"DATA"``, so that third could never fire; and ``FM-D``/``AM-D``/``USB-D`` — the
    *data* variants, the exact modes the check exists to demand — failed it and were
    reported as voice modes.
    """
    old_rule = lambda m: any(k in m for k in ("PKT", "RTTY", "DATA"))   # noqa: E731
    assert not any(old_rule(m) for m in ("FM-D", "AM-D", "USB-D")), "premise moved"
    assert all(is_data_mode(m) for m in ("FM-D", "AM-D", "USB-D")), (
        "the -D data variants are still reported as voice modes")
    assert not any("DATA" in m for m in ("PKTUSB", "PKTLSB", "PKTFM", "RTTY", "RTTYR",
                                         "USB", "LSB", "CW", "AM", "FM")), (
        "the dead 'DATA' key would now match something")
    # And the parsed capability list feeds the same classifier, so the two agree -- end to
    # end from the text `rigctl --dump-caps` emits, because the policy test above injects
    # `data_modes=()` directly and cannot see a classifier that never produces it.
    # Measured lists, this host, Hamlib via Homebrew:
    dummy = hw.parse_mode_list("\t\tMode list: AM CW USB LSB RTTY FM WFM CWR RTTYR\n")
    assert tuple(m for m in dummy if is_data_mode(m)) == ()
    # model 2014, the TS-2000 -- the TX-500's CAT emulation, the field campaign's Station B.
    # No AFSK data mode at all: the "note, not block" branch MUST be reachable for it.
    ts2000 = hw.parse_mode_list("\t\tMode list: AM CW USB LSB RTTY FM CWR RTTYR\n")
    assert tuple(m for m in ts2000 if is_data_mode(m)) == (), (
        "the TS-2000 is reported as having a data mode; the false-positive guard is dead")
    # model 3073, the IC-7300: the suggestion the advice line inlines is `data_modes[0]`,
    # and it must be the USB-D (PKTUSB) the 2026-08-28 lesson is about -- never RTTY.
    ic7300 = hw.parse_mode_list(
        "\t\tMode list: AM CW USB LSB RTTY FM CWR RTTYR PKTLSB PKTUSB FM-D AM-D\n")
    ic_data = tuple(m for m in ic7300 if is_data_mode(m))
    assert ic_data == ("PKTLSB", "PKTUSB", "FM-D", "AM-D")
    assert ic_data[0].startswith("PKT"), "the advice line would name the wrong mode"


def test_preflight_report_is_pure_data(st):
    """``_preflight_block`` is a pure function of (args, report) — no rig, no I/O."""
    rep = PreflightReport(freq_hz=LEGAL_DIAL_HZ, mode="USB", problems=("voice-mode",))
    assert st._preflight_block(argparse.Namespace(), rep) is not None
    assert st._preflight_block(argparse.Namespace(allow_voice_mode=True), rep) is None
    assert st._preflight_block(argparse.Namespace(no_preflight=True), rep) is not None   # deleted; excuses nothing
    assert st._preflight_block(argparse.Namespace(), None) is None
    # A missing flag is off, never an AttributeError: test_station_serve.py builds its
    # Namespace by hand and the station's own convention is getattr(..., False).
    hard = PreflightReport(problems=("cat-dead",))
    assert "cat-dead" in st._preflight_block(argparse.Namespace(allow_voice_mode=True), hard)


# --------------------------------------------------------------------------- #
# 9: the CLI combination that cannot be honoured
# --------------------------------------------------------------------------- #
def test_set_mode_off_the_rigctld_path_is_rejected(st, capsys):
    """``--set-mode`` is silently inert off the rigctld path, so the CLI refuses it.

    ``VoxRig.set_mode`` and ``SerialPttRig.set_mode`` are both
    ``pass``. Accepting the flag there tells the operator the radio was put in a data
    mode when nothing was sent — the same fabrication class as the hardcoded 10.0 dB
    SNR. The cockpit no longer emits the combination (Lane C, ``test_argv.py``).
    """
    for extra in (["--vox"], ["--ptt-rts", "/dev/x"],
                  ["--ptt-dtr", "/dev/x"]):
        rc = st.main(["--set-mode", "PKTUSB", "--dry-run", *extra])
        assert rc == st.EXIT_PREFLIGHT, extra
        assert "--set-mode only works" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# 11-13: the PTT-safety exit codes seen from the service loop
# --------------------------------------------------------------------------- #
class _StuckRig(MockRig):
    """A rig whose un-key command succeeds and whose readback still says KEYED.

    The UNVERIFIED case: not a transport failure (which would raise), but a rig that
    answers and disagrees — the state ``release_ptt`` exists to distinguish, and the
    one an operator must be told about.
    """

    def ptt(self, on: bool) -> None:
        self.events.append(("ptt", on))          # never clears ptt_on

    def get_ptt(self) -> bool | None:
        return True


def test_preflight_unverified_ptt_exits_three_and_serve_stops(st, monkeypatch, wired,
                                                              tmp_path):
    """A transmitter that will not verify un-keyed STOPS the service (exit 3).

    ``serve()``'s catch-all would otherwise re-listen in two seconds and key again over
    a radio in an unknown state — which is the failure mode the whole 0.2 chain exists
    to remove. The branch must also precede that catch-all, since ``PttNotReleased`` is
    a ``RuntimeError``.
    """
    rig = _StuckRig()                            # no mode ⇒ no preflight report at all
    audio = _SilentAudio()
    monkeypatch.setattr(hw, "SoundDeviceAudio", lambda *a, **k: audio)
    monkeypatch.setattr(st, "pick_audio", lambda auto, dev: dev if dev is not None else 0)
    monkeypatch.setattr(st, "VoxRig", lambda: rig)

    # One count per pass of serve(): since 2026-11-25 a pass builds its session and runs it on the bring-up held
    # (`prd_station_ops_2026-11-25.md` §8), so the build is the pass, where it was a call of live().
    calls = {"n": 0}
    real_build = st.build

    def _counting(a, **k):
        calls["n"] += 1
        return real_build(a, **k)

    monkeypatch.setattr(st, "build", _counting)
    # An INITIATOR under serve(): a responder that never hears a CONNECT stays IDLE by
    # design and never returns from live(), while an initiator against a silent card
    # keys, times out and closes -- the same lifecycle, but terminating
    # (radio/tests/test_station_serve.py makes the same choice for the same reason).
    args = _args(role="initiator", serve=True, max_keydowns=1,
                 log=str(tmp_path / "f.jsonl"), no_log=False)

    with pytest.raises(SystemExit) as exc:
        st.serve(args)
    assert exc.value.code == st.EXIT_PTT_UNVERIFIED
    assert calls["n"] == 1, "the service re-listened over a possibly-keyed transmitter"


def test_watchdog_trip_stops_the_service(st, monkeypatch, tmp_path):
    """A latched watchdog STOPS the service (exit 4) instead of spinning on the latch.

    End to end: ``play`` blocks past the bound with PTT down, the watchdog thread
    un-keys and latches, and the *next* key-up raises ``TxArmError`` out of
    ``run_transaction``. ``max_key_s`` is forced small here — the real bound is derived
    from the ladder (27.5 s on the default one), which is checked separately in
    ``test_ptt_watchdog.py::test_max_key_s_covers_the_live_ladder``.
    """
    rig = MockRig()
    audio = _SilentAudio(play_delay_s=0.5)
    monkeypatch.setattr(hw, "SoundDeviceAudio", lambda *a, **k: audio)
    monkeypatch.setattr(st, "pick_audio", lambda auto, dev: dev if dev is not None else 0)
    monkeypatch.setattr(st, "VoxRig", lambda: rig)
    real_wd = hw.PttWatchdog
    monkeypatch.setattr(st, "PttWatchdog",
                        lambda r, max_key_s=None, on_trip=None: real_wd(
                            r, max_key_s=0.2, on_trip=on_trip))

    args = _args(role="initiator", serve=True, max_keydowns=4,   # see the note above
                 log=str(tmp_path / "f.jsonl"), no_log=False)
    with pytest.raises(SystemExit) as exc:
        st.serve(args)
    assert exc.value.code == st.EXIT_WATCHDOG

    recs = [json.loads(ln) for ln in (tmp_path / "f.jsonl").read_text().splitlines() if ln]
    trip = _record(recs, "ptt_watchdog_trip")
    assert trip and trip["max_key_s"] == 0.2 and trip["keyed_s"] is not None
    assert ("ptt", False) in rig.events, "the watchdog never dropped PTT"


def test_station_teardown_budget_matches_the_hardware_constant(st):
    """One number, one home. The GUI's SIGINT grace is derived from it (Lane C test 3).

    If the station carried its own copy, the grace could stay 22 s while the teardown
    grew past it — and the SIGKILL that todo 0.3 removes would come back through the
    supervisor.
    """
    # No literal: the value moved once already (P1 1.16 folded the watchdog join
    # in) and a restated number here would have to move with it, which is the same
    # two-homes defect the assertion exists to prevent.
    assert st.TEARDOWN_BUDGET_S == hw.TEARDOWN_BUDGET_S


def test_the_band_plan_is_not_excusable_by_any_override():
    """`--allow-voice-mode` must not unlock a forbidden dial, nor an invented `no_preflight` attribute (the flag
    was deleted 2026-11-25).

    The override is about modulation; it is no reason to key a frequency this station may not use. The
    only way past the interlock is to tune the radio somewhere legal. Added with
    the interlock itself (2026-09-21) — before that the station had no band check
    at all, so there was nothing for an override to wrongly excuse.
    """
    import argparse

    import scripts.stations.station_v0_03 as st

    beacon = PreflightReport(freq_hz=14_100_000, mode="PKTUSB")   # NCDXF beacon chain
    for ns in (argparse.Namespace(),
               argparse.Namespace(allow_voice_mode=True),
               argparse.Namespace(no_preflight=True),
               argparse.Namespace(allow_voice_mode=True, no_preflight=True)):
        verdict = st._preflight_block(ns, beacon)
        assert verdict is not None and "band-plan" in verdict, (
            f"overrides {vars(ns)} excused a forbidden dial: {verdict!r}")

    cw_only = PreflightReport(freq_hz=14_050_000, mode="PKTUSB")  # CW-exclusive
    assert "band-plan" in (st._preflight_block(argparse.Namespace(no_preflight=True),
                                               cw_only) or "")
