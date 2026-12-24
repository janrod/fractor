"""Tests for the GUI's discovery heuristics — the ranking/suggestion logic that
turns a raw device sweep into a suggested config. Pure functions, no hardware:
these assert the *decisions* (which device wins, split-codec pairing, rigctl
parsing), which is the part a wrong answer would silently mis-key the radio on.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import discovery as d  # noqa: E402


def _audio(index, name, inputs=1, outputs=1):
    p = d.AudioPort(index=index, name=name, inputs=inputs, outputs=outputs)
    p.score = d.score_audio(p)
    return p


def test_digirig_beats_builtin():
    devs = [_audio(0, "MacBook Pro Microphone", inputs=1, outputs=0),
            _audio(1, "MacBook Pro Speakers", inputs=0, outputs=2),
            _audio(2, "Digirig")]
    in_idx, out_idx, _ = d.suggest_audio(devs)
    assert in_idx == 2 and out_idx == 2


def test_usb_codec_beats_bluetooth_and_builtin():
    devs = [_audio(0, "AirPods Pro"),
            _audio(1, "USB Audio CODEC"),
            _audio(2, "Built-in Microphone", inputs=1, outputs=0)]
    in_idx, _, _ = d.suggest_audio(devs)
    assert in_idx == 1


def test_split_codec_pairs_adjacent_output():
    # IC-7300 style: input-only codec at 3, output-only sibling at 4.
    devs = [_audio(3, "USB Audio CODEC", inputs=2, outputs=0),
            _audio(4, "USB Audio CODEC", inputs=0, outputs=2)]
    in_idx, out_idx, notes = d.suggest_audio(devs)
    assert in_idx == 3 and out_idx == 4
    assert any("split codec" in n for n in notes)


def test_split_codec_no_sibling_leaves_output_manual():
    devs = [_audio(3, "USB Audio CODEC", inputs=2, outputs=0)]
    in_idx, out_idx, notes = d.suggest_audio(devs)
    assert in_idx == 3 and out_idx is None
    assert any("manually" in n for n in notes)


def test_no_input_device_is_flagged():
    devs = [_audio(0, "Speakers", inputs=0, outputs=2)]
    in_idx, out_idx, notes = d.suggest_audio(devs)
    assert in_idx is None and out_idx is None and notes


def test_only_junk_devices_scores_nonpositive_and_warns():
    devs = [_audio(0, "MacBook Pro Microphone", inputs=1, outputs=0)]
    in_idx, _, notes = d.suggest_audio(devs)
    assert in_idx == 0  # still returns the best available…
    assert any("radio-looking" in n for n in notes)  # …but says it's a guess


def _serial(dev, desc="", mfg=""):
    p = d.SerialPort(device=dev, description=desc, manufacturer=mfg)
    p.score = d.score_serial(p)
    return p


def test_serial_prefers_cp210x_over_bluetooth():
    ports = [_serial("/dev/cu.Bluetooth-Incoming-Port"),
             _serial("/dev/cu.usbserial-0001", "CP2102 USB to UART", "Silicon Labs")]
    assert d.suggest_serial(ports) == "/dev/cu.usbserial-0001"


def test_serial_none_when_all_junk():
    ports = [_serial("/dev/cu.Bluetooth-Incoming-Port"),
             _serial("/dev/cu.debug-console")]
    assert d.suggest_serial(ports) is None


def test_parse_rigctl_list():
    text = (" Rig #  Mfg           Model        Version    Status\n"
            "  1     Hamlib        Dummy        20240301   Stable\n"
            "  3073  Icom          IC-7300      20231228   Stable\n"
            "  2     Yaesu         FT-991       20220101   Beta\n")
    models = d.parse_rigctl_list(text)
    nums = {m.number for m in models}
    assert 3073 in nums and 1 in nums and 2 in nums
    ic = next(m for m in models if m.number == 3073)
    assert ic.mfg == "Icom" and ic.model == "IC-7300"


def test_parse_rigctl_ignores_noise():
    assert d.parse_rigctl_list("garbage\nno digits here\n") == []


def test_parse_caps_reads_capability_flags():
    text = ("Can set Frequency:\tY\n"
            "Can set Mode:\tY\n"
            "Can set PTT:\tY\n"
            "Can set VFO:\tN\n"
            "Mode list:\tAM CW USB LSB RTTY FM PKTUSB PKTLSB\n")
    caps = d.parse_caps(text)
    assert caps.can_set_freq and caps.can_set_mode and caps.can_set_ptt
    assert "PKTUSB" in caps.modes and "PKTLSB" in caps.modes


def test_parse_caps_handles_unsupported():
    caps = d.parse_caps("Can set Frequency:\tN\nCan set Mode:\tN\nCan set PTT:\tN\n")
    assert not (caps.can_set_freq or caps.can_set_mode or caps.can_set_ptt)


def test_rigctl_args_hardware_ptt_and_civaddr():
    # the exact rigctl invocation the GUI's PTT test / probe builds
    args = d._rigctl_args("3073", "/dev/cu.usb", baud=115200,
                          ptt_type="RTS", ptt_port="/dev/cu.ptt", civaddr=0x94)
    assert args[args.index("-P") + 1] == "RTS"
    assert args[args.index("-p") + 1] == "/dev/cu.ptt"
    assert args[args.index("-c") + 1] == str(0x94)


def test_rigctl_args_rig_ptt_omits_P():
    # CAT (RIG) PTT must not pass -P — that would force a hardware line
    args = d._rigctl_args("3073", "/dev/cu.usb", ptt_type="RIG")
    assert "-P" not in args
