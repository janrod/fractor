# A8: the listen-before-talk detector, bound and calibrated against a control

**Evidence class:** `sim` (real rung audio through `arq.phy.RungLink`, 4 kHz-calibrated AWGN).
2026-09-26. Nothing here has been run against a live band.

The FSM gate shipped first and had nothing behind it: `TurnConfig.channel_busy` was wired,
tested and consulted at both CONNECT sites, and `--listen-before-talk` printed **INERT** because
no detector was bound. It now is — `modem/channel_busy.py`, bound at `station_v0_03._build` and
fed at `RxTurn.after_decode`.

## What was copied, and the two places this deviates

**Baseline** (`prior_art_arq.md`, "Channel courtesy"): ARDOP's `BusyDetect3()` — an FFT carrier
detector with an EMA baseline, bandwidth-dependent thresholds and hysteresis, called *"only
while searching for leader"*. Mercury ships the same sensor standalone (`modem/channel_busy.c`:
EMA noise floor, `threshold_db` / `hysteresis_db` / `on_debounce_ms` / `hang_ms`) and their ARQ
layer has **zero consumers** of it — *"Mercury has ARDOP's sensor but not its reflex."* The four
constants here carry their names so the two can be compared directly.

**Deviation 1 — the floor is frozen under energy.** `arq/streaming_rx.py`'s `_CarrierTracker`
documents the measured cost of not doing this (invariant 2.8(b)): a band-floor EMA left running
under a burst had converged *onto* the burst by 8.0 s, after which no carrier could be
re-detected and **3 of 8 frames** were lost. Neither incumbent states it as an invariant. Here
the EMA integrates quiet only.

**Deviation 2 — that freeze is BOUNDED, and the bound came from a falsifier that fired.** The
freeze is exactly what a *stepped* floor would exploit: an AGC change, a switching supply, a
neighbour's splatter that turns on and stays on. Measured with no bound:

| step | threshold | busy after the step | released? |
|---|---|---|---|
| +3 dB | 4.0 dB | no (under threshold) | — |
| +3 dB | 2.0 dB | **yes, all 900 s** | never |
| +6 / +12 / +30 dB | either | **yes, all 900 s** | never |

A persistent step mutes the station indefinitely — the failure `TurnSession._channel_is_busy`
already refuses in its own docstring (*courtesy that can brick the station is not a feature*).
`max_busy_s = 180.0` re-baselines the floor and releases; 180 s is longer than any transmission
this detector should yield to, our own ~94.8 s deep CONNECT included, so a busy period that
outlasts it is better explained by the floor having moved. A `rebaselines` counter makes it
visible: a station reporting those is sitting next to *something*, not next to *somebody*.

A **rising** floor was the other candidate and the falsifier did **not** fire: at 3, 6, 20 and
even 60 dB/hour the detector never latched, because a 10 s EMA tau sees only 0.17 dB of a
60 dB/hour rise and the freeze never engages.

## The calibration, with its control

The falsifier was written before the sweep: *report CLEAR on pure band noise at ≤5% false-busy,
and BUSY on a real Fractor burst at the rung's own declared floor. If one threshold cannot
separate those, in-band power is the wrong statistic.*

**Control — pure band noise, 40 independent realisations: 0/40 false busy.** It passes.

**Reach — rung 8, 32 seeds per point:**

| SNR@4k | +5 | +3 | +1 | 0 | −1 | −2 | −3 | −5 |
|---|---|---|---|---|---|---|---|---|
| busy | 32/32 | 32/32 | 32/32 | 31/32 | 18/32 | 1/32 | 0/32 | 0/32 |

The transition is sharp and the 50% point is **≈ −1 dB@4k**. Repeated on the band the station
actually watches (200–2850 Hz, below) rather than the 300–2900 Hz these were taken on, every
point is identical except −1 dB, which reads 16/32 — seed noise at the 50% point, so the figures
are quoted as "~half at −1" rather than pinned. Rung 8 at its own 0.0 dB floor
reads busy 10/10.

