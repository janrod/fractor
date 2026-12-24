# WS4 research memo — robust mode family for control and crawl

**Task:** 4.1 from [`todo_from_review_2026-08-29.md`](todo_from_review_2026-08-29.md).
**Status:** research only — no gate, no code.
**Reads from:** [`adversarial_review_2026-08-29.md`](adversarial_review_2026-08-29.md) (findings WS4 closes),
[`prd_turn_protocol.md`](prd_turn_protocol.md) M3b (why the compact-control waveform failed),
[`prior_art_arq.md`](prior_art_arq.md) (incumbent numbers).

---

## 1. The two strategic gaps WS4 exists to close

From the review's Tier-1 findings:

**Control robustness is inverted.** Every incumbent makes control *more* robust than data (VARA's FSK
ACKs, PACTOR's level-1 CS, Mercury's "signalling survives when payload cannot"). Fractor's
CONNECT/ACK floor equals its data floor today; the compact control frame (M3b) needs ~+10 dB more
SNR than data and is correctly unwired. This means link establishment is the weakest point on any
marginal path — which is exactly where the field collision occurred.

**The −5…−20 dB@4k envelope hole.** Between the deepest live coherent rung (~−5 dB@4k, single-look;
~−6 dB with Chase ×2) and the `MAX_FRAME_AIRTIME_S = 15.0 s` cutoff, there is no keyable rung.
The floor rungs exist in the PHY (and reach −30 dB, per `RESULTS.md`) but their frames run
162–5184 s — a physics constraint no protocol trick resolves. PACTOR-4 establishes and maintains to
~−17.5/−20 dB; VARA gears to ~−15/−20 dB (estimated; their SNR@4k conversion is not spec-stated —
see [`incumbent_curves.md`](incumbent_curves.md)). On a marginal NVIS path dipping through that band,
Fractor tears down while incumbents hold.

One mechanism closes both gaps: **a dedicated waveform for control and crawl that is shorter than
the live floor rungs, uses its own acquisition, and is more robust than data by design.** M3b failed
because it borrowed the coherent Schmidl-Cox acquisition — which cannot acquire a short frame at
deep SNR — and underspent on redundancy vs VARA's FSK ACK. The fix is a waveform with its
own acquisition that sidesteps both problems.

---

## 2. What the incumbents actually do

All numbers below are their numbers (evidence class `their-spec` or `third-party-measured` unless
noted); Fractor figures are not mixed in here. Source trail in [`prior_art_arq.md`](prior_art_arq.md)
and [`incumbent_curves.md`](incumbent_curves.md).

### VARA HF — FSK control family

Source: VARA HF Modem Specification rev 2.0.0, EA5HVK, April 2018.

| Parameter | Value | Source |
|---|---|---|
| ACK waveform | Two parallel FSK bursts ("two FSK modulations simultaneously"), 48 tones | spec §5.2 |
| ACK duration | **842 ms** (31 FSK symbols at 26.66 ms/sym × 2 passes) | spec §5.2 |
| Data frame duration | 5225 ms (196 OFDM symbols) | spec §5.1 |
| ACK as share of data | **16%** (842 / 5225) | calc from spec |
| ACK PAPR | **6 dB** (two parallel FSK) vs 9 dB for data | spec §2.4 |
| ACK information budget | 8 ACK types encoded in 62 FSK symbols → **20.7 symbols/bit** | spec §5.2 + calc |
| Data information budget | OFDM PSK–32QAM, varies | spec §5.1 |
| ACK SNR depth | Not stated; the VARA S/N gauge is uncalibrated dB. Estimated −15 to −20 dB@4k for lowest gear entry | [`incumbent_curves.md`](incumbent_curves.md), ±2 dB per level |

