# The detected ACK off the radios: the finer gate curve, two traces, option A and the 2ab fix (2026-12-04, `sim` + `stack-sim`)

**Owner, 2026-12-04 ~08:50:** "Ok, go" on the four off-radio items after the morning bench
([`dack_cfo_coreaudiod_2026-12-04.md`](dack_cfo_coreaudiod_2026-12-04.md)): the finer curve on the bench-b, the traces
of s384's miss and s380's count on the laptop, option A and its DS2 on the mini, the 2ab fix with a test. Data:
`~/fractor-bench-data/2026-12-04_dack` (`curve200_24576.json`, `ds3p.py`), `ds2_2aa` on the mini.

## The station gate at 200 trials a point (24576 chips)

`scripts/run_dack_station_curve.py --trials 200 --noise 1000 --lengths 24576 --seed0 200000` on `research/drive-2ac`
(`ca710bbb`), bench-b, 08:51-09:12. False detections: 1 in 1000 noise-only windows (the budget 1e-3).

| arrival dB@4k | AWGN removed | AWGN raw | moderate removed | moderate raw |
|---|---|---|---|---|
| -26 | 26/200 | 0/200 | 4/200 | 0/200 |
| -24 | 190/200 | 24/200 | 51/200 (1 wrong) | 0/200 |
| -22 | 200/200 | 155/200 | 152/200 (1 wrong) | 24/200 |
| -20 | 200/200 | 200/200 | 199/200 | 121/200 |
| -18 | 200/200 | 200/200 | 200/200 | 189/200 |

- The 24576-chip design point (-20 dB) holds through the station's gate on `moderate` (199/200); on AWGN the gate
  reaches 0.95 near -24 dB, about 4 dB below it.
- 2ac's offset removal is worth about 2 dB on the long code (AWGN -24 dB: 190 against 24; moderate -20 dB: 199 against
  121).
- **DS3' still fires with the finer row**: at the morning's arrivals the gate hears 200 of 200, so s384's miss is not
  the gate's statistics at the session's median SNR. The rule takes one median a session, and the FTX->IC path read
  -14.7 to -19.7 dB frame by frame on dummy loads; a rule on each ACK's own arrival (the nearest robust frame's SNR) is
  what a re-registration would need (the owner's).

## Two traces

- **s384's missed ACK** (the FTX-1F's code at its t = 501.9 s): it fell in the IC-7300's window 7, keyed between 0.16 s
  before and 0.84 s after the window opened (`started_at` is to the second). Replayed from the dump through
  `DackPhy.detect`, it is not found at any offset setting (14.1, 12.5, 0 Hz, none), any search width (3-45 s), or with
  1.5 s of noise prepended. The window before lost the FTX-1F's whole 51.6 s rung-6 KEEPALIVE, and that path read
  -14.7 to -19.7 dB frame to frame, so the likeliest cause is a dip of about 4 dB (-26 dB arrival: 26/200 on AWGN). No
  SNR was read at the code itself, so it stays the likeliest cause, not a shown one.
- **s380's "8 heard against 6 keyed"** (2026-12-03 evening) was not two false hits: `dack_rx` counts detector hits. In
  window 7 the detector hit the true code (keyed ~0.2 s after the window opened, just after the initiator's own 43 s
  key-down) three times, and the false-ACK check dropped all three; the session accepted 5 of the 6 keyed, and the sixth
  cost a 52 s ceiling and its one retransmit. That is BACKLOG 2z's mechanism; which of the three checks dropped it (too
  late, inside a key-down, on a located frame) is not logged, and the dump allows a replay of the live receiver. The
  record's "18 drops" was the scorer summing a running counter over six windows: 3 drops. Corrected in
  [`yr_ab_2026-12-03_evening.md`](yr_ab_2026-12-03_evening.md); the scorer reads the counter's last value now.

## The drive the rigs keyed

Both mornings' stations ran drive calibration (the default): the IC-7300 resolved to the natural drive, uncapped; the
FTX-1F capped its peak at 0.15 (ALC left its floor at 0.22). Under a peak cap both families key at one peak, so the
FTX-1F's detected ACK arrives about 3.9 dB below its robust frames (the PAPR difference,
[`drive_model_2026-12-03.md`](drive_model_2026-12-03.md)), not 6.63. DS3''s arrivals for s382/s384 were therefore about
-19.4 dB, not -22.2; the verdict is the same (the gate reads 1.0 at both).

## Option A built (`build/2aa-option-a`, `9e1c4517`, unmerged)

`dack_chips_for_route`: a coherent route sizes as before; a robust route sizes for its floor less 6.63 dB, and where
no design length reaches (rungs 5, 6, 14) the reply flies as the coded robust control frame. The session asks the link
before marking (`dack_covers`, reason `no_length`); the listener's expected shapes and the turn layer's reply price use
the same rule. 12 tests, 68 neighbours pass.

