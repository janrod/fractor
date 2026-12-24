"""Numerical tests for scripts/incumbent_reference.py.

These tests validate against the *defining statistics* of the primary sources
(VARA spec rev 2.0.0 §5.1 table; SCS P4dragon manual §3.3) and the documented
conversion assumptions.  They are not "does it run" checks — each assertion is
tied to a specific value stated in a named source.

Run (from repo root):
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        .venv/bin/python -m pytest scripts/tests/test_incumbent_reference.py \\
        -q -o addopts=
"""
import sys
import os

# Ensure the repo root is on the path so the scripts package is importable.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import math
import pytest

from scripts.incumbent_reference import (
    build_record,
    PACTOR4,
    VARA_HF,
    _VARA_GEAR_TABLE_RAW,
    _vara_snr_estimate,
    _validate,
)


# ---------------------------------------------------------------------------
# PACTOR-4 — spec-stated constants (SCS P4dragon manual §3.3)
# ---------------------------------------------------------------------------

class TestPACTOR4SpecValues:
    """Every value here is a direct quotation from the SCS P4dragon manual §3.3."""

    def test_net_peak_bps_uncompressed(self):
        """§3.3: 'Max. 5512 bps (compression off, @ ca. +17 dB on AWGN channel)'."""
        assert PACTOR4["performance"]["net_bps_uncompressed_peak"] == 5512

    def test_net_peak_snr_awgn(self):
        """§3.3: '@ ca. +17 dB on AWGN channel'."""
        assert PACTOR4["performance"]["net_bps_uncompressed_peak_snr_awgn_db"] == 17

    def test_raw_uncoded_bps(self):
        """§3.3: 'Max. raw bit rate prior to protocol overhead: 9000 bps (uncoded)'."""
        assert PACTOR4["performance"]["raw_bps_uncoded"] == 9000

    def test_raw_coded_bps(self):
        """§3.3: '7500 bps (coded)'."""
        assert PACTOR4["performance"]["raw_bps_coded"] == 7500

    def test_min_snr_awgn(self):
        """§3.3: 'Minimum SNR: -19 dB required for maintaining a connection on AWGN channel.'"""
        assert PACTOR4["performance"]["min_snr_awgn_db"] == -19

    def test_pmc_compression_factor(self):
        """§3.3: 'PMC (compression factor: 1.9 on plain text data)'."""
        assert PACTOR4["performance"]["compressed_pmc_factor"] == 1.9

    def test_speed_levels(self):
        """§3.3: '10 speed levels'."""
        assert PACTOR4["phy"]["speed_levels"] == 10

    def test_symbol_rate(self):
        """§3.3: '1800 symbols/second'."""
        assert PACTOR4["phy"]["symbol_rate_bd"] == 1800

    def test_bandwidth_hz(self):
        """§3.3: '2400 Hz @ -40 dB'."""
        assert PACTOR4["phy"]["bandwidth_hz"] == 2400

    def test_cycle_s(self):
        """prior_art_arq.md: 1.25 s fixed synchronous cycle (0.96 + 0.12 + 0.17)."""
        assert PACTOR4["arq"]["cycle_s"] == 1.25

    def test_ack_duration_is_control_signal_not_idle_guard(self):
        """ACK duration = 0.12 s control signal, NOT the 0.17 s idle guard (review §3).

        prior_art_arq.md budgets the 1.25 s cycle as 0.96 s packet + 0.12 s
        control signal + 0.17 s idle reserved for propagation.  The ACK is the
        control signal (0.12 s); the 0.17 s is the idle guard.  A consumer reading
        ack_duration_s for an ACK-overhead comparison must get 0.12, not the guard.
        """
        assert PACTOR4["arq"]["ack_duration_s"] == 0.12

    def test_idle_guard_separate_from_ack(self):
        """The 0.17 s propagation reserve is exposed as idle_guard_s, distinct from the ACK."""
        assert PACTOR4["arq"]["idle_guard_s"] == 0.17
        assert PACTOR4["arq"]["idle_guard_s"] != PACTOR4["arq"]["ack_duration_s"]

    def test_cycle_terms_sum_to_cycle(self):
        """packet 0.96 + control 0.12 + idle 0.17 = 1.25 s (prior_art_arq.md budget)."""
        assert (
            0.96
            + PACTOR4["arq"]["ack_duration_s"]
            + PACTOR4["arq"]["idle_guard_s"]
        ) == pytest.approx(PACTOR4["arq"]["cycle_s"], abs=1e-9)

    def test_ack_duration_carries_not_public_caveat(self):
        """The P4 control-signal duration is not public; the field must flag the proxy."""
        assert "not-public" in PACTOR4["arq"]["ack_duration_caveat"]

    def test_window(self):
        """Stop-and-wait: window = 1 (synchronous cycle)."""
        assert PACTOR4["arq"]["window"] == 1

    def test_not_compressed(self):
        """Net peak rate must carry compressed=False."""
        assert PACTOR4["performance"]["compressed"] is False

    def test_evidence_class(self):
        """Must be 'their-spec' — manufacturer's own document."""
        assert PACTOR4["performance"]["evidence"] == "their-spec"

    def test_ref_bw_hz(self):
        """4 kHz reference bandwidth (documented assumption — Winlink convention)."""
        assert PACTOR4["performance"]["ref_bw_hz"] == 4000

    def test_per_level_rates_not_fabricated(self):
        """Per-level rates NOT in public manual; must be None, not invented."""
        assert PACTOR4["performance"]["per_level_rates"] is None

    def test_pmc_compressed_peak_sanity(self):
        """PMC peak ≈ 5512 * 1.9; check within ±100 bps rounding."""
        expected = 5512 * 1.9
        actual = PACTOR4["performance"]["net_bps_pmc_compressed_peak"]
        # Must be in the right ballpark; exact value documented in the code
        assert abs(actual - expected) < 150, (
            f"PMC compressed peak {actual} differs from 5512*1.9={expected:.0f} by "
            f"more than 150 bps — likely a transcription error"
        )

    def test_single_curve_point(self):
        """Only one spec-stated curve point; no invented interpolation."""
        curve = PACTOR4["snr_vs_rate_curve"]
        assert len(curve) == 1
        assert curve[0]["snr_db"] == 17.0
        assert curve[0]["net_bps"] == 5512

    def test_working_range_contains_peak_and_min(self):
        """Working range must bracket both the peak SNR and the minimum SNR."""
        lo, hi = PACTOR4["performance"]["working_range_snr_awgn_db"]
        assert lo <= PACTOR4["performance"]["min_snr_awgn_db"]
        assert hi >= PACTOR4["performance"]["net_bps_uncompressed_peak_snr_awgn_db"]


