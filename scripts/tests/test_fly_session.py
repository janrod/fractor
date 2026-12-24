"""`fly_session.py`: the receiver reaper against fakes, and the one command it may key through.

Nothing here opens a rig or starts a process: the reaper's effects (capture size, liveness,
kill, sleep) are injected, which is the point of the design — the logic that decides to kill a
recorder is tested without any recorder existing.
"""
from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import fly_session as fs  # noqa: E402


class FakeRecorders:
    """Scripted recorders: ``sizes[label]`` is the capture size at each poll, ``exits[label]``
    the poll index at which the process exits on its own (None = never)."""

    def __init__(self, sizes, exits):
        self.sizes, self.exits = sizes, exits
        self.poll = 0
        self.killed: list[str] = []

    def size_of(self, p: Path) -> int:
        seq = self.sizes[p.name]
        return seq[min(self.poll, len(seq) - 1)]

    def alive(self, p: Path) -> bool:
        e = self.exits.get(p.name)
        return p.name not in self.killed and (e is None or self.poll < e)

    def kill(self, p: Path) -> None:
        self.killed.append(p.name)

    def sleep(self, _s: float) -> None:
        self.poll += 1


def _settle(rec, labels, **kw):
    slots = [fs.Slot(l, Path("/nonexistent") / l) for l in labels]
    return {s.label: s for s in fs.settle_recorders(
        slots, size_of=rec.size_of, alive=rec.alive, kill=rec.kill, sleep=rec.sleep,
        log=lambda _m: None, **kw)}


def test_a_recorder_hung_at_zero_bytes_is_killed():
    rec = FakeRecorders({"hung": [0, 0, 0]}, {"hung": None})
    out = _settle(rec, ["hung"])
    assert out["hung"].outcome == "hung" and rec.killed == ["hung"]


def test_a_recorder_that_stops_growing_is_killed():
    rec = FakeRecorders({"stall": [5_000_000, 6_000_000, 6_000_000]}, {"stall": None})
    out = _settle(rec, ["stall"])
    assert out["stall"].outcome == "stalled" and rec.killed == ["stall"]
    assert out["stall"].history == [5_000_000, 6_000_000, 6_000_000]


def test_a_recorder_that_finishes_is_left_alone():
    rec = FakeRecorders({"ok": [1_000_000, 2_000_000, 2_500_000]}, {"ok": 2})
    out = _settle(rec, ["ok"])
    assert out["ok"].outcome == "finished" and rec.killed == []


def test_a_growing_recorder_is_waited_for_not_killed():
    """The harness's recorders run to --tlimit: growing is legitimate, and must not be cut."""
    sizes = [i * 1_000_000 for i in range(1, 8)]
    rec = FakeRecorders({"slow": sizes}, {"slow": 6})
    out = _settle(rec, ["slow"])
    assert out["slow"].outcome == "finished" and rec.killed == []
    assert rec.poll == 6


def test_a_mixed_roster_is_sorted_out_in_one_pass():
    rec = FakeRecorders(
        {"ok": [1, 2, 3, 4], "hung": [0], "stall": [9, 9], "late": [1, 2, 3, 4, 5]},
        {"ok": 3, "hung": None, "stall": None, "late": 4})
    out = _settle(rec, ["ok", "hung", "stall", "late"])
    assert {k: v.outcome for k, v in out.items()} == {
        "ok": "finished", "hung": "hung", "stall": "stalled", "late": "finished"}
    assert sorted(rec.killed) == ["hung", "stall"]


def test_a_recorder_growing_forever_is_cut_at_the_timeout():
    rec = FakeRecorders({"forever": list(range(1, 1000))}, {"forever": None})
    out = _settle(rec, ["forever"], stall_s=20.0, max_wait_s=100.0)
    assert out["forever"].outcome == "timeout" and rec.killed == ["forever"]
    assert rec.poll == 5


