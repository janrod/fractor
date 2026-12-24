# B1b re-flown with continuous receive: the session opens, the data phase stalls on the reverse path

**2026-10-07 05:03 · `RF-bench`** · FTX-1F (bench-b, initiator) → IC-7300 (Mac Mini, responder),
dummy loads, 28.580 MHz PKTUSB, `main` `4bcfd12` on both stations (continuous receive and the idle
crawl detector default-on). B1b's settings exactly ([`bench_defaults_2026-10-06.md`](bench_defaults_2026-10-06.md)):
drives 0.03 / 0.05, 1 kB, 1800 s. Tone check before the run: forward +15.9 dB, reverse +17.2 dB.
Logs: `/tmp/fractor_bench/2026-10-07/B1b2_continuous/` on the stations. The two Macs' wall clocks
agree to about 0.1 s (checked after the run), so the cross-station times below are trustworthy.

## Result

**The session opened, which B1b could not do; 1 kB was not delivered in 1800 s.** PTT down on
both rigs at the end. Neither station wrote a session record (timeout).

## How it opened (wall-clock seconds from the first CONNECT's key-down, ±1 s)

| t (s) | initiator | responder |
|---|---|---|
| 0–199 | coherent CONNECTs #1–#3 on rung 8 (#3 on air 196–199), each reply window empty | idle window 1 empty; window 2 opens with an **18.13 s lookback** (continuous receive applied) |
| 284 | — | window 2 ends `end_of_turn`, about 85 s after CONNECT #3 left the air; by 297 the decode yields **a coherent CONNECT at −5.55 dB@4k, Chase-combined** (`combines 30`) |
| 290–374 | robust CONNECT on rung 18 (84 s) | CONNECT_ACK (297) and two KEEPALIVEs on rung 8 keyed **over** the initiator's CONNECT: lost |
| ~400 | hears the responder's rung-19 KEEPALIVE at −4.1 dB → session open | |

* The lookback applied but did not matter: CONNECT #3 lay wholly inside window 2 anyway.
* No robust CONNECT straddled a window edge in this run, so it is **not** a test of the straddle fix.
* The 85 s delay fits the idle crawl detector firing on the coherent CONNECT's start and scheduling
  its decode at a rung-18 geometry's end (the start plus 84.4 s). The receiver logs do not record
  detector events, so this is a **hypothesis**.
* Without the detector, the window would have resolved at its ceiling, 20 s later. Its CONNECT_ACK
  would have collided with the deep CONNECT just the same.

## Why data stalled

The path is asymmetric. The responder hears DATA at −1.4…−2.7 dB@4k; the initiator hears the
responder at −3.8…−5.1 dB@4k, below rung 8's floor. The data dropped from rung 21 to 19 to 17 (5 bps).

* **The responder keyed 9 of its 24 in-session replies on coherent rung 8.** Each of the first
  eight followed a decoded DATA frame. After a miss it used rungs 17, 19 or 21, and sometimes it
  did after a decode too.
* The initiator heard something in 12 of its 29 in-session listen windows.
* Every unheard acknowledgement cost a full data retransmission.

**Cause, traced the same day (the first hypothesis, reply-rung choice by SNR, was wrong).** All 9
"rung 8" acknowledgements were **detected ACKs** (`dack_keyed: true`): the VARA-style known-code
acknowledgement, keyed on the coherent passband. The initiator ran zero detections all session
(`dack_rx` 0) because it never armed its detector. `detected_ack_agreed` needs the peer's capability
byte, which rides only CONNECT and CONNECT_ACK. The responder had heard the initiator's CONNECT, so
it considered the capability agreed and keyed codes. The initiator had lost the CONNECT_ACK, so it
did not listen. Timing was not the cause: the first three codes went out 0.57–0.76 s after the
DATA ended, inside the 3 s search, at the −10 dB design length on a −4 dB path.

**Fix** (`TurnSession.detected_ack_listen`): the listener arms and accepts when it advertises the
capability and has not heard the peer's byte. The sender is unchanged. A peer whose byte said no is
not listened for, and the tag check still guards noise.
`test_a_lost_connect_ack_does_not_split_the_agreement` replays the bench's sequence: under the old
rule the initiator rejects all 3 codes; under the fix it accepts every one.

## What tracing it in sim also found

* **The sim keyed robust frames 16.6 dB hotter than coherent ones.** Robust rungs' natural
  average is 0.0 dB against −16.6 dB coherent, and the sim's band floor is set by the first
  emission, a coherent CONNECT. So every full-ladder session sim has run its robust frames about
  15 dB easier than its label. That covers `run_crawl_fidelity_e2e.py --ladder full`, gate 12's
  "−15 dB" sessions and the 2026-10-06 continuous-receive CPU A/B. The straddle sweeps are not
  affected: they scale noise to the CONNECT itself. The estimator is calibrated; in isolation
  −2 dB nominal reads −2.0…−2.1 on rungs 8/17/19/21.
* **The station clipped every robust key-down when run without `--tx-peak`** (the default). Robust
  rungs' natural peak is 1.414 at 4 kHz and ~1.8 at the sound card's rate, against coherent
  0.31–0.40. They reached the default ladder with N1 (2026-10-06); the bench always sets
  `--tx-peak`, so it never showed. Fix: `arq.phy.cap_natural_drive` scales any key-down above
  0.45 down to it. Coherent bursts are untouched, and the station and the sim share the function.
* `build_stations` defaults `detected_ack=False` while the station ships it on, so sims built
  on it did not model the deployable's acknowledgements.

## What it says

* Robust establishment at the weak level now completes (it failed in B1b).
* The data phase failed on an acknowledgement the initiator was not listening for. That is a
  defect, now fixed. The re-fly is the proof.

## What remains: control is not as robust as the path (BACKLOG H-ctl)

With the drive fixed and the detected ACK on as deployed, the asymmetric sim still loses 2 of 6
sessions at −2 dB@4k forward / −5 reverse (`run_asymmetric_session.py`, 300 B; listener rule old
vs new on the same seeds, `results/asym_m2_m5_capped.jsonl`). The new rule changed one seed: a
code accepted, 1671 s against 1898 s. Traced on seed 1, two causes remain:

* **Rung-8 control below its floor.** The responder keyed 15 full KEEPALIVEs on rung 8. Control
  leaves the anchor only below `COHERENT_CONTROL_FLOOR_DB = −5`, but the ladder declares rung 8's
  floor at 0.0 dB.
* **The detected ACK is mis-sized and lands outside the search.** It is sized from rung 8's 0 dB
  floor (256 chips, 0.13 s) on a −5 dB path. It arrived 4.5 s after the listener's window opened,
  because the sim's modelled CPU decodes an 18 s robust frame in about 4 s, while the search
  covers 3.0 s. The bench Macs replied in 0.6 s; a Pi would not.

Falsifiers for the fix, written before it is built, on the same harness:

* **F1** — no seed delivers less, and the 0-B sessions at −2/−5 go from 2/6 to 0/6.
* **F2** — at least 80% of the detected ACKs keyed in session are accepted.
* **F3** — on a symmetric +6 dB path (4 seeds), completion is unchanged, median session time
  stays within 5%, and control stays coherent (M7).
