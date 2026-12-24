# The v5 rung map (W-v5 step B2, 2026-10-21)

`DEFAULT_LADDER` was renumbered from v4's sparse 0–27 to a dense 0–15: the 16 selectable rungs keep their v4
order, and the indices no session could select were deleted (owner, DECISIONS 2026-10-21; the plan is
[`prd_wire_v5_2026-10-13.md`](prd_wire_v5_2026-10-13.md) §4). Rung **names** did not change, so a name identifies a
rung across the boundary. Code that reads data recorded under v4 translates through `arq.rate_control.V4_RATE_IDX`
(v5 → v4) or `active_sounding_plan.v4_spec_to_v5`. Evidence for the change:
[`v5_b2_renumber_2026-10-21.md`](../bench_results/v5_b2_renumber_2026-10-21.md).

**Records dated before 2026-10-21 use the v4 numbers.** Bench records, the devlog, DECISIONS entries, PRDs and
corpus manifests keep the index they were written under; the living documents use v5.

| v5 | v4 | name |
|---|---|---|
| 0 | 0 | turbo-good-16qam-r34-5554bps |
| 1 | 3 | turbo-good-8psk-2901bps |
| 2 | 6 | turbo-8psk-2184bps |
| 3 | 8 | turbo-bpsk-803bps (the anchor) |
| 4 | 16 | robust-crawl-establish |
| 5 | 17 | robust-crawl-deep |
| 6 | 18 | robust-crawl-hold |
| 7 | 19 | robust-mid-57bps |
| 8 | 20 | robust-mid-198bps |
| 9 | 21 | robust-mid-99bps |
| 10 | 22 | turbo-bpsk-nr14-344bps |
| 11 | 23 | turbo-good-qpsk-lift4x-1747bps |
| 12 | 24 | turbo-16qam-lift4x-2678bps |
| 13 | 25 | turbo-qpsk-lift4x-1377bps |
| 14 | 26 | robust-deep-28bps |
| 15 | 27 | turbo-good-64qam-r23-lift4x-6750bps |

**Deleted, with no v5 index:**
- **v4 1, 2, 4, 5, 7:** the retired coherent rungs (retired from selection 2026-10-09..12).
  - v4 4, 5 and 7 were replaced by their 4× twins, now 11, 12 and 13.
  - v4 1 and 2 were never picked.
- **v4 9–15:** reserved for the non-coherent floor family, whose code was deleted 2026-10-11.

A corpus block keyed on a deleted rung loads as `"v4-<n>"` and can no longer be decoded: its waveform went with it.

**Legacy waveform names keep their v4 spelling**, because they name recorded waveforms rather than indices:
`18-m2`, `17-b50` and `p9-L384`.
