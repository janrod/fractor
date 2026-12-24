"""R1 drive calibration (`prd_drive_calibration_2026-10-18.md`): the rule against the Step 0 readings.

The ALC series are the FTX-1F's measured ones (`drive_step0_2026-10-18.md`, `RF-bench`); the expected picks
are the drives R1 chose there, every one measured clean (2640 Hz at -26 dB).
"""
from __future__ import annotations

import numpy as np
import pytest

from radio import drive_calibration as dc
from radio.drive_calibration import JUMP, LADDER, calibrate, pick_r1, pick_r3

FLOOR = 0.078125
# (peak, ALC) per Step 0 series, up to and including the first step off the floor.
RUNG8_P06 = [(0.02, FLOOR), (0.03, FLOOR), (0.045, FLOOR), (0.066, 1.0)]
RUNG0_P06 = [(0.02, FLOOR), (0.03, FLOOR), (0.045, FLOOR), (0.066, 0.9375)]
RUNG8_P10 = [(0.02, FLOOR), (0.03, FLOOR), (0.045, FLOOR), (0.066, FLOOR), (0.10, 1.0)]
RUNG0_P10 = [(0.02, FLOOR), (0.03, FLOOR), (0.045, FLOOR), (0.066, FLOOR), (0.10, 0.828125)]


@pytest.mark.parametrize("series, want", [(RUNG8_P06, 0.045), (RUNG0_P06, 0.045),
                                          (RUNG8_P10, 0.066), (RUNG0_P10, 0.066)])
def test_r1_picks_the_step0_drives(series, want):
    assert pick_r1(series).peak == pytest.approx(want)


def test_limiting_at_the_lowest_drive_refuses():
    assert pick_r1([(0.02, 1.0), (0.03, 1.0)]).peak is None


def test_a_ladder_that_never_finds_the_knee_refuses():
    assert pick_r1([(p, FLOOR) for p in LADDER]).peak is None


def test_a_missing_reading_refuses():
    assert pick_r1([(0.02, FLOOR), (0.03, None)]).peak is None


class FakeRig:
    """ALC follows a knee: floor below ``knee``, 1.0 at or above it, read for the burst being keyed."""

    def __init__(self, knee):
        self.knee, self.current, self.keyed = knee, None, []

    def get_level(self, name):
        assert name == "ALC"
        return 1.0 if self.current >= self.knee else FLOOR


def test_calibrate_keys_up_to_the_onset_and_no_further():
    rig = FakeRig(knee=0.066)

    def transact(audio, fs, r, dev):
        r.current = audio                      # the "audio" stands for its peak here
        r.keyed.append(audio)
        import time; time.sleep(0.05)          # the meter is read inside the burst

    cal = calibrate(rig, None, lambda p: p, 48000.0, transact=transact, read_at_s=0.01, log=lambda m: None)
    assert cal.peak == pytest.approx(0.045)
    assert rig.keyed == [0.02, 0.03, 0.045, 0.066]        # stopped at the first step off the floor


def test_the_default_read_falls_inside_the_modulation_not_in_the_lead_silence():
    """Defect 2026-10-22 (`RF-bench` session 190): a fixed 0.5 s read landed in the burst's lead silence on the
    FTX-1F, so its ALC read the resting floor at every drive at 10 W. The default read is halfway through each
    step's own burst. Here a 0.4 s burst whose modulation runs 0.1-0.4 s: the meter deflects only then."""
    import time
    import numpy as np
    fs = 1000.0

    class TimedRig:
        def __init__(self):
            self.t0 = None

        def get_level(self, name):
            dt = time.monotonic() - self.t0
            return 1.0 if 0.1 <= dt <= 0.4 else FLOOR

    rig = TimedRig()

    def transact(audio, fs_, r, dev):
        r.t0 = time.monotonic()
        time.sleep(len(audio) / fs_)

    burst = lambda p: np.zeros(int(0.4 * fs))  # noqa: E731
    cal = calibrate(rig, None, burst, fs, transact=transact, ladder=(0.02, 0.03), log=lambda m: None)
    assert all(a == 1.0 for _p, a in cal.readings), "a default read missed the modulation"
    old = calibrate(rig, None, burst, fs, transact=transact, ladder=(0.02, 0.03), read_at_s=0.5,
                    log=lambda m: None)                       # the pre-fix fixed read: after this burst
    assert all(a == FLOOR for _p, a in old.readings)