def test_a_header_only_capture_counts_as_nothing(tmp_path):
    d = tmp_path / "rx"
    d.mkdir()
    (d / "kiwi_noname.txt").write_text("x" * 500)            # not audio
    (d / "20260927T000000Z_21130000_iq.wav").write_bytes(b"R" * 44)
    assert fs.capture_bytes(d) == 0
    (d / "20260927T000000Z_21130000_iq.wav").write_bytes(b"R" * 50_000)
    assert fs.capture_bytes(d) == 50_000


def test_the_close_id_mark_is_what_starts_the_reaper():
    lines = ["  [ID] open     CW 'DE JA1CALL'\n", "  block 1/2 rung 4\n",
             "  [ID] close    CW 'DE JA1CALL'\n", "never read\n"]
    it = iter(lines)
    assert fs.wait_for_mark(it) is True
    assert next(it) == "never read\n"                         # stopped right at the mark
    assert fs.wait_for_mark(iter(["REFUSED (antenna interlock):\n"])) is False


# --------------------------------------------------------------------------------------- #
# The only thing that can key is the unchanged harness.
# --------------------------------------------------------------------------------------- #
def test_the_harness_command_is_the_harness_with_the_flights_arguments():
    a = fs.parse_args(["p11", "--rungs", "16,16-L48", "--repeats", "4", "--freq-hz", "21130000",
                       "--i-have-the-owner-gate", "--", "--drive-as-rf-power"])
    cmd = fs.harness_command(a, Path("/x/20260927T000000Z_15m_p11"))
    assert cmd[2] == str(fs.HARNESS) and fs.HARNESS.name == "run_active_sounding.py"
    for flag, val in (("--rungs", "16,16-L48"), ("--repeats", "4"), ("--freq-hz", "21130000"),
                      ("--tx-peak", "0.066"), ("--out-dir", "/x/20260927T000000Z_15m_p11")):
        assert cmd[cmd.index(flag) + 1] == val
    assert "--i-have-the-owner-gate" in cmd and cmd[-1] == "--drive-as-rf-power"


def test_the_owner_gate_is_passed_through_never_implied():
    a = fs.parse_args(["t", "--rungs", "16", "--freq-hz", "21130000"])
    assert "--i-have-the-owner-gate" not in fs.harness_command(a, Path("/x"))


def test_a_dial_is_required():
    with pytest.raises(SystemExit):
        fs.parse_args(["t", "--rungs", "16"])


def test_the_flight_runner_imports_nothing_that_can_key():
    """No rig, PTT or band-plan import: keying stays inside the harness's interlocked path."""
    tree = ast.parse(Path(fs.__file__).read_text())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {n.name for n in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module)
    assert not any(m.split(".")[0] in ("radio", "modem", "arq", "sounddevice", "serial")
                   for m in mods), mods


def test_a_dry_run_prints_and_starts_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(fs.subprocess, "Popen",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("started")))
    rc = fs.main(["t", "--rungs", "16", "--freq-hz", "21130000", "--dry-run",
                  "--out-root", str(tmp_path)])
    assert rc == 0 and "run_active_sounding.py" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("argv, band", [
    (["--freq-hz", "14105000"], "20m"),
    (["--freq-hz", "7053500"], "40m"),
    (["--freq-hz", "21090000"], "15m"),
    (["--freq-hz", "14105000", "--band", "x"], "x"),
    (["--freq-hz", "3500000"], "hf"),
])
def test_the_session_directory_names_the_band_flown(argv, band):
    """It said 15m for every flight, whatever band was keyed (a 20 m dry run, 2026-11-07)."""
    assert fs.band_label(fs.parse_args(["t", "--rungs", "4", *argv])) == band


def test_the_rungs_fly_in_the_order_typed_unless_asked_otherwise(tmp_path):
    """A control rung first, middle and last is the plan; the harness sorts without --keep-order (2026-11-07)."""
    a = fs.parse_args(["t", "--rungs", "4,14,5,4", "--freq-hz", "14118000"])
    assert "--keep-order" in fs.harness_command(a, tmp_path)
    b = fs.parse_args(["t", "--rungs", "4,14,5,4", "--freq-hz", "14118000", "--no-keep-order"])
    assert "--keep-order" not in fs.harness_command(b, tmp_path)
