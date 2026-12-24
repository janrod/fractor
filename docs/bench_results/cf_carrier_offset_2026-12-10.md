# CF: the bench's 13.8 Hz carrier offset does not scatter the station's frame power; CF1 fires (2026-12-10, `stack-sim`)

Dated record; not edited after the fact. CF of the fast-fading PRD
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §6), committed on `main` before any run (`7c07c531`; owner
2026-12-10, "proceed with all"). The AGC bench ([record](agc_bench_2026-12-10.md)) found the station's own per-frame
channel power (R) spreading 0.69–0.86 dB over long bursts while the radiated power stayed flat to 0.08 dB. H-cfo
proposed the one bench impairment `stack-sim` lacked: the two rigs sit 13.8 Hz apart (both stations' `cfo_hz` in every
AGC session).

## The runs, and their checks

`stack-sim` lockstep on the Mac mini, worktree `~/Dev/fm-rigport` at `main` `b3762e88`, WGN 13 and 25 dB@4k, seeds 1
and 2, 100 kB, `FRACTOR_DUMP_ALL_RX=1`. Three arms: **0** (no offset), **C** (`--drift-cfo-hz 13.8`), **CD** (C plus
`--drift-hz-s 0.05`). The medium logged each arm's offset, and the C arm's stations read `cfo_hz` 13.8. All 12 runs
delivered 100 kB bit-exact, with no late blocks, underruns or collisions. Each burst was scored as SB scores it
(`cf_score.py`, from `sb.py`): bursts of two or more frames of two or more snapshots, 44 an arm. WGN 13 flew rung 12
(9-frame bursts, 42 snapshots a frame) and WGN 25 mostly rung 0 (31-frame bursts, 7 snapshots a frame).

## CF1 fires

| | arm 0 | arm C | arm CD | AGC bench (by direction) | bar for C |
|---|---|---|---|---|---|
| median R spread, bursts ≤ 9 frames (34 an arm) | 0.103 dB | 0.109 | 0.089 | 0.35 / 0.23 | ≥ 0.115 and > 0.05 above arm 0 |
| median R spread, bursts ≥ 20 frames (10 an arm) | 0.240 dB | 0.274 | 0.283 | 0.69 / 0.86 | ≥ 0.345 and > 0.05 above arm 0 |
| median per-frame sd, short / long | 0.034 / 0.057 dB | 0.036 / 0.063 | 0.027 / 0.061 | 0.11 / 0.08 short, 0.16 / 0.21 long | — |
| bursts at F ≤ 3.0 | 97.7% | 100% | 100% | 59.6% (SB's corpus) | — |
| pairs both at F ≤ 3.0 | 15 of 16 | 16 of 16 | 16 of 16 | 38.7% (SB's corpus) | — |

In both bins arm C sits under half the bench's spread and within 0.05 dB of arm 0. **H-cfo is wrong:** a carrier
offset of the bench's size, with or without 2p's key-down drift, leaves the station's frame-power reading as flat as
white noise does. The short bin is like for like (rung 12's 9-frame bursts on the bench and here). The long bin is not
(the bench's were rungs 1 and 2, these rung 0); it fires either way.

## What it leaves

On the same rung and burst length the bench's R spread is 2.1–3.4× `stack-sim`'s, the radiated power does not carry it
(AGC), and neither does the carrier offset (CF). One bench difference `stack-sim`'s medium cannot model is the two
sound cards' sample clocks: a fractional timing that walks across a burst would move the channel's energy between the
estimator's taps from frame to frame. That is a hypothesis; the stations' `clock_ppm` reads 0.0 on most frames, and
testing it needs a clock offset in the medium (an instrument) or a `passband-sim` check through `clock_ppm`. Whether to
chase it, or to drop the static certificate on R, is the owner's.

## Where the evidence lives

The Mac mini `~/fractor-bench-data/2026-12-10_cf/` (driver `cf.zsh`, scorer `cf_score.py`, `cf_scores.txt`, the 12
run directories with their dumps).
