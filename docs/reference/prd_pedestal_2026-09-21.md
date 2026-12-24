# PRD — the pedestal: where the 3.8× actually goes, and what to do about it

**Status: measured; all four gated 2026-09-22 (§8). D1 is measured and SHIPPED — the
`CostModel` default now charges the keying bracket
(`docs/bench_results/d1_bracket_repricing_2026-09-22.md`). D2/D3 need the radio. D4 is CLOSED —
its prior measurement was run 2026-09-22 and the change buys nothing
(`docs/bench_results/d4_chase_burst_shape_2026-09-22.md`).**
Date 2026-09-21 · Instrument `arq/pedestal_audit.py` (`python -m arq.pedestal_audit`) ·
Tests `arq/tests/test_pedestal_audit.py` · Evidence class `sim` throughout
(state-machine airtime accounting cross-asserted against emitted samples; **no channel and
no decoder is in the loop**, see §6 Threats).

CLAUDE.md's master plan, item 2: delivered throughput is 1886 bps @ +22 dB = 0.61 bps/Hz
against PACTOR-4's 2.30, while the PHY gap net-vs-net is only ~22 %. This PRD prices the
pedestal that holds the difference, fixes the one item that is a defect, and designs the
three that are not.

---

## 1. What was measured, and with what

`arq/pedestal_audit.py` cuts a key-down's airtime into six disjoint slices that sum to the
channel occupancy the modulator actually produces:

```
payload | header_crc | pad | preamble | silence | turnaround
```

Only `payload` carries user bytes. Geometry is read off `arq.phy.RungLink` — the object the
station keys through — never off `arq.airtime.CostModel`, because a gap *in* CostModel is one
of the things being looked for. `test_pedestal_audit.py` asserts the geometry against
`transmit_burst(...).size / fs` at rungs 0/4/8 and bursts 1/4/16, exactly.

Two views, both with their operating points attached:

* **Steady-state turn** — one DATA burst, the peer's one-frame KEEPALIVE acknowledgement at
  the same rung, two turnarounds. Closed-form; no session, no handshake.
* **Session audit** — a real `TurnSession` pair driven to completion with an independent
  Bernoulli frame-loss mask, recording every key-down the protocol built. The recorded
  key-downs are then re-priced under one changed assumption at a time, so each delta *is*
  that assumption's price with nothing else moving.

The corpus is incompressible printable ASCII. A repeated-template payload once read
24 kbps in this repo; the audit must show the pedestal, not the compressor.

### 1.1 The emitted geometry

> **Measured at 2400 Bd (2026-09-21) and left as measured.** Every figure in this table and
> in §1.2–§1.4 is at the retired symbol rate — the 0.10667 s preamble is the giveaway; it is
> 0.12800 s at the shipped 2000 Bd. The **uncharged/key-down column is 0.41000 s today**,
> not 0.40833: the RRC runout is `2*span*sps/fs` and sps went 20 → 24 with the narrowing.
> `arq.airtime.KEYDOWN_BRACKET_S` derives it and is the only place it is stated
> (`docs/bench_results/d1_bracket_repricing_2026-09-22.md`). Every *ratio* below survives the
> narrowing; the absolute seconds do not.

| rung | name | k | preamble | block period | keying silence | RRC runout | uncharged/key-down |
|---|---|---|---|---|---|---|---|
| 0 | turbo-good-16qam-r34-5554bps | 1458 | 0.10667 | 0.26250 | 0.400 | 0.00833 | **0.40833** |
| 1 | turbo-good-16qam-r35-4344bps | 972 | 0.10667 | 0.22375 | 0.400 | 0.00833 | **0.40833** |
| 4 | turbo-good-qpsk-1984bps | 972 | 0.10667 | 0.49000 | 0.400 | 0.00833 | **0.40833** |
| 8 | turbo-bpsk-803bps | 972 | 0.10667 | 1.21000 | 0.400 | 0.00833 | **0.40833** |

Seconds. The last column is what `RungLink.transmit_burst` puts on the channel and
`CostModel.burst_s` charges nothing for — a fixed structure, therefore identical on every
coherent rung and independent of burst length.

### 1.2 The steady-state turn

Delivered bps and component shares, one DATA burst + one KEEPALIVE ack + two 0.5 s
turnarounds:

