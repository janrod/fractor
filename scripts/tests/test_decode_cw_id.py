"""The CW-ID control finds our identifier at its known time, and not in noise alone.

The local-null rule (2026-09-27) is pinned against the failures that retired the first version,
each reproduced synthetically: a loud signal elsewhere in the capture (it read a +10.6 dB ID as
z 3), a capture with no unkeyed stretch (z nan), and a broadband burst that collapses the
off-tone null (z 37 on a real capture with nothing keyed). Real-capture numbers are in
`scripts/run_cw_id_validation.py` and `docs/bench_results/cw_id_local_null_2026-09-27.md`.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from scipy.signal import hilbert

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import decode_cw_id as d  # noqa: E402
from radio.station_id import render_cw  # noqa: E402

FS = 12000.0
T0 = datetime(2026, 9, 27, 1, 0, 0, tzinfo=timezone.utc)
WAV = Path(T0.strftime("%Y%m%dT%H%M%SZ") + "_21130000_iq.wav")   # t0 comes from the name
SID = {"text": "DE JA1CALL", "wpm": 20.0, "tone_hz": 1500.0}


def _stat(env, tmpl):
    t = (tmpl - tmpl.mean()) / tmpl.std()
    return np.correlate(env - env.mean(), t, mode="valid") / tmpl.size


def test_the_id_is_found_at_its_time_and_the_null_is_quiet():
    fs, rng = 12000.0, np.random.default_rng(7)
    cw = render_cw("DE JA1CALL", fs, tone_hz=1500.0)         # the real audio the rig keys
    iq = np.zeros(int(40 * fs), complex)
    k0 = int(20 * fs)
    iq[k0:k0 + cw.size] = cw                                   # USB: +1500 Hz in the IQ
    iq += (rng.standard_normal(iq.size) + 1j * rng.standard_normal(iq.size)) * 0.3
    env = d._envelope(iq, fs, 1500.0)
    tmpl = d._template("DE JA1CALL", 20.0)
    c = _stat(env, tmpl)
    lag = int(np.argmax(c))
    assert abs(lag / d.ENV_FS - 20.0) < 0.1
    null = _stat(env[: int(15 * d.ENV_FS)], tmpl)
    assert (c[lag] - null.mean()) / null.std() > 5
    assert d._morse_read(env[lag:lag + tmpl.size], 20.0).replace(" ", "") == "DEJA1CALL"


# --------------------------------------------------------------------------------------- #
# The local-null rule, end to end through `detect`.
# --------------------------------------------------------------------------------------- #
def _capture(seconds, rng, ids=(), snr_db=6.0, shift_s=0.0):
    """Complex noise at unit power per sample, plus analytic IDs at +1500 Hz whose tone power
    is ``snr_db`` over the noise in 100 Hz. ``ids``: seconds after T0 the manifest says each was
    keyed; ``shift_s`` moves the real ID off that (a wrong manifest / clock)."""
    iq = (rng.standard_normal(int(seconds * FS)) + 1j * rng.standard_normal(int(seconds * FS)))
    iq /= np.sqrt(2.0)
    cw = hilbert(render_cw(SID["text"], FS, SID["tone_hz"], SID["wpm"]))
    amp = np.sqrt(10 ** (snr_db / 10) * 100.0 / FS)
    for t in ids:
        a = int((t + shift_s) * FS)
        iq[a:a + cw.size] += amp * cw
    return iq


def _sid(ids):
    return dict(SID, keyed=[{"position": p, "utc_key_on": (T0 + timedelta(seconds=t)).isoformat()}
                            for p, t in zip(("open", "close"), ids)])


def test_a_clear_id_is_heard_at_the_manifest_time():
    rng = np.random.default_rng(1)
    res = d.detect(WAV, _sid((20.0, 60.0)), (_capture(90, rng, (20.0, 60.0)), FS))
    assert [c["verdict"] for c in res["ids"]] == ["heard", "heard"]
    assert all(abs(c["offset_s"]) < 0.05 for c in res["ids"])
    assert res["receiver"]["verdict"] == "heard" and res["receiver"]["n_ids"] == 2


def test_noise_alone_reads_not_heard():
    """The verdict the first version could not be trusted to give."""
    for seed in range(6):
        res = d.detect(WAV, _sid((20.0, 60.0)), (_capture(90, np.random.default_rng(100 + seed)), FS))
        assert res["receiver"]["verdict"] == "not heard", seed


def test_a_loud_signal_elsewhere_does_not_hide_the_id():
    """The +10.6 dB Philippines ID read z 3 because covariance scales with power and a loud
    stretch elsewhere in the capture fed the null. Pearson r against an off-tone null at the
    same time is untouched by it."""
    rng = np.random.default_rng(2)
    iq = _capture(90, rng, (20.0, 60.0), snr_db=3.0)
    iq[int(35 * FS):int(50 * FS)] *= 30.0                       # +30 dB, far from both IDs
    res = d.detect(WAV, _sid((20.0, 60.0)), (iq, FS))
    assert res["receiver"]["verdict"] == "heard"


def test_a_capture_keyed_end_to_end_still_gets_a_verdict():
    """No unkeyed stretch at all (the z-nan case): the off-tone null always exists."""
    rng = np.random.default_rng(3)
    t = np.arange(int(30 * FS)) / FS
    iq = _capture(30, rng, (10.0,))
    for f in (600.0, 900.0, 2100.0, 2600.0):                    # data-like tones everywhere else
        iq += 3.0 * np.exp(2j * np.pi * f * t)
    res = d.detect(WAV, _sid((10.0,)), (iq, FS))
    assert res["receiver"]["verdict"] == "heard"


def test_a_broadband_burst_is_not_an_id():
    """Real capture, nothing keyed (taiwan 2026-09-27 08:04, 9-15 s): a burst dominating every
    bin collapsed the null's MAD to 0.003 and read z 37 at r 0.14. The MAD floor and the r
    floor must keep that out of "heard"."""
    rng = np.random.default_rng(4)
    iq = _capture(90, rng)
    burst = np.zeros(iq.size)
    a, b = int(19 * FS), int(26 * FS)
    burst[a:b] = 30.0 * np.abs(np.sin(np.linspace(0, 3 * np.pi, b - a)))
    iq = iq * (1.0 + burst)
    res = d.detect(WAV, _sid((20.0,)), (iq, FS))
    assert res["receiver"]["verdict"] != "heard"


def test_an_id_outside_the_timing_window_is_not_credited():
    """The timing sanity check: the same ID 3 s from where the manifest says it was keyed is
    not this ID. The old ±6 s search credited detections 2-5 s off on real captures."""
    rng = np.random.default_rng(5)
    res = d.detect(WAV, _sid((20.0, 60.0)), (_capture(90, rng, (20.0, 60.0), shift_s=3.0), FS))
    assert res["receiver"]["verdict"] != "heard"


def test_two_weak_ids_at_one_offset_add_up():
    """A receiver's IDs share one recording clock: two IDs too weak alone, at one common
    offset, are heard jointly. Sweep a few seeds so this is not one lucky draw."""
    joint_heard, single_heard, n = 0, 0, 12
    for seed in range(n):
        res = d.detect(WAV, _sid((20.0, 60.0)),
                       (_capture(90, np.random.default_rng(200 + seed), (20.0, 60.0),
                                 snr_db=-2.0), FS))
        joint_heard += res["receiver"]["verdict"] == "heard"
        single_heard += sum(c["verdict"] == "heard" for c in res["ids"])
    # Measured over 20 seeds at -2 dB/100 Hz: joint 17/20, single IDs 26/40.
    assert joint_heard / n > single_heard / (2 * n)
    assert joint_heard >= 8


def test_no_id_inside_the_capture_is_not_covered_not_not_heard():
    rng = np.random.default_rng(6)
    res = d.detect(WAV, _sid((200.0,)), (_capture(90, rng), FS))
    assert res["receiver"]["verdict"] == "not covered"
    assert res["ids"][0]["status"] == "outside the recording"
