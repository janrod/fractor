# A short payload is not a PHY build — the waveform already does it

**Status: GATE STEPS 1–3 DONE, 2026-09-26 — (a) short control in-band: OWNER GATE TAKEN, implementing; (b) below the band is designed, not gate-ready. The route is real in rung 19's own block family
and not below it.** Step 1 (station
chain, `passband-sim`) PASSED. Step 2 (delivered goodput, `sim`) found a design gap, then a clean
win in-band and an unresolved regime below it. Results are in "Gate steps 1 and 2" at the end;
the sections above them are the original Solution and Review, kept as written.

## Research

**The row this starts from is wrong about what is missing.** A7 records the IR-HARQ blocker as
*"a SHORT-PAYLOAD PHY, not a wire field"* and prices it as a design gate, because
`RungLink.transmit_burst` raises unless `m.size == k`, so a 135-bit increment pads to 972 and
costs a full frame. That refusal is real. **It is a guard in the ladder wrapper, not a limit of
the waveform:**

```python
# arq/phy.py, RungLink.transmit_burst
if m.size != self.k:
    raise ValueError(f"frame is {m.size} bits, rung {self.name} carries k={self.k}")
```

`SplitBaudLink` underneath takes an arbitrary `message_len` and an arbitrary `preamble_len`.
Constructed directly with `message_len=61, preamble_len=48` it transmits and receives
**8/8 bit-exact at −11.0 dB@4k** in 3.54 s against rung 19's 25.56 s. There is no waveform to
build.

**Prior art** (`prior_art_phy.md` §5, §11 — the survey covers control waveforms and acquisition
at depth, so the pointer resolves *and* covers):

* **Preamble length tracks payload length.** MIL-STD pairs a 0.6 s preamble with a 0.6 s
  interleaver and 4.8 s with 4.8 s, and Appendix D's −6 dB figure is explicitly conditioned on
  its 4.8 s preamble. The SNR and the acquisition cost are always quoted together. Fractor
  instead carries **one constant sized for the deepest rung** — L192 at 24 baud, 8.0 s — which
  P11 already measured as wrong per-rung.
* **Acquisition-limited, not decode-limited.** Mercury: *"`delivered == acquired` at every
  point — once a frame acquires, the rate-1/16 code always decodes it."* So for a short frame
  the code is nearly free and acquisition is the whole problem.
* **Every surveyed protocol makes control cheap:** PACTOR 40 bits, Mercury 14 bytes against a
  1180-byte data frame, VARA an 842 ms burst against 5225 ms. Fractor's ACK costs a full
  972-bit block — 100% of a data burst.

**Why `modem/control_link.py` failed, which is the load-bearing detail.** It is built, tested
and unwired, and its own banner says why: *"acquisition, not the code, is what costs: the shared
Schmidl-Cox preamble gives a timing plateau a short frame cannot resolve."* It reuses the
**coherent** acquisition. The split-baud family brings **its own**, non-coherent, and that
acquisition has crossed the ionosphere 63 times and set the 9212 km record. The fix is not a
better short-frame acquisition; it is using the one that already works.

## Solution

**Pair the existing split-baud acquisition with a payload sized to the message, and a preamble
sized to the payload.** No new waveform, no new code, no wire field.

Against rung 19's shipped 25.56 s frame, on its own geometry (m=32, `payload_baud` 34.19):

| payload | preamble | airtime | |
|---|---|---|---|
| 972 b (shipped) | L192 | 25.56 s | — |
| 972 b | L48 | 19.52 s | reproduces P11's published 19.52 s, a cross-check on this harness |
| **135 b** — an IR increment | **L48** | **4.83 s** | **5.3×** cheaper than padding to 972 |
| **61 b** — a control frame | **L48** | **3.54 s** | **7.2×**; 13.9% of a data burst against the prior art's 13.5% |

**How the receiver knows the length, without a wire field.** The short control geometry is
**fixed and known** — one length, one rung — so the receiver simply carries it as an extra pass
in its plan. That is exactly the shape `AdaptiveLink.fade_listen_rungs` already uses: it arms
the whole robust family on silence rather than deriving which rung the peer chose, precisely
because the two ends' counts diverge. A fixed geometry needs no negotiation, no announcement and
no out-of-codeword state — which is the thing the cheap-ACK plane was otherwise blocked on.

**What it unblocks, and this is why it ranks first among no-radio work.** One change, four rows:
IR-HARQ (A7, repriced 1.5–3× and capped by the preamble — this removes that cap), the cheap-ACK
waveform (the open question in CLAUDE.md), H4's 4.46 s anchor cadence against a ≤3 s target, and
the ACK pedestal.

## Review — the falsifiers, written before the sweep, and what they returned