# ---- R3 (option 2, owner 2026-10-18; PRD §6): cap only where the ALC compresses abruptly ----------- #
# The IC-7300's measured ramp (`p_emit_ic7300_2026-10-18.md`, `RF-bench`): gradual, clean at every drive.
IC7300_FULL = [(0.02, 0.191667), (0.03, 0.316667), (0.045, 0.458333), (0.066, 0.6), (0.10, 0.758333),
               (0.15, 0.908333), (0.22, 1.0), (0.32, 1.0)]
IC7300_AS_KEYED = IC7300_FULL[:3]          # the station's ramp stops at the first step off the floor


@pytest.mark.parametrize("series, want", [(RUNG8_P06, 0.045), (RUNG0_P06, 0.045),
                                          (RUNG8_P10, 0.066), (RUNG0_P10, 0.066)])
def test_r3_caps_the_ftx1f_exactly_as_r1(series, want):
    """F3: an abrupt ALC (the FTX-1F's 0.078 -> 0.83-1.0 in one step) is capped where R1 caps it."""
    cal = pick_r3(series)
    assert cal.peak == pytest.approx(want) and not cal.uncapped
    assert cal.peak == pick_r1(series).peak


@pytest.mark.parametrize("series", [IC7300_FULL, IC7300_AS_KEYED])
def test_r3_leaves_a_gradual_alc_uncapped(series):
    """F2: the IC-7300's ALC rises in steps of at most 0.16, so R3 keys its natural drive (R1 would pick 0.03)."""
    cal = pick_r3(series)
    assert cal.uncapped and cal.peak is None
    assert pick_r1(series).peak == pytest.approx(0.03)


def test_the_jump_threshold_keeps_a_2x_margin_on_both_rigs():
    """F4 (as amended): the smallest abrupt step measured >= 2 x JUMP, and JUMP >= 2 x the largest gradual step."""
    abrupt = min(b[1] - a[1] for s in (RUNG8_P06, RUNG0_P06, RUNG8_P10, RUNG0_P10) for a, b in zip(s, s[1:])
                 if b[1] - a[1] > 0.3)
    gradual = max(b[1] - a[1] for a, b in zip(IC7300_FULL, IC7300_FULL[1:]))
    assert abrupt >= 2 * JUMP and JUMP >= 2 * gradual, (abrupt, JUMP, gradual)


def test_r3_keeps_r1s_refusals():
    """A ladder that never leaves the floor, or a missing reading, still refuses under R3."""
    flat = [(p, FLOOR) for p in LADDER]
    assert pick_r3(flat).peak is None and not pick_r3(flat).uncapped
    assert pick_r3([(0.02, FLOOR), (0.03, None)]).peak is None


def test_the_family_keeps_r3s_drive_and_rung_15_takes_its_own():
    """A13 (owner 2026-12-11): SP-4's whole-family cap is retired. R3's decision stands for the coherent family (the
    IC-7300 at its natural drive, an abrupt-ALC rig at its own pick); rung 15 keys R1's linear pick on its own."""
    import pytest as _pt
    st = _pt.importorskip("scripts.stations.station_v0_03")
    assert st._coherent_drive(pick_r3(IC7300_AS_KEYED)) == (None, True)
    assert dc.top_rung_peak(pick_r3(IC7300_AS_KEYED)) == _pt.approx(0.03)
    peak, natural = st._coherent_drive(pick_r3(RUNG8_P06))
    assert peak == _pt.approx(0.045) and not natural


def _ns(**k):
    import argparse
    return argparse.Namespace(**{"top_rung": True, "tx_peak": None, **k})


