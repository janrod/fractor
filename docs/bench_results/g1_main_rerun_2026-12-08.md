# G1: the incumbents' grid re-run on `main` (2026-12-07 night, `stack-sim` lockstep)

Dated record; not edited after the fact. CLAUDE.md's G1 row: the re-run on `main` was owed since the Doppler fix
(2026-11-15). Registration `~/fractor-bench-data/2026-12-08_night/g1/header.txt` on the bench-b (written 22:29 JST
before any run); runs, driver and scorer in that folder. Tree: `main` `a5ba8b94`, the deployable's defaults (no
`--doppler`, no `--top-rung`), seed 1, one session a cell. Owner: unattended overnight work, radios off.

**Method, and how it differs from 2026-11-14.** The grid of [incumbent_parity_2026-11-14.md](incumbent_parity_2026-11-14.md):
the Winlink/N5TW study's Take Three, WGN / MPG (`good`) / MPP (`poor`) at 20 to −5 dB@3k (SNR@4k = @3k − 1.25), the same
payloads (60 kB at 10–30 dB, 20 kB at 5, 10 kB at 0, 5 kB at −5). This run is **lockstep** stack-sim (deterministic, the
M2 Max compute model), not real time; lockstep reads within about 1–2% of real time on phase C
([record](lockstep_2026-11-26.md)). Every cell delivered bit-exact and valid.

**Bytes.** The runner's `goodput_to_delivery_bps` counts the payload's own bytes. The station compresses them first:
1.60–1.64× on this random lower-case text (`arq.compression.compress`, 5–60 kB). The incumbents' bytes per minute
are at about the on-air rate, so the comparison divides by that ratio; the operator's bytes are in brackets. A first
reading of the scorer compared the operator's bytes with the incumbents' and overstated Fractor by 1.6×; it is not used.

