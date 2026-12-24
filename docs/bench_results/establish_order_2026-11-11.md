# Establishment order: one coherent CONNECT, then robust (2026-11-11)

Dated record; not edited after the fact. Owner 2026-11-11, delegated: "the engineering excellence way" (DECISIONS).
Found in stack-sim campaign 15: at −6 dB@4k the initiator spent three coherent rung-3 CONNECTs the path could not
carry before the robust tier it could, 20–28 s per session (`anchor_control_probe_2026-11-11.md`).

## Research

ARDOP opens with a ConReq in its robust 4FSK, VARA HF at its lowest speed level, PACTOR at its robust level
(`prior_art_arq.md`): every incumbent opens on its robust mode. Fractor opens coherent and escalates after
`ROBUST_ESTABLISH_AFTER_RETRIES` failed coherent CONNECTs (3, WS4.5 decision 3, never swept). The coherent CONNECT is
2 s against the robust tier's 6.5 s, and the reply answers on the same geometry, so the coherent opening is worth
about 9 s a session where the path carries it.

## Rule, written before the runs

Robust-first, or any variant, replaces the shipped order only if it completes at least as many sessions at every
SNR, has a higher median goodput at every point at or below −2 dB@4k, and loses no more than 5% at +4…+20 dB@4k.

## Result (`sim`: protosim, `FRACTOR_TURN_LAYER=1`, `--ack-model detected`, 16 seeds, 3 kB, static SNR, `feb53cc`)

Median goodput (bps); completions in brackets where they differ from 16 of 16.

| SNR@4k | 3 coherent tries (shipped) | 1 coherent try | robust-first |
|---|---|---|---|
| +20 | 2252.7 | 2252.7 | 1191.1 |
| +12 | 2252.7 | 2252.7 | 1191.1 |
| +4 | 1239.3 | 1239.3 | 831.5 |
| 0 | 602.8 | 579.6 | 546.2 |
| −2 | 284.4 | 327.1 | 351.7 |
| −4 | 119.9 | 134.4 | 156.3 |
| −6 | 111.2 | 117.1 | 120.5 |
| −10 | 103.3 | 108.4 | 118.0 |
| −15 | 29.2 (15) | 29.9 | 28.7 |

Robust-first fails the rule at +4…+20 dB (0.53–0.67×: a 3 kB session is short, so 9 s is a large share of it). One
coherent try passes every clause: identical at +4…+20, higher at every point from −2 to −15, all sessions complete.
At 0 dB, outside the rule's bands, it reads 0.96×. Shipped: `ROBUST_ESTABLISH_AFTER_RETRIES = 1` in the station and
protosim together (`test_protosim.py` pins them equal). The baseline copied is the incumbents' robust opening; the
improvement is the one fast coherent try that keeps the high-SNR path as it was. Rows:
`results/establish_order_2026-11-11/`.

The shipped arm's lost −15 dB session was an exception, a turn-layer defect traced separately: a burst cut for rung
4's 448-bit block reached rung 5 (k = 96).

## The −15 dB exception, traced and fixed (same day)

Reproduced on seed 8: inside `AdaptiveLink.transmit`, `_note_report` records the report the burst carries, which
moved `_fresh_report_rungs` from (5, 14) to (14, 4). This morning's 2d fix (`25ec6cd`) reads that list in the fade
mirror, so the peer's earlier rung-5 frame stopped counting as obeyed, the mirror fired, and the transmit rung moved
from 4 to 5 under a burst `refit_for_rung` had already cut for rung 4's 448-bit block. The fix: whether the peer obeyed
is decided when its frame is absorbed (`AdaptiveLink._peer_tx_rung`'s setter), against the reports sent before it.
Seed 8 then runs without the exception.

The 2d falsifier's cells on protosim, 16 seeds, with the constant held at 3, match the `fix2` rows exactly (all 15
cells, completions and mean goodput; `results/mirror_fix_2026-11-11/snap_est3/`). With the new constant (`snap_est1/`)
every cell is identical too, except static −2 dB robust: 674.8 bps against 636.4. The robust-family release test
re-pinned to seed 4: the rung-5 lock it guards now occurs on 3 of seeds 1–24, against 1 of 12 before, and the release
takes each off it (72.2/60.1/59.5 → 83.3/69.1/68.5 bps).
