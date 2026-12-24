# Does a turn fit the slot? — the timed turn protocol on two real transceivers

**Evidence class `SSB-pair`** (two real transceivers coupled through dummy loads; see
[`../RESULTS.md`](../RESULTS.md) §Evidence classes). FTX-1F ↔ IC-7300, 28.580 MHz, PKTUSB, each
into its own dummy load, AirSpy HF+ between them as control. 2026-09-13.

**Every SNR quoted here is UNCALIBRATED** — the Stage 2 calibration (AGC off, band-noise
recording, calibration frame gated at |reported − known| ≤ 1.0 dB) was not run, and the estimator
carries a modelled +9.5 dB offset on the 48 kHz rungs.

Raw logs, failed-receive captures and 1.7 GB of AirSpy control IQ:
`~/fractor-bench-data/2026-09-13_timed_x{1,2,3}*` (kept outside the repo; see the README there
for the full rig configuration).

## The question

The 2026-09-13 field-campaign run failed with the initiator **7 of 7 turns over slot** and the
responder's record-end → key-up median at **6.504 s**, against a 0.5 s budget and a wire that caps
the negotiated turnaround at 2.55 s. That was attributed to decode cost
([`reference/prd_rust_port.md`](../reference/prd_rust_port.md) §1.2).

Two bit-exact pure-Python changes have since taken anchor-rung `receive_burst` from **0.334 s to
0.115 s** — matched-filter windowing (commit `9dc5ee2`) and `_fine_timing` vectorisation. So: does
a turn fit now?

## Result — mostly yes at 29 bytes, and the residual is not what was expected

