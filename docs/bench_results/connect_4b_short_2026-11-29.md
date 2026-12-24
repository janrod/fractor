# 4b: the short robust CONNECT and the closing ID's listen (2026-11-29)

Owner 2026-11-29 (`DECISIONS.md`): the call on rung 7's 96-bit block, its answer too, idle windows listening for both
rung-7 sizes, the strong opening's residual cost accepted, J1 and the vanish cell re-timed from first data, the closing
ID listening first with a 60 s bound. Designs and falsifiers:
[short CONNECT](../reference/prd_compact_connect_2026-11-29.md) (S1–S9, registered 06:15),
[closing ID](../reference/prd_closing_id_listen_2026-11-28.md) (I1–I3, registered 06:15). The night before:
[connect_4b_2026-11-28.md](connect_4b_2026-11-28.md). Every run below is on `build/4b-connect`, against `main`
`79aad51b` (4k and 2r merged).

## Built

| commit | what |
|---|---|
| `0d55ae65` | the short form (`arq/frame.py`): nibble 11 by type, the target in the CRC seed, lossless or the 232-bit block; the link's choice per frame, its reply pricing, the class rule, the PHY's retry arbiter under the station's address; idle windows keep rung 7's 96-bit geometry; `build_stack` wires the address |
| `149a0dcd` | protosim instrument: `Scenario.fade_after_first_data_s` (the fade from the initiator's first DATA key-down) |
| `49dc7ab4` | the closing ID's listen and its deferral (`station_v0_03.py`); PROTOCOL.md §7, §8.2, §9 |
| `4314c396` | defect fix, found by S1: a short CONNECT_ACK only for a call that named the callee |

**The defect S1 found** (`0d55ae65`, 06:36, `stack-sim`): `wgnm9` first call 0 of 5, a 95 s opening. The callee heard
the short call and answered with a short ACK; the caller had named no one (stack-sim's stations call anyone), could
not rebuild the callee's callsign or check the seed, heard nothing, and called again on rung 5's 30 s tier. The ACK
now takes the short form only when the call named the callee. The phase C and fading runs on `0d55ae65` were stopped
(06:44) and re-run on `4314c396`; `main`'s eight finished fading runs were kept. Protosim's caller names its callee, so
S5 and S6 re-ran identically on `4314c396` (0 of 416 runs differ).

## Verdicts

| id | reading | verdict |
|---|---|---|
| S1 | `wgn20` and `wgnm9` first calls 5 of 5 each, all bit-exact (`stack-sim`, `4314c396`, 06:48) | holds |
| S2 | phase C, 33 pairs against `main` (lockstep, `stack-sim`, done 07:02): geomean 0.787 (the 232-bit candidate 0.741, the arithmetic 0.84); every run bit-exact, no overlap past 1 s; cells 0.528 (`mpg5`) to 0.946 (`wgnm2`) | fires (bar 0.80) |
| S3 | dial to first data `wgn20` 8.82 s (bar 9.0; `main` 5.26, the 232-bit candidate 11.12), `wgnm9` 13.52 s (bar 14.0; `main` 20.97, the candidate 15.86) | holds |
| S4 | the fading campaign, 16 pairs against `main` (lockstep, `stack-sim`, done 07:05): geomean 0.859; `mod0` 1.206 and `poorm10` 1.048 above, `flut6` 0.732 and `modm6` 0.760 lowest; every run bit-exact, no overlap past 1 s. Not comparable to the 232-bit candidate's 0.901, which read against a `main` without 4k | fires (bar 0.93) |
| S5 | J1 re-timed: 10,270 B in fade against the {3, 14} ladder's 2,268 B (4.53×), 0 seeds below half (`sim`) | holds by its letter; the reference collapsed on the re-timed cell (12,096 B when timed at 10 s), so the letter is weak; against `main`'s 11,036 B on the same cell, 0.931× |
| S6 | K1 0.98–3.29× on every depth; NR1: the re-timed vanish@300s cell 0 of 16 delivered against `main`'s 16 of 16, every other cell's count equal to `main`'s (the 1200 s blackout 16 of 16) (`sim`) | fires on the vanish cell |
| S7 | structure passes 4,380 of 10^6 uniform blocks (2^-7.83) as a CONNECT, 0 as an ACK; with the CRC's two seeds 1.3e-7 a decode, 2^-22.8 (`sim`) | holds |
| S8 | idle noise, 6 × 60 s windows a tree, back to back, twice: median process time 1.047× and 0.980× `main`'s (`sim`; registered as `stack-sim`, which has no responder-only scenario: the same receiver built through `build_stack`) | holds |

**S2 traced** (`stack-sim`): on `wgn20` s1 the candidate delivers at ~22.9 s against `main`'s 15.9 s. 3.6 s is the
opening (first DATA at 8.83 s against 5.23 s, the 1.1 s listen before the call included) and 3.4 s C-ref's one-frame
first turn on rung 12, the rung `main` commands at once (the margin clamped at the family line, the probe alone). On
`mpg5` s1 (+5 dB, the callee's read under the coherent answer's line) the answer rides the 232-bit block, since
stack-sim's calls name no one (11.9 s from call to answer), and C-ref then holds the session on rung 10 where `main`
flies 13 and 11.

**S6 traced** (seed 0, `sim`): the 3000 B message compresses to ~950 wire bytes. `main` opens coherent, keys its first
DATA at 5.4 s as a 3–5 frame rung-13 burst and lands 946 of them by 14.8 s, before the fade at 10.4 s reaches the
channel; the rest crawls in by 157 s and the session closes before the vanish. The candidate opens robust; the callee's
first command after a robust read is C-ref's (Mercury's start: 5 dB margin, one frame), so the first DATA is one
108-byte frame at 10.0 s and the next burst lands in the fade: 216 B by 292 s, nothing after the vanish. The opening is
not the cause any more; the one-frame start after a robust opening is. The night's C-ref arms without the probe were no
better on phase C (v2c full turn 0.680, v2b 8 s of frames 0.667, against the one-frame 0.741) and each had a
collision past 1 s (`connect_4b_2026-11-28.md`).

**C-ref's start, measured as information** (`sim`, protosim, `4314c396` with `arq.link.START_MARGIN_DB` and
`START_PROBE_S` patched per arm, 16 seeds a cell; not a registered falsifier, the margin is the owner's):

| first command after a robust opening | J1 re-timed, in-fade B | vanish@300s re-timed | static +12 dB | static +20 dB |
|---|---|---|---|---|
| 5 dB, one frame (shipped: Mercury's start) | 10,270 | 0 of 16 | 1,315 bps | 1,437 bps |
| 5 dB, a full turn | 11,124 | 0 of 16 | 1,411 | 1,862 |
| 3 dB, a full turn | 8,753 | 1 of 16 | 1,585 | 1,862 |
| 1.5 dB, a full turn | 7,889 | 8 of 16 | 1,745 | 1,862 |
| 0 dB, a full turn (C-ref off) | 11,036 | 16 of 16 | 1,824 | 1,862 |
| `main` (opens coherent: no C-ref) | 11,036 | 16 of 16 | 2,200 | 2,253 |

With a full first turn the vanish cell still loses its first burst at a 5 dB margin: the callee commands rung 3, nine
anchor frames, and the fade lands mid-burst (432 B by 21.6 s; `main` commands rung 13, 946 B by 14.8 s). C-ref off
matches `main` on both fade cells. Protosim reads a robust frame at its true SNR plus noise, so it cannot see what the
margin is for: on the rigs a robust frame reads ~4-5 dB above the coherent family (C-ref's 4.2 dB over-read, and the
drive-offset hypothesis, `connect_4b_2026-11-28.md`); stack-sim models 1.5 dB of it. The response is not monotonic
(1.5 dB is worse than 0 and 5), so on these cells the margin mostly decides which rung's burst straddles the fade.

## Not registered: the short CONNECT_ACK on stack-sim

Stack-sim's calls name no one, so its answers ride the 232-bit block. The opening cells with the call naming the
callee (`-- --target JA1CALL`, `4314c396`): `wgnm9` first calls 4 of 4, opening 9.62 s, dial to first data 11.17 s
(the arithmetic's ~11 s); `wgn20` 5 of 5, 8.83 s (its callee answers coherent either way). `wgnm9` all 5 of 5.

## The closing ID (I1-I3, `stack-sim`, `4314c396`, the Mac mini)

| id | reading | verdict |
|---|---|---|
| I1 | the serve scenario dialled at exit (07:03-07:10): 0 of 10 first CONNECTs overlapped by a responder key-down, median session 42.6 s against the clean scenario's 41.9 s (1.017x), 10 of 10 delivered (night before, `e33ed4dc`: 9 of 9 overlapped, 2.16x); medium late blocks 10 | holds |

| I2 | the clean serve scenario: 0 of 10 overlaps, 0.970x against the tree without the change (`3240d576`, real time); phase C in lockstep against that tree: 27 of 33 runs differ, each first at the initiator's closing ID, every one of them deferred after its listen read the channel busy (the detector's hang on the peer's last key-down, waited 1.5 s), none of the 6 identical runs deferred | holds (every difference is where something was heard) |

**The race did not occur**: every closing ID read the channel clear and keyed at once. The responder's ID (52.2-58.1 s
at the first boundary) now ends before the next caller reaches the medium (58.0 s; its process takes ~12 s to come up
after the previous one exits), whose listen before the call heard its tail and keyed at 59.3 s. So I1 holds without
the deferral having run on stack-sim; the deferral is pinned through the real `serve()` loop
(`radio/tests/test_station_serve.py`, session 1 owes, session 2 drops the debt and keys its own) and its decision on
every branch (`_owed_id_due`), and the bench's two-dial Pat leg is its on-air test.

## C-ref off on stack-sim (information for the owner's decision, `af567539` = `4314c396` with no margin and a full first turn)

Phase C against `main` (lockstep, bench-b, done 07:19): geomean **0.841** (C-ref on 0.787); all bit-exact; one
overlap past 1 s (`mpp15` s3, 1.06 s, untraced); one run at 0.205 (`mpg10` s1: the full first turn, five rung-13 frames,
all decoded, but the callee's rung-12 KEEPALIVE was lost in a fade, the caller's window ran its 46 s ceiling and
resent the burst; one lost reply, not the start's choice). Owner 07:2x: decide C-ref on the bench, both arms on the
same named fresh legs, the rule fixed in the driver before the run (`~/fractor-bench-data/2026-11-29_bench/refly.zsh`).
On the fading campaign C-ref off reads **0.814** against `main` (C-ref on 0.859), all bit-exact, with two overlaps past
1 s (`fade13` s1: 1.30 s and 2.64 s). On stack-sim, then, C-ref off is the better start on phase C and the worse on
fading.

**Blast radius** on the bench candidate `6ee3d59c` (laptop, 07:47-08:03): 5088 passed, 6 skipped, 12 xfailed. Its
first run on `a012a735` found one defect, fixed in `6ee3d59c`: the forensic link snapshot could not pickle the address
closure (`test_fd_diff`, 2 errors).

## The bench (`RF-bench`, `6ee3d59c` on both stations, dummy loads; owner 07:2x: both bands, decide C-ref here)

Tone check 08:05 at 50.535 MHz (IC 10 W): IC-7300 to FTX-1F 27.8 dB presence, FTX-1F to IC-7300 29.3 dB, both pass.
Weak path 09:08 at 28.580 MHz: IC-7300 to FTX-1F -9.0 dB@4k, FTX-1F to IC-7300 -12.5 (11-24's -9.4 and -12.2: within 3 dB).
A driver defect first (08:06): `leg()` shifted its arguments before reading the session list and launched a session
named `--target`; both stations refused at argument parsing, nothing keyed, PTT 0 both; fixed before any key-down.

| session | path | what | result |
|---|---|---|---|
| s325 | strong, IC calls, named, fresh | 20 kB random | bit-exact in 249 s, 9 key-downs, 0 retransmits; **the coherent answer was lost**: the FTX-1F heard the short call (rung 7, read +7.3 dB), answered on rung 3, and the IC-7300's window held that answer whole (0.88-2.44 s after it opened, +14 dB in band, preamble correlation 0.935, CFO a steady 24.4 Hz) and decoded nothing; the call fell to rung 5's tier (the session opened at 127.7 s) |
| s326 | strong, FTX calls, named | 20 kB random | bit-exact in 199 s, 9 key-downs, 2 retransmits; opened coherent from the peer memory (both stations are JA1CALL, so s325's callee remembered "JA1CALL"): a repeat contact, not the fresh one planned; the driver now clears the memory before every fresh session |
| s335 | strong, FTX calls, named, fresh, dumps | 20 kB random | bit-exact in 178 s, 0 retransmits; the IC-7300 read the call +16.6 dB and answered coherent, heard at +14.9 dB; C-ref's one-frame probe on rung 12 |
| s336 | strong, IC calls, named, fresh, dumps | 20 kB random | bit-exact in 147 s, 0 retransmits; the FTX-1F read the call +7.1 dB (its coherent path the other way +13.6), answered coherent, heard at +11.7 dB; C-ref's probe on rung 3 |
| s331 | strong, IC calls, named, fresh, ARM | 20 kB random | bit-exact in 155 s, 0 retransmits; read +7.8 dB; first DATA a full rung-13 burst, 5 of 5 decoded; 1,482 bps (s336 1,557) |
| s332 | strong, FTX calls, named, fresh, ARM | 20 kB random | bit-exact in 199 s, 0 retransmits; read +16.0 dB; first DATA a full rung-12 burst, 9 of 9 decoded; 1,156 bps (s335 1,333) |
| r3 | strong, Pat twice | 5 kB each | the first exchange delivered (exit 0, 190 s, N1CALL's inbox 1); the second dial, 1 s after, was refused by the TNC ("WRONG busy: the last session is still delivering", its rule since O5) and Pat waited without retrying until stopped at 1,190 s; PTT 0 both. The FTX-1F TNC's closing ID heard the IC-7300's ID and deferred (its first on air); the session it was owed to never ran |
| s321 | weak 28.580 MHz, IC calls, named, fresh | 3 kB | bit-exact in 293 s, 4 key-downs, 0 retransmits; the short call read -10.6 dB, **the short CONNECT_ACK** (rung 7, 4.2 s, its first flight) heard at -12.8 dB: first call answered, opening 9.7 s; first DATA 3 of 3 on rung 7; 99 bps |
| s322 | weak, FTX calls, named, fresh | 3 kB | bit-exact in 418 s, 4 retransmits; the short call read -10.7 dB, the short ACK heard at -9.9 dB: first call answered, opening 9.7 s; first DATA 2 of 3; one reply window missed (dumped); 69 bps |
| s333 | weak, IC calls, named, fresh, ARM | 3 kB | bit-exact, but 1,095 s and 13 retransmits: first call answered (short ACK at -11.7 dB); the callee's rung-14 KEEPALIVEs (commanded from a -13.2 dB reading) went unheard three times, both ends walked to rungs 5/6, and the caller heard none of those either (offline: nothing decodes in the dumped windows); 23 bps |
| s334 | weak, FTX calls, named, fresh, ARM | 3 kB | bit-exact in 1,435 s, 9 retransmits: first call answered (short ACK at -12.7 dB); the same course (rung 14 at its edge, three missed replies, a slow recovery on rung 5); 18 bps |
| s329 | weak, IC calls, unnamed, fresh | 3 kB | bit-exact, 4 key-downs, 0 retransmits; the short call to anyone read -11.4 dB, answered in **the 232-bit block** (6.5 s, the rule for an unnamed call) and heard at -12.0 dB: first call answered |

**The lost answer, offline** (the IC-7300's dump, `s325/init_rxfail_1.npy`): the station's full receive path, a bare
rung-3 link with and without T/2, `main`'s code, CFO corrections across ±40 Hz and three segment starts all fail
to converge; a synthesized rung-3 CONNECT_ACK at the same offset decodes. The robust read (+7.3 dB) was the coherent
path's (+14 dB) under, not over. Not yet known: whether it is the direction, the rig's first coherent key-down of a
session, or the answer's 0.7 s turnaround after a robust call. s335 and s336 fly fresh strong calls with every
window dumped to tell.



**C-ref, by the rule fixed before the run** (owner: decide on the bench; `cref_score.py`): no C-ref-off first burst
lost a frame (5/5, 9/9, 3/3, 1/1), but C-ref off's goodput reached C-ref on's on 0 of 4 pairs (strong 1,482 against
1,557 and 1,156 against 1,333 bps; weak 23 against 99 and 18 against 69). **C-ref stays.** Two cautions: on the weak
pairs the opening stays robust, so C-ref does not act and their gap is the deep path's (below); the strong pairs are
single sessions. And the bias C-ref is sized for did not show: the FTX-1F read the IC-7300's robust call 6 dB under the
coherent path that way (+7.1 against +13.6), the IC-7300 read the FTX-1F's 1.5 dB over (+16.6 against +14.9).

**The deep path on today's weak path, an alpha item outside 4b** (rate control): with both directions near -12.5 dB,
the receiver commands rung 14 from one -12 to -13 dB reading, rung 14 loses frames at its edge, and the ends then miss
each other's deep replies for several turns (s322 4 retransmits, s333 13, s334 9; s321 clean). Every session
delivered bit-exact; s333 and s334 took 18-24 min for 3 kB. The dumped windows decode nothing offline on any geometry,
and the deep replies' timing against the caller's windows is not yet placed (two machines, two clocks).

**The bench's verdicts** (11 sessions and Pat, 08:05-10:37; SR, the weak repeat leg, not flown: the peer memory calls
robust on a weak path, which every fresh weak leg exercised, and each weak session now costs up to 25 min):

| id | reading | verdict |
|---|---|---|
| S9a | 11 of 11 sessions bit-exact; Pat delivered its first message (exit 0) and its second dial was refused by the TNC's busy rule | fires (the Pat clause), traced to the TNC, not 4b |
| S9b | key-down overlaps between the stations: not read (no medium on the bench; the stations' start stamps have 1 s resolution) | not read |
| S9c | fresh named weak first calls s321 and s322 both answered on the first CONNECT (the short ACK at -12.8 and -9.9 dB) | holds |
| I1b | r3's second dial never keyed a CONNECT (refused), so nothing to overlap; the first session's closing ID deferred on air after hearing the peer's | not measurable |
| H | every PTT read 0 after every session (22 of 22); 0 tracebacks | holds |

Fresh first calls over the bench: 9 of 10 answered (s325's coherent answer lost, intermittent: s336 in the same
direction heard it). Every opening path flew: the short call answered coherent (s335, s336, s331, s332), the short
call answered short (s321, s322, s333, s334), the short call to anyone answered in the 232-bit block (s329), the
coherent call from the peer memory (s326).

**s325's lost answer, traced to the audio path** (11:00, offline): set beside s336's answer in the same direction, which
decoded (arrival 0.885 against 0.864 s, CFO 24.5 Hz both, +11.9 against +11.4 dB, preamble correlation 0.81 against
0.93), s325's burst carries a +29.8 dB broadband click 0.853 s in, and there the waveform jumps (samples 27.0, 21.7,
then 35.3, 39.8: smooth on each side, no zeros, no dip in the 1 ms envelope): **a sample slip mid-frame**, every symbol
after it mistimed, so no receiver converges. Not the waveform, not 4b's code (`main`'s receiver fails it too). Which
card dropped the samples is not known: the transmit side preloads the whole burst and a missed CoreAudio callback would
silence a whole 85 ms block (none seen), which points at the IC-7300's capture, but the station's `xrun` field read the
legacy device and never the streaming capture, so no record exists. Instrument fixed (`fix/xrun-log`): each streaming
window logs `cap_xruns`, each key-down `out_xruns`. The next bench tells which side.

