# The AWGN column: 64-QAM r3/4 wins by 1.70×, and the ladder cannot select it

**Evidence class:** `sim` (AWGN). `scripts/run_goodput_selection_campaign.py --profiles awgn`,
128 blocks/point, 22 rungs × 12 SNR = 264 points, burst 16, turnaround 0.5 s,
retransmissions charged full airtime.

## Why this column did not exist

The shipped surface (`arq/fer_surface.py`) has two columns, `good` and `moderate`, and both
are 2-tap Rayleigh. So **a constellation that wins only on a clean path can never be
selected** — which is precisely P4's "64-QAM: built, unselectable". C2b's AWGN column is the
measurement that makes the question answerable, and it needs no radio.

## The result

| SNR@4k | error-free pick | bps | goodput pick | bps | win% | gain |
|---|---|---|---|---|---|---|
| +4 | lean-8psk-r12 | 1745 | lean-16qam-r12 | 2060 | 100% | 1.18× |
| +6 | lean-16qam-r12 | 2093 | lean-16qam-r35 | 2141 | 80% | 1.02× |
| +8 | lean-16qam-r35 | 2342 | lean-16qam-r34 | 2968 | 60% | 1.27× |
| +10 | lean-16qam-r35 | 2342 | wide-16qam-r78 | 3491 | 70% | 1.49× |
| +12 | lean-16qam-r35 | 2342 | wide-16qam-r78 | 3662 | 100% | 1.56× |
| **+14 … +26** | lean-16qam-r35 | 2342 | **lean-64qam-r34** | **3988** | **100%** | **1.70×** |

**`lean-64qam-r34` is the decisive goodput winner across the whole top half of the range**,
100% of bootstrap resamples, worth **1.70×** over what the ladder's error-free rule picks.

**The error-free rule pins at 2342 bps from +8 dB up and never climbs** — 18 dB of SNR
buying nothing. That is C4's "hard ceiling" showing up in this column too (C4 quotes
2757 bps, the same rung before the 2400→2000 narrowing).

## What this does NOT establish

**That the ladder should ship a 64-QAM rung.** Three reasons to hold the gate:

1. **Nothing on air has been this clean.** The sounding campaign measured **35% of usable
   captures above 0.5 Hz Doppler** (median 0.239, p90 1.145, max 2.428) — the ladder's
   problem has been paths *worse* than `moderate`, not better than it. How often a real path
   is clean enough for this column to apply is **unmeasured**, and the honest prior is
   "rarely". This column tells you what is available on a clean channel, not how often one
   occurs.
2. **Surface winners have failed the station chain before.** `wide-16qam` — which wins
   +10/+12 here — won the surface previously and then went **0/6** through the chain. A
   surface win is a hypothesis about the deployable, not a property of it.
3. **Selecting it needs a channel classifier that does not exist.** `rate_control._channel_for`
   maps measured Doppler onto `good`/`moderate` and returns `None` above 0.5 Hz. Adding a
   third column means deciding *when* a path counts as clean enough, and being wrong costs a
   rung that error-floors rather than one that is merely slow.

## What to do next, cheapest first

* Put `lean-64qam-r34` and `wide-16qam-r45/r56/r78` **through the station chain** on AWGN.
  That is the step that killed `wide-16qam` last time and it costs no radio. Until it
  passes, the 1.70× is a surface number.
* Only then is the surface/controller question worth opening, and it is an owner gate.

Nothing was emitted into `arq/fer_surface.py`; the shipped surface is untouched.

## A trap recorded on the way in

The obvious way to build this column — a single Watterson tap with `doppler_spread_hz=0`,
documented as "static (non-fading)" — is **wrong**. The tap is static, but its gain is one
draw from the complex Gaussian held constant, so measured over six seeds the channel power
ratio runs **0.0166 to 5.35 (−17.8 to +7.3 dB)** and every seed silently sits at a different
SNR from the one requested. The mean over seeds is ~1.0, so a sanity check that averages
passes. The column is therefore a **bypass** (`channel_profile()` returns `None`), and
`scripts/tests/test_awgn_column_is_a_bypass.py` asserts the per-seed property — including one
test asserting that the seed-average *does* look fine, so the reason is on record.
