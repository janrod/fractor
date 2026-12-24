"""Tests for the active-leg session driver (PRD §3, §6, §9.5).

This is the only script in the repo that keys a transmitter on a shared band
under an owner gate, so the tests that matter most are the **refusals**: it must
not transmit without the gate, without a frequency, or into a receiver fan-out
that is not recording. A driver that keys when it should not is the failure mode
with consequences outside this repo.

Nothing here touches a radio or a network. The transmit path is exercised only
as far as rendering audio, which is deliberate — `build_audio` exists so that
nothing is computed inside a key-down.

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest scripts/tests/test_run_active_sounding.py -o addopts=
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scripts.active_sounding_plan import build_plan, default_sounding_rungs
from scripts.run_active_sounding import build_audio, frame_bits, main

COHERENT = [0, 2, 12]       # a short plan (rung 1 deleted 2026-12-10); the ladder itself is tested elsewhere


# --- refusals: the part with consequences outside this repo ---------------- #


def test_it_refuses_to_transmit_without_the_owner_gate():
    """PRD §9.5 is an owner go/no-go, and an AI session does not take it.

    The flag records that the owner took the gate; it does not grant it. Without
    it the driver must refuse even when everything else is supplied.
    """
    rc = main(["--rungs", "0", "--repeats", "1", "--freq-hz", "14105000"])
    assert rc == 3


def test_it_refuses_without_a_frequency(monkeypatch):
    """A dial frequency is not defaultable — the wrong one is an out-of-band emission.

    The environment is cleared explicitly. A configured station's `.env` carries
    `FRACTOR_SOUNDING_FREQ_HZ`, and without this the test quietly stops testing
    anything the moment someone fills that in — which is exactly what happened
    on 2026-09-21.
    """
    monkeypatch.delenv("FRACTOR_SOUNDING_FREQ_HZ", raising=False)
    monkeypatch.setattr("scripts.run_active_sounding.load_dotenv",
                        lambda *a, **k: {})
    with pytest.raises(SystemExit) as e:      # argparse error path
        main(["--rungs", "0", "--repeats", "1"])
    assert e.value.code == 2


def test_dry_run_transmits_nothing_and_needs_no_frequency():
    assert main(["--dry-run", "--rungs", "0,2", "--repeats", "1"]) == 0


def test_it_refuses_a_plan_its_own_checker_rejects():
    """The safety checks are not advisory: a failing plan must stop the session.

    Three repeats of rung 6 is a 138 s key-down, past any sane watchdog bound.
    """
    assert main(["--dry-run", "--rungs", "6", "--repeats", "3",
                 "--watchdog-max-key-s", "90"]) == 2


# --- the transmit path, as far as it goes without a radio ------------------ #


def test_every_frame_is_reproducible_and_unique_to_its_rung_and_index():
    """Payloads are derived, not shipped, so a capture is checkable bit-for-bit.

    Keyed on the rung as well as the index: if two rungs transmitted the same
    bits, a decode at the wrong rung could be scored as a success at the right
    one, which is exactly the kind of error this campaign exists to avoid.
    """
    assert np.array_equal(frame_bits(3, 972, 2), frame_bits(3, 972, 2))
    assert not np.array_equal(frame_bits(0, 972, 0), frame_bits(1, 972, 0))
    assert not np.array_equal(frame_bits(0, 972, 0), frame_bits(0, 972, 1))
    assert frame_bits(5, 972, 0).size == 972
    assert set(np.unique(frame_bits(5, 972, 0))) <= {0, 1}


def test_audio_is_rendered_for_every_rung_before_anything_is_keyed():
    """Nothing may be computed inside a key-down.

    Turbo modulation under PTT wastes airtime and puts an unbounded computation
    inside the watchdog's window. `build_audio` renders the whole session first;
    this pins that it covers every rung in the plan and produces real audio.
    """
    plan = build_plan(COHERENT, repeats=2)
    rendered = build_audio(plan)
    assert set(rendered) == set(COHERENT)
    for rung, (audio, k, _fs) in rendered.items():
        assert audio.ndim == 1 and audio.size > 0
        assert np.all(np.isfinite(audio))
        assert 0.0 < np.max(np.abs(audio)) <= 1.0
        assert k == __import__("arq.phy", fromlist=["RungLink"]).RungLink(rung).k


def test_rendered_audio_length_tracks_the_plan_airtime():
    """The plan's cost model and the audio actually rendered must agree.

    They drifted once elsewhere in this repo — `CostModel.burst_s` charged one
    preamble per burst while the station transmitted one per frame — and nothing
    caught it because two codebases described the same system with no test
    between them (CLAUDE.md, measurement discipline).
    """
    plan = build_plan(COHERENT, repeats=3)
    rendered = build_audio(plan)
    for t in plan.transmissions:
        audio, _k, fs = rendered[t.rung]
        # Against the rung's OWN rate, not a hardcoded 48000. This test used to
        # assume the audio rate and so could not have caught rung 4 being
        # rendered at 4 kHz and played at 48 kHz.
        assert audio.size / fs <= t.keyed_s + 1.0, (
            f"rung {t.rung}: rendered {audio.size / fs:.2f} s at {fs:.0f} Hz "
            f"against a planned key-down of {t.keyed_s:.2f} s")


def test_the_default_ladder_is_the_soundable_one():
    """The driver and the plan module must not disagree about what a session is."""
    assert default_sounding_rungs() == [0, 2, 3, 10, 11, 12, 13]   # rungs v4-1 (P-r1), 2, 4, 5 and 7 (N4) retired; rung 1 deleted 2026-12-10


def test_the_watchdog_bound_the_manifest_records_is_the_one_it_is_given():
    """Regression: `_open_radio` derived its own bound and ignored the caller's.

    `main` computes `1.5 * longest_key_down + 5` and writes it into the manifest,
    but `_open_radio` armed the watchdog with a flat 60 s default — so on the
    default session the record claimed 12.4 s while the watchdog held 60. A
    forensic log that states a bound the watchdog was not running is worse than
    one that states none, because it is believed.
    """
    import inspect

    from scripts import run_active_sounding as ras

    sig = inspect.signature(ras._open_radio)
    assert "max_key_s" in sig.parameters, "_open_radio must take the caller's bound"
    src = inspect.getsource(ras._open_radio)
    assert "max_key_s=max_key_s" in src
    assert "60.0" not in src, "a local fallback bound reintroduces the mismatch"


def test_the_watchdog_bound_is_derived_from_the_plan_and_clears_it():
    """It must exceed the longest key-down, or the watchdog cuts a good session."""
    plan = build_plan(default_sounding_rungs(), repeats=3)
    derived = 1.5 * plan.longest_key_down_s + 5.0
    assert derived > plan.longest_key_down_s
    # The longest key-down is rung 10's three repeats (2.95 s frames) since 2026-10-08: 9.86 s,
    # where rung 3's was 5.74 s.
    assert derived == pytest_approx(1.5 * 9.86 + 5.0, rel=0.05)


def pytest_approx(value, rel):
    import pytest as _pytest
    return _pytest.approx(value, rel=rel)


def test_start_receivers_runs_end_to_end_against_a_stub(tmp_path, monkeypatch):
    """The radio-day path, exercised without a radio or a network.

    Regression: `start_receivers` imported `KIWIRECORDER` from the wrong module
    and would have raised `ImportError` the first time it was called — on radio
    day. The existing tests all stopped at `--dry-run` or a refusal, so the one
    function that actually reaches the receiver fan-out had no coverage at all.
    """
    from scripts import run_active_sounding as ras

    started = []

    class _Proc:
        def __init__(self, cmd):
            started.append(cmd)

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(ras, "pick_receivers", lambda roster, freq: [
        ("tokyo", "ok", {"url": "http://example.invalid:8073", "lat": 35.6,
                         "lon": 139.7, "gps_good": 8}),
        ("sapporo", "busy", {"url": "http://example.invalid:8073"}),
    ])
    monkeypatch.setattr(ras.subprocess, "Popen",
                        lambda cmd, **kw: _Proc(cmd), raising=False)

    jobs = ras.start_receivers([], 14_100_000.0, 60.0, tmp_path, 40)

    assert [j["label"] for j in jobs] == ["tokyo", "sapporo"]
    assert jobs[0]["proc"] is not None and jobs[1]["proc"] is None
    assert len(started) == 1, "a busy receiver must not be recorded from"

    cmd = started[0]
    assert str(ras.KIWIRECORDER) in cmd
    # AGC off at a fixed gain, or the recording measures the receiver's gain
    # control instead of the path (PRD §8.1).
    assert "-g" in cmd and "40" in cmd
    assert "--nb" in cmd and "0" in cmd          # noise blanker off
    assert "-m" in cmd and "iq" in cmd and "-w" in cmd   # IQ with GNSS stamps
    assert "14100.00" in cmd                     # kHz, as kiwirecorder wants


# --- PRD §9.4: occupied bandwidth, the half that needs no radio ------------- #


def test_it_refuses_audio_that_would_clip_before_it_reaches_the_radio():
    """The drive ladder cannot fix a signal already splattering in software.

    `--tx-peak x drive` scales the rendered burst; past full scale the sound card
    clips it, and a clipped waveform is broadband. PRD §9.4 makes occupied
    bandwidth a legal constraint (無線局運用規則第257条), so this refuses rather
    than warns.
    """
    assert main(["--no-tx", "--freq-hz", "14105000", "--rungs", "3",
                 "--repeats", "1", "--tx-peak", "8.0",
                 "--receivers", "nonexistent"]) == 5


def test_the_shipped_waveform_fits_the_japanese_narrow_band_limit():
    """It fits — and the point of this test is *how* that is measured.

    **占有周波数帯幅 is the 99% power bandwidth** (電波法施行規則; ITU RR 1.153).
    Neither the nominal `symbol_rate*(1+beta)` = 2700 Hz nor the -26 dB width
    = 2648 Hz is the legal figure in Japan, and both are wider than it. (The
    -26 dB width IS the legal figure in the USA, 47 CFR §97.3(a)(8) — a
    compliance claim carries its jurisdiction or it is not a claim.)

    Measured over 20 000 symbols of continuous modulation the ladder occupies
    **~2333 Hz at beta = 0.35, 2000 Bd** and clears the 3 kHz 狭帯域 threshold
    with room. At the 2400 Bd this project shipped until 2026-09-21 the three
    figures were 3240 / 3082 / 2798 Hz — legal in Japan, and 282 Hz over the
    US -26 dB cap, which is why the symbol rate narrowed. Measured
    instead from a *single keyed burst* — acquisition preamble and on/off
    transients included, PSD too short to resolve the skirts — it reads
    3113-3238 Hz at 2400 Bd and appears to breach it. A 2026-09-20 session made
    exactly that mistake and shipped the wrong conclusion to main.

    So this pins the method as much as the number: occupied bandwidth is a
    property of the pulse shaping, not of one burst.
    """
    import numpy as np
    import pytest

    from arq.phy import RungLink
    from scripts.run_active_sounding import (
        MAX_OCCUPIED_BW_HZ,
        MEASURED_OBW_HZ,
        frame_bits,
        spectral_report,
    )

    assert MAX_OCCUPIED_BW_HZ == 3000.0, "the JARL 狭帯域 threshold"
    for rung in (0, 12, 3):
        link = RungLink(rung)
        audio = link.transmit_burst([frame_bits(rung, link.k, 0)]) * 0.45
        rep = spectral_report(audio, float(np.max(np.abs(audio))))
        assert rep["bw99_hz"] < MAX_OCCUPIED_BW_HZ, (rung, rep)
        assert 2250.0 < rep["bw99_hz"] < 2450.0, (rung, rep)
        # Bandwidth is pulse shaping, so it must NOT vary with the constellation.
        assert rep["bw99_hz"] == pytest.approx(2333.0, abs=30.0)   # 2792.0 at 2400 Bd
        # And it must agree with the one place this figure lives.
        assert rep["bw99_hz"] == pytest.approx(MEASURED_OBW_HZ, abs=30.0)
        # The two figures that are not the legal one, kept visible.
        assert rep["bw26_hz"] > rep["bw99_hz"]
        assert rep["sample_peak"] <= 1.0
        assert 5.0 < rep["papr_db"] < 14.0, (rung, rep)


def test_occupied_bandwidth_does_not_depend_on_the_burst_handed_in():
    """The regression for the 2026-09-20 error, stated as a property.

    If this ever starts varying with the burst, someone has gone back to
    measuring one transmission instead of the waveform, and the compliance
    figure will drift with frame length.
    """
    import numpy as np

    from arq.phy import RungLink
    from scripts.run_active_sounding import frame_bits, spectral_report

    a = RungLink(3)
    one = a.transmit_burst([frame_bits(3, a.k, 0)])
    many = a.transmit_burst([frame_bits(3, a.k, i) for i in range(3)])
    r1 = spectral_report(one, float(np.max(np.abs(one))))
    r3 = spectral_report(many, float(np.max(np.abs(many))))
    assert r1["bw99_hz"] == r3["bw99_hz"]
    assert r1["bw26_hz"] == r3["bw26_hz"]


def test_the_manifest_carries_the_transmitted_spectrum():
    """Without it the post-session out-of-band comparison has no reference.

    `extract_sounding_channel` differences the received occupied bandwidth
    against this; a manifest without it correctly claims no excess rather than
    inventing one.
    """
    import inspect

    from scripts import run_active_sounding as ras

    src = inspect.getsource(ras.main)
    assert '"tx_spectrum"' in src, "the manifest must record the transmitted spectrum"


# --- the 2026-09-21 failure: keyed, perfect logs, no RF -------------------- #


def test_it_refuses_to_start_when_a_rigctld_already_holds_the_port():
    """The defect that silenced a whole session, as a guard.

    `HamlibRig.start()` spawns its daemon detached, so nothing reaps it. Three
    orphans were holding one serial port while a 27-block session reported every
    key-down at its correct duration with a clean manifest and **no RF on the
    air**. Starting a fourth must be refused, not attempted.
    """
    import argparse

    from scripts.run_active_sounding import _open_radio, rigctld_holding

    # A port no rigctld can be holding.
    assert rigctld_holding("/dev/definitely-not-a-real-port") == []

    import scripts.run_active_sounding as ras
    real = ras.rigctld_holding
    ras.rigctld_holding = lambda port: [4242, 4243]
    try:
        a = argparse.Namespace(rig_model="3073", rig_port="/dev/fake",
                               rig_baud=115200, ptt_type=None, ptt_port=None,
                               civaddr=None, audio_device=None)
        with pytest.raises(RuntimeError) as e:
            _open_radio(a, 12.4)
        assert "4242" in str(e.value) and "kill" in str(e.value)
    finally:
        ras.rigctld_holding = real


def test_release_closes_the_rig_and_not_only_the_ptt():
    """`release_ptt` alone leaks the daemon; `close()` is what frees the port.

    The documented order is release_ptt -> PttWatchdog.close() -> HamlibRig.close(),
    and only the last step stops the detached daemon. Omitting it leaked one per
    run until the transmitter fell silent.
    """
    from scripts.run_active_sounding import _release

    class _Rig:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    r = _Rig()
    _release(r)                      # release_ptt tolerates an unknown rig
    assert r.closed, "_release must close the rig, or the rigctld daemon leaks"


def test_a_rig_that_cannot_close_does_not_raise_out_of_release():
    """Teardown must never raise: it runs in a `finally` after a keyed session."""
    from scripts.run_active_sounding import _release

    class _Bad:
        def close(self):
            raise OSError("port gone")

    _release(_Bad())                 # must not propagate


def test_the_preflight_threshold_separates_silence_from_a_real_signal():
    """12 dB sits far below our own 10 W at 22 km and far above a dead transmitter."""
    from scripts.run_active_sounding import MIN_PREFLIGHT_SNR_DB

    assert 6.0 < MIN_PREFLIGHT_SNR_DB < 20.0


def test_the_preflight_tone_lands_where_a_real_emission_does():
    """`CARRIER_HZ` must track the modem, or the probe looks in the wrong place.

    It was also simply undefined when the preflight was first wired in, which
    only surfaced with a radio attached — the fifth name in this driver guessed
    rather than checked.
    """
    from modem.passband import PassbandModem
    from scripts.run_active_sounding import AUDIO_FS, CARRIER_HZ

    pm = PassbandModem()
    assert CARRIER_HZ == pm.carrier_hz
    assert AUDIO_FS == pm.audio_fs


def test_every_name_the_driver_uses_actually_resolves():
    """Five defects in this file were a guessed attribute or a missing global.

    Each surfaced only with a radio attached, because the transmit path has no
    unit coverage. A static scan is cheap and catches the whole class.
    """
    import ast
    import builtins
    import pathlib

    src = (pathlib.Path(__file__).resolve().parents[2]
           / "scripts" / "run_active_sounding.py").read_text()
    tree = ast.parse(src)
    defined = set(dir(builtins)) | {"__file__", "__name__", "__doc__"}
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                defined.add((a.asname or a.name).split(".")[0])
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(n.name)
        elif isinstance(n, ast.arg):
            defined.add(n.arg)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            defined.add(n.name)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            defined.add(n.target.id)
        else:
            targets = []
            if isinstance(n, ast.Assign):
                targets = n.targets
            elif isinstance(n, (ast.For, ast.comprehension)):
                targets = [n.target]
            elif isinstance(n, ast.withitem) and n.optional_vars is not None:
                targets = [n.optional_vars]
            for t in targets:
                for x in ast.walk(t):
                    if isinstance(x, ast.Name):
                        defined.add(x.id)
    used = {x.id for x in ast.walk(tree)
            if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)}
    assert not (used - defined), f"undefined names: {sorted(used - defined)}"


# --- the band plan, on every keying path ---------------------------------- #


def test_the_dial_is_checked_before_a_radio_is_opened():
    """The interlock that was missing on 2026-09-21.

    A throwaway diagnostic keyed a tone at 14.050 (CW-exclusive), 14.300
    (Maritime Mobile Service Net) and 7.100 (IARU R3 emergency centre of
    activity), then stuck keyed on the second. The band-plan research existed and
    the driver already refused out-of-spec *emissions* — but the check lived
    inside one script, so a script that talked to the rig directly bypassed all
    of it.

    Exit 8, and nothing opened: the refusal must come before any radio is
    touched, because opening one is itself a step toward keying.
    """
    for freq in (14_050_000, 14_300_000, 7_100_000):
        assert main(["--preflight-only", "--i-have-the-owner-gate",
                     "--freq-hz", str(freq), "--receivers", "tokyo"]) == 8, freq


def test_the_band_plan_guard_rejects_exactly_what_it_should():
    """Segment classification and the keep-out list, against known frequencies."""
    from radio.band_plan import check_transmit, classify

    assert classify(14_118_000).name.startswith("14 MHz 狭帯域")
    assert classify(14_050_000).data_ok is False          # CW exclusive
    assert classify(1_000_000) is None                    # outside every band

    assert check_transmit(14_118_000, 2798.0, jurisdiction="JA") == []       # our actual dial
    assert check_transmit(29_100_000, 2798.0, jurisdiction="JA") == []       # 全電波型式
    assert check_transmit(14_050_000, 2798.0, jurisdiction="JA")             # CW only
    assert check_transmit(14_300_000, 2798.0, jurisdiction="JA")             # emergency net
    assert check_transmit(7_100_000, 2798.0, jurisdiction="JA")              # IARU R3 emergency
    assert check_transmit(14_074_000, 2798.0, jurisdiction="JA")             # FT8
    assert check_transmit(10_125_000, 2798.0, jurisdiction="JA")             # 30 m caps OBW at 2 kHz
    assert check_transmit(10_125_000, 1500.0, jurisdiction="JA") == []       # ...and 1.5 kHz fits


def test_the_whole_emission_must_fit_the_segment_not_just_the_dial():
    """A dial just below a band edge puts most of the signal outside it."""
    from radio.band_plan import check_transmit

    assert check_transmit(14_348_000, 2798.0, jurisdiction="JA")             # dial in, signal out the top
    assert check_transmit(14_340_000, 2798.0, jurisdiction="JA") == []       # comfortably inside


def test_release_falls_back_when_the_normal_unkey_fails():
    """`RPRT -9` propagated once and left the transmitter keyed.

    Teardown must try the out-of-band path before giving up, and must never
    raise — it runs in a `finally` after a keyed session.
    """
    from scripts.run_active_sounding import _release

    calls = []

    class _Stuck:
        def ptt(self, on):
            raise OSError("RPRT -9")

        def ptt_off_oob(self, timeout_s):
            calls.append(("oob", timeout_s))

        def close(self):
            calls.append(("close", None))

    _release(_Stuck())
    assert ("oob", 3.0) in calls, f"no out-of-band un-key attempted: {calls}"
    assert ("close", None) in calls, "the daemon was not reaped"


def test_a_failed_unkey_never_escapes_the_keying_helper():
    """The regression for a transmitter left keyed, twice, on 2026-09-21.

    `rig.ptt(False)` raised `RPRT -9` inside `_key_and_play`'s `finally`, the
    exception propagated, and the radio stayed transmitting. The fallback added
    to the outer teardown never ran because the loop that keys died first.

    **A release path that can throw is not a release path.** This drives every
    documented un-key to failure and requires the helper to return anyway.
    """
    from scripts.run_active_sounding import _key_and_play

    tried = []

    class _Hostile:
        def ptt(self, on):
            tried.append(("ptt", on))
            if not on:
                raise OSError("RPRT -9")

        def ptt_off_oob(self, t):
            tried.append(("oob", t))
            raise OSError("socket poisoned")

        def ptt_off_bounded(self, t):
            tried.append(("bounded", t))
            raise OSError("still stuck")

    class _Dev:
        def play(self, audio, fs):
            pass

    _key_and_play(_Hostile(), _Dev(), np.zeros(16))     # must not raise

    kinds = [k for k, _ in tried]
    assert kinds.count("ptt") >= 2, f"only tried ptt once: {tried}"
    assert "oob" in kinds and "bounded" in kinds, f"fallbacks not tried: {tried}"


def test_the_unkey_stops_as_soon_as_one_path_works():
    """It must not keep hammering a radio that has already released."""
    from scripts.run_active_sounding import _unkey

    calls = []

    class _Fine:
        def ptt(self, on):
            calls.append(on)

    _unkey(_Fine())
    assert calls == [False], f"un-key did more than it needed: {calls}"


def test_there_is_no_frequency_changing_sweep_mode():
    """Removed deliberately: changing frequency inside a keyed session is what
    produced RPRT -9 both times, and on a monoband antenna (HF20X, 20 m only) it
    also keys into a severe mismatch on every other band."""
    import inspect

    from scripts import run_active_sounding as ras

    assert not hasattr(ras, "swr_sweep")
    assert "--swr-sweep" not in inspect.getsource(ras.main)


# --------------------------------------------------------------------------- #
# tune_and_verify — the 2026-09-21 defect.
#
# `_open_radio` never called `set_frequency`. `--freq-hz` fed the band-plan check
# and told the KiwiSDRs where to listen, while the transmitter stayed on whatever
# the front panel last had. The guard cleared 14.118 MHz and the radio keyed on
# 14.074 — the FT8 watering hole — with every receiver listening 44 kHz away and
# duly reporting silence. These tests are the reason it cannot recur.
# --------------------------------------------------------------------------- #
class _FakeRig:
    """A rig that reports whatever dial/mode it is told to, and records the sets."""

    def __init__(self, reports_hz=None, mode="PKTUSB", set_raises=None):
        self._reports = reports_hz
        self._mode = mode
        self._set_raises = set_raises
        self.set_calls: list[float] = []

    def set_frequency(self, hz):
        self.set_calls.append(hz)
        if self._set_raises:
            raise RuntimeError(self._set_raises)
        if self._reports is None:
            self._reports = hz

    def set_mode(self, mode, passband=None):
        """Deliberately inert: this models a rig whose mode does **not** follow
        the command, which is the case the readback check exists to catch."""

    def get_frequency(self):
        return None if self._reports is None else int(self._reports)

    def get_mode(self):
        return self._mode


def test_tune_and_verify_commands_the_dial_it_was_asked_for():
    from scripts.run_active_sounding import tune_and_verify

    rig = _FakeRig()
    assert tune_and_verify(rig, 14_118_000.0, 3000.0) == 14_118_000
    assert rig.set_calls == [14_118_000.0], "the dial must actually be commanded"


def test_tune_and_verify_refuses_when_the_radio_is_on_a_different_dial():
    """The exact 2026-09-21 case: asked 14.118, the rig sat on 14.074."""
    from scripts.run_active_sounding import tune_and_verify

    rig = _FakeRig(reports_hz=14_074_000)
    with pytest.raises(RuntimeError, match=r"14\.074000"):
        tune_and_verify(rig, 14_118_000.0, 3000.0)


def test_tune_and_verify_rechecks_the_band_plan_on_the_readback():
    """A dial that is where we asked but is still forbidden must not key.

    The band plan has to run against what the radio reports, not what the
    caller hoped for — 14.074 is the FT8 sub-band in `KEEP_OUT`.
    """
    from scripts.run_active_sounding import tune_and_verify

    rig = _FakeRig(reports_hz=14_074_000)
    with pytest.raises(RuntimeError, match="FT8"):
        tune_and_verify(rig, 14_074_000.0, 3000.0)


def test_tune_and_verify_refuses_an_unreadable_dial():
    from scripts.run_active_sounding import tune_and_verify

    rig = _FakeRig()
    rig._reports = None
    rig.set_frequency = lambda hz: rig.set_calls.append(hz)   # set, but no readback
    with pytest.raises(RuntimeError, match="would not report its dial"):
        tune_and_verify(rig, 14_118_000.0, 3000.0)


def test_tune_and_verify_refuses_the_wrong_mode():
    """Wrong mode is the other silent no-RF path: USB voice modulates from MIC."""
    from scripts.run_active_sounding import tune_and_verify

    rig = _FakeRig(mode="USB")
    with pytest.raises(RuntimeError, match="PKTUSB"):
        tune_and_verify(rig, 14_118_000.0, 3000.0)


# --------------------------------------------------------------------------- #
# detect_tone — the instrument that called a radiating station "NOT ON THE AIR".
#
# The first preflight detector summed a 160 Hz window in 0.25 s blocks and asked
# for +12 dB, which for a steady carrier throws away ~29 dB of coherent gain and
# works out to roughly 0 dB SNR in 2500 Hz. FT8 decodes at about -24 dB, so on
# 2026-09-21 PSKReporter showed the station being heard across six countries
# while this said silence. These tests fix its sensitivity AND its false-positive
# rate in place, because a detector is only as good as the null it is judged on.
# --------------------------------------------------------------------------- #
def _noise(n, rng):
    return (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2.0)


def test_detect_tone_finds_a_carrier_far_below_the_broadband_noise():
    from scripts.run_active_sounding import detect_tone

    rng = np.random.default_rng(7)
    fs, dur, keyed = 12000.0, 20.0, 6.0
    x = _noise(int(fs * dur), rng)
    t = np.arange(int(fs * keyed)) / fs
    a = 10 ** (-25.0 / 20.0)          # -25 dB amplitude vs the full-band noise
    x[int(fs * 7):int(fs * 7) + t.size] += a * np.exp(2j * np.pi * 1500.0 * t)

    d = detect_tone(x, fs, keyed_s=keyed)
    assert d["ok"], d
    assert d["detected"], f"missed a tone the incumbent would decode: {d}"
    assert abs(d["peak_hz"] - 1500.0) < 3.0
    assert 6.0 < d["at_s"] < 9.0


def test_detect_tone_does_not_fire_on_pure_noise():
    """The control. 38% of pure-noise records cleared the old campaign's gate."""
    from scripts.run_active_sounding import detect_tone

    fired = 0
    for seed in range(12):
        rng = np.random.default_rng(1000 + seed)
        d = detect_tone(_noise(int(12000 * 20), rng), 12000.0, keyed_s=6.0)
        assert d["ok"], d
        fired += bool(d["detected"])
    assert fired == 0, f"{fired}/12 false positives on empty channels"


