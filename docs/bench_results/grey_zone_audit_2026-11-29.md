# 4k on `main`: the frame-driven receiver's missed windows on the fading cells (2026-11-29, `stack-sim`)

BACKLOG 4k (R-grey) asked whether, since 4j, a non-anchor coherent burst whose preamble fades still goes unheard.
Registered 00:41 before the run: on `main`'s code (`f416f86c`, 4j included), lockstep, falsifier 5's seven fading cells
(`good` +12, `moderate` +6/0/−6, `poor` −10, `flutter` +6, the −13 dB fade), seeds 1–2, every window dumped
(`FRACTOR_DUMP_ALL_RX=1`), then `scripts/fd_diff.py` over every run; 4k is live if any `ref_more` window on a
non-anchor coherent rung lost its burst. Predicted: few or none. Runs 00:41–00:55, diff to 01:22, the bench-b,
`~/fractor-bench-data/research_4k/`.

## Result: live, on `moderate` 0 dB

| window | the reference's rung and frames | what the live receiver ran | resolved |
|---|---|---|---|
| `mod0` s1, B 3 | rung 11, 2 frames at −0.8 dB@4k | three first-frame decodes, 2.8–4.1 s | its 28.5 s ceiling, nothing heard |
| `mod0` s1, B 4 | rung 3 (the anchor), 7 frames at −6.3 | expected-first 2.4 s, two first-frame decodes | ceiling |
| `mod0` s2, B 9 | rung 11, 3 frames at −0.4 | expected-first 3.8 s (measured start 1.12 s) | ceiling |
| `mod0` s2, B 10 | rung 11, 1 frame at −0.6 | three first-frame decodes, expected-first | ceiling |
| `mod0` s2, B 11 | rung 11, 4 frames at −1.1 | the same, and one crawl decode | ceiling |

The prediction failed: five live misses, all the responder's, all on `moderate` 0 dB; the other six cells had none.
Beside them 15 windows resolved ≥ 0.5 s after their burst (two on `mod0` at 14.3 s) and four SNR readings differed by
more than 1 dB. In each missed window no coherent detection fired, the first-frame decodes all missed, and nothing was
tried on the burst's later frames before the ceiling, where the ungated whole-window decode hears it. Four of five are
rung 11: 4k's class, a non-anchor coherent burst lost to its first frame, ~28 s each.

## Proposed (not built: a receive behaviour with a CPU cost, BACKLOG 4c's to own)

A window that has heard nothing by its burst's expected end (the commanded rung's frame times the commanded count,
from the measured reply start) runs one whole-span decode there before it sits to its ceiling: `main`'s old receiver
for exactly the windows the frame-driven schedule lost. Falsifiers to write in full before it is built: these five
windows replay to their reference frames; lockstep phase C decides as `main` does where `main` heard its bursts; the
receive CPU per window on the CM5 within 4c's budget.

## The fix, registered before it is built (01:25; a defect fix: the frame-driven schedule skipped a burst it was owed)

In a coherent window that has heard nothing, one decode of the whole span at the commanded rung's longest burst end
plus one frame (`_commanded_keydown_s`, from the later of the turnaround and the measured reply start), an "eburst"
entry beside the expected first frame's, skipped once anything is heard or held. Falsifiers:
1. **The misses:** the five windows above replay (`scripts/fd_replay.py`) to their reference's frames; every other
   window of the 14 runs keeps its live frames (re-run of the audit, `ref_more` 0, nothing in `live_more` lost).
2. **Nothing else moves:** lockstep phase C, `main` against the fix: identical except where a `main` window heard
   nothing and the fix decodes, each such difference traced.
3. **Receive CPU:** phase C's F5 geomean (receive CPU against `main`) at most 1.05.
4. **The blast radius** on the exact tree, green.

## Falsifier 1, the replays (01:28, `scripts/fd_replay.py` on the fix `47b68b08`, the audit's dumps)

| window | live | the fix's replay | resolved |
|---|---|---|---|
| `mod0` s1 B 3 | nothing (ceiling 36.8 s) | 2 DATA, by the burst-end decode | 17.7 s |
| `mod0` s1 B 4 | nothing (36.8 s) | 7 DATA | 16.7 s |
| `mod0` s2 B 9 | nothing (30.7 s) | 3 DATA | 18.3 s |
| `mod0` s2 B 10 | nothing (30.8 s) | 1 DATA | 18.4 s |
| `mod0` s2 B 11 | nothing (44.9 s) | 4 DATA | 18.3 s |
| `mod0` s1 B 5 (a heard window, the control) | 7 DATA at 18.0 s | the same 7 at 18.0 s, no burst-end decode run | 18.0 s |

The first clause holds. The cost to watch (falsifier 3): a window's span-decode CPU reached 6.6–21.4 s on these, the
burst-end decode covering ~17 s of audio, and it also runs in a coherent window where the peer sent nothing.

## Falsifiers 2 and 3 (`stack-sim`, lockstep phase C against `main`'s code `f416f86c`)

**v1 (`47b68b08`, 01:29–01:38):** goodput geomean 1.011, every cell's median 1.000, receive CPU geomean 1.044 (bar 1.05;
`wgn20` and `wgn0` 1.21×); seven runs differ. Falsifier 2 fired on `wgn20` (all three seeds): the responder's linger
window after its ACK, listening only for a repeated DISCONNECT, ran the burst-end decode to nothing and its CPU moved the
closing ID 0.34 s. **v2 (`100f06d6`)** schedules the decode only where a DATA burst may come (not a control window, not
a control-only peer); the replays of falsifier 1 are unchanged on it.

**v2 (01:41–02:15):** goodput geomean **1.011**, every cell's median 1.000, receive CPU geomean **1.003** (falsifier 3
holds); 32 of 33 runs valid (`wgn10` s2 void, its station keyed nothing). Three runs differ:
- `mpp10` s3: 561.5 → **803.1 bps**; the responder's first data window heard 2 DATA through the burst-end decode where
  `main` heard nothing.
- `mpg5` s2: one key-down 0.02 s later.
- `mpg5` s1: the responder's KEEPALIVE **11.8 s later**. The peer's burst was lost in the fade; `main` sat to its
  ceiling (19.7 s), the fix ran its burst-end decode at 18.8 s, it heard nothing, and its 12 s of modelled decode CPU
  resolved the window at 31.6 s.

**Falsifier 2 fires** on v2 by its letter (`mpg5` s1: a decode that heard nothing moved the timeline). The trade is the
real-time budget's (BACKLOG 4c): a whole-span decode recovers a lost burst (~28 s of ceiling each; `mpp10` s3 +43%) and
costs up to ~12 s of CPU where there is nothing to recover. Left on `research/4k-grey` for the owner and 4c's design
(its decode cost, or a cheaper form: the burst's later frames only), not proposed for merge as it stands.

## Falsifier 1's second clause, the audit re-run on v2 (01:41–02:16)

333 windows: 327 the same, **`ref_more` 0** (5 before), `live_more` 1 (the live receiver heard 3 DATA the reference did
not, `fade13` s1 B 14), 5 SNR readings over 1 dB apart; windows resolved ≥ 0.5 s late, 15 → 8. **Holds.** The sessions:
`moderate` 0 dB 152.7 → 211.6 bps (1.39×) and 155.4 → 273.5 (1.76×); `good` +12 and `moderate` −6 identical; the
−13 dB fade seed 1 206.0 → 192.3 (0.93×), the cost side of falsifier 2.
