# Bench plan — the ACK path on two radios, 2026-09-24 morning

**Written 2026-09-23 overnight.** What is worth two radios, given what the night measured.

## What NOT to test, and why

**The acknowledgement-state clear.** Closed negative overnight
([`chase_ack_clear_2026-09-23.md`](../bench_results/chase_ack_clear_2026-09-23.md)): narrowing
it produces 25 more combines and **zero** more delivered bytes, and removing it entirely is
significantly worse. Nothing about eviction policy is the binding constraint. Do not spend
radio time on it.

**The coherent cheap-ACK** (`modem/control_link.py`). Parked, ~10 dB short, and its
`ControlFrame` has diverged from frame v4. It is also the incumbents' fix for a constraint we
do not share — coherent rungs already amortise the ACK up to **64:1** through bursting.

## What IS worth two radios: the robust control path

`arq/link.py` carries a full small-control-block path that has **never been exercised on two
real radios at the SNRs it exists for**:

```
_ROBUST_CONNECT_BITS = 232   CONNECT / CONNECT_ACK          rung 18 (b25 R3)
_ROBUST_LEAN_BITS    =  96   ACK / NAK / DISCONNECT / KEEPALIVE
                             rung 17 (b50 R3), rung 18 below −17
```

This is both halves of the prior art's answer — a smaller control format *and* a more robust
rung — and it is structurally what Mercury's DATAC16 does. `robust_establishment` is `required`
and green in the reachability register, but **green means "called", never "works"**, and the
station's own flag help says *"Opt-in until proven on real hardware."* That is this test.

## The trap that would cost the morning — and the guard that catches it

**`--robust-establish` alone is INERT.** The anchor runs at 48 kHz and the crawl rungs at
4 kHz, so the station's default ladder filter drops rungs 16–19 entirely:

```
default station ladder            [8, 7, 6, 5, 4, 3, 2, 1, 0]      <- no rung 18
with --allow-cross-fs             [8, 7, 6, 5, 4, 3, 2, 1, 0, 19, 16, 17, 18]
```

`_robust_control_available` requires rung 18 on the ladder, so without `--allow-cross-fs` there
is no path to fall back to. **The station already prints a loud warning** (`station_v0_03.py`,
*"--robust-establish is INERT on this ladder"*) — someone hit this before and guarded it. Read
stderr on startup and confirm the warning is **absent** before keying anything.

**Both ends must set both flags.** `robust_control` is a negotiated capability.

## Run it

```sh
# BOTH stations
--robust-establish --allow-cross-fs
```

1. **Confirm the capability is live.** Start both; check stderr carries no INERT warning, and
   that `robust_control_available` is true on both.
2. **Open a session above the trigger** (healthy path, > −5 dB@4k). Control should stay
   coherent — M7 preserved. This is the control arm: if robust control engages here, the
   trigger is wrong.
3. **Attenuate below −5 dB@4k** and open a session. `COHERENT_CONTROL_FLOOR_DB = −5.0` is the
   trigger; the CONNECT should fall back to rung 18 at 232 bits and the ACK/DISCONNECT to the
   96-bit lean block.
4. **Record `robust_control_txs`** — the instrument counting control key-downs routed robustly.
   Zero means it never engaged whatever the log says.

## Budget the time before starting

The deep CONNECT is **~94.8 s of key-down** (`station_v0_03.py` sizes the cold-start listen
window from it). A single failed establishment attempt is therefore a minute and a half, not a
few seconds. Plan the attenuator steps accordingly and do not interpret one miss as a failure.

## Pre-declared prediction, measured in sim overnight

`scripts/run_station_sim.py` gained `--robust-establish` (it could not advertise the capability
before, so it had never exercised this path). Two-station sessions, 60 B payload, 0.3 Hz,
8 Hz CFO, seed 1, `max_keydowns=12` — **`robust` means `--robust-establish --allow-cross-fs`
together**, since either alone is inert:

*The prediction is from `run_station_sim`, not from the station — so the first thing checked was
whether they agree.* `scripts/tests/test_run_station_sim_mirror.py` already pinned the ladder;
it now also pins **`robust_control_available`** across both flags, including the inert corner
(`--robust-establish` without `--allow-cross-fs` → False on **both**). 9 passed. **The numbers
below therefore describe what the station will do, not just what the harness does.**

**8 seeds per point**, bit-exact sessions out of 8:

| SNR@4k | −2 | −4 | **−6** | **−8** | **−10** | −11 | −12 |
|---|---|---|---|---|---|---|---|
| without | 8/8 | 8/8 | **0/8** | **0/8** | **0/8** | 0/8 | 0/8 |
| **with robust control** | 8/8 | 8/8 | **8/8** | **8/8** | **8/8** | 0/8 | 0/8 |

**No partial region at either edge.** From −6 to −10 robust control turns *total failure* into
*total success* — 0/8 to 8/8, three points, eight seeds each. Above −4 it is unnecessary; at
−11 it stops entirely.

**The claim to confirm on the radios: robust control converts total failure into bit-exact
delivery from −6 to −10 dB@4k.** That is the whole case for the feature and it has never been
seen on hardware.

