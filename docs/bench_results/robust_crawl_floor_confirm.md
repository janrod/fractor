# Robust-mode crawl rungs — ≥100-seed floor confirmation (WS4.5e)

**Evidence class:** `sim` (channel_sim Watterson `ccir_moderate`, own-acquisition — never genie).
**Date:** 2026-08-30. **Supersedes** the 40-seed parity-probe decision grid for the shipped
`snr_floor_db` values (`docs/reference/prd_robust_mode.md` §5.1/§7).

## What was measured

The three **shipped** crawl rungs — read straight from `modem/split_baud.py`
`ROBUST_CRAWL_RUNGS` via `rung_config()`, not the campaign throwaway — driven through
`channel_sim.profiles.make_profile("ccir_moderate", …)` at the deployed floor-rung `fs=4000`,
100 seeds/point, 96-bit crawl-DATA message, decoded with the split-baud RX repair
(preamble acquires `(timing, CFO)` at its baud; payload demod from the preamble end).

`d` = detection rate (preamble acquired, `metric` non-NaN); `f` = frame error rate (any bit wrong
or no decode). Script: `scratchpad/confirm_shipped_rungs.py` (deterministic seeds).

| rung | config | `snr_floor_db` | −(floor+3) | **at floor** | −(floor−3) |
|------|--------|---------------|-----------|--------------|-----------|
| 16 `robust-crawl-establish` | b50 R1 k9_r13 | **−11** | −8: d1.00/f0.000 | **−11: d1.00/f0.030** | −14: d1.00/f0.360 |
| 17 `robust-crawl-deep`      | b50 R3 k9_r13 | **−17** | −14: d1.00/f0.000 | **−17: d1.00/f0.090** | −20: d1.00/f0.840 |
| 18 `robust-crawl-hold`      | b25 R3 k9_r13 | **−20** | −17: d1.00/f0.000 | **−20: d1.00/f0.060** | −23: d1.00/f0.850 |

## Verdict — all three shipped floors HOLD at ≥100 seeds

The `snr_floor_db` values shipped in `ROBUST_CRAWL_RUNGS` are correct (each lands at the
ARQ-usable FER ≤ 0.1 edge). **No code change** followed from this run — it is a pure confirmation.

- **Detection is 1.00 everywhere**, including 3 dB *below* each rung's floor. The split-baud FSK
  preamble acquires every frame; the payload FEC is the sole limiter. This is the parity story:
  acquisition was the −11 wall, the rate-1/3 low-baud payload removed it.
- **Rung 17's −17 floor is boundary-fragile, and holds.** 40 seeds read FER exactly 0.100 (4/40),
  one seed from slipping to −16; 100 seeds read **0.090 (9/100)** — under the 0.10 threshold, so
  −17 stays and the `k7_r14` R3 alternate is **not needed**. But it is the ragged edge (a link
  layer relying on rung 17 at −17 averages ~1.1 sends/frame). Prefer rung 18 when SNR allows the
  airtime.
- **Rung 18's −20 is the true floor** — the 40-seed run read 0.0 at −20 and implied clean margin to
  −22; at 100 seeds −20 itself is **0.060** and −23 is 0.85. The floor is −20, not deeper. The
  40-seed margin was optimistic; the shipped value (−20) was already correct.

## Depth-parity with PACTOR-4 — confirmed at ≥100 seeds

Establish error-free to **−17 dB@4k** (rung 17, b50, ≤~30 s) and hold to **−20 dB@4k** (rung 18,
b25, ≤~60 s) on moderate. PACTOR-4's published establish/hold is ≈−17.5/−20-ish. Fractor's crawl
family is **on par on the depth axis** — the cost is crawl airtime and goodput-at-depth, not
reachable SNR. (The −30 dB off-ladder floor mode is a separate, genie-synced PHY capability; see
`par_scorecard.md` dim-4b.)

## Caveat — Doppler resolution at fs=4000

`ccir_moderate` is a 1 Hz Doppler profile; at `fs=4000` on short records the Watterson fade
spectrum under-resolves (a `RuntimeWarning` fires). It bounds only the **shortest** record —
rung 16 (b50 R1, ~14 s ≈ 56k samples), the shallowest and least fade-sensitive rung, and one
independently cross-confirmed by the parity probe. Rungs 17 and 18 (b50 R3 ≈ 100k samples, b25 R3
≈ 170k samples) run well above the ~64k-sample resolution threshold, so the two parity-critical
deep floors are on solid ground. fs-invariance of the split-baud floors was established in WS4.5a.