| rung | burst | cycle s | delivered bps | payload | hdr+CRC | pad | preamble | silence | turnaround |
|---|---|---|---|---|---|---|---|---|---|
| 0 | 1 | 2.555 | 536 | 9.7 % | 1.2 % | 9.7 % | 9.0 % | 31.3 % | 39.1 % |
| 0 | 4 | 3.343 | 1640 | 29.5 % | 2.4 % | 7.4 % | 6.9 % | 23.9 % | 29.9 % |
| 0 | 16 | 6.493 | 3376 | 60.8 % | 4.1 % | 3.8 % | 3.5 % | 12.3 % | 15.4 % |
| 0 | 32 | 10.693 | 4100 | 73.8 % | 4.9 % | 2.3 % | 2.2 % | 7.5 % | 9.4 % |
| 8 | 1 | 4.450 | 199 | 24.7 % | 4.9 % | 24.7 % | 5.2 % | 18.0 % | 22.5 % |
| 8 | 16 | 22.600 | 626 | 77.9 % | 8.2 % | 4.9 % | 1.0 % | 3.5 % | 4.4 % |

The whole table (rungs 0/1/4/8 × bursts 1/4/8/16/32) is in the instrument's own output.

### 1.3 Sessions, and what each assumption costs

Rung 0, control anchored at rung 8 (M7), seed 3, all delivered bit-exact with a clean close.
Percentages are against the same session as built.

| assumption changed | 3.6 kB, FER 0 | 3.6 kB, FER 0.10 | 20 kB, FER 0 | 20 kB, FER 0.10 |
|---|---|---|---|---|
| **as built** | **1868 bps** | **1110 bps** | **3902 bps** | **1961 bps** |
| no keying silence | +18.4 % | +18.2 % | +10.8 % | +10.3 % |
| no turnaround (the `RESULTS.md` convention) | +19.4 % | +21.0 % | +12.3 % | +12.4 % |
| acquisition per frame instead of per key-down | −10.5 % | −12.3 % | −19.8 % | −20.3 % |
| compact control waveform | +43.1 % | +29.7 % | +13.8 % | +12.2 % |
| compact control **and** no silence on it | +84.1 % | +62.1 % | +28.1 % | +25.3 % |

### 1.4 The case that matters most: a real ham message

`RESULTS.md`'s own realistic corpus is a **539 B** message. Rung 0, FER 0, clean close, six
key-downs — four of them anchored control:

| | |
|---|---|
| delivered | **375.6 bps** — 6.8 % of rung 0's 5554 bps coded raw |
| airtime | 11.48 s for 539 B |
| payload share | **5.9 %**; pad 41.0 %, silence 20.9 %, turnaround 21.8 %, preamble 6.0 %, header 4.4 % |
| no keying silence | +26.4 % |
| compact control waveform | **+67.9 %** |
| compact control, no silence on it | **+158.8 %** |
| acquisition per frame instead of per key-down | −1.8 % |

At this size the transfer is one 4-frame DATA burst inside a five-key-down ceremony, so
**94.1 % of the air is pedestal** and the acquisition counterfactual is nearly free — the
opposite end of the parameter space from the 20 kB row, and the reason neither may be quoted
without its payload size.

---

## 2. Verdict on each of the four suspected costs

### C1 — "the ACK costs 100 % of a data frame". True, and it is the largest lever — but **not for the reason stated**

The framing is right: `arq/frame.py`'s `to_bits` zero-pads every frame to `k`, so an
acknowledgement occupies a full block against the prior art's 1–16 % (`prior_art_arq.md`).
The *pricing* is what the naive reading gets wrong. A key-down is not only its block. At
rung 0 the acknowledgement's block is 0.2625 s while its keying silence, preamble, RRC
runout and turnaround are **1.015 s together** — so shrinking only the block, which is exactly what a
compact control frame on the existing waveform does, moves a rung-0 / burst-16 cycle by
**+2.7 %**. At rung 8, where the block is 1.21 s, the same substitution is worth +16.1 % at
burst 4 and +5.2 % at burst 16.

Where it *is* large is the **handshake**, because `AdaptiveLink.transmit` routes an
all-anchor-class burst (CONNECT / CONNECT_ACK / ACK / DISCONNECT) to the anchor rung, M7's
deliberate robustness choice. Four to seven anchored key-downs per session, each a 1.725 s
rung-8 key-down carrying 88 bits of header and ~1.1 s of pure padding. On a 3.6 kB transfer
that is **+43.1 %** available from the control waveform alone, falling to +13.8 % at 20 kB as
the handshake amortises — and it is **+67.9 % on the 539 B message of §1.4**. This is a
short-transfer problem, and short transfers are what an amateur HF link mostly carries.

Note the composition: **compact control plus dropping its keying silence is +84.1 %** at
3.6 kB, against +43.1 % for the block alone. The bracket is more than half of the prize.

The `pad` component *is* this anomaly, measured directly: 11.7–43.3 % of a rung-0 session
across 200 B–20 kB and FER 0–0.10, and **95–99 % of it sits inside control key-downs** (4.65 s
of 4.86 s at 3.6 kB / FER 0; 5.14 s of 5.34 s at 20 kB). Padding on DATA frames — the last
partial chunk of a transfer — is 0.10–0.42 s throughout. Nothing here is a framing-efficiency
problem; it is entirely the fixed block size under a 88-bit control frame.

