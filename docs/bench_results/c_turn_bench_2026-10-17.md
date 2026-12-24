# C-turn on the bench: what one direction change costs (2026-10-17)

Dated record; not edited after the fact. Evidence class `RF-bench`. BACKLOG C-turn (T-qam path step 3;
owner GO 2026-10-13: "settle the turn cost first"). It measures only: which side moves (the selector's
price or protosim's turn model) is C-price, a separate owner gate.

## The question

The selector prices a direction change at the session's `turnaround_s` = 0.5 s
(`RateController.goodput_bps`). Protosim charges 2.1–3.4 s per direction change in the same
scenarios ([`turn_price_calibration_2026-10-12.md`](turn_price_calibration_2026-10-12.md)). The
2026-10-12 laptop profile put the reply-window decode alone at about 1.05 s median. Neither
number has been measured on two real stations exchanging turns.

## Setup

* IC-7300 on the laptop (Mac14,5, M2 Max), initiator; IC-705 on the bench-b (MacBookPro18,3,
  M1 Pro), responder, launched inside its tmux session. Both into dummy loads, coupled by leakage.
* 28.580 MHz PKTUSB, the dial the earlier bench used (40 m did not couple: keyed tone presence
  1.0–2.7 dB both ways at 7.0535 MHz; 28.580 MHz passed at 16.3 dB IC-7300 → IC-705 and 14.2 dB
  back). Owner's go for 10 m on the dummies, 2026-10-17. IC-7300 about 10 W, IC-705 about 5 W.
* One session from the shipped defaults: a 6 kB base64 message (barely compressible, so many
  turns), `--max-keydowns 200`.

## Reading rule (written 2026-10-17 before the run)

The quantity is the replier's `reply_latency_s` from every `turn_timing` event of both stations: the
peer burst's end to this transmitter confirmed keyed, the wait the peer actually sees. Report its
median, p90 and n, with its parts (resolve, decode, PTT on). A session with fewer than 10 such turns
is not read.
* **Median ≤ 1.0 s:** protosim's 2.1–3.4 s is pessimistic; protosim's turn model is the side that
  moves first, and the price's 0.5 s is low but nearer.
* **Median ≥ 2.1 s:** protosim's gap is faithful and the price is the side to move.
* **Between:** both are off. Each moves toward the bench number, and the record says by how much.

The figures are a ratio to these two M-series Macs, not a property of the protocol. A Pi is
slower (WS-R).

## Run 1 (2026-10-17 22:30–22:46 JST): not read; the responder crashed

The session connected and settled on the robust rungs (20/21/19 data; the in-band SNR read −0.7 to
−2.9 dB@4k, so the leakage coupling at 28.580 MHz is weak). The IC-705 responder then raised
`RuntimeError: streaming capture span exceeded max_span_s = 33.8 s … 385663 samples over`
(`arq/streaming_rx.py` `_poll_for_burst_end`), about 230 s into its log, and exited. The initiator
was stopped with SIGTERM; both rigs read unkeyed, with no station or rigctld left on either machine.

Too few turns for the rule (it asks for ≥ 10). What the logs hold:
* IC-7300 initiator (M2 Max): `reply_latency_s` 0.207 / 0.265 / 0.871 s (n = 3); every other turn
  had no resolving decode, so no latency.
* IC-705 responder (M1 Pro): 0.262 / 0.373 / 2.260 / 23.7 / 37.6 s (n = 5). In the two long ones
  `burst_end_to_resolve_s` was 16.4 / 16.0 s and `decode_s` 7.3 / 21.5 s: the receiver ran far
  behind real time, which is also what the crash says.
* The bench-b was not idle: a `uvicorn server:app --reload` process (Python 3.12, up 17 days, not
  Fractor's) held 61–62% CPU throughout. The `no heavy jobs on a station machine` rule was broken
  by a process outside this project, so the M1 Pro numbers are not a clean ratio.

Logs: `~/fractor-bench-data/2026-10-17_bench/` (laptop). Next: re-run with the bench-b idle, after
deciding whether the capture-span crash is the competing load alone or a station defect (trace one
window first).

## Runs 2–3 (2026-10-18 05:30 JST): no CONNECT

With the bench-b's foreign `uvicorn` stopped (owner's go) and P.AMP1 on both rigs, the keyed tone
read 13.6 dB IC-7300 → IC-705 and 21.8 dB back. The IC-705 never decoded a rung-8 CONNECT in two
runs. An AirSpy at the bench-b measured the same IC-7300 tone at **+29.1 dB** in 4 kHz (the
IC-705's own tone +46.0), and both codec captures show the radio's noise 44 dB over the codec floor
(SSB filter shape), so the audio levels were not the wall: the IC-705 behind its dummy load picked
up about 30 dB less of the IC-7300's leakage than the AirSpy beside it. The owner swapped the IC-705
for the **FTX-1F** (CAT `usbserial-0002` at 38400, `USB Audio Device`, AMP1, 3.6 W), which
read 22.0 dB IC-7300 → FTX-1F and 20.3 dB back.

## Run 4 (2026-10-18 05:50 JST, session 96): read

IC-7300 initiator (laptop, M2 Max) → FTX-1F responder (bench-b, M1 Pro, idle), 28.580 MHz.
`session done: True` on both ends, 7 key-downs each, 0 retransmits, the 6 kB delivered bit-exact.
Data on rung 8 in 9-frame bursts (13.6 s); the FTX-1F's replies on rungs 8 and 25, in-band SNR
+2.9…+6.3 dB@4k. Every `turn_timing` with a `reply_latency_s` (n = 13):

| station | n | `reply_latency_s` median / p90 / max | burst end → resolve | decode | resolve → window close | PTT on |
|---|---|---|---|---|---|---|
| IC-7300, M2 Max | 6 | 0.305 / 0.352 / 0.377 s | 0.106 | 0.055 | 0.081 | 0.003 |
| FTX-1F, M1 Pro | 7 | 0.675 / 0.763 / 0.777 s | 0.178 | 0.290 | 0.498 | 0.065 |
| both | 13 | **0.383** / 0.741 s (0.261–0.777) | | | | |

**Reading, by the rule written before the run: median 0.38 s ≤ 1.0 s.** Protosim's 2.1–3.4 s per
direction change is pessimistic, about 5.5–9× the bench, so protosim's turn model is the side that
moves first. The price's 0.5 s sits above this median and below its p90.
* The FTX-1F's turn is twice the IC-7300's. Most of the difference is the window close after the
  resolving decode (0.50 vs 0.08 s) and the receive decode (0.29 vs 0.06 s), not the radio
  (PTT on 0.065 s, its CAT keying).
* Limits: one session, n = 13, rungs 8/25 at +3…+6 dB@4k, two M-series Macs. `reply_latency_s` is
  the replier's span (peer burst end → own PTT confirmed). Before C-price acts on this, check that
  protosim's 2.1–3.4 s counts the same span and does not also include, for example, the reply's
  airtime or a guard.

Logs: `~/fractor-bench-data/2026-10-17_bench/run4/` (laptop).

## Runs 5–6 (owner 2026-10-18: "more C-turn, then 64-QAM"); rule written before they ran

Run 5: 20 kB, IC-7300 initiator → FTX-1F responder. Run 6: 20 kB with the roles swapped (FTX-1F
initiates from the bench-b, the IC-7300 responds here). Read by the same rule on runs 4–6 pooled,
and per machine, so a role or machine effect shows as a split rather than a shifted median.

**Run 5** (session 97, 20 kB, IC-7300 → FTX-1F): `session done: True` both ends, 18 key-downs each,
0 retransmits; the CONNECT decoded at +2.8 dB@4k, the ACK at +7.7. **Run 6** (session 98, 20 kB, roles
swapped): `session done: True`, 0 retransmits; data on rung 25 in 5-frame bursts (+6.2 dB@4k into the
IC-7300); the IC-7300 answered the DISCONNECT 19.9 s late, so the FTX-1F sent it three times.

| run | station | role | n | `reply_latency_s` median / max |
|---|---|---|---|---|
| 4 | IC-7300 | initiator | 6 | 0.305 / 0.377 |
| 4 | FTX-1F | responder | 7 | 0.675 / 0.777 |
| 5 | IC-7300 | initiator | 17 | 0.294 / 0.409 |
| 5 | FTX-1F | responder | 18 | 0.679 / 0.810 |
| 6 | IC-7300 | responder | 9 | 0.636 / **19.913** (the close) |
| 6 | FTX-1F | initiator | 8 | 0.541 / 0.595 |

**Pooled, runs 4–6: n = 65, median 0.540 s, p90 0.756 s.** Per machine: IC-7300 0.317 s (n = 32),
FTX-1F 0.674 s (n = 33).

**Reading: median ≤ 1.0 s, so protosim's 2.1–3.4 s is pessimistic (about 4–6× the pooled median),
and its turn model moves first.** The price's 0.5 s sits 0.04 s under the pooled median and 0.26 s
under its p90; on this bench it is nearly right.
* The split is by role more than by machine: each station replies faster as initiator (IC-7300
  0.29–0.31 s, FTX-1F 0.54 s) than as responder (0.64 / 0.68 s). The responder's extra is the
  window close after its resolving decode (run 4: 0.50 s on the FTX-1F against 0.08 s).
* One defect-shaped outlier, not traced here: the responder's reply to the closing DISCONNECT took
  19.9 s in run 6 and cost two DISCONNECT repeats. It is an end-of-session cost, absent in runs 4–5.
* The definition caveat above stands: confirm protosim's span before C-price uses this ratio.

Logs: `~/fractor-bench-data/2026-10-17_bench/run5/`, `run6/`.
