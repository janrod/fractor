# Two-way ARQ works on real radios, and the turnaround budget is blown on 8 of 9 turns

**2026-09-24** · `RF-bench` (FTX-1F ↔ IC-7300, dummy loads, AirSpy control, 28.580 MHz PKTUSB,
5.0 / 4.7 W) · `scripts/bench/two_station_bench/two_station_exchange.py`, session 101,
two mirrored sessions so each radio is transmitter and receiver under the real protocol

## Verdict

**The turn protocol runs end to end on hardware.** Both directions delivered their payload and
closed cleanly:

| direction | delivered | done | key-downs | retransmits | rung changes | final TX rung |
|---|---|---|---|---|---|---|
| FTX-1F → IC-7300 | **29 B** | True | 3 | 0 | 1 | 5 |
| IC-7300 → FTX-1F | **29 B** | True | 3 | 0 | 1 | 7 |

That is two-way turn-taking, ACKs, encode/decode, rate adaptation and a clean close on real
radios — the class of evidence G3 lists as "nothing" for the link layer. It is a bench pair
into dummy loads, not an ionospheric path, so it does not close G3; it removes the excuse that
the protocol had never been run at all.

## The measured number: the 0.5 s turnaround budget is not met

The station logs its true record-end → key-up span every turn. Against a `turnaround_s` of
0.5 s with a 1.0 s `listen_guard_s`:

| station | role | over slot | median | worst | reply latency |
|---|---|---|---|---|---|
| IC-7300 | responder | **3/3** | 0.811 s | 0.992 s | 0.513 s |
| IC-7300 | initiator | **2/3** | 0.576 s | 0.624 s | 0.327 s |
| FTX-1F | responder | **3/3** | 0.880 s | **1.543 s** | 0.639 s |

**Eight of nine turns exceed the slot**, and the median overshoot is 15–76%. The guard absorbs
it — no turn exceeded slot+guard, and there were zero retransmits — so the sessions completed;
what is consumed is margin, not correctness.

**It is receive-side processing, not keying.** Median breakdown per turn:

| stage | range |
|---|---|
| burst end → resolve | 0.112 – 0.170 s |
| localize | 0.111 – 0.238 s |
| decode (1.000 passes) | 0.093 – 0.147 s |
| build | 0.015 s |
| PTT on | 0.003 – 0.059 s |

Resolve + localize + decode is **0.32–0.55 s**, i.e. the whole budget on its own. Frame
building and PTT are noise. This is the Python-vs-port debt that `prd_rust_port.md` assumes
and that H2 was gated on measuring; it now has a value on ordinary hardware rather than an
estimate. Note the same work costs the FTX-1F chain ~1.4× what it costs the IC-7300 chain
(0.880 vs 0.576 median), on one machine — the difference is the capture, not the CPU.

## Rate adaptation selected correctly, against an 18 dB receive asymmetry

Peer-reported SNR split hard by which radio was listening: **24.0 dB whenever the IC-7300
received, 5.5–6.5 dB whenever the FTX-1F did**, in both directions. The ladder responded the
way it should — transmitting toward the good receiver it settled on **rung 5** (floor +12.0),
toward the marginal one on **rung 7** (floor +2.0). One rung change per session, correct in
both cases, from live SNR reports.

That 18 dB gap independently reproduces the tone map in
`two_station_bench_map_2026-09-24.md`, measured the same evening by a completely different
method: the FTX-1F's receive chain holds its output constant and pins reported SNR, and it is
the marginal receiver of this pair. Two instruments, one conclusion.

## The keying bracket, measured

Key-down **2.228–2.387 s against 1.990 s of airtime**: 0.24–0.40 s of overhead per key-down
(play overhead 0.181–0.219, release 0.060–0.123). That brackets the 0.41 s `CostModel`
charges under H1, so the pedestal accounting is sound at this frame size.

## What did not happen

Neither known hazard fired. No `StreamingReceiver` `max_span_s` overrun (seen earlier the same
day during a robust-establish exchange), and no H6 late-rung-drop exception — though with one
rung change per session and `max_burst 16` against short 29 B payloads, this run did not press
either case hard.

## Caveats

* **SNR here is uncalibrated.** The harness says so itself: the Stage 2 sequence (AGC off, a
  band-noise recording, a calibration frame gated at ≤1.0 dB) was not run, and the estimator
  carries a modelled offset on the 48 kHz rungs. Read 24.0 and 5.5 as relative, not absolute.
* **Three turnarounds per direction.** The medians are medians of three; the distribution H2
  actually wants needs a longer payload and many more turns. This establishes that the budget
  is exceeded and where the time goes, not the shape of the tail.
* **29 B is one frame.** Selective repeat, multi-frame bursts under ARQ and the `chase_evict`
  ACK-state path were not exercised by a payload this small.
