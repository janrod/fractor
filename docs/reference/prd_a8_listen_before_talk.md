# A8 — listen before talk: the sensor already exists, the reflex does not

**Status: Built** — opt-in via `--lbt` (owner gate 2026-09-25); default-on is BACKLOG O4.

**Gate taken 2026-09-25** (owner): ARDOP-style, gate the CALL / retry / CQ paths only, never
in-session data, with a `channel_busy` callback so the FSM stays modem-agnostic. **BUILT, BOUND
AND CALIBRATED 2026-09-26 (`d29fe74`).** The text below is the *Solution* step as written before
the code; it is kept for the reasoning.

**What shipped.** `modem/channel_busy.py` — an EMA-floor in-band power detector with Mercury's
own constant names (`threshold_db` / `hysteresis_db` / `on_debounce_s` / `hang_s`), bound at
`station_v0_03.build` and fed at `RxTurn.after_decode`, the one site both receive paths share,
scoped to the pre-session phase (ARDOP's own scope). Calibrated against a control: **0/40 false
busy** on pure band noise, and on rung 8 over 32 seeds per point **32/32 at +1 dB@4k, 31/32 at
0, ~half at −1, 0/32 at −3**, so the 50% point is ≈−1 dB@4k.

**The limit is asserted as firmly as the reach**, because an over-claimed detector is the same
failure as a blind one with the sign flipped: rungs 16/19/18 at their own −11/−11/−20 dB floors
read **0/10**, and no threshold rescues them — swept 6.0 → 1.0 dB the reach moves only to about
−8 dB while false-busy stays 0/24, since what rejects noise is the 0.30 s debounce and not the
threshold. An energy detector has no processing gain. LBT here protects a conventional occupant
and **not** a weak-signal one, and the operator notice says so with the numbers.

**Two deviations from both incumbents, each forced by a measurement.** The floor is frozen under
energy (`_CarrierTracker`'s invariant 2.8(b), whose violation cost 3 of 8 frames), and that
freeze is **bounded at 180 s** — without the bound a persistent +6 dB floor step held BUSY for a
whole 900 s run and never released. A *rising* floor was the other candidate and its falsifier
did not fire: no latch even at 60 dB/hour.

**Scope check:** ARDOP gates CALL, retries and CQ. Fractor has no CQ or beacon frame type and no
unsolicited-transmission path, so the two gated CONNECT sites cover all three — which stops being
true the day a beacon frame is added. Still `sim` only; a real receiver's AGC has never seen it.
`docs/bench_results/a8_busy_detector_bound_2026-09-26.md`

## Research: what we already have, which is more than the row says

CLAUDE.md records "no busy detector, no occupancy sensing, nothing gating any transmit path", and
cites Mercury's position — *"the sensor but not the reflex"* — as the thing we lack. Checked:
the first half is not quite right, and it changes the size of the job.

`arq/streaming_rx.py` carries a carrier-presence detector built **explicitly on ARDOP's busy
detector**, and its docstring says so. It measures presence as trailing-window RMS against a band
floor, because Schmidl-Cox peaks only at the leading preamble and cannot answer "still
transmitting". It keeps two distinct flags — `seen` (latched: has this window ever held a
carrier) and `on` (is one up right now) — and freezes the floor EMA once a carrier is seen, on
the same reasoning ARDOP and PACTOR's squelch use: nothing re-estimates a noise floor underneath
a carrier. That invariant was learned the hard way here, the pre-fix version having let the EMA
converge onto an 8-frame burst and lose 5 of 8 frames.

So we have a calibrated, tested, field-corrected occupancy sensor. What we do not have is it
answering the question *"is the channel busy right now, before I key"* — it is wired to
burst-**end** detection inside an established session.

## Solution on paper

**Baseline copied:** ARDOP. Gate the session-opening traffic only — CALL, its retries, and CQ —
and never in-session data. Breaking a live ARQ exchange to yield is worse for both stations than
the collision it avoids, and every HF incumbent reaches the same conclusion.

**The improvement over the baseline:** ARDOP's detector is its own; ours is the one the receiver
already trusts to decide when a burst ended, so the busy decision and the demodulator's
carrier decision cannot disagree. Mercury has the sensor and no gate; we would have both, off one
definition.

**Shape:**

* Lift the presence logic out of `StreamingReceiver`'s window loop into something callable
  without an in-flight burst — it is already extracted into one object with one invariant
  (P2 2.8(c)), so this is a constructor and a short listen, not a rewrite.
* `TurnSession` gains a `channel_busy` callback, default `None` = today's behaviour exactly. The
  FSM asks it only in the states that open a session; it never sees a modem.
* The station wires it to the sensor; `--no-lbt` disables, and the sensor's own failure mode
  (returning "busy" forever) must degrade to transmitting, not to silence — a station that can
  never key is a worse failure than one that occasionally doubles.

**Cost side:** one extra listen before a CALL (bounded, and the station is already listening);
a new way to fail to transmit, which the fail-open above bounds; and a wire-format change of
none. It forecloses nothing — an unattended `--serve` station wanting stricter behaviour later
can gate more paths through the same callback.

## Review: the measurement that would prove it wrong, written first

* **F1 — it must not stop a station calling on a quiet channel.** On band noise with no carrier,
  `channel_busy` false in ≥ 99% of polls across the SNR range the station operates in. A detector
  that false-fires on noise turns into the silence failure above.
* **F2 — it must fire on a real carrier.** Against the HackRF interferer at the levels that
  measurably raise the floor, busy true in ≥ 95% of polls. That is a bench test and needs the
  wired attenuator path, not the current leakage coupling.
* **F3 — it must not touch in-session behaviour.** Delivered bytes and key-downs byte-identical
  on the protosim default matrix with the callback wired and the channel quiet.
* **The stop rule:** if F1 cannot be met at the deep end of the ladder — where the wanted signal
  is below the noise and "occupied" is not decidable from energy — then gate only the CQ path,
  where a false hold costs nothing, and record that CALL cannot be gated by energy alone.

## Not proposed

Gating in-session data (above). Carrier sense on the *transmit* side of a half-duplex radio while
keyed, which is not observable. And any threshold expressed in absolute dBFS — the existing
detector is scale-free against its own band floor for the same reason the CFAR acquisition gate
is, and an absolute number would not survive a gain change.
