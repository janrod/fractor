# Fast fading — coherent ladder vs the WS4 crawl (WS5.4)

**Evidence class:** `sim` (`channel_sim` Watterson, own-acquisition — never genie).
**Date:** 2026-08-30. Harness: `scripts/run_fast_fade_bench.py` (`results/fast_fade_bench.json`).

> **Superseded in part, 2026-09-28** (`rung8_flutter_floor_2026-09-28.md`): the coherent
> ladder's 10 Hz failures are the acquisition front end (fine timing, the residual-CFO baseline,
> the lead selector — each sized for slow fading), not the equalizer's Doppler tracking. Handed
> the true frame start, rung 8 decodes 10 Hz flutter at FER 0.007 through the station chain, and
> the genie-timed baseband receiver reads 0.000 (BPSK, QPSK) and 0.008 (8-PSK); only 16-QAM
> (0.145) is equalizer-limited at 10 Hz. The measurements below were made on the receiver of
> 2026-08-30 (legacy gate, no alignment) and stand as measured; the "Doppler-limited … tracking
> loss ARQ cannot rescue" reading of them is withdrawn for rungs 6–8.

## The question

WS5.4's acceptance (`todo_from_review_2026-08-29.md`): *"1–2 Hz disturbed profile doesn't
collapse the coherent ladder; 10 Hz flutter session delivers via WS4 crawl."* The rate-control
selector already encodes this — coherent rungs are slow-regime only, the robust crawl rungs
(16/17/18) carry `regimes={"slow","fast"}` and are the ≥1 Hz fallback. This bench measures the
PHY truth the regime gate rests on: does the deployable coherent PHY actually decode at 1 Hz and
fail at 10 Hz, and does the crawl waveform actually deliver at 10 Hz?

## Measurement (50 seeds, own-acquisition)

**Coherent** (SNR@4k **+16 dB**, so fading not noise is the limiter; `build_qam_link` → `OTALink`,
one frame/seed). FER = decoded AND bit-exact.

| rung | `ccir_moderate` (0.5 Hz) | `ccir_poor` (1 Hz) | `flutter_10hz` (10 Hz) |
|------|--------------------------|--------------------|------------------------|
| 8 `turbo-bpsk-803bps`  | 0.14 | 0.30 | **0.44** |
| 7 `turbo-qpsk-1523bps` | 0.08 | 0.26 | **0.48** |

**Crawl** (SNR@4k **−5 dB**, well above every crawl floor; `SplitBaudLink` at the shipped rung, one
96-bit crawl-DATA frame/seed). `d` = detection, `f` = FER.

| rung | `ccir_poor` (1 Hz) | `flutter_10hz` (10 Hz) |
|------|--------------------|------------------------|
| 16 `robust-crawl-establish` | d1.00 / f0.00 | **d1.00 / f0.00** |
| 17 `robust-crawl-deep`      | d1.00 / f0.00 | **d1.00 / f0.00** |
| 18 `robust-crawl-hold`      | d1.00 / f0.00 | **d1.00 / f0.00** |

## Verdict — both acceptance criteria hold

**10 Hz flutter delivers via the WS4 crawl — cleanly.** All three crawl rungs are bit-exact
through 10 Hz flutter (0/50 errors each), detection 1.00. The split-baud FSK preamble + `k9_r13`
low-baud payload rides the fast fade the coherent equalizer cannot: the low baud + repetition put
many fade cycles inside one symbol integration, averaging the flutter out. This is the fallback
the regime gate routes to.

**The coherent ladder is Doppler-limited at 10 Hz, and the regime gate is now measurement-backed.**
Coherent FER rises monotonically with Doppler (0.14 → 0.30 → 0.44 for BPSK; 0.08 → 0.26 → 0.48 for
QPSK). At 10 Hz nearly half the frames fail — a session on a coherent rung would stall — so
excluding coherent rungs at fast fade (and falling to crawl) is correct, not conservative.

**"1–2 Hz doesn't collapse the coherent ladder" — holds at the session level, with the caveat the
single-frame number needs.** The 1 Hz coherent FER (0.26–0.30) is *not* a Doppler-tracking failure:
it is dominated by the flat-fading null floor a single un-ARQ'd frame hits regardless of SNR or
equalizer (WS5.1 measured the same 0.22–0.42 at 2 ms / 18 dB — `delay_spread_ws5.md`, "Confound 1").
A live session ARQ-retransmits through a null; this single-frame bench does not. The quantity that
*is* Doppler is the 1 Hz → 10 Hz delta (+14–22 points), the tracking loss ARQ cannot rescue. So at
1–2 Hz the coherent ladder is null-limited (session-recoverable), not Doppler-collapsed — it does
not need the crawl until the fade turns over within the frame (10 Hz).

## What this does and does not bound

- It bounds the **PHY trend** (coherent Doppler-viable at ≤1 Hz, Doppler-limited at 10 Hz; crawl
  Doppler-immune at the tested margin) and confirms the **crawl fallback works at 10 Hz**.
- It does **not** measure a live two-station session's end-to-end goodput through a fade — that is
  the wall-clock sim's job, and the selector logic (regime gate, unknown-Doppler fail-closed) is
  already unit-tested in `arq/tests/test_rate_control.py`. The **on-air Doppler feed** that would
  drive the gate live (DopplerTracker → RungLink → `sess.on_burst`) is still stubbed on the field
  station (hardcoded `on_burst(heard, 10.0, None)`) — deferred with the Hamlib station track; the
  selector *design* is done and correct, only its live measurement wiring is deferred.
