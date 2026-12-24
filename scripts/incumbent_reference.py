"""Incumbent reference curves — PACTOR-4 and VARA HF.

Plain-data module encoding published performance figures for the two primary
incumbents Fractor benchmarks against.  Emits ``results/incumbent_reference.json``
and an overlay-ready plot when run as a CLI.

Design intent
-------------
All numbers are *their* numbers, from *their* sources.  No Fractor figures appear
here; the 0.4 benchmark harness imports this module and overlays Fractor's measured
curves on top.  Every datum carries:

  * ``source_url``   — the primary citation (from prior_art_arq.md / comparison.md)
  * ``evidence``     — 'their-spec' | 'their-marketing' | 'third-party-measured'
                       | 'provenance-unverified' (traceable only to an in-repo
                       secondary doc whose own upstream citation does not bear it)
  * ``compressed``   — True if the rate is stated *with* built-in source compression
  * ``ref_bw_hz``    — the noise-reference bandwidth the SNR label applies to

The two traps documented in docs/reference/comparison.md §"Reading the numbers":
  1. Compressed vs uncompressed — VARA and PACTOR quote peaks *with* compression;
     use the ``compressed`` field, not the headline number.
  2. Bench-peak vs real-world — all peaks need near-AWGN, high-SNR conditions;
     real ionospheric paths collapse every mode by an order of magnitude.

VARA S/N gauge → SNR@4k conversion
------------------------------------
VARA's software displays its own "S/N gauge" (an internal quality metric, not
decibels SNR in a calibrated bandwidth).  The spec (rev 2.0.0) does NOT give a
per-level S/N gauge table.  The conversion used in comparison.md is documented
as an assumption field here: the gauge reading at which VARA level 11 (32QAM,
7536 bps net) first becomes reliable has been reported by third-party tests as
corresponding to roughly +14.5–16 dB SNR in a 4 kHz noise reference bandwidth.
That interval, not a single number, is what is encoded.  Any agent overlaying
Fractor's SNR@4k axis against VARA rates must treat this conversion as approximate
(±1–2 dB) and label it accordingly in plots.

CLI usage
---------
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        .venv/bin/python scripts/incumbent_reference.py [--plot] [--out PATH]

References
----------
* docs/reference/prior_art_arq.md  — cycle timings, ACK costs, sources section
* docs/reference/comparison.md     — rate traps, per-mode evidence class

See also: docs/reference/incumbent_curves.md (the companion one-page reference).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Primary source citations (verbatim from prior_art_arq.md / comparison.md)
# ---------------------------------------------------------------------------

_PACTOR4_MANUAL_URL = "http://www.pactor.com/Pactor4.pdf"
_VARA_SPEC_URL = "https://sbcara.org/wp-content/uploads/2025/08/VARA-Specification.pdf"
_WINLINK_COMPARISON_URL = (
    "https://winlink.org/sites/default/files/downloads/"
    "a_winlink_digital_mode_performance_comparison_based_on_the_ionis_sim_hf_vhf_"
    "channel_simulator_-_november_2_2020_0.pdf"
)
# The only in-repo home of the ~5629 bps VARA delivered figure (its own upstream
# provenance is unverified — see the PROVENANCE NOTE below the gear table).
_COMPARISON_MD = "docs/reference/comparison.md §VARA HF landscape row"

# ---------------------------------------------------------------------------
# PACTOR-4 reference data
# Source: SCS P4dragon installation manual, §3.3 "PACTOR-4 (P4)"
# ---------------------------------------------------------------------------

# PACTOR-4 speed levels: the SCS public manual (§3.3) describes 10 speed levels
# and gives the aggregate figures below, but does NOT publish a per-level rate
# table.  Encoding the aggregate figures only; per-level rates marked unavailable.
PACTOR4: dict[str, Any] = {
    "protocol": "PACTOR-4",
    "source": {
        "url": _PACTOR4_MANUAL_URL,
        "description": (
            "SCS P4dragon DR7800 installation guide, §3.3 'PACTOR-4 (P4)'. "
            "Primary technical specification from the manufacturer."
        ),
    },
    "phy": {
        "modulation_family": "single-carrier serial-tone, 1800 Bd",
        "modes": "DBPSK/DQPSK (non-coherent, spreading factor 16) + BPSK through 32QAM (coherent)",
        "symbol_rate_bd": 1800,
        "bandwidth_hz": 2400,
        "bandwidth_note": "2400 Hz @ -40 dB (spec §3.3)",
        "speed_levels": 10,
        "crest_factor_db": "< 4 dB (spec §3.3)",
    },
    "arq": {
        # prior_art_arq.md: "PACTOR budgets it as a constant. The 1.25 s cycle is
        # 0.96 s packet + 0.12 s control signal + 0.17 s idle."  P4 uses the same
        # fixed-cycle structure (synchronous), so the 1.25 s figure applies.
        "cycle_s": 1.25,
        "cycle_note": (
            "Fixed 1.25 s synchronous cycle (same as P1/P2 structure per "
            "prior_art_arq.md; P4 §3.3 states 'similar to P3 but faster adaptivity'). "
            "Synchronous = both ends know exactly when the channel reverses; "
            "no listen-window guessing."
        ),
        "ack_type": "control signal (40-bit equivalent, P1/P2 lineage)",
        # prior_art_arq.md budgets the 1.25 s cycle as three DISTINCT terms:
        #   0.96 s packet + 0.12 s control signal + 0.17 s idle (propagation).
        # The ACK proper is the *control signal* (0.12 s, the P1 figure); 0.17 s
        # is the idle guard reserved for propagation delay, NOT the ACK.  Both are
        # exposed separately so a downstream ACK-overhead consumer reads the ACK
        # duration, not the guard (the mislabel this fix corrects).
        "ack_duration_s": 0.12,
        "ack_duration_note": (
            "0.12 s control-signal (ACK) duration — the PACTOR-I figure "
            "(prior_art_arq.md ACK-cost table: 'PACTOR-I 0.96 s / 0.12 s "
            "control signal'). The exact P4 control-signal duration is NOT in "
            "the public SCS manual; 0.12 s is the P1/P2-lineage value carried "
            "here as the ACK proxy. Do NOT read the 0.17 s idle guard as the ACK."
        ),
        "ack_duration_caveat": "not-public-for-P4 (P1 lineage figure used as proxy)",
        "idle_guard_s": 0.17,
        "idle_guard_note": (
            "0.17 s idle explicitly reserved for propagation delay in the 1.25 s "
            "cycle (prior_art_arq.md §'PACTOR budgets it as a constant': "
            "'0.96 s packet + 0.12 s control signal + 0.17 s idle'). This is the "
            "guard, not the ACK — separated so an ACK-overhead comparison cannot "
            "silently pick up the propagation reserve."
        ),
        "window": 1,
        "window_note": "Stop-and-wait (synchronous cycle, window = 1 implicit)",
        "harq": "Memory-ARQ (since P1; store soft values, correlate with later copies)",
    },
    # Aggregate performance figures — all from SCS §3.3 verbatim
    "performance": {
        # Uncompressed net delivered rate at peak SNR
        "net_bps_uncompressed_peak": 5512,
        "net_bps_uncompressed_peak_snr_awgn_db": 17,
        "net_bps_uncompressed_peak_ref_bw_hz": 4000,
        "net_bps_uncompressed_peak_note": (
            "§3.3: 'Max. 5512 bps (compression off, @ ca. +17 dB on AWGN channel, "
            "after all protocol overhead)'. SNR label is AWGN channel; reference "
            "bandwidth assumed 4 kHz (Winlink/VARA convention — not stated in the "
            "manual, documented assumption)."
        ),
        "compressed": False,
        "evidence": "their-spec",
        "source_url": _PACTOR4_MANUAL_URL,
        "ref_bw_hz": 4000,
        # Raw rates (before protocol overhead)
        "raw_bps_uncoded": 9000,
        "raw_bps_coded": 7500,
        "raw_note": (
            "§3.3: 'Max. raw bit rate prior to protocol overhead: "
            "9000 bps (uncoded) / 7500 bps (coded)'"
        ),
        # Compressed peak (with PMC, factor 1.9 on plain text)
        "net_bps_pmc_compressed_peak": 10500,
        "net_bps_pmc_compressed_note": (
            "Approximate: 5512 * 1.9 (PMC factor on plain text per §3.3). "
            "SCS markets up to ~10 kbps compressed; 10 500 is an upper bound on "
            "plain-text; binary data compresses less (AMC factor ~2.0 on average "
            "binary). Do not use without compressed=True label."
        ),
        "compressed_pmc_factor": 1.9,
        "compressed_pmc_factor_note": (
            "§3.3: 'PMC (compression factor: 1.9 on plain text data)'"
        ),
        # Sensitivity floor
        "min_snr_awgn_db": -19,
        "min_snr_awgn_note": (
            "§3.3: 'Minimum SNR: -19 dB required for maintaining a connection "
            "on AWGN channel.' Establish SNR is higher (~-17.5 dB, cited in "
            "todo_from_review_2026-08-29.md §WS7 par table)."
        ),
        "working_range_snr_awgn_db": [-20, 25],
        "working_range_note": (
            "Approximate from context: minimum maintain ~-19 dB AWGN (spec); "
            "upper end ~+25 dB (well above rated peak SNR of +17 dB). "
            "Establish floor slightly higher than maintain floor per review 2026-08-29."
        ),
        # Per-level rates
        "per_level_rates": None,
        "per_level_rates_note": (
            "NOT AVAILABLE in the public SCS manual. §3.3 gives aggregate figures "
            "only. Per-level breakdown not published."
        ),
    },
    # SNR curve points for overlay plotting: (snr_awgn_db@4k, net_bps_uncompressed)
    # Only the single spec-stated point; no curve is published.
    "snr_vs_rate_curve": [
        {
            "snr_db": 17.0,
            "net_bps": 5512,
            "compressed": False,
            "evidence": "their-spec",
            "note": "Single SCS-stated point; no per-level curve published.",
        }
    ],
    # SNR bounds for working range (for shaded region in overlay plot)
    "working_snr_min_db": -20.0,
    "working_snr_max_db": 25.0,
}

# ---------------------------------------------------------------------------
# VARA HF reference data
# Source: VARA HF Modem Specification rev 2.0.0, EA5HVK, April 5 2018
# ---------------------------------------------------------------------------

# Full gear table from spec §5.1 table (Net Data Rate = uncompressed net rate;
# User Data Rate = compressed/application delivery rate per spec §2.3 context).
# Symbol rate = 42 Bd, Carriers = 52 for all levels.
#
# OFDM symbol timing (spec §2.6, verbatim): "The OFDM Symbol has a duration of
# 24 ms (42 symbol rate), of which 2.6 ms are the Cyclic Prefix and 21.33 ms are
# the FFT block."  So the DATA OFDM symbol is 24 ms (CP 2.6 ms + FFT 21.33 ms);
# do NOT confuse this with 26.66 ms = 5225/196, which is the derived DATA-frame
# per-symbol slice INCLUDING inter-symbol framing, and is also the ACK-FSK symbol
# duration.  Earlier revisions of this module encoded 26.66/5.33; those were a
# derived value and a compounded (26.66-21.33) CP, not the spec's OFDM symbol.
#
# Data frame duration = 5225 ms (196 DATA OFDM symbols, spec §5.1 stated value).
# ACK frame duration  = 842 ms (2*31 FSK symbols; the FSK symbol slice ≈ 13.6 ms).
#
# NOTE on "Net Data Rate" vs "User Data Rate":
# The VARA spec labels two rate columns. Per spec §2.3: "Net Data rate covers
# a wide speed range, from 60 to 7536 bps."  The "User Data Rate" column is
# lower (50–5802), suggesting it is the application-layer rate after the
# VARA protocol overhead (1-byte Control + 2-byte CRC per data block).
#
# PROVENANCE NOTE on "~5629 bps" (the WS7.1 head-to-head anchor):
# This figure is NOT traceable to a primary source.  It appears only in
# comparison.md's landscape row (2026-08-27 probe: "~5629 bps (net, uncompr.
# @ ~14.5 dB)"), whose citations for that row are the VARA spec, the ros-modem
# dev page and sigidwiki — NONE of which state 5629.  Earlier revisions of this
# module attributed it to the Winlink comparison study; that PDF was fetched and
# verified to NOT contain 5629 (its metric is bytes/minute, and the string
# "5629" never appears).  So the ONLY traceable home for 5629 is comparison.md,
# and its own upstream provenance is unverified.  It is encoded below with
# source_url pointing at comparison.md and provenance_verified=False so no
# consumer treats it as a measured third-party number.

_VARA_GEAR_TABLE_RAW = [
    # (level, modulation, bytes_per_packet, net_data_rate_bps, user_data_rate_bps)
    # From spec §5.1 table, verbatim.
    (1,  "BPSK",   20,   60,   50),
    (2,  "BPSK",   32,  126,  105),
    (3,  "BPSK",   71,  260,  217),
    (4,  "BPSK",  150,  529,  441),
    (5,  "BPSK",  308, 1070,  892),
    (6,  "BPSK",  626, 2143, 1786),
    (7,  "4PSK", 1257, 3214, 2641),
    (8,  "8PSK", 1887, 4287, 3511),
    (9,  "8PSK", 2951, 5024, 4115),
    (10, "16QAM", 3690, 6281, 4972),
    (11, "32QAM", 4429, 7536, 5802),
]

# S/N gauge → SNR@4k conversion assumption.
# The VARA spec does NOT publish a per-level S/N gauge table.
# The software UI shows a proprietary S/N gauge (not dB SNR@4k).
# Documented conversion assumption (from comparison.md §VARA HF row):
# Level 11 (32QAM, net 7536 bps) requires approximately +14.5 to +16 dB SNR
# in a 4 kHz reference bandwidth on a good AWGN channel.
# Level 1 floor: approximately -15 to -20 dB (gauge floor cited in review).
# This conversion is approximate (±1–2 dB); all per-level SNR values below
# are interpolated estimates, NOT spec values. Treat as documented assumption.
_VARA_GAUGE_ASSUMPTION = {
    "description": (
        "VARA spec rev 2.0.0 does NOT give a per-level S/N gauge or SNR@4k "
        "table. The software displays a proprietary 'S/N gauge'. The conversion "
        "below is a documented assumption derived from comparison.md §VARA HF "
        "and the repo adversarial review 2026-08-29: level 11 (32QAM, 7536 bps "
        "net) first becomes reliable at approximately +14.5 to +16 dB SNR in a "
        "4 kHz reference bandwidth on AWGN. Level 1 floor ~-15 to -20 dB gauge "
        "(comparison.md). Interpolation between these endpoints is linear in dB; "
        "uncertainty is ±1–2 dB per level. Label any plot using these values as "
        "'estimated from conversion assumption, not spec-stated'."
    ),
    "source": "comparison.md §VARA HF + adversarial_review_2026-08-29.md §Tier-1",
    "evidence": "third-party-measured",
    "ref_bw_hz": 4000,
    "level_11_snr_awgn_db_range": [14.5, 16.0],
    "level_1_snr_awgn_db_range": [-20.0, -15.0],
}

# Estimated SNR@4k midpoints for overlay plotting (midpoint of assumed range)
# These are interpolated from the two anchor points above.
# Interpolation: linear between level 1 midpoint (-17.5 dB) and level 11 (15.25 dB).
_VARA_SNR_L1_MID = -17.5   # midpoint of [-20, -15]
_VARA_SNR_L11_MID = 15.25  # midpoint of [14.5, 16.0]

def _vara_snr_estimate(level: int) -> float:
    """Linearly interpolate estimated SNR@4k for a VARA level.

    This is a *documented assumption*, not a spec value.  The caller should
    attach the gauge_assumption metadata to any result.
    """
    # Level runs 1..11; interpolate
    t = (level - 1) / 10.0
    return _VARA_SNR_L1_MID + t * (_VARA_SNR_L11_MID - _VARA_SNR_L1_MID)


_VARA_GEAR_TABLE: list[dict[str, Any]] = []
for _level, _mod, _bytes_pkt, _net_bps, _user_bps in _VARA_GEAR_TABLE_RAW:
    _snr_est = _vara_snr_estimate(_level)
    _VARA_GEAR_TABLE.append(
        {
            "level": _level,
            "modulation": _mod,
            "bytes_per_packet": _bytes_pkt,
            # Net Data Rate: what the spec calls "Net Data Rate" — uncompressed
            # throughput at the VARA data-link layer.
            "net_data_rate_bps": _net_bps,
            "net_data_rate_compressed": False,
            "net_data_rate_evidence": "their-spec",
            "net_data_rate_source_url": _VARA_SPEC_URL,
            # User Data Rate: spec table column; lower than net, likely application
            # delivery rate after VARA internal overhead. Treat as delivered rate
            # without external compression.
            "user_data_rate_bps": _user_bps,
            "user_data_rate_note": (
                "Spec table column 'User Data Rate'. Lower than Net Data Rate; "
                "reflects VARA protocol overhead (1B control + 2B CRC per block). "
                "NOT compressed — no external source compression applied."
            ),
            # SNR@4k estimate — documented assumption, NOT spec value
            "snr_awgn_4k_db_estimated": round(_snr_est, 1),
            "snr_estimate_is_assumption": True,
            "snr_estimate_note": (
                "Estimated from linear interpolation between level-1 floor "
                f"(~-17.5 dB@4k) and level-11 anchor (~+15.25 dB@4k). "
                "See gauge_assumption field. Uncertainty ±1-2 dB."
            ),
            "ref_bw_hz": 4000,
        }
    )

VARA_HF: dict[str, Any] = {
    "protocol": "VARA HF",
    "source": {
        "url": _VARA_SPEC_URL,
        "description": (
            "VARA HF Modem Specification rev 2.0.0, Jose Alberto Nieto Ros EA5HVK, "
            "April 5 2018. Frame durations, gear table, PAPR, ACK types, timing."
        ),
    },
    "phy": {
        "modulation_family": "OFDM",
        "carriers": 52,
        "symbol_rate_bd": 42,
        # OFDM symbol timing — spec §2.6 verbatim: "The OFDM Symbol has a
        # duration of 24 ms (42 symbol rate), of which 2.6 ms are the Cyclic
        # Prefix and 21.33 ms are the FFT block."  These three are spec-stated
        # (note 2.6 + 21.33 = 23.93 ≈ 24 ms within the spec's own rounding).
        "ofdm_symbol_duration_ms": 24.0,
        "ofdm_symbol_duration_source": "their-spec (§2.6)",
        "cyclic_prefix_ms": 2.6,
        "cyclic_prefix_source": "their-spec (§2.6)",
        "cyclic_prefix_note": (
            "Spec §2.6 gives '2.6 ms are the Cyclic Prefix'; par. 2.6 prose "
            "also states 'a cyclic prefix of 3 ms' (spec's own ~rounding). "
            "This CP is the delay-spread-tolerance dimension for any WS7 par-table "
            "comparison — do NOT use the earlier 5.33 ms value, which was "
            "(26.66 - 21.33), a compounded derivation, not spec-stated."
        ),
        "fft_block_ms": 21.33,
        "fft_block_source": "their-spec (§2.6)",
        # 26.66 ms = 5225/196: a DERIVED per-symbol frame slice (and the spec's
        # ACK-FSK symbol duration), NOT the OFDM symbol duration.  Kept, clearly
        # flagged as derived, because the data-frame arithmetic below uses it.
        "data_frame_symbol_slice_ms": round(5225 / 196, 4),  # ≈ 26.66 (DERIVED)
        "data_frame_symbol_slice_source": "derived (5225 ms / 196 symbols)",
        "data_frame_symbols": 196,
        "data_frame_ms": 5225,
        "bandwidth_hz": 2400,
        "bandwidth_note": "§2.2: 'VARA is designed for operation within a SSB bandwith of 2.4 Khz.'",
        "speed_levels": 11,
        "levels_1_8_modulation": "Differential PSK (non-coherent)",
        "levels_9_11_modulation": "QAM (coherent, requires equalization)",
        "papr_data_db": 9,
        "papr_ack_db": 6,
        "papr_note": (
            "§2.4: DATA blocks 9 dB PAPR; ACK bursts 6 dB PAPR (two parallel FSK, "
            "lower crest factor → ACK can run harder into ALC)."
        ),
    },
    "arq": {
        "data_frame_ms": 5225,
        "ack_frame_ms": 842,
        "ack_frame_note": (
            "§5.2: ACK Frame = 2×31 FSK symbols at 48 tones, duration 842 ms "
            "(spec-stated). The FSK symbol slice ≈ 842/62 ≈ 13.6 ms; the "
            "26.66 ms = 5225/196 value is the DATA-frame per-symbol slice, not "
            "the ACK-FSK symbol duration — do not conflate them."
        ),
        "cycle_ms": 5225 + 842,
        "cycle_s": (5225 + 842) / 1000.0,
        "cycle_note": (
            "DATA frame (5225 ms) + ACK frame (842 ms) = 6067 ms per cycle. "
            "prior_art_arq.md cites 6.2 s (includes guard intervals); 6.067 s "
            "is the spec-stated component sum."
        ),
        "ack_types": [
            "START (wake up gateway)",
            "ACK1 (DATA BLOCK received)",
            "ACK2 (DATA BLOCK received + up speed)",
            "ACK3 (DATA BLOCK received + down speed)",
            "NACK (DATA BLOCK failed)",
            "BREAK (changeover)",
            "REQ (ACK failed)",
            "QRT (end of session)",
        ],
        "ack_per_session_unique": True,
        "ack_per_session_note": (
            "§5.2: 'For each session, the ACK codes are different to avoid false "
            "commands when 2 stations are using in the same dial.'"
        ),
        "window": 1,
        "window_note": "Stop-and-wait (one DATA frame per ACK exchange)",
        "timing_auto": True,
        "timing_auto_note": (
            "§2.9: 'The protocol insures automatic timing adjustment for near "
            "optimum throughput. Timing will be different depending of distance, "
            "and processing time. Timing guarantees 100 ms for the PTT switching.'"
        ),
        "ptt_guard_ms": 100,
        "ack_as_share_of_data": 0.161,
        "ack_share_note": "842 ms / 5225 ms = 16.1% (prior_art_arq.md ACK cost table)",
    },
    "performance": {
        # Peak uncompressed rate at level 11 — what the spec calls "Net Data Rate"
        "net_bps_uncompressed_peak": 7536,
        "net_bps_uncompressed_peak_level": 11,
        "net_bps_uncompressed_peak_modulation": "32QAM",
        "net_bps_uncompressed_peak_evidence": "their-spec",
        "net_bps_uncompressed_peak_source_url": _VARA_SPEC_URL,
        "net_bps_uncompressed_peak_compressed": False,
        "net_bps_uncompressed_peak_ref_bw_hz": 4000,
        "net_bps_uncompressed_peak_note": (
            "Spec §2.3 / §5.1 table: level 11 Net Data Rate = 7536 bps. "
            "This is VARA's data-link layer throughput before external compression. "
            "The comparison.md figure of ~5629 bps is a delivered-rate estimate "
            "with UNVERIFIED upstream provenance (see third_party_peak field)."
        ),
        # Third-party reported delivered rate (comparison.md §VARA HF citation)
        # Delivered-rate anchor (~5629 bps) — the WS7.1 head-to-head number.
        # Provenance UNVERIFIED: traceable only to comparison.md's landscape row,
        # whose own citations (spec / dev page / sigidwiki) do not state 5629, and
        # the Winlink comparison PDF (fetched, checked) does not contain it either.
        # Re-attributed to comparison.md; evidence downgraded to
        # 'provenance-unverified'; provenance_verified=False lets a consumer refuse
        # it as a hard anchor.
        "third_party_peak_bps": 5629,
        "third_party_peak_snr_awgn_db_range": [14.5, 16.0],
        "third_party_peak_evidence": "provenance-unverified",
        "third_party_peak_provenance_verified": False,
        "third_party_peak_source_url": _COMPARISON_MD,
        # The attribution earlier revisions carried, recorded here as DISPROVEN:
        # this PDF was fetched and does not contain 5629 (metric is bytes/minute).
        "third_party_peak_disproven_attribution_url": _WINLINK_COMPARISON_URL,
        "third_party_peak_compressed": False,
        "third_party_peak_ref_bw_hz": 4000,
        "third_party_peak_note": (
            "comparison.md landscape row: '~5629 bps (net, uncompr. @ ~14.5 dB)'. "
            "NOT traceable to a primary source: the Winlink comparison PDF was "
            "fetched and does NOT contain 5629 (its metric is bytes/minute; the "
            "string '5629' never appears), and comparison.md's own citations for "
            "that row are the VARA spec / ros-modem dev page / sigidwiki, none of "
            "which state 5629. Treated as an unverified delivered estimate (below "
            "the 7536 bps spec net peak). SNR@4k reference is a documented "
            "assumption (see gauge_assumption). Do NOT cite as a measured "
            "incumbent number without independent verification."
        ),
        # Compressed marketing headline (with VARA's built-in compression)
        # comparison.md: "VARA's headline is ~7050 bps (2300 Hz) / 8489 bps
        # (2750 Hz 'tactical'), but those are *with* compression"
        "compressed_headline_bps_2300hz": 7050,
        "compressed_headline_bps_2750hz": 8489,
        "compressed_headline_evidence": "their-marketing",
        "compressed_headline_compressed": True,
        "compressed_headline_note": (
            "comparison.md: VARA headlines ~7050 bps (2300 Hz BW) / 8489 bps "
            "(2750 Hz 'tactical BW') WITH built-in source compression on "
            "compressible text. Do not compare to Fractor's uncompressed figures."
        ),
        # Floor
        "floor_snr_awgn_db_estimated": -17.5,
        "floor_snr_note": (
            "Approximate: level 1 (BPSK, 60 bps net) floor ~-15 to -20 dB@4k "
            "(from comparison.md 'VARA gears to ~-15/-20 gauge' and review 2026-08-29). "
            "Documented as an assumption — gauge→SNR@4k conversion not in spec."
        ),
        # Real-world on-air (not AWGN bench)
        "real_world_bps_range": [180, 600],
        "real_world_evidence": "third-party-measured",
        "real_world_source_url": "https://www.n1clc.com/2022/06/winlink-email-using-vara-hf.html",
        "real_world_note": (
            "N1CLC field tests: VARA delivering 180–600 bps in real use. "
            "comparison.md §Landscape footnote. All peaks are AWGN best-case; "
            "real ionospheric paths collapse every mode by an order of magnitude."
        ),
    },
    # Full gear table: Net Data Rate (uncompressed) per level
    "gear_table": _VARA_GEAR_TABLE,
    # SNR gauge conversion assumption (see module docstring)
    "gauge_assumption": _VARA_GAUGE_ASSUMPTION,
    # Curve for overlay plotting: use Net Data Rate (uncompressed) + estimated SNR
    "snr_vs_rate_curve": [
        {
            "snr_db": row["snr_awgn_4k_db_estimated"],
            "net_bps": row["net_data_rate_bps"],
            "level": row["level"],
            "compressed": False,
            "evidence": "their-spec",
            "snr_is_estimated": True,
            "ref_bw_hz": 4000,
        }
        for row in _VARA_GEAR_TABLE
    ],
    "working_snr_min_db": -17.5,
    "working_snr_max_db": 20.0,
}

# ---------------------------------------------------------------------------
# JSON schema document (for the 0.4 agent)
# ---------------------------------------------------------------------------

JSON_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12",
    "title": "incumbent_reference",
    "description": (
        "Incumbent reference data for Fractor par benchmark overlay (task 0.3). "
        "All numbers are the incumbents' own published or third-party-measured "
        "values — no Fractor figures."
    ),
    "type": "object",
    "required": ["generated_by", "pactor4", "vara_hf"],
    "properties": {
        "generated_by": {"type": "string"},
        "generated_date": {"type": "string", "format": "date"},
        "pactor4": {
            "type": "object",
            "description": "PACTOR-4 reference (SCS P4dragon manual §3.3)",
            "required": ["protocol", "phy", "arq", "performance", "snr_vs_rate_curve"],
            "properties": {
                "protocol": {"type": "string"},
                "phy": {
                    "type": "object",
                    "description": "PHY parameters",
                    "properties": {
                        "symbol_rate_bd": {"type": "integer"},
                        "bandwidth_hz": {"type": "integer"},
                        "speed_levels": {"type": "integer"},
                    },
                },
                "arq": {
                    "type": "object",
                    "description": "ARQ / link-layer timing parameters",
                    "properties": {
                        "cycle_s": {"type": "number", "description": "Full cycle duration in seconds"},
                        "ack_duration_s": {"type": "number"},
                        "window": {"type": "integer"},
                    },
                },
                "performance": {
                    "type": "object",
                    "required": [
                        "net_bps_uncompressed_peak",
                        "net_bps_uncompressed_peak_snr_awgn_db",
                        "compressed",
                        "evidence",
                        "ref_bw_hz",
                        "min_snr_awgn_db",
                        "working_range_snr_awgn_db",
                    ],
                    "properties": {
                        "net_bps_uncompressed_peak": {
                            "type": "integer",
                            "description": "Peak net rate (compression OFF), bps",
                        },
                        "net_bps_uncompressed_peak_snr_awgn_db": {
                            "type": "number",
                            "description": "AWGN SNR@ref_bw_hz at which peak applies",
                        },
                        "compressed": {
                            "type": "boolean",
                            "description": "False = rate is without source compression",
                        },
                        "evidence": {
                            "type": "string",
                            "enum": ["their-spec", "their-marketing", "third-party-measured"],
                        },
                        "ref_bw_hz": {
                            "type": "integer",
                            "description": "Reference noise bandwidth for SNR label",
                        },
                        "min_snr_awgn_db": {
                            "type": "number",
                            "description": "Minimum SNR@4k to maintain connection (AWGN)",
                        },
                        "working_range_snr_awgn_db": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 2,
                            "maxItems": 2,
                            "description": "[min, max] approximate working SNR@4k range",
                        },
                        "per_level_rates": {
                            "type": "null",
                            "description": "null = not published in public manual",
                        },
                        "net_bps_pmc_compressed_peak": {
                            "type": "integer",
                            "description": "Compressed peak (PMC, factor 1.9 on plain text)",
                        },
                    },
                },
                "snr_vs_rate_curve": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["snr_db", "net_bps", "compressed", "evidence"],
                        "properties": {
                            "snr_db": {"type": "number"},
                            "net_bps": {"type": "integer"},
                            "compressed": {"type": "boolean"},
                            "evidence": {"type": "string"},
                            "note": {"type": "string"},
                        },
                    },
                },
                "working_snr_min_db": {"type": "number"},
                "working_snr_max_db": {"type": "number"},
            },
        },
        "vara_hf": {
            "type": "object",
            "description": "VARA HF reference (spec rev 2.0.0)",
            "required": [
                "protocol",
                "phy",
                "arq",
                "performance",
                "gear_table",
                "gauge_assumption",
                "snr_vs_rate_curve",
            ],
            "properties": {
                "protocol": {"type": "string"},
                "phy": {"type": "object"},
                "arq": {
                    "type": "object",
                    "properties": {
                        "data_frame_ms": {"type": "integer"},
                        "ack_frame_ms": {"type": "integer"},
                        "cycle_s": {"type": "number"},
                        "window": {"type": "integer"},
                        "ptt_guard_ms": {"type": "integer"},
                    },
                },
                "performance": {
                    "type": "object",
                    "required": [
                        "net_bps_uncompressed_peak",
                        "net_bps_uncompressed_peak_evidence",
                        "net_bps_uncompressed_peak_compressed",
                        "net_bps_uncompressed_peak_ref_bw_hz",
                        "third_party_peak_bps",
                        "third_party_peak_evidence",
                        "third_party_peak_compressed",
                    ],
                    "properties": {
                        "net_bps_uncompressed_peak": {
                            "type": "integer",
                            "description": "Spec level-11 Net Data Rate (uncompressed), bps",
                        },
                        "third_party_peak_bps": {
                            "type": "integer",
                            "description": (
                                "Third-party reported delivered rate (~5629 bps); "
                                "lower than spec peak due to cycle overhead"
                            ),
                        },
                        "third_party_peak_snr_awgn_db_range": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 2,
                            "maxItems": 2,
                        },
                        "floor_snr_awgn_db_estimated": {"type": "number"},
                    },
                },
                "gear_table": {
                    "type": "array",
                    "description": "Per-level gear data from spec §5.1 table",
                    "items": {
                        "type": "object",
                        "required": [
                            "level",
                            "modulation",
                            "net_data_rate_bps",
                            "net_data_rate_compressed",
                            "net_data_rate_evidence",
                            "snr_awgn_4k_db_estimated",
                            "snr_estimate_is_assumption",
                            "ref_bw_hz",
                        ],
                        "properties": {
                            "level": {"type": "integer", "minimum": 1, "maximum": 11},
                            "modulation": {"type": "string"},
                            "bytes_per_packet": {"type": "integer"},
                            "net_data_rate_bps": {"type": "integer"},
                            "net_data_rate_compressed": {"type": "boolean"},
                            "net_data_rate_evidence": {"type": "string"},
                            "user_data_rate_bps": {"type": "integer"},
                            "snr_awgn_4k_db_estimated": {"type": "number"},
                            "snr_estimate_is_assumption": {
                                "type": "boolean",
                                "description": "Always true — SNR not in spec; conversion assumption only",
                            },
                            "ref_bw_hz": {"type": "integer"},
                        },
                    },
                },
                "gauge_assumption": {
                    "type": "object",
                    "description": "Documents the VARA gauge→SNR@4k conversion assumption",
                    "required": [
                        "description",
                        "evidence",
                        "ref_bw_hz",
                        "level_11_snr_awgn_db_range",
                        "level_1_snr_awgn_db_range",
                    ],
                },
                "snr_vs_rate_curve": {
                    "type": "array",
                    "description": (
                        "Net Data Rate per level at estimated SNR. "
                        "snr_is_estimated=True on every row — not spec-stated."
                    ),
                    "items": {
                        "type": "object",
                        "required": [
                            "snr_db",
                            "net_bps",
                            "level",
                            "compressed",
                            "evidence",
                            "snr_is_estimated",
                            "ref_bw_hz",
                        ],
                    },
                },
                "working_snr_min_db": {"type": "number"},
                "working_snr_max_db": {"type": "number"},
            },
        },
    },
}

# ---------------------------------------------------------------------------
# Output record
# ---------------------------------------------------------------------------

def build_record() -> dict[str, Any]:
    """Build the full JSON record combining both incumbents."""
    return {
        "generated_by": "scripts/incumbent_reference.py",
        "generated_date": "2026-08-29",
        "schema_version": "1.0.0",
        "notes": (
            "All numbers are incumbents' own published or third-party-measured "
            "values. Read comparison.md §'Reading the numbers' before using these "
            "figures in any comparison. The two traps: (1) compressed vs uncompressed "
            "— always check the 'compressed' field; (2) bench-peak vs real-world — "
            "peaks apply only at high SNR on near-AWGN channels."
        ),
        "pactor4": PACTOR4,
        "vara_hf": VARA_HF,
        "json_schema": JSON_SCHEMA,
    }


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------

def plot_overlay(record: dict[str, Any], out_path: str) -> None:
    """Generate an overlay-ready plot of incumbent SNR vs net rate curves.

    Saves to plots/incumbent_reference.png (never show()).
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.patches as mpatches

    fig, ax = plt.subplots(figsize=(9, 6))

    p4 = record["pactor4"]
    vara = record["vara_hf"]

    # --- PACTOR-4: single point + shaded working range ---
    p4_snr = p4["snr_vs_rate_curve"][0]["snr_db"]
    p4_bps = p4["snr_vs_rate_curve"][0]["net_bps"]
    ax.scatter(
        [p4_snr], [p4_bps / 1000],
        color="tab:blue", s=120, zorder=5,
        label=f"PACTOR-4: {p4_bps} bps @ +{p4_snr:.0f} dB AWGN (uncompr., their-spec)",
    )
    # Min SNR marker
    p4_min_snr = p4["performance"]["min_snr_awgn_db"]
    ax.axvline(p4_min_snr, color="tab:blue", linestyle=":", alpha=0.5, linewidth=1.2)
    ax.annotate(
        f"P4 maintain\n{p4_min_snr} dB",
        xy=(p4_min_snr, 0.3),
        xytext=(p4_min_snr + 1.2, 0.6),
        color="tab:blue", fontsize=7, alpha=0.8,
    )
    # PMC compressed peak (faint, marked compressed)
    p4_pmc = p4["performance"]["net_bps_pmc_compressed_peak"]
    ax.scatter(
        [p4_snr], [p4_pmc / 1000],
        color="tab:blue", s=60, marker="^", alpha=0.4, zorder=4,
        label=f"PACTOR-4: ~{p4_pmc/1000:.1f} kbps @ +{p4_snr:.0f} dB (PMC compressed, est.)",
    )

    # --- VARA HF: full gear curve (estimated SNR, spec-stated net rate) ---
    vara_snr = [row["snr_db"] for row in vara["snr_vs_rate_curve"]]
    vara_bps = [row["net_bps"] / 1000 for row in vara["snr_vs_rate_curve"]]
    ax.plot(
        vara_snr, vara_bps,
        color="tab:orange", linewidth=2.0, marker="o", markersize=5,
        label="VARA HF: Net Data Rate per level (uncompr., their-spec;\nSNR estimated from conversion assumption)",
    )
    # Third-party delivered point
    tp_snr_mid = sum(vara["performance"]["third_party_peak_snr_awgn_db_range"]) / 2
    tp_bps = vara["performance"]["third_party_peak_bps"] / 1000
    ax.scatter(
        [tp_snr_mid], [tp_bps],
        color="tab:red", s=100, marker="D", zorder=5,
        label=f"VARA HF: ~{tp_bps:.0f} kbps delivered (comparison.md; provenance unverified)",
    )
    # Floor vline
    vara_floor = vara["performance"]["floor_snr_awgn_db_estimated"]
    ax.axvline(vara_floor, color="tab:orange", linestyle=":", alpha=0.5, linewidth=1.2)
    ax.annotate(
        f"VARA floor\n~{vara_floor} dB",
        xy=(vara_floor, 0.3),
        xytext=(vara_floor + 1.0, 0.8),
        color="tab:orange", fontsize=7, alpha=0.8,
    )

    # --- Placeholder for Fractor overlay (0.4 fills this in) ---
    ax.annotate(
        "Fractor measured curve\n(0.4 benchmark → overlay here)",
        xy=(2, 3.5),
        xytext=(2, 3.5),
        fontsize=8.5, color="tab:green", alpha=0.55,
        ha="center",
        bbox=dict(boxstyle="round,pad=0.3", facecolor="lightgreen", alpha=0.2),
    )

    # Aesthetics
    ax.set_xlabel("SNR @ 4 kHz reference bandwidth (dB AWGN)", fontsize=11)
    ax.set_ylabel("Net data rate, uncompressed (kbps)", fontsize=11)
    ax.set_title(
        "Incumbent reference curves — PACTOR-4 and VARA HF\n"
        "VARA SNR axis: estimated from conversion assumption (not spec-stated); "
        "see gauge_assumption field",
        fontsize=10,
    )
    ax.legend(fontsize=7.5, loc="upper left")
    ax.grid(True, alpha=0.3)
    ax.set_xlim(-25, 30)
    ax.set_ylim(0, 9)

    # Annotate evidence-class note
    fig.text(
        0.01, 0.01,
        "Evidence: their-spec | third-party-measured. No Fractor figures. "
        "Compressed rates excluded from main curves — see JSON 'compressed' field.",
        fontsize=7, color="gray",
    )

    plt.tight_layout(rect=[0, 0.04, 1, 1])
    plt.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Plot saved: {out_path}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Validation (light self-check — not a substitute for numerical tests)
