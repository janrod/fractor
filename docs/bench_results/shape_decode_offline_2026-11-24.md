# B3 offline: own-shape decodes lose no frame and cut silent-window decode CPU to 0.41; the incumbents' rule A does too, to 0.24 (2026-11-24)

Dated record; not edited after the fact. Evidence class `sim` (stack-sim's dumped windows replayed offline with
unlimited CPU; laptop, 8 workers, BLAS pinned). PRD [`prd_speculative_decode_bound_2026-11-23.md`](../reference/prd_speculative_decode_bound_2026-11-23.md)
§5, falsifiers 2 and 3 as written before the build (owner GO 2026-11-24). Build `rx/frame-driven-step12` (the
switch `FRACTOR_SHAPE_DECODE`: "" shipped, "own" options B with C, "dack" option A). Instrument
`scripts/fd_shape_replay.py` over `scripts/fd_replay.py` (each dump padded 15 s with its own last second, the same in
every mode, so a window that ended silent can run rule 5's look). Windows: every dump of `fd_harness`, `fd_mpg5_trace`,
`fd_fixcheck` and `fd_prio` (2026-11-23; steps 9, 10, 10b and 11's sessions, replayed through this build). Data
`results/fd_shape_replay_2026-11-24.json` (untracked).

| | result |
|---|---|
| windows | 491 replayed in all three modes, 2 errors (listed in the data, excluded) |
| known-good | the shipped mode's replay hears the live frames on 489 of 491 |
| **falsifier 2 (own)** | **holds**: no window loses a frame the shipped mode hears; none gains one |
| **falsifier 3 (own)** | **holds**: span-decode CPU over the 93 windows the shipped mode heard nothing in, on the fading cells, 1030.4 s shipped against 418.3 s own, ratio 0.406 (bar 0.5) |
| option A (`dack`), counted for the owner | no window loses a frame either; the same 93 windows 242.1 s, ratio 0.235 |

**What this does and does not settle.** Offline, A is at least as good as B with C on these windows: it loses nothing
and costs less. Offline replay hears whether a frame is heard, not when: a frame detection reaches later than a shape
decode would, or a reply resolved later, costs a turn in a session, which only falsifier 4 (the stack-sim grid)
sees. Of the 23 windows whose first live hearing was a shape decode on a framed signal (PRD §2), 12 had dumps and are
among the 491 (DISCONNECTs, KEEPALIVEs and DATA on wgnm2 and mpg10): in 11 every mode hears the same frames, and the
twelfth (`C_mpg10_s3` B_win_9) hears nothing in any mode, one of the two windows whose replay does not reproduce live. By the standing rule (copy the incumbents unless
built-and-measured evidence says otherwise), the grid runs both arms.
