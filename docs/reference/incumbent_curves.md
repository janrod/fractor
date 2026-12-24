# Incumbent reference curves

> **2026-09-22 — what the incumbents actually publish, after reading the primary sources.**
> **Neither publishes a rate-vs-SNR curve.** The SCS P4dragon manual (45 pp.) gives one
> operating point — 5512 bps @ ca. +17 dB AWGN "after all protocol overhead" — a −19 dB
> minimum for maintaining a connection, and raw rates of 9000 uncoded / 7500 coded. There
> is no per-level table; `results/incumbent_reference.json` correctly carries
> `per_level_rates: None`. The VARA specification (rev 2.0.0) gives net rates for eleven
> levels and **no SNRs whatsoever** — the SNR axis in this repo is a conversion assumption
> this project wrote, and for VARA L11 to sit at PACTOR-4's spectral efficiency its true
> SNR would have to be 23.8 dB rather than the 15.2 assumed. Treat any per-level
> comparison as being against numbers nobody published, and prefer the four anchors that
> are real: P4's 5512 @ +17 AWGN, P4's −19 dB minimum, VARA's 60→7536 *range*, and VARA's
> real-world 180–600 bps.
>
> What the specs *do* give, and what turned out to matter more, is **structure**: both
> protocols run a coherent-equalized fast family, a **non-coherent or differential robust
> family between it and the floor**, and a **dedicated control waveform in a third
> modulation class** (PACTOR's 40-bit control signal; VARA's 842 ms 2×48-tone FSK at
> 6 dB PAPR). Both also hold **frame duration fixed across every level** — PACTOR a 1.25 s
> synchronous cycle, VARA a 196-symbol / 5225 ms DATA block. The mapping against Fractor's
> three families is in [`../ARCHITECTURE.md`](../ARCHITECTURE.md) "Gaps, layer by layer".

What is encoded in `scripts/incumbent_reference.py` /
`results/incumbent_reference.json`, and how to use it without shooting yourself
with the two standard HF-modem comparison traps.

---

## What is encoded

Two protocols: **PACTOR-4** (SCS, 2010) and **VARA HF** (EA5HVK, 2018).
These are the protocols Fractor's WS7 par table benchmarks against.
All numbers are their numbers — no Fractor figures appear here or in the JSON.

### PACTOR-4

Source: SCS P4dragon DR7800 installation guide §3.3 — the manufacturer's own
published specification.  Evidence class: `their-spec`.

| Field | Value | Source |
|---|---|---|
| Speed levels | 10 | §3.3 |
| Modulation | DBPSK/DQPSK (non-coherent, SF 16) + BPSK–32QAM (coherent) | §3.3 |
| Symbol rate | 1800 Bd | §3.3 |
| Bandwidth | 2400 Hz @ −40 dB | §3.3 |
| Net peak rate (compression OFF) | **5512 bps** @ +17 dB AWGN | §3.3 |
| Net raw rate | 9000 bps uncoded / 7500 bps coded | §3.3 |
| PMC compressed peak (plain text) | ~10 500 bps (5512 × 1.9) | §3.3 + calc |
| Minimum SNR to maintain | **−19 dB AWGN** | §3.3 |
| Fixed cycle | **1.25 s** (synchronous) | prior_art_arq.md |
| Per-level rate table | **Not published** | §3.3 gives aggregates only |