**And the half that fails, which is the more useful half.** At rungs 16, 19 and 18 — floors
−11.0, −11.0 and −20.0 dB@4k — the detector is **0/10**, margins −0.4 to +0.1 dB. An in-band
energy detector has no processing gain and cannot see a signal beneath the noise it is measured
against. Lowering `threshold_db` does not rescue it: swept at 6.0 / 4.0 / 3.0 / 2.0 / 1.5 / 1.0
dB the reach moves only from 0 dB to about −8 dB, and false-busy stays 0/24 throughout — because
what rejects noise is the **0.30 s debounce**, not the threshold. 4.0 dB is kept for the margin.

So the scope is stated rather than implied: **LBT here protects a conventional occupant — an SSB
over, a PACTOR/VARA/ARDOP session, a coherent Fractor station — and does not protect a
weak-signal one (FT8, WSPR, a Fractor crawl rung).** The operator notice says exactly that, with
the numbers, and the test suite asserts **both** ends: an over-claimed detector is the same
failure as a blind one with the sign flipped. This repo has shipped a detector that called a
radiating station "NOT ON THE AIR" because its sensitivity had never been computed.

## Wiring

* **The callback** — `_build` constructs the detector only under `--lbt`, on the anchor's own
  `fs`, over the band the station would key into — taken from
  `PassbandModem.occupied_band_hz()` (150–2850 Hz at the shipped geometry) with the low edge
  clamped to 200 Hz, because below that the RRC skirt carries almost no power while mains hum
  and its first harmonics carry a great deal, and folding those in would make the floor a
  property of the shack rather than of the band. **The first version of this binding hardcoded
  300 Hz and did not cover our own emission**; the coverage assertion in
  `radio/tests/test_listen_before_talk_is_bound.py` is what found it. It passes
  `busy.callback()` as `TurnConfig.channel_busy`. Omitted entirely otherwise, so a station
  without the flag is byte-identical to one built before the gate existed.
* **The audio** — `RxTurn.after_decode` is the one site the streaming and blocking receive paths
  share, and `rec` reaches it in both (an ndarray on one, `cap.stop` on the other). The feed is
  scoped to `not sess.in_session`: the gate only ever fires on the opening CONNECT and its
  retries, so tracking the band through a live session would materialise a full record per turn
  for a verdict nobody reads. ARDOP's own scope, arrived at independently.
* **Fail-open, twice.** `_feed_busy_detector` swallows everything — a sensor fault must not break
  receive — and `TurnSession._channel_is_busy` treats anything but a clean `True` as clear. The
  detector itself *raises* on nonsense input, so a mis-wiring is visible in a test rather than
  absorbed as "clear".
* Registered as `channel_busy_detector` (`opt_in`) in `scripts/tests/reachability.py`; the
  deployable's import closure pin moves 51 → 52.

## Still open

* **Never run on a live band.** Every number above is `sim`. The first real test is whether a
  real receiver's AGC makes the in-band power figure non-stationary in a way 10 s of EMA cannot
  follow — an AGC step is precisely the `max_busy_s` case, and on the air it may be common
  rather than exotic.
* **ARDOP's three gated paths map onto Fractor's two, and both are covered** — checked rather
  than assumed. ARDOP gates CALL, CALL retries and CQ; Fractor has **no CQ or beacon frame
  type** (`FrameType` is CONNECT / CONNECT_ACK / DATA / ACK / NAK / DISCONNECT / KEEPALIVE /
  BREAK) and no unsolicited-transmission path. "CQ CQ DE ..." is only the default `--message`
  payload, carried as DATA inside a session whose opening CONNECT is gated. So the taken gate's
  scope is complete as stated; it would stop being complete the moment a beacon or a real CQ
  frame is added, which is the thing to remember rather than the current answer.
* **No dual-band split.** ARDOP splits the FFT; this watches one band. Worth revisiting only if
  a real band shows a narrow occupant inside our passband that the whole-band figure dilutes.
