# Four HF data protocols, feature by feature

PACTOR · VARA HF · Mercury · Fractor. Written 2026-09-23 after a full re-read of
[`Rhizomatica/mercury@mercuryv2`](https://github.com/Rhizomatica/mercury). **Fractor's cells
updated 2026-09-26** — eleven were stale within three days, the same drift the spine docs had,
and several now read the other way: this file said Fractor had no protocol simulator, no fuzzing
and no CI (all three built 2026-09-23), no listen-before-talk detector (built 2026-09-26), and no
multi-frame burst on air (proven 2026-09-23).

**This file owns no numbers.** Every cell carries its source, and Fractor's cells are views
onto [`RESULTS.md`](../RESULTS.md), `CLAUDE.md` and `arq/rate_control.py`. When those move, this
moves. For *why* each design choice was made, see [`prior_art_arq.md`](prior_art_arq.md) (link
layer) and [`prior_art_phy.md`](prior_art_phy.md) (waveform); for positioning against the wider
landscape including RTTY and ARDOP, see [`comparison.md`](comparison.md).

## How to read the cells

| tag | means |
|---|---|
| `their-spec` | the vendor's or author's own published figure |
| `open-source` | read out of published source or the authors' own docs |
| `inferred` | derived here by arithmetic, which is shown |
| **not published** | the figure does not exist publicly — **not** a zero, and not ours to guess |

Three traps this table is built to avoid, all of which this project fell into first:

1. **Compressed vs uncompressed.** VARA and PACTOR quote headline rates *with* built-in source
   compression. Every rate below is **uncompressed** unless the row says otherwise.
2. **Raw vs net vs delivered.** PACTOR-4's 5512 bps is *net user data after protocol overhead*;
   our rung 0's 4629 is *coded raw*. The rows are separated.
3. **Reference bandwidth.** SNR is quoted **@4k** throughout. Mercury and codec2 publish @3k
   (add −1.25 dB); VARA and PACTOR already use @4k.

---

## 1. Identity and licensing

| | PACTOR (I/II/III/4) | VARA HF | Mercury | Fractor |
|---|---|---|---|---|
| Origin | SCS GmbH — 1991 / 1994 / 2002 / **2011** (P4) | José Alberto Nieto Ros, EA5HVK, 2018 | Rhizomatica / HERMES; v2 a full rewrite | this repo |
| Sponsor | commercial | commercial | **ARDC** | — |
| Licence | proprietary, **hardware-locked** | proprietary closed binary; **spec published** (rev 2.0.0) | **GPL-3.0-or-later** | **PolyForm Noncommercial 1.0.0** |
| Language | DSP firmware | not published | **C** (v1 was C++) | **Python 3.11+**; Rust port paused |
| Runs on | SCS modem, ~$1.5k | Windows | Linux · Windows · macOS · **Pi** | dev box; **Pi is the target, unproven** |
| Cost to a user | hardware purchase | ~€70 licence | free | free, non-commercial only |
| Public protocol doc | **yes** — 42-page P4 description | **yes** — spec rev 2.0.0 | source *is* the spec, plus `docs/` | `design.md` + this repo |

**Licence compatibility matters for reuse.** GPL-3 and PolyForm Noncommercial are incompatible in
both directions, so Mercury is a **design reference and never a code source** for Fractor, and
Fractor cannot contribute code upstream to Mercury.

---

## 2. Physical layer

| | PACTOR-4 | VARA HF | Mercury | Fractor |
|---|---|---|---|---|
| Structure | **single carrier**, serial tone | **OFDM**, 52 carriers | **OFDM** (FreeDV/codec2) + an FSK mode | **single carrier** — deliberate, `design.md` §4 |
| Symbol rate | 1800 Bd `their-spec` | 42 Bd/carrier; **24 ms** OFDM symbol `their-spec` | per mode | **2000 Bd** coherent; **57.14 Bd** split-baud |
| Modulations | DBPSK/DQPSK spread ×8/×16 (non-coherent) **+** BPSK→**32QAM** coherent | BPSK→**32QAM**, 11 levels | QPSK, **16QAM**, 4FSK; **32-MFSK** prototype unmerged | BPSK→**16QAM** shipped (64QAM built, unselectable); **M-ary FSK m = 2…64** |
| Receiver | **not published** | cyclic prefix 2.6 ms | cyclic prefix per mode | **turbo (iterative) equalizer**, `n_taps=6`, decision-directed channel estimate |
| Diversity | **RAKE + maximum-ratio combining** on the spread modes | frequency, via OFDM | frequency, via OFDM | frequency comb at split-baud; **no RAKE on any shipped rung** |
| FEC | K=9 r1/2 convolutional (SL1) **+ turbo** r1/2…5/6 `their-spec` | **not published in detail** | **12 LDPC codes**, (112,56) → (16200,9720) | **802.11n LDPC + purpose-built QC-LDPC**; K=9…15 convolutional; interleaver, puncturer, **IR-HARQ** |
| Delay-spread tolerance | **8.8 ms claimed** — 16 symbol periods at 1800 Bd, probably architectural rather than measured | **2.6 ms** cyclic prefix `their-spec` | CP per mode (8 ms in the MFSK config) | **2.08 ms** equalizer span — but a 17.5 ms split-baud symbol makes `ccir_poor`'s 2 ms **0.114 of a symbol** |
| Acquisition | synchronous cycle — **no per-burst acquisition needed** | preamble | coherent OFDM preamble, collapses ≈ −8.25 dB@4k; the MFSK mode brings its **own non-coherent** detector | Schmidl–Cox preamble; **detection 1.000 three dB below the payload floor** |

**The single-carrier choice pays as a waveform, and nothing yet shows it paying through the
receiver we fly.** Rung 8 runs **7.76 dB Eb/N0**, better than every rung of the MIL-STD-188-110C
serial-tone ladder (best 8.98 dB on AWGN) and better than every Mercury fading point (best
8.86 dB). `prior_art_phy.md` §1.5.

*Channel-matched 2026-09-23* (`../bench_results/poor_channel_ladder_2026-09-23.md`). Our floors
are on `ccir_moderate`, while Mercury's MPP is our `ccir_poor`. Re-measured on `ccir_poor`, no
rung moves by more than 1.3 dB, and rung 8 reads **7.41 dB**, so the channel was not flattering
us.

**The receiver is the confound that remains.** The coherent figures are measured with frame
timing given, while Mercury's include acquisition. Through the shipped chain on fading, rung 8
floors at FER 0.219 (the two-symbol timing defect). **Rung 19 is the only like-for-like row**:
7.13 dB with its own acquisition on `ccir_poor`, against DATAC15's 12.45 dB on MPP.

---

## 3. Speed ladder

| | PACTOR-4 | VARA HF | Mercury | Fractor |
|---|---|---|---|---|
| Levels / rungs | **10** speed levels | **11** levels | **6** payload modes + 1 control | **25** rungs, **14 selectable** |
| Peak, uncompressed | **5512 bps net** @ +17 dB AWGN `their-spec` | **7536 bps net** (L11, 32QAM) `their-spec` | **3100 bps** payload (QAM16C2) | **4629 bps coded raw** at rung 0 |
| Peak, compressed | ~10 500 bps (PMC, plain text) | 7050–8489 bps (marketing) | — | ~1.74× on a realistic 539 B message |
| Slowest | SL1 ≈ 47 bps | L1 **60 bps** | DATAC15 **68 bps** | rung 18 **2.56 bps** |
| Dynamic range | ~117× | ~126× | ~46× | **~1800×** |
| Per-level SNR table | **not published** | **not published** — the SNR axis in this repo is *our conversion assumption* | **published per mode**, AWGN and MPP, with delivery counts | published per rung, with FER and seed counts |
| Real-world observed | — | **180–600 bps** (N1CLC field tests) | ARQ goodput 50–142 B/s incl. ACK cycle — *source class unstated; §10 below and `prior_art_arq.md` both say Mercury publishes no on-air throughput, so this is probably bench* | **not measured** — no two-way session has run |

**Only Mercury and Fractor publish a usable rate-vs-SNR relationship.** Neither incumbent does:
SCS gives one operating point plus a floor claim, VARA gives eleven rates and *no SNRs at all*.
Any per-level comparison against VARA is against numbers nobody published.

---

## 3b. Ladder against ladder — Mercury and Fractor side by side

The only two of the four that publish a usable rate-vs-SNR relationship, so the only pair that
can be compared rung for rung. `inferred` throughout; the arithmetic is the step ratio between
consecutive *selected* rungs.

**Channels are not equal and it matters.** Mercury's rows are MPP (**2 ms / 1 Hz**) at each mode's
own ≥89% delivery point. Fractor's are `ccir_moderate` (**1 ms / 0.5 Hz**) at FER ≤ 0.10 — a
*milder* channel on both axes. Fractor's numbers are therefore flattered by an unmeasured amount,
and closing that is §13 item 3.

### Span

| | span | rate range | selectable rungs |
|---|---|---|---|
| Mercury | **20.0 dB** (+14.75 → −5.25) | **46×** (3100 → 68 bps) | 6 payload + 1 control |
| Fractor | **32.0 dB** (+12 → −20, declared floors) | **1808×** (4629 → 2.56 bps) | 11 selected on `ccir_moderate`, of 14 selectable |

Fractor covers roughly twice the dB range and 39× the rate range. **Nothing in Mercury's ladder
exists below −5.25 dB@4k at a working delivery rate**; four Fractor rungs do.

### Smoothness — the one place their ladder is better built

Step ratio between consecutive selected rungs. A well-built ladder steps ~2× in rate per rung; a
big step means the controller must drop far more rate than the channel actually took away.

| | worst step | where |
|---|---|---|
| Mercury | **3.69×** | DATAC3 → DATAC4, across 3.0 dB |
| **Fractor as shipped** (since rungs 20/21, 2026-09-23) | **3.67×** | rung 19 → rung 16, across 0.0 dB |
| *Fractor before rungs 20/21* | *11.84×* | *rung 8 → rung 19, across 13.0 dB — the hole, now closed* |

```
MERCURY                              FRACTOR (shipped, declared floors, 2026-09-26)
QAM16C2 → DATAC17   2.20x   8.0 dB   rung 0 → rung 2     1.50x   0.0 dB
DATAC17 → DATAC1    1.44x   2.0 dB   rung 2 → rung 3     1.28x   6.0 dB
DATAC1  → DATAC3    3.05x   6.0 dB   rung 3 → rung 4     1.46x   3.0 dB
DATAC3  → DATAC4    3.69x   3.0 dB   rung 4 → rung 8     2.47x   3.0 dB
DATAC4  → DATAC15   1.28x   1.0 dB   rung 8 → rung 20    3.37x   2.0 dB
                                     rung 20 → rung 21   2.00x   5.0 dB
                                     rung 21 → rung 19   1.76x   4.0 dB
                                     rung 19 → rung 16   3.67x   0.0 dB  <-- worst
                                     rung 16 → rung 17   3.00x   6.0 dB
                                     rung 17 → rung 18   2.00x   3.0 dB
```

**The mid-ladder hole was the whole difference, and it is closed.** Rungs 20 and 21 — 198.37 bps
at −2.0 dB and 99.18 at −7.0 — shipped on an owner gate 2026-09-23 and turn `rung 8 → rung 20
(3.37×) → rung 21 (2.00×) → rung 19 (1.76×)`. The worst step is now **3.67×, level with
Mercury's 3.69× over 1.6× the span.** (Two declared-floor ties remain — rungs 0/2 at +12 and
19/16 at −11 — which is why two steps read "0.0 dB"; selection runs on measured curves, not on
these declarations, so neither is a hole.)

