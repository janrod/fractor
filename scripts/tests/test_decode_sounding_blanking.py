"""The sounding decoder blanks other keyings out of a block's window (T-sd, 2026-10-09).

A block is decoded from its keyed span +-6 s (`GUARD_S`), which in a single-frame flight is wider
than the gap to the next block. The window then held a neighbour's identically-keyed frame and
the coherent receiver locked onto the truncated one: a rung-10 block on the bench AirSpy at
+57 dB failed until the neighbours were blanked (`docs/bench_results/sky_tests_2026-10-09.md`).
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import decode_sounding_session as dss  # noqa: E402

T0 = dt.datetime(2026, 10, 9, 0, 0, 0, tzinfo=dt.timezone.utc)


def _t(s: float) -> dt.datetime:
    return T0 + dt.timedelta(seconds=s)


def _block(on: float, off: float) -> dict:
    return {"utc_key_on": _t(on).isoformat(), "utc_key_off": _t(off).isoformat(),
            "airtime_s": off - on}


def test_keyings_reads_blocks_and_cw_ids():
    man = {"index_version": 5, "blocks": [_block(10, 13), _block(18, 21)],
           "station_id": {"keyed": [{"utc_key_on": _t(2).isoformat(),
                                     "utc_key_off": _t(7).isoformat()}]}}
    k = dss.keyings(man)
    assert (_t(2), _t(7)) in k and (_t(10), _t(13)) in k and (_t(18), _t(21)) in k


def test_neighbours_are_replaced_by_matched_noise_from_the_gap_midpoints_and_the_block_is_kept():
    fs = dss.WORK_FS
    blk = _block(10, 13)
    others = [(_t(2), _t(7)), (_t(10), _t(13)), (_t(18), _t(21))]
    lo = int(4 * fs)                                  # the window starts 6 s before key-on
    rng = np.random.default_rng(0)
    n = int(15 * fs)                                  # 4 s ... 19 s of the capture
    seg = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)   # unit noise
    t = (lo + np.arange(n)) / fs
    seg[(t < 8.5) | (t >= 15.5)] *= 30.0              # the neighbours: loud
    seg[(t >= 10) & (t <= 13)] += 5.0                 # the block itself
    out = dss.blank_other_keyings(seg, T0, lo, blk, others)
    # previous key-off 7 s, own key-on 10 s -> cut at 8.5 s; own off 13 s, next on 18 s -> 15.5 s
    keep = (t >= 8.5 + 1 / fs) & (t < 15.5 - 1 / fs)
    assert np.array_equal(out[keep], seg[keep]), "the block and its own gaps are untouched"
    filled = (t < 8.5 - 1 / fs) | (t >= 15.5 + 1 / fs)
    p = float(np.mean(np.abs(out[filled]) ** 2))
    assert 0.85 < p < 1.15, f"the fill matches the gap's noise power (1.0), got {p:.2f}"
    assert not np.any(out[filled] == 0), "noise, not silence: the receiver's N0 comes from the gap"
    assert np.array_equal(dss.blank_other_keyings(seg, T0, lo, blk, others), out), "reproducible"


def test_no_neighbours_means_no_blanking():
    seg = np.ones(1000, dtype=complex)
    out = dss.blank_other_keyings(seg, T0, 0, _block(1, 2), [(_t(1), _t(2))])
    assert np.array_equal(out, seg)


def test_decode_session_passes_the_neighbours(monkeypatch, tmp_path):
    """The session loop must hand every block the session's keyings, or the fix is dead code."""
    seen = []

    def fake_decode_block(iq, t0, block, others=None):
        seen.append(others)
        return {"rung": 3, "status": "no_decode", "bit_exact": False, "frames_decoded": [],
                "frames_total": 1, "snr4k_inburst_db": None, "drive": 1.0}

    import json
    man = {"blocks": [dict(_block(10, 13), rung=3, repeats=1, drive=1.0)]}
    (tmp_path / "manifest.json").write_text(json.dumps(man))
    rx = tmp_path / "rx"
    rx.mkdir()
    monkeypatch.setattr(dss, "capture_for", lambda s, n: "x.wav")
    monkeypatch.setattr(dss, "read_iq_wav", lambda p: (np.zeros(12000 * 30, complex), 12000.0))
    monkeypatch.setattr(dss, "resample_to_work_rate", lambda iq, fs: iq)
    monkeypatch.setattr(dss, "recording_start", lambda p: T0)
    monkeypatch.setattr(dss, "decode_block", fake_decode_block)
    try:
        dss.decode_session(tmp_path)
    except Exception:
        pass        # later stages need real rows; only the hand-off is under test
    assert seen and seen[0] == dss.keyings(man)


