# Live-station versions

The **live stations** are the scripts that put Fractor on a real radio: one initiator, one
responder, a PHY, and the link layer between them. They evolve faster than anything else in
the repo, and each generation is the thing that produced a particular field result — so they
carry an explicit version. **Old generations are retired by deletion, not kept runnable** (owner, 2026-09-28): git keeps them, and a file that no longer exists cannot be mistaken for current code.

Why version these and not the rest of the codebase: a field log is worthless if you cannot
tell which code wrote it, and a field trip is worthless if the new build misbehaves and there
is no proven fallback in the bag. Both problems are solved by keeping generations side by side
and stamping the version into every log line of the banner.

## The rule

- Each generation lives in `scripts/stations/` as `station_v<MAJOR>_<MINOR>_{initiator,responder}.py`,
  with a two-digit zero-padded minor so the files sort in release order.
- Each script defines `STATION_VERSION` and prints it in its startup banner, so **every field
  capture identifies the code that made it** without cross-referencing a commit.
- **Bump the version when two generations can no longer talk** — a wire-format change or a
  change in media access. Fixes that keep both ends interoperable are edits to the current
  generation, not a new one.
- ~~Old generations are kept, not deleted.~~ **Superseded 2026-09-28**: a retired generation is
  deleted and recorded below with the commit to recover it from. There is no fallback generation (the `--pinned` flag
  once named here no longer exists).

## Retired 2026-09-28

Owner decision: *"retire if legacy ... keep discipline so that our agents don't get led astray
by accidentally latching on old code."* Found by the antenna interlock's structural test: these
keyed a rig with **neither** the band-plan interlock (2026-09-21) nor the antenna interlock.
Deleted; recover any of them with `git show a3c6b46:<path>`.

| path | what it was |
|---|---|
| `scripts/stations/archive/` (v0.01 initiator/responder, v0.02 initiator/responder, README; the folder is gone) | retired station generations |
| `scripts/run_live_station.py` | the pre-v0.01 single-script live station (and its test `radio/tests/test_live_wiring.py`) |
| `scripts/bench/run_e2_dummyload.py` | the E2 dummy-load burst harness |
| `scripts/bench/e3_field/` (tx, rx, link, common) | the E3 field harness |

Results those scripts produced stay valid as evidence at their commit; the docs that cite them
are historical records.

## Generations

| Version | Media access | Wire (`arq.frame`) | Status | Produced |
|---|---|---|---|---|
| **v0.01** | Stop-and-wait `ArqSession`, fixed listen window | v2 as flown | **Retired**; `ArqSession` deleted 2026-12-07 (T2) | The first two-radio contact — [`bench_results/ota_6m_field.md`](../bench_results/ota_6m_field.md), evidence class `real-radio-OTA` |
| **v0.02** | Burst-mode turn protocol (`arq/turn.py`) + Chase combining | version 3 | **Retired** to `scripts/stations/archive/`; never flown | — |
| **v0.03** | Burst-mode turn protocol + **the rate ladder** (`arq/phy.RungLink`, `arq/link.AdaptiveLink`) — [architecture](station_v0_03.md), test-paired with the code | frame v9 (version nibble 10) | **Current**: the deployable inside the app; `RF-bench` two-way, `real-HF` one-way | the bench and sky records since 2026-08-28 |

> **v0.03 is the consolidation.** v0.01 and v0.02 both hand-built their waveform — a BPSK
> `TurboLink` at 693.5 bps that was *not on the ladder* (rung 8 is 803 bps: same modulation
> and code, different framing). That split hid three defects for months: a fabricated 10.0 dB
> SNR on the wire, a Chase combiner that was never called, and rate adaptation being
> impossible on air. v0.03 selects a rung index instead, so the ladder is the only description
> of what Fractor transmits. `--pinned` reproduces v0.02's fixed-rate behaviour *on the
> ladder*, which is the fallback worth keeping.

> **On the wire version.** The station version tracks *protocol behaviour*; the frame version
> tracks *wire format*. They move independently. The frame format went to v3 (session id + the
> two turn flags) when the turn protocol landed, so a v0.01 station rebuilt from current source
> emits v3 frames while behaving exactly as it did — two rebuilt v0.01 stations still
> interoperate. What a v0.01 and a v0.02 station cannot do is talk to each other, and that is
> because their *protocols* differ, not their frame version.

### v0.01 — `station_v0_01_initiator.py` / `station_v0_01_responder.py`