**Where it stops, and this changes what to attenuate to.** Extending the sweep with 3 seeds
per point:

| SNR@4k | −6 | −8 | −10 | −12 | −14 | −16 | −18 | −20 | −22 |
|---|---|---|---|---|---|---|---|---|---|
| bit-exact | **3/3** | **3/3** | **3/3** | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 |

**The lower cliff lands exactly on rung 19's declared floor of −11.0**, which is the strongest
evidence for the diagnosis below: the session reaches exactly as deep as rung 19 and not one dB
further, so rungs 17 and 18 — declared −17.0 and −20.0, and both on the ladder — are
contributing nothing to DATA.

**A hard cliff between −10 and −12 dB@4k.** The `--robust-establish` help says rung 18 is
*"proven −17/−20 dB@4k in sim"*, and that is true of the **CONNECT frame** — it is not true of
a **session**, which also has to carry DATA and close. **Aim the attenuator at −6 to −10 dB@4k.
Do not set up at −17 expecting success; nothing in this sim delivers there.**

**And it is not obviously a rung-availability limit, which makes it worth a look.** With
`--allow-cross-fs` the session ladder is `[8, 7, 6, 5, 4, 3, 2, 1, 0, 19, 16, 17, 18]`, and
rungs 17 and 18 declare **−17.0** and **−20.0**. Both are on the ladder, both are under the
64 s robust airtime cap, and the failing sessions stop at 11 key-downs against a cap of 14 —
so they are not running out of attempts either. Something is stopping the session descending
to the rungs that should carry it. **Diagnosed far enough to hand over.** The rungs a session actually uses, seed 1:

```
-10.0  bit_exact=True   60/60   rungs_used=[8, 8, 8, 18, 18, 19, 19, 17, 17]   rescues=1
-12.0  bit_exact=False   0/60   rungs_used=[8, 8, 8, 18, 18, 8, 17, 17, 17, 17, 17]  rescues=5
```

At −10 the session descends to **rung 19** and delivers everything. At −12 rung 19 is gone —
its floor is **−11.0**, so it is correctly excluded — and the session is left with rungs 17 and
18. It then spends five key-downs on rung 17 and delivers **zero**, while being pulled back to
rung 8 (floor **+0.0**, i.e. 12 dB above the path) five times by the anchor rescue.

**And pinning the ladder says why:**

```
rungs=[17]  ->  ValueError: frame (136 bits) exceeds PHY block (96 bits)
rungs=[18]  ->  ValueError: frame (136 bits) exceeds PHY block (96 bits)
```

**Hypothesis, stated as one: below rung 19's floor there may be no rung that can carry a DATA
frame at all.** Rungs 16/17/18 carry a **96-bit** block; the session's frame here is 136 bits.
If that holds, the robust control path can *open* a session deeper than the session can *carry
data* — which is exactly the −10/−12 cliff, and it is a ladder property, not a control-plane
one.

**Caveat, because it changes who should act:** the pinned-ladder `ValueError` may be an
artefact of a single-rung configuration that nothing supports (no anchor, no control routing).
The **full-ladder 0/60 at −12 is the solid observation**; the pin is a clue, not a proof.
**Open question, and it belongs with whoever owns rate control and the ladder — the other
stream — not with this bench.** This branch has not touched either.

**And the cost to confirm with it, which is not in any doc:** advertising the capability costs
**5× the airtime on a healthy path** (−4 dB: 11.9 s → 59.1 s), because
`robust_control_available` switches `cold_start_frame_airtime_s` to the worst frame *any* rung
can key — the ~94.8 s deep CONNECT — which widens every cold-start listen window. So this is
**not a flag to leave on by default**: it is for a path expected to be deep. If the bench
reproduces that ratio, that belongs in the flag's help text.

**A third observation, and it exonerates the feature:** `clean_close` is **False in every row,
with and without robust control, at every SNR including −4 dB where the coherent path works
fine.** The teardown gap is universal and pre-existing, not something robust control causes.
Do not spend bench time attributing it to this path.

## What a pass looks like

* No INERT warning, `robust_control_available` true at both ends.
* Above the trigger: control stays coherent, `robust_control_txs == 0`.
* Below the trigger: CONNECT completes on rung 18, ACK/DISCONNECT on the lean 96-bit block,
  `robust_control_txs > 0`, and the session closes cleanly.
* **The failure mode to watch for is the one already on the books:** `rx_rungs` dropping anchor
  control — after two rate reports the responder could not hear the anchor's DISCONNECT, proven
  on air, offline replay decodes it. If the close hangs, capture the audio; that is the same
  defect, not a new one.

## If there is time left

**Wire `fec.harq.IRReceiver`** is the night's other recommendation and it is *not* a bench item
yet — it is built, tested and `parked`, and it needs the codeword-identity work first. But the
measurement behind it is worth knowing at the bench:
[`shortfall_distribution_2026-09-23.md`](../bench_results/shortfall_distribution_2026-09-23.md)
— a failed frame is short by a median of **2.5% (AWGN) to 9.3% (fading)** of a frame, where ARQ
resends 100%. If a bench session produces failed-frame captures, keep them: they are the corpus
that would let the same measurement run on real-radio LLRs instead of simulated ones.