### C2 — "a Schmidl-Cox acquisition per key-down". **Not a real cost. Already amortised, and the accounting is honest**

Settled against the emitter, not against a document. `n * transmit_burst(1) −
transmit_burst(n)` equals exactly `(n−1) × (preamble + silence + runout)` at rungs 0/4/8 and
n = 2/8/16 — one acquisition per key-down, as designed and as the Stage-1 bench measured
(55/55 frames, one acquisition per key-down). `CostModel.burst_s` charges one preamble per
burst and that matches. The counterfactual prices what bursting is worth: −10.5 % to
−20.3 % delivered if it were per-frame.

The preamble's own share of a real session is 2.7–6.2 % at rung 0 across 200 B–20 kB and
FER 0–0.10. **Acquisition is not where the 3.8× lives.** Close this one.

Checked where it could fail, not only where it succeeds: the adaptive burst sizer shrinks the
burst as the peer's Doppler rises, so the audit swept it (rung 0, 3.6 kB, FER 0, seed 3).

| peer Doppler | DATA burst sizes built | delivered bps | preamble share |
|---|---|---|---|
| 0.1–0.5 Hz | [18] | 1868 | 4.5 % |
| 1.0 Hz | [15, 3] | 1626 | 5.2 % |
| 2.0 Hz | [8, 8, 2] | 1440 | 5.7 % |
| 5.0 Hz | [3, 3, 3, 3, 3, 3] | 1071 | 6.8 % |

Acquisition never gets above 6.8 % even when the burst collapses to three frames, so the
verdict survives the whole range. Residual worth noting rather than chasing: acquisition is
9.0 % of a rung-0 **burst-1** cycle, so it only matters where bursts are forced to one frame —
the floor and crawl families, where the preamble is inside the frame anyway.

**F3, which fell out of that sweep: the burst-size collapse costs 43 % on its own.** With no
extra frame errors modelled at all, delivered falls 1868 → 1071 bps between 0.1 Hz and 5 Hz
purely because the sizer keys six 3-frame bursts instead of one 18-frame burst — six
turnarounds, six brackets, six preambles. CLAUDE.md records that **49 % of daylight
channel-time sits above 0.5 Hz**, where the 1.0 and 2.0 Hz rows live. Whether the sizer is
right to collapse is a rate-control question and is out of this workstream (the burst is sized
to ~coherence time deliberately); that it is *expensive* is now priced.

### C3 — "keying silence nobody charges". **True. This is the defect, and it is now fixed as an instrument** (§3)

`RungLink._bracket` prepends 0.3 s and appends 0.1 s to every coherent key-down, and the RRC
flush adds 0.00833 s. `CostModel` charged **none** of it. Measured price, stated with its
operating point every time:

* **52.5 %** of a single-frame rung-0 key-down; 55.3 % at rung 1 (the review's "54 %"
  reproduces here); 8.7 % at rung 0 / burst 16.
* +18.4 % delivered bps on a 3.6 kB rung-0 session, +10.8 % at 20 kB, if removed.
* Every goodput figure computed through `CostModel` was optimistic by the bracket per
  key-down — 0.40833 s at the 2400 Bd this was measured at, **0.41000 s at the shipped
  2000 Bd**. Closed by the D1 gate, 2026-09-22 (§8).

Why this survived `test_cost_model_burst_structure_matches_what_the_phy_transmits`: that test
compares `CostModel` against `modem.otalink.OTALink`, which emits **no brackets**. The
brackets live one layer up, in `arq.phy.RungLink`, which is what the station actually keys
through. The test was pointed at the wrong emitter — the same drift class it was written to
prevent, one layer out. **Re-pointed at `RungLink` on 2026-09-22** with the D1 flip, so the
guard now compares the model against the layer that emits the bracket.

A second, much smaller discrepancy fell out and is now pinned rather than hidden:
`block_s = k / info_bps` idealises a block to a fractional symbol count while the modulator
emits whole symbols. Under **1e-5 s per frame** at every audited rung, and it runs both ways.

### C4 — "repeats are never bit-identical, so Chase is fed but inert". **Largely false as of M8. CLAUDE.md is stale, and the true residual is a different field**

M8 (built 2026-08-28) caches DATA frames by absolute chunk index and replays them verbatim,
so `snr_q`, `doppler_q`, `ack_seq` and the SACK bitmap are already frozen on a repeat. Swept
— 12 seeds × FER {0.05, 0.10, 0.25, 0.40}, 3.6 kB, rungs 0 and 8:

| rung | FER | repeats | bit-identical | fraction | fields that moved on the rest |
|---|---|---|---|---|---|
| 0 | 0.05 | 53 | 18 | 34.0 % | `burst_len` in every one; `more_queued` in most |
| 0 | 0.10 | 90 | 36 | 40.0 % | same |
| 0 | 0.25 | 343 | 272 | 79.3 % | same |
| 0 | 0.40 | 564 | 474 | 84.0 % | same |
| 8 | 0.05 | 56 | 50 | 89.3 % | `burst_len`, `end_of_turn` |
| 8 | 0.25 | 462 | 434 | 93.9 % | same |
| 8 | 0.40 | 756 | 714 | 94.4 % | same |

**`snr_q`, `doppler_q`, `ack_seq`, `seq`, `session_id` and `rate_idx` never moved once** —
asserted in a test, not observed in passing (`test_repeats_are_bit_identical_except_for_the_burst_shape_fields`).

The remaining breaker is **`burst_len`**, the per-frame announced burst count added by frame
v4 §2.4 *after* M8 was built. `_build_burst`'s cache guard requires
`cached.burst_len == announced`, and a retry burst is almost always a different size than the
burst the frame first flew in, so the cache misses and the frame is rebuilt. `more_queued`
and `end_of_turn` move for the same reason — the retry burst has a different shape.

So C4 is **not a live cost at rung 8** (89–94 % combinable) and is a real but partial cost at
rung 0 in the low-FER regime (34–40 % combinable at FER 0.05–0.10). Two caveats before
anyone spends on it: (i) Chase's measured win is the deep-SNR single-frame / total-loss regime
(0/24 solo vs 5/6 combined at −5/−6 dB@4k), which is exactly the regime where bursts are
short and `burst_len` is stable, and (ii) this audit has **no decoder in it**, so it prices the
*precondition*, never the delivery.

**Measured 2026-09-22, and the precondition is a long way from sufficient.** Applying the
receiver's own eviction rules — the `(rung, slot)` key, the acknowledgement-state clear in
`AdaptiveLink.transmit`, and `_drop_unoffered_slots` — the fraction of repeats Chase could
actually stack is **32–49 % at rung 8 and 0–36 % at rung 0** across FER 0.05–0.40, against the
89–94 % / 34–84 % bytes-identical figures above. The gap is the acknowledgement-state clear,
which is a deliberate correctness choice, not a defect. D4 is closed on the same measurement
(§8). [`../bench_results/d4_chase_burst_shape_2026-09-22.md`](../bench_results/d4_chase_burst_shape_2026-09-22.md) **CLAUDE.md's "Chase combining is fed but not yet
effective" bullet should be re-pointed at `burst_len`, not at `snr_q`/`ack_seq`.**

### 2.1 Findings nobody asked for (F3 is in C2 above)

**F1 — the published delivered-goodput figure charges keyed audio only.**
`scripts/run_station_sim.py` accumulates `airtime_s += audio.size / fs_tx` and adds **no
turnaround at all**. The 1886 bps @ +22 dB in `docs/RESULTS.md` is therefore a *keyed-audio*
rate, not a channel-occupancy rate. On this audit's sessions (rung 0, 200 B–20 kB,
FER 0–0.10) the turnaround the protocol itself budgets (`TurnConfig.turnaround_s`, 0.5 s) is
**11.0–23.8 % of channel occupancy**; removing it raises delivered bps by 12.3–21.0 %. The real
gap to PACTOR-4 on delivered throughput is **wider than 3.8×**, not narrower. `run_station_sim.py`
is out of this workstream's scope; flagged for whoever owns it.

**F2 — `RungLink.frame_airtime_s` means two different things by family.** A robust crawl rung
returns `SplitBaudLink.total_airtime_s`, which *includes* its keying silence; a coherent rung
returns `CostModel.transmission_s`, which does not. The same property, two conventions, and it
feeds `selectable_rungs`' airtime caps and `_listen_for`'s window sizing. Not fixed here —
changing it moves which rungs a session may select, and that is a ladder decision (§D1).
`RungLink.keydown_airtime_s` is added as the unambiguous occupancy figure for anything that
prices airtime.

---

## 3. What was fixed, without a gate (defect + instrument)

1. **`arq/airtime.py`** — `CostModel` gains `keydown_silence_s` (**default 0.0** at the time,
   so every existing caller was byte-identical), the constant `UNCHARGED_KEYDOWN_S`, and the
   property `uncharged_keydown_s`. The model can now *state its own shortfall*, and a test
   pins that statement against emitted samples. Two things moved afterwards and this entry is
   kept as written for its history: the constant was the literal `0.40833333333333333` — the
   sps-20 (2400 Bd) value — and is now **derived**, reading **0.41000 s** at the shipped
   2000 Bd; and the default was flipped to the bracket by the D1 gate on 2026-09-22 (§8),
   which is when `uncharged_keydown_s` started reading 0.0.