Per-turn `span_s` (record-end → key-up), 0.5 s slot, 1.0 s guard, `--taps 12` at both ends,
T/2 (the station default since the same day's owner gate).

**Two 29-byte sessions, both directions, pooled n = 24:**

| | value |
|---|---|
| median | **0.475 s** |
| p25 / p75 / p90 | 0.429 / 0.997 / 1.157 s |
| worst | 1.309 s |
| fit inside the 0.5 s slot | 13/24 |
| past slot **+ guard** (1.5 s) — the point a reply is genuinely late | **0/24** |

The responder median fell **6.504 s → 0.471 s** (~13.8×) and sits *under* budget. Over-slot went
from 100% to ~46%, and **nothing breached slot+guard**, which is the threshold that actually costs
a retransmit.

**One 3 kB session (Winlink-sized), both directions** — and this is where the tail appears:

| end | spans (s) | median | worst | over slot |
|---|---|---|---|---|
| A: ftx1f init | 0.615 0.602 0.599 0.432 0.801 1.626 0.387 1.512 1.112 | 0.615 | 1.626 | 7/9 |
| A: ic7300 resp | 0.476 0.539 1.108 0.465 0.489 3.854 | 0.514 | 3.854 | 3/6 |
| B: ic7300 init | 0.435 1.028 1.351 1.680 0.466 1.356 1.439 | 1.351 | 1.680 | 5/7 |
| B: ftx1f resp | 0.462 0.438 0.489 0.485 1.523 3.615 3.445 1.317 2.132 | 1.317 | 3.615 | 5/9 |

Excluding the four spans above 2.0 s as listen/recovery windows rather than processing (the
station's own summary flags them as such), the processing distribution is **n = 27, median
0.602 s, p75 1.351 s, p90 1.523 s, worst 1.680 s — 11/27 inside the slot, 4/27 past slot+guard.**

**Direction A delivered 3000 B with a clean close. Direction B delivered 0 B**: the initiator gave
up after 18 retransmits (exit 1, which is the station's deliberate signal — `ok_exit = done and
not gave_up`, not a crash).

## The finding that matters: the tail is missed decodes, not slow decoding

Every large span follows an `RX decode miss on the reply window`. When a decode misses, the
receiver burns the *entire* listen window — so a miss manufactures a slot overrun that looks
exactly like slow processing and is not.

Re-decoding the six saved failed-receive captures offline settles what those misses were:

- **Five of six are near-empty** — 0.00 s of burst above the noise floor, peak 0.018–0.027. The
  receiver recorded **silence**. The peer was not transmitting in that window.
- **The sixth decodes offline at every configuration** — `B_ftx1f_resp_rxfail_1`, a 6.60 s burst,
  decodes at n6, T2n6, T2n12 and T2n20 alike, snr4k 13.9. It was perfectly receivable and was
  missed live.
- Direction A's failures are 0.20–0.56 s **partial** bursts that find no signal at all — the edges
  of transmissions, caught by a window that opened or closed misaligned.

None of that is decode *capability* and none of it is decode *speed*. It is windows and
transmissions failing to line up. **A faster implementation cannot help a receiver listening to an
empty window, nor one that missed a burst it could have decoded.** This bears directly on
`prd_rust_port.md` §9 kill criterion 1.

## Root cause — the initiator's window closes ~1 s before the reply begins

Established by overlaying the AirSpy's continuous recording (ground truth for who transmitted
when) against both stations' forensic logs. Artefact: `~/fractor-bench-data/2026-09-13_timeline/`.

**All seven** of direction B's initiator failed receives have the same verdict: **the peer was not
transmitting at any point in the window.** The responder's reply lands in the dead gap after it
closed, by:

| rx | window closed | reply began | late by |
|---|---|---|---|
| 2 | 17.962 s | 18.990 s | **+1.028** |
| 4 | 29.579 s | 30.610 s | **+1.031** |
| 6 | 40.968 s | 42.230 s | **+1.262** |
| 8 | 54.022 s | 54.890 s | **+0.868** |

Mean **+1.05 s**, spread 0.39 s, non-monotone across 55 s — a **fixed offset, not an accumulating
drift**. The intervening receives (3, 5, 7) miss the *same* reply from the other side: their window
opens 0.78–1.45 s after it already finished. The two ends are phase-locked out of step.

The structural asymmetry driving it is measured, not inferred: **initiator windows are 3.34–4.08 s
while responder windows are 10.55 s.** `_recovery_listen` multiplies the responder's window by
1.75× and prices it at `_peer_burst_frames` (3 after the first DATA burst), so the responder needs
~3× longer to reply than the initiator waits.

**Why the reply is anchored on window end rather than burst end:** the station records the whole
window and only then decodes — `station_v0_03.py:1084`, `rec = dev.record(action.listen_s, cap_fs)`,
a blocking full-length record with no early exit.

**This is a known-red configuration, not a new defect.**
`arq/tests/test_wallclock_sim.py::test_T1_initiator_window_cannot_contain_responder_reply` asserts
the same arithmetic against the shipped constants — initiator window 2.817 s, responder window
4.929 s, reply latency ≥5.7 s, `window_can_contain_reply is False` — and its docstring states
*"WS2 must make `window_can_contain_reply` True"*. WS2 is the streaming receiver
(`arq/streaming_rx.py`); the reachability register carries `streaming_receive` as **`parked`**, and
the station imports it **zero** times. The deployable flies the configuration its own frozen test
marks red.

**Why some sessions still worked.** Hit or miss is a deterministic function of where the peer's
burst lands in the window, and the two stations' cycle lengths differ, so the phase beats. A 29-byte
transfer needs one or two hits; 3 kB needs many consecutively. Direction A had 14 failed receives —
9 of them with no peer transmission in the window at all — and still delivered 3000 B. **"It
worked" was never evidence the timing was right.**

**The `timing`/`fits` instrument cannot see this fault.** It polices record-end → key-up only, so it
reports `fits` on the very turns whose replies were structurally late. Every span figure in the
section above is real and measures the wrong thing for this question.

**Hypothesis, not a finding:** the mean shortfall (1.05 s) is suspiciously close to
`listen_guard_s` (1.0 s). Worth testing as a term applied on one side and not the other; too neat
to assert.

**Proposed fix — owner-gated, not implemented.** Un-park WS2 so the reply keys at burst end and
`listen_s` reverts to the timeout ceiling it was written as. The uncontroversial companion, which
should land first either way: log `window_open`, `window_close` and `key_up` on the monotonic clock
so lateness is *measured* rather than reconstructed from two logs at ±0.5 s.

## Instrumented re-run (x4): three separate faults, not one

A 3 kB run with `window_open/close` and key-down/up stamped on each process's monotonic clock
(plus a wall-clock anchor) measured lateness directly rather than reconstructing it. Data:
`~/fractor-bench-data/2026-09-13_timed_x4_instrumented/`. Both legs delivered 0 B, for different
reasons.

**1. The T1 timing fault — confirmed by direct stamps.** Leg B's initiator: clean reply lateness
past window close **+0.77, +1.39, +1.83 s**, the same order as the SDR reconstruction
(+0.87..+1.26 s). Most undecoded overlaps are **edge captures** (bursts straddling a window
boundary). The instrument agrees with the reconstruction, so it can judge a fix.

**2. A rung-prediction miss — a second, independent defect.** On leg B the responder's window held
a 3-frame DATA burst *fully inside it* (`acq_peak` 1.036, CFO locked) and decoded nothing. Through
the live receive path (`AdaptiveLink.receive`, real CRC and frame parsing) on the same capture:
`rx_rung=5` → **0 frames**, `rx_rung=6` → **3 DATA**, `rx_rung=7` → 0. The initiator flew rung 6;
the responder expected rung 5; `receive` tries only `rx_rung` and the anchor. A good burst was
lost because the two ends disagreed about the rung.

**Correction (same day): fault 1 accelerates fault 2 but does not cause it.** Both `tx_rung` and
`rx_rung` pass through `_rung_for` → `select_stateless`, which adds each station's own OLLA
`snr_offset_db` (`arq/rate_control.py`), fed only by that station's transmit outcomes. The sender
selects on `peer_snr + offset_sender`, the receiver expects `reported_snr + offset_receiver` — two
different maps, so they diverge whenever the offsets do. T1 drives the sender's offset faster; a
genuine fade does the same. The fix is receiver-commanded rate (the PACTOR/VARA baseline), not WS2.
The account originally recorded here follows. **Original: and fault 1 causes fault 2.** The initiator's own trajectory: it heard CONNECT_ACK at 19.5 dB and
went straight to rung 5; every rung-5 burst then drew no reply (the T1 fault — replies landing
after its window closed); after five such "failures" it downshifted to rung 6 at n=7. The
responder's `rx_rung` derives from *its own* reported SNR, so it kept listening at rung 5 and
discarded the rung-6 bursts. T1 manufactures a false "link degraded" signal, the sender backs off,
and the receiver cannot see the backoff. Fixing T1 would therefore likely remove most of these
mismatches too — but not all: a link that genuinely degrades triggers the same sender backoff, so
the receive path should tolerate it independently (e.g. trying the neighbouring rung when
acquisition locks but no frame decodes). Both are protocol/rate-control changes and owner-gated.

**3. FTX-1F cold-start silence — hardware/radio-side, intermittent.** On leg A the FTX-1F's first
three CONNECT key-downs put **no RF on the air** (AirSpy ≤+0.9 dB over floor across each full key
interval), then ramped: 0.50 → 1.50 → 1.75 → 2.25 s radiated over key-downs 4–7. The IC-7300
radiated every time. The responder's `acq_peak` 0.026 on those windows was honest — there was
nothing to hear. Not seen in x3, where the same station's first CONNECTs radiated at 19 dB, and
the software records are indistinguishable between runs (same `tx_peak`, airtime, timing after
start; PTT release confirmed). No TX-path code changed. Cause unknown.
**It did not reproduce from cold under direct keying:** `tx_presence.py`, five consecutive
key-downs at the operating drive 0.16 after the radio had sat idle, gave presence **34.4–36.5 dB on
every one, including the first** (`~/fractor-bench-data/2026-09-13_ftx1f_coldstart`). So it is not
a cold radio. What differs is the path: `tx_presence` keys through `bench_rigs` directly, while the
station keys through its rigctld daemon and `radio/hardware.py::run_transaction`, with a second
station opening CoreAudio ~1.5 s earlier. Recorded as open and intermittent; not chased further
without a reproduction under the station path.

## Overnight (2026-09-14): fixes built, sim-verified, awaiting the bench

Faults 1 and 2 were fixed in simulation; fault 3 (the FTX-1F silent start) was set aside as likely
transient. Each change landed only after its gates; none has been on air yet.

| commit | change | sim evidence |
|---|---|---|
| `18d2563` | `SoundCardStreamingCapture` (persistent InputStream, callback ring) + one post-decode path shared by station and sims | hardware smoke on the IC-7300 codec, PTT never keyed: 0 xruns, max ADC jump 6 µs per 10.7 ms block |
| `6dc1973` | **Station receives by streaming** — reply at burst end; `--legacy-rx` kept for A/B | 3 kB wallclock: timeouts/collisions 6/3 → 0/0, key-downs 17–18 → 6 |
| `331bab6` | **Receiver-commanded rate** — receiver reports effective SNR, sender applies no offset | forced −3 dB sender offset: 0/44 frames decoded → all; this bench's rung-6 capture now decodes; rung agreement on every burst (old code split 24/26) |
| `605ab2e` | Silence cancellation scoped by **bit rate** | reproduced flap (dead rung re-commanded four times) → never returns |
| `35d011c` | Carrier-tracker floor no longer absorbs the poll under test | +10 dB cell 6/3 → 0/0; carrier-up needed ~1.7× the floor instead of the documented 1.35× |

The last one matters for this bench specifically: before it, **streaming silently fell back to
ceiling timing at +10 dB@4k** — the T1 failure through a different door — which a +16/+22 dB-only
sim check would never have shown.

Sweep context (5 seeds, `sim`): fading delivery stays poor in both modes (ccir_moderate 8/15 vs
4/15, flutter 3/15 vs 0/15), almost always the initiator exhausting its 6 retries — the PHY floor
problem, not turn timing. The seize grid is safe under streaming (0 lost in 35) with no measurable
gain, and still locks the legacy path, so it stays off.

Verification on radios: [`bench_plan_2026-09-14.md`](bench_plan_2026-09-14.md).

## What this does not establish

- **Sample size.** 24 turns at 29 bytes and 31 at 3 kB, one radio pair, one session each. The 29-byte
  result's "0/24 past slot+guard" did **not** survive the larger payload (4/27), which is exactly
  what a thin sample hides. Treat the 3 kB row as the honest one.
- **Direction A degraded between runs, unexplained.** The FTX-1F reported the IC-7300 at
  `peer_snr` 19.5 dB in the 29-byte run and **7.0 dB** in the 3 kB run — a 12.5 dB drop, with 6
  retransmits and the rung falling to 7 — while the reverse direction held at 22–23 dB. Nothing
  in the configuration changed between them. Until that is understood, cross-run comparisons on
  this pair carry a confound. The 1.7 GB of AirSpy control IQ was recorded to answer exactly this
  and has not yet been analysed.
- **Direction B has never carried a multi-kB payload**, so `--taps 12` is proven there only for a
  single 29-byte burst.
- **No calibration**, per the banner above.

## Reproduce

```bash
cd docs/bench_results/two_station_bench
INIT=ftx1f RESP=ic7300 TAPS=12 \
  TX_PEAK_IC7300=0.45 TX_PEAK_FTX1F=0.16 \
  MSG_FILE=~/fractor-bench-data/winlink_sized_payload.txt \
  AIRSPY=1 DRY=0 \
  ../../../.venv/bin/python two_station_exchange.py
```

`DRY=1` (the default) prints the station command lines without keying — use it as a dress
rehearsal, since it catches a malformed invocation before PTT is asserted. Audio device indices
moved **four times** during this session; the harness re-resolves them from `bench_rigs.Rig.codec()`
every run and no logged index should ever be reused.
