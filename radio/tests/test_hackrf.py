"""Tests for the HackRF safety layer (radio.hackrf).

The pad guarantee is a safety-critical decision, so it is tested against the corners
of the RF envelope (damage line, safe line, recommended pad) rather than trusted by
inspection — a regression here could authorise a transmit that damages a receiver.
"""

from __future__ import annotations

import pytest

from radio.hackrf import (
    HACKRF_RX_DAMAGE_DBM,
    HACKRF_RX_SAFE_DBM,
    HACKRF_TX_DBM_MAX,
    MIN_PAD_DB_TO_ARM,
    RECOMMENDED_PAD_DB,
    HackRFDevice,
    HackRFInfo,
    TxArmError,
    TxInterlock,
    evaluate_pad,
    evaluate_radiated,
    free_space_path_loss_db,
    parse_hackrf_info,
)


# --- the physics gate ------------------------------------------------------- #
def test_recommended_pad_is_safe_and_arms():
    v = evaluate_pad(RECOMMENDED_PAD_DB)
    assert v.level == "SAFE"
    assert v.arm_ok
    assert v.worst_rx_dbm == pytest.approx(HACKRF_TX_DBM_MAX - RECOMMENDED_PAD_DB)  # -25
    assert v.margin_to_damage_db == pytest.approx(25.0)  # 25 dB below the damage line
    assert v.margin_to_safe_db == pytest.approx(5.0)     # 5 dB below the safe line


def test_min_pad_sits_exactly_on_the_safe_line_and_still_arms():
    # pad == TX_max − SAFE lands the worst-case RX exactly on the safe line: allowed.
    v = evaluate_pad(MIN_PAD_DB_TO_ARM)
    assert v.worst_rx_dbm == pytest.approx(HACKRF_RX_SAFE_DBM)
    assert v.arm_ok and v.level == "SAFE"


def test_just_under_min_pad_is_marginal_and_blocked():
    v = evaluate_pad(MIN_PAD_DB_TO_ARM - 1.0)
    assert not v.arm_ok
    assert v.level == "MARGINAL"          # above safe, still below damage
    assert v.worst_rx_dbm < HACKRF_RX_DAMAGE_DBM


def test_pad_at_damage_line_is_unsafe_and_blocked():
    # TX_max − pad == damage line: right at 0 dBm — never allowed.
    v = evaluate_pad(HACKRF_TX_DBM_MAX - HACKRF_RX_DAMAGE_DBM)
    assert not v.arm_ok
    assert v.level == "UNSAFE"
    assert v.worst_rx_dbm == pytest.approx(HACKRF_RX_DAMAGE_DBM)


def test_no_pad_would_destroy_the_rx():
    v = evaluate_pad(0.0)
    assert v.level == "UNSAFE" and not v.arm_ok
    assert v.worst_rx_dbm == pytest.approx(HACKRF_TX_DBM_MAX)  # +15 dBm straight in


def test_negative_pad_is_treated_as_none_and_blocked():
    v = evaluate_pad(-10.0)  # a typo must never read as extra attenuation
    assert not v.arm_ok
    assert v.worst_rx_dbm == pytest.approx(HACKRF_TX_DBM_MAX)


def test_stacking_pads_only_adds_margin():
    v = evaluate_pad(60.0)  # 40 + 20 stacked
    assert v.arm_ok
    assert v.worst_rx_dbm == pytest.approx(-45.0)
    assert v.margin_to_damage_db == pytest.approx(45.0)


# --- the radiated (whip-to-whip) guarantee ---------------------------------- #
def test_fspl_matches_friis_and_scales():
    # 2.4 GHz over 1 m ≈ 40 dB (the textbook figure); doubling distance adds ~6 dB.
    l1 = free_space_path_loss_db(2.45e9, 1.0)
    l2 = free_space_path_loss_db(2.45e9, 2.0)
    assert l1 == pytest.approx(40.2, abs=0.5)
    assert l2 - l1 == pytest.approx(6.02, abs=0.05)
    # Doubling frequency also adds ~6 dB.
    assert free_space_path_loss_db(4.9e9, 1.0) - l1 == pytest.approx(6.02, abs=0.05)


def test_2400mhz_at_2m_is_safe_and_arms():
    # The operator's actual setup: 2.4 GHz, 2 m apart — clears at worst-case max TX,
    # landing at ≈ the 40 dB pad's −25 dBm.
    v = evaluate_radiated(2.45e9, 2.0)
    assert v.arm_ok and v.level == "SAFE"
    assert v.worst_rx_dbm == pytest.approx(-25.0, abs=1.5)