2. **`arq/phy.py`** — `RungLink.keydown_airtime_s(n)` (emitted occupancy, brackets included)
   and `RungLink.shaping_tail_s` (the RRC flush, closed-form `2·span·sps/fs`). Additive;
   nothing existing changed behaviour.
3. **`arq/pedestal_audit.py`** — the instrument, with `python -m arq.pedestal_audit` producing
   the whole report above.
4. **`arq/tests/test_pedestal_audit.py`** — 54 tests. The load-bearing ones assert the audit's
   geometry and `keydown_airtime_s` against real emitted sample counts, so the model and the
   implementation now assert against each other **at the layer the station keys through**.

---

## 4. Designed, not built — awaiting an owner go/no-go

Each follows Research → Solution → Review → Gate. None has been coded.

### D1 — charge the keying silence in `CostModel` by default

**Research / baseline.** Every surveyed protocol budgets its keying overhead explicitly.
PACTOR reserves 0.17 s of idle inside a fixed 1.25 s cycle. ARDOP's leader runs 100–1000 ms
and the connection acknowledgement **reports back the leader length the receiver actually
needed**, so both ends converge on the shortest their keying chain tolerates. VARA guarantees
100 ms for PTT switching. Nobody omits it from the budget; ARDOP additionally refuses to fix it.

**Improvement.** Set `CostModel.keydown_silence_s` to the PHY's bracket by default, so the one
airtime model in the repo prices the airtime that is emitted. Fractor's asset the incumbents
lack is that the number is *measurable off the modulator*, so the model can be asserted
against it rather than maintained by hand — already built (§3).

**Cost.** Re-prices every rung. `RateController(criterion="goodput")` ranks on
`CostModel.goodput_bps`, so rung crossovers move. The bracket is a **fixed cost per key-down**,
so the relative penalty is largest where the cycle is shortest — small bursts and fast rungs.
It therefore biases selection toward larger bursts, and among the fast rungs toward the one
carrying the larger block: at burst 16 the priced penalty is 12.3 % at rung 0 (k 1458) against
13.7 % at rung 1 (k 972), so rung 0 gains on rung 1 at equal FER. The direction on the ladder
as a whole is **not** obvious from the arithmetic and is exactly what the measurement below has
to settle. `selectable_rungs`' 15 s / 64 s airtime caps also tighten. Every published figure derived from `CostModel` moves by up to 18 % and must be
restamped. The `KEYDOWN_LOSS_COST = 1.59` regression was fitted against the *unbracketed*
model and would need re-deriving.

**Forecloses.** Nothing structural. It is a units correction.

**The measurement that would prove it wrong.** Regenerate the goodput-criterion comparison
(`RateController`, `moderate` and `good`, the 2026-09-07 corpus) with and without the bracket
charged, and compare each arm's *selected rung sequence* and delivered goodput against a
wall-clock sim that charges the emitted audio. If the bracketed model does not select a rung
sequence at least as good as the unbracketed one on the wall-clock arm, the correction is not
paying for its blast radius and should stay an opt-in. Secondary: if the crossover moves by
less than one rung anywhere in +2…+26 dB@4k, the change is cosmetic and should be recorded as
such rather than shipped.

### D2 — shorten or negotiate the keying bracket

**Research / baseline.** ARDOP's negotiated leader, exactly (above). Our 0.3 s lead is doing
two jobs, and only one of them is PTT: it is also the receiver's **noise-floor measurement
window** (`modem/snr.py` — "the transmit bracket gives 0.30 s, comfortably above"), and the SNR
it yields is what drives rate adaptation on the wire. Measured reply latency on air is
**0.30 s (IC-7300) / 0.53 s (FTX-1F)** with CAT keying, so the 0.5 s `turnaround_s` and the
0.3 s lead may be **charging the same physical event twice** — that is a hypothesis, not a
finding, and D2 cannot proceed without settling it.

**Improvement.** Two separable moves. (a) Split the bracket into a *keying* allowance and an
*SNR window*, negotiate the keying part at CONNECT the way ARDOP negotiates its leader, and let
a station with a fast chain run 0.1 s. (b) Charge the SNR window only where a measurement is
actually consumed — a long DATA burst at a known rung needs one per turn, not one per key-down.

**Cost.** (a) is a wire change (a leader-length byte in CONNECT_ACK) and a new failure mode: a
bracket shorter than the far end's relay settling clips the preamble, and the failure looks like
a dead path, not like a short leader. (b) risks the rate loop going blind at exactly the moment
a path degrades — `modem/snr.py`'s gap-growing already depends on a guaranteed lead.

**Forecloses.** A shortened bracket forecloses the current `grown_noise_gap` strategy, which
grows backwards from a *guaranteed* 0.3 s.