| cell (dB@3k) | `main` on-air bps (operator's) | vs PACTOR-4 T3 | vs VARA HF T3 | 2026-11-14 shipped (S), on-air | `main` / S |
|---|---|---|---|---|---|
| WGN 30 | 2403 (3932) | 0.45× | 0.39× | — | — |
| WGN 20 | 2406 (3936) | 0.45× | 0.76× | 2025 | 1.19× |
| WGN 15 | 1963 (3212) | 0.61× | 1.28× | 2034 | 0.97× |
| WGN 10 | 1213 (1984) | 0.58× | 1.65× | 1049 | 1.16× |
| WGN 5 | 758 (1236) | 1.39× | 2.47× | 475 | 1.60× |
| WGN 0 | 270 (437) | 1.27× | 1.69× | 234 | 1.15× |
| WGN −5 | 35 (56) | — | — | 29 | 1.21× |
| MPG 20 | 1952 (3193) | 0.68× | 1.24× | 1876 | 1.04× |
| MPG 15 | 1659 (2714) | 0.79× | 1.91× | 1822 | 0.91× |
| MPG 10 | 1080 (1767) | 1.05× | 2.62× | 577 | 1.87× |
| MPG 5 | 389 (634) | 1.21× | 1.71× | 157 | 2.48× |
| MPG 0 | 104 (168) | 0.78× | 0.78× | 84 | 1.24× |
| MPG −5 | 35 (56) | — | — | 14 | 2.50× |
| MPP 20 | 1932 (3160) | 0.66× | 1.32× | 1932 | 1.00× |
| MPP 15 | 1471 (2407) | 0.73× | 1.53× | 1447 | 1.02× |
| MPP 10 | 870 (1423) | 0.65× | 1.76× | 953 | 0.91× |
| MPP 5 | 230 (375) | 0.59× | 1.33× | 295 | 0.78× |
| MPP 0 | 114 (184) | 0.86× | 0.86× | 140 | 0.81× |
| MPP −5 | 35 (56) | — | — | 25 | 1.40× |

## What it says

- **Against PACTOR-4 (Take Three), on-air bytes:** level or ahead at WGN 0–5 (1.27–1.39×) and MPG 5–10 (1.05–1.21×);
  behind at the top (WGN 20–30 0.45×, WGN 10–15 0.58–0.61×, MPG 15–20 0.68–0.79×) and on MPP everywhere (0.59–0.86×).
- **Against VARA HF:** ahead from WGN 15 down (1.28–2.47×) and on MPG and MPP from 5 to 20 dB (1.24–2.62×); behind at
  WGN 20–30 (0.39–0.76×) and at 0 dB on the fading channels (0.78–0.86×).
- **Against `main` of 2026-11-14:** the Doppler fix's mid-SNR gain is there on WGN 5 (1.60×) and MPG 5–10 (1.87–2.48×).
  MPP 0–10 reads 0.78–0.91×. That is one fading draw a cell, and a different timeline (lockstep against real time), so
  it is a lead for a seeded comparison, not a regression shown.
- **The top is reached late.** At WGN 30 the session opened on rung 12 (four DATA bursts of 9 frames, about 50 s) and
  only then stepped up to rung 0 (31-frame bursts), though the receiver read +28.7 dB@4k throughout and measured its
  Doppler (0.0 Hz) from its third window, so the step-up came about three bursts after rung 0's gate opened (traced in
  the answering station's log; a first reading here said it fell back from 0 to 12, corrected the same night). On a
  60 kB transfer about 40% of the session ran on rung 12, so WGN 30 delivered no more than WGN 20 (2403 against 2406
  on-air bps). Rung 15 (opt-in) was off.

## The next question

Why the step-up to rung 0 waits about three bursts after its Doppler gate opens. A lead from the logs: the answering
station measured 0.0 Hz from its third window, but its command is mapped with the Doppler the sender reports
(`AdaptiveLink._command`: the frame's `report_doppler_q`, else `shared_doppler_hz`), and the sender, hearing only
single reply frames (rungs 3 and 12), logged no Doppler measurement in the whole session; the step-up came after one
such reply on rung 12 (77.7 s). So the operand comes from the B→A path, measured on one short reply a turn, while the
command governs A→B, which the answering station measures on every multi-frame DATA burst. A candidate for rate
control (a change, the owner's gate): map the command with the receiver's own measurement of the path it commands
when the report carries none. Rough size, a hypothesis: rung 0 (4629 bps) for the four rung-12 turns (2678 bps, about
64 s of the 122 s transfer at WGN 30) would shorten the transfer to about 95 s, about 1.28×, or about 0.57× PACTOR-4
at WGN 20 instead of 0.45×. Built and measured the same night: 1.13× at WGN 20–30, but 0.73× at MPG 5, falsified as
built ([record](g1_own_doppler_2026-12-08.md)). Hypothesis, not measured: a session that stepped up as soon as the gate opened would gain at most
the ~40% of WGN 20–30's time spent on rung 12, which leaves most of the 0.45× gap in rung 0's rate against PACTOR-4's.

## Not measured

More seeds on the fading channels; a real-time run of the same tree (lockstep's 1–2%); rung 15 with `--top-rung`.

## Addendum, 2026-12-07 23:02: MPP across four seeds

Registered before the runs (`header_mpp.txt` in the same folder): MPP 10/5/0 dB@3k on the same tree, seeds 2–4,
lockstep, the grid's payloads. On-air bps by seed 1 / 2 / 3 / 4, every run bit-exact and valid:

| cell | seeds 1–4 | 2026-11-14 shipped (S, seed 1, real time) | PACTOR-4 / VARA T3 |
|---|---|---|---|
| MPP 10 | 870 / 1097 / 1002 / 1004 | 953 | 1347 / 493 |
| MPP 5 | 230 / 487 / 517 / 584 | 295 | 387 / 173 |
| MPP 0 | 114 / 123 / 122 / 77 | 140 | 133 / 133 |

So seed 1's MPP 10 and MPP 5 were the draw: S sits inside the four seeds at 10 dB, and three seeds of four put MPP 5
at 1.26–1.51× PACTOR-4. MPP 0 sits below S on every seed (77–123 against 140, 0.58–0.92× PACTOR-4): a lead for a
seeded A/B against an older tree, with lockstep's 1–2% and the real-time difference both in it.

## Addendum, 2026-12-07 23:58: lockstep against real time on this tree

Registered before the runs (`g1_rt/header_rt.txt`): WGN 20 and MPG 10, seed 1, real-time stack-sim on the same tree,
one session at a time on the bench-b. WGN 20's first run was void (one late block; 2381 on-air bps) and was re-run
once, as practice is. On-air bps:

| cell | lockstep | real time | real time / lockstep | 2026-11-14 shipped, real time | real time / then |
|---|---|---|---|---|---|
| WGN 20 | 2406 | 2377 | 0.99 | 2025 | 1.17 |
| MPG 10 | 1080 | 1007 | 0.93 | 577 | 1.75 |

On AWGN the harness accounts for about 1%; on fading the two timelines meet different stretches of the fade (MPG 10's
7% is one draw). Real time against real time, the mid-SNR gain stands.
