# PRD — the reply window does not see the peer's decode latency (2026-09-29, `sim`)

**Status: measured; owner gate open.** Branch `ws-h/reply-window` (`63bf6e2`, both switches
default off).

## Problem (`sim`; the bench case that motivated it was an artefact)

**Corrected 2026-09-30.** This PRD was motivated by the 0 dB weak-path bench, where direction A
failed in every arm and the FTX-1F's reply arrived ~2.9 s after the sender unkeyed, against a
3.08 s listen ceiling. That lateness was a symptom. The FTX-1F was codec-starved (RF gain 0.26,
−70 dBFS), and the streaming receiver's full-band energy tracker never declared its carrier. Every
window ran to its ceiling and the pair desynchronised; the fix for that is `ws-h/tracker-inband`
(`ack_detected_bench_2026-09-29.md`). **So no bench measurement supports this PRD.** What remains
is the `sim` case below: a genuinely slow peer (a Pi, G4), where the peer's decode latency does
grow past a fixed window. The two terms still stand as design facts:

1. **The 0.41 s keying bracket is missing.** Coherent rungs price a frame with `frame_airtime_s`,
   0.41 s short of what the radio keys (rung 8: 1.580 against 1.990) — the standing
   "`frame_airtime_s` is a price" trap, here in the listen window.
2. **Nothing measures the peer's reply latency.** `turnaround_s` is a constant; the peer's
   decode time is not, and grows as SNR falls and as the host gets slower (the Pi, G4).

## Prior art (`open-source`, from `prior_art_arq.md`)

- **Mercury:** `ack_timeout = frame_duration + channel_guard (0.4 s) + ACK_return_time`, rounded
  up, "empirical values from NVIS HF path OTA testing" — 7–14 s against 3.7–7.4 s frames, i.e.
  **~5 s of fixed slack**. Generous, constant, per mode.
- **ARDOP:** repeat interval 1.5–2.1 s **plus the measured remote leader** — it measures one
  property of the peer and adds it.
- **TCP (RFC 6298):** RTO = SRTT + 4·RTTVAR, exponential backoff on timeout, reset on a
  measurement — the standard answer when the round trip is unknown and moving.

**Baseline copied:** RFC 6298 applied to the one term that moves, the peer's reply latency
(`link.last_reply_at_s`, already measured per decode). **Improvement over Mercury:** slack only
where the peer is slow, so a prompt peer keeps a tight window rather than paying ~5 s every turn.

## Solution (two `TurnConfig` switches, both default off)

- `listen_keydown_bracket_s` (0.41 to fix): added to the listen extra.
- `adaptive_reply` (+ `adaptive_reply_max_s = 8.0`): extra += max(0, SRTT + 4·RTTVAR −
  turnaround_s) + backoff; backoff doubles on a timeout (floor 0.5 s, cap 8 s) and resets on a
  decode.

## Falsifiers and results (protosim, 8 seeds; `cpu_factor` scales the peer's decode time)

Kill, written first: > 5% goodput cost anywhere the peer is prompt, or any invariant violation.

| cpu | arm | bracket only | bracket + adaptive |
|---|---|---|---|
| ×6 (reproduces the bench) | static+12 | 1.24× | **3.51×** (100 → 24 s) |
| | static+4 | 1.02× (1W/7L) | **3.42×** (187 → 42 s) |
| | fade→0 | 1.21× | 1.44× |
| | h6-static0 | — | 1.01× |
| ×3 | static+4 | 0.99–1.00× | **0.94× — kill borderline** |
| | fade→0 | 0.99–1.00× | 0.98× |
| ×1 (standard matrix) | all | 0.99–1.00× | 0.97–1.00×, all complete |

0 invariant violations in every arm.

## Reading

- The bracket alone is a real defect, but only the right size where the reply is barely late;
  it is not the cure.
- Adaptive is the cure where the peer is slow (×6: 3.4–3.5×), and costs up to ~3% where the peer
  is prompt, reaching 6% on one arm at ×3. The cost is a longer wait on a genuinely lost
  reply, since the window grows from the learned latency plus backoff.

## Gate

1. **Bracket: GO as a defect fix**, but it moves pinned timing tests, so the owner's call on
   touching them.
2. **Adaptive: GO opt-in** (a station flag), **not default.** The 0 dB direction-A bench case can
   no longer validate it: it was the tracker artefact. A default-on decision needs a genuinely slow
   peer (the Pi) or the HackRF weak-RF path. Before default-on, tighten the ×3 borderline: cap the backoff lower,
   or apply RTTVAR only after ≥ 3 samples. That is a sweep, not a pick.
3. Decode speed (`decode_speed_2026-09-29.md`, −19…−35%) shrinks the latency this chases. It
   is complementary, not an alternative: the Pi is slower than the Mac by a factor this
   project has not measured.