**The measurement that would prove it wrong.** Sweep `lead_silence_s` ∈ {0.10, 0.15, 0.20,
0.30} against (i) SNR-report error versus channel truth — the station's own gate is 0.1–0.2 dB
— and (ii) acquisition success through **two real SSB receive chains**, the pairing that already
has a 270/270 baseline. If SNR-report error exceeds the gate below 0.3 s, or acquisition drops
at all, (a) is dead and only the ARDOP-style *negotiation* survives. Prerequisite measurement:
key the bench pair and record PTT-assert → RF-present on both radios, to settle whether the
0.3 s lead and the 0.5 s turnaround overlap.

### D3 — a control key-down that is not a padded data block

**Research / baseline.** PACTOR's 40-bit control signal at 13 % of the cycle; VARA's 842 ms FSK
acknowledgement at 16 %, in a *different and hugely redundant* modulation (20.7 symbols/bit
against our 2.5) chosen partly for crest factor; Mercury's 14-byte control frame against a
1180-byte data frame. Fractor already has the *rate* half (M7 anchors control) and none of the
*size* half. Our own attempt — `arq/control_frame.py` + `modem/control_link.py` — is parked for
two measured reasons: it needs ~10 dB more SNR than a data block because it shares the
Schmidl-Cox preamble, whose timing **plateau** a short frame cannot resolve; and its 61-bit
header has diverged from frame v4 (no `burst_len`, no capabilities byte, no `doppler_operand`).

**Improvement.** The prize is now priced: **+43.1 % delivered at 3.6 kB, +13.8 % at 20 kB**
(rung 0, control at anchor). Composed with D2 it is +84.1 % / +28.1 %. That is the largest
single lever in the pedestal, and it is concentrated on short transfers.

Three sub-options, in increasing order of what they break:

* **D3a — re-cut the control frame to a v4-capable 74 bits** and fly it on `ControlLink` as is.
  Measured airtime 0.2067 s. Does *not* fix the ~10 dB acquisition penalty, so it is only
  usable above the data rung's own margin — i.e. exactly where it saves least.
* **D3b — give control its own robust modulation**, VARA's answer. The repo already has the
  parts: `modem/split_baud.py`'s crawl waveform carries a `message_len` override built for
  control-sized blocks (Stage-4.5c, `_ROBUST_LEAN_RUNG`), and `AdaptiveLink._transmit_control_robust`
  already routes to it. That path exists for the **deep** case; D3b asks whether a *fast*
  control waveform should exist for the ordinary case.
* **D3c — narrow the acquisition search to the predicted reply time**, the parked
  scheduled-listen idea (`prd_turn_protocol.md`). This is the move that actually removes the
  ~10 dB penalty, because the penalty is a *search* cost, not a code cost. Assets exist:
  listen windows are already derived from frame airtime, `OTARxInfo.clock_ppm` tracks the
  sample-clock offset, and the acquisition gate's CFAR detector is ROC-calibrated.

**Cost.** All three are wire and/or procedure changes. D3a/D3b need a second block size on the
wire and a receiver that decides which to try, which multiplies the receive-path search the
streaming receiver already does. D3c couples the receiver's search window to timing state, and
its failure mode is a *silent* one: a mis-predicted window looks exactly like a lost reply.

**Forecloses.** A second control format entrenches the split between control and data framing,
which is the thing that makes M8's cache and the Chase combiner awkward (§D4). Do D4's analysis
first.

**The measurement that would prove it wrong.** For D3a/D3b: the FER of the control burst
against the FER of the data block it replaces, paired on the same frames and seeds, across
−5…+20 dB@4k on `ccir_moderate`. The compact frame must not need more SNR than the **anchor**
rung, since that is the robustness M7 exists to provide — if it does, a cheap ACK buys
throughput by making the close fragile, which is the failure the turn protocol was written
after. For D3c: the reply-arrival distribution over the 6 m bench pair with CAT keying, whose
spread bounds how narrow the window can be; the measured 0.30 / 0.53 s reply latencies differ
by 0.23 s between two radios, which is already most of a plateau.

### D4 — make a repeat bit-identical again by moving `burst_len` out of the codeword

> **Superseded 2026-09-22 — D4 is CLOSED and nothing below it should be built.** The prior
> measurement this section asks for was run and answered no: 0 of 2161 DATA repeats were
> blocked by `burst_len` alone with a live accumulator in the right slot, because the burst
> only reshapes when the receiver's acknowledgement state has already cleared every
> accumulator. §8 carries the verdict;
> [`../bench_results/d4_chase_burst_shape_2026-09-22.md`](../bench_results/d4_chase_burst_shape_2026-09-22.md)
> carries the evidence. The design text below is kept for the costs it names, not for its
> recommendation.

