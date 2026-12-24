"""`scripts/redecode_coherent_captures.py` — the instrument behind the real-HF leg of
`docs/bench_results/adaptive_alignment_2026-09-27.md`.

What is pinned, with no radio: the gate arm is the bare `RungLink(rung)` that wrote
`decodes.json`; both scripts slice the SAME samples (`block_audio` is shared, so a
"reproduces decodes.json" check compares receivers and not slicings); every frame of a
burst is scored against its own slot's payload with the lead it was decoded at; a slot the
burst receiver skips is reported as skipped rather than mis-assigned the next slot's lead;
and the per-frame hook leaves the link as it found it.

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest scripts/tests/test_redecode_coherent_captures.py
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arq.phy import RungLink  # noqa: E402
from scripts import decode_sounding_session as dss  # noqa: E402
from scripts import redecode_coherent_captures as rcc  # noqa: E402
from scripts.tests.test_extract_sounding_channel import (  # noqa: E402
    make_recording,
    write_kiwi_iq_wav,
)

RUNG = 3
REPEATS = 3
LEAD_S = 7.0        # > GUARD_S, so the keyed window sits inside the recording


def _session(tmp_path, *, repeats=REPEATS, lag_symbols=0, snr_db=28.0):
    """A synthetic sounding session: manifest + one receiver's capture, decodes.json
    written by the SAME script that wrote the corpus's."""
    rec, block = make_recording(RUNG, repeats, lead_s=LEAD_S, lag_symbols=lag_symbols,
                                snr_db=snr_db)
    link = RungLink(RUNG)
    airtime = link.transmit_burst([np.zeros(link.k, dtype=int)] * repeats).size / link.fs
    session = tmp_path / "20260920T000000Z"
    (session / "tokyo").mkdir(parents=True)
    write_kiwi_iq_wav(session / "tokyo" / "20260920T000000Z_cap_iq.wav", rec, 12000.0)
    block = {**block, "utc_key_on": "2026-09-20T00:00:07.000+00:00",
             "airtime_s": round(airtime, 3), "watts_mean": 50.0}
    (session / "manifest.json").write_text(json.dumps({
        "utc_start": "2026-09-20T00:00:00.000+00:00", "freq_hz": 21080000.0,
        "index_version": 5, "transmitted": True, "blocks": [block],
    }))
    record = dss.decode_session(session)
    (session / "decodes.json").write_text(json.dumps(record))
    return session, record


def test_is_coherent_block_names_the_burst_family_only():
    assert rcc.is_coherent_block({"rung": 3}) and rcc.is_coherent_block({"rung": "0"})
    assert not rcc.is_coherent_block({"rung": 4})          # crawl: one frame per key-down
    assert not rcc.is_coherent_block({"rung": "mid-200-m8"})  # a swept arm key
    assert not rcc.is_coherent_block({"rung": 1}) and not rcc.is_coherent_block({"rung": "1"})  # deleted: reserved


def test_the_gate_arm_is_the_legacy_receiver_and_the_arms_are_receiver_only():
    """`shipped` is the receiver that wrote every decodes.json up to 2026-09-27 -- the causal
    fit on the legacy energy gate -- spelled out because the bare `RungLink` moved on that
    date (owner gate: fallback alignment on), again on 2026-09-28 (the peak-relative energy
    gate landed) and again the same day (owner gate 11: the `opt3` front end); `current` is
    the bare rung, which since gate 11 is opt3, and `pre_opt3` the bare rung before it."""
    from arq.phy import RX_BEFORE_OPT3
    assert rcc.ARMS[rcc.GATE_ARM] == {"tap_lead_max": 0, "acq_gate": "legacy", **RX_BEFORE_OPT3}
    assert rcc.ARMS["current"] == {} and rcc.STAMP_TO_ARM[dss.RECEIVER_ARM] == "current"
    assert dss.RECEIVER_ARM == "shipped@2026-09-28-opt3"
    assert rcc.STAMP_TO_ARM[None] == rcc.GATE_ARM
    # The 2026-09-27 stamp (fallback alignment on the legacy gate) still maps to an arm that
    # names that receiver exactly, so those decodes.json stay reproducible after the gate flip;
    # likewise the 2026-09-28 stamp (peak gate, before owner gate 11's opt3) maps to `pre_opt3`.
    assert rcc.STAMP_TO_ARM["shipped@2026-09-27"] == "fallback"
    assert rcc.STAMP_TO_ARM["shipped@2026-09-28"] == "pre_opt3"
    assert rcc.ARMS["pre_opt3"] == RX_BEFORE_OPT3
    fb = rcc._link(RUNG, "fallback").ota
    assert fb.turbo.cfg.tap_lead_max == 4 and fb.turbo.cfg.tap_lead_fallback and fb.cfg.acq_gate == "legacy"
    assert not fb.turbo.cfg.tap_lead_fallback_all and fb.cfg.fine_timing_ref == "preamble"
    cur = rcc._link(RUNG, "current").ota
    assert cur.turbo.cfg.tap_lead_max == 4 and cur.cfg.acq_gate == "peak"
    assert cur.turbo.cfg.tap_lead_fallback_all and cur.cfg.fine_timing_ref == "known"
    pre = rcc._link(RUNG, "pre_opt3").ota
    assert pre.turbo.cfg == rcc._link(RUNG, "peak").ota.turbo.cfg and pre.cfg == rcc._link(RUNG, "peak").ota.cfg
    assert not pre.turbo.cfg.tap_lead_fallback_all and pre.cfg.fine_timing_ref == "preamble"
    # Every arm measured before gate 11 names the pre-opt3 front end explicitly.
    for arm, kw in rcc.ARMS.items():
        if arm not in ("current", "t2_current", "t2_12_current"):
            assert kw.get("fine_timing_ref") == "preamble" and kw.get("tap_lead_fallback_all") is False, arm
    leg = rcc._link(RUNG, "shipped").ota
    assert leg.turbo.cfg.tap_lead_max == 0 and leg.cfg.acq_gate == "legacy"
    assert rcc._link(RUNG, "peak").ota.cfg.acq_gate == "peak"
    assert rcc._link(RUNG, "peak_cs").ota.cfg.acq_gate == "cs"
    ref = rcc._link(RUNG, "shipped")
    msg = np.zeros(ref.k, dtype=int)
    tx = ref.transmit_burst([msg])
    for arm in rcc.ARM_ORDER:
        assert np.array_equal(tx, rcc._link(RUNG, arm).transmit_burst([msg])), arm
    assert rcc._link(RUNG, "t2_12").frac_spaced and rcc._link(RUNG, "t2_12").ota.turbo.cfg.n_taps == 12