**Falsifier 1.** *If a short frame at L48 does not hold rung 19's declared −11.0 dB floor within
noise of the full L192 frame, the preamble cannot be shortened for short payloads, the airtime
claim collapses to the L192 rows, and this route is dead.*

**Falsifier 2.** *If decode-given-acquisition is worse for the short frame at the same SNR, short
blocks are losing coding gain and the convolutional-payload assumption needs revisiting.*

Swept on `ccir_moderate` — the channel the ladder declares on — using
`scripts/run_crawl_fer_surface.py`'s own `_channel` constructor and dial offset, so these
thresholds are comparable with the surface rather than with a second, subtly different channel.
24 seeds per point.

| arm | airtime | −8 | −10 | −11 | −12 | −14 | −16 |
|---|---|---|---|---|---|---|---|
| full frame, shipped | 25.56 s | 24/24 | 23/24 | 24/24 | 17/24 | 1/24 | 0/24 |
| full frame, L48 | 19.52 s | 24/24 | 23/24 | 20/24 | 18/24 | 1/24 | 0/24 |
| IR increment 135, L192 | 10.88 s | 24/24 | 23/24 | 22/24 | 20/24 | 7/24 | 3/24 |
| **IR increment 135, L48** | **4.83 s** | 24/24 | 22/24 | 21/24 | 21/24 | 6/24 | 1/24 |
| control 61, L192 | 9.59 s | 23/24 | 24/24 | 21/24 | 18/24 | 10/24 | 5/24 |
| **control 61, L48** | **3.54 s** | 23/24 | 23/24 | 19/24 | 23/24 | 5/24 | 6/24 |

**Neither falsifier fired.**

*Falsifier 2, the preamble question, is the cleaner answer.* Holding the payload fixed and
changing only L192 → L48: **nine Fisher exact comparisons, p = 0.097 to 1.000, not one
significant.** Shortening the preamble for a short payload costs nothing measurable. MIL-STD's
rule holds on this waveform.

*Falsifier 1.* Against the shipped full frame at −11.0 dB: IR/L192 p = 0.489, IR/L48 p = 0.234,
control/L192 p = 0.234, control/L48 **p = 0.050**. Three of four are comfortably inside noise;
the fourth sits exactly on the line — and the same arm is 23/24 at −12 dB, *better* than the full
frame's 17/24. One p = 0.050 among fifteen comparisons is what chance produces. Not treated as a
pass without saying so.

**The result the falsifiers did not anticipate, and it is the larger one.** Below the floor the
short frames are **significantly better**: at −14 dB the 61-bit frame delivers **10/24 against
the full frame's 1/24, p = 0.004**, and the 135-bit increment 7/24, p = 0.048. Mechanism: at the
same SNR@4k on the same keying geometry, Eb/N0 is identical and a shorter block simply has fewer
bits to get wrong. It is the same effect that makes the crawl family k=96. So a short control
frame is not merely cheaper than a data block — it is **more robust than one**, which is exactly
the property Mercury's split control plane depends on and which Fractor has been assuming it
would have to buy.

### What could still kill this, stated because the measurement above cannot see it

* **This is waveform-level, through `SplitBaudLink` directly — NOT through `RungLink` or the
  station chain.** C2b is the precedent and it is severe: `wide-16qam` won the FER surface and
  went **0/6** through the chain. A chain test is the next measurement and must precede any
  claim, let alone any ship.
* **`rate_idx` is 5 bits on the wire** indexing `DEFAULT_LADDER`, which is 22 rungs. If short
  frames become rungs they consume slots and the ladder order is pinned by
  `test_ladder_order_is_pinned_because_rate_idx_travels_on_the_wire`. The solution above
  deliberately avoids this by making the short geometry a receiver pass rather than a rung.
* **An extra receive pass costs CPU** on every window that decodes nothing — the same cost
  `fade_listen_rungs` already accepted, and bounded the same way.
* **Nothing here is on air.** Every number is `sim`, and WS-A has no radio access.

## The gate

**Recommended: take it, in two steps, and do not merge the second until the first passes.**

1. **Chain test first.** Run the 61-bit and 135-bit geometries through `RungLink` and the station
   chain at −8…−14 dB before anything else. If they go the way `wide-16qam` went, stop; the
   waveform result stands and the deployable route does not.
2. **Then the smallest change that expresses it**: let the PHY carry a fixed short geometry, and
   add it to the receiver's pass plan. Not a new rung, not a wire field.

**Against taking it:** every number is `sim`; the chain has killed a surface winner before; and
it puts a second block length into a receiver whose pass plan is already six rungs wide.

**What makes it worth the gate anyway:** it is the only no-radio item that unblocks four separate
rows, the waveform work is already done and measured, and the short frame turned out to be *more*
robust than the full one below the floor rather than a robustness trade.