**Research / baseline.** PACTOR separates data from control precisely so a Memory-ARQ repeat
can be bit-identical while the acknowledgement stays current. Mercury runs a separate control
channel for the same reason. Our M8 got most of the way there by caching the frame; frame v4
then put a per-frame **burst shape** field inside the same codeword and took part of it back.

**Improvement.** Make `burst_len` a property of the *burst*, not of each frame in it — it is
already the same value on every frame of a burst — so a frame's codeword stops depending on
which burst it happens to fly in. Options: carry it once (first frame, or a short burst
header), or keep it per-frame but **exclude it from what M8's cache guard compares**, accepting
a stale count on a repeat.

**Cost.** The whole point of v4 §2.4 was that *any* decoded frame tells the receiver how many to
expect, robust to a CRC-failed first or last frame. Carrying it once forfeits exactly that. The
exclude-from-guard variant is worse: it puts a *wrong* announced count on the air, and the
receiver sizes its decode span from it — the defect that lost an `end_of_turn` frame on air on
2026-09-14. Neither is safe without a replacement burst-end signal.

**Forecloses.** Carrying `burst_len` once re-couples burst-end detection to the survival of a
particular frame, which is what v4 spent a wire break to decouple.

**The measurement that would prove it wrong — and the one to run first.** Before any of it:
**does raising the combinable fraction raise delivered goodput?** This audit prices the
precondition and has no decoder in it. Run the −5/−6 dB@4k Chase bench (the 0/24-vs-5/6 corpus)
with multi-frame bursts and a forced burst-shape change between looks, against a control where
the shape is held; if delivered bytes do not move, D4 is worth nothing and the 34–40 %
non-combinable fraction at rung 0 / FER 0.05–0.10 is a statistic, not a cost. Note the prior:
Chase's measured win is the **single-frame / total-loss** regime, where `burst_len` is already
stable — so the honest expectation is that D4 buys little, and the measurement should be
allowed to say so.

---

## 5. Recommended order, if the gates open

1. **D1** — cheapest, and everything downstream is priced wrong until the model is honest.
2. **The D2 prerequisite** (PTT-assert → RF-present on the bench pair). It costs a bench hour
   and it decides whether 0.3 s + 0.5 s is one event or two.
3. **D3c** before D3a/D3b — it removes the reason the cheap ACK is parked, rather than working
   around it.
4. ~~**D4's prior measurement**, then D4 only if it pays.~~ **Done 2026-09-22 — it does not
   pay. D4 is closed** (§8).

Note what is *not* on this list: nothing here touches the modem. The whole 3.8× is reachable
without spending a dB.

---

## 6. Threats to validity — read before quoting any number above

* **No channel, no decoder.** The session audit drops frames with an independent Bernoulli
  mask. It prices the protocol's seconds per delivered byte and nothing else. It cannot see
  fading correlation within a burst, and it cannot see what Chase would deliver.
* **The rung is held fixed.** Rate control does not run, deliberately — a moving rung makes
  every share in the ledger a blend of operating points. Real sessions climb, so the real
  component shares move within a session.
* **Independent losses flatter selective repeat.** Real losses cluster; a clustered loss
  retransmits a whole burst and shifts the shares toward retransmission.
* **`turnaround_s = 0.5` is the config default, not a measurement.** On-air reply latency was
  0.30 s / 0.53 s on the two bench radios. The turnaround rows above are therefore an
  *assumption's* price, quoted at that assumption.
* **The compact-control counterfactual prices airtime only.** It assumes the control burst
  decodes. It does not today at the same SNR as a data block (§D3), so the +43.1 % is an upper
  bound on what D3a could deliver, not a forecast.
* Every ratio here is quoted with its rung, burst size, payload size and FER. None of them
  generalise; the parameter space moves answers by 4× (CLAUDE.md).

---

## 7. Reproduce

```
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  .venv/bin/python -m arq.pedestal_audit
OMP_NUM_THREADS=1 .venv/bin/python -m pytest -o addopts= arq/tests/test_pedestal_audit.py
```

## 8. Decisions