**A defect the arithmetic exposes — and the direction was corrected the same day.** The remaining
worst step, rung 19 → rung 16, is 3.67× across **0.0 dB**, because both declare −11.0. This file
first read that as *rung 16 being dominated at its own floor*, with its declared floor ~3 dB too
conservative (two real-path decodes put it at **−14.0 and −14.7 dB@4k**).

**Measured directly on 2026-09-23 (`e6e8ec4`), the pair goes the other way.** Rungs 16 and 19
flown together in five consistent sessions to three Taiwan receivers, paired within receiver and
within minute over 16 opportunities: **discordant 5:0 to rung 16**, McNemar exact p = 0.0625, and
**not one case where rung 19 decoded and rung 16 did not**. Rung 16 decoded 13/16; rung 19, 8/16.

So rung 16 is **not** dominated at −11.0 — it is winning there, and the defect is at least as
much **rung 19's floor being too optimistic** as rung 16's being conservative. Both declarations
are suspect and the pair needs one floor re-derived against the other. The step is real; the
explanation this file first gave for it was wrong.

### Bandwidth strategy — the real philosophical split

Mercury **narrows as it descends**: 2100 → 2100 → 1700 → 500 → 250 → **200 Hz**. Fractor holds
~2648 Hz on every coherent rung *and* on both P6b mid-ladder candidates (`bw26 2648`), narrowing
only at rung 19 to 1219 Hz.

