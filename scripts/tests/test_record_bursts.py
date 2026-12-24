"""Block J recorder (`scripts/bench/two_station_bench/record_bursts.py`) -- no hardware.

The instrument's value is entirely in what it saves, so the tests pin the three things a morning on the
bench cannot re-check: every burst it would key decodes back bit-exact and has the length the research
table says it has; the save path writes the named files and a sidecar with the stated drive scaling; and it
refuses to key when a rig already reads keyed. Radios are faked by monkeypatching the module's `Rig`,
`keyed_capture` and `ready` -- nothing here opens a serial port or an audio device.
"""
from __future__ import annotations
import importlib.util, json, os, sys
import numpy as np
import pytest

BENCH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "scripts", "bench", "two_station_bench")


@pytest.fixture(scope="module")
def rb():
    sys.path.insert(0, BENCH)
    spec = importlib.util.spec_from_file_location("record_bursts", os.path.join(BENCH, "record_bursts.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeRig:
    def __init__(self, name, keyed=False):
        self.name, self._keyed, self.ptt_calls = name, keyed, []

    def keyed(self):
        return self._keyed

    def ptt(self, on):
        self.ptt_calls.append(on); self._keyed = bool(on)

    def unkey_verified(self):
        self._keyed = False
        return True

    def assert_power_safe(self):
        pass

    def q(self, *a):
        return {"f": "28580000", "m": "PKTUSB", "t": "1" if self._keyed else "0"}.get(a[0], "0")

    def codec(self):
        return 0, 1, 1, 2

    def power_w(self):
        return 5.0


def _capture_passthrough(calls, rng=np.random.default_rng(7)):
    def cap(tx, rx, sig, pad_s=6.0, pre_s=1.8, airspy_path=None):
        calls.append(np.array(sig, float))
        x = np.concatenate([np.zeros(int(pre_s * 48000)), np.asarray(sig, float), np.zeros(int(1.0 * 48000))])
        return x + 1e-4 * rng.standard_normal(x.size), None
    return cap


CASES = [(3, 1), (13, 2), (0, 5)]


@pytest.mark.parametrize("rung,n", CASES)
def test_burst_decodes_bit_exact_and_length_matches_model(rb, rung, n):
    from arq.phy import RungLink
    bits, sig, geo = rb.build(rung, n, 0, 0, None, 0.3, 11)
    assert bits.shape == (n, RungLink(rung).k)
    # independent frames: no two payload rows equal
    assert len({row.tobytes() for row in bits}) == n
    # emitted vs model within one symbol per frame (the model is preamble + n x period + RRC tail)
    # In SAMPLES: the tolerance is one symbol per frame and at 2000 baud the discrepancy is
    # EXACTLY one symbol, so the seconds form decided its own boundary by rounding error.
    assert abs(geo["emitted_samples"] - round(geo["model_samples"])) <= n * round(
        geo["symbol_s"] * geo["fs"])
    assert np.max(np.abs(sig)) == pytest.approx(0.3, rel=1e-6)
    # clean signal back through the shipped receiver: every frame heard and bit-exact
    res, _ = RungLink(rung).receive_burst(np.asarray(sig, float), n, fs=48000)
    assert len(res) == n
    for r, b in zip(res, bits):
        assert r.bits is not None and np.array_equal(np.asarray(r.bits, int), b.astype(int))
    # ...and the recorder's own live decode (station T/2, 12 taps) agrees
    v, _ = rb.decode_frames(np.concatenate([np.zeros(48000), sig, np.zeros(48000)]), rung, bits, 12)
    assert v == ["OK"] * n


def test_gaps_match_research_table(rb):
    anchor = rb.build(3, 1, 0, 0, None, 0.3, 0)[2]["emitted_s"]
    assert anchor == pytest.approx(rb.RESEARCH_ANCHOR_S, abs=5e-5)
    for (r, n), ref_ms in rb.RESEARCH_GAPS_MS.items():
        gap_ms = (rb.build(r, n, 0, 0, None, 0.3, 0)[2]["emitted_s"] - anchor) * 1e3
        assert gap_ms == pytest.approx(ref_ms, abs=0.1)


def test_robust_rung_multi_frame_refused(rb):
    with pytest.raises(SystemExit):
        rb.build(4, 2, 0, 0, None, 0.3, 0)


def test_dry_never_keys_or_writes(rb, monkeypatch, tmp_path):
    def boom(*a, **k):
        raise AssertionError("DRY touched hardware")
    monkeypatch.setattr(rb, "keyed_capture", boom)
    monkeypatch.setattr(rb, "ready", boom)
    monkeypatch.setattr(rb, "Rig", lambda name: FakeRig(name))
    out = tmp_path / "dry"
    rc = rb.main({"TX": "ftx1f", "RX": "ic7300", "CASES": "3x1,13x2", "N_TRIALS": "1",
                  "DRIVE_STEPS_DB": "0,-3", "OUTDIR": str(out), "DRY_DECODE": "0"})
    assert rc == 0
    assert not out.exists()


def test_live_save_path_sidecar_and_drive_scaling(rb, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(rb, "keyed_capture", _capture_passthrough(calls))
    monkeypatch.setattr(rb, "ready", lambda tx, rx: True)
    monkeypatch.setattr(rb, "Rig", lambda name: FakeRig(name))
    out = tmp_path / "live"
    rc = rb.main({"TX": "ftx1f", "RX": "ic7300", "CASES": "3x1,13x2", "N_TRIALS": "1", "PEAK": "0.2",
                  "DRIVE_STEPS_DB": "0,-6", "SEED": "3", "OUTDIR": str(out), "DRY": "0"})
    assert rc == 0
    assert len(calls) == 4                      # 2 steps x 2 cases x 1 trial, every step decodes
    # order: step 0 (r3x1, r13x2), step -6 (r3x1, r13x2). Peak and the stated dB, numerically.
    assert np.max(np.abs(calls[0])) == pytest.approx(0.2, rel=1e-6)
    ratio_db = 20 * np.log10(np.max(np.abs(calls[2])) / np.max(np.abs(calls[0])))
    assert ratio_db == pytest.approx(-6.0, abs=1e-4)
    # same burst shape, only scaled: a -6 dB step is a pure gain of 10**(-6/20)
    np.testing.assert_allclose(calls[3], calls[1] * 10 ** (-6 / 20), rtol=1e-5, atol=1e-7)
    for nm, (r, n) in {"bj_r3_n1_t0_d0": (3, 1), "bj_r13_n2_t0_d-6": (13, 2)}.items():
        for suffix in ("_rx.npy", "_bits.npy", ".json"):
            assert (out / (nm + suffix)).exists(), nm + suffix
        side = json.loads((out / (nm + ".json")).read_text())
        assert (side["rung"], side["n_frames"], side["trial"]) == (r, n, 0)
        assert side["tx"] == "ftx1f" and side["rx"] == "ic7300" and side["sample_rate"] == 48000
        assert side["drive_step_db"] == (0.0 if nm.endswith("d0") else -6.0)
        for key in ("emitted_samples", "emitted_s", "model_s", "t_start_utc", "t_end_utc", "code", "capture",
                    "airspy_iq", "peak"):
            assert key in side
        assert side["capture"]["pre_s"] == 1.8 and side["capture"]["pad_s"] == 6.0
        assert side["decode"]["frames"] == ["OK"] * n
        assert np.load(out / (nm + "_bits.npy")).shape[0] == n
    # refuses to overwrite what it just recorded
    with pytest.raises(SystemExit):
        rb.main({"TX": "ftx1f", "RX": "ic7300", "CASES": "3x1", "N_TRIALS": "1", "PEAK": "0.2",
                 "DRIVE_STEPS_DB": "0", "SEED": "3", "OUTDIR": str(out), "DRY": "0"})


def test_sweep_stops_after_first_step_with_no_decode(rb, monkeypatch, tmp_path):
    calls = []

    def noise(tx, rx, sig, pad_s=6.0, pre_s=1.8, airspy_path=None):
        calls.append(sig)
        return 1e-2 * np.random.default_rng(len(calls)).standard_normal(int((sig.size / 48000 + 2) * 48000)), None
    monkeypatch.setattr(rb, "keyed_capture", noise)
    monkeypatch.setattr(rb, "ready", lambda tx, rx: True)
    monkeypatch.setattr(rb, "Rig", lambda name: FakeRig(name))
    rb.main({"TX": "ftx1f", "RX": "ic7300", "CASES": "3x1", "N_TRIALS": "2", "PEAK": "0.2",
             "DRIVE_STEPS_DB": "0,-3,-6", "OUTDIR": str(tmp_path / "sw"), "DRY": "0"})
    assert len(calls) == 2                      # step 0 only: both trials failed, sweep stopped


@pytest.mark.parametrize("who", ["TX", "RX"])
def test_refuses_when_a_rig_is_already_keyed_at_readiness(rb, monkeypatch, tmp_path, who):
    calls = []
    monkeypatch.setattr(rb, "keyed_capture", _capture_passthrough(calls))
    rigs = {"ftx1f": FakeRig("ftx1f", keyed=(who == "TX")), "ic7300": FakeRig("ic7300", keyed=(who == "RX"))}
    monkeypatch.setattr(rb, "Rig", lambda name: rigs[name])
    # the REAL run_direction.ready, over fake rigs
    with pytest.raises(SystemExit):
        rb.main({"TX": "ftx1f", "RX": "ic7300", "CASES": "3x1", "N_TRIALS": "1",
                 "OUTDIR": str(tmp_path / "k"), "DRY": "0"})
    assert calls == []


def test_refuses_when_a_rig_reads_keyed_before_a_key_down(rb, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(rb, "keyed_capture", _capture_passthrough(calls))
    monkeypatch.setattr(rb, "ready", lambda tx, rx: True)     # readiness passed; RX keys up afterwards
    rigs = {"ftx1f": FakeRig("ftx1f"), "ic7300": FakeRig("ic7300", keyed=True)}
    monkeypatch.setattr(rb, "Rig", lambda name: rigs[name])
    with pytest.raises(SystemExit):
        rb.main({"TX": "ftx1f", "RX": "ic7300", "CASES": "3x1", "N_TRIALS": "1",
                 "OUTDIR": str(tmp_path / "k2"), "DRY": "0"})
    assert calls == []
    assert rigs["ic7300"].keyed() is False            # the exit path dropped PTT