## Gate steps 1 and 2 — what ran, 2026-09-26

### Step 1: the station chain — PASSED

`scripts/run_short_frame_chain.py`, `passband-sim`, `ccir_moderate` + 8 Hz dial offset, 24 trials
per point. The chain is the deployable's: `RungLink` with its own keying bracket (via its existing
`message_len` override, preamble re-cut in-process only) → 4 kHz to the 48 kHz a sound card runs →
fading → the frame at a uniform random offset inside a listen window **3× its length**, noise
throughout, referenced to the frame's power → back to 4 kHz through the station's own
`arq.phy.resample_rational` → `receive_burst`. Acquisition has to find the frame.

| arm | key-down | −8 | −11 | −14 |
|---|---|---|---|---|
| CAL shipped 972, L192 | 25.56 s | 24/24 | **24/24** | 3/24 |
| short 61, L48 | 3.54 s | 24/24 | 21/24 | **13/24** |
| short 96, L48 — the v4 lean block, **no wire change** | 4.16 s | 23/24 | 21/24 | 12/24 |
| short 135, L48 | 4.83 s | 24/24 | 20/24 | 10/24 |
| short 61, L192 | 9.59 s | 23/24 | 21/24 | 11/24 |

**F0 held** — the calibration row reproduces rung 19's published −11.0 dB crossing, so the
harness decodes a known-good input. **F1 held** — no short arm is significantly worse through the
chain than at waveform level (p = 0.036–1.000, the one low p in the favourable direction). And the
below-floor advantage **replicated**: at −14 dB the 61-bit frame delivers **13/24 against the full
frame's 3/24, Fisher p = 0.005**.

**A finding that outlives this PRD.** Below the floor the robust receiver almost never returns
*nothing*: the shipped full frame at −14 dB returned **wrong bits on 21 of 24** trials, because
`RungLink._receive_floor` does no CRC and marks every decode converged. The frame's CRC-16 is the
only guard against a false accept, on every robust rung, today. Control and data frames use the
same CRC-16/CCITT-FALSE, so the short frame is no weaker per wrong decode — but false-accept risk
scales with how many candidate decodes the receiver attempts per window, and every candidate this
design adds is one more. That risk is **unmeasured**, and `arq/protosim.py` cannot measure it:
its receiver returns `None` on a failed decode, never wrong bits.

### Step 2: delivered goodput — a design gap, then a clean result in-band

`scripts/run_short_control_protosim.py`, `sim`, S2 at the gated N=3/extra=4, 16 seeds. Keyed
airtime is summed from the timeline's own per-transmission `airtime_s` — looking it up by rung
number would have priced the 4.16 s short key-down as 25.56 s, the exact saving under test.
Frame errors for the short frame come from rung 19's full-frame surface, which step 1 measured as
**pessimistic** for a short block below the floor.

**The first run found a design gap, not a result.** Short control frames were keyed — 33 of them
on `fade+6-to--13@10s` seed 0 — and **not one was decoded**; both stations read 25 of 25 windows
silent. The shipped receive gate tries robust-control candidates only when `expect_control and
_route_control_robust()`, and during a fade *neither* station expects control: both are in
recovery. 44 of 44 armed receives had `expect_control=False`. **Sending short control is half the
design. The other half is that while S2 is armed the receiver always tries the short-control
candidate** — the shape `fade_listen_rungs` already uses. It is added as a try-first-then-fall-
through rather than by forcing `expect_control`, which also selects `rx_pass_plan` and would have
changed which data rungs the receiver tries.

With both halves:

| scenario | A shipped | B full-frame control | C short, everywhere | D1 short in-band, deep robust below |
|---|---|---|---|---|
| `fade+6-to--6@10s` | 16/16, 402 s air | 16/16, 345 s | **16/16, 168 s** | **16/16, 168 s** |
| `fade+6-to--13@10s` | 0/16 | 13/16, **7 during the fade**, 1076 s | **14/16, 14 during**, 347 s | **14/16, 14 during**, 612 s |
| `static-15-robust` | 16/16 | 16/16 | **0/16** | **16/16** |
| `fade+6-to--18@10s` | 0/16, 317 s | 14/16, **0 during**, 1268 s | 0/16 | 0/16, **2344 s** |
| `fade+6-to-0@8s`, `h6-static0`, static and drift arms | all 16/16 | all 16/16 | all 16/16 | all 16/16 tested |

Zero invariant violations in A, B, C and D1. A second variant, D2 (short in-band, B's full-frame
control below), matched B at −18 dB at 936 s of airtime against 1268 but **hung one seed**
(`liveness@2`), and its `static-15-robust` 0/16 is a construction defect in the harness — its
target was not family-aware, so in a robust-control session it still hijacked control onto
rung 19 — not a finding.