| route | today | A |
|---|---|---|
| 4, 7 | 8192 | 24576 |
| 8 | 1024 | 4096 |
| 9 | 4096 | 8192 |
| 5, 6, 14 | 24576 / 24576 / 8192 | the robust frame |

Costs the PRD did not name:

- **The morning's bench sessions all answered on rung-5/6 routes** (24576 chips, 23 of 24 heard). Under A every one
  would have been a 17.7-51.6 s robust frame, so on the bench's flat path A will read as a loss; it buys the fading
  margin the design points were measured on.
- **Under a host** (Pat, `HOST_TURN_CAP_S` 45 s) a rung-5/6/14 reply becomes a robust frame: priced here as rung 5's lean
  frame (17.7 s); a deep route's rung-6 frame (51.6 s) does not fit a 45 s host turn. The owner's.
- 6.63 dB is exact for an uncapped keyer and about 2.7 dB conservative for a capped one (above); both ends must agree
  on the length, so it is one constant.

**DS2 fired by its letter** (lockstep phase C, A against `main` `1b6c7f10`, the mini, 09:13-09:30; a first launch was
void, every station failing to find `rigctld` on the ssh PATH): 29 of 33 identical; wgnm2 s1-s3 differ only in delivery
goodput (196.1 against 196.2 bps, the same key-downs and rungs), mpg5 s1 at key-down 6 (A 20 ms sooner, 52.61 against
52.63 s). Traced on mpg5 s1: `main`'s window 19 ran one more probe, a `shape` at 5.727 s for the 8192-chip ACK a
rung-14 route keys today; under A that route answers with the frame, so the listener no longer probes for it, the
window resolved 20 ms sooner (16.98 against 17.0 s), and the next key-down moved with it. No rung, frame or count
changed: the bar's "identical" also covers the listener's probe set, which A changes by design on every cell whose
control plan includes a robust candidate. Whether that reads as a pass is the owner's. DS1 waits on DS3.

## The 2ab fix (`fix/2ab-daemon-restart`, `a20136af`, unmerged)

On a failed reopen the capture re-initialises PortAudio, looks the card up again by name (both directions on a duplex
codec) and retries every 0.5 s for 10 s, zero-filling the whole dead time; a card still absent raises as before.
Playback names its device, so `sd.play` resolves it against the re-initialised list. Each window logs `cap_pa_reinits`.
The restart test fails on `main` with s381's error; the capture suite passes 45; blast radius 2138 passed on the exact
tree (bench-b, 09:24). Unmeasured: that a re-initialised
stream delivers live audio on the mini (the probe recorded none after the open), which needs the IC-7300 powered and one
restart, the owner at the mini.

## Addendum (10:43): which check dropped s380's code (BACKLOG 2z)

Owner, 2026-12-04: "approved, move on". s380's window 7 (the initiator, `init_win_7`) logged three `false_dack` drops
and no `dack_on_frame` entry, so the located-frame check did not fire; its `reply_at_s` is null, so the late check
returns False by construction: all three were the inside-a-key-down check. The dump shows why: the window opens on
60 ms at -86 dB, the IC-7300's receiver recovering from the station's own key-down, under a -50 dB band (880 exact
zeros in the first 0.6 s, so 2w's exact-zero strip removes almost none of it). With the code keyed 0.1-0.4 s in, 2-8
floor blocks of 50 ms precede it and their 10th percentile is the silent one: the floor reads 3-112 times low in power,
and the check drops the code at every start in that range and every check time (replayed arithmetic). This is 2w's
mechanism on a rig, not s360's coin flip (a ~4% lift against a 1.3 bar), which stays open.

Fixed on `fix/2z-quiet-leadin` (`eccfac90`, unmerged): the floor starts at the first 10 ms block within 20 dB of
the window's band (the 25th percentile of its 10 ms blocks), searched over the first 0.25 s. Replayed through the
fixed check, s380's window 7 keeps the code at every start 0.1-0.6 s and every check time; three new tests (s380's
lead-in, codes at 0.1/0.2/0.4 s) fail on `main`; the inside-a-key-down cases still drop (15 passed, `sim`).

**Correction (2026-12-04 23:10):** "The drive the rigs keyed" above reasoned that the FTX-1F's capped detected ACK
arrives about 3.9 dB below its robust frames. Measured from the codes themselves on the evening's bench it arrived
5.6-8.2 dB below them, the IC-7300's (uncapped) 7.4-7.9 dB
([`dack_k2_coreaudiod_2026-12-04_evening.md`](dack_k2_coreaudiod_2026-12-04_evening.md)); DS3'', which took 3.9 dB from
here, fired on it.