def test_calibrated_means_a_stored_drive_a_ramp_or_tx_peak():
    """A13 §3 item 3: anything else is limp mode (L0's safe peak, `--no-calibrate-drive` with no table)."""
    import pytest as _pt
    st = _pt.importorskip("scripts.stations.station_v0_03")
    assert st._drive_is_calibrated(_ns(), "table") and st._drive_is_calibrated(_ns(), "ramp")
    assert st._drive_is_calibrated(_ns(tx_peak=0.05), None) and st._drive_is_calibrated(_ns(tx_peak=0.05), "safe")
    assert not st._drive_is_calibrated(_ns(), "safe") and not st._drive_is_calibrated(_ns(), None)


def test_the_top_rung_is_on_by_default_only_where_its_own_drive_costs_little():
    """A13 Step 2: bit 6 by default in a calibrated station (`--no-top-rung` the opt-out), needing rung 15's own drive
    and a measured drop within TOP_RUNG_MAX_DROP_DB (rung 15's 1 dB step-up margin, so the receiver's price is wrong
    by no more than that); `--tx-peak`, one drive for every rung, qualifies; the safe peak never does (L0)."""
    import pytest as _pt
    st = _pt.importorskip("scripts.stations.station_v0_03")
    ok = {"top_peak": 0.03, "d_db": 0.6}
    assert st._flies_top_rung(_ns(), "ramp", ok) and st._flies_top_rung(_ns(), "table", ok)
    assert not st._flies_top_rung(_ns(top_rung=False), "ramp", ok)                      # the opt-out
    assert not st._flies_top_rung(_ns(), "ramp", {"top_peak": 0.03, "d_db": 3.3})        # the IC-7300's 17 dB
    assert not st._flies_top_rung(_ns(), "ramp", {"top_peak": 0.03, "d_db": None})       # a missing reading
    assert not st._flies_top_rung(_ns(), "table", {"peak": 0.07})                        # a table from before
    assert not st._flies_top_rung(_ns(), "safe", ok) and not st._flies_top_rung(_ns(), None, ok)   # limp (L0)
    assert st._flies_top_rung(_ns(tx_peak=0.05), None, {})
    assert not st._flies_top_rung(_ns(tx_peak=0.05, top_rung=False), None, {})


class _MeterRig:
    """A rig whose ALC and output-power meters follow the peak being keyed (A13 Step 1, the per-rung drive)."""

    def __init__(self, alc_of, watts_of):
        import threading
        self.alc_of, self.watts_of, self.current, self.keyed = alc_of, watts_of, 0.0, []
        self.keying = threading.Event()     # set while a step is keyed, so a meter read never sees the last step

    def get_level(self, name):
        self.keying.wait(2.0)
        if name == "ALC":
            return self.alc_of(self.current)
        if name == "RFPOWER_METER_WATTS":
            return self.watts_of(self.current)
        return None


def _ramp(rig, **kw):
    import time as _t
    from radio import drive_calibration as dc

    def transact(audio, fs, r, d):
        r.current = float(np.max(np.abs(audio)))
        r.keyed.append(round(r.current, 3))
        r.keying.set()
        _t.sleep(0.08)
        r.keying.clear()
    return dc.calibrate(rig, None, lambda p: np.full(100, p), 1000.0, transact=transact, rule=dc.pick_r3,
                        read_at_s=0.02, log=lambda *_: None, **kw)


def _gradual_alc(p):        # the IC-7300's form: off its floor at 0.066, never a jump of 0.35
    return {0.02: 0.0, 0.03: 0.0, 0.045: 0.1, 0.066: 0.25}.get(round(p, 3), 0.4)


def _watts(p):              # linear in power up to 50 W, then held there
    return min(50.0, 50.0 * (p / 0.066) ** 2)


def test_a_gradual_rig_keys_its_natural_drive_once_and_measures_the_power_drop():
    """A13 Step 1 (prd_calibrated_default_2026-12-11.md §3 item 2): with power read, a gradual-ALC rig keys one more
    step at its natural drive, and d is the output-power drop from there to R1's linear pick."""
    from radio import drive_calibration as dc
    rig = _MeterRig(_gradual_alc, _watts)
    cal = _ramp(rig, read_power=True, natural_audio=np.full(100, 0.3))
    assert cal.uncapped and rig.keyed == [0.02, 0.03, 0.045, 0.066, 0.3]
    assert len(cal.power) == 4 and cal.natural_power == 50.0
    assert dc.top_rung_peak(cal) == 0.045
    assert dc.power_drop_db(cal) == pytest.approx(10 * np.log10(50.0 / _watts(0.045)), abs=1e-6)


