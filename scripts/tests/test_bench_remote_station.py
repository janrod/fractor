"""The two-machine bench: a rig on another Mac is driven over ssh (2026-09-30).

`scripts/bench/two_station_bench/` runs one station per radio. With the FTX-1F moved to a second
machine, its CAT checks, codec lookup and station must run THERE while every fail-closed guard
still applies. Pinned here without ssh or radios: what argv is built, which environment follows
the station across (never this machine's rig identity), how the codec name is resolved against
the remote device table, and that keyed LOCAL audio refuses a remote rig.
"""
from __future__ import annotations

import importlib
import shlex
import sys
from pathlib import Path

import numpy as np
import pytest

BENCH = Path(__file__).resolve().parents[1] / "bench" / "two_station_bench"


@pytest.fixture
def mods(monkeypatch):
    monkeypatch.syspath_prepend(str(BENCH))
    monkeypatch.setenv("REMOTE_FTX1F", "bench-a.local:Dev/fractor-bench")
    monkeypatch.delenv("REMOTE_IC7300", raising=False)
    for m in ("bench_rigs", "two_station_exchange"):
        sys.modules.pop(m, None)
    br = importlib.import_module("bench_rigs")
    tse = importlib.import_module("two_station_exchange")
    yield br, tse
    for m in ("bench_rigs", "two_station_exchange"):
        sys.modules.pop(m, None)


def _remote_shell(argv):
    """The single remote-shell string at the end of an ssh argv."""
    assert argv[:2] == ["ssh", "-o"] and "BatchMode=yes" in argv
    return argv[-1]


def test_a_remote_rig_runs_its_cat_over_ssh_and_a_local_one_does_not(mods):
    br, _ = mods
    ftx, ic = br.Rig("ftx1f"), br.Rig("ic7300")
    assert ftx.remote == ("bench-a.local", "Dev/fractor-bench") and ic.remote is None
    argv = ftx.cat_argv("l", "RFPOWER")
    assert argv[argv.index("ssh") + 5] == "bench-a.local"
    sh = _remote_shell(argv)
    assert sh.startswith(br.REMOTE_PATH)
    assert shlex.split(sh[len(br.REMOTE_PATH):]) == br.RIGS["ftx1f"]["cat"] + ["l", "RFPOWER"]
    assert ic.cat_argv("t") == br.RIGS["ic7300"]["cat"] + ["t"]


def test_malformed_remote_is_refused(mods, monkeypatch):
    br, _ = mods
    monkeypatch.setenv("REMOTE_FTX1F", "bench-a.local")
    with pytest.raises(SystemExit, match="host:repo"):
        br.Rig("ftx1f")


def test_codec_name_resolves_on_the_remote_table_and_refuses_ambiguity(mods, monkeypatch):
    br, _ = mods
    # The Mac Mini's real table on 2026-09-30: an unrelated Burr-Brown "USB Audio CODEC" pair
    # beside the FTX-1F's C-Media "USB Audio Device".
    table = [("MAG274UPF", 0, 2), ("USB Audio CODEC", 0, 2), ("USB Audio CODEC", 2, 0),
             ("USB Audio Device", 2, 2), ("Mac mini Speakers", 0, 2)]
    devs = [{"name": n, "max_input_channels": i, "max_output_channels": o} for n, i, o in table]
    ftx = br.Rig("ftx1f")
    monkeypatch.setattr(ftx, "devices", lambda: devs)
    assert ftx.codec() == (3, 2, 3, 2)
    assert ftx.resolve_name("input") == 3 and ftx.resolve_name("output") == 3
    monkeypatch.setattr(ftx, "devices", lambda: devs + [devs[3]])
    with pytest.raises(ValueError):
        ftx.resolve_name("input")


def test_remote_launch_runs_in_tmux_forwards_switches_not_identity(mods, monkeypatch):
    br, tse = mods
    monkeypatch.setenv("FRACTOR_ANTENNA_BAND", "dummy")
    monkeypatch.setenv("FRACTOR_PTT_PORT", "/dev/cu.usbserial-0003")   # THIS machine's IC-7300
    monkeypatch.setenv("FRACTOR_AUDIO_DEVICE", "USB Audio CODEC")
    monkeypatch.setenv("FRACTOR_DUMP_ALL_RX", "1")
    logp = "/Users/user/fractor-bench-data/x/A_ftx1f_resp.jsonl"
    local = [tse.PY, tse.STATION, "--role", "responder", "--log", logp,
             "--audio-device", "USB Audio Device"]
    sh = _remote_shell(tse.remote_launch(br.Rig("ftx1f"), local, logp))
    words = shlex.split(sh[len(br.REMOTE_PATH):])
    # The station runs inside the remote tmux session (macOS gives an ssh-started process silence).
    i = words.index("new-window")
    assert "pgrep" not in sh
    assert words[i - 1] == "tmux" and words[i + 1:i + 4] == ["-d", "-t", "fractor"]
    assert words[i + 4] == f"/bin/zsh {logp}.launch.sh"
    # The launcher body: cd, exec env <switches> <station>, output to the remote .out.
    body = shlex.split(words[words.index("printf") + 2])
    assert body[:4] == ["echo", "$$", ">", f"{logp}.pid;"]
    assert body[4:7] == ["cd", "Dev/fractor-bench", "&&"] and body[7:9] == ["exec", "env"]
    envs = dict(w.split("=", 1) for w in body if "=" in w and not w.startswith("-"))
    assert envs["FRACTOR_ANTENNA_BAND"] == "dummy" and envs["FRACTOR_DUMP_ALL_RX"] == "1"
    assert "FRACTOR_PTT_PORT" not in envs and "FRACTOR_AUDIO_DEVICE" not in envs
    assert all(envs[k] for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"))
    j = body.index(".venv/bin/python")
    assert body[j:j + 11] == [".venv/bin/python", "-u", "scripts/stations/station_v0_03.py",
                              "--role", "responder", "--log", logp, "--audio-device",
                              "USB Audio Device", ">", f"{logp}.remote.out"]


def test_liveness_and_stop_use_the_recorded_pid_never_a_command_line_pattern(mods):
    """2026-10-02: a pattern on `--log <path>` also matched the watcher shell itself (its command
    line carries the launcher text), so the watcher never ended and a stop orphaned its `tail`,
    holding the ssh open. The station's PID, recorded by the launcher before it execs, is exact."""
    br, tse = mods
    logp = "/Users/user/fractor-bench-data/x/A_ftx1f_resp.jsonl"
    sh = _remote_shell(tse.remote_launch(br.Rig("ftx1f"), [tse.PY, tse.STATION, "--log", logp], logp))
    assert "pgrep" not in sh and "pkill" not in sh
    words = shlex.split(sh[len(br.REMOTE_PATH):])
    body = words[words.index("printf") + 2]
    assert body.startswith(f"echo $$ > {logp}.pid; ")     # the PID the exec'd station keeps
    assert f"kill -0 $(cat {logp}.pid" in sh and "trap 'kill $T" in sh


def test_keyed_capture_refuses_a_remote_rig(mods):
    br, _ = mods
    with pytest.raises(SystemExit, match="cannot drive a remote rig"):
        br.keyed_capture(br.Rig("ic7300"), br.Rig("ftx1f"), np.zeros(10))