At equal SNR@4k this is **not** a dB difference — the reference bandwidth already normalises
noise. It is two other things:

* **Spectrum citizenship.** Thirteen DATAC15 links fit inside one Fractor coherent channel. For a
  many-user emergency network that is the better design; for single-link depth, ours is.
* **Frequency selectivity, where our own bench sides with them.** P6b measured that **2.00 dB of
  mid-200-m8's 3.55 dB efficiency deficit is frequency selectivity across its 1400 Hz comb** —
  same arm, flat −4 dB against moderate −2 dB — **and the 700 Hz comb shows none.** That is a
  measured 2 dB penalty for being wide at the deep end, which is exactly what Mercury's narrowing
  avoids. It is the strongest argument in this repo for a **narrow variant of the mid-ladder
  rungs, decided before they are pinned into the wire order.**

### Where each ladder is weak

**Mercury, at the bottom.** DATAC15 and DATAC16 **never reach 90% delivery on MPP** — they
plateau at 87% and 78%, and Mercury says why: *"the ~85% plateau is acquisition-limited — decode
failures are near zero once acquired."* Fractor's crawl rungs run **FER 0.02–0.07** at their
floors. We are clean where their fringe modes are not.

**Fractor, in dead weight.** Rungs **9–15 are unreachable by airtime** (162–5184 s per frame) —
seven rungs no session can select. Rungs **1, 5, 6, 7 never appear at any SNR on
`ccir_moderate`** — but 5/6/7 are the **un-Doppler-gated counterparts of 2/3/4** (rungs 0–4 carry
`max_doppler_hz = 0.15`; 5–8 carry none, and pay for it with 29.4% pilot density against 11.1%),
so they may earn their place on a fast-fading channel the profile never sweeps. **That is C2b's
missing column, and until it runs we cannot say whether they are dead or just unmeasured.**
Mercury has **no dead modes**, and when DATAC16 beat DATAC13 for the control role they *removed*
DATAC13 from it. Fractor cannot prune: `rate_idx` is a wire field, so rungs can only be appended.

