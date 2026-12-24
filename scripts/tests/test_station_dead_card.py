"""A dead sound card ends the station on exit 5 (BACKLOG 2af, `prd_output_stall_2026-12-11.md` S2, owner GO
2026-12-11): one ``***`` line naming the card, and the service loop and the TNC do not re-listen, because only a
coreaudiod restart or a replug brings the card back (2026-12-10 s421/s422/s431, 2026-12-11 tone a)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from radio.streaming import PlaybackStalled, SoundCardDead

_ST = Path(__file__).resolve().parents[1] / "stations" / "station_v0_03.py"


def _station():
    spec = importlib.util.spec_from_file_location("station_v0_03_dead_card", _ST)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _stub_session_setup(st, monkeypatch, bring_up):
    monkeypatch.setattr(st, "_station_id", lambda args: SimpleNamespace(callsign="JA1CALL"))
    monkeypatch.setattr(st, "build", lambda args: (None, None))
    monkeypatch.setattr(st, "_session_log", lambda args: ("/dev/null", lambda *a, **k: None))
    monkeypatch.setattr(st, "bring_up", bring_up)


def _stalls(*a, **k):
    raise PlaybackStalled("sd.play did not drain within 10.6 s: the card stopped calling back")


@pytest.mark.parametrize("entry", ["run_held", "bring_up_idle", "live"])
def test_a_stalled_play_ends_the_station_on_exit_5_with_one_line(entry, monkeypatch, capsys):
    st = _station()
    _stub_session_setup(st, monkeypatch, _stalls)
    call = {"run_held": lambda: st.run_held(None, SimpleNamespace(callsign="JA1CALL"), []),
            "bring_up_idle": lambda: st.bring_up_idle(SimpleNamespace(), []),
            "live": lambda: st.live(SimpleNamespace())}[entry]
    with pytest.raises(SystemExit) as e:
        call()
    assert e.value.code == st.EXIT_AUDIO == 5
    err = [ln for ln in capsys.readouterr().err.splitlines() if ln.startswith("***")]
    assert len(err) == 1 and "the sound card stopped" in err[0] and "coreaudiod" in err[0]


def test_a_record_that_would_not_record_ends_it_the_same_way(monkeypatch, capsys):
    st = _station()

    def wont_record(*a, **k):
        raise SoundCardDead("the sound card would not record: PortAudioError -9986")
    _stub_session_setup(st, monkeypatch, wont_record)
    with pytest.raises(SystemExit) as e:
        st.live(SimpleNamespace())
    assert e.value.code == 5 and "would not record" in capsys.readouterr().err


def test_the_service_loop_does_not_re_listen_on_a_dead_card(monkeypatch):
    st = _station()
    calls = []

    def run_held(*a, **k):
        calls.append(1)
        raise SystemExit(st.EXIT_AUDIO)
    monkeypatch.setattr(st, "run_held", run_held)
    monkeypatch.setattr(st.time, "sleep", lambda s: pytest.fail(f"serve() re-listened after {s} s"))
    with pytest.raises(SystemExit) as e:
        st.serve(SimpleNamespace())
    assert e.value.code == 5 and calls == [1]


def test_the_gui_names_exit_5():
    gui = Path(__file__).resolve().parents[1] / "gui"
    sys.path.insert(0, str(gui))
    try:
        import procs
    finally:
        sys.path.remove(str(gui))
    assert procs.EXIT_AUDIO == 5 and "sound card" in procs.EXIT_BANNERS[5]
