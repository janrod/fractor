# Phase F on the CM5 (Pi 5): the idle windows hold; in session one window runs 1.26x real time on the fixed tree (2026-11-25)

Dated record; not edited after the fact. Evidence class `RF-bench` (the s298 windows' recorded audio and links) replayed through the live receiver on the Pi;
the idle windows are 2026-11-22's bench captures. Plan phase F ([plan](../reference/frame_driven_completion_plan_2026-11-23.md)), G4. The
falsifiers were written before each run (`~/fractor-bench-data/pi5/phaseF_2026-11-25/header.txt`).

**Machine.** CM5 Lite in a ClockworkPi uConsole (Debian 12, Python 3.11.2), one pinned core (`taskset -c 2`), governor
`performance` for the runs then restored, never throttled (32–45 °C), on mains.

**Part 1, idle.** The eleven bench idle windows s241–s251 through `replay_idle_window.py` on the candidate (`473c1da`),
two passes: 11 of 11 CONNECTs heard each pass, keepup (receive CPU per audio second) median 0.287–0.288, max 0.326–0.327,
within 0.003 of the step-5 tree on the same windows (2026-11-22). F-pi-1 holds.

**Part 2, in session.** Every window the candidate stations dumped in s298 (both ends), replayed through the live
receiver (`scripts/fd_replay.py`'s `replay()`, wrapped to time `process_time` per window) at wall speed (`--realtime
1.0`). Known-good first: the same windows on the laptop with unlimited CPU reproduce their live frames (19 of 19; four
post-session idle windows are the tool's limit, a poll budget, listed and excluded). F-pi-2: wrong if any window hears
fewer frames than its laptop replay, the median keepup exceeds 0.8, any window exceeds 1.0, or a window that heard a
frame stops more than 2.0 s after its laptop replay.

| tree | windows | frames as on the laptop | median keepup | windows > 0.8 | windows > 1.0 | late stop |
|---|---|---|---|---|---|---|
| candidate `f01733c` | 19 | 19 | 0.351 | 4 | 1 (init_win_8, 2.41) | init_win_9, 2.8 s |
| fixed `79544c4` | 19 | 19 | 0.290 | 2 | 1 (init_win_8, 1.26) | none |

The responder (the data receiver) runs at most 0.36 of real time on both trees. F-pi-2 fires on both: on the candidate
from defect 1 of the re-fly ([record](frame_driven_phaseE_refly_2026-11-25.md)), on the fixed tree from one window,
init_win_8 (80 s, nothing decodable), whose cost is three robust-frame decodes of the peer's three undecodable rung-7
replies (7.9–12.5 s of CPU each on the laptop): the robust decoder's own speed, not the receiver's schedule. Main's
in-session CPU on a Pi is unmeasured (its idle windows ran 6–8x the frame-driven receiver's, 2026-11-22). Owner
2026-11-25: the check passes for the merge with a BACKLOG line (the robust decoder's Pi speed, WS-R).