def test_detect_tone_beats_the_window_summing_detector_it_replaced():
    """Same capture, both methods: the old one must miss what the new one finds.

    This is the 29 dB, measured rather than asserted in a comment.
    """
    from scripts.run_active_sounding import detect_tone, MIN_PREFLIGHT_SNR_DB

    rng = np.random.default_rng(11)
    fs, keyed = 12000.0, 6.0
    x = _noise(int(fs * 20), rng)
    t = np.arange(int(fs * keyed)) / fs
    x[int(fs * 7):int(fs * 7) + t.size] += (10 ** (-25.0 / 20.0)) * np.exp(
        2j * np.pi * 1500.0 * t)

    assert detect_tone(x, fs, keyed_s=keyed)["detected"]

    step = 0.25                                   # the retired method, verbatim
    n = int(fs * step)
    f = np.fft.fftfreq(n, 1.0 / fs)
    near = np.abs(f - 1500.0) < 80.0
    db = 10.0 * np.log10(np.maximum(np.array([
        float((np.abs(np.fft.fft(x[i * n:(i + 1) * n])) ** 2)[near].sum())
        for i in range(x.size // n)]), 1e-30))
    want = max(2, int(round(keyed / step)) - 2)
    run = np.convolve(db, np.ones(want), mode="valid") / want
    i0 = int(np.argmax(run))
    mask = np.ones(db.size, bool)
    mask[i0:i0 + want] = False
    old_snr = float(np.median(db[i0:i0 + want]) - np.median(db[mask]))
    assert old_snr < MIN_PREFLIGHT_SNR_DB, (
        f"the retired detector scored {old_snr:+.1f} dB and would have passed; "
        f"this test no longer demonstrates the gap")


def test_watchdog_bounds_the_preflight_tone_not_just_the_session(capsys):
    """A 30 s presence tone must not run under a bound set by a 5 s frame.

    `max_key_s` came from the session plan's longest key-down, so
    `--preflight-seconds 30` keyed into a 12.4 s watchdog: un-keyed a third of
    the way through, while `detect_tone` was still told to look for 30 s of
    carrier. The miss is indistinguishable from a station nobody can hear.
    """
    rc = main(["--dry-run", "--preflight-only", "--preflight-seconds", "30",
               "--rungs", "0", "--repeats", "1"])
    assert rc == 0
    line = [l for l in capsys.readouterr().out.splitlines() if "watchdog" in l]
    assert line, "the plan no longer prints its watchdog bound"
    bound = float(line[0].split("watchdog un-keys at")[1].split("s")[0])
    assert bound > 30.0, (
        f"watchdog would un-key at {bound:.1f} s during a 30 s preflight tone")


def _pulse_capture(snr2500_db, rng, on_s=1.0, off_s=2.0, n=10, fs=12000.0):
    off = 10 * np.log10(fs / 2500.0)
    a = 10 ** ((snr2500_db - off) / 20.0)
    x = (rng.standard_normal(int(fs * ((on_s + off_s) * n + 14)))
         + 1j * rng.standard_normal(int(fs * ((on_s + off_s) * n + 14)))) / np.sqrt(2)
    t = np.arange(int(fs * on_s)) / fs
    for k in range(n):
        st = int(fs * 5) + int(k * (on_s + off_s) * fs)
        x[st:st + t.size] += a * np.exp(2j * np.pi * 1500.0 * t)
    return x, fs


@pytest.mark.slow
def test_pulsed_detection_beats_a_single_key_at_a_third_the_duty():
    """The operator's call, and it is the better instrument as well as the safer one.

    A 30 s key at 40 W is a real thermal load; a 5 s key floors the detector at
    about -22 dB in 2500 Hz, and this station was measured at -25 dB over
    2678 km. Ten 1 s pulses spend 10 s of energy at 33% duty and detect where
    the short key cannot.
    """
    from scripts.run_active_sounding import detect_pulsed, detect_tone

    snr = -25.0
    hits = sum(detect_pulsed(*_pulse_capture(snr, np.random.default_rng(400 + 7 * k)),
                             on_s=1.0, off_s=2.0, n_pulses=10)["detected"]
               for k in range(6))
    assert hits >= 5, f"pulsed missed a -25 dB signal {6 - hits}/6 times"

    fs = 12000.0
    solo = 0
    for k in range(6):
        rng = np.random.default_rng(400 + 7 * k)
        a = 10 ** ((snr - 10 * np.log10(fs / 2500.0)) / 20.0)
        x = (rng.standard_normal(int(fs * 19))
             + 1j * rng.standard_normal(int(fs * 19))) / np.sqrt(2)
        t = np.arange(int(fs * 5.0)) / fs
        x[int(fs * 5):int(fs * 5) + t.size] += a * np.exp(2j * np.pi * 1500.0 * t)
        solo += bool(detect_tone(x, fs, keyed_s=5.0)["detected"])
    assert solo < hits, ("a single 5 s key now matches the pulse train; the "
                         "comparison this test defends no longer holds")


@pytest.mark.slow
def test_pulsed_detection_does_not_fire_on_noise():
    from scripts.run_active_sounding import detect_pulsed

    fired = 0
    for k in range(10):
        rng = np.random.default_rng(6000 + k)
        n = int(12000 * 44)
        x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
        fired += bool(detect_pulsed(x, 12000.0, on_s=1.0, off_s=2.0,
                                    n_pulses=10)["detected"])
    assert fired == 0, f"{fired}/10 false positives on empty channels"


def test_pulse_mode_keys_one_pulse_at_a_time_not_the_whole_train():
    """The watchdog must bound a single pulse; the train is not one key-down."""
    rc = main(["--dry-run", "--preflight-only", "--pulse", "--pulse-on", "1.0",
               "--pulse-off", "2.0", "--pulse-count", "10",
               "--rungs", "0", "--repeats", "1"])
    assert rc == 0


def test_build_audio_carries_each_rungs_own_sample_rate():
    """A crawl rung renders at 4 kHz, not the coherent rungs' 48 kHz.

    On 2026-09-21 rung 4 was keyed declaring `AUDIO_FS` (48000) for audio
    rendered at 4000: 14.6 s of waveform played in 1.2 s with its 1500 Hz
    carrier shifted to 18 kHz, above the transceiver's SSB transmit filter. The
    block keyed, the manifest recorded it, and essentially nothing radiated.
    This is R1 from `arq/phy.py`'s docstring on the transmit side.
    """
    from scripts.active_sounding_plan import build_plan
    from scripts.run_active_sounding import build_audio, AUDIO_FS

    plan = build_plan([3, 4], repeats=1, drive_steps=(1.0,))
    rendered = build_audio(plan)
    assert set(rendered) == {3, 4}
    for rung, (audio, _k, fs) in rendered.items():
        assert fs > 0, f"rung {rung} has no declared rate"
        assert audio.size > 0

    _a8, _k8, fs8 = rendered[3]
    a16, _k16, fs16 = rendered[4]
    assert fs8 == AUDIO_FS, "the coherent anchor should render at the audio rate"
    assert fs16 != AUDIO_FS, "the crawl rung renders at its own, lower rate"

    true_s = a16.size / fs16
    wrong_s = a16.size / AUDIO_FS
    assert true_s / wrong_s > 5.0, (
        f"playing rung 4 at {AUDIO_FS:.0f} would take {wrong_s:.1f} s instead of "
        f"{true_s:.1f} s; this test no longer demonstrates the hazard")


# --------------------------------------------------------------------------- #
# T-pp (2026-10-11): every block carries its own payloads
# --------------------------------------------------------------------------- #
def test_block_payloads_keep_the_old_layout_without_a_block_and_differ_per_block():
    """No ``payload_block`` (every session before T-pp) is the old index layout, so the corpus
    decodes unchanged; blocks of one rung differ; and the per-block indices clear the extractor's
    decoys and the known-bits wrong-payload controls, so no decoy can match a keyed frame."""
    from scripts import run_active_sounding as ras
    from scripts.extract_sounding_channel import DECOY_INDICES
    from scripts.run_known_bits_real_captures import WRONG_OFFSET
    k, reps = 972, 4
    old = ras.block_payloads(3, k, reps)
    assert all(np.array_equal(a, frame_bits(3, k, i)) for i, a in enumerate(old))
    b0, b1 = ras.block_payloads(3, k, reps, block=0), ras.block_payloads(3, k, reps, block=1)
    assert not any(np.array_equal(x, y) for x in b0 for y in b1 + old)
    assert ras.PAYLOAD_BLOCK_STRIDE > max(DECOY_INDICES) + 64
    assert ras.PAYLOAD_BLOCK_STRIDE > WRONG_OFFSET + 64
    ident = ras.block_payloads(3, k, reps, identical=True, block=3)
    assert all(np.array_equal(x, ident[0]) for x in ident)


def test_payload_blocks_number_each_rungs_blocks_in_order(monkeypatch):
    from types import SimpleNamespace
    from scripts import run_active_sounding as ras
    plan = SimpleNamespace(transmissions=[SimpleNamespace(rung=r) for r in (4, 3, 3, 11, 3, 4)])
    assert ras.payload_blocks(plan) == [0, 0, 1, 0, 2, 1]
    monkeypatch.setattr(ras, "PER_BLOCK_PAYLOADS", False)
    assert ras.payload_blocks(plan) == [None] * 6


def test_a_block_rendered_with_its_own_payloads_decodes_to_them():
    """The transmitter's and the decoder's rule agree: render block 2 of rung 3 and receive it
    clean; the bits are block 2's, not the old layout's."""
    from scripts import run_active_sounding as ras
    from arq.phy import RungLink
    link = RungLink(3)
    msgs = ras.block_payloads(3, link.k, 2, block=2)
    got, _info = ras.decode_repeats(link, ras.render_repeats(link, msgs), 2)
    assert [np.array_equal(np.asarray(g.bits)[:link.k], m) for g, m in zip(got, msgs)] == [True, True]
    assert not np.array_equal(msgs[0], ras.block_payloads(3, link.k, 1)[0])
