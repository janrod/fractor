# H5: late frames die only on SLOW channels, and the collapse is per-frame FER

**Evidence class:** `passband-sim`. `scripts/run_burst_position_sweep.py`, rung 7,
16-frame bursts (12.79 s), +10 dB@4k, 8 Hz CFO, 48 trials per channel, through `RungLink`
(passband modem + own acquisition + CFO).

## The question H5 never separated

H5 records a **43% burst-size collapse from 0.1 Hz to 5 Hz Doppler** with no mechanism.
2026-09-23 added real-path evidence that sharpened it: rung 7 delivered **8/8** frames in a
10.7 s burst to taiwan and **12/16** in a 21.8 s burst to the Philippines, with the losses
**clustered at the end** (frames 8 and 13–15) rather than spread evenly.

Two very different things produce that, and they need opposite fixes. If a burst has a
failure *profile* — late frames dying more — the answer is to cap burst length. If it has a
flat failure *rate*, burst length costs nothing per se and the answer is retransmission
strategy.

## The answer: it depends on fade rate, and the dependence is backwards from the guess

P(frame *i* decodes) against position, by channel:

| profile | Doppler | pos 0 | pos 15 | 1st half | 2nd half | Spearman ρ | p |
|---|---|---|---|---|---|---|---|
| `good` | 0.1 Hz | 0.81 | 0.62 | 0.708 | 0.573 | **−0.758** | 0.0007 |
| `moderate` | 0.5 Hz | 0.52 | 0.38 | 0.474 | 0.430 | **−0.596** | 0.015 |
| `poor` | 1 Hz | 0.60 | 0.56 | 0.521 | 0.503 | −0.283 | 0.29 |
| `flutter` | 10 Hz | 0.54 | 0.33 | 0.396 | 0.419 | −0.062 | 0.82 |

**The positional decay is strongest on the SLOWEST fading and disappears as Doppler rises**
— |ρ| falls monotonically 0.758 → 0.596 → 0.283 → 0.062 across four independent channel
conditions. That monotone ordering across separate experiments is the robust part; the
per-profile p-values treat 16 aggregated positions as independent when they share 48
underlying trials, so they are indicative rather than exact.

**Mechanism, and it is coherence time.** One acquisition serves the whole burst. On a slow
channel the estimate established at acquisition stays roughly true for a while and then
drifts, so late frames are decoded against an increasingly stale picture — a monotone
decay. On a fast channel every frame sees an essentially independent draw, so position
carries no information at all and the profile is flat. The same coherence-time argument
explains the cliff-width split measured the same day
(`cliff_width_2026-09-23.md`): fast fading averages within a frame and sharpens thresholds.

## What H5's 43% actually is

**Per-frame FER, not burst structure.** Overall decode probability falls **0.641 (`good`) →
0.408 (`flutter`)**, a **36% relative drop**, against H5's stated 43% collapse from 0.1 Hz to
5 Hz. The burst gets worse because every frame in it gets worse, not because it is long.

So the fix is regime-dependent, and a single burst-length cap is the wrong shape of answer:

* **Slow paths (≲0.5 Hz)** — position is real and worth up to 0.135 of decode probability
  across a 16-frame burst. Capping burst length helps here, and so would re-tracking or
  re-acquiring mid-burst, which is the cheaper lever if the cost is a few symbols.
* **Fast paths (≳1 Hz)** — position costs nothing measurable. Shortening bursts buys nothing
  and forfeits the amortised acquisition that makes a coherent burst worth having at all
  (rung 8 carries 8 frames in 16.1 s where rung 16 needs 120.3 s for the same eight).

## Corroboration from the real path

The Philippines session's losses clustered at frames 8 and 13–15 of a 16-frame burst — the
shape this measures on `good`/`moderate`, not on `flutter`. A long DX path at 21 MHz is
typically slow-fading, so the real-path clustering and the bench profile agree about regime
as well as shape. **n = 1 on air**, so this is consistency, not confirmation.

## Limits

Measured at one SNR (+10 dB@4k) where absolute decode probability is 0.41–0.64, i.e. a
marginal path well below the ladder's FER ≤ 0.10 gate — chosen because a profile is only
visible where frames partially fail. Whether the same positional slope holds at an operating
SNR is unmeasured. One rung (7) and one burst length (16).