# ---------------------------------------------------------------------------
# VARA HF — spec-stated constants (VARA spec rev 2.0.0)
# ---------------------------------------------------------------------------

class TestVARASpecValues:
    """Every value here is traceable to the VARA spec rev 2.0.0 PDF."""

    def test_speed_levels(self):
        """§2.3: '11 data levels'."""
        assert VARA_HF["phy"]["speed_levels"] == 11

    def test_gear_table_row_count(self):
        """§5.1 table has exactly 11 rows."""
        assert len(VARA_HF["gear_table"]) == 11

    def test_data_frame_ms(self):
        """§5.1: 'A DATA Frame consists of a block of 196 OFDM Symbols with a duration of 5225 ms.'"""
        assert VARA_HF["arq"]["data_frame_ms"] == 5225

    def test_ack_frame_ms(self):
        """§5.2: 'An ACK Frame consists of a block of 2x31 FSK Symbols with a duration of 842 ms.'"""
        assert VARA_HF["arq"]["ack_frame_ms"] == 842

    def test_cycle_s(self):
        """Cycle = 5225 + 842 ms = 6067 ms = 6.067 s."""
        assert abs(VARA_HF["arq"]["cycle_s"] - 6.067) < 0.001

    def test_bandwidth_hz(self):
        """§2.2: 'SSB bandwith of 2.4 Khz'."""
        assert VARA_HF["phy"]["bandwidth_hz"] == 2400

    def test_carriers(self):
        """§5.1: '52 carriers'."""
        assert VARA_HF["phy"]["carriers"] == 52

    def test_symbol_rate(self):
        """§5.1: '42 bps in DATA and ACK blocks' (symbol rate = 42 Bd)."""
        assert VARA_HF["phy"]["symbol_rate_bd"] == 42

    def test_ofdm_symbol_duration_spec(self):
        """§2.6: 'The OFDM Symbol has a duration of 24 ms' — spec-stated, not derived.

        The earlier revision encoded 26.66 ms (= 5225/196, the DATA-frame
        per-symbol slice AND the ACK-FSK symbol duration), which is a derived
        value, not the OFDM symbol.  This pins the spec value (review §1).
        """
        assert VARA_HF["phy"]["ofdm_symbol_duration_ms"] == 24.0

    def test_cyclic_prefix_spec(self):
        """§2.6: '2.6 ms are the Cyclic Prefix' — spec-stated, not the compounded 5.33.

        The CP feeds any delay-spread-tolerance comparison (a WS7 par-table
        dimension), so a 2x-wrong value would certify a wrong incumbent number.
        The earlier 5.33 ms was (26.66 − 21.33), a compounded derivation.
        """
        assert VARA_HF["phy"]["cyclic_prefix_ms"] == 2.6

    def test_fft_block_spec(self):
        """§2.6: '21.33 ms are the FFT block'."""
        assert VARA_HF["phy"]["fft_block_ms"] == 21.33

    def test_ofdm_symbol_components_sum_to_symbol(self):
        """CP + FFT block ≈ OFDM symbol duration (spec §2.6 internal consistency).

        2.6 + 21.33 = 23.93 ≈ 24 ms within the spec's own rounding.
        """
        cp = VARA_HF["phy"]["cyclic_prefix_ms"]
        fft = VARA_HF["phy"]["fft_block_ms"]
        sym = VARA_HF["phy"]["ofdm_symbol_duration_ms"]
        assert abs((cp + fft) - sym) < 0.1

    def test_derived_symbol_slice_flagged(self):
        """The 26.66 ms = 5225/196 value is retained but flagged as DERIVED.

        It is the DATA-frame per-symbol slice, not the OFDM symbol; keeping it
        under a distinct, source-flagged key prevents it being read as spec phy.
        """
        assert abs(VARA_HF["phy"]["data_frame_symbol_slice_ms"] - 5225 / 196) < 0.01
        assert "derived" in VARA_HF["phy"]["data_frame_symbol_slice_source"].lower()

    def test_papr_data(self):
        """§2.4: 'VARA has a PAPR of 9dB in DATA blocks'."""
        assert VARA_HF["phy"]["papr_data_db"] == 9

    def test_papr_ack(self):
        """§2.4: 'In the case of ACK burst, the PAPR is 6 dB.'"""
        assert VARA_HF["phy"]["papr_ack_db"] == 6

    def test_window(self):
        """Stop-and-wait: one DATA frame per ACK exchange."""
        assert VARA_HF["arq"]["window"] == 1

    def test_ptt_guard_ms(self):
        """§2.9 / §3.5: 'Timing guarantees 100 ms for the PTT switching.'"""
        assert VARA_HF["arq"]["ptt_guard_ms"] == 100

    def test_ack_types_count(self):
        """§5.2 lists exactly 8 ACK types."""
        assert len(VARA_HF["arq"]["ack_types"]) == 8

    def test_ack_per_session_unique(self):
        """§5.2: 'For each session, the ACK codes are different.'"""
        assert VARA_HF["arq"]["ack_per_session_unique"] is True

    def test_net_peak_bps_level11(self):
        """§5.1 table level 11 (32QAM): Net Data Rate = 7536 bps."""
        assert VARA_HF["performance"]["net_bps_uncompressed_peak"] == 7536
        assert VARA_HF["gear_table"][10]["net_data_rate_bps"] == 7536

    def test_net_floor_bps_level1(self):
        """§5.1 table level 1 (BPSK): Net Data Rate = 60 bps."""
        assert VARA_HF["gear_table"][0]["net_data_rate_bps"] == 60

    def test_gear_table_net_rates_spec_verbatim(self):
        """All 11 Net Data Rate values must match the spec §5.1 table exactly."""
        expected_net = [60, 126, 260, 529, 1070, 2143, 3214, 4287, 5024, 6281, 7536]
        actual_net = [row["net_data_rate_bps"] for row in VARA_HF["gear_table"]]
        assert actual_net == expected_net, (
            f"Gear table Net Data Rate mismatch.\nExpected: {expected_net}\n"
            f"Got:      {actual_net}"
        )

    def test_gear_table_user_rates_spec_verbatim(self):
        """All 11 User Data Rate values must match the spec §5.1 table exactly."""
        expected_user = [50, 105, 217, 441, 892, 1786, 2641, 3511, 4115, 4972, 5802]
        actual_user = [row["user_data_rate_bps"] for row in VARA_HF["gear_table"]]
        assert actual_user == expected_user, (
            f"Gear table User Data Rate mismatch.\nExpected: {expected_user}\n"
            f"Got:      {actual_user}"
        )

    def test_gear_table_modulations(self):
        """Level modulation assignments from spec §5.1 table."""
        expected_mods = [
            "BPSK", "BPSK", "BPSK", "BPSK", "BPSK", "BPSK",
            "4PSK", "8PSK", "8PSK", "16QAM", "32QAM",
        ]
        actual_mods = [row["modulation"] for row in VARA_HF["gear_table"]]
        assert actual_mods == expected_mods

    def test_gear_table_bytes_per_packet(self):
        """Bytes/packet from spec §5.1 table — not derived, verbatim."""
        expected_bytes = [20, 32, 71, 150, 308, 626, 1257, 1887, 2951, 3690, 4429]
        actual_bytes = [row["bytes_per_packet"] for row in VARA_HF["gear_table"]]
        assert actual_bytes == expected_bytes

    def test_net_rate_not_compressed(self):
        """Net Data Rate is uncompressed — no external source compression applied."""
        for row in VARA_HF["gear_table"]:
            assert row["net_data_rate_compressed"] is False, (
                f"Level {row['level']}: net_data_rate_compressed must be False"
            )

    def test_net_rate_evidence_class(self):
        """All per-level net rates come from the spec — their-spec evidence."""
        for row in VARA_HF["gear_table"]:
            assert row["net_data_rate_evidence"] == "their-spec", (
                f"Level {row['level']}: evidence must be 'their-spec'"
            )

    def test_net_rate_monotone_increasing(self):
        """Net rates must be strictly increasing with level (more capable = faster)."""
        rates = [row["net_data_rate_bps"] for row in VARA_HF["gear_table"]]
        for i in range(1, len(rates)):
            assert rates[i] > rates[i - 1], (
                f"Net rate not monotone: level {i+1} ({rates[i]}) <= level {i} ({rates[i-1]})"
            )

    def test_user_rate_monotone_increasing(self):
        """User rates must also be strictly increasing."""
        rates = [row["user_data_rate_bps"] for row in VARA_HF["gear_table"]]
        for i in range(1, len(rates)):
            assert rates[i] > rates[i - 1]

    def test_user_rate_less_than_net(self):
        """User Data Rate < Net Data Rate for all levels (protocol overhead)."""
        for row in VARA_HF["gear_table"]:
            assert row["user_data_rate_bps"] < row["net_data_rate_bps"], (
                f"Level {row['level']}: user_rate ({row['user_data_rate_bps']}) "
                f">= net_rate ({row['net_data_rate_bps']})"
            )

    def test_ack_share_of_data(self):
        """842 / 5225 ≈ 16.1% (prior_art_arq.md ACK cost table)."""
        expected = 842 / 5225
        actual = VARA_HF["arq"]["ack_as_share_of_data"]
        assert abs(actual - expected) < 0.002, (
            f"ACK share {actual:.4f} does not match 842/5225 = {expected:.4f}"
        )

    def test_third_party_peak_below_spec_peak(self):
        """Delivered estimate (5629) must be below spec net peak (7536).

        This is the core of trap 2: delivered goodput < raw spec rate due to
        cycle overhead and retransmissions.  The 5629 value itself is retained
        (it is the WS7.1 anchor) but its provenance is unverified — see
        ``test_third_party_provenance_unverified``.
        """
        assert VARA_HF["performance"]["third_party_peak_bps"] == 5629
        assert (
            VARA_HF["performance"]["third_party_peak_bps"]
            < VARA_HF["performance"]["net_bps_uncompressed_peak"]
        )

    def test_third_party_provenance_unverified(self):
        """5629 bps has UNVERIFIED provenance (review 2026-08-29 §2).

        The figure is traceable only to comparison.md's landscape row; the
        Winlink comparison PDF was fetched and does not contain 5629 (its metric
        is bytes/minute), and comparison.md's own citations for that row do not
        state it.  So the evidence class is 'provenance-unverified', a machine
        flag marks it unverified, and the source must NOT attribute it to the
        Winlink study — the fabricated citation this fix removed.
        """
        perf = VARA_HF["performance"]
        assert perf["third_party_peak_evidence"] == "provenance-unverified"
        assert perf["third_party_peak_provenance_verified"] is False
        assert "winlink.org" not in perf["third_party_peak_source_url"]
        assert "comparison.md" in perf["third_party_peak_source_url"]
        # The disproven attribution is recorded (the study that does NOT bear it).
        assert "winlink.org" in perf["third_party_peak_disproven_attribution_url"]

    def test_third_party_not_compressed(self):
        """5629 bps is an uncompressed delivered rate."""
        assert VARA_HF["performance"]["third_party_peak_compressed"] is False

    def test_compressed_headline_is_flagged(self):
        """Marketing headline (7050/8489 bps) must be tagged compressed=True."""
        assert VARA_HF["performance"]["compressed_headline_evidence"] == "their-marketing"
        assert VARA_HF["performance"]["compressed_headline_compressed"] is True