**The pre-registered falsifier fired for C and, against B, for D1.** C loses `static-15-robust`
outright: pinning control to rung 19 whenever S2 is armed overrides the robust-control path that
was carrying it on rung 17/18 at −15 dB, where rung 19 cannot be heard. D1 restores that — the
hijack is the confirmed mechanism — but does not recover B's −18 dB result, and spends 7× the
shipped airtime there for the same 0/16.

**What step 2 establishes.**

1. **In rung 19's own block family — the fallback on rung 19/20/21, down to about −13 dB — the
   short control frame is a consistent, large win in every variant tried**: the −6 dB fade at half
   B's airtime and a fifth of its session time, and the −13 dB fade delivered **during** the fade
   in 14 of 16 seeds against B's 7. That is the band this design should claim, and nothing more.
2. **Below it, no control frame is the answer.** B's 14/16 at −18 dB was never delivery: every
   completion landed after the fade lifted at 612 s. It survived because 25.56 s control key-downs
   stretched the give-up budget past the lift — survival by slowness. *Corrected in step 3:* this
   originally named the remedy as Mercury's third fade-cliff element, the bounded reverse-loss
   hold. That element bounds how long an asymmetric link may **pin a mode**, which is not this
   problem. The mechanism, traced per seed in step 3, is that the give-up budget is counted in
   **windows** and the control frame's length sets how long a window lasts.
3. **So the design is two pieces, and they are separable.** (a) Short control while the fallback
   is in the k=972 family, plus the receive-side rule that makes it audible — measured, ready for
   Research → Solution → Review → Gate on its own. (b) What happens below that band — designed in
   step 3, and it is where the C1 anchor-pin gate's −18 dB question actually lives.

### Not measured, and each could change the answer

* **False accepts.** protosim cannot see them (above). The real receiver returns wrong bits on
  nearly every miss below the floor; every added candidate is one more CRC-16 trial per window.
* **The 61-bit compact `ControlFrame`.** Step 2 priced the 96-bit v4 lean block because it needs no
  wire change. The 61-bit format is 15% shorter again and is a wire change.
* **The walk's mirror cut**, which `c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md` found
  coupled to where control rides. Not combined with any arm here.
* **Anything on air.** Every number above is `sim` or `passband-sim`.


## Step 3 — the design on paper, 2026-09-26

Two pieces, gated separately. **(a) is ready for the gate. (b) is not**, and says what it is
missing.

### (a) Short control in the data's block family, and the receive rule that makes it audible

**Baseline copied.** Every incumbent keeps a separate, smaller control format: PACTOR's control
signals, VARA's ACK1/2/3, ARDOP's ACK/NAK frames, Mercury's dedicated control mode
(`prior_art_arq.md`, "What this changes in the turn protocol", item 1). Fractor's control has
ridden either the coherent anchor or a full data-sized frame.

**Improvement, backed by step 1.** The control frame here is not a new waveform. It is the fallback
family's own geometry at a shorter block and preamble. So it acquires and decodes exactly like the
data it acknowledges, and step 1 measured it holding rung 19's floor and **beating** the full
frame below it (13/24 against 3/24 at −14 dB, p = 0.005). Control is never the less robust half of
the exchange, which is what M7 asked of the anchor and what the anchor stopped delivering once six
rungs grew beneath it.

**The transmit rule.** While S2's fallback rung is in the k=972 family (19, 20, 21), every lean
control frame rides **rung 19's geometry, the 96-bit v4 lean block, an L48 preamble: a 4.16 s
key-down**. Lean control means every `_ANCHOR_TYPES` member except CONNECT and CONNECT_ACK. Those two
keep their existing routes, because establishment is not what a fade breaks. When no fallback is
armed, nothing changes: control goes to the anchor, or to the existing robust-control path in a
robust-established session. That last clause is what arm C lacked, and it is why C lost
`static-15-robust` 16/16 → 0/16.

One geometry for all three fallback rungs, not one per rung, because each geometry is another
receive candidate (see cost). Rung 19's is the one step 1 measured.

**The receive rule.** While `fade_listen_rungs` is armed, the receiver tries the (19, 96, L48)
candidate **first**, then falls through to its ordinary plan. It does not force `expect_control`,
because that flag also selects `rx_pass_plan` and would change which data rungs are tried. Without
this rule the transmit rule is inert: step 2's first run keyed 33 short frames and decoded none,
because 44 of 44 armed receives had `expect_control=False`.

**What the code change is.**
- `RungLink` gains a `preamble_len` override beside its existing `message_len`. Step 2 re-cut the
  preamble in-process instead.
