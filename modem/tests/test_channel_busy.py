"""The A8 listen-before-talk sensor, calibrated against a control (`modem/channel_busy.py`).

Every threshold here is numerical and pinned against a measurement, not a plausible-looking
constant. The standing lesson these tests exist to honour: this repo shipped a detector that
called a radiating station "NOT ON THE AIR" because its sensitivity had never been computed.
So the sensitivity is computed, and its LIMIT is asserted as firmly as its reach — an
over-claimed detector is the same failure with the sign flipped.
"""

import numpy as np
import pytest

from arq.phy import RungLink
from arq.rate_control import DEFAULT_LADDER
from channel_sim import add_snr4k_noise
from modem.channel_busy import ChannelBusyDetector, busy_in_window

FS = 8000.0
BAND = (300.0, 2900.0)
QUIET_S = 3.0


def _det(**kw) -> ChannelBusyDetector:
    return ChannelBusyDetector(fs=FS, band_hz=BAND, **kw)


def _det_for(link, **kw) -> ChannelBusyDetector:
    """A detector for one rung's own sample rate. The robust family runs at fs=4000, so a band
    written for the coherent family's rate is outside its Nyquist — which the constructor
    refuses, correctly."""
    hi = min(BAND[1], 0.5 * float(link.fs) - 100.0)
    return ChannelBusyDetector(fs=float(link.fs), band_hz=(BAND[0], hi), **kw)


def _burst_at(rung: int, snr4k_db: float, seed: int):
    """One real frame from `rung`, at `snr4k_db`, with a quiet lead of matching noise."""
    link = RungLink(rung)
    rng = np.random.default_rng(seed)
    audio = link.transmit_burst([rng.integers(0, 2, link.k)])
    noisy, nvar = add_snr4k_noise(audio, float(np.mean(audio ** 2)), float(snr4k_db),
                                  float(link.fs), rng=rng)
    lead = rng.normal(0.0, float(np.sqrt(nvar)), int(QUIET_S * link.fs))
    return link, lead, noisy


# --------------------------------------------------------------------------------------- #
# The control, first. A detector is only as good as what it does on an empty band.
# --------------------------------------------------------------------------------------- #
def test_an_empty_band_is_never_busy():
    """0 false fires in 40 independent noise realisations (measured 0/40)."""
    false_busy = 0
    for t in range(40):
        d = _det()
        d.update(np.random.default_rng(5000 + t).normal(0.0, 1.0, int(6.0 * FS)))
        false_busy += bool(d.busy)
    assert false_busy == 0, f"{false_busy}/40 false BUSY on pure noise mutes the station"


def test_a_real_burst_at_the_anchors_own_floor_reads_busy():
    """Rung 3 at its declared 0.0 dB@4k floor: 10/10 measured."""
    floor = DEFAULT_LADDER[3].snr_floor_db
    hits = 0
    for t in range(10):
        link, lead, noisy = _burst_at(3, floor, 1000 + t)
        d = _det_for(link)
        d.update(lead)
        assert not d.busy, "declared BUSY on the quiet lead"
        d.update(noisy)
        hits += bool(d.busy)
    assert hits == 10, f"only {hits}/10 at rung 3's own floor"


def test_the_detection_curve_and_its_limit_are_both_pinned():
    """Measured on rung 3, 32 seeds per point: the transition is sharp and sits at ~-1 dB@4k.

        +5 32/32   +3 32/32   +1 32/32   +0 31/32   -1 18/32   -2 1/32   -3 0/32

    Both ends are asserted. The reach, so a regression is caught; and the LIMIT, because an
    over-claimed detector is the same failure as a blind one with the sign flipped -- an in-band
    energy detector has no processing gain and cannot see a signal beneath the noise it is
    measured against. The 50% point is where it is because of physics, not tuning: lowering
    `threshold_db` to 1.0 dB moves it only to about -8 dB (swept) and buys that at the cost of
    the margin that keeps the station un-muted.
    """
    for snr, lo, hi in ((1.0, 30, 32), (-3.0, 0, 0)):
        hits = 0
        for t in range(32):
            link, lead, noisy = _burst_at(3, snr, 20000 + t)
            d = _det_for(link)
            d.update(lead)
            if d.busy:                      # a false fire on the lead is not a detection
                continue
            d.update(noisy)
            hits += bool(d.busy)
        why = ("the reach regressed" if hits < lo
               else "the detector is being credited with reach it does not have")
        assert lo <= hits <= hi, f"{hits}/32 at {snr:+.0f} dB@4k, expected {lo}-{hi}: {why}"


