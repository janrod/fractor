# BACKLOG 2s: dead rungs on today's main (rate control revision 3 step 2, the narrower form, ported) (2026-11-29)

Owner 2026-11-29 ("port step 2 narrower, re-measure"; `DECISIONS.md`). The research behind it: today's weak bench path
(`connect_4b_short_2026-11-29.md`, s333/s334) and protosim with rung 14's frames erased at -12.5 dB@4k, where `main`
delivers 0 of 8 sessions: rate control never abandons a rung its price says works, because nothing but the report moves
the command. The narrower form (`build/v9-r3-s2n`, `c59e134a`; its registration and its falsifier 2 on 2026-11-27 are
`v9_r3_step2_2026-11-26.md`) replaces only the silence term with Mercury's dead-rung ledger at each direction's receiver.

## The port (`build/2s-deadrungs`, from `main` `3582ec03`)

`c59e134a` cherry-picked; four hunks resolved against what `main` gained since: the command composes the ledger's move
first, then C-ref's start margin (4b; skipped when the ledger moved the rung), then 2j's dark-receiver walk, with
`main`'s two-argument control tier and the narrower form's tier clamp on a moved rung; `note_decode` keeps 2j's family
reset; the ledger is fed beside `main`'s relocated OLLA feed. The silence term is deleted (its last inert writes too).
Tests: `arq/tests/test_dead_rungs.py` (Mercury's rules against their constants) and two link-gate tests replacing the
silence term's (silence counts for S2 but moves nothing; dark windows kill the commanded rung and the command falls).

## Falsifiers (registered 2026-11-29 12:59, before every run below except D1's smoke check)

| id | measurement (evidence class) | fires if |
|---|---|---|
| D1 | protosim, static -12.5 dB@4k, rung 14's frames erased (`isi_rung_loss`), 3000 B, 8 seeds (`sim`). **Seen before this registration** (a smoke check at 12:59: 8 of 8, `main` 0 of 8) | fewer than 7 of 8 delivered |
| D2 | step 2's falsifier 2 on the re-timed J1 cell (`fade+6-to--13@10s`, fade 5 s after first data, owner 2026-11-29): in-fade bytes against `main`'s on the same cell, 16 seeds (`sim`) | the sum under 0.95x `main`'s, or more than 2 seeds under half of `main`'s |
| D3 | the protosim non-regression set, 24 cells x 16 seeds, J1's and the vanish cell re-timed (`rt_nr.py`), against `main` (`sim`) | NR1: fewer sessions delivered than `main` on any cell; NR2: a cell's mean goodput under 0.95x `main`'s |
| D4 | K1 (`bars1128/cand.py`) | under 0.9x on any depth |
| D5 | stack-sim phase C, lockstep, 33 pairs against `main` (`stack-sim`) | geomean under 0.97, any run not bit-exact, or an overlap past 1 s |
| D6 | the 2s grid, stack-sim at -12, -12.5, -13 dB@4k, 4 seeds, named calls (`stack-sim`) | any level's median goodput under 0.95x `main`'s (54 / 21 / 20 bps) or a run not bit-exact |

## Verdicts (13:01-13:12; protosim on the laptop, stack-sim on the Mac mini (D5) and the bench-b (D6); `47e7ee43`)

| id | reading | verdict |
|---|---|---|
| D1 | rung 14 erased: 8 of 8 delivered, 12-28 bps (control 8 of 8, 25-44 bps; `main` 0 of 8); seen before the registration | holds |
| D2 | re-timed J1: in-fade 10,270 B against `main`'s 10,270 B (1.000; the totals equal by coincidence, the seeds differ both ways: 329 against 221, 648 against 756), no seed under half, no bad session | holds (step 2's falsifier 2 fired on the cell timed at 10 s, 2026-11-27) |
| D3 | the non-regression set: every cell's delivered count equal to `main`'s; goodput 0.992-1.130x (`fade+6-to-0@8s` 1.130); the re-timed vanish cell 0 of 16 on both (4b's accepted S6) | holds |
| D4 | K1 0.982-3.332x on every depth, 0 bad | holds |
| D5 | phase C 33 pairs: geomean 1.000, 32 of 33 decision-identical, all bit-exact, no overlap past 1 s, CPU 1.000 | holds |
| D6 | the 2s grid: identical to `main` at -12, -12.5 and -13 dB (54.3 / 21.0 / 20.2 bps medians), all bit-exact | holds |

**What it does and does not fix.** It abandons a rung the path kills, where `main` never did (D1), and it is
decision-identical wherever no rung dies (D5, D6). It does not touch the ladder's cliff between rung 7 (54 bps at
-12 dB) and rung 14 (21 bps at -12.5 dB): stack-sim's rung 14 works, so nothing dies there. Nor rung 14's 2-3 dB gap
between the rigs' receivers and the simulator (bench: lost 3 of 3 at -12.5..-13.2 dB; stack-sim: heard at -15.9 dB;
carrier offset falsified, `research_2s_cfo`).

**Blast radius** (laptop, 13:11-13:25, `3582ec03..47e7ee43`): 4815 passed, 4 failed, each a pin of the deleted silence
term or of the closure, none an invariant: the mirror test's "a command the map did not give" re-expressed as
`_last_cmd_moved` (its intent kept); 2a's family reset without the silence term; G4's mechanism test retired with the
silence term (G4 itself, a failing rung once left never re-commanded, still pinned and passing); the closure 69 to 70
with a register row (`dead_rungs`). Re-run on the re-pinned tests (`47e7ee43..HEAD`, 13:28-13:30): 1007 passed. **The merge is the owner's.**