# ---------------------------------------------------------------------------

def _validate(record: dict[str, Any]) -> list[str]:
    """Return a list of validation errors (empty = pass)."""
    errors: list[str] = []
    p4 = record["pactor4"]
    vara = record["vara_hf"]

    # PACTOR-4 checks
    if p4["performance"]["net_bps_uncompressed_peak"] != 5512:
        errors.append("P4 net_bps_uncompressed_peak != 5512 (spec §3.3)")
    if p4["performance"]["min_snr_awgn_db"] != -19:
        errors.append("P4 min_snr_awgn_db != -19 (spec §3.3)")
    if p4["performance"]["compressed"] is not False:
        errors.append("P4 performance.compressed should be False")
    if p4["arq"]["cycle_s"] != 1.25:
        errors.append("P4 cycle_s != 1.25")
    # ACK (control signal) vs idle guard must stay distinct (review 2026-08-29 §3):
    # the 0.17 s reserve is propagation idle, NOT the ACK; the ACK is the 0.12 s
    # control signal. A regression that puts 0.17 back into ack_duration_s is the
    # mislabel this fix corrected.
    if p4["arq"]["ack_duration_s"] != 0.12:
        errors.append("P4 ack_duration_s should be 0.12 (control signal), not the 0.17 idle guard")
    if p4["arq"].get("idle_guard_s") != 0.17:
        errors.append("P4 idle_guard_s should be 0.17 (propagation reserve)")

    # VARA checks — spec-stated values
    gear = vara["gear_table"]
    if len(gear) != 11:
        errors.append(f"VARA gear_table has {len(gear)} entries, expected 11")
    if gear[0]["net_data_rate_bps"] != 60:
        errors.append("VARA level-1 net_data_rate_bps != 60")
    if gear[10]["net_data_rate_bps"] != 7536:
        errors.append("VARA level-11 net_data_rate_bps != 7536")
    if gear[0]["net_data_rate_compressed"] is not False:
        errors.append("VARA net_data_rate_compressed must be False")
    if vara["arq"]["data_frame_ms"] != 5225:
        errors.append("VARA data_frame_ms != 5225")
    if vara["arq"]["ack_frame_ms"] != 842:
        errors.append("VARA ack_frame_ms != 842")
    # Cycle = 5225 + 842
    expected_cycle_s = (5225 + 842) / 1000.0
    if abs(vara["arq"]["cycle_s"] - expected_cycle_s) > 0.001:
        errors.append(f"VARA cycle_s should be {expected_cycle_s}")
    # Estimated SNR monotonicity
    snr_curve = [row["snr_db"] for row in vara["snr_vs_rate_curve"]]
    for i in range(1, len(snr_curve)):
        if snr_curve[i] <= snr_curve[i - 1]:
            errors.append(f"VARA SNR curve not monotone at level {i+1}")
    # All VARA estimated SNR flags must be True
    for row in gear:
        if not row["snr_estimate_is_assumption"]:
            errors.append(f"VARA level {row['level']}: snr_estimate_is_assumption must be True")
    # Third-party peak is below spec peak (delivered < raw spec rate)
    if vara["performance"]["third_party_peak_bps"] >= vara["performance"]["net_bps_uncompressed_peak"]:
        errors.append("VARA third_party_peak_bps should be less than spec net peak")
    # 5629 provenance is unverified (review 2026-08-29 §2): it must NOT claim
    # 'third-party-measured' nor cite the Winlink study as its source.
    perf = vara["performance"]
    if perf["third_party_peak_evidence"] != "provenance-unverified":
        errors.append("VARA third_party_peak_evidence must be 'provenance-unverified' (5629 not primary-sourced)")
    if perf.get("third_party_peak_provenance_verified", True) is not False:
        errors.append("VARA third_party_peak_provenance_verified must be False")
    if "winlink.org" in str(perf.get("third_party_peak_source_url", "")):
        errors.append("VARA third_party_peak_source_url must not attribute 5629 to the Winlink study")
    # VARA OFDM symbol timing must be spec-stated (review 2026-08-29 §1), not the
    # derived 26.66/5.33 values. Spec §2.6: 24 ms symbol, 2.6 ms CP, 21.33 ms FFT.
    phy = vara["phy"]
    if phy["ofdm_symbol_duration_ms"] != 24.0:
        errors.append("VARA ofdm_symbol_duration_ms should be 24.0 (spec §2.6), not the derived 26.66")
    if phy["cyclic_prefix_ms"] != 2.6:
        errors.append("VARA cyclic_prefix_ms should be 2.6 (spec §2.6), not the compounded 5.33")
    if phy["fft_block_ms"] != 21.33:
        errors.append("VARA fft_block_ms should be 21.33 (spec §2.6)")

    return errors


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Generate incumbent reference JSON and overlay plot. "
            "Part of WS0 task 0.3 — encodes PACTOR-4 and VARA HF published "
            "figures for the 0.4 par benchmark overlay."
        )
    )
    parser.add_argument(
        "--out",
        default="results/incumbent_reference.json",
        help="Output JSON path (default: results/incumbent_reference.json)",
    )
    parser.add_argument(
        "--plot",
        action="store_true",
        help="Also generate overlay plot to plots/incumbent_reference.png",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Run internal validation checks and exit (no file writes)",
    )
    args = parser.parse_args()

    record = build_record()

    errors = _validate(record)
    if errors:
        print("VALIDATION ERRORS:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)

    if args.validate_only:
        print("Validation passed.", file=sys.stderr)
        return

    # Write JSON
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(record, f, indent=2, ensure_ascii=False)
    print(f"Written: {out_path}", file=sys.stderr)

    # Optional plot
    if args.plot:
        plot_path = "plots/incumbent_reference.png"
        Path(plot_path).parent.mkdir(parents=True, exist_ok=True)
        plot_overlay(record, plot_path)


if __name__ == "__main__":
    main()