@pytest.mark.parametrize("rung", [4, 6, 7])
def test_a_deep_rung_neighbour_is_below_this_detector(rung):
    """A deep-crawl neighbour cannot be heard, and that is a stated limit, not a defect.

    Rungs 4/6/7 declare floors of -11.0 to -20.0 dB@4k, 11-20 dB under this detector's reach.
    The same holds for any weak-signal mode (FT8, WSPR). LBT protects a conventional occupant;
    it does not protect a weak-signal one, and the station's operator notice says so.
    """
    floor = DEFAULT_LADDER[rung].snr_floor_db
    link, lead, noisy = _burst_at(rung, floor, 4242)
    d = _det_for(link)
    d.update(lead)
    d.update(noisy)
    assert not d.busy, (f"rung {rung} at {floor:+.1f} dB@4k read BUSY — if this ever passes the "
                        f"detector has gained processing gain it was not designed with, and the "
                        f"operator notice that states the limit is now wrong")


# --------------------------------------------------------------------------------------- #
# The two invariants that are this module's deviations from the incumbents.
# --------------------------------------------------------------------------------------- #
def test_a_long_transmission_does_not_become_the_noise_floor():
    """Invariant 2.8(b): the EMA is frozen under energy.

    `arq.streaming_rx._CarrierTracker` measured the cost of the alternative — a floor that
    converged ON a burst by 8.0 s, after which 3 of 8 frames were lost. Here: 60 s of continuous
    carrier must still read BUSY at the end, with the floor unmoved.
    """
    d = _det()
    rng = np.random.default_rng(3)
    d.update(rng.normal(0.0, 1.0, int(20.0 * FS)))          # converge the floor on quiet
    floor_before = d.floor_db
    assert not d.busy
    d.update(rng.normal(0.0, 10.0 ** (12.0 / 20.0), int(60.0 * FS)))
    assert d.busy, "a 60 s carrier stopped reading BUSY — the floor absorbed it"
    assert d.floor_db == pytest.approx(floor_before, abs=1e-9), "the floor moved under a carrier"


def test_a_persistent_step_in_the_band_floor_releases_rather_than_muting_forever():
    """The bound on the freeze. Measured without it: BUSY for the whole 900 s and never released.

    A floor that STEPS -- an AGC change, a switching supply, a neighbour's splatter that turns on
    and stays on -- is not somebody transmitting, and `TurnSession._channel_is_busy` already
    refuses courtesy that can brick the station.
    """
    d = _det(max_busy_s=20.0)
    rng = np.random.default_rng(13)
    d.update(rng.normal(0.0, 1.0, int(30.0 * FS)))
    assert not d.busy
    d.update(rng.normal(0.0, 10.0 ** (12.0 / 20.0), int(15.0 * FS)))
    assert d.busy, "the step was not detected at all"
    d.update(rng.normal(0.0, 10.0 ** (12.0 / 20.0), int(30.0 * FS)))
    assert not d.busy, "a persistent floor step mutes the station indefinitely"
    assert d.rebaselines == 1
    assert d.floor_db > 0.0


# --------------------------------------------------------------------------------------- #
# Debounce and hang: the two time constants, each with the failure it prevents.
# --------------------------------------------------------------------------------------- #
def test_an_impulse_does_not_declare_the_channel_busy():
    """A static crash or a relay click is not an occupant. `on_debounce_s` is what says so."""
    d = _det()
    rng = np.random.default_rng(5)
    d.update(rng.normal(0.0, 1.0, int(20.0 * FS)))
    d.update(rng.normal(0.0, 100.0, int(0.05 * FS)))        # 50 ms, under the 0.30 s debounce
    d.update(rng.normal(0.0, 1.0, int(2.0 * FS)))
    assert not d.busy


def test_an_inter_frame_gap_does_not_release_a_busy_channel():
    """`hang_s`: a neighbour's ARQ turn has gaps in it and is not over."""
    d = _det()
    rng = np.random.default_rng(7)
    hot = 10.0 ** (12.0 / 20.0)
    d.update(rng.normal(0.0, 1.0, int(20.0 * FS)))
    d.update(rng.normal(0.0, hot, int(2.0 * FS)))
    assert d.busy
    d.update(rng.normal(0.0, 1.0, int(0.5 * FS)))           # a gap shorter than hang_s
    assert d.busy, "released on an inter-frame gap"
    d.update(rng.normal(0.0, 1.0, int(3.0 * FS)))           # genuinely over
    assert not d.busy


