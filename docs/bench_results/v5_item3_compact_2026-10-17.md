# W-v5 item 3: the compact deep DATA frame against its falsifier (2026-10-17)

Dated record; not edited after the fact. Owner GO 2026-10-17 to build, the falsifier tightened before
the build ([`prd_wire_v5_2026-10-13.md`](../reference/prd_wire_v5_2026-10-13.md) §2,
[`DECISIONS.md`](../DECISIONS.md)). Built behind `--compact-deep-data` / `compact_deep_data` (`arq/frame.py`,
`arq/link.py`, `arq/turn.py`), default off. Evidence class `sim` (protosim) for the session legs.

## The layout

Version nibble 6, type DATA, seq (8), four flags, length (3), payload, then a CRC-16 seeded by the
session id (Mercury's session CRC seed), zero tail bits. Dropped: `ack_seq`, `snr_q`, `doppler_q`,
`rate_idx`, `burst_len`, `more_queued`. A parsed compact frame is marked so the session reads no ack or
report from it; the a-priori claim on a data pass is the compact one first, then v4's on a miss.

## Leg 1 first: false accepts on noise (`scripts/run_v5_item3_compact.py --false-accept`)

Structural pass rate on 2 000 000 uniform 96-bit blocks, before the 2⁻¹⁶ CRC (the bar: v4 and compact
together within 2× of v4 alone):

| layout | v4 | compact | together / v4 |
|---|---|---|---|
| **7-byte payload** (the paper design) | 1.235e-4 | 2.635e-4 | **3.13× — fails** |
| **6-byte payload, length 7 reserved** (built) | 1.235e-4 | 5.0e-7 | 1.00× — holds |

A 7-byte payload left 2 tail bits to check; capping at 6 leaves at least 10. The capacity is 6 bytes a
frame against v4's 1. Counting v4's separate 8-bit session filter, which compact folds into its CRC
seed, in-session false DATA frames run about 3× v4's, at an absolute 1.5e-11 per decode.

## Leg 2: protosim, paired by seed (16 seeds, `moderate`, robust control, up to 3 h)

| cell | shipped: done, median | compact: done, median | × |
|---|---|---|---|
| 600 B, −15 dB | 16/16, 11.8 min | 16/16, 11.8 min | 1.000 |
| **600 B, −16 dB** | 15/16, 65.2 min | 16/16, **36.3 min** | 1.85 |
| **600 B, −17 dB** | 0/16 | **16/16, 45.8 min** | — |
| 600 B, −18 dB | 0/16 | 16/16, 56.2 min | — |
| 600 B, −20 dB | 0/16 | 16/16, 88.8 min | — |
| 60 B, −15 / −16 dB | 8.3 / 15.2 min | 8.3 / 15.2 min | 1.000 |
| 60 B, −17 / −18 / −20 dB | 43.3 / 50.3 / 83.3 min | 16.2 / 17.8 / 24.5 min | 2.68 / 2.83 / 3.40 |

Standing matrix and deep fades: every scenario 1.000× but `fade+6-to--13@10s`, **0.968×** (11 of 16
seeds identical, four slower by 0.4–6%, one faster). Zero invariant or integrity failures; no cell
completes fewer.

## Verdict, by the falsifier as written

* 600 B at −17 dB on ≥ 12/16 within 3 h: **holds** (16/16).
* −16 dB median ≤ 33 min: **fails** (36.3 min, 1.8× rather than 2×). The 6-byte cap forced by leg 1
  costs this: at 7 bytes the same cell would run about 31 min (arithmetic, not measured).
* No shallower cell or scenario below 0.98×: **fails** on `fade+6-to--13@10s` (0.968×). Seed 2, the
  slowest: 2 fewer rate changes (12 against 14), 4 more key-downs, 2 more lost frames. Consistent with the
  cost the design accepted, the SNR report a compact DATA frame no longer carries, not traced to the
  frame.
* False accepts within 2× of v4: holds (6-byte layout).

**Parked as written; `compact_deep_data` stays off.** What it would buy, for the owner's decision: 600 B
moves from impossible to 46–89 min at −17…−20 dB@4k, and 60 B runs 2.7–3.4× faster there, at a 3% median
cost on one deep-fade scenario and 1.8× instead of 2× at −16 dB.
