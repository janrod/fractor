"""Choosing the radio fills the connection (owner request 2026-10-04): rig_profile + caps."""
from __future__ import annotations

import sys
from pathlib import Path

GUI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GUI))

import discovery  # noqa: E402
import rig_profile  # noqa: E402
from config_store import StationConfig  # noqa: E402

CAPS_7300 = """Caps dump for model: 3073
Serial speed: 4800..115200 baud, 8N1, ctrl=NONE
Can set Frequency: Y
Can set Mode: Y
Can set PTT: Y
Mode list: AM CW USB LSB RTTY FM CWR RTTYR PKTLSB PKTUSB FM-D AM-D
"""


def test_caps_parse_the_serial_speed_range():
    c = discovery.parse_caps(CAPS_7300)
    assert (c.serial_min, c.serial_max) == (4800, 115200)
    assert "PKTUSB" in c.modes and c.can_set_ptt


def test_proven_radios_use_the_settings_that_flew():
    p = rig_profile.profile_for(3073)
    assert p.values == {"rig_baud": "115200", "civaddr": "0x94", "set_mode": "PKTUSB",
                        "ptt_method": "rig"}
    assert set(p.source.values()) == {"proven"} and p.note == ""   # rig notes live in the docs (owner 2026-12-06)
    assert rig_profile.profile_for(1051).values["rig_baud"] == "38400"


def test_any_other_radio_is_filled_from_hamlibs_table():
    caps = discovery.parse_caps(CAPS_7300.replace("3073", "9999"))
    p = rig_profile.profile_for(9999, caps)
    assert p.values["rig_baud"] == "115200" and p.source["rig_baud"] == "hamlib"
    assert p.values["set_mode"] == "PKTUSB" and p.values["ptt_method"] == "rig"
    assert p.values["civaddr"] == "", "no CI-V stated by Hamlib -> leave Hamlib's default"


def test_no_data_mode_and_no_cat_ptt_are_said_not_guessed():
    caps = discovery.parse_caps("Serial speed: 1200..9600 baud\nCan set PTT: N\n"
                                "Mode list: AM CW USB LSB\n")
    p = rig_profile.profile_for(9998, caps)
    assert p.values["set_mode"] == "" and p.values["ptt_method"] == "rts"
    assert "data mode" in p.note


def test_summary_line():
    cfg = StationConfig(rig_model="3073", rig_baud="115200", civaddr="0x94",
                        set_mode="PKTUSB", ptt_method="rig")
    assert rig_profile.summary(cfg) == "Hamlib 3073 · 115200 baud · CI-V 0x94 · PKTUSB · CAT PTT"
    assert "VOX" in rig_profile.summary(StationConfig(ptt_method="vox"))


# --- BACKLOG A6: a proven radio the installed Hamlib predates ---------------------------------------------------------
# Ubuntu 26.04 ships Hamlib 4.6.5, whose model table has no FTX-1 (RIG_MODEL_FTX1, 1051, first in 4.7.0; read in the
# 4.6.5 and 4.7.0 sources 2026-12-12). The console offers its proven radios whatever Hamlib is installed, so it must say
# which one the installed Hamlib cannot drive, and why.

class _M:
    def __init__(self, number, mfg="", model=""):
        self.number, self.mfg, self.model = number, mfg, model


def test_hamlib_version_reads_rigctls_first_line():
    assert rig_profile.hamlib_version("rigctl Hamlib 4.7.2 2026-06-21T13:07:37Z SHA=40f63488f 64-bit") == "4.7.2"
    assert rig_profile.hamlib_version("rigctl Hamlib 4.6.5") == "4.6.5"
    assert rig_profile.hamlib_version("rigctl error: boom") == ""
    assert rig_profile.hamlib_version(None) == ""


def test_a_model_in_the_table_has_no_gap():
    assert rig_profile.hamlib_gap(1051, [_M(1), _M(1051), _M(3073)], "rigctl Hamlib 4.7.2") == ""


def test_an_unread_table_claims_nothing():
    # rigctl missing or sick: the picker still offers the proven radios, without a verdict
    assert rig_profile.hamlib_gap(1051, [], "rigctl Hamlib 4.6.5") == ""


def test_the_ftx1_on_hamlib_4_6_5_names_the_version_it_needs():
    gap = rig_profile.hamlib_gap(1051, [_M(1), _M(3073)], "rigctl Hamlib 4.6.5")
    assert gap == "not in this Hamlib (4.6.5); needs Hamlib 4.7 or later"


def test_the_ftx1_on_hamlib_4_6_5_is_refused_though_its_number_is_another_radio_there():
    # Ubuntu 26.04's Hamlib 4.6.5 lists model 1051 as the Guohe Q900 (RIG_MODEL_Q900 = RIG_MAKE_MODEL(RIG_YAESU, 51));
    # the FTX-1 took 1051 in 4.7.0. A table check alone saw "1051" and said nothing.
    gap = rig_profile.hamlib_gap(1051, [_M(1), _M(1051, "Guohe", "Q900"), _M(3073)], "rigctl Hamlib 4.6.5")
    assert gap == "not in this Hamlib (4.6.5); its model 1051 is the Guohe Q900; needs Hamlib 4.7 or later"


def test_a_new_enough_hamlib_with_the_model_has_no_gap():
    assert rig_profile.hamlib_gap(1051, [_M(1051, "Yaesu", "FTX-1")], "rigctl Hamlib 4.7.0") == ""
    assert rig_profile.hamlib_gap(1051, [_M(1051, "Yaesu", "FTX-1")], "rigctl Hamlib 4.10.1") == ""


def test_a_missing_model_without_a_known_minimum_says_only_that():
    assert rig_profile.hamlib_gap(3073, [_M(1)], "rigctl Hamlib 4.6.5") == "not in this Hamlib (4.6.5)"