**Fractor, in the control plane.** Mercury carries a dedicated seventh mode (DATAC16, 42 bps,
200 Hz) that never carries payload. Fractor has none — which is why our acknowledgement costs
100% of a data frame against their ~1%. See §7.

### Selection rule

| | Mercury | Fractor |
|---|---|---|
| criterion | goodput **including the ~5.3 s ACK cycle**, hand-computed crossovers as constants | expected goodput from a **measured FER surface** |
| documented margin | yes — `ARQ_SNR_MIN_DATAC17_DB = +7` against a ≈ +6 crossover | floor-plus-margin, per rung |
| outer loop | OLLA | OLLA |
| Doppler gate | no | **yes** |

Fractor's is the more principled instrument — a measured surface rather than hand arithmetic.
Mercury's is more legible and explicitly prices the turnaround. Because our ACK is ~100× more
expensive relative to the frame, **our true crossovers sit further up the ladder than a raw-rate
reading suggests**, and every one of them should be re-derived when the cheap-ACK waveform lands.

---

## 4. Depth — the low-SNR end

| | threshold | rate | channel | criterion |
|---|---|---|---|---|
| PACTOR-4, claimed | **−19 / −20 dB@4k** | SL1, 47 bps | — | *"maintain a connection"* |
| PACTOR-4, realistic | **≈ −14…−16 dB@4k** `inferred` | SL1 | AWGN | see below |
| VARA | **not published** | L1, 60 bps | — | — |
| Mercury DATAC15 (merged) | **−10.75 dB@4k** | 68 bps | AWGN | 90% delivery |
| Mercury 32-MFSK (**prototype**) | −14.05 dB@4k | — | MPP 2 ms/1 Hz | 33% delivery |
| **Fractor rung 19** | **−11.0 dB@4k** | 56.5 bps | `ccir_moderate` | **FER 0.076** |
| **Fractor rung 18** | **−20.0 dB@4k** | 2.56 bps | `ccir_moderate` | FER 0.07 |