# --------------------------------------------------------------------------------------- #
# Wiring, and the input contract.
# --------------------------------------------------------------------------------------- #
def test_the_callback_is_what_turnsession_expects_and_defers_a_connect():
    """End to end: the sensor's callback drives the FSM gate built for A8."""
    from arq.turn import TurnConfig, TurnRole, TurnSession

    d = _det()
    rng = np.random.default_rng(9)
    d.update(rng.normal(0.0, 1.0, int(20.0 * FS)))
    d.update(rng.normal(0.0, 10.0 ** (12.0 / 20.0), int(2.0 * FS)))
    assert d.busy

    sess = TurnSession(TurnRole.INITIATOR, data=b"hello there", session_id=7,
                       config=TurnConfig(channel_busy=d.callback()))
    action = sess.start()
    assert not action.frames, "keyed a CONNECT into an occupied channel"
    assert sess.lbt_deferrals == 1


def test_nonsense_input_raises_rather_than_reading_clear():
    """Fail-open belongs in the FSM, not here: a mis-wiring must be visible in a test."""
    d = _det()
    with pytest.raises(ValueError):
        d.update(np.array([0.0, np.nan, 1.0]))
    with pytest.raises(ValueError):
        ChannelBusyDetector(fs=FS, band_hz=(2000.0, 500.0))
    with pytest.raises(ValueError):
        ChannelBusyDetector(fs=FS, band_hz=(300.0, 9000.0))
    with pytest.raises(ValueError):
        ChannelBusyDetector(fs=FS, band_hz=BAND, threshold_db=1.0, hysteresis_db=3.0)


def _ramp_window(start_in_burst: bool, fs=48000.0, seconds=6.0, snr_db=20.0, seed=5):
    """Band noise plus a peer's calibration ramp: 1500 Hz bursts 1.6 s on, 1.2 s off (the station's ramp shape)."""
    rng = np.random.default_rng(seed)
    n = int(seconds * fs)
    x = rng.standard_normal(n) * 0.01
    t = np.arange(n) / fs
    on = ((t + (0.0 if start_in_burst else 1.6)) % 2.8) < 1.6
    amp = 0.01 * np.sqrt(2.0) * 10 ** (snr_db / 20) * np.sqrt(48000.0 / 3000.0) / 4
    return x + on * amp * np.sin(2 * np.pi * 1500.0 * t)


def test_a_one_shot_window_hears_a_peers_ramp_even_when_it_opens_mid_burst():
    """The ramp's listen-before-talk (bench 2026-10-21, session 184: a ramp keyed into the peer's CONNECT cost a
    CONNECT retry). A fresh EMA-seeded detector opened mid-burst takes the burst as its floor; the percentile floor
    does not, so both phases read busy, and band noise alone reads clear."""
    band = (300.0, 2700.0)
    for phase in (True, False):
        assert busy_in_window(_ramp_window(phase), 48000.0, band), phase
    quiet = np.random.default_rng(9).standard_normal(int(6.0 * 48000)) * 0.01
    assert not busy_in_window(quiet, 48000.0, band)
    # The mid-burst case is the one a plain first-poll floor misses: measured 2026-10-21 over 10 seeds, the plain
    # detector hears a mid-burst ramp 0-1/10 at 0-10 dB over the floor (10/10 only by 20 dB); the percentile
    # floor 10/10 at every level, and neither cries busy on band noise alone (0/10).
    assert busy_in_window(_ramp_window(True, snr_db=6.0), 48000.0, band)
    det = ChannelBusyDetector(fs=48000.0, band_hz=band)
    x = _ramp_window(True, snr_db=6.0)
    heard = False
    for i in range(0, x.size - det.poll_n + 1, det.poll_n):
        heard |= det.update(x[i:i + det.poll_n])
    assert not heard


@pytest.mark.parametrize("muted_level", [0.0, 1e-5])
def test_audio_received_while_we_were_keyed_does_not_become_the_floor(muted_level):
    """Defect 2026-11-13 (stack-sim, `moderate` fading): a station's first window after its own CONNECT began with 2.6 s
    received while it was keyed (the medium's exact zeros; a rig's muted receiver). The floor seeded there, every later
    window of plain band noise read BUSY, and listen-before-talk deferred the CONNECT retries until the session gave up.
    A poll far below its window's median, or digital silence, is not the band."""
    fs = 48000.0
    rng = np.random.default_rng(3)
    d = ChannelBusyDetector(fs=fs, band_hz=(300.0, 2700.0))
    first = np.concatenate([muted_level * rng.standard_normal(int(2.6 * fs)), 0.01 * rng.standard_normal(int(4.1 * fs))])
    d.update(first)
    assert d.muted_polls >= 25
    assert not any(d.update(0.01 * rng.standard_normal(int(15 * fs))) for _ in range(4))
    # ...and a neighbour keying afterwards is still seen.
    t = np.arange(int(3 * fs)) / fs
    assert d.update(0.01 * rng.standard_normal(t.size) + 0.05 * np.sin(2 * np.pi * 1500.0 * t))
