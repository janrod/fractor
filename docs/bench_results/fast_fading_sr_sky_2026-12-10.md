# The static test on real ionospheric paths: SR fires, and the windows it passes fail at the `good` row's rate, not the AWGN row's (2026-12-10, `real-HF` replay)

Dated record; not edited after the fact. The fading-side check of the fast-fading PRD's static certificate
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §6, Step 1e; owner 2026-12-09, "keep going through the
night"). SR was committed on `main` before the re-decode (`0acca597`). S4 (a window passes on F ≤ 3.0 or a 1 dB
frame-power spread) held every `stack-sim` falsifier ([Step 1e](fast_fading_step1e_2026-12-10.md)). Its gain comes
from pricing a certified path on the AWGN chain rows.

## The data, and its checks

Every coherent block the re-decode tool accepts under `results/active_sounding/`: 101 sessions and 411 receiver
captures (KiwiSDR and a local AirSpy, AGC off at a fixed gain) from 2026-09-21 to 2026-11-07, 2152 blocks attempted.
Each block was re-decoded on the bench-b through the station's receiver (`t2_current` of
`scripts/redecode_coherent_captures.py`, with its window union). The driver keeps each converged frame's channel
snapshots from `info.channel_snaps`, the input the station's Doppler tracker takes (from the window that converged the
most frames). No capture raised. A window is one block with two or more converged frames. Before scoring, receivers
were split by name: a session or receiver naming `airspy`, `local` or `bench` is local; the rest are sky. The scorer
(`sr_score.py`) computes S3's F, S2's spread and S4's either-test as the research link does. A single-session smoke run
on the laptop found 4 windows where the bench-b found 5 in that session, one marginal block converging differently
on the other machine; the count below is the bench-b's.

## SR fires

| receivers | windows | S3 passes | S2 passes | S4 passes |
|---|---|---|---|---|
| sky | 37 | 13 (35.1%) | 12 (32.4%) | 16 (43.2%) |
| local (AirSpy, the bench's own antenna) | 9 | 9 | 9 | 9 |

**SR fires:** S4 passes 43.2% of the sky windows against a 25% bar. The sky windows are rungs 1, 2, 3, 11, 12 and 13,
on nine receivers from 17 km (a PM95 receiver) to 9212 km (New Zealand). Their median F is 6.63 and their median spread 1.75 dB. The local windows read F 0.59 and
0.21 dB, at 59–77 dB SNR.

## What a passing sky window does

On the 16 sky windows S4 passes, 42 of 59 frames decoded: FER 0.288. For the 14 of them with an SNR reading, the
chain rows at the window's own SNR predict a mean FER of 0.071 on the AWGN row and 0.254 on the `good` row. The
frames failed at about the `good` row's rate, four times the AWGN row's. Some examples, ordered by F:

| session | receiver | rung | F | spread dB | SNR dB@4k | decoded | AWGN row | `good` row |
|---|---|---|---|---|---|---|---|---|
| 2026-11-07 s2 | NZ (22337) | 2 | 0.29 | 0.20 | 4.5 | 2 of 3 | 0.00 | 0.46 |
| 2026-11-07 s5 | New Zealand, 9212 km | 11 | 0.65 | 0.70 | 4.8 | 2 of 5 | 0.00 | 0.12 |
| 2026-11-07 s2 | New Zealand, 9212 km | 2 | 0.89 | 0.74 | 5.9 | 2 of 3 | 0.00 | 0.31 |
| 2026-11-07 s3 | NZ (22337) | 11 | 2.59 | 2.14 | 3.3 | 3 of 5 | 0.00 | 0.22 |
| 2026-11-07 s3 | NZ (rogerh) | 13 | 2.94 | 3.39 | 5.9 | 3 of 5 | 0.00 | 0.07 |
| 2026-09-28 flight G | Philippines | 3 | 1.07 | 0.49 | −3.1 | 2 of 2 | 0.00 | 0.31 |

A window that looks static to the test, over the 3–5 frames a sounding block keys, is not a path the AWGN rows
price. Short windows on a slow fade can read flat while the fade still costs frames near the floor.

## What follows, and what does not

* On this evidence the static price should not land as built. On the bench's static path S3 rarely certifies
  ([SB](fast_fading_sb_bench_dumps_2026-12-09.md)), and on the sky S4 certifies paths the AWGN rows over-price four
  to one. B1 itself is not touched by this: its `stack-sim` gain on MPP and MPG (T1, 1.173–1.259×) comes from rung
  12's slot, not the static price.
* Survivors only: a block counts once it decodes two frames, which leans toward calmer paths, and most windows sit
  near their rung's floor, where the rows are steep. 37 sky windows is a small sample. Sounding blocks are one-way,
  3–5 frames, shorter than a session's window history.
* The local AirSpy windows pass at 59–77 dB SNR with 0.21 dB of spread, from the station's own transmitters. SB's
  wander on the bench (median spread 0.47 dB, F above 3 on 40% of bursts) may then sit in the receiving rig's
  chain (AGC or the receive path) rather than the transmitter. That is untested.

## Where the evidence lives

`~/fractor-bench-data/2026-12-10_sr/` on the laptop (`sr_redecode.py`, `sr_score.py`, `sr.jsonl`, `sr_score.txt`) and
the bench-b (the same plus `root/`, the copied sessions, and `sr.log`).