The generation that made the first contact between two independent transceivers. Coherent
BPSK r1/2 on the E2 waveform, stop-and-wait ARQ, and a fixed post-transmit listen window. The
responder is hardened for unattended operation against macOS audio-device churn; both ends
drop PTT on exit.

Its known limit is the reason v0.02 exists: on one run the message was delivered but the
session never closed, because the final ACK fell outside the listen window and the initiator
retransmitted without bound. See [`docs/reference/prd_turn_protocol.md`](prd_turn_protocol.md) for the four
defects behind that single failure.

### v0.02 — `station_v0_02_initiator.py` / `station_v0_02_responder.py`

Explicit turn ownership, a burst of frames inside one key-down, cumulative *and* selective
acknowledgement, listen windows derived from what the peer announced, a bounded teardown, and
Chase combining below the link layer so a failed reception is kept and combined with the
retransmission rather than discarded. Measured at 2.16–3.32× (pre-2026-09-06 convention; retired 2026-09-07, `RESULTS.md` §goodput) v0.01's delivered goodput with
100% clean close — **`model-sim`** (`StatChannel` + the airtime `CostModel`, no PHY in the loop;
see [`RESULTS.md`](../RESULTS.md)'s evidence-class list)
([`docs/reference/prd_turn_protocol.md`](prd_turn_protocol.md), [`RESULTS.md`](../RESULTS.md)).

`--dry-run` exercises the whole stack — turn protocol, PHY, PTT — on a mock loopback with no
radio attached, and is the first thing to run on a new machine. `--dry-run-snr` sets that
loopback's SNR@4k: at the +8 dB default nothing fails, so no retransmission or combining path is
exercised and `Chase combines: 0` looks the same as a broken combiner. Drop it to about −5 dB to
make the pre-flight actually work.

Two receiver switches, both **receiver-only**, so either end may use them alone without
affecting interop: `--no-chase` disables Chase combining, and `--t2` selects the
fractionally-spaced (T/2) receiver. `--t2` defaulted **off** through 2026-09-12 — measured on this
waveform it wins only at a half-symbol echo and costs margin elsewhere
([`bench_results/frac_spaced_station.md`](../bench_results/frac_spaced_station.md)) — and since the
2026-09-13 owner gate it defaults **on**, with `--no-t2` to disable. The reversal is real-radio
evidence, not a new sim result: two of three bench radios need T/2 somewhere and a station cannot
choose what the far end transmits ([`../RESULTS.md`](../RESULTS.md) §Two-transceiver SSB bench).
`AdaptiveLink`'s constructor default stays `False`, so sims, tests and the published results corpus
are unchanged by the gate.

A third switch, `--taps N`, overrides the equalizer **span** on the coherent rungs
(`turbo_config.n_taps`) and is receiver-only in the same way. It defaults to unset, meaning each
rung keeps its shipped value, so it changes nothing unless asked; values outside 2..64 are
rejected. It exists because the measured winning config could not otherwise be flown — on the
IC-7300 → FTX-1F path the shipped 6 taps score 0/3 on rungs 2 and 1 where 12 score 3/3. It is
deliberately an override rather than a new default: wider is not monotonically better (2560 paired
trials, McNemar — 6 → 12 free at p=0.136, 12 → 20 at −50, p=1.65e-13), and moving the ladder's own
default is an owner gate that has not been taken.

> **Chase combining is fed but not yet effective on air.** The enabler was missing until
> 2026-08-27 (`TurboLinkResult` had no `channel_llr`), and with it in place two combined looks
> deliver where one fails. But a retransmitted frame is not the same codeword — it carries fresh
> `snr_q`/`doppler_q` telemetry — so the accumulated sum mixes codewords and the benefit does not
> materialise in a live session. See [`docs/reference/prd_turn_protocol.md`](prd_turn_protocol.md) M4.

The frame format is version 3 (session id + turn flags), and **a v0.01 station and a v0.02
station cannot interoperate.** That is a
clean failure rather than a dangerous one: the frame parser rejects a version it does not
recognise instead of mis-parsing it, so a mismatched pair simply hears nothing. Both ends of a
field test must run the same generation.

## Not in this lineage

`scripts/run_live_station.py` is the floor-mode station demo and the target of the live-wiring
test. It is a different lineage — a wiring harness rather than a field build — and is not
versioned here. The operator's guide ([`docs/reference/live_operation.md`](live_operation.md)) still refers to
it for bring-up and loopback.