The 1.25 s cycle is fixed and synchronous — both ends know when the channel
reverses; no listen-window guessing. prior_art_arq.md budgets it as three
distinct terms: **0.96 s packet + 0.12 s control signal (the ACK) + 0.17 s idle
reserved for propagation**. The ACK proper is the 0.12 s control signal (a
P1/P2-lineage figure — the exact P4 control-signal duration is not in the public
manual); the 0.17 s is the propagation guard, **not** the ACK. The JSON keeps
them separate (`ack_duration_s: 0.12`, `idle_guard_s: 0.17`) so an ACK-overhead
comparison cannot silently pick up the guard. P4's minimum-maintain SNR is
−19 dB AWGN; the establish floor is slightly higher (~−17.5 dB, from the
review's WS7 par table).

### VARA HF

Source: VARA HF Modem Specification rev 2.0.0, EA5HVK, April 5 2018.
Evidence class: `their-spec` for rates and frame timing; `third-party-measured`
for the SNR@4k conversion and delivered-rate figures.

| Field | Value | Source |
|---|---|---|
| Speed levels | 11 | spec §2.3 |
| PHY | OFDM, 52 carriers, 42 Bd | spec §5.1 |
| OFDM symbol | **24 ms** (2.6 ms CP + 21.33 ms FFT block) | spec §2.6 |
| Data frame | **5225 ms** (196 OFDM symbols) | spec §5.1 |
| ACK frame | **842 ms** (2×31 FSK symbols, 48 tones) | spec §5.2 |

The OFDM symbol is **24 ms** with a **2.6 ms cyclic prefix** (spec §2.6, verbatim;
par. 2.6 prose also says "a cyclic prefix of 3 ms" — the spec's own rounding).
The CP is the delay-spread-tolerance dimension for the WS7 par table: do **not**
use the derived 26.66 ms (= 5225/196, the DATA-frame per-symbol slice and the
ACK-FSK symbol duration) as the OFDM symbol, nor 5.33 ms (a compounded
26.66 − 21.33) as the CP — both were wrong in an earlier revision.
| Cycle (component sum) | 5225 + 842 = **6067 ms** | spec |
| Bandwidth | 2400 Hz | spec §2.2 |
| PAPR (data) | 9 dB | spec §2.4 |
| PAPR (ACK) | 6 dB (two parallel FSK) | spec §2.4 |
| ACK as share of data | 842 / 5225 = **16%** | spec + calc |
| Net Data Rate range | **60–7536 bps** (uncompressed) | spec §2.3 / §5.1 table |
| Level-11 net rate | **7536 bps** (32QAM) | spec §5.1 table |
| Delivered peak (provenance unverified) | **~5629 bps** @ ~14.5–16 dB@4k | comparison.md landscape row (upstream unverified) |
| Real-world on-air | 180–600 bps | N1CLC field tests |
| Compressed headline | 7050 bps (2300 Hz) / 8489 bps (2750 Hz) | their marketing |

Full per-level gear table (all spec §5.1):

| Level | Mod | Bytes/packet | Net rate (bps) | User rate (bps) |
|---|---|---|---|---|
| 1 | BPSK | 20 | 60 | 50 |
| 2 | BPSK | 32 | 126 | 105 |
| 3 | BPSK | 71 | 260 | 217 |
| 4 | BPSK | 150 | 529 | 441 |
| 5 | BPSK | 308 | 1070 | 892 |
| 6 | BPSK | 626 | 2143 | 1786 |
| 7 | 4PSK | 1257 | 3214 | 2641 |
| 8 | 8PSK | 1887 | 4287 | 3511 |
| 9 | 8PSK | 2951 | 5024 | 4115 |
| 10 | 16QAM | 3690 | 6281 | 4972 |
| 11 | 32QAM | 4429 | 7536 | 5802 |

"Net Data Rate" = uncompressed data-link throughput (the column to compare
against Fractor's uncompressed delivered rate).  "User Data Rate" = lower
application delivery rate after VARA's internal overhead (1B control + 2B CRC
per block); this is NOT external compression.

---

## Conversion assumption: VARA S/N gauge → SNR@4k

VARA's software displays a proprietary "S/N gauge" — an internal quality
metric, not calibrated dB SNR in a standard noise bandwidth.  The spec
(rev 2.0.0) does **not** publish a per-level S/N gauge table or a
gauge-to-SNR conversion.

The JSON's `gauge_assumption` field documents this explicitly.  The conversion
used to place VARA levels on a shared SNR@4k axis (for overlay plots) is:

- Level 11 (32QAM, 7536 bps net) becomes reliable at approximately
  **+14.5 to +16 dB SNR in a 4 kHz reference bandwidth** on AWGN.
  Source: comparison.md §VARA HF row + adversarial review 2026-08-29.
- Level 1 floor: approximately **−15 to −20 dB@4k**.
  Source: comparison.md 'VARA gears to ~−15/−20 gauge'.
- Intermediate levels: linearly interpolated in dB between these two anchors.
- Uncertainty: **±1–2 dB per level**.

Every SNR value on the VARA curve in the JSON has `snr_estimate_is_assumption: true`.
Any overlay plot using this axis must label the VARA curve as
"estimated from conversion assumption, not spec-stated."

---

## The two traps (from comparison.md — read before plotting)

### Trap 1: Compressed vs uncompressed

VARA and PACTOR quote headline rates **with** built-in source compression on
compressible text.  Fractor's raw figures are uncompressed.  The JSON encodes
a `compressed` boolean on every rate datum.

- PACTOR-4: **5512 bps uncompressed** (`compressed: false`) vs ~10 500 bps
  with PMC on plain text (`compressed: true`).
- VARA: **7536 bps uncompressed Net Data Rate** vs 7050/8489 bps compressed
  marketing headline (`compressed: true`).
- The comparison.md figure of ~5629 bps is a delivered estimate with
  **unverified upstream provenance**, also `compressed: false` — lower than the
  spec peak. It is traceable only to comparison.md's landscape row; the Winlink
  comparison PDF was fetched and does **not** contain 5629 (its metric is
  bytes/minute), and comparison.md's own citations for that row (spec / dev page
  / sigidwiki) do not state it either. The JSON tags it
  `evidence: "provenance-unverified"`, `third_party_peak_provenance_verified: false`.
  Do not cite it as a measured incumbent number without independent verification.

Always check the `compressed` field before citing a number from this JSON.
Do not compare their compressed peaks to Fractor's uncompressed figures.

### Trap 2: Bench-peak vs real-world

All peaks in the table assume near-AWGN, high-SNR conditions.  On real
ionospheric paths every mode collapses by an order of magnitude:
VARA delivers 180–600 bps in N1CLC's field tests.  No comparable
Fractor real-HF figure exists yet (Monkey #2 is deferred).

---

## How to use this from the 0.4 benchmark harness

```python
from scripts.incumbent_reference import build_record, PACTOR4, VARA_HF

record = build_record()

# PACTOR-4 single reference point (uncompressed, their-spec)
p4_ref_bps = record["pactor4"]["performance"]["net_bps_uncompressed_peak"]   # 5512
p4_ref_snr = record["pactor4"]["performance"]["net_bps_uncompressed_peak_snr_awgn_db"]  # 17.0

# VARA curve (uncompressed net rates, estimated SNR axis)
vara_curve = record["vara_hf"]["snr_vs_rate_curve"]
# Each entry: {"snr_db": ..., "net_bps": ..., "snr_is_estimated": True, ...}

# Always propagate the evidence class to the plot label
for pt in vara_curve:
    assert pt["snr_is_estimated"], "VARA SNR is estimated — label accordingly"
    assert not pt["compressed"], "These are uncompressed net rates"
```

See `scripts/incumbent_reference.py` for the full `JSON_SCHEMA` dict (also
embedded in the JSON under `"json_schema"`), which the 0.4 agent can import
directly for schema validation.

---

## Sources

- PACTOR-4: [SCS P4dragon manual §3.3](http://www.pactor.com/Pactor4.pdf) —
  manufacturer specification.
- VARA HF: [Spec rev 2.0.0](https://sbcara.org/wp-content/uploads/2025/08/VARA-Specification.pdf) —
  EA5HVK, April 2018.
- Delivered peak (~5629 bps): traceable only to `docs/reference/comparison.md`'s
  landscape row; upstream provenance unverified. The
  [Winlink comparison study](https://winlink.org/sites/default/files/downloads/a_winlink_digital_mode_performance_comparison_based_on_the_ionis_sim_hf_vhf_channel_simulator_-_november_2_2020_0.pdf)
  was fetched and does **not** contain 5629 (its metric is bytes/minute) — it is
  recorded in the JSON as a disproven attribution, not a source.
- Real-world on-air rate: [N1CLC field tests](https://www.n1clc.com/2022/06/winlink-email-using-vara-hf.html).
- Context and evidence classes: `docs/reference/prior_art_arq.md`,
  `docs/reference/comparison.md`.