- The robust-control routing, target, candidate list and `receive` take the two rules above.

There is no wire change. `rate_idx = 19` is already set by `_transmit_control_robust`, and a v4 lean
frame already fits 96 bits. The 61-bit compact `ControlFrame` stays available as a later, separate
wire change worth 15% more.

**Cost side.**
- **False accepts.** Below the floor the robust receiver returns wrong bits on nearly every
  window rather than nothing (step 1), so each armed window is one more CRC-16 trial:
  ≈ 2⁻¹⁶ ≈ 1.5e-5 per window. A random CRC-valid frame then carries a random 8-bit `session_id`,
  and `TurnSession.on_burst` drops a mismatch, which leaves ≈ 6e-8 per window reaching session
  state. This candidate is lean-only, so it cannot fire the CONNECT latch that
  `_receive_control_robust` documents as its one pre-session residual. **Both steps of that
  arithmetic are claims until F-a4 runs.**
- **Receive CPU.** One extra own-acquisition decode per armed window, ~0.1 s per the existing
  candidate docstring. It runs only on windows that decode nothing, which are the only ones that
  arm it.
- **What it forecloses.** Nothing on the wire. It does make rung 19's geometry load-bearing for
  control across the whole family, so a later change to rung 19 re-opens this gate.

**What it does not do.** Anything below about −13 dB, where rung 19 cannot be heard at all. That
is (b).

**Relative to shipped, (a) wins the fades it can carry and costs time on the shallow ones.**
Every non-fade arm is unchanged, `fade+6-to--6@10s` goes 402 → 168 s of keyed airtime, and
`fade+6-to--13@10s` goes 0/16 → 14/16 **during** the fade. *Corrected at implementation:* this
line originally read "no downside in the matrix", which step 2's own table did not support. On
the shallow fade arms the 4.16 s short frame replaces a 1.99 s anchor frame that was still being
heard: `fade+6-to-0@8s` goes 72 → 96 s of air (143 → 209 s of session), `h6-static0` 98 → 102 s
of air (158 → 215 s of session), and `fade+6-to--18@10s` 317 → 389 s of air at the same 0/16. **Relative to the C1 cap-19
proposal (arm B) it gives up B's 14/16 at −18 dB**, which is why (b) exists.

**Falsifiers, written before the implementation runs:**
- **F-a1, the real code reproduces the patch.** The merged code, not the monkeypatch, must
  reproduce step 2's D1 in-band row within seed noise: `fade+6-to--6@10s` 16/16 at ≤ 200 s air,
  and `fade+6-to--13@10s` ≥ 12/16 delivered during the fade. If it does not, stop; the patch
  measured something the design does not describe.
- **F-a2, clean arms are byte-identical.** Every protosim arm where S2 never arms keys the same
  key-downs and airtime as shipped.
- **F-a3, no hijack.** `static-15-robust` stays 16/16.
- **F-a4, false accepts.** Noise-only audio, plus wrong-rung audio, through the armed receive path
  at ≥ 10⁴ windows, with zero frames reaching session state.
  `test_robust_scan_does_not_false_trigger_on_noise` is extended to the fourth candidate.
- **F-a5.** A green full suite, gated on the exit code.

### (b) Below the band: the give-up budget is counted in windows, and control length sets a window

*Continued 2026-09-27 in `prd_time_bounded_hold.md`: the hold below is designed, prototyped
DEFAULT OFF (`TurnConfig.fade_hold_s`), swept over T and both fade durations and a vanished peer,
and spot-checked on the real PHY. Arm B in the tables below is a property of the pre-(a) tree and
hashes identical to shipped on the merged tree.*

**Measured, this step** (`sim`, 6 seeds per arm, `fade+6-to--18@10s`; fade from 10 s to 612 s):

| arm | control key-down | what ends it | when |
|---|---|---|---|
| A shipped | 1.99 s (anchor) | initiator **gives up** | **366 s**, inside the fade |
| C short everywhere | 4.16 s | initiator **gives up** | **440 s**, inside the fade |
| B full-frame, cap 19 | 25.56 s | never gives up; recovers after the lift | done 1152–1479 s (4/6) |
| D1 short in band, rung 17/18 below | 4.16 / 27–46 s | never gives up; **stalls after the lift** | still at 899 of 946 B at the 2400 s horizon |

The C trace shows the mechanism directly. The two stations alternate short KEEPALIVEs on rung 19
at −18 dB every ~9.4 s, neither decodes, and the window budget runs out at 440 s. The 1086 s "end"
in the step-2 table was the responder sitting out a 644 s listen ceiling after its peer had
already gone. **So making control cheap shortens the session's wall-clock life by roughly the same
factor that it cuts airtime.** In band that is pure gain, because the short frame is heard. Below
the band, nothing is heard, and the same saving converts a survivable fade into a give-up. B and
D1 survive only because each of their windows lasts 25–46 s.

