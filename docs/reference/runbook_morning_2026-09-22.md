# Runbook — 04:30 JST KiwiSDR run with the redesigned modem

**Window: 04:30 JST 22 Sep = 19:30Z 21 Sep.** Written the night before, while the
redesign is being built, so the session is decided by measurement rather than by
whatever happens to be freshest at 4 a.m.

## What this session can and cannot test

The KiwiSDR fan-out is **receive-only**. It can test: the narrowed waveform's
legality and decodability, and **whether the new −10…0 dB rungs close on a real
path**. That last one is the point of the session.

It **cannot** test two-way, ARQ, turn-taking, or the multi-frame burst — those
need a second transmitter (the 6 m IC-7300 ↔ FTX-1F field day). Do not try.

## The propagation regime is NOT yesterday's

Yesterday's decodes were at 05:00–06:30Z — **both ends in daylight**. This window
is 19:30Z: **Japan at dawn, US west coast at local midday.** That is a grey-line
path, a different regime, often excellent on 20 m but not the same one. Sapporo,
Korea and the Asian receivers will behave differently again.

**Therefore: measure first, choose rungs from the measurement.** Yesterday's
−9…−22 dB is a prior, not a prediction. Choosing a rung from a schedule instead of
a measurement is the mistake that wasted three transmissions yesterday.

## Pre-flight — every item, no skipping

```bash
cd /Users/user/Dev/fractor
# 1. nothing else holds the radio (WSJT-X opens the tty. spelling of the same port)
.venv/bin/python -c "
import sys; sys.path.insert(0,'scripts'); sys.path.insert(0,'.')
from run_active_sounding import port_holders, rigctld_holding
print('port :', port_holders('/dev/cu.usbserial-0003') or 'free')
print('daemons:', rigctld_holding('/dev/cu.usbserial-0003') or 'none')"
# 2. suite green on whatever landed overnight
OMP_NUM_THREADS=1 .venv/bin/python -m pytest -o addopts= > /tmp/pre.log 2>&1; echo "suite exit=$?"
# 3. the waveform is legal where we are about to key
.venv/bin/python -c "
import sys; sys.path.insert(0,'.')
from radio.band_plan import check_transmit, classify
from radio.channels import FRACTOR_CHANNELS, OCCUPIED_BW_HZ, EMISSION_SPAN_HZ
d=FRACTOR_CHANNELS['20m']
print(classify(d).name, check_transmit(d, OCCUPIED_BW_HZ, emission_span_hz=EMISSION_SPAN_HZ) or 'CLEAR')"
```
**Operator check the rig is at the power you intend.** It was left at 80 W on
2026-09-21 after being set to 10 W by hand earlier — the station does not reset it.

## Step 1 — measure the band before transmitting anything expensive

Pulsed presence: 10 s keyed at 33% duty, every receiver listening on one key-down.

```bash
.venv/bin/python -u scripts/run_active_sounding.py --preflight-only --pulse \
  --i-have-the-owner-gate --freq-hz 14105000 --rf-power 0.80 --allow-nogps \
  --receivers daegu,pointreyes,halfmoonbay,chelan_wa,loganlake_bc,norcal,oregon,montana,fairbanks,hawaii
```
Note the dial: **14.105 MHz** is the published Fractor 20 m channel
(`radio/channels.py`), inside the US data segment; 14.118 was yesterday's ad-hoc
choice and sits in the phone portion in IARU R1.

**Read `snr4k_inburst_db`, not correlation.** The gate is: which receivers report,
and at what SNR. That number chooses the rungs.

## The new mid-ladder rungs — and why they probably will NOT close

Built overnight (`scripts/run_midladder_rungs.py`): a **spread-BPSK** family at
2000 chips/s, wrapping the validated turbo equalizer in `TurboLink`'s existing
direct-sequence `spread_factor`. No new PHY.

| proposed rung | info bps | key-down | floor (passband, ccir_moderate) | −26 dB BW |
|---|---|---|---|---|
| `spread-bpsk-r2-437bps` | 437.1 | 3.14 s | **−1 dB@4k** | 2648 Hz |
| `spread-bpsk-r4-233bps` | 233.2 | 5.08 s | **−2 dB@4k** | 2648 Hz |
| `spread-bpsk-r8-121bps` | 120.7 | 8.97 s | **−4 dB@4k** | 2648 Hz |

In the −6…0 dB band these deliver **12× to 34×** the bits per keyed second that
rung 16 does (223 bits/s at 0 dB against rung 16's 6.57). All are ≤2800 Hz with
152 Hz of US margin, `mode="robust"`, `goodput_only=True`.

**But read the floors against yesterday.** The 2026-09-21 paths measured
**−9…−22 dB@4k** at every receiver. These rungs floor at −1/−2/−4 dB. **On a path
like yesterday's they mostly will not close, and the crawl rungs remain the
correct choice there.** Do not fly the family expecting decodes.

**What IS worth the airtime: one `spread-bpsk-r8` frame as a probe, 9 s.** If it
decodes anywhere, that is a **120.7 bps** data point where the ladder currently
offers 15.38 — an 8× result from a single key-down. If it does not, that is a
clean negative bounding the family against a real path, which is worth knowing
before any of it is wired into `rate_control.py`.

**Nothing is integrated.** `arq/rate_control.py` and `arq/phy.py` are untouched by
design; the rungs exist only in the standalone harness. Flying one means running
that harness's emitter, not `--rungs 19`.

## Step 2 — choose rungs from the measured SNR

| measured SNR@4k | fly |
|---|---|
| ≥ 0 dB | rung 8 and the coherent family — and **the burst test is possible**, see below |
| −10…0 dB | **the new mid-ladder rungs — this is the session's purpose** |
| −11…−17 dB | rung 16, then 17 |
| ≤ −20 dB | rung 18 |

If any receiver measures **≥ 0 dB**, that is the first coherent-capable path we
have ever had on HF: fly `--rungs 8 --repeats 4` and you have tested the
multi-frame burst on the ionosphere. Take it — it is worth more than the mid-ladder
data.

## Step 3 — fly the new rungs

Single frame first, then repeats. One rung per key-down. Duty and watchdog are
handled by the planner; `gap_after` owes at least the preceding key-down.

## Step 4 — decode, and judge it correctly

**Run the decode. Do not judge presence by correlation** — yesterday a burst
correlating 0.005 decoded bit-exact, and `align_known_signal` integrates
coherently across the whole burst, discarding ~16 dB of a 45.8 s frame on a path
with ~1 s coherence.

Every claimed decode needs its null: the same window past key-off, and ideally a
cross-session check against a recording where that rung was never sent.

## Failure modes seen on 2026-09-21 — check these first if something is odd

- A receiver that **hangs** is unavailable, not silent. It contributes nothing and
  must not be counted as a negative.
- `pick_receivers` filters on **GPS lock**; `--allow-nogps` is required or daegu —
  the closest receiver on the roster — is silently dropped.
- The dial is **commanded and read back** before PTT (`tune_and_verify`). If that
  line is missing from the output, stop.
- Reap recorders when packing up: `pgrep -f kiwirecorder`.

## After the session

Record the result with its evidence class in `docs/RESULTS.md`, and state what it
does **not** establish. The gap between "the waveform crossed the ionosphere" and
"the protocol works there" is exactly the gap a reader will otherwise assume away.