# ---------------------------------------------------------------------------
# VARA SNR gauge → SNR@4k conversion assumption
# ---------------------------------------------------------------------------

class TestVARAGaugeAssumption:
    """Tests that the conversion assumption is correctly documented and applied."""

    def test_snr_estimate_flag_always_true(self):
        """Every gear table row must set snr_estimate_is_assumption = True.

        This flag is the machine-readable signal that the SNR axis is estimated,
        not spec-stated.  If any row is False, a plot could be silently mislabeled.
        """
        for row in VARA_HF["gear_table"]:
            assert row["snr_estimate_is_assumption"] is True, (
                f"Level {row['level']}: snr_estimate_is_assumption must be True — "
                "VARA spec does not give an SNR@4k table"
            )

    def test_snr_estimate_monotone(self):
        """Estimated SNR must be monotonically increasing with level.

        Higher levels require better SNR to be reliable — a non-monotone
        estimate would be a conversion logic error.
        """
        snrs = [row["snr_awgn_4k_db_estimated"] for row in VARA_HF["gear_table"]]
        for i in range(1, len(snrs)):
            assert snrs[i] > snrs[i - 1], (
                f"Estimated SNR not monotone: level {i+1} ({snrs[i]}) <= level {i} ({snrs[i-1]})"
            )

    def test_snr_level1_anchor(self):
        """Level 1 estimated SNR must match the documented anchor midpoint (−17.5 dB)."""
        actual = VARA_HF["gear_table"][0]["snr_awgn_4k_db_estimated"]
        assert abs(actual - (-17.5)) < 0.1, (
            f"Level-1 SNR estimate {actual} dB does not match anchor −17.5 dB"
        )

    def test_snr_level11_anchor(self):
        """Level 11 estimated SNR must match the documented anchor midpoint (+15.25 dB)."""
        actual = VARA_HF["gear_table"][10]["snr_awgn_4k_db_estimated"]
        assert abs(actual - 15.25) < 0.1, (
            f"Level-11 SNR estimate {actual} dB does not match anchor +15.25 dB"
        )

    def test_gauge_assumption_documented(self):
        """gauge_assumption must carry description, evidence, and ref_bw_hz."""
        ga = VARA_HF["gauge_assumption"]
        assert "description" in ga and len(ga["description"]) > 50
        assert ga["evidence"] == "third-party-measured"
        assert ga["ref_bw_hz"] == 4000
        assert "level_11_snr_awgn_db_range" in ga
        assert "level_1_snr_awgn_db_range" in ga

    def test_snr_curve_flags_estimated(self):
        """Every entry in snr_vs_rate_curve must have snr_is_estimated = True."""
        for pt in VARA_HF["snr_vs_rate_curve"]:
            assert pt["snr_is_estimated"] is True

    def test_snr_curve_uncompressed(self):
        """Curve must be the uncompressed net rate series."""
        for pt in VARA_HF["snr_vs_rate_curve"]:
            assert pt["compressed"] is False

    def test_snr_curve_ref_bw(self):
        """All curve points reference 4 kHz bandwidth."""
        for pt in VARA_HF["snr_vs_rate_curve"]:
            assert pt["ref_bw_hz"] == 4000

    def test_vara_snr_interpolation_function(self):
        """_vara_snr_estimate is a linear interpolation: endpoint values correct."""
        assert abs(_vara_snr_estimate(1) - (-17.5)) < 0.01
        assert abs(_vara_snr_estimate(11) - 15.25) < 0.01
        # Midpoint (level 6) must be between the two anchors
        mid = _vara_snr_estimate(6)
        assert -17.5 < mid < 15.25