def test_the_interference_signature_counts_only_coherent_off_dial_high_metric_locks():
    """H-occ: calibrated on 2026-10-09 -- interfered flights 25-50% locked, clean ones 0-10%."""
    rows = [
        {"rung": 10, "status": "no_decode", "cfo_hz": 100.7, "acq_metric": 0.95},   # interferer
        {"rung": 10, "status": "no_decode", "cfo_hz": -4.0, "acq_metric": 0.03},    # ours, weak
        {"rung": 11, "status": "decoded", "cfo_hz": -3.9, "acq_metric": 0.37},       # ours
        {"rung": 3, "status": "no_decode", "cfo_hz": -3.5, "acq_metric": 1.07},     # strong, on dial
        {"rung": 8, "status": "no_decode", "cfo_hz": 90.0, "acq_metric": 0.98},    # robust: excluded
        {"rung": "6-m2", "status": "no_decode", "cfo_hz": 90.0, "acq_metric": 0.98},
    ]
    lock = dss.interference_lock(rows)
    assert lock == {"coherent": 4, "locked": 1, "frac": 0.25}
    assert lock["frac"] > dss.LOCK_WARN_FRAC


def test_the_block_keeps_every_frame_either_window_decodes(monkeypatch):
    """Blanked first; where that is incomplete, the unblanked window too, merged per FRAME, so
    blanking can never lose a frame today's receiver finds without it."""
    calls = []

    def once(iq, t0, block, others=None, passband=True):
        calls.append((others is not None, passband))
        if not passband:
            return {"status": "no_decode", "bit_exact": False, "frames_decoded": [],
                    "frames_total": 4}
        frames = [0, 2] if others is not None else [1, 2]
        return {"status": "decoded", "bit_exact": True, "frames_decoded": frames,
                "frames_total": 4}

    monkeypatch.setattr(dss, "_decode_block_once", once)
    row = dss.decode_block(None, T0, {}, others=[(_t(1), _t(2))])
    assert calls[:2] == [(True, True), (False, True)]
    assert row["frames_decoded"] == [0, 1, 2] and row["bit_exact"]
    assert row["window"] == "blanked+unblanked"

    def complete(iq, t0, block, others=None, passband=True):
        calls.append("c")
        return {"status": "decoded", "bit_exact": True, "frames_decoded": [0], "frames_total": 1}

    calls.clear()
    monkeypatch.setattr(dss, "_decode_block_once", complete)
    assert dss.decode_block(None, T0, {}, others=[(_t(1), _t(2))])["window"] == "blanked"
    assert calls == ["c"], "a complete blanked decode needs no second pass"


def test_the_wideband_window_only_adds_frames_the_passband_missed(monkeypatch):
    """T-sd (2026-10-11): the rig passband gained 37 frames on the 19 sessions of 2026-10-09 and
    flipped 3 marginal ones; the wideband windows run only while frames are missing, and a frame
    they find is kept, so the passband can never lose a frame. The reported fields come from the
    first window that decoded the most frames (the filtered one on a tie)."""
    def once(iq, t0, block, others=None, passband=True):
        frames = [0] if passband else [0, 1]
        return {"status": "decoded", "bit_exact": True, "frames_decoded": frames,
                "frames_total": 2, "snr4k_inburst_db": 1.0 if passband else 30.0}

    monkeypatch.setattr(dss, "_decode_block_once", once)
    row = dss.decode_block(None, T0, {}, others=[(_t(1), _t(2))])
    assert row["frames_decoded"] == [0, 1] and row["window"] == "blanked+blanked+wideband"
    assert row["snr4k_inburst_db"] == 30.0     # the wideband window decoded more frames

    def tie(iq, t0, block, others=None, passband=True):
        return {"status": "decoded", "bit_exact": True, "frames_decoded": [0], "frames_total": 2,
                "snr4k_inburst_db": 1.0 if passband else 30.0}

    monkeypatch.setattr(dss, "_decode_block_once", tie)
    assert dss.decode_block(None, T0, {}, others=[(_t(1), _t(2))])["snr4k_inburst_db"] == 1.0


def test_gap_occupancy_flags_broadband_bursts_in_the_gaps_and_ignores_our_own_keying():
    """H-occ2: calibrated on 2026-10-10 (sunrise SSB-like bursts 14-27% loud, daytime <= 4%)."""
    fs = int(dss.WORK_FS)
    rng = np.random.default_rng(1)
    n = 60 * fs
    noise = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    t = np.arange(n) / fs
    ours = (t >= 20) & (t < 30)                         # our own key-down: never counted
    quiet = noise.copy(); quiet[ours] *= 30.0
    busy = quiet.copy()
    burst = ((t % 10.0) < 2.5) & ~ours                  # ~25% of the gaps carry a loud signal
    busy[burst] *= 10.0
    others = [(_t(20), _t(30))]
    q = dss.gap_occupancy(quiet, T0, others)
    b = dss.gap_occupancy(busy, T0, others)
    assert not q["busy"] and q["loud_frac"] < 0.02
    assert b["busy"] and 0.15 < b["loud_frac"] < 0.35
