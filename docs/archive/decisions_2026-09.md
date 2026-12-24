# Decisions, September 2026 (archived from `DECISIONS.md` 2026-11-25)

The owner's gates of 2026-09-13 to 2026-09-30, moved unchanged from [`DECISIONS.md`](../DECISIONS.md) to keep it within its line budget; newest first. Links are as written then, relative to `docs/`.

| date | decision | where |
|---|---|---|
| 2026-09-30 | **Detected ACK and short control frame default on; the coherent compact control frame retired by deletion** | [`prd_ack_ir_2026-09-29.md`](../reference/prd_ack_ir_2026-09-29.md) |
| 2026-09-30 | **Retire legacy by deletion** (git keeps it; no runnable archive) | [`station_versions.md`](../reference/station_versions.md) |
| 2026-09-29 | **ACK/IR: build and prove behind a flag; ship on delivered goodput** (IR then falsified, 2026-09-30) | [`prd_ir_harq_extension_2026-09-30.md`](../reference/prd_ir_harq_extension_2026-09-30.md) |
| 2026-09-28 | **Fifteen gates**, among them: message CRC-32 integrity; rung 8 priced on its chain row; per-rung preamble rule (rung 16 L48, rung 18 L384); antenna-band interlock; opt3 (gate 11); O2 detector (gate 12); control rides the fade-fallback rung capped at 19 (gate 13); protosim per-frame timing default (14); P7 known bits on the crawl rungs (15) | [`devlog.md`](../devlog.md) "Owner gates taken 2026-09-28" |
| 2026-09-27 | **Six gates**: adaptive channel-estimate alignment on; station back to 6 taps; time-bounded hold at 900 s; CW ID in the station; %-of-Shannon on payload bits; par-bench housekeeping | [`devlog.md`](../devlog.md) "Owner gates taken 2026-09-27" |
| 2026-09-26 | **C1 S2 fade fallback enabled at N = 3 / extra 4; `fer_key` wired for rungs 19/20/21; T2 recommendation 2** | [`c1_s2_implemented_2026-09-25.md`](../bench_results/c1_s2_implemented_2026-09-25.md) |
| 2026-09-25 | **Listen-before-talk, ARDOP-style** (CALL/retry only, never in-session data); **P11 staged**: rung 16 to L48 after an on-air A/B | [`prd_a8_listen_before_talk.md`](../reference/prd_a8_listen_before_talk.md) |
| 2026-09-24 | **Station identification**: CW ID for the sounding harness, periodic ID for the deployable | [`prd_station_identification.md`](../reference/prd_station_identification.md) |
| 2026-09-24 | **Rung 19's floor re-declared −10.0, then reverted to −11.0 the same day** (gate reopened; measured right 2026-09-25) | [`prd_rung19_floor_reopened.md`](../reference/prd_rung19_floor_reopened.md) |
| 2026-09-23 | **G1 restated** to ≥ 30% of Shannon on a fading channel; **rungs 20/21 shipped** | [`why_we_sit_at_25_percent_of_shannon.md`](../reference/why_we_sit_at_25_percent_of_shannon.md) |
| 2026-09-22 | **Rung 19 shipped**, re-pointed the same night at P8's m = 32 | [`mid_ladder_mary_2026-09-22.md`](../bench_results/mid_ladder_mary_2026-09-22.md) |
| 2026-09-21 | **Symbol rate 2400 → 2000 Bd** for the US −26 dB limit | [`decision_occupied_bandwidth_2026-09-21.md`](../reference/decision_occupied_bandwidth_2026-09-21.md) |
| 2026-09-13 | **T/2 receive default on; the port target is Rust** (porting itself still a kill gate, paused) | [`prd_rust_port.md`](../reference/prd_rust_port.md) |