# ---------------------------------------------------------------------------
# build_record() — full record integration checks
# ---------------------------------------------------------------------------

class TestBuildRecord:
    """Integration tests on the full record returned by build_record()."""

    def setup_method(self):
        self.record = build_record()

    def test_required_keys(self):
        assert "pactor4" in self.record
        assert "vara_hf" in self.record
        assert "generated_by" in self.record
        assert "json_schema" in self.record

    def test_internal_validation_passes(self):
        """_validate() must return no errors on the canonical record."""
        errors = _validate(self.record)
        assert errors == [], f"Validation errors: {errors}"

    def test_pactor4_curve_not_compressed(self):
        """PACTOR-4 spec point must not be compressed."""
        curve = self.record["pactor4"]["snr_vs_rate_curve"]
        for pt in curve:
            assert pt["compressed"] is False

    def test_vara_gear_table_matches_raw(self):
        """gear_table must faithfully transcribe _VARA_GEAR_TABLE_RAW."""
        for i, (lv, mod, bp, net, user) in enumerate(_VARA_GEAR_TABLE_RAW):
            row = self.record["vara_hf"]["gear_table"][i]
            assert row["level"] == lv
            assert row["modulation"] == mod
            assert row["bytes_per_packet"] == bp
            assert row["net_data_rate_bps"] == net
            assert row["user_data_rate_bps"] == user

    def test_no_fractor_figures_in_record(self):
        """Verify no Fractor-specific keys are accidentally embedded.

        Checks that top-level keys are only the two incumbents plus metadata.
        """
        allowed = {"generated_by", "generated_date", "schema_version", "notes",
                   "pactor4", "vara_hf", "json_schema"}
        actual = set(self.record.keys())
        unexpected = actual - allowed
        assert not unexpected, f"Unexpected top-level keys: {unexpected}"

    def test_p4_working_range_is_two_element_list(self):
        """working_range_snr_awgn_db must be [lo, hi] for shaded-region plotting."""
        r = self.record["pactor4"]["performance"]["working_range_snr_awgn_db"]
        assert len(r) == 2
        assert r[0] < r[1]

    def test_vara_cycle_computed_from_components(self):
        """VARA cycle_s must equal (data_frame_ms + ack_frame_ms) / 1000."""
        arq = self.record["vara_hf"]["arq"]
        expected = (arq["data_frame_ms"] + arq["ack_frame_ms"]) / 1000.0
        assert abs(arq["cycle_s"] - expected) < 0.001


# ---------------------------------------------------------------------------
# JSON serializability
# ---------------------------------------------------------------------------

class TestJSONOutput:
    """The record must round-trip through JSON without loss."""

    def test_json_round_trip(self):
        import json
        record = build_record()
        serialized = json.dumps(record)
        deserialized = json.loads(serialized)
        # Spot-check a few values survive the round-trip
        assert deserialized["pactor4"]["performance"]["net_bps_uncompressed_peak"] == 5512
        assert deserialized["vara_hf"]["gear_table"][10]["net_data_rate_bps"] == 7536
        assert deserialized["vara_hf"]["arq"]["cycle_s"] == pytest.approx(6.067, abs=0.001)
        assert deserialized["vara_hf"]["gear_table"][0]["snr_estimate_is_assumption"] is True