def test_every_frame_of_a_clean_burst_is_scored_and_the_gate_agrees(tmp_path):
    session, record = _session(tmp_path)
    assert record["summary"]["blocks_decoded"] == 1            # decodes.json saw frame 0
    # decodes.json was just written by the CURRENT receiver, so that arm is the gate for this
    # session and must be among the arms; a corpus session without the stamp gates on `shipped`.
    with pytest.raises(SystemExit, match="written by the 'current' receiver"):
        rcc.collect_units(tmp_path, None, ("shipped", "select"))
    arms = ("shipped", "select", "t2_12_fallback", "current")
    units = rcc.collect_units(tmp_path, None, arms)
    assert len(units) == 1 and units[0][5] == "current"
    row = rcc._unit(units[0])
    assert row["gate_arm"] == "current"
    b = row["blocks"][0]
    assert b["status"] == "attempted" and b["recorded_bit_exact"] is True
    for arm in arms:
        fr = b["arms"][arm]["frames"]
        assert [f["i"] for f in fr] == list(range(REPEATS))
        assert all(f["ok"] and f["any"] == f["i"] for f in fr), arm
        assert all(f["lead"] is not None for f in fr), arm
    g = rcc.gate([row])
    assert g == {"attempted": 1, "agree": 1, "mismatches": []}
    s = rcc.summarise([row], arms)
    assert s["totals"]["select"]["decoded"] == REPEATS and s["one_way"] == []
    # An unstamped decodes.json (the corpus before 2026-09-27) gates on the legacy arm.
    rec = json.loads((session / "decodes.json").read_text()); rec.pop("receiver_arm")
    (session / "decodes.json").write_text(json.dumps(rec))
    units = rcc.collect_units(tmp_path, None, ("shipped",))
    assert units[0][5] == "shipped"


def test_a_slot_the_receiver_skips_is_reported_skipped_not_given_the_next_lead():
    """Truncate the audio so the last slot runs past the recording: it must come back as
    skipped, and the leads recorded must line up with the slots that were demodulated."""
    link = rcc._link(RUNG, "select")
    msgs = [np.random.default_rng(i).integers(0, 2, link.k) for i in range(REPEATS)]
    audio = np.asarray(link.transmit_burst(msgs), dtype=np.float32)
    one = link.transmit_burst(msgs[:1]).size
    cut = audio[: audio.size - one // 2]        # the last frame is half there
    out = rcc.decode_burst(link, cut, msgs)
    assert out["frames"][-1]["skipped"] and out["frames"][-1]["lead"] is None
    assert all(not f["skipped"] and f["ok"] for f in out["frames"][:-1])
    # the hook is gone again
    assert "demodulate" not in link.ota.turbo.__dict__
    t2 = rcc._link(RUNG, "t2_select")
    rcc.decode_burst(t2, audio, msgs)
    assert "_demodulate_fs" not in t2.ota.__dict__


def test_a_block_decodes_json_did_not_attempt_is_skipped_the_same_way(tmp_path):
    session, record = _session(tmp_path)
    # Rewrite decodes.json as if the capture had not covered the window.
    record["receivers"][0]["blocks"][0]["status"] = dss.STATUS_TRUNCATED
    record["receivers"][0]["blocks"][0]["bit_exact"] = False
    (session / "decodes.json").write_text(json.dumps(record))
    units = rcc.collect_units(tmp_path, None, ("shipped", "current"))
    row = rcc._unit(units[0])
    assert row["blocks"][0]["status"] == "skipped_not_attempted_in_decodes_json"
    assert rcc.gate([row])["attempted"] == 0


def test_the_first_arm_must_be_the_gate(tmp_path):
    with pytest.raises(SystemExit):
        rcc.main(["--root", str(tmp_path), "--arms", "select,shipped"])


def test_the_script_and_its_grader_run_end_to_end_on_a_session_directory(tmp_path, capsys):
    """`main` writes the JSON the grader reads; the grader's pairings come from per-frame
    outcomes, so a clean burst decoded by every arm pairs 0/0 everywhere."""
    from scripts import analyze_redecode_coherent_captures as grader
    _session(tmp_path)
    out = tmp_path / "redecode.json"
    assert rcc.main(["--root", str(tmp_path), "--arms", "shipped,select,t2,t2_select,current",
                     "--out", str(out)]) == 0
    written = json.loads(out.read_text())
    assert written["evidence_class"] == "real-HF"
    assert written["gate"] == {"attempted": 1, "agree": 1, "mismatches": []}
    assert grader.main(["--json", str(out)]) == 0
    text = capsys.readouterr().out
    assert "| select | shipped | 0 | 0 | 1 |" in text
    assert "| t2_select | t2 | 0 | 0 | 1 |" in text
