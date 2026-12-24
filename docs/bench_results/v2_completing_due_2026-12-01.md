# 2v's predicate: a completing burst's window is due (2026-12-01)

Status of the record: falsifiers registered 09:2x 2026-12-01, before any run; verdicts below as they land.

**The defect** (bench 2026-12-01 s353, `RF-bench`, [record](alpha_main_bench_2026-12-01.md)): `TurnSession.peer_due_on_command`
predicted a detected ACK in the window after the burst carrying the stream's end whenever the detected-ACK budget had
just reset, but that burst is always answered in full (whole: a completing burst is answered in full; part: not whole;
none: the peer answers on the rung). The IC billed three such dark windows at the base run (4) and rung 14 died two
rounds late (983 s, 4 resends). **The fix** (`fix/2v-completing-due` `377c28e8` = `main` `dd473385` + the fix): due when
our last key-down carried the stream's end, recorded where every keyed burst is charged (`_count_wire`), so a verbatim
replay counts. Owner 2026-12-01: run 2v's falsifiers before the merge.

## Falsifiers (2v's V1-V6, bars unchanged; the base `main` `dd473385`)

| | measurement | fires if |
|---|---|---|
| V1 | the new test (13 message sizes) fails on `main` and passes on the fix (`sim`) | passes on `main` or fails on the fix |
| V2 | 2s's D1 cell: protosim static -12.5 dB@4k, rung 14 erased, 3000 B, 8 seeds | fewer than 7 of 8 delivered |
| V3 | the protosim non-regression set (`rt_nr.py`, 24 cells) against `main` | NR1: fewer delivered than `main` on any cell; NR2: a cell's mean goodput under 0.95x `main`'s |
| V4 | J1 (re-timed, `rt_j.py`) and K1 (`cand.py`) | J1 under 0.9x `main` or more than 2 seeds under half; K1 under 0.9x on any depth |
| V5 | stack-sim phase C, lockstep, 33 pairs against `main` (Mac mini) | geomean under 0.97, any run not bit-exact, or an overlap past 1 s |
| V6 | real-time stack-sim (bench-b, two at a time), 2u's 11 cells (-12.5 dB seeds 1-6, -13 dB seeds 1-5, the initiator's 4th key-down erased from 12 s, 3000 B, cap 2400 s), the fix against the candidate's 2026-12-01 runs (station code identical to `dd473385`: 11 of 11, median 19.5 bps, no overlap) | overlaps past 1 s on more than 3 of 11 cells; any session undelivered; the median goodput under 19.5 bps |

**V1 holds:** on `main`'s code 4 of 13 sizes mispredict (`assert 4 == 0`); on the fix the test passes, and the 2v and
turn tests pass (206).

## Verdicts (2026-12-01)

| | `main` `dd473385` | fix `377c28e8` | verdict |
|---|---|---|---|
| V2 rung 14 erased, -12.5 dB (protosim, Mac mini) | 8 of 8, 9-25 bps | 8 of 8, 8-25 bps (seed 0 2699 -> 2346 s, seed 3 2965 -> 3040 s) | holds |
| V3 the non-regression set, 24 cells | (reference) | NR1, NR2 silent; 1.000-1.000x (one cell, `fade+6-to--6@10s`, differs per seed, its mean unchanged) | holds |
| V4 J1 / K1 | J1 9735 B; K1 0.970-3.369 | J1 9735 B (1.000x `main`); K1 0.971-3.369 | holds |
| V5 phase C lockstep, 33 pairs (Mac mini 09:17-09:47) | (reference) | 32 decision-identical, 1 void (`wgn20` s2: one arm's rigctld never keyed); re-run identical: 33 of 33 | holds |

Protosim and phase C barely see the fix: it acts only in a dark window after a burst carrying the stream's end.
**V6 holds** (bench-b, 09:15-11:55, all 11 runs valid, 0 late blocks): 11 of 11 delivered bit-exact; median 19.5 bps
(the base's 19.5; -12.5 dB s1 and s5 40.5, s2 15.3, the rest 19.5); overlaps past 1 s on 1 of 11 cells (bar: more than
3), -12.5 dB s2's 18.1 s. The two arms run turn for turn alike there until the responder's detected ACK keyed behind its
CW ID is missed by the initiator, on both arms at the same turn; on this run the two silent ceilings then expired 7 s
apart (the base's did not). That miss is a separate defect, BACKLOG 2x (`dack_behind_id_2026-12-01.md`), and this fix
is inert at that turn (no completing burst yet).

**V1-V6 hold.** The merge is the owner's.