**PACTOR-4's headline floor cannot be true at its own published rates.** At −20 dB@4k, SL1's
47 bps is **81.7% of Shannon** and SL2's 85 bps is **148.6%** — impossible. It is a sync/hold
figure, not a traffic floor. `prior_art_phy.md` §12.1. **Fractor rung 18 may already beat their
real floor by 5–7 dB.**

~~Against the only other open project, at a merged production rung, Fractor is 9.25 dB deeper.~~
*Withdrawn 2026-09-23.* That compared rung 18 at 2.56 bps with DATAC15 at 68 bps. Depth bought
with a 26× rate cut is not a lead: per bit, rung 18 needs 11.9 dB Eb/N0 against DATAC15's 6.95
on AWGN. **At comparable rate the comparison is rung 19 against DATAC15**: 7.13 dB with its own
acquisition on `ccir_poor`, against 12.45 dB on MPP at 81% delivery (`sim`). That is 5.3 dB,
from a rung that has not yet held its floor on air (`../bench_results/rung19_floor_2026-09-23.md`).

---

## 5. Bandwidth and regulatory compliance

| | PACTOR-4 | VARA HF | Mercury | Fractor |
|---|---|---|---|---|
| Nominal bandwidth | **2400 Hz @ −40 dB** `their-spec` | **2400 Hz** `their-spec` | 200 / 250 / 500 / 1700 / 2100 Hz per mode | **2648 Hz @ −26 dB** |
| −26 dB width (the US §97.3(a)(8) measure) | not stated at −26 dB | not stated at −26 dB | **no −26 dB figure in their docs** | **measured: 2648 Hz** (was 3082, narrowed 2400→2000 Bd) |
| Jurisdiction analysis | — | — | **none found** | **US §97.307 (2.8 kHz), IARU R1 2700 Hz, JA 99%-power 3000 Hz** |
| Band-plan enforcement in software | — | — | not documented | **every keying path through `radio.band_plan.check_transmit`**, emission-mode aware, on the dial the rig **reads back** |
| PAPR, data | *"always < 4 dB"* `their-spec` | **9 dB** `their-spec` | QAM16C2 **≈ 10 dB** unclipped `open-source` | **flagged — our figures are sample, not envelope, PAPR** (`prior_art_phy.md` §9) |
| PAPR, ACK | — | **6 dB** (2 parallel FSK, deliberately lower so the short burst can run harder) | — | ACK uses the data waveform |
| Listen-before-talk | not documented | not documented | detector built, **zero consumers** | **detector built, bound to the CONNECT gate, calibrated against a control** (2026-09-26): 50% point ≈ −1 dB@4k on rung 8, and the limit stated — it cannot hear a weak-signal occupant (FT8, WSPR, a crawl rung), so it protects conventional ones only. `sim`. Mercury's own phrase for its position was *"the sensor but not the reflex"*; Fractor now has both |
| Periodic station ID | not documented | not documented | evaluated (ARDOP's 600 s ID frame) | **gate taken 2026-09-24, not implemented.** Callsign rides the default message only, no timer — and the sounding harness behind all 63 keyed sessions puts **no callsign in the emission at all** |

**Compliance engineering is the one place Fractor leads every system here — on analysis, not yet
on measurement.** It is also where we found our own worst defect: the waveform was illegal in the
USA for two years because the −26 dB rule was never named. Two gaps remain and both are ours:
**the −26 dB width has never been measured through a PA** (G2; a bench afternoon), and **station
identification is gated but unbuilt**, which makes every keyed sounding session to date an
unidentified transmission. Listen-before-talk closed 2026-09-26, `sim` only.

---

## 6. Link layer and ARQ

| | PACTOR-I/II | VARA HF | Mercury | Fractor |
|---|---|---|---|---|
| Turn structure | **fixed 1.25 s synchronous cycle** | one long frame + short ACK | frame + separate control mode | burst + ACK |
| Window | **1** | **1** | **1** (go-back-N built, `burst_frames` forced to 1) | **8**, capped by a one-byte SACK bitmap |
| Multi-frame bursts | no | no | **built, dormant** | **built and proven one-way on air** — `max_burst_frames = 64` on coherent rungs, 1 on robust; **8/8 bit-exact frames from one acquisition** to Taiwan (2068 km) and **12/16** to the Philippines, the first real-path evidence that frames fail individually within a burst |
| Selective repeat | no | no | no | **yes**, SACK bitmap |
| Session identity | — | — | random id + CRC16 addressing | session id in frame v4 |
| Compression | **PMC**, built in | built in | none (NNCP etc. sit above) | built in, `arq/compression.py` |
| One-way / broadcast plane | no | no | **yes — RaptorQ fountain carousel**, wire-compatible with hermes-broadcast | **no** (registered as A7) |
| Proven two-way on real HF | **yes**, decades | **yes**, in daily Winlink use | **yes**, station-to-station in Brazil | **no — nothing** |

---

## 7. The acknowledgement, and what it costs

| Protocol | data burst | acknowledgement | ACK as share of data |
|---|---|---|---|
| PACTOR-I | 0.96 s | 0.12 s control signal | **13%** |
| PACTOR-II | 0.80 s | 0.28 s control signal | 35% |
| VARA HF | 5225 ms | **842 ms** FSK burst | **16%** |
| Mercury | 3.2–6.7 s frame (window 1) | **3.08 s** DATAC16, inside a ~5.3 s cycle | **46–96%** by airtime (1% by payload bytes) |
| **Fractor**, coherent rungs 0/8, burst 16–64 | 4.3–93.9 s | one k=972 block, 1.2–2.4 s | **2.6–27%** |
| **Fractor**, split-baud rungs 16/19/20, burst 1 | 13.3–25.6 s | the same frame again | **100%** |

*Corrected 2026-09-23.* This row read "~1% by payload" for Mercury, which compared bytes rather
than airtime. The airtime figures come from Mercury's `docs/MODES.md` and from Fractor's
`CostModel` (keying bracket included). Burst amortisation already makes Fractor's coherent ACK
cheaper than Mercury's. **The anomaly is confined to the burst-1 split-baud rungs**, where the
path is weakest.

**A route out was measured 2026-09-26, not yet shipped.** On rung 19's own geometry a 61-bit
control frame with a preamble sized to it (L48) is **3.54 s — 13.9% of a data burst**, level with
PACTOR-I and VARA — and it uses the split-baud family's own non-coherent acquisition rather than
the coherent preamble that sank `control_link.py`. It holds the rung's floor and is significantly
*more* robust than a full frame below it. Waveform-level only; the station-chain test comes
first. `prd_short_payload_frame.md`.

**On the burst-1 split-baud rungs this is Fractor's largest structural anomaly, and it is a solved
problem elsewhere.** Two
independent moves produce a cheap ACK and they compose: a *smaller control format*, and a *more
robust modulation* for it. VARA's ACK even runs a different modulation class at 6 dB PAPR against
9 on data, so the short burst can be driven harder. Fractor has the rate half (control frames take
a robust rung) and none of the size half. The compact control frame is built, tested and
**unwired** — and it turns out to be the enabler for Chase combining as well, because it is what
takes acknowledgement state out of the retransmitted codeword. `prior_art_arq.md`.

**Turnaround timing:** PACTOR fixes the cycle so both ends know it; ARDOP and VARA *measure and
negotiate* it; Mercury publishes measured OTA constants (400 ms channel guard after PTT-OFF,
`ack_timeout = frame + guard + return`). Fractor's v0.01 stations guessed with a fixed `--listen`,
which was the field failure F1.

---

## 8. Rate adaptation

| | PACTOR-II | VARA HF | Mercury | Fractor |
|---|---|---|---|---|
| Mechanism | 2 of 6 control signals on speed, a 6th on packet length | `ACK1` / `ACK2` (faster) / `ACK3` (slower) folded into the ACK | SNR thresholds **+ OLLA** on delivery | expected-goodput selection from a measured FER surface **+ OLLA** |
| Who decides | negotiated | receiver advises | sender, with per-mode SNR calibration | **receiver commands**, one map, one wire number |
| Closes on delivery | yes | yes | **yes** | **yes** |
| Doppler-gated | no | no | no | **yes** — no surveyed amateur protocol does this |
| Known failure modes | — | — | **gear-shift oscillation** from a mode-dependent SNR estimator (3–10 dB low); **fade cliff** where SNR reads healthy and fast modes die | **OLLA rests at −6.6 dB** at 30 dB SNR; **the fade cliff too, in a different form** — control is pinned to the anchor, so on a fade below rung 19's floor the peer's ACKs die on rung 8 and the descent stalls (0/16 on two deep arms; 13/16 and 14/16 with control on the fallback rung, owner gate). *H6 — a burst cut across a rung drop killing the session — is fixed.* |
| Long-timescale memory | — | — | — | **none** — no LQA, no sounding, no per-frequency memory (MIL-STD-188-141 has all three) |

---

## 9. Error recovery

| | PACTOR | VARA | Mercury | Fractor |
|---|---|---|---|---|
| Memory ARQ / soft combining | **yes** — Memory-ARQ, the original | not documented | **yes** — Chase, in production | **built, delivers 0 bytes** |
| Measured benefit | — | — | 0/130 → **61/130** at −5.8 dB@3k; 10% → 45% at the fading cliff | 0 of 24 single looks vs 5/6 with two looks at −5/−6 dB@4k **in a controlled test**; 0 bytes in a live session |
| Why ours fails | — | — | retransmits are **byte-identical** (`tx_window[].buf` replayed); ack state rides the separate control mode | live `snr_q`/`doppler_q`/`ack_seq` in every frame make each repeat a **different codeword**; the ack-state clear then discards 26–90% of repeats that *were* identical |
| Incremental redundancy | — | — | no | **built** (`IRScheme`), `parked` |

---

## 10. Evidence base

| | PACTOR-4 | VARA HF | Mercury | Fractor |
|---|---|---|---|---|
| Published bench method | no | no | **yes** — `ch`/Watterson, reproduces upstream before trusting its own rows; PathSim cross-check to **±0.2 dB** | **yes** — `channel_sim`, validated against closed-form limits |
| Per-claim evidence class | no | no | bench-vs-OTA labelled | **yes** — `sim` / `passband-sim` / `sound-card` / `RF-bench` / `real-HF` |
| Negative results published | no | no | **yes** — DATAC18 benched and deleted; an NVIS mode-ceiling measured 23% worse and reverted | **yes** — `bench_results/`, plus a "Dead ends" list |
| Waveform floors on a **real ionospheric path** | — | — | **none published** | **rungs 16/17/18 bit-exact to 9212 km** (rung 18 at −19.0 dB@4k at that range); **coherent rungs 7/8 at 2900 km**, multi-frame; 63 sessions, all re-decodable; `sim` floors accurate to ~2 dB and *conservative* |
| Two-way ARQ on real sky | decades of operation | daily Winlink use | **yes**, qualitative — mode climb, holds, restage observed | **none** |
| Quantitative on-air throughput | one vendor point | 180–600 bps third-party | **none in the repository** | **none** |

**Neither open project has quantitative on-air performance.** Mercury's is qualitative mechanics;
ours is frame decodes. Both link layers are proven almost entirely in simulation.

---

## 11. Test and build infrastructure

| | Mercury | Fractor |
|---|---|---|
| Unit tests | C, Unity + FFF; `test_arq_fsm.c` alone is 75 KB | **pytest, ~3000 tests across 169 files**, validated against closed-form limits rather than golden values |
| Deterministic protocol A/B | **`tests/sim`** — two real FSMs, virtual clock, seeded channels, named invariants asserted every seed, reproducible fuzz seeds | **built 2026-09-23 — `arq/protosim.py`**, copying theirs: the real `TurnSession`/`AdaptiveLink` under a virtual clock, seeded channels, a FER model replayed from the measured surfaces, `integrity`/`liveness`/`no_exception` asserted every run. It found the anchor-pin fade stall |
| Integration | 12 Go tests spawning two real processes through `ch` | two-station testbed, no virtual clock, no seeding |
| Fuzzing | **5 libFuzzer targets** on untrusted parsers, corpus + regressions checked in | **built 2026-09-23** — `hypothesis` properties over frame v4, control frame, `decompress`, the IP tunnel and the KiwiSDR readers. Found a decompression bomb (81 B → 50 MiB) |
| Sanitizers | **TSan, ASan+UBSan** in CI, over unit *and* integration | n/a for Python; no property-based equivalent |
| CI | **unit + integration + sanitizers, amd64 and i386, every push** | **built 2026-09-23, hosted CI dropped 2026-10-17** (owner): the full suite on the laptop gates every move of `main`, gated on the exit code, plus a fresh-venv install check. No sanitizer equivalent |
| Reachability of built features | *"the sensor but not the reflex"* — noticed, not enforced | **`scripts/tests/reachability.py`** — enforced per capability, strict-xfail on regression |
| Real-path instrumentation | paired stations they own, one path at a time, live-only | **KiwiSDR fan-out — 20+ simultaneous receivers, 994–8828 km, every capture re-decodable forever**; FT8 footprint probe |

**The two are almost exactly complementary here too.** Their software-engineering discipline was
ahead of ours in four nameable ways, three of which cost nothing but work — and **all three were
copied 2026-09-23** (the protocol simulator, fuzzing, CI; hosted CI was dropped 2026-10-17 for the laptop's full suite). What remains theirs is the sanitizer
coverage, which has no Python equivalent, and the discipline of reproducing upstream before
trusting their own rows. Our real-path
instrumentation has no counterpart in any of the four systems: nobody else can re-decode a real
ionospheric capture against a changed receiver a week later, which is how rung 16's conservative
floor was found twice.

---

## 12. Summary — where each system leads

**PACTOR** leads on maturity, on the synchronous cycle that eliminates turnaround guessing
entirely, and on Memory-ARQ, which it had first. Its published floor is not credible.

**VARA** leads on raw speed (7536 bps net) and on the cheapest well-designed acknowledgement in
the amateur family — a different modulation class at lower PAPR so it can be driven harder. It
publishes no SNRs at all, so it cannot be placed on a performance axis.

**Mercury** leads on everything surrounding the waveform: a control plane that carries load, Chase
combining that delivers, a one-way broadcast plane, a deterministic protocol simulator, CI with
sanitizers, and real two-way ARQ on real sky. It is the only one of the four whose method a reader
can fully audit.

**Fractor** leads on the waveform in the band where HF paths actually sit, and on compliance
*analysis*. At comparable rate its mid-ladder rung reaches **5–9 dB deeper** than the published
military and open-source waveforms (rung 19 at −11.0 dB@4k against DATAC15 and WF0 at −2.25;
`sim`, and structural rather than superior engineering: rung 19's 34 Hz tone spacing is a small
fraction of the coherence bandwidth, so its delay spread barely registers. *That is not true of the
whole family* — the wider-spaced rungs 20 and 21 go FER 0.000 → 0.833 and → 0.188 from 0.5 to 4 ms
(`tone_spacing_vs_coherence_2026-09-24.md`), and real-path delay spread has never been measured). Its deep rung sits **5–7 dB below PACTOR-4's realistic traffic floor**. Its coherent
spectral efficiency is **level with Mercury's** (24–27% of Shannon on fading, against 20–26%). And
it is the only one of the four with **waveform floors validated on a real ionospheric path** — to
9212 km, re-decodable forever.

**It trails on everything a user would actually measure.** Peak coded rate is **0.62× PACTOR-4's**;
delivered goodput is about **3.8× below** its own keyed-audio rate; HARQ is built and **delivers 0
bytes** where PACTOR and Mercury both deliver; the split-baud ACK costs a full frame; and it cannot
run on its target Pi without a ≥4× decode speedup. **It has no proven two-way link** — the one
thing every other system in this table has had for years (PACTOR), in daily use (VARA), or in field
trials (Mercury). Every link-layer claim in this file is `sim`.

**The honest one-line standing, 2026-09-26:** a waveform that is competitive or better from −2 to
−20 dB@4k and validated one-way on real paths, attached to a link layer that has never completed
a two-way session on air. The gap to the incumbents is not the modem; it is the link, and closing
it needs A3 and a second station.