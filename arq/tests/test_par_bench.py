"""Tests for the par benchmark harness (WS0.4) — numerical, against defining statistics.

The par benchmark is the full-stack delivered-goodput instrument WS7 will read as the
program's definition of done. Its own correctness must be pinned before its numbers mean
anything, so these tests assert against **defining statistics** (a goodput bounded by the
ladder's raw top rate; an establishment probability of exactly 1.0 where the anchor BPSK rung
is comfortably decodable; a JSON record that round-trips), never a bare "it ran".

Two things every test respects (CLAUDE.md):

* **Operating point on every claim.** The goodput bound is stated at its point — (awgn4k,
  +16 dB@4k, cpu_factor 1.0, prose corpus) — because goodput here differs ~10x across the
  grid and a number without its point is the project's recurring error.
* **This baselines the DEFECTIVE T1 timing layer.** The asserted goodput is a small fraction
  of the raw rung rate BY DESIGN (the timing tax WS2 removes); the bound is therefore an
  *upper* bound (< the rung-0 raw rate), and the lower bound is only "> 0" (delivery limps
  through). A test that demanded near-incumbent goodput would be asserting the defect away.

Kept to the SMOKE config so the whole file runs in a couple of minutes on this box (BLAS
threads must be pinned by the runner; see the module header in the brief).
"""

from __future__ import annotations

import copy
import dataclasses
import inspect
import json
import os
import warnings

import numpy as np
import pytest

# The Watterson fixtures warn "Doppler spectrum under-resolved" on the short per-window
# captures the turn cadence produces — a 0.2 profile-realisation fidelity caveat, not a bug in
# what these tests assert. Silence it here so a real failure is not buried.
warnings.filterwarnings("ignore", message="Doppler spectrum under-resolved")

from arq.par_bench import (
    FULL,
    PI_CPU_FACTOR,
    RUNG0_RAW_BPS,
    SMOKE,
    DipRadioChannel,
    ProfileRadioChannel,
    SweepConfig,
    _dip_trajectory,
    cycle_vs_burst,
    dip_survival,
    establishment_vs_snr,
    estimate_full_runtime_ratio,
    goodput_vs_snr,
    paired_cycle_vs_burst,
    paired_goodput_vs_snr,
    paired_session,
    prose_payload,
    run_all,
    run_one_session,
    run_paired,
    wilson,
    SINGLETON_NOTE,
    _spread,
)


# --------------------------------------------------------------------------- #
# S2 in the smoke (owner gate 2026-09-27, docs/devlog.md "Owner gates taken 2026-09-27" item 6)
# --------------------------------------------------------------------------- #
#: Whether the smoke runs with C1 S2 disabled (`fade_fallback_after_silent_windows = 0`).
#: Owner gate 2026-09-27 (`docs/devlog.md` "Owner gates taken 2026-09-27" item 6): S2 OFF until
#: the time-bounded hold makes S2 sessions terminate -- with S2 on, the real-PHY smoke ran
#: > 30 min because a survivor's window budget stretched to 25 windows
#: (`docs/bench_results/s2_termination_2026-09-27.md`).
#:
#: Re-checked with the hold landed at T = 900 s, and S2 STAYS OFF here. The hold bounds a
#: non-terminating session at ~T + one window, but T = 900 s is the smoke's own
#: `max_virtual_s` -- so the sessions that used to run to the cap still run to it, and the hold
#: does not shorten the smoke. Measured side by side on this box (single process each, BLAS
#: pinned, the two runs contending with each other): S2 off, all 27 tests in 17:13; S2 on,
#: 13 of 27 after 50 min, killed. Set FRACTOR_PARBENCH_S2_OFF=0 to run the smoke with S2.
#: This is a harness setting, not a finding about S2: the par-bench smoke asserts the goodput
#: instrument's own statistics, none of which is about the fade fallback.
SMOKE_S2_OFF = bool(int(os.environ.get("FRACTOR_PARBENCH_S2_OFF", "1")))


@pytest.fixture(autouse=True)
def _smoke_s2(monkeypatch):
    """Apply :data:`SMOKE_S2_OFF` to every station the harness builds, through the one door
    (`arq.par_bench.build_stations`) every session in this file goes through."""
    if not SMOKE_S2_OFF:
        yield
        return
    import arq.par_bench as pb
    orig = pb.build_stations

    def build(*args, **kwargs):
        a, b = orig(*args, **kwargs)
        for st in (a, b):
            st.link._ctl.fade_fallback_after_silent_windows = 0
        return a, b
    monkeypatch.setattr(pb, "build_stations", build)
    yield


# --------------------------------------------------------------------------- #
# One run per seeded session (consolidated 2026-10-04).
#
# Every session here is seeded, so the same arguments give the same record. The tests below
# used to re-run identical sessions many times over: one test ran `run_all(SMOKE)` (~10 min)
# while the family tests re-ran subsets of SMOKE's points, the paired tests re-ran each other's
# pairs, and two single-session tests ran the same +16 dB AWGN session as SMOKE's goodput
# family. These memos run each distinct session once per worker and hand back a deep copy, so
# no test sees another's mutation. Every session that used to run still runs, and every
# assertion still runs on it. Tests that share sessions carry one `xdist_group`, which keeps
# them on one worker under `-n` (`conftest.py` upgrades `--dist load` to `loadgroup`).
# --------------------------------------------------------------------------- #
_SESSIONS: dict = {}
_CYCLES: dict = {}
_FAMILIES: dict = {}


def _memo(store: dict, key, run):
    if key not in store:
        store[key] = run()
    return copy.deepcopy(store[key])


@pytest.fixture(autouse=True)
def _one_run_per_seeded_session(monkeypatch):
    """Memoise the two session primitives the families are built from, keyed on every argument
    that reaches the simulation. A caller-supplied channel is stateful and never memoised."""
    import arq.par_bench as pb
    run_one = pb.run_one_session
    cycle_trial = pb._cycle_trial
    signature = inspect.signature(run_one)

    def run_one_session(profile, snr4k_db, payload, **kw):
        if kw.get("channel") is not None:
            return run_one(profile, snr4k_db, payload, **kw)
        # Bound with defaults applied, so an omitted default and an explicit one share a key.
        bound = signature.bind(profile, snr4k_db, bytes(payload), **kw)
        bound.apply_defaults()
        key = tuple(sorted(bound.arguments.items()))
        return _memo(_SESSIONS, key, lambda: run_one(profile, snr4k_db, payload, **kw))

    def _cycle_trial(payload, burst, cpu, cfg, seed, *, streaming=False):
        # Keyed on the cfg fields `_cycle_trial` reads and only those, so a 2-point config and
        # a SMOKE slice share the sessions they have in common.
        key = (bytes(payload), burst, cpu, cfg.burst_profile, cfg.burst_snr, cfg.max_keydowns,
               cfg.max_virtual_s, seed, streaming)
        return _memo(_CYCLES, key,
                     lambda: cycle_trial(payload, burst, cpu, cfg, seed, streaming=streaming))

    monkeypatch.setattr(pb, "run_one_session", run_one_session)
    monkeypatch.setattr(pb, "_cycle_trial", _cycle_trial)
    # The tests below call `run_one_session` by the name imported at the top of this file;
    # rebind that too, or their direct calls would bypass the memo.
    monkeypatch.setitem(globals(), "run_one_session", run_one_session)
    yield


def _family(fn, cfg: SweepConfig, **kw) -> dict:
    """A family record, run once per (family, config) -- for establishment and dip, whose
    sessions are built inline and so cannot be memoised per session."""
    key = (fn.__name__, cfg, tuple(sorted(kw.items())))
    return _memo(_FAMILIES, key, lambda: fn(cfg, **kw))


def _smoke_slice(**fields) -> SweepConfig:
    """SMOKE with some axes narrowed. Seeds depend on the trial index only
    (``seed = cfg.seed + t``), so a slice runs exactly SMOKE's sessions at its points."""
    return dataclasses.replace(SMOKE, **fields)


#: SMOKE's goodput grid cut along (profile, cpu_factor): four slices whose union is SMOKE's
#: goodput family, so `-n` runs them side by side rather than as one multi-minute test.
SMOKE_GOODPUT_SLICES = [(prof, cpu) for prof in SMOKE.profiles for cpu in SMOKE.cpu_factors]


# --------------------------------------------------------------------------- #
# Cheap unit tests (no full session) — the pieces the sweeps are built from.
# --------------------------------------------------------------------------- #
def test_rung0_raw_bps_is_the_ladder_ceiling():
    """RUNG0_RAW_BPS is the top rung's raw information rate — the number no delivered
    goodput can exceed. Assert it against the LADDER rather than a numeric band: the band
    was 5000-6000, written when rung 0 carried 5554.3 bps at 2400 Bd, and the narrowing to
    2000 Bd moved it to 4628.6 and turned the guard red. A bound that has to be edited
    every time the waveform changes is not pinning the invariant, which is that this
    constant IS the ladder's top rung."""
    from arq.rate_control import DEFAULT_LADDER

    # Rung 0 until rung 15 (64-QAM, 2026-10-18) out-ran it; the name stayed, the invariant is the max.
    assert RUNG0_RAW_BPS == pytest.approx(max(op.info_bps for op in DEFAULT_LADDER)), (
        "RUNG0_RAW_BPS is used as a goodput upper bound and must be the ladder's fastest rung")


def test_prose_payload_is_exact_length_and_not_a_repeated_template():
    """The corpus is exactly n bytes and compresses realistically (~1.7x, not ~10x). A repeated
    template would inflate goodput into a statement about the test data (CLAUDE.md's 24 kbps
    error); assert the deflate ratio sits in the natural-language band, not the template band."""
    import zlib
    p = prose_payload(4000)
    assert len(p) == 4000
    ratio = len(p) / len(zlib.compress(p, 9))
    # Natural-language prose deflates ~1.5-2.5x; a repeated one-liner would be >5x.
    assert 1.3 < ratio < 3.5, f"corpus compress ratio {ratio:.2f} outside the prose band"


def test_dip_trajectory_is_rectangular_low_in_the_middle_third():
    """The dip trajectory holds high, drops to low across the middle third, recovers. Assert the
    three regimes at their defining times (the defining statistic of the scenario)."""
    snr_at = _dip_trajectory(-4.0, -12.0, 300.0)
    assert snr_at(10.0) == -4.0          # first third: high
    assert snr_at(150.0) == -12.0        # middle third: the dip
    assert snr_at(290.0) == -4.0         # last third: recovered
    # Boundaries: low is [third, 2*third)
    assert snr_at(100.0) == -12.0
    assert snr_at(200.0) == -4.0


def test_profile_channel_awgn_calibration_matches_the_label():
    """The profile-bridge channel must add AWGN at the requested SNR@4k. Feed a known tone,
    measure the realised SNR@4k off the residual, and assert it recovers the label within the
    per-window scatter. This is the load-bearing 4 kHz calibration (docs/LESSONS.md gotcha): a channel
    that dropped the (fs/2)/4000 factor would read ~7.78 dB easy and this would catch it.

    CFO is set to 0 here so the residual is PURE noise: with the CFO fold-in (fixup #1) a nonzero
    cfo would shift the tone and appear as noise in got - tone, confounding the measurement."""
    from channel_sim.profiles import measure_snr4k_real
    fs = 48000.0
    target = 10.0
    ch = ProfileRadioChannel(fs, "awgn4k", snr4k_db=target, cfo_hz=0.0, seed=1)
    # A 1 kHz tone as the "emission"; capture it through the channel and recover the noise.
    n = int(0.5 * fs)
    t = np.arange(n) / fs
    tone = np.sin(2 * np.pi * 1000.0 * t)
    ch.emit("initiator", 0.0, tone)
    got, heard = ch.capture("responder", 0.0, 0.5)
    # The captured signal is tone + AWGN; noise = got - tone (the channel is additive at fs, no
    # fade on awgn4k, cfo=0).
    noise = got - tone
    realised = measure_snr4k_real(tone, noise, fs)
    assert abs(realised - target) < 1.5, f"realised SNR@4k {realised:.2f} != label {target}"
    assert heard == ["initiator"]


def test_profile_channel_applies_cfo_not_silently_zeroed():
    """Fixup #1: ProfileRadioChannel must actually apply its cfo_hz — the prior version dropped
    it (a 1500 Hz tone arrived at exactly 1500 Hz through cfo=8). Feed a tone, capture through
    cfo=8 and cfo=0, and assert the spectral peak moved by ~8 Hz for cfo=8 and stayed put for
    cfo=0. This is the acquisition/CFO-estimation operating point the whole family is taken at."""
    fs = 48000.0
    n = int(0.5 * fs)
    t = np.arange(n) / fs
    tone = np.cos(2 * np.pi * 1500.0 * t)
    freqs = np.fft.rfftfreq(n, 1.0 / fs)

    def peak_through(cfo):
        ch = ProfileRadioChannel(fs, "awgn4k", snr4k_db=40.0, cfo_hz=cfo, seed=1)
        ch.emit("initiator", 0.0, tone)
        got, _ = ch.capture("responder", 0.0, 0.5)
        return float(freqs[np.argmax(np.abs(np.fft.rfft(got)))])

    assert abs(peak_through(0.0) - 1500.0) < 2.0, "cfo=0 must leave the tone at 1500 Hz"
    assert abs(peak_through(8.0) - 1508.0) < 2.0, (
        "cfo=8 must shift the tone to ~1508 Hz — the CFO is silently zeroed otherwise (fixup #1)")


def test_profile_channel_persistent_fade_matches_the_labelled_doppler():
    """Fixup #5: the faded profile must realise its LABELLED Doppler process persistently across
    the session timeline, not block-iid Rayleigh re-seeded per window. Realise the session fade
    once and assert the tap-gain level-crossing rate tracks the label: ccir_good (0.1 Hz) fades
    far slower than flutter_10hz (10 Hz). A block-iid per-capture design has no defined fade rate
    at all (each window independent), so this ordering is the signature of a persistent process."""
    from arq.par_bench import _SessionFade
    from channel_sim.profiles import PROFILE_FACTORIES

    def zcr(name, span_s):
        prof = PROFILE_FACTORIES[name].profile
        sf = _SessionFade(prof, 48000.0, span_s, seed=3)
        env = np.abs(sf._gains[0])
        env = env - np.mean(env)
        crossings = np.sum(np.abs(np.diff(np.sign(env))) > 0)
        return crossings / (sf._gains.shape[1] / sf.fade_fs)

    r_good = zcr("ccir_good", 120.0)       # 0.1 Hz — slow
    r_flutter = zcr("flutter_10hz", 60.0)  # 10 Hz — fast
    # The slow profile's fade rate is within a factor ~3 of its 0.1 Hz label, and it is at least
    # ~30x slower than flutter — the label ordering a persistent realisation must show.
    assert 0.03 < r_good < 0.35, f"ccir_good fade rate {r_good:.3f}/s off its 0.1 Hz label"
    assert r_flutter > 10.0 * r_good, (
        f"flutter ({r_flutter:.2f}/s) must fade far faster than ccir_good ({r_good:.3f}/s) — "
        "a persistent labelled process, not block-iid (fixup #5)")


def test_profile_channel_fade_persists_across_adjacent_windows():
    """Fixup #5, the direct consequence: the fade sampled at two instants close together in
    virtual time is CORRELATED (the same slow process), while at instants far apart it is
    uncorrelated. Block-iid re-seeding would make even adjacent windows independent — the free
    time-diversity the reviewer flagged. Measure the tap-gain autocorrelation of the ONE session
    fade on a slow (0.1 Hz) profile and assert lag-adjacent correlation is high while distant is
    near zero. Probing _SessionFade's gain buffer directly avoids the channel's emission
    accumulation (a repeated emit() sums onto the shared timeline)."""
    from arq.par_bench import _SessionFade
    from channel_sim.profiles import PROFILE_FACTORIES

    sf = _SessionFade(PROFILE_FACTORIES["ccir_good"].profile, 48000.0, 120.0, seed=7)
    g = sf._gains[0]                      # tap 0 complex gain at fade_fs
    g = g - np.mean(g)
    fade_fs = sf.fade_fs
    # Normalised autocorrelation at lag 0.2 s (adjacent window) vs 40 s (distant window).
    def corr_at(lag_s):
        k = int(round(lag_s * fade_fs))
        a, b = g[:-k], g[k:]
        return abs(np.vdot(a, b)) / np.sqrt(np.vdot(a, a).real * np.vdot(b, b).real)

    c_adjacent = corr_at(0.2)
    c_distant = corr_at(40.0)
    assert c_adjacent > 0.8, (
        f"adjacent (0.2 s) fade correlation {c_adjacent:.3f} must be high — a 0.1 Hz process is "
        "coherent over seconds; a block-iid design would give ~0 even at 0.2 s (fixup #5)")
    assert c_distant < c_adjacent, (
        f"distant (40 s) correlation {c_distant:.3f} must fall below adjacent {c_adjacent:.3f} — "
        "the fade decorrelates over many coherence times, the signature of a real process")


@pytest.mark.slow
def test_wire_bytes_goodput_is_reported_and_records_the_compression_credit():
    """Fixup #2: goodput must report the ON-AIR (compressed) rate alongside the delivered
    (decompressed) rate, and the realised compression ratio, so it can be compared like-for-like
    to the UNCOMPRESSED incumbent curves. Run one high-SNR session and assert: delivered goodput
    exceeds wire goodput by exactly the compression ratio, and that ratio is the ~2.1x the 600 B
    prose corpus actually deflates to (NOT the docstring's old fixed ~1.7x claim)."""
    rec = run_one_session("awgn4k", 16.0, prose_payload(600), max_burst=16, cpu_factor=1.0,
                          seed=1, max_keydowns=SMOKE.max_keydowns,
                          max_virtual_s=SMOKE.max_virtual_s)
    assert rec.bit_exact and rec.delivered_bytes == 600
    assert rec.wire_bytes < rec.delivered_bytes, "on-air bytes must be the compressed (smaller) ones"
    assert rec.wire_goodput_bps < rec.goodput_bps, "wire goodput must be below delivered goodput"
    # The realised compression ratio at THIS operating point is ~2.1x (600 B prose), and the two
    # goodputs stand in exactly that ratio (same duration).
    assert rec.compression_ratio == pytest.approx(rec.delivered_bytes / rec.wire_bytes, rel=1e-3)
    assert 1.8 < rec.compression_ratio < 2.4, (
        f"600 B prose compresses ~2.1x, not the old ~1.7x claim; got {rec.compression_ratio}")


def test_established_requires_both_ends_not_just_the_responder():
    """Fixup #3: _established must require BOTH ends out of IDLE/CONNECTING — the responder past
    IDLE (heard the CONNECT) AND the initiator past CONNECTING (heard the CONNECT_ACK). Construct
    the half-handshake state directly: a responder that left IDLE but an initiator still stuck in
    CONNECTING (its CONNECT_ACK never arrived) must NOT count as established."""
    from arq.wallclock_sim import build_stations
    from arq.turn import TurnState

    a, b = build_stations(b"CQ", max_burst=16)
    # Half handshake: initiator has SENT its CONNECT (-> CONNECTING) but never decoded the ACK;
    # responder decoded the CONNECT (-> LISTENING/SENDING, i.e. left IDLE).
    a.sess.state = TurnState.CONNECTING
    b.sess.state = TurnState.LISTENING
    from arq.par_bench import _established
    assert _established(a, b) is False, (
        "a lost CONNECT_ACK (initiator still CONNECTING) is NOT an established handshake (fixup #3)")
    # Full handshake: initiator decoded the ACK (-> SENDING), responder up.
    a.sess.state = TurnState.SENDING
    assert _established(a, b) is True
    # Neither up: still IDLE both ends.
    a.sess.state = TurnState.IDLE
    b.sess.state = TurnState.IDLE
    assert _established(a, b) is False


# --------------------------------------------------------------------------- #
# Smoke-config session tests — the mandated numerical acceptance.
#
# SMOKE is exercised family by family (and goodput slice by slice) rather than through one
# `run_all(SMOKE)` call: the union of the slices below is every SMOKE session, but `-n` can
# run them side by side, where `run_all(SMOKE)` was one ~10 min test pinning one worker. The
# orchestration itself is pinned separately, on stub families, in
# `test_run_all_emits_all_four_families_and_round_trips`.
# --------------------------------------------------------------------------- #
def _assert_round_trips_with_a_caveat(fam: dict) -> None:
    reloaded = json.loads(json.dumps(fam))
    assert reloaded == fam, f"{fam['family']} record is not JSON-stable (round-trip differs)"
    # Every family carries a baseline caveat or api-gap note (the honesty invariant).
    assert ("baseline_caveat" in fam) or ("api_gap" in fam), f"{fam['family']} lacks a caveat"


@pytest.mark.slow
@pytest.mark.parametrize("profile,cpu", [
    pytest.param(prof, cpu, marks=pytest.mark.xdist_group(f"par_smoke_goodput_{prof}_cpu{cpu:g}"))
    for prof, cpu in SMOKE_GOODPUT_SLICES])
def test_smoke_goodput_family_json_round_trips_and_carries_operating_point(profile, cpu):
    """MANDATED: the JSON schema round-trips. Run SMOKE's goodput family one (profile, cpu)
    slice at a time, dump to JSON and reload, and assert the structure survives AND every point
    carries its operating point (profile, SNR, payload, burst, cpu_factor, cfo_hz) — the
    measurement-discipline invariant — plus the seed-sweep and wire-bytes fields (fixups #6, #2).

    Was a 1-point config (awgn4k, +16 dB, cpu 1, 2 trials) beside a separate `run_all(SMOKE)`;
    those sessions are a subset of the slices here, which now carry the per-point assertions
    across all of SMOKE's goodput grid."""
    cfg = _smoke_slice(profiles=(profile,), cpu_factors=(cpu,))
    fam = goodput_vs_snr(cfg)
    _assert_round_trips_with_a_caveat(fam)
    assert fam["family"] == "goodput_vs_snr"
    assert {(p["profile"], p["snr4k_db"], p["cpu_factor"]) for p in fam["points"]} == {
        (profile, snr, cpu) for snr in SMOKE.snr_points}
    for p in fam["points"]:
        for key in ("profile", "snr4k_db", "payload_bytes", "max_burst", "cpu_factor",
                    "cfo_hz", "trials", "compression_ratio"):
            assert key in p, f"point missing operating-point field {key!r}"
        assert p["cpu_factor"] in cfg.cpu_factors
        assert p["cfo_hz"] == 8.0, "the field CFO (8 Hz) must be recorded, not silently zeroed"
        # Seed sweep (fixup #6): goodput is a median+spread summary over `trials` seeds, not a
        # singleton — the `n` in the spread equals the trial count.
        assert p["trials"] == cfg.goodput_trials
        assert p["goodput_bps"]["n"] == cfg.goodput_trials
        assert p["wire_goodput_bps"]["n"] == cfg.goodput_trials
        # Wire-bytes goodput (fixup #2): the on-air (compressed) rate is <= the delivered
        # (decompressed) rate, and the realised compression ratio is >= 1 on a delivered session.
        assert p["wire_goodput_bps"]["median"] <= p["goodput_bps"]["median"] + 1e-6
        assert p["compression_ratio"] >= 1.0


@pytest.mark.slow
@pytest.mark.xdist_group("par_smoke_goodput_awgn4k_cpu1")
def test_wire_bytes_goodput_is_reported_and_records_the_compression_credit():
    """Fixup #2: goodput must report the ON-AIR (compressed) rate alongside the delivered
    (decompressed) rate, and the realised compression ratio, so it can be compared like-for-like
    to the UNCOMPRESSED incumbent curves. Run one high-SNR session and assert: delivered goodput
    exceeds wire goodput by exactly the compression ratio, and that ratio is the ~2.1x the 600 B
    prose corpus actually deflates to (NOT the docstring's old fixed ~1.7x claim)."""
    rec = run_one_session("awgn4k", 16.0, prose_payload(600), max_burst=16, cpu_factor=1.0,
                          seed=1, max_keydowns=SMOKE.max_keydowns,
                          max_virtual_s=SMOKE.max_virtual_s)
    assert rec.bit_exact and rec.delivered_bytes == 600
    assert rec.wire_bytes < rec.delivered_bytes, "on-air bytes must be the compressed (smaller) ones"
    assert rec.wire_goodput_bps < rec.goodput_bps, "wire goodput must be below delivered goodput"
    # The realised compression ratio at THIS operating point is ~2.1x (600 B prose), and the two
    # goodputs stand in exactly that ratio (same duration).
    assert rec.compression_ratio == pytest.approx(rec.delivered_bytes / rec.wire_bytes, rel=1e-3)
    assert 1.8 < rec.compression_ratio < 2.4, (
        f"600 B prose compresses ~2.1x, not the old ~1.7x claim; got {rec.compression_ratio}")


@pytest.mark.slow
@pytest.mark.xdist_group("par_smoke_goodput_awgn4k_cpu1")
def test_smoke_goodput_high_snr_awgn_is_positive_and_below_raw_rate():
    """MANDATED: smoke goodput at a high-SNR AWGN point is > 0 and < the rung-0 raw rate.

    Operating point: (awgn4k, +16 dB@4k, cpu_factor 1.0, prose 600 B). Delivery limps through
    on the defective T1 layer, so goodput is a small fraction of the ~5554 bps raw ceiling —
    the assertion is a positive floor and the raw-rate ceiling, which is exactly the shape the
    baseline should have (near-incumbent goodput would mean the timing defect was gone)."""
    rec = run_one_session("awgn4k", 16.0, prose_payload(600), max_burst=16, cpu_factor=1.0,
                          seed=1, max_keydowns=SMOKE.max_keydowns,
                          max_virtual_s=SMOKE.max_virtual_s)
    assert rec.bit_exact, "high-SNR AWGN session must deliver the payload bit-exact"
    assert rec.goodput_bps > 0.0, "delivered goodput must be positive"
    assert rec.goodput_bps < RUNG0_RAW_BPS, (
        f"goodput {rec.goodput_bps:.1f} >= raw rung-0 rate {RUNG0_RAW_BPS:.0f} — "
        "a delivered rate over a whole wall-clock session cannot exceed the best rung's raw "
        "rate; this would mean the harness is not measuring wall-clock time")


@pytest.mark.xdist_group("par_smoke_establishment")
def test_smoke_establishment_p_is_one_at_plus_12_db_awgn():
    """MANDATED: establishment probability is exactly 1.0 at +12 dB AWGN.

    The anchor is BPSK rung 3 (breakpoint well below +12 dB), so a CONNECT / CONNECT_ACK
    handshake must complete every trial. Run SMOKE's establishment family at its +12 dB point
    and assert p == 1.0 (the defining statistic: no missed handshakes)."""
    fam = _family(establishment_vs_snr, _smoke_slice(est_snr_points=(12.0,)))
    _assert_round_trips_with_a_caveat(fam)
    pt = next(p for p in fam["points"] if p["snr4k_db"] == 12.0)
    assert pt["p_established"] == 1.0, f"p_established at +12 dB = {pt['p_established']} != 1.0"
    assert pt["n_established"] == pt["trials"]


@pytest.mark.slow
@pytest.mark.xdist_group("par_smoke_establishment")
def test_smoke_establishment_negative_point_round_trips():
    """SMOKE's establishment family at its negative point (the interesting one) round-trips and
    carries its caveat — with the +12 dB test above, the share of the old `run_all(SMOKE)` test
    that belongs to this family."""
    negative = tuple(snr for snr in SMOKE.est_snr_points if snr != 12.0)
    fam = _family(establishment_vs_snr, _smoke_slice(est_snr_points=negative))
    _assert_round_trips_with_a_caveat(fam)
    assert [p["snr4k_db"] for p in fam["points"]] == list(negative)
    for p in fam["points"]:
        assert 0.0 <= p["p_established"] <= 1.0 and p["trials"] == SMOKE.est_trials


def test_run_all_emits_all_four_families_and_round_trips(monkeypatch):
    """The orchestration emits all four families under one config, times each, and the whole
    record round-trips through JSON — the one-command / one-JSON acceptance.

    Pinned on stub families: what `run_all` adds is the assembly, and each real family is run at
    SMOKE scale by its own test in this file (goodput in four slices, establishment, dip, cycle),
    which together run every session `run_all(SMOKE)` did. Running it for real here re-ran all
    of them in one ~10 min test."""
    import arq.par_bench as pb
    called: list[tuple[str, SweepConfig]] = []

    def stub(name):
        def fam(cfg):
            called.append((name, cfg))
            return {"family": name, "baseline_caveat": "stub", "points": []}
        return fam

    names = ("goodput_vs_snr", "establishment_vs_snr", "dip_survival", "cycle_vs_burst")
    for name in names:
        monkeypatch.setattr(pb, name, stub(name))
    rec = run_all(SMOKE)
    assert [n for n, _ in called] == list(names)
    assert all(cfg is SMOKE for _, cfg in called), "every family must run under the given config"
    assert set(rec["families"]) == set(names)
    assert set(rec["wall_seconds_by_family"]) == set(names)
    assert rec["label"] == SMOKE.label
    assert rec["config"]["profiles"] == list(SMOKE.profiles)
    reloaded = json.loads(json.dumps(rec))
    assert reloaded == rec, "full record is not JSON-stable"


@pytest.mark.slow
@pytest.mark.xdist_group("par_smoke_dip")
def test_dip_survival_records_the_api_gap_and_a_pi_leg():
    """The dip family must (a) flag the time-varying-SNR API gap for the reviewer and (b) carry
    a Pi-class leg (cpu_factor 9) alongside the M4 one — both required by the brief. Delivery
    through the dip is NOT asserted (the pre-WS4 ladder has no crawl mode; held=False would be
    the honest baseline), only that the scenario ran and reported its verdict.

    Run at SMOKE's dip config — exactly the config this test always used — one cpu leg per
    family call, so the M4 leg is the very record the held test below asserts on."""
    fams = [_family(dip_survival, _smoke_slice(cpu_factors=(cpu,))) for cpu in SMOKE.cpu_factors]
    points = []
    for fam in fams:
        _assert_round_trips_with_a_caveat(fam)
        assert "api_gap" in fam and "channel_sim.profiles" in fam["api_gap"]
        points += fam["points"]
    cpus = {p["cpu_factor"] for p in points}
    assert cpus == {1.0, PI_CPU_FACTOR}, f"dip legs {cpus} must include an M4 and a Pi leg"
    for p in points:
        assert 0.0 <= p["delivered_fraction"]["median"] <= 1.0
        assert 0.0 <= p["held_rate"] <= 1.0
        # Every trial's held flag is trajectory-aware (fixup #4): held REQUIRES post-dip
        # delivery > 0 AND the session alive past the recovery point. So a held=True trial can
        # never have post_dip_delivered_bytes == 0 — the exact defect the shipped record had.
        for t in p["per_trial"]:
            assert isinstance(t["held_through_dip"], bool)
            if t["held_through_dip"]:
                assert t["post_dip_delivered_bytes"] > 0 and t["alive_past_dip"], (
                    "held=True must mean post-dip delivery AND alive past 2/3 trajectory "
                    "(fixup #4) — a clean-close-delivering-nothing session is NOT held")


@pytest.mark.xdist_group("par_smoke_dip")
def test_dip_held_is_false_when_nothing_is_delivered_after_the_dip():
    """Trajectory-aware held (fixup #4): a session that delivers zero bytes after the dip must
    read held_through_dip=False, no matter that it closed both-done. This is the precise defect
    the shipped smoke JSON had (both_done=True, 0/120 delivered, held=True). Assert the invariant
    directly on every per-trial record of SMOKE's M4 dip leg."""
    fam = _family(dip_survival, _smoke_slice(cpu_factors=(1.0,)))
    for p in fam["points"]:
        for t in p["per_trial"]:
            if t["post_dip_delivered_bytes"] == 0:
                assert t["held_through_dip"] is False, (
                    "zero post-dip delivery must not count as held (fixup #4)")


@pytest.mark.slow
@pytest.mark.parametrize("cpu", [
    pytest.param(cpu, marks=pytest.mark.xdist_group(f"par_smoke_cycle_cpu{cpu:g}"))
    for cpu in SMOKE.cpu_factors])
def test_cycle_vs_burst_reports_both_share_denominators_and_positive_cycle(cpu):
    """The cadence family reports the payload-airtime share under BOTH denominators (fixup #7)
    and a positive median cycle. On the T1 baseline the cycle is inflated by the timeout ceiling
    and the share is low (far from the WS7 >=70% target); assert only the defining bounds, not the
    target. Both shares are fractions in [0, 1], and — because the keyed-airtime denominator
    excludes listen/dead time — the keyed share is >= the session share at every point (the exact
    2.4x apples-to-oranges the reviewer flagged: keyed is the more generous denominator).

    Run on SMOKE's cadence grid one cpu leg at a time (bursts 1 and 16); the M4 leg is the
    config this test always used, the Pi leg was run only inside `run_all(SMOKE)`."""
    cfg = _smoke_slice(cpu_factors=(cpu,))
    fam = cycle_vs_burst(cfg)
    _assert_round_trips_with_a_caveat(fam)
    assert len(fam["points"]) == len(SMOKE.burst_sizes) == 2
    # The record must state both denominators so a reader never compares keyed-share to VARA's
    # full-cycle 85% (fixup #7).
    op = fam["operating_point"]
    assert "share_definition_keyed" in op and "share_definition_session" in op
    for p in fam["points"]:
        keyed = p["payload_share_keyed"]["median"]
        session = p["payload_share_session"]["median"]
        assert 0.0 <= session <= keyed <= 1.0, (
            f"keyed share {keyed} must be >= session share {session} (keyed denominator "
            "excludes dead time — the more generous one) and both in [0,1]")
        assert p["median_cycle_s"]["median"] > 0.0
        # The keyed denominator IS more generous: on the T1 baseline with long dead windows the
        # two differ materially (the reviewer measured 25.1% keyed vs 10.5% session at burst 1).
        for t in p["per_trial"]:
            assert t["data_airtime_s"] <= t["total_airtime_s"] + 1e-9
            assert t["total_airtime_s"] <= t["session_s"] + 1e-9


def test_runtime_estimate_is_a_positive_ratio_extrapolated_from_smoke():
    """estimate_full_runtime_ratio returns a positive lower-bound ratio: the full grid has more
    points than smoke, so the overall ratio must exceed 1. Pin it on a synthetic smoke record so
    the test is cheap (no sessions) — the extrapolation is pure arithmetic over point counts."""
    fake_smoke = {"wall_seconds_by_family": {
        "goodput_vs_snr": 60.0, "establishment_vs_snr": 15.0,
        "dip_survival": 6.0, "cycle_vs_burst": 28.0}}
    est = estimate_full_runtime_ratio(fake_smoke, FULL, SMOKE)
    assert est["overall_ratio_lower_bound"] > 1.0
    assert est["total_est_full_wall_s_lower_bound"] > est["total_smoke_wall_s"]
    for fam, d in est["per_family"].items():
        assert d["full_sessions"] >= d["smoke_sessions"]
        assert d["est_full_wall_s_lower_bound"] >= 0.0


# --------------------------------------------------------------------------- #
# WS2 — the paired legacy-vs-streaming uplift (stage 2.6).
#
# These pin the pre-WS2-vs-post-WS2 number the whole workstream exists to produce: the SAME
# operating point through BOTH receive models, so the improvement is a direct ratio. Numerical
# against defining statistics — the T1 inversion (legacy times out and collides; streaming does
# not, at a matched seed) and the cadence/goodput direction — not "it ran".
#
# All of them draw on one pool of (awgn4k, +16 dB, 600 B, seed 1-2) sessions in both receive
# models, so they share one xdist group and each distinct session runs once.
# --------------------------------------------------------------------------- #
_PAIRED = pytest.mark.xdist_group("par_paired")


@pytest.mark.slow
@_PAIRED
def test_run_one_session_streaming_flag_routes_the_receive_model():
    """The streaming flag must change the receive model, recorded on the record. At a clean
    high-SNR AWGN point (burst 8) legacy shows the T1 signature (timeouts/collisions > 0) while
    streaming inverts it to 0/0 — the SAME stations, SAME seed, only the receive model differs.
    This is the defining statistic of the flip on the par-benchmark path."""
    payload = prose_payload(600)
    kw = dict(max_burst=8, cpu_factor=1.0, seed=1, max_keydowns=SMOKE.max_keydowns,
              max_virtual_s=SMOKE.max_virtual_s)
    legacy = run_one_session("awgn4k", 16.0, payload, streaming=False, **kw)
    stream = run_one_session("awgn4k", 16.0, payload, streaming=True, **kw)
    assert legacy.streaming is False and stream.streaming is True
    # Both deliver bit-exact (delivery must not regress on a clean point).
    assert legacy.bit_exact and stream.bit_exact
    # The T1 inversion: legacy times out into retransmits + collisions; streaming does not.
    assert legacy.initiator_timeouts >= 1 and legacy.collisions >= 1, (
        "legacy (full-window) must exhibit the T1 defect at the field burst-8 point")
    assert stream.initiator_timeouts == 0 and stream.collisions == 0, (
        "streaming (reply-at-burst-end) must invert the T1 defect — no timeouts, no collisions")
    # Streaming's cadence is faster (the timeout ceiling that inflated legacy's cycle is gone).
    assert stream.median_cycle_s < legacy.median_cycle_s


@pytest.mark.slow
@_PAIRED
def test_paired_session_produces_a_direct_uplift_ratio_at_a_matched_point():
    """paired_session runs the identical tuple through both modes and produces the uplift ratios
    with their direction stated: cycle_ratio < 1 (faster) and goodput_ratio > 1 (more delivered)
    at a clean high-SNR point. Both records carry the honest metrics (delivered/wire, timeouts).
    This is the paired unit the WS2 table is built from — a direct ratio, not a cross-seed one."""
    pair = paired_session("awgn4k", 16.0, prose_payload(600), max_burst=8, cpu_factor=1.0,
                          seed=1, max_keydowns=SMOKE.max_keydowns,
                          max_virtual_s=SMOKE.max_virtual_s)
    assert set(pair) == {"operating_point", "legacy", "streaming", "uplift"}
    # The two records are the two modes at the SAME operating point.
    assert pair["legacy"]["streaming"] is False and pair["streaming"]["streaming"] is True
    assert pair["legacy"]["seed"] == pair["streaming"]["seed"] == 1
    u = pair["uplift"]
    # Cadence uplift: streaming re-keys faster (cycle_ratio < 1, the good direction).
    assert u["cycle_ratio"] is not None and u["cycle_ratio"] < 1.0
    assert u["cycle_faster"] is True
    # Goodput uplift: streaming delivers more bytes in less time (ratio > 1).
    assert u["goodput_ratio"] is not None and u["goodput_ratio"] > 1.0
    assert u["goodput_higher"] is True
    # The T1 mechanism is visible: legacy times out/collides, streaming does not.
    assert u["legacy_timeouts"] >= 1 and u["streaming_timeouts"] == 0
    assert u["legacy_collisions"] >= 1 and u["streaming_collisions"] == 0
    # Delivery must not regress (both bit-exact on this clean point).
    assert u["legacy_bit_exact"] and u["streaming_bit_exact"]
    assert u["delivery_regressed"] is False


def test_uplift_ratio_guards_a_zero_legacy_denominator_with_none_not_inf():
    """A None (not a fabricated Infinity) uplift where legacy delivered nothing — JSON-valid and
    honest. Pin the guard directly: a zero legacy goodput yields None, a real ratio otherwise."""
    from arq.par_bench import _uplift_ratio
    assert _uplift_ratio(100.0, 0.0) is None
    assert _uplift_ratio(100.0, 50.0) == 2.0
    assert _uplift_ratio(0.0, 50.0) == 0.0        # streaming delivered nothing — a real 0, not None


@pytest.mark.slow
@_PAIRED
def test_paired_goodput_vs_snr_records_uplift_ratios_and_the_honesty_caveat():
    """The paired goodput family emits per-point uplift-ratio spreads and the honesty caveat
    (streaming vs OUR OWN legacy, not vs the incumbents). Run a 1-point config and assert the
    structure and that the caveat states the streaming-vs-legacy framing — JSON round-trips."""
    cfg = SweepConfig(profiles=("awgn4k",), snr_points=(16.0,), cpu_factors=(1.0,),
                      payload_bytes=600, goodput_trials=2, max_keydowns=SMOKE.max_keydowns,
                      max_virtual_s=SMOKE.max_virtual_s)
    fam = paired_goodput_vs_snr(cfg)
    assert fam["family"] == "paired_goodput_vs_snr"
    assert "honesty_caveat" in fam and "OUR OWN legacy" in fam["honesty_caveat"]
    reloaded = json.loads(json.dumps(fam))
    assert reloaded == fam, "paired goodput family is not JSON-stable"
    for p in fam["points"]:
        # Both goodput columns present, the ratio a swept summary (n == trials).
        assert p["legacy_goodput_bps"]["n"] == cfg.goodput_trials
        assert p["streaming_goodput_bps"]["n"] == cfg.goodput_trials
        assert "median" in p["goodput_ratio"] and "median" in p["cycle_ratio"]
        # The T1 mechanism: legacy accrues timeouts/collisions, streaming clears them.
        assert p["legacy_timeouts_total"] >= 1
        assert p["streaming_timeouts_total"] == 0
        assert p["streaming_collisions_total"] == 0
        # Delivery must not regress at this clean point.
        assert p["streaming_bit_exact_rate"] == 1.0
        assert p["delivery_regressed_any"] is False
        # At +16 dB AWGN the streaming goodput uplift is real (> 1) and the cadence is faster (<1).
        assert p["goodput_ratio"]["median"] > 1.0
        assert p["cycle_ratio"]["median"] < 1.0


@pytest.mark.slow
@_PAIRED
def test_paired_cycle_vs_burst_reports_cadence_uplift_and_burst16_boundary_honestly():
    """The paired cadence family is the headline: legacy vs streaming median_cycle_s per burst,
    with the payload-airtime-share both sides. Assert burst 1 and 8 show a faster streaming
    cadence, and that burst 16 (the known pre-WS3 boundary) is REPORTED — its ratio and any
    delivery gap surfaced, never hidden (PRD §6 A1′). The caveat names the airtime-bound anchor."""
    cfg = SweepConfig(burst_sizes=(1, 8, 16), burst_snr=16.0, burst_profile="awgn4k",
                      burst_payload_bytes=600, cpu_factors=(1.0,), burst_trials=2,
                      max_keydowns=SMOKE.max_keydowns, max_virtual_s=SMOKE.max_virtual_s)
    fam = paired_cycle_vs_burst(cfg)
    assert fam["family"] == "paired_cycle_vs_burst"
    assert "honesty_caveat" in fam and "airtime-bound" in fam["honesty_caveat"]
    reloaded = json.loads(json.dumps(fam))
    assert reloaded == fam, "paired cadence family is not JSON-stable"
    by_burst = {p["burst"]: p for p in fam["points"]}
    assert set(by_burst) == {1, 8, 16}
    # burst 1 and 8: streaming re-keys faster than legacy (the T1 timeout ceiling is gone).
    for burst in (1, 8):
        p = by_burst[burst]
        assert p["cycle_ratio"]["median"] < 1.0, (
            f"burst {burst}: streaming cadence {p['streaming_cycle_s']['median']}s must beat "
            f"legacy {p['legacy_cycle_s']['median']}s")
        # The share metric is present both sides (the A4 VARA-comparable denominator).
        assert "median" in p["legacy_payload_share_cycle"]
        assert "median" in p["streaming_payload_share_cycle"]
    # burst 16: the boundary is REPORTED — a ratio and the delivery flags exist, whatever they are.
    p16 = by_burst[16]
    assert "cycle_ratio" in p16 and "delivery_regressed_any" in p16
    # Streaming must never report a corrupt delivery as success: bit_exact rate is a real fraction.
    assert 0.0 <= p16["streaming_bit_exact_rate"] <= 1.0


@pytest.mark.slow
@_PAIRED
def test_run_paired_emits_both_families_and_round_trips():
    """run_paired is the WS2-uplift orchestration: both paired families under one config, the
    whole record JSON-stable, kind-tagged as the paired uplift. The one-command paired artifact.
    Its sessions are a subset of the two paired-family tests above, so it costs no new run."""
    cfg = SweepConfig(profiles=("awgn4k",), snr_points=(16.0,), cpu_factors=(1.0,),
                      payload_bytes=600, goodput_trials=1,
                      burst_sizes=(1, 8), burst_snr=16.0, burst_profile="awgn4k",
                      burst_payload_bytes=600, burst_trials=1,
                      max_keydowns=SMOKE.max_keydowns, max_virtual_s=SMOKE.max_virtual_s)
    rec = run_paired(cfg)
    assert rec["kind"] == "paired_ws2_uplift"
    assert set(rec["families"]) == {"paired_goodput_vs_snr", "paired_cycle_vs_burst"}
    reloaded = json.loads(json.dumps(rec))
    assert reloaded == rec, "paired uplift record is not JSON-stable"


@pytest.mark.slow
@_PAIRED
def test_single_mode_goodput_and_cycle_families_accept_the_streaming_flag():
    """The single-mode families gain a streaming flag (the plotted standalone curves). Assert the
    flag is threaded through and recorded on the record so a reader never confuses a streaming
    curve for a legacy one."""
    cfg = SweepConfig(
        profiles=("awgn4k",), snr_points=(16.0,), cpu_factors=(1.0,), payload_bytes=600,
        goodput_trials=1, burst_sizes=(8,), burst_trials=1, burst_snr=16.0,
        burst_profile="awgn4k", burst_payload_bytes=600,
        max_keydowns=SMOKE.max_keydowns, max_virtual_s=SMOKE.max_virtual_s)
    gp_legacy = goodput_vs_snr(cfg, streaming=False)
    gp_stream = goodput_vs_snr(cfg, streaming=True)
    assert gp_legacy["receive_mode"] == "legacy"
    assert gp_stream["receive_mode"] == "streaming"
    cyc_legacy = cycle_vs_burst(cfg, streaming=False)
    cyc_stream = cycle_vs_burst(cfg, streaming=True)
    assert cyc_legacy["receive_mode"] == "legacy"
    assert cyc_stream["receive_mode"] == "streaming"
    # The record's per-trial streaming flag matches the requested mode.
    assert cyc_stream["points"][0]["per_trial"][0]["streaming"] is True
    assert cyc_legacy["points"][0]["per_trial"][0]["streaming"] is False


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))


# --------------------------------------------------------------------------- #
# Statistics (P1 1.8) — one estimator per quantity, promoted rather than re-derived.
# --------------------------------------------------------------------------- #
def test_spread_reports_an_interval_and_flags_a_singleton():
    """``_spread`` gains an interval and a singleton flag; every existing key is untouched.

    A one-trial point is a hypothesis, not a result (CLAUDE.md), and this instrument's own
    history is the reason: the ccir_moderate 600/600 @ +8 vs 0/600 @ +16 pair that was recorded
    as a baseline came from ONE realisation each. Now a singleton says so in the record, and a
    swept point carries a 95% interval on its median.
    """
    old_keys = {"n", "median", "mean", "min", "max", "iqr"}

    one = _spread([4.0])
    assert old_keys <= set(one)
    assert one["n"] == 1 and one["median"] == 4.0
    assert one["ci95"] is None, "an interval on n = 1 would be a fabrication"
    assert one["n_note"] == SINGLETON_NOTE

    few = _spread([4.0, 5.0, 6.0])
    assert few["ci95"] is None, "below n = 4 the interval says nothing"
    assert "n_note" not in few

    many = _spread([3.0, 4.0, 5.0, 6.0, 7.0, 8.0])
    lo, hi = many["ci95"]
    assert lo < many["median"] < hi
    assert "n_note" not in many
    # The existing keys keep their meaning and their rounding.
    assert many["min"] == 3.0 and many["max"] == 8.0 and many["n"] == 6

    empty = _spread([])
    assert empty["n"] == 0 and empty["ci95"] is None

    # A tight sample gets a tight interval — the interval tracks the spread, not the count.
    tight = _spread([5.0, 5.0, 5.0, 5.0, 5.0, 5.0])
    assert tight["ci95"] == [5.0, 5.0]


def test_wilson_matches_the_closed_form():
    """The promotion is deliberate and verbatim: ``arq.par_bench.wilson`` IS
    ``scripts/run_conv_floor_sharpen.wilson``, not a second derivation of the same formula."""
    import math
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.run_conv_floor_sharpen import wilson as origin

    for k, n in [(0, 8), (1, 8), (5, 8), (8, 8), (9, 100), (0, 1), (50, 100)]:
        assert wilson(k, n) == pytest.approx(origin(k, n)), f"diverged at {k}/{n}"
        lo, hi = wilson(k, n)
        assert 0.0 <= lo <= hi <= 1.0
    assert wilson(0, 0) == (0.0, 0.0)

    # Closed form, spelled out once so a future edit to either copy is caught here.
    k, n, z = 6, 8, 1.96
    p, d = k / n, 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    assert wilson(k, n) == pytest.approx((centre - half, centre + half))


@pytest.mark.slow
@pytest.mark.xdist_group("par_smoke_goodput_awgn4k_cpu1")
def test_every_operating_point_documents_its_seeding():
    """Common random numbers are a design choice, and a reader has to be told (P1 1.11).

    The seed varies with the TRIAL index only (``seed = cfg.seed + t``), so the points within
    one trial share a realisation: ``_spread``'s min/max/iqr therefore understate cross-SNR
    variability. That sentence belongs in the record, not in a reviewer's head.
    """
    cfg = SweepConfig(profiles=("awgn4k",), snr_points=(16.0,), cpu_factors=(1.0,),
                      payload_bytes=600, goodput_trials=1, max_keydowns=SMOKE.max_keydowns,
                      max_virtual_s=SMOKE.max_virtual_s)
    fam = goodput_vs_snr(cfg)
    note = fam["operating_point"].get("seeding")
    assert note and "common random numbers" in note
    assert "seed = cfg.seed + t" in note
    assert "NOT" in note and "understate" in note

    from pathlib import Path as _Path
    text = (_Path(__file__).resolve().parents[1] / "par_bench.py").read_text()
    assert text.count('"operating_point": {') == text.count('"seeding": ('), (
        "an operating_point block without its seeding note")