def test_without_power_reads_the_ramp_is_unchanged():
    from radio import drive_calibration as dc
    rig = _MeterRig(_gradual_alc, _watts)
    cal = _ramp(rig)
    assert rig.keyed == [0.02, 0.03, 0.045, 0.066] and cal.power == [] and cal.natural_power is None
    assert dc.power_drop_db(cal) is None


def test_an_abrupt_rig_flies_the_top_rung_at_its_cap_with_no_drop():
    """The FTX-1F's form: R3 caps at R1's pick, so the family and rung 15 key the same drive and d is 0; nothing above
    the onset is keyed again."""
    from radio import drive_calibration as dc
    rig = _MeterRig(lambda p: {0.02: 0.08, 0.03: 0.08, 0.045: 0.08}.get(round(p, 3), 0.9), _watts)
    cal = _ramp(rig, read_power=True, natural_audio=np.full(100, 0.3))
    assert not cal.uncapped and cal.peak == 0.045 and rig.keyed == [0.02, 0.03, 0.045, 0.066]
    assert dc.top_rung_peak(cal) == 0.045 and dc.power_drop_db(cal) == 0.0


def test_a_missing_power_reading_measures_no_drop():
    from radio import drive_calibration as dc
    rig = _MeterRig(_gradual_alc, lambda p: None)
    cal = _ramp(rig, read_power=True, natural_audio=np.full(100, 0.3))
    assert dc.power_drop_db(cal) is None


def test_a_meter_that_reads_less_power_at_a_higher_drive_measures_no_drop():
    """RF-bench 2026-12-11 (s479): the IC-7300's meter at 4.7 W read 0.24, 0.0, 1.19, 0.48 W up the ramp and 0.95 W at
    the natural drive. Power does not fall as drive rises, so d is unknown and rung 15 stays off; clamping the negative
    ratio to 0 granted it."""
    from radio import drive_calibration as dc
    seen = {0.02: 0.238, 0.03: 0.0, 0.045: 1.19, 0.066: 0.476}
    rig = _MeterRig(_gradual_alc, lambda p: seen.get(round(p, 3), 0.952))
    cal = _ramp(rig, read_power=True, natural_audio=np.full(100, 0.3))
    assert cal.uncapped and dc.top_rung_peak(cal) == 0.045
    assert dc.power_drop_db(cal) is None


def test_a_rig_flat_in_compression_still_measures_its_drop():
    """Within the meter's slack a reading equal to, or a little under, R1's step's is a flat top, not a broken meter."""
    from radio import drive_calibration as dc
    seen = {0.02: 1.0, 0.03: 2.0, 0.045: 4.0, 0.066: 3.8}
    rig = _MeterRig(_gradual_alc, lambda p: seen.get(round(p, 3), 4.0))
    cal = _ramp(rig, read_power=True, natural_audio=np.full(100, 0.3))
    assert dc.power_drop_db(cal) == pytest.approx(0.0, abs=1e-9)


def test_a_ramp_that_never_moves_the_alc_points_at_the_sound_cards_volume():
    """linux-box, 2026-12-16 (`RF-bench`): the codec's mixer at -23 dB left the ALC on its floor to the ladder's top and
    the refusal said "set --tx-peak by the ALC meter"; the cure was the sound card's output volume."""
    from radio.drive_calibration import LADDER, NO_KNEE, no_safe_drive_advice, pick_r1
    cal = pick_r1([(p, 0.078125) for p in LADDER])
    assert cal.peak is None and cal.reason == NO_KNEE
    assert "output volume to 100%" in no_safe_drive_advice(cal.reason)
    assert no_safe_drive_advice("the ALC meter did not answer on every step") == "set --tx-peak by the ALC meter"
