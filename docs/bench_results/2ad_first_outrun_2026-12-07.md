# 2ad: the detected first-frame decode skipped while a longer frame still keys (2026-12-07)

Dated record; not edited after the fact. Evidence classes `sim` (the band test), `stack-sim` (lockstep phase C, and
the CM5 as the responder) and `RF-bench` audio replayed on the CM5. Owner 2026-12-07: "Ok, go for it" (build the skip
fix the CM5 records proposed, [budget](cm5_realtime_budget_2026-12-07.md), [stack-sim](cm5_stacksim_2026-12-07.md)).
The registration (`~/fractor-bench-data/2026-12-07_2ad/header.txt`, laptop and bench-b) was written at 17:55 JST
before any run, and amended once (20:27) after P read and before any run of the amended code; data, drivers and
scorers are in that folder, the CM5's replay in `~/fx/logs/2ad` on the CM5.

## The defect and the fix

When a detected coherent frame comes on a rung longer than the anchor, the receiver decodes it at each candidate frame
end, shortest first (`_coherent_trigger`). At rung 3's end a rung-10 or rung-13 frame is still keying, so that decode
cannot pass and runs its full turbo budget: on the CM5 2-2.5 s, the window resolved 4 s late, and at 0 dB the reply
deferred past the late-reply limit (0.70x the bench-b). The expected-frame path already skips its own form of this
(`_fd_late_frame_detected`); the detected path had no check.

`fix/2ad-first-outrun` (`cd968b39`, amended `d0d5b0f7`) skips a detected first-frame decode (`_fd_first_outrun`) when
all three hold:
- the commanded rung (`link.rx_rung`, what a DATA burst comes on) is coherent and not among the candidate's rungs;
- its frame is longer than the candidate by more than 0.3 s;
- in the waveform's band (the carrier tracker's filter), the look just past the candidate's end holds half the
  frame's power above the floor (`_band_outruns`). The floor is read in the peer's lead silence before the preamble.
  The frame's power is read over its last 0.3 s (amendment 1; first built against the whole frame).

The test abstains (the decode runs as before) where the frame stands less than 0.5x the floor in band. A control frame
on the anchor stops at its end and is decoded there, as 4c requires. A wrong skip costs latency, not the frame: the
longer candidates keep the shorter rungs (`_coherent_fitting_rungs`).

## The band test (`sim`)

| channel, 200 draws a point | rung-10 frame read as keying at rung 3's end | single rung-3 frame read as keying |
|---|---|---|
| AWGN, 0 dB@4k | 200 | 0 |
| AWGN, −3 dB@4k | 199 (none abstained) | 0 |
| AWGN, −6 dB@4k | abstains on most | 0 |
| `moderate`, +15 dB@4k, whole-frame reference (`cd968b39`) | 142 | 0 |
| `moderate`, +15 dB@4k, last 0.3 s (`d0d5b0f7`) | 175 | 0 |
| `poor`, +15 dB@4k, whole frame / last 0.3 s | 125 / 142 | 0 |

No single frame was called long in 3000 trials over every channel and SNR tried. A longer look (0.2 s more on an
ambiguous reading) bought about 4 of 200 on `moderate` and was not taken. Through a deep or frequency-selective fade at the
candidate's end the band cannot tell, and the decode runs as on `main`.

## Results against the registered bars

| | what | result | bar |
|---|---|---|---|
| R1 | the CM5 replays s401/s402 `resp_win_2` (`RF-bench` audio, c554a33e + the fix, governor `performance`, 36-40 °C, never throttled) | 1.32x / 1.37x real time on `main` -> 0.09x / 0.09x; the same DATA frame heard, 0 failed decodes, 5.2 -> 0.36 s CPU | holds |
| L1 | lockstep phase C, 33 pairs, `main` `97ffd9f8` against the fix (bench-b, twice: `cd968b39`, `d0d5b0f7`) | 66 of 66 valid and bit-exact, both runs | holds |
| L2 | summed goodput fix / `main` | 0.9993x, worst cell 0.9917 (mpm15 s3); amended 0.9992x, worst 0.9917 | holds |
| L3 | every difference follows a skip | holds: each first difference is a window resolved −0.11 to +0.11 s against `main`, on the end that skipped or on its peer's next window; no frame lost or gained | holds |
| P1 | the CM5 grid, `cd968b39`: `wgn0` | 1.048x the bench-b (0.70x on `main`); the reply gap median 0.665 against 0.14 s | F-P2 holds; F-P3 fires by 0.025 s |
| P1 | the CM5 grid, `cd968b39`: `mpm15` | 0.738x; traced below | fires |
| P1 | amended `d0d5b0f7`: `mpm15` | 0.972x; the reply gap median 0.73 against 0.33 s | holds |

Lockstep's modelled decode CPU over the 66 runs: `main` 111.1 s, the fix 89.1 s (amended 88.1 s).

**Traced.** The +0.02 s windows in lockstep are poll phase: on `main` the failed decode moved the loop off its poll
grid, so the next decode ran a poll fraction sooner than on the fix (wgn10 s1: `main` decoded the rung-13 frame
at 3.83 s, the fix at 3.85 s, both due at 3.782 s).

`wgn0`'s F-P3 fire is the CM5's decode of each 5-frame rung-10 burst after it ends: 0.6-0.7 s of CPU against
0.21-0.25 on the bench-b. The skip fired in every first-DATA window on both arms. This is the post-burst cost the
[stack-sim record](cm5_stacksim_2026-12-07.md) named as the Rust kernels' territory.

`mpm15`'s fire on `cd968b39` was the band test. A fade at rung 3's end read the rung-13 frame as ended (False), so the
doomed decode ran on the CM5. The window resolved at 8.87 s and the reply deferred. Amendment 1's re-run skipped there
(True) and resolved at 4.48 s against the bench-b's 3.90 s. A single fading seed is one draw.

## What it means

- The CM5's 22-30% session loss where the first DATA comes on a longer rung is gone on both cells measured: `wgn0`
  1.048x, `mpm15` 0.972x (`stack-sim`, one seed each).
- On the Mac nothing moves but timing: phase C 0.9992x, every run bit-exact, a fifth less modelled decode CPU.
- Left on the CM5: the post-burst decode lengthens each reply by 0.4-0.9 s (`wgn0` F-P3, 0.025 s over its bar).
  Through a fade at the candidate's end the doomed decode still runs (25 of 200 `moderate` draws at +15 dB).