def test_close_low_band_is_not_safe():
    # 144 MHz at 1 m couples near the damage line — must NOT clear.
    v = evaluate_radiated(144e6, 1.0)
    assert not v.arm_ok
    assert v.level in ("MARGINAL", "UNSAFE")


def test_more_distance_only_helps():
    near = evaluate_radiated(2.45e9, 1.0)
    far = evaluate_radiated(2.45e9, 3.0)
    assert far.worst_rx_dbm < near.worst_rx_dbm  # further = weaker = safer


def test_coupling_margin_is_pessimistic():
    # A positive coupling margin makes the worst-case RX higher (more conservative).
    lean = evaluate_radiated(2.45e9, 2.0, coupling_margin_db=0.0)
    fat = evaluate_radiated(2.45e9, 2.0, coupling_margin_db=6.0)
    assert fat.worst_rx_dbm > lean.worst_rx_dbm


# --- the TX interlock ------------------------------------------------------- #
def test_interlock_starts_disarmed_and_refuses_tx():
    lock = TxInterlock()
    assert not lock.armed
    with pytest.raises(TxArmError):
        lock.check_tx(tx_gain_db=10.0)


def test_interlock_arms_on_good_pad_then_permits_capped_tx():
    lock = TxInterlock(max_tx_gain_db=30.0)
    v = lock.arm(RECOMMENDED_PAD_DB)
    assert lock.armed and v.arm_ok
    lock.check_tx(tx_gain_db=20.0)      # within cap → no raise
    with pytest.raises(TxArmError):
        lock.check_tx(tx_gain_db=40.0)  # over the cap → blocked even when armed


def test_interlock_refuses_to_arm_on_insufficient_pad():
    lock = TxInterlock()
    with pytest.raises(TxArmError):
        lock.arm(20.0)                  # only 20 dB → worst case -5 dBm, unsafe
    assert not lock.armed               # stays receive-only after a failed arm


def test_interlock_amp_gated_off_by_default():
    lock = TxInterlock()
    lock.arm(RECOMMENDED_PAD_DB)
    with pytest.raises(TxArmError):
        lock.check_tx(tx_gain_db=10.0, amp=True)   # RF amp disabled
    lock.allow_amp = True
    lock.check_tx(tx_gain_db=10.0, amp=True)        # explicitly allowed → ok


def test_disarm_returns_to_receive_only():
    lock = TxInterlock()
    lock.arm(RECOMMENDED_PAD_DB)
    lock.disarm()
    with pytest.raises(TxArmError):
        lock.check_tx(tx_gain_db=5.0)


# --- hackrf_info parsing ---------------------------------------------------- #
_ONE = """\
hackrf_info version: 2023.01.1
libhackrf version: 2023.01.1 (0.9)
Found HackRF
Index: 0
Serial number: 0000000000000000457863dc2b4f4f5f
Board ID Number: 2 (HackRF One)
Firmware Version: 2021.03.1 (api:1.04)
Part ID Number: 0xa000cb3c 0x005f4f4f
"""

_TWO = _ONE + """\
Found HackRF
Index: 1
Serial number: 00000000000000009f77c0dc2f3a1e10
Board ID Number: 2 (HackRF One)
Firmware Version: 2021.03.1 (api:1.04)
Part ID Number: 0xa000cb3c 0x002f1e10
"""


def test_parse_single_device():
    devs = parse_hackrf_info(_ONE)
    assert len(devs) == 1
    d = devs[0]
    assert d.serial == "0000000000000000457863dc2b4f4f5f"
    assert d.board_id == "2 (HackRF One)"
    assert d.firmware.startswith("2021.03.1")


def test_parse_two_devices_distinct_serials():
    devs = parse_hackrf_info(_TWO)
    assert len(devs) == 2
    assert devs[0].serial != devs[1].serial
    assert all(isinstance(d, HackRFInfo) for d in devs)


def test_parse_no_devices():
    assert parse_hackrf_info("hackrf_info version: x\nNo HackRF boards found.\n") == []


def test_device_info_uses_injected_runner():
    # HackRFDevice must not touch real hardware in a test: inject a fake runner.
    class R:
        returncode = 0
        stdout = _TWO
        stderr = ""

        def __call__(self, *a, **k):
            return self

    dev = HackRFDevice(runner=R())
    got = dev.info()
    assert len(got) == 2


def test_device_run_raises_on_nonzero():
    class R:
        returncode = 1
        stdout = ""
        stderr = "hackrf_open() failed"

        def __call__(self, *a, **k):
            return self

    with pytest.raises(RuntimeError, match="failed"):
        HackRFDevice(runner=R()).info()