VARA's key design choices: the ACK is **non-coherent** (FSK, not OFDM), **hugely redundant**
(20.7 symbols/bit against the data's ~2.5), and uses **lower PAPR** so the transmitter can drive
the short burst harder. The ACK burst has its own modulation family — it is not a shortened data
frame. VARA uses the same 3 kHz SSB channel for ACKs; it runs two tone bursts in parallel to spend
the channel efficiently in the short slot.

From M3b (`prd_turn_protocol.md`): Fractor's failed compact control frame spent **2.5 symbols/bit**
— the same efficiency as its data, not VARA's 20.7. That is the information-budget gap.

### PACTOR level-1 (and the SCS robust-mode lineage)

Source: public PACTOR-I/II documentation; `prior_art_arq.md`; SCS P4dragon manual §3.3.

| Parameter | Value | Source |
|---|---|---|
| Level-1 control waveform | **2-tone DBPSK** at 100 Bd (200 Hz spacing), non-coherent differential | public PACTOR-I description |
| Control signal duration | **0.12 s** (P-I lineage; P4's exact CS duration not in the public manual) | `prior_art_arq.md` |
| Cycle structure | **Fixed 1.25 s**: 0.96 s data + 0.12 s CS + 0.17 s idle guard | `prior_art_arq.md` |
| Establishment minimum SNR | ~−17.5 dB@4k (AWGN); −19 dB maintain | [`incumbent_curves.md`](incumbent_curves.md), `their-spec` |
| Acquisition method | **None needed for CS**: receiver knows the exact arrival time from the fixed cycle; no preamble, no search | structure observation |
| Information budget | 40 bits/CS → high redundancy at 100 Bd × 0.12 s = 12 symbols → **~3× nominal rate, per-bit** | calc |

The key insight for WS4: PACTOR's control signal **sidesteps acquisition entirely** via the
synchronous cycle — the receiver opens a narrow window at the known arrival time, so even a
tiny signal can be detected. That structural trick is what lets 0.12 s carry a reliable
control signal at deep SNR. Fractor deliberately does not use a fixed cycle (it forfeits burst
adaptivity; see `prd_turn_protocol.md` §9 "Parked"), so it cannot copy this trick directly.
The VARA approach — its own non-coherent preamble + massive redundancy — is the applicable
model for Fractor's acquisition-based timing.

### Mercury — control mode

Source: Rhizomatica Mercury, 2026, GPL-3.0. `prior_art_arq.md`.

| Parameter | Value | Source |
|---|---|---|
| Control frame | **14 bytes** against a 1180–1213 B data frame | `prior_art_arq.md` |
| Control modulation | "most robust mode" (always) — control always rides more robustly than data | `prior_art_arq.md`, Mercury design |
| Control as share of data | ~1% by payload bytes | calc |
| Principle | "signalling survives when payload cannot" — control robustness is the deployment invariant | Mercury design statement |
| Chase combining | 0/130 at −5.8 dB single-shot, **61/130** with combining | `prior_art_arq.md` (Mercury's measured result) |

Mercury's control-frame design is the clearest statement of the principle WS4 must implement:
the control waveform is selected to close when the data waveform cannot, not alongside it.

---

## 3. What the repo already has — asset table

Evidence classes per `RESULTS.md` conventions. "Frame time" is single-frame airtime
excluding preamble/silence unless noted.

| Asset | File(s) | Info rate | SNR floor (error-free) | Channel | Acquisition method | Acq depth | Frame time | Evidence class |
|---|---|---|---|---|---|---|---|---|
| **FloorLink + FloorOTALink** (BFSK, baud 12, R=4) | `modem/floor_link.py`, `modem/floor_otalink.py` | ~1.5 bps | **−21 dB@4k** (flutter 10 Hz / 8.8 ms) | flutter + AWGN | 2-D tone spectrogram, L=96 preamble | **~0 dB@4k** (L=96, RF bench) | ~162 s at baud 12 (wall; 8 s preamble) | `passband-sim` + `RF-bench` for acq depth |
| **FloorLink** (8-FSK, baud 12, R=6) | `modem/floor_link.py` | ~3.0 bps | **−20 dB@4k** (flutter) | flutter + AWGN | same | same (baud-matched) | ~54 s (wall) | `passband-sim` |
| **FloorLink** (16-FSK, R=4) | `modem/floor_link.py` | ~6.0 bps | **−18 dB@4k** (flutter) | flutter + AWGN | same | same | ~22 s (wall) | `passband-sim` |
| **ConvFloorLink** (K=15, BFSK, R=40, ~0.15 bps) | `modem/conv_floor_link.py` | ~0.15 bps | **−28 dB@4k** (flutter) | flutter + AWGN | same as FloorLink | same | ~1300 s (wall) | `passband-sim` |
| **ConvFloorLink** (K=15, BFSK, R=96, ~0.06 bps) | `modem/conv_floor_link.py` | ~0.06 bps | **−30 dB@4k** (flutter) | flutter + AWGN | same | same | ~3100 s (wall) | `passband-sim` |
| **FSKAcquirer** (2-D tone spectrogram) | `modem/fsk_acquisition.py` | — | Acquisition floor: **~0 dB@4k at L=96** (static RF bench); ~+6 dB at L=24 | RF bench static | 2-D timing×CFO energy correlation; parabolic CFO refine | ~0 dB@4k at L=192; ~1 dB at L=96 | 96 sym × sps (e.g. ~0.19 s at baud 500) | `RF-bench` (acquisition-limited sweep, `floor_mode_ota.md`) |
| **ConvFloorLink** (K=13, BFSK, R=32, ~0.19 bps) | `modem/conv_floor_link.py` | ~0.19 bps | **−27 dB@4k** error-free, −28 ARQ-grade | flutter + AWGN | same | same | ~1000 s (wall) | `passband-sim` |
| **RobustAcqOTALink** | `modem/turbo_robust_acq.py` | (wraps turbo) | Enables coherent turbo below its SC acquisition floor (~−6 dB); tone preamble recovers timing + CFO to ~−14 dB | static bench | FSKAcquirer with 8-FSK L=32 at baud 24 | Not swept over SNR for this asset specifically | ~1.3 s preamble overhead | `passband-sim` (class inferred from file structure) |

Key observation: **none of the above is keyable in a live session today.** `MAX_FRAME_AIRTIME_S = 15.0 s` (`arq/phy.py:47`) gates out everything with frame time > 15 s, which is all floor rungs at baud 12 (162–5184 s/frame). The floor PHY exists and is validated; what is missing is a shorter block that fits under a relaxed but finite robust-mode cap.

The FSK acquisition is the critical enabling asset: it was developed for the floor mode but already works as a **standalone preamble acquirer** for any waveform — including a short, high-redundancy control block. M3b failed because it attached the Schmidl-Cox preamble (which cannot acquire below ~−5 dB@4k even at data-frame length) to a 150-symbol control frame where the timing plateau spans most of the frame. The FSK spectrogram acquirer has no such plateau — it can locate a pattern below the noise floor given enough preamble symbols — and that is what sidesteps M3b's root cause.

---

## 4. The target band: −5…−20 dB@4k

What the repo's own measurements say about rate classes that are physically plausible there.

The floor mode's rate-vs-SNR table (`floor_mode_rethink.md`, `RESULTS.md`), on 10 Hz flutter / 8.8 ms (the hard channel — all `passband-sim`):

| SNR@4k | Max error-free info rate | Approximate frame time at baud 12 |
|---|---|---|
| −5 dB | Coherent turbo just closing; floor mode at ~6–8 bps (`R=2–3`) | ~7–11 s |
| −10 dB | ~3–4.5 bps (8-FSK, R=4–5) | ~27–54 s |
| −15 dB | ~1.5–3 bps (BFSK/8-FSK, R=4–6) | ~54–162 s |
| −20 dB | ~1.5 bps (BFSK, R=4; 8-FSK, R=6 also reaches −20) | ~162 s (BFSK, R=4) |

None of these fit under `MAX_FRAME_AIRTIME_S = 15 s` at baud 12. At baud 12, even 6 bps (R=2) takes ~20 s/frame. The route to a session-keyable frame is **a higher baud rate with a smaller block**:

- At baud 500 (used in the RF-bench OTA validation), a 972-bit frame (k=972 LDPC) takes **4.34 s** — well under 15 s.
- At baud 500, the floor mode reaches its deep SNR on AWGN (~−20 dB genie), but flutter fading at 10 Hz decorrelates within one symbol period only if the symbol period ≫ coherence time. At baud 500, T = 2 ms; the 10 Hz flutter coherence time is ~100 ms — **the symbol is much shorter than the coherence time**, so interleaved repetition does not buy time diversity across independent fades. The baud 12 result is driven by the long-symbol processing gain and the inter-symbol fade independence; a baud 500 floor-mode frame on fast fading would behave more like a coherent waveform (each symbol sits in one fade realization). The measured RF-bench result at baud 500 was at high SNR (+28.5 dB) and static channel — the fading floor behavior at baud 500 is **not yet measured**.
- At intermediate baud (e.g. baud 50–100), frame times drop to 1–10 s while retaining meaningful processing gain. This is the exploration range for 4.2.

For the **control carrier** duty: the primary target is establishment + teardown reliability, not throughput. A control burst that closes at −17 dB@4k (P4's establish floor, their-spec) and fits in ≤2 s is the benchmark. VARA's 842 ms ACK at 20.7 symbols/bit is the comparison point; its floor depth is not precisely stated (the S/N gauge is uncalibrated) but is estimated at −15 to −20 dB@4k from the level-1 entry floor.

For the **crawl data** duty: delivering 10–150 bps at −15 dB@4k is the 4.6 acceptance target. The floor-mode ladder says ~1.5–3 bps is error-free at −15 dB on flutter; crawl data at 10 bps requires either a higher baud with its fading penalty unknown, or accepting an ARQ-grade FER (~0.2–0.3) and relying on retransmission. Both are in scope for 4.2 measurement.

---

## 5. The three duties and closest starting points

### Duty A: Control carrier (CONNECT / ACK / teardown)

**Target:** closes at −17 dB@4k on moderate/flutter; airtime ≤ 15% of a data burst (incumbent band: 1–16%); acquisition from its own preamble (not Schmidl-Cox).

**Closest starting point:** `FloorOTALink` at a higher baud (50–200 baud, baud TBD by measurement), with:
- `FSKAcquirer` preamble L ≥ 48 (from the RF-bench sweep, L=96 reaches within ~1 dB of the decode floor at +0 dB@4k; at −17 dB the preamble processing gain requirement is higher — measure in 4.2).
- A short LDPC or convolutional block (k = 61–200 bits, matching the control frame's payload) with high repetition R (targeting 20+ symbols/bit — VARA's band).
- **Gap:** the preamble overhead at high baud is large relative to the frame payload. At baud 50, L=96 preamble = 1.9 s; at baud 100, = 0.96 s. The ACK airtime budget limits L, which limits acquisition depth — this is the design triangle 4.2 must close.

**Nearest incumbent:** VARA's 842 ms dual-FSK ACK (its own non-coherent waveform, 20.7 symbols/bit). Do not copy PACTOR's synchronous-timing trick — we don't have a fixed cycle.

### Duty B: Recovery traffic (rate-control signaling when the coherent rungs are down)

**Target:** carries SNR + rate feedback reliably at −15 dB@4k; fits in a keepalive burst.

**Closest starting point:** same FloorOTA waveform as Duty A, with a slightly larger payload block (add a few bytes for SNR/Doppler telemetry). The information budget is generous for control fields at these redundancy levels. The frame-time constraint is the same.

**Gap:** none beyond Duty A — if the control waveform closes at −17 dB, recovery-traffic telemetry rides it for free.

### Duty C: Crawl data rungs (10–150 bps delivery at −15 dB@4k)

**Target:** 2–3 crawl rungs appended to the ladder, with `MAX_FRAME_AIRTIME_S` relaxed to a robust-mode cap (TBD, e.g. 30–60 s); each rung's frame fits under the cap; rate control can select them below the coherent floor.

**Closest starting point:** `FloorLink` at a tuned baud (e.g. baud 50–200), with the 972-bit LDPC block and R = 2–8 repetition. The floor-mode throughput ladder at intermediate baud is **unmeasured on fading** — baud 12 is the validated sweep. The baud sweep is the central measurement 4.2 must run.

**Gap:** two unknowns. (1) Fading floor behavior at baud 50–200: the 10 Hz flutter assumption that drives baud 12's 100 ms > coherence time breaks; the actual floor vs baud trade-off is a measurement. (2) Frame-time budget: at baud 50, a k=972 LDPC frame with R=4 takes (972 × 2 / 1 × 4) / 50 = ~156 s — still too long. R=2 at baud 50 → ~78 s. R=1 at baud 100 → ~19 s, approaching the relaxed cap; but R=1 likely loses the deep-SNR floor. This is a sweep question.

**The alternative:** reduce the payload block size. A k=240 block (instead of k=972) at baud 50, R=4 → ~38 s. That's in the robust-cap range and may reach −15 dB on fading. Requires verifying the smaller block's LDPC coding gain (the 802.11n mother code has k=972; a shorter block needs either puncturing or a different code matrix). This is an open design question for 4.3.

---

## 6. Why M3b's root cause is resolved by a different acquisition

M3b's failure (from `prd_turn_protocol.md`):

> Acquisition dominates the burst. Coded payload is only 32% of it; the rest is preamble and
> pilots. A short burst pays nearly a long one's synchronisation cost, so shrinking the payload
> buys little. Worse, the shared Schmidl-Cox preamble gives a ~240-symbol timing *plateau* — a
> full frame resolves it with pilots spread throughout, but on a 150-symbol burst the true start
> wandered +16 to +123 symbols even at 30 dB SNR.

M3b used the **coherent Schmidl-Cox** preamble, which (a) needs high SNR to work at all, and (b)
produces a flat plateau on a short frame. The FSK spectrogram acquirer (`FSKAcquirer`) has neither
property:

- It finds the pattern via 2-D energy correlation, which locates below the noise floor given sufficient
  preamble length (RF-bench measured: L=96 reaches the decode floor at ~0 dB@4k; L=24 is
  acquisition-limited to ~+6 dB@4k — `floor_mode_ota.md`).
- The correlation peak is a thumbtack in (timing, CFO), not a plateau — because a random preamble
  pattern has a near-ideal 2-D autocorrelation, and CFO shifts the pattern cleanly.
- The preamble can be arbitrarily lengthened independently of the payload, paying overhead in
  preamble symbols only — at baud 50, adding 48 symbols = 0.96 s; at baud 100, 0.48 s. The payload
  block is separate and can be short.

This is structurally different from M3b. The design space WS4 must navigate is:
`preamble_length × baud → acquisition depth` (measured by 4.2) against
`payload_block × baud × R → SNR floor + frame_time` (also measured by 4.2).

---

## 7. What 4.2's measurement campaign must sweep

For each candidate (§8 below), sweep:

| Axis | Range | Rationale |
|---|---|---|
| **Baud** | 24, 50, 100, 200, 500 baud | Frame-time + fading-diversity trade-off; baud 12 is proven but too slow |
| **Repetition R** | 1, 2, 4, 6, 8 | SNR floor vs frame-time trade-off |
| **Preamble length L** | 24, 48, 96, 192 symbols | Acquisition depth (RF-bench showed the 4-step monotone; reproduce at each baud) |
| **FSK order M** | 2, 4, 8 | Throughput vs M-ary penalty (M > 16 loses on flutter per `floor_mode_rethink.md`) |
| **Payload block size** | 61, 240, 972 bits | Control (small), crawl-small, crawl-full |
| **SNR@4k** | −5, −10, −12, −15, −17, −20 dB (control) / −5, −10, −15 dB (crawl) | Full target band; don't sample, sweep |
| **Channel profile** | AWGN; CCIR moderate (1 Hz / 1 ms); flutter (10 Hz / 8.8 ms); QRN impulse | Per WS0.2 suite; moderate is the P4 establish-floor channel |
| **Acquisition depth** | FER with full receive (own preamble, not genie) vs genie timing | Separates waveform floor from acquisition floor |
| **Frame airtime** | Compute from (block × R × bits/sym / baud) + preamble; compare to MAX_FRAME_AIRTIME_S = 15 s and a candidate robust cap | Gate criterion |

Primary output per candidate: FER-vs-SNR curve + acquisition-limited floor + frame airtime, across the channel suite. The measurement must sweep, not sample (CLAUDE.md measurement discipline: a single point is a hypothesis, not a result — the acquisition-plateau failure at M3b came partly from measuring M3b's robustness at one SNR point).

---

## 8. Candidate waveform list for 4.2

All candidates build on validated repo assets. Baseline is the M3b compact control frame (unwired, not a candidate — it failed the robustness test by ~10 dB).

| # | Candidate | PHY | Baud | Block | Key variable | Starting point |
|---|---|---|---|---|---|---|
| **C1** | Short FloorLink + FSKAcq preamble | BFSK (M=2) + LDPC-1/2 | 100–200 baud | 240 bits | Baud × L × R sweep; establish-depth target | `FloorOTALink` at non-default baud |
| **C2** | 8-FSK + FSKAcq preamble | 8-FSK + LDPC-1/2 | 50–100 baud | 240 bits | Throughput vs M-ary penalty on flutter | `FloorOTALink` with m=8 |
| **C3** | ConvFloor short block | BFSK + K=13 conv (k=240 or shorter) | 100–200 baud | 240 bits | Graceful tail below waterfall; decode latency | `ConvFloorLink` with smaller message_len |
| **C4** | VARA-style dual-FSK ACK | 2 parallel FSK, 20+ sym/bit | 50–100 baud | 61 bits (control only) | Mimics VARA's 20.7 sym/bit budget; control duty only | `FloorLink` + custom dual-tone modulator (new code) |
| **C5** | RobustAcqOTALink preamble, FSK payload | FSKAcq preamble + FSK payload (hybrid) | preamble: baud 24 / payload: baud 50 | 240 bits | Separate preamble and payload baud; existing RobustAcq infrastructure | `modem/turbo_robust_acq.py` preamble + FloorLink payload |

C1 is the minimum-new-code candidate and the natural starting point for the control duty.
C4 is the closest copy of VARA's actual ACK design but requires new code for the dual-tone modulator.
C5 reuses the largest existing infrastructure but mixes the two baud regimes.

Crawl candidates are C1–C3 at larger blocks (k=972) and lower baud; C4 is control-only (too small for data).

---

## 9. Open questions for the 4.3 PRD

These are flagged now so the PRD can address them; do not resolve silently.

1. **Relaxed airtime cap for robust mode.** `MAX_FRAME_AIRTIME_S = 15.0 s` was calibrated for the
   coherent ladder; the robust-mode cap may be 30–60 s (crawl data) and 5–15 s (control). What are
   the right values? They trade session-open latency against achievable SNR depth; 4.2 will bound them.

2. **Acquisition depth vs preamble airtime budget.** The RF-bench sweep showed L=96 ≈ decode floor
   at ~0 dB@4k (static, baud 500). At −17 dB@4k (establish target) and flutter, L may need to be
   much larger. Preamble airtime then dominates the control burst. The preamble-vs-payload ratio
   for establishment is unconstrained today; 4.2 must measure it.

3. **Control frame payload content vs bit-identical Memory-ARQ.** The data ladder solved the Chase
   combining / freshness conflict by caching frames for bit-identical retransmission (M8). Control
   frames (CONNECT, ACK, teardown) carry session-state fields that change between retransmissions;
   the `prd_turn_protocol.md` M3b note ("PACTOR separates data from control") names this exactly.
   A robust control waveform with its own acquisition and high redundancy naturally separates data
   from control — retransmissions of a CONNECT burst can be bit-identical because the control
   payload is a session constant for that attempt. Confirm this for all control frame types; flag
   if any (e.g. ACK sequence fields) prevent caching.

4. **Ladder append-only rule.** Crawl rungs must append to the ladder (`rate_idx` space), not
   replace existing rungs. The 4.3 PRD must specify how the rate controller selects a crawl rung
   below the coherent floor — specifically, how `_eligible` is extended and whether the
   `MAX_FRAME_AIRTIME_S` gate is replaced with a per-rung cap or a mode flag.

5. **Cheap ACK economics revisited.** The 100%-cost ACK is the cadence structural gap (the
   protocol now pays full data-frame cost per ACK). If the control waveform can close at −17 dB
   with airtime ≤ 15% of a data burst, it directly re-opens the M3b question — this time with a
   waveform designed for robustness rather than a shortened data frame. Measure airtime and
   robustness together in 4.2 before claiming the ACK cost is reduced.

6. **QRN immunity for the FSK acquirer.** The coherent acquisition gate's CFAR has a known
   impulsive-noise saturation path (review §Tier-1, fixed in WS1.6 with OS-CFAR). The FSK
   spectrogram acquirer uses a different detection statistic (correlation fraction = matched
   energy / total energy) that is intrinsically CFAR-like — a high-energy window that does not
   match the pattern cannot win. Verify this property explicitly against the QRN impulse profiles
   from WS0.2 before 4.2 publishes an acquisition floor.

7. **ConvFloorLink's orphan status.** `RESULTS.md` notes "ConvFloorLink is orphaned — so −30 dB
   is not on the ladder at all" (the phy_audit finding). The K=15 convolutional code is the
   deepest validated asset the repo has; if the robust-mode PRD adds crawl rungs to the ladder,
   this is the moment to wire it. That is a gate item for 4.3, not 4.2.

---

## Sources

Incumbent numbers: [`prior_art_arq.md`](prior_art_arq.md), [`incumbent_curves.md`](incumbent_curves.md).
All Fractor numbers: [`docs/RESULTS.md`](../RESULTS.md) (canonical figures register).
Floor mode design: [`docs/archive/floor_mode_rethink.md`](../archive/floor_mode_rethink.md).
M3b failure analysis: [`prd_turn_protocol.md`](prd_turn_protocol.md) §7 M3b.
Acquisition depth (RF bench): [`docs/bench_results/floor_mode_ota.md`](../bench_results/floor_mode_ota.md).
WS4 task specification: [`todo_from_review_2026-08-29.md`](todo_from_review_2026-08-29.md) §WS4.
Strategic gaps: [`adversarial_review_2026-08-29.md`](adversarial_review_2026-08-29.md) §Tier-1.
`MAX_FRAME_AIRTIME_S = 15.0`: `arq/phy.py:47`.