| # | Decision | Status |
|---|---|---|
| D1 | Charge the keying bracket in `CostModel` by default | **MEASURED AND SHIPPED 2026-09-22.** The gate's condition is met: over 156 (burst, channel, SNR) points × 32 paired seeds, scored by a truth arm pricing real `TurnSession` pairs from emitted audio, the bracketed model is **never worse** and is **1.11–1.45× better** at the 5 points where the arms differ (burst 4/8/32, +8…+12 dB@4k, both payload sizes, every row ≥3 se). The crossover **does** move a full rung — but only at burst 4/8/32; at the shipped `RateController.burst_frames` = 16, the only value `AdaptiveLink` constructs, the two arms are identical at every point in +2…+26 dB@4k on both channels, and `run_station_sim.py` is byte-identical under both. `keydown_silence_s` now defaults to `KEYDOWN_BRACKET_S` (0.41000 s at 2000 Bd). **Scoped deliberately:** `arq.phy.rung_airtime_s` / `RungLink.frame_airtime_s` still price at 0.0 — they are per-FRAME and the bracket is per-KEY-DOWN, so the flip there would have shrunk a rung-8 burst 9 → 7 frames; F2 stays open. `KEYDOWN_LOSS_COST` **re-derived and unchanged at 1.59** (`keydown_cycle_s` never reads `keydown_silence_s`). `docs/bench_results/d1_bracket_repricing_2026-09-22.md`, `scripts/run_d1_bracket_repricing.py`. Sim only |
| D2 | Shorten / negotiate the keying bracket (ARDOP leader) | **GATED 2026-09-22 — run the prerequisite at the next bench session.** PTT-assert → RF-present on both radios, to settle whether the 0.3 s lead and the 0.5 s turnaround charge the same physical event twice. No design work until it answers. **Needs the radio** |
| D3 | A control key-down that is not a padded data block (a/b/c) | **GATED 2026-09-22 — D3c.** Narrow the acquisition search to the predicted reply time: the ~10 dB penalty is a *search* cost, so this removes the cause rather than working around it. D3a explicitly not taken. Needs the bench pair for the reply-arrival distribution, and its failure mode is **silent** — a mis-predicted window is indistinguishable from a lost reply. **Needs the radio** |
| D4 | Move `burst_len` out of the repeated codeword | **CLOSED 2026-09-22 — the prior was run and D4 buys nothing.** Delivered bytes *do* move between the arms, and by a lot — 5880 B held vs 640 B forced-change at −5.0 dB@4k, 2760 B vs 0 B at −6.0 dB@4k (rung 8 anchor, burst 4 × 40 B, 4 looks, 40 paired seeds, AWGN@4k, `passband-sim`) — but the forced-change arm is a configuration the protocol **never builds**: across **2161 DATA repeats** from real `TurnSession` pairs (rungs 0 and 8, FER 0.05–0.40, `sim`) the count of repeats `burst_len` alone blocked, with the accumulator alive and in the right slot, is **0**. The burst reshapes only when the receiver received something new, which is exactly what changes its outgoing `(ack_seq, seq)` and clears every accumulator — one event, two consequences. So the 34–40 % non-combinable fraction at rung 0 / FER 0.05–0.10 **is a statistic, not a cost.** [`../bench_results/d4_chase_burst_shape_2026-09-22.md`](../bench_results/d4_chase_burst_shape_2026-09-22.md) |
| — | Instrument + the `CostModel`/`RungLink` accounting fix | **Done, ungated** (instrument + defect, CLAUDE.md) |
| — | C2 (per-key-down acquisition) | **Closed — not a cost.** One acquisition per key-down, asserted against the emitter |

## D3c prerequisite — the reply-arrival distribution, measured (2026-10-03, `RF-bench`)

From the 2026-10-02 two-machine bench logs (FTX-1F ↔ IC-7300 on dummy loads, 28.580 MHz, CAT
keying, the `bench_robustness_2026-10-02` runs, aborted runs excluded): for every heard receive
window, the peer's burst onset (`window_open + onset_s`, resolved to the 0.1 s poll) minus our own
last key-up.

| receiver | rung | n | median | p95 | p99 |
|---|---|---|---|---|---|
| FTX-1F (hears IC-7300 replies) | 5 | 59 | 1.30 s | 2.24 s | 2.47 s |
| | 6 | 26 | 1.06 s | 1.84 s | 2.25 s |
| | 7 | 72 | 0.77 s | 1.82 s | 3.48 s |
| | 8 | 139 | 0.63 s | 1.58 s | 1.97 s |
| IC-7300 (hears FTX-1F bursts) | 6 | 152 | 0.77 s | 0.89 s | 1.91 s |
| | 7 | 94 | 0.77 s | 0.97 s | 4.07 s |
| | 8 | 222 | 0.87 s | 6.87 s | 20.5 s |

Genuine replies are tightly predictable: medians 0.6–1.3 s, 95% within ~2.2 s, across 764 windows
on two radios. The one long tail — IC-7300 at rung 8 — is not reply latency: those windows are the
sender's NEXT data burst after its own reply window timed out, i.e. the late-reply/retransmission
cases of the ~0 dB bench legs (`prd_late_reply_2026-10-02.md`). For D3c, a search window of about
0.2–2.5 s after key-up covers ~99% of genuine replies on this bench; the silent-failure mode the gate
names (a mis-predicted window looks like a lost reply) is what a field distribution must still bound.