**A second, separate failure: D1 stalls after the lift.** From the lift to the horizon both of D1's
stations key rung 18 for data **and** control, 45.8 s a key-down, at +6 dB, while B climbs 18 → 19
within ~170 s. It is consistent with the C1 row's block-family finding: control keyed in the k=96
family stops the link recovering. It is **not diagnosed** and is recorded as its own defect
candidate, not folded into (b).

**Research.**
- ARDOP bounds the retry side by a **session timeout in seconds** (`prior_art_arq.md`, "The
  lost-final-ACK problem").
- Mercury's element 4 is a no-progress budget in **seconds**: `ARQ_NO_PROGRESS_TIMEOUT_S_DEFAULT
  = 180` since the last ACK that advanced the send window. Its per-frame retry count (10 slots)
  only drives rate decisions and is reset on exhaustion, and it keeps keying at its normal cadence
  throughout. ARDOP counts seconds too (120 s), and PACTOR's 70 fixed-length cycles come to about
  88 s. *Gap closed 2026-09-26*; detail in `prior_art_arq.md`, "What the give-up budget counts".
  **Every incumbent default would give up inside the scenario's 602 s fade**, so the incumbents
  settle the unit and the two-level structure, not the value.
- Mercury's element 3, the bounded reverse-loss hold, bounds a **mode pin** on an asymmetric link.
  It does not apply here, and step 2 was wrong to name it.

**Solution, on paper.** Denominate the in-fallback give-up in **seconds without progress**, not
windows, and spend those seconds quietly:
- Once S2 has armed and the window budget would expire, the session enters a **hold** instead of
  DONE.
- In the hold it keys one short control frame every **H** seconds and listens in between, with all
  robust rungs armed.
- Any decode leaves the hold. **T_hold** seconds after the last progress, it gives up.
- Control during and after the hold stays in the k=972 family (rule (a)), not rungs 17/18. That
  choice is what avoids D1's post-lift stall, if the block-family reading of that stall is right.

**Cost side.**
- **A dead peer now costs T_hold instead of ~7 windows.** At H = 60 s that is a ~7% duty cycle
  on a shared frequency for T_hold. The A8 gate exempts in-session traffic from listen-before-talk,
  but a hold keying into a peer that may be gone is closer to a retry than to a session. Whether
  hold keys go through `channel_busy` is an owner call.
- **No measured fade-duration distribution exists.** The scenario's 602 s fade is a construction.
  A T_hold picked to clear it would fit the simulator, which is the design lens's named failure
  mode. So T_hold is swept, not picked.

**Falsifiers:**
- **F-b1, not fitted.** On the −18 dB arm at fade durations of 300, 600 and 1200 s, (a) + hold
  must complete at least as often as B at less keyed airtime. A win only at 600 s is a fit.
- **F-b2, it ends.** A peer-vanishes-permanently arm must end within T_hold plus one window, with
  no liveness violation. D2 hung one seed in 16 (`liveness@2`), and a hold is exactly the shape of
  change that turns loss into a hang.
- **F-b3, clean arms.** Every arm where S2 never arms is byte-identical to shipped.
- **F-b4, recovery.** Time from lift to first delivery is at most B's. The D1 stall must not
  reappear.

**Corrected by the instruments, same day** (`docs/bench_results/below_band_hold_instruments_2026-09-26.md`,
`sim`, 16 seeds). The table above is right about A and C, which do give up inside the fade. The
story it tells about B and D1 is incomplete:
- **D1 does not survive by slowness.** Rungs 17/18 are heard at −18 dB, so its data keeps
  resetting the retry count and it never approaches the budget. "Below the band, nothing is
  heard" is false for 17/18; the cost there is one wire byte per 96-bit frame.
- **B at 600 s is the fit F-b1 warns about.** Once nothing is heard it gives up at a median
  1054 s, so at a 1200 s fade it is 0/16. At a 300 s fade **shipped beats every arm** (16/16 at
  374 s of air), so a hold must be priced against shipped as well as against B.
- **D1's post-lift stall is the S2 peer mirror latching both ends onto rung 18**, not a re-cut
  waiting on `_ack_synced`. Each end mirrors the other's last frame, so every decode re-arms the
  latch even after both silence walks have cleared. Releasing the mirror after the lift, as a
  diagnostic counterfactual only, takes D1 from 9, 0 and 0 of 16 to 16/16 at all three fade
  durations. B carries the same latch on rung 19, and it is harmless there only because a
  972-bit block carries what remains.
- **D2's hang, and every liveness failure in the new tables, is a lone responder on a 644 s
  listen ceiling.** It keys once per ceiling after its initiator has gone. The ceiling is
  1.75 × (8 × 45.804 + 1.5) s: the frame count of the last coherent burst, priced at rung 18's
  frame, though every robust rung carries one frame per burst. Capping that count at 1 while a
  fallback is armed clears all 17 failures with completion unchanged, and the responder still
  ends 15–24 min after its initiator.
- **F-b2's "T_hold plus one window" has to name the window**, and today the responder's is 644 s.

**What this means for (a) as implemented.** Its trigger is "a fallback is armed", and the mirror
latch keeps a fallback armed after recovery. So the latch plausibly explains part of the
shallow-fade cost recorded in step 4: short control, and data on the fallback rung, persisting
after the channel is back. This is not yet measured on the implemented code.

**Not gate-ready.** The Mercury unit is now closed (seconds, above). The two new protosim arms,
peer-vanishes and the fade-duration sweep, still stand before it. Those are instruments, not design, so they need
no gate to build.

### The gate, restated

**OWNER GATE TAKEN 2026-09-26: (a) GO, implement against F-a1…F-a5. (b) proceed with its
instruments and research** (the Mercury budget unit; peer-vanishes and fade-duration protosim
arms; the D1 post-lift stall), which are ungated by the instrument exception. The design of (b)
itself still returns to the owner before any code.


- **(a): recommend take.** Implement against F-a1…F-a5. It is a strict improvement on shipped in
  every arm measured, and it needs no wire change.
- **(b): not yet.** Build its two protosim arms and close the Mercury gap first.
- **Until (b) lands, below the band the choice is between three things:**
  - shipped anchor control: 0/16 at −18 dB;
  - B's full-frame control below the band, which is D2: 14/16, but it hung 1 seed in 16,
    undiagnosed;
  - the hold, unbuilt.

  (a) does not force that choice, because (a) alone leaves −18 dB exactly where shipped leaves it.


## Step 4 — implemented, 2026-09-26

**Code:** `RungLink(preamble_len=)`; in `arq/link.py`, `robust_ctl_preamble` (read by both the
link and `arq.protosim`, so the model charges what the radio keys), `_short_control_tx`,
`_short_control_for`, `_short_control_rx` and `_receive_short_control`; `short_control_txs`/
`short_control_rxs` counters in the station's telemetry; register row `short_control_frame`
(`required`). Tests: `arq/tests/test_short_control_frame.py`.

**One deviation from the gated wording, forced by F-a1.** The rule as gated was "while the
fallback is in rung 19's block family (19/20/21)". Implemented that way, F-a1 failed:
`fade+6-to--13@10s` went **12/16 with two liveness violations** (seeds 0 and 13), against the
design's measured 14/16 clean. The trace of seed 0:
- The silent end is usually the responder, and its **own** walk runs 20 → 21 → 19 → **16** → 17 → 18.
- Meanwhile the data it answers stays on rung 19. `fade_fallback_rung` is the deeper of its own
  walk and the mirror, and the mirror was `None` throughout, because the responder never heard
  that data.
- At 16 the family rule sent its control back to the anchor, which is inaudible at −13 dB, and
  the initiator gave up at 422 s.
- Each rung change credited the responder 4 windows, on 644 s listen ceilings, so it outlived the
  900 s liveness bound: piece (b)'s mechanism, surfacing here.

The family is a property of the data in flight, and the silent end's own walk does not describe
it. The implemented rule is therefore: **short control while S2 has armed any fallback, unless a
robust-session route already carries control.** The precedence is what arm C lacked, and it keeps
`static-15-robust` whole. Measured with the real code, `sim`, 16 seeds:

| scenario | before (a) | family rule | **as implemented** |
|---|---|---|---|
| static, drift, `static+12-loss0.2` | all 16/16 | identical | **identical** key-downs and airtime |
| `static-15-robust` | 16/16 | 16/16 | **16/16** (F-a3) |
| `fade+6-to--6@10s` | 16/16, 402 s air | 16/16, 168 s | **16/16, 168 s** (F-a1) |
| `fade+6-to--13@10s` | 0/16 | 12/16, liveness@0, @13 | **14/16, 14 during the fade, 347 s, clean** (F-a1) |
| `fade+6-to--18@10s` | 0/16, 317 s | 0/16, 337 s | 0/16, 389 s, clean |
| `fade+6-to-0@8s` | 16/16, 72 s | 16/16, 96 s | 16/16, **96 s** |
| `h6-static0` | 16/16, 158 s session | 16/16, 215 s | 16/16, **215 s** session |

Zero invariant violations anywhere. **For the owner's review** (it changes the rule's wording,
not its intent or its measured numbers): the trigger is "armed", not "in family". A station
whose own data has walked to 16/17/18 therefore keys control on rung 19's k=972 geometry, which
is the C1 block-family concern. It is not observed to cost anything in this matrix, and it is
untested on a scenario built to provoke it.

**F-a4 passed** (`scripts/run_short_control_false_accept.py`, `sim`, AWGN at 4 kHz, the armed
short candidate alone). The positive control, real short frames at +10 dB, decodes 100/100, so
the zeros measure the decoder and not a broken harness:

| decoy | windows | CRC-valid | session-id hit | 95% upper, CRC-valid |
|---|---|---|---|---|
| noise | 10 000 | 0 | 0 | 3.0e-4 |
| full rung-19 DATA frame (same waveform, L192, k=972) | 1 000 | 0 | 0 | 3.0e-3 |
| rung 20 / 21 DATA | 1 000 each | 0 | 0 | 3.0e-3 |
| rung 17 lean control, rung 18 CONNECT | 1 000 each | 0 | 0 | 3.0e-3 |

Decoys were swept −14…+10 dB. The analytic rate, ~1.5e-5 per window before the 8-bit session-id
filter, is below what 10⁴ windows can resolve. The measurement rules out a systematic false
trigger; it does not measure the analytic floor.

**F-a5:** see below.


## Owner gates 2026-09-26 (evening), from the (b) instruments

1. **The recovery ceiling prices bursts, not frames — taken as a defect fix.** `_listen_for`
   multiplied the frame count of the last burst heard (coherent, up to 8) by the per-frame airtime
   of the slowest rung S2 might jump to (rung 18, 45.8 s), which describes no possible
   transmission: robust rungs carry one frame per burst. That gave a responder ceiling of 644 s,
   behind all 17 liveness failures in the instrument tables. Fix: each candidate rung is priced as
   `min(frames heard, that rung's burst capacity) × its frame airtime`, and the ceiling is the
   longest. It fixes the class, not the case, so any future widening clause gets the right count.
2. **The S2 peer mirror releases once the peer demonstrably hears us — BUILD AND MEASURE, returns
   to the owner before merge.** The mirror has no exit today, so after a fade both ends mirror each
   other onto rung 18 indefinitely. Rule: the mirror stands in for a peer report that cannot be
   trusted while the peer is deaf, and forward session progress is the evidence the report is
   trustworthy again. Falsifiers:
   - `fade+6-to--13@10s` stays **14/16 delivered during the fade** (early release mid-fade would
     break this);
   - D1 approaches the lift-oracle's 16/16 at 300, 600 and 1200 s;
   - the non-fade arms stay byte-identical;
   - the shallow-fade cost (a) pays falls, or the latch was not its cause.


### Mirror release measured, 2026-09-26 — FALSIFIED as built; not merged

Built in a scratch worktree on top of (a) plus the ceiling fix and the instruments, then run
through the protosim matrix and both instrument families (`sim`, 16 seeds, arm A, paired with
the same tree without the release). The first build never fired: ACKs retire queue entries in
`advance`, not `ingest`, so the snapshot bracketed the wrong step. It was rebuilt on a direct
`chunks_acked` counter and then fired 1–2 times per session. Results:

| scenario | without release | with release |
|---|---|---|
| `fade+6-to--6@10s` | 16/16, 168 s air, 292 s session | **6/16**, 172 s, 1241 s |
| `fade+6-to--13@10s` | 14/16, **14 during** | **5/16, 3 during** |
| −13 dB then peer vanishes at 300 s | 10/16 | **0/16** |
| −18 dB for 300 s | 16/16, 536 s air, lift→first byte 49 s | 16/16, **382 s**, 43 s |
| `h6-static0` | 215 s session, 102 s air | **142 s**, 85 s |
| `fade+6-to-0@8s` | 209 s session | **167 s** |
| static, drift, `static-15-robust` | — | unchanged except robust-only 3121 → 3231 s |

**The pre-written falsifier fired** ("`fade+6-to--13@10s` stays 14/16 during the fade"): the
release comes too early. Inside a fade the peer acknowledges data on the fallback rung, the
sender releases, its rate returns to the report-driven rung, and that rung does not survive the
fade. The hypothesis in the design ("a peer that hears us writes an honest report, so the report
picks the right deep rung") is therefore **false in this simulator**. An acknowledgement proves
the peer heard us on the rung we used, not that the report's rung is safe.

What survives: releasing **after recovery** is worth up to a third off the shallow and
short-fade arms (session time 215 → 142 s, air 536 → 382 s). The lift oracle showed the same. A
correct exit needs evidence that the **channel** has recovered, not merely that the link works on
the fallback rung. Back to the owner. The release is not merged; the worktree branch is
`tmp/mirror-on`.
