# 2d: the 900 s fade hold and the S2 mirror, measured off (2026-11-11)

Dated record; not edited after the fact. Owner 2026-11-11: measure the off-arms before choosing a fix (DECISIONS).
`sim`: protosim, `FRACTOR_TURN_LAYER=1`, 16 seeds, `--ack-model detected`, on `461e1e0`. The hold is off with
`fade_hold_s = 0` (the station's `--fade-hold-s 0`) and the mirror off with `AdaptiveLink._peer_fade_mirror` returning
nothing, both in a scratch wrapper. F8's 13 cells, the vanish cell and a static −2 dB `robust_control` 10 kB cell, the
rung 10/8 boundary of stack-sim's −2 dB seed 3. Rows: `results/hold_mirror_offarms_2026-11-11/`.

## Why

On stack-sim (campaign 10, −2 dB 10 kB seed 3, layer on, 1183 s), B's report sat on the rung 10/8 boundary and B,
commanded rung 8, keyed one rung-8 KEEPALIVE. A's mirror read that robust frame as a fade and fell back to rung 8, and
the hold kept A there for the rest of the session on a path that carries rung 10.

## Result

Identical in all three arms: static +12, +4 and +12 with 20% loss, the drift, static −15, fade → 0, h6, and the −18
dB 300 s blackout. The cells that move:

| cell | default | hold off | mirror off |
|---|---|---|---|
| fade +6 → −6 dB | 239.5, 16/16 | 239.5, 16/16 | 156.3, 12/16 |
| fade +6 → −13 dB | 214.0, 16/16 | 174.0, 13/16 | 180.3, 16/16 |
| fade +6 → −18 dB (and its 600 s) | 175.1, 16/16 | 175.1, 16/16 | 178.0, 16/16 |
| −18 dB, 1200 s blackout | 3/16 | 1/16 | 0/16 |
| fade → −13 dB, then the path vanishes | 15/16 | 15/16 | 5/16 |
| static −2 dB robust, 10 kB | 555.0 | 555.0 | 636.4 (1.15×) |

Both earn their place in fades: the hold off loses 3 sessions at −13 dB and 2 in the long blackout; the mirror off
loses 4 at −6 dB, 10 in the vanish cell and all 3 in the long blackout. The mirror alone costs the static −2 dB
boundary cell 13%, the stack-sim failure in miniature. The hold is not the fault; the mirror fires where there is no
fade.

## The fix this points at (an owner call)

The mirror's evidence is "a frame keyed on a robust rung means the peer has descended". At the boundary the peer keyed
the robust rung our own report commanded, so the frame says it obeyed, not that it fell back. Both ends compute the
commanded rung from the same report, so the test needs no wire change. Proposed rule: a peer frame on the rung
we commanded, or the one before it, is not mirror evidence. Falsifier, written before any build:
- static −2 dB robust stays below 0.97× the mirror-off arm's 636 bps (the fix should recover the boundary cost);
- any fade cell below the default arm's completions or 0.98× its goodput.

## The fix, built (owner "Go ahead with all", 2026-11-11)

First form: a peer frame on either of the last two rungs our reports commanded is not mirror evidence. Static −2 dB
recovered fully (636.4 bps), but the fade clause fired: fade → −6 dB 217.5 bps 14/16, the 1200 s blackout 0/16
(default 239.5 16/16, 3/16). In silence our report is stepped down one OLLA step a window (`observe_silence`), so it
came to command the robust rung the peer had really fallen back to, and the mirror took the fade for obedience.

As built: only a report made with no silence offset counts (`AdaptiveLink._fresh_report_rungs`, the last two). Same
cells, 16 seeds (rows `results/mirror_fix_2026-11-11/fix2/`): every fade and static cell identical to the default
arm, completions and goodput, the 1200 s blackout 3/16; static −2 dB 636.4 bps against 555.0 (1.15×). The falsifier
holds on both clauses. Unit test `test_a_peer_on_the_rung_we_commanded_obeyed_and_is_not_mirrored`.

## On stack-sim (campaign 14, `25ec6cd`, 07:25–07:48, −2 dB@4k 10 kB, layer on)

| seed | span | overlap > 0.5 s | campaign 13 (the skip, no mirror fix) | campaign 10 |
|---|---|---|---|---|
| 1 | 374 s (214 bps) | none | 574 s | 523 s |
| 2 | 570 s (140 bps) | none | 758 s, one 0.88 s | 320 s |
| 3 | 388 s (206 bps) | none | 311 s | 1183 s |

Median 388 s against 574 s and 523 s. The mirror lock did not appear. A moved between rungs 10 and 8 as B's reports
crossed the boundary, in both directions. Seed 2's rung 8 at the end was the commanded rung, not a hold: a −2.02 dB
report already maps to rung 8, and the medium is set to −2.0 dB, so at this SNR the choice follows the report's
noise (replayed through `on_peer_report`).
