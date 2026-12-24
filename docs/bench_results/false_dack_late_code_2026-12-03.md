# A false detected ACK read inside the peer's frame: found, traced, fixed on a branch (2026-12-03, `stack-sim`)

**Found** on the silent-turn research's P2 (`prd_silent_turn_2026-12-02.md`, "Found on the way") on `main` `f558beb5`,
lockstep stack-sim `mpmm11` (moderate fading, -12.25 dB@4k) seed 3, 3000 B: a 24.05 s overlap at 263.02 s (the
medium's log), reproduced exactly with every window dumped (26.9 bps). **Trace:** B heard two of A's three rung-7 DATA
blocks and answered with a full 42.8 s rung-14 KEEPALIVE (its record: `dack_keyed False`, `dack not_whole`); A's next
window opened just before it, and a **crawl** decode of that window (a span built for a robust frame) ran the
detected-ACK search too and read a code 18.7 s in. The crawl branch resolves its decode without the band check
(`_dack_inside_a_keydown`), and the band check itself cannot see this case at depth (its floor is measured before the
code, which here was B's frame). A keyed DATA into B's KEEPALIVE. The same class fired on the research's P1b
(-13.5 dB s2, a code read about 6 s into a 17.95 s rung-5 full-report KEEPALIVE, 12.4 s).

**Fix** (`fix/dack-late-code`, from `main` `b405413a`, a defect fix): (1) a crawl decode skips the detected-ACK search
(`dack_mode="skip"`); the scheduled decodes near the reply start keep searching, with the band check; (2) a detected-ACK
code that begins more than 3 s after the expected reply start is dropped as a code read inside the peer's frame (a true
detected ACK is keyed at the peer's turnaround and, since 2x, never behind a CW ID: on the rigs answers started a median
0.46 s and at most 4.4 s after the key-up, robust p99 1.2 s, `RF-bench` s307-s364). On the reproduction: no overlap,
bit-exact, 47.0 bps (`main` 26.9). Receiver tests 91 passed.

## Falsifiers (written 01:38, before any run)

| id | measurement | fires if |
|---|---|---|
| DF1 | lockstep phase C, 33 pairs, `main` `f558beb5` against the fix (bench-b) | geomean under 0.98, any cell under 0.95, any session undelivered, or an overlap past 1 s the base did not have |
| DF2 | lockstep, P2's deep cells `mpmm9`, `mpmm11`, `wgnm12` seeds 1-3, against `main` | the same bars; and `mpmm11` s3's overlap still there |
| DF3 | the same runs: detected ACKs heard against sent, per station (`dack_rx` / `dack_keydowns`) | any cell whose heard fraction falls more than 10 points below base (a true ACK the change now drops) |

## Results (02:02; bench-b, lockstep, `main` `f558beb5` against the fix `172d2f83`)

| id | result |
|---|---|
| DF1 | **holds**: phase C 33 of 33, geomean 1.000, minimum 1.000, every session delivered, no overlap |
| DF2 | **holds**: 9 pairs, 8 decision-identical; `mpmm11` s3 loses its overlap (24.1 s -> none) and goes 26.9 -> 47.0 bps (1.747x); geomean 1.064 |
| DF3 | **holds**: on the one pair that differs, `main`'s caller counted 3 detected ACKs heard against 2 its peer keyed (one false); the fix's counted 4 against 4 keyed; the other 8 pairs identical |

The fix is a defect fix on `fix/dack-late-code` (`172d2f83` code, this record after it); its merge is the owner's, and
the blast radius on the exact merge tree is owed (receiver tests 91 passed on the laptop).

## Part 4 and the re-run (03:05)

The silent-turn research's P1b left one cell overlapping on its v9/v10 candidate (-13.5 dB s2 A:3:0, 12.4 s): a code at
the expected reply start (about 1.3 s) inside the peer's full 17.95 s rung-5 KEEPALIVE, passed by the band check (energy
at -13.5 dB) and by the lateness bound (on time). The window's own crawl detector had located that frame's preamble at
1.04 s (3.96 s long) and failed to decode its partial payload. **Part 4:** a candidate detected ACK whose code begins
inside a robust preamble the window located is the frame's start and is dropped. A payload-presence test was tried first
and dropped (z 4.9 on the case against a threshold of 10, and a 5 s wait per detected ACK at depth). With Yr v10 and
parts 1, 2 and 4 together the cell has no overlap and delivers 20.6 bps (base 15.0); part 4 fired once in the session,
on that code, with 12 true detected ACKs accepted. **The fix is now `410ad447` (parts 1, 2, 4).** DF1-DF3 re-run on it as
registered above (bench-b, after the research's P5).

**Re-run on `410ad447` (03:38, bench-b):** DF1 holds (33 of 33, geomean 1.000, minimum 1.000, no overlap); DF2 holds
(8 of 9 decision-identical, `mpmm11` s3 no overlap at 47.0 bps, 1.747x); DF3 holds (that pair's caller heard 4 detected
ACKs against 4 keyed, `main`'s 3 against 2). The fix holds every falsifier as written.
