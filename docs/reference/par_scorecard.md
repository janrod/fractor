# WS7 par scorecard — Fractor-in-sim vs PACTOR-4 / VARA

> **Superseded 2026-11-14** by the session measurement on the incumbent study's grid
> ([record](../bench_results/incumbent_parity_2026-11-14.md)); kept as the 2026-08-30 record.

**Status:** reporting artifact (not a design decision, not owner-gated). Prepares the owner's
**WS7.1 sign-off**. Owner: pending. Date: 2026-08-30.

**What this is.** The definition-of-done ledger for the sim-par program
([`todo_from_review_2026-08-29.md`](todo_from_review_2026-08-29.md) WS7.1): dimension by
dimension, where Fractor-in-sim stands against the incumbents' published numbers and the
program's provisional par targets. It consolidates only what has been **measured** — no new
claims. Every Fractor figure carries its evidence class (`sim` / `passband-sim` / `sound-card`
/ `RF-bench` / `SSB-chain` / `real-radio-OTA`; `real-HF` = none yet,
[`../RESULTS.md`](../RESULTS.md)) and its operating point (`CLAUDE.md`).

**Read these two honesty rules first.**

1. **"Par in sim" is asymmetric, irreducibly.** Fractor's numbers are *simulated,
   wall-clock-faithful delivered* figures on this dev container. The incumbents' numbers are
   their *published spec / third-party-measured* figures for shipped, decade-hardened products.
   That gap closes only at the real-HF field campaign (WS7.3). No row here is `real-HF`.
2. **Incumbent numbers are theirs, attributed** ([`incumbent_curves.md`](incumbent_curves.md),
   `results/incumbent_reference.json`). PACTOR-4 = SCS P4dragon manual §3.3 (`their-spec`).
   VARA = spec rev 2.0.0 (`their-spec` for rates/timing; the SNR@4k axis is a **documented
   conversion assumption**, ±1–2 dB/level, not spec-stated). Two traps apply throughout:
   compressed≠uncompressed (compare like-for-like uncompressed), and bench-peak≠real-world
   (VARA delivers 180–600 bps on real paths, N1CLC; no Fractor real-HF figure exists).

**Status keys:** MET · BEHIND by X · OWNER-PENDING (needs a WS7.1 ruling) · PENDING-WSn
(blocked on an unbuilt/unrun workstream) · UNPROVEN-on-air (bench-proven, not field-proven).

---

> **CORRECTION 2026-09-22 — read before any row below.** Two of this scorecard's
> comparisons rest on bases that do not hold, and both errors flatter Fractor.
>
> 1. **Dimension 1's "MET vs PACTOR-4" is withdrawn.** It compared rung 0's 5554 bps
>    *raw* rate against PACTOR-4's *delivered* 5512. Rung 0's `snr_floor_db = 12.0` is
>    **not a floor** — `arq/rate_control.py` states in its own comment that the rung has
>    no error-free floor at any SNR measured, that FER settles at 0.04–0.10 above +16 dB
>    and never reaches zero, and that the number is "the SNR from which this rung wins on
>    goodput". At +12 dB **55% of its frames fail**. Delivered (`info_bps × (1−FER)`,
>    retransmission airtime still not charged) rung 0 peaks at **3924 bps at +18 dB on
>    `good`** = 22.5% of Shannon, against PACTOR-4's 5512 at +17 dB AWGN = 35.9%. We are
>    at roughly **63% of PACTOR-4's spectral efficiency**, on an easier accounting and a
>    harder channel. The 2026-09-21 narrowing to 2000 Bd independently moved the raw
>    figure 5554 → **4628.6**.
> 2. **Neither incumbent publishes a rate-vs-SNR curve, so every per-level comparison
>    here is against numbers nobody published.** The SCS P4dragon manual (45 pp., read
>    2026-09-22) gives exactly one point — 5512 bps @ ca. +17 dB AWGN "after all protocol
>    overhead" — plus a −19 dB minimum to hold a connection and raw rates of 9000 uncoded
>    / 7500 coded. `results/incumbent_reference.json` is right to carry
>    `per_level_rates: None`. The VARA specification gives net rates for eleven levels and
>    **no SNRs at all**; the SNR axis in this repo is a documented conversion assumption,
>    and for VARA L11 to sit at PACTOR-4's spectral efficiency its true SNR would have to
>    be **23.8 dB, not the 15.2 assumed** — an 8.6 dB discrepancy that bounds how much
>    weight any VARA-referenced target can carry.
>
> The defensible anchors are therefore: PACTOR-4 at 5512 bps / +17 dB / AWGN / 2400 Hz
> (`their-spec`), PACTOR-4's −19 dB minimum, VARA's 60→7536 bps *range*, and VARA's
> real-world 180–600 bps (`third-party-measured`). The family mapping that replaces the
> per-level comparison is in [`../ARCHITECTURE.md`](../ARCHITECTURE.md) "Gaps, layer by
> layer"; the current programme state is `CLAUDE.md` "THE MASTER PLAN".

---

## The scorecard

### 1. Raw / peak rate (uncompressed)

| | Value | Evidence |
|---|---|---|
| **Fractor** | **4628.6 bps** @ +12.0 dB@4k (16-QAM r3/4, rung 0 — deployable ceiling); PHY reaches **6568 bps** @ +15.0 dB (64-QAM r3/4) in sim and **5644 bps bit-exact** on the RF-bench (the RF-bench figure predates the narrowing and is not re-measured) | `sim` (deployable + PHY); `RF-bench` |
| PACTOR-4 | **5512 bps** net @ +17 dB AWGN (compression off); 7500 bps coded raw | `their-spec` §3.3 |
| VARA HF | **7536 bps** net (level 11, 32QAM) @ ~+15 dB@4k *(SNR estimated)*; a **~5629 bps** delivered figure floats in the landscape but its provenance is **unverified** (do not cite as measured) | `their-spec` (7536); provenance-unverified (5629) |
| **Par target** | > 5512 bps delivered at high SNR (WS7.1 goodput row) | — |
| **STATUS** | **BEHIND — the 2026-08-30 MET is withdrawn (see the correction banner).** Rung 0 now carries **4628.6 bps** raw after the 2000 Bd narrowing, and its 12.0 dB is a goodput-crossover point, not a floor: at +12 dB 55% of its frames fail. Delivered, it peaks at **3924 bps @ +18 dB on `good`** (22.5% of Shannon) against PACTOR-4's **5512 @ +17 dB AWGN** (35.9%) — ~**63% of P4's spectral efficiency**, and that comparison still favours us (their channel AWGN, ours fading; our retransmission airtime uncharged). VARA's 7536 is not gradeable here: its SNR axis is assumed, not published. |

Note: the 4628.6 figure is the **raw rung rate**, not delivered goodput (that is dimension 2).
**The table above read 5554 / 7881 until 2026-09-26** — the pre-narrowing 2400 Bd rates, which
the correction banner already withdrew in prose while the cells kept them. That is
accrete-not-retire, the exact failure the banner convention exists to prevent, and it is why a
banner must be followed by an edit to every cell it invalidates.
Peak rate is explicitly *not* where the incumbents say the contest is decided
([`comparison.md`](comparison.md): everyone is far below Shannon; the gap is fading, not
spectral efficiency).

### 2. Delivered goodput vs SNR

| | Value | Evidence |
|---|---|---|
| **Fractor** | WS2 streaming, paired **vs our own legacy T1 defect**: up to **2.18× delivered goodput** (awgn4k, +16 dB, burst 8, cpu 1, full ladder — 77 → 169 bps, both bit-exact); cadence 0.64–0.79×. Rung-pinned wire rate **2397 bps** @ +22 dB (55% of raw). | `sim` / wall-clock |
| PACTOR-4 | No delivered-vs-SNR curve published; only the +17 dB peak point (5512) | `their-spec` |
| VARA HF | Per-level net-rate curve (60 → 7536 bps) over an **estimated** SNR@4k axis (−17.5 → +15 dB); real-world **180–600 bps** on air | `their-spec` rates / estimated SNR; `third-party-measured` (real-world) |
| **Par target** | ≥ VARA uncompressed curve over +5…+20 dB; > 5512 delivered at high SNR | — |
| **STATUS** | **PENDING-WS7 head-to-head.** The 2.18× uplift is measured **vs Fractor's own pre-WS2 baseline, NOT vs the incumbents** — it is the T1-fix number, not a par number. The par overlay against VARA/PACTOR (WS7.1/7.2) has not been run as a like-for-like delivered comparison. No incumbent publishes a comparable delivered-vs-SNR curve, so this row is partly un-gradeable until the field campaign supplies Fractor's on-air goodput. |

### 3. Cadence / cycle time + payload-airtime share

| | Value | Evidence |
|---|---|---|
| **Fractor** | Rung-pinned: fast rungs 0–1 **2.84 s** @ burst 1; anchor (rung 8) **4.46 s** @ burst 1 (airtime-bound). Payload-airtime share at anchor, burst 16: **0.77** (12 kB: 0.79). Fast rungs' share ~0.36 (short frames don't amortize the reply). | `sim` / wall-clock |
| PACTOR-4 | **1.25 s** fixed synchronous cycle (0.96 packet + 0.12 control + 0.17 propagation guard) | `their-spec` / prior_art |
| VARA HF | **6.067 s** cycle (5225 ms DATA + 842 ms ACK); ~6.2 s with guards; payload share **~85%** | `their-spec` |
| **Par target** | ≤ 3 s @ burst 1; ≥ 70% payload air @ burst ≥ 8 | — |
| **STATUS** | **MET at the fast rungs** (2.84 s ≤ 3 s, A2) and **MET on share** (0.77 ≥ 0.70 at anchor burst ≥ 8, A4). **BEHIND at the anchor:** 4.46 s > 3 s because the reply is a full data frame (100%-cost ACK); the anchor's path to ≤3 s is WS4's cheap control reply (**PENDING-WS4**). PACTOR's 1.25 s is synchronous — explicitly *not* our target (we have no shared clock). VARA's 85% share is structurally higher (cheap FSK ACK). **Caveat:** at burst 16 + Pi-class cpu the streaming cadence *regresses* (2.02× vs legacy) — the pre-WS3 large-burst backlog + port decode shortfall (**PENDING-WS3 + Phase 3 port**). |

### 4. Establish + hold / usable SNR envelope

| | Value | Evidence |
|---|---|---|
| **Fractor** | Deepest **live coherent** rung ≈ **−5 dB@4k** single-look (≈−6 with Chase ×2, dim. 7). **Robust-mode crawl (WS4) — parity CONFIRMED, shipped:** split-baud + `k9_r13` rate-1/3 low-baud, floors **−11/−17/−20 dB@4k confirmed at ≥100 seeds** (rungs 16/17/18; FER 0.03/0.09/0.06 at floor, detection 1.00 to 3 dB below). Establish error-free to **−17 dB @ ≤30 s / −20 dB @ ≤60 s** on moderate. Rung 17's −17 is boundary-fragile (9%, held) — prefer rung 18 when airtime allows. | `sim` (`robust_crawl_floor_confirm.md`, 100 seeds; shipped `ROBUST_CRAWL_RUNGS`) |
| PACTOR-4 | Establish ~**−17.5 dB** AWGN; maintain **−19 dB**; hold to ~−20 | `their-spec` (min −19) / review (establish) |
| VARA HF | Gears to ~**−15/−20** (estimated); level-1 floor ~−17.5 dB@4k *(estimated)* | estimated |
| **Par target** | Establish **−17 dB@4k moderate**; hold through the dip scenario; crawl ≥10 bps @ −15 | — |
| **STATUS** | **PARITY CONFIRMED — built, reviewed, ≥100-seed measured (2026-08-30, `robust_crawl_floor_confirm.md`, ccir_moderate, own-acq).** The −11 pin was payload-limited, not fundamental: split-baud + a **rate-1/3 low-baud payload (`k9_r13`, K=9) + repetition** floors at **−11/−17/−20 dB@4k** (shipped rungs 16/17/18, confirmed FER 0.03/0.09/0.06 at floor), reaching **error-free DATA to −17 dB @ ≤30 s (= PACTOR-4 establish −17.5) and −20 dB @ ≤60 s (= P4 hold / VARA deep gear)**, acquisition surviving to ≈−20/−21 (detection 1.00 to 3 dB below each floor). Winning lever is rate + processing gain (low baud), NOT constraint length (K=15 rate-1/2 was the *weakest* deep candidate). This is **depth/sensitivity parity** (decode where they decode), NOT goodput-at-depth parity (P4 hits −17.5 at a 1.25 s cycle; this is a 27 s crawl frame — usable-but-slow, in the incumbents' deepest-gear class). Cost curve ≈ 3–5 s airtime per extra dB. Rung 17's −17 floor is boundary-fragile (0.100 at 40 seeds → 0.090 at 100, held; `k7_r14` alternate not needed). Establishment-at-depth (deep CONNECT via rung 18) verified bit-exact 16/16 at −17 and −20. **Shipped in `modem/split_baud.py` + `arq/{rate_control,phy,link}.py`; par-dim-4 = A validated.** |

### 4b. Deep-SNR floor / the "span" claim (the distinctive differentiator)

| | Value | Evidence |
|---|---|---|
| **Fractor** | **PHY-demonstrable floor: −26 dB@4k (non-coherent FSK floor rungs — *not* selectable; `selectable_rungs()` excludes all seven), −30 dB demonstrated (ConvFloorLink, K=15 conv).** This is `comparison.md`'s named differentiator — one adaptive stack from beacon-depth to high-speed. BUT it is a **PHY capability, not a live-usable one**, on three counts: (1) **airtime** — floor frames key 162–5184 s (2.7 min–1.4 h); `MAX_FRAME_AIRTIME_S=15` excludes them from live sessions, and ConvFloorLink (−30) is **not on the ladder** (orphaned); (2) **genie sync** — the −20/−30 figures use perfect timing; the self-acquiring floor is ≈**−17/−18 dB** (Aug red-team); (3) **efficiency** — −30 is ~85 % airtime / 15 % coding, ~8.7 dB worse per bit than WSPR (WSPR-class depth, not efficiency). | `passband-sim` (genie); self-acq floor `passband-sim` (Aug red-team) |
| PACTOR-4 | Bottoms out ~−20 dB@4k; no comparable deep-floor mode | `their-spec` |
| VARA HF | Bottoms out ~−20 gauge; ~60 bps floor | estimated |
| **Par target** | The span (beacon-depth → high-speed in one protocol) is the project's unmatched claim — but WS7.1 must state it as **PHY-capable** vs **live-usable** separately | — |
| **STATUS** | **AHEAD on PHY depth, but NOT live-usable, and the two must not be conflated.** The −26/−30 dB is real and genuinely beyond P4/VARA *as a PHY floor* — but no live session reaches it (airtime + off-ladder + genie). The **live** deep end is −5 dB coherent → −11 dB with the WS4 crawl (dim. 4). Bridging the **−11 → −26 usable gap** = bringing the floor modes on-ladder with usable airtime (the **ConvFloorLink-orphaned** open item, `STATUS.md` #4/#7) — untouched by WS0–WS4. So: claim the −30 as a **PHY-demonstrated floor** (honest), claim −11 as the **live usable floor** (post-WS4), and do not let the −30 headline read as an on-air operating point. |

### 5. Delay-spread tolerance

| | Value | Evidence |
|---|---|---|
| **Fractor** | **Isolation bench (WS5.2, 0.1 Hz, delay isolated from fading, `results/delay_spread_isolation.json`):** the flown `n_taps=6` reach falls with constellation order — **BPSK ~8.8 ms** (FER 0.02→0.06→0.10 at 2/4/8.8 ms), **QPSK ~4 ms** (breaks at 8.8), **8PSK/16QAM ~2 ms**. So the robust rungs the campaign leans on tolerate MORE delay than WS5.1's pre-FEC-only read (≤2–3 ms) suggested. A pilot-matched dense frame (L=22, pilot_len 43, +33% airtime) DOES recover 8.8 ms (BPSK 0.10→0.04); the cheap L=10 does not. | `sim` (WS5.2 isolation, 50 seeds) |
| PACTOR-4 | Claims **8.8 ms** delay-spread equalization | `their-spec` (design.md target) |
| VARA HF | OFDM cyclic prefix **2.6 ms** (spec §2.6) — its delay-spread-tolerance dimension | `their-spec` |
| **Par target** | Full ladder @ 2 ms/1 Hz; hold @ 4 ms; 8.8 ms documented | — |
| **STATUS** | **WS5.2 SETTLED → DEFER the dense-pilot frame.** The robust rungs reach **~8.8 ms (BPSK) / ~4 ms (QPSK)** at the flown geometry — adequate for the near-term **groundwave/short-skip campaign (~0.5–2 ms)**, so no dense frame is needed now. A dense-pilot frame (L=22, +33% airtime/frame) is a measured but **NVIS-only capability** (recovers >3 ms) — gate it to the WS5.2 PRD and build only when a real skywave path (Monkey #2) shows >~3 ms, likely as a Doppler-gated rung (a 43-symbol pilot run under-resolves a fast fade — WS5.4). WS5.1's "≤2–3 ms" and the underdetermined-`n_taps=10` result were both measurement confounds, now corrected. Behind P4's 8.8 ms **at all rungs** only for 8PSK/16QAM; at par-ish on the robust rungs the campaign uses. |

### 6. Fast fading

| | Value | Evidence |
|---|---|---|
| **Fractor** | The hole is **filled**: WS4 crawl rungs 16/17/18 are on the ladder with `regimes={"slow","fast"}`, and WS5.4 measured them bit-exact through 10 Hz flutter (**0/50 errors, det 1.00, all three rungs**, `fast_fade_ws5.md`). The regime gate excluding coherent at fast fade is measurement-backed: coherent FER rises 0.14→0.30→**0.44** across 0.5/1/10 Hz. | `sim` (`fast_fade_ws5.md`, 50 seeds, own-acq) |
| PACTOR-4 | Non-coherent DBPSK/DQPSK robust levels for disturbed channels | `their-spec` |
| VARA HF | Low differential-PSK gears (levels 1–8) for fading | `their-spec` |
| **Par target** | No collapse @ 1–2 Hz; delivery @ 10 Hz via crawl | — |
| **STATUS** | **MET in sim (crawl fallback); live Doppler feed now WIRED.** The WS4 crawl delivers at 10 Hz (dim. above); coherent is null-limited (ARQ-recoverable) at 1 Hz, Doppler-limited only at 10 Hz — it does not collapse at 1–2 Hz. The selector's regime gate + unknown-Doppler fail-closed are built and unit-tested (`test_rate_control.py`). The **live Doppler feed is now built** (OTALink surfaces per-frame channel snapshots → `AdaptiveLink._doppler_tracker` → `last_doppler_hz` → `sess.on_burst`; `test_doppler_wiring.py`): the station measures the fading rate over the coherent decode (converging in ~15 frames) and the declared `--doppler` is only the seed/fallback until then. Conservative by construction — a measured value only *unlocks* the good rungs once the path is measured. On-air validation is a field-campaign item; the sim/bench wiring is done. |

### 7. Memory-ARQ / Chase combining

| | Value | Evidence |
|---|---|---|
| **Fractor** | Chase is **fed but not yet effective on the deployed path.** The RESULTS "0/24 solo, 5/6 two-look @ −5/−6 dB" figure was measured on the **deployed TurboLink/ChaseRx** path and does **NOT transfer** to the rung-8 `AdaptiveLink` path: **0/8 on AWGN** even fed 7–8/8; delivery appears only at −4 dB (5/8 two-look vs 1/8 solo). Under fading+CFO at −5 dB: **0/6** fed on both paths. Consistent with the ~16% ladder-vs-deployed framing gap. | `sim` (WS2 leg b2 / spun-off 2.x-a) |
| PACTOR-4 | **Memory-ARQ** since P1 (store soft values, correlate later copies) | `their-spec` |
| VARA HF | (per-block ACK/NACK ARQ; no Chase claim in scope) | — |
| **Par target** | Memory-ARQ row (WS7.1 — the transfer question gates the claim) | — |
| **STATUS** | **BEHIND — 2.x-a SETTLED (2026-08-30, `8550e2d`).** Chase delivers a real two-look gain on the flown `AdaptiveLink` anchor **only at ≈−4 dB@4k** (solo 5/30 → two-look 19/30, passband-sim, 30 seeds); at **−5/−6 dB it is 0/30 even fully fed** (forced feed_k=1). The RESULTS "5/6 at −5/−6" reproduces on **its own** TurboLink/ChaseRx path (23/30, 17/30) and **does not transfer** to the flown path. Diagnosis (c): the combine genuinely does not close at −5/−6 on the anchor waveform — root cause the ~16% framing gap (anchor QAM-turbo geometry vs the denser-pilot TurboLink geometry), **not** the feed threshold (forcing every look to feed still gives 0/30) and **not** dead code (the M4 fix holds). Consequence: **do not credit Chase for the −5/−6 regime**; the competitive −5…−20 dB Memory-ARQ envelope is unmet on the current anchor. **2.x-b (feed-threshold decouple) is moot** — the regime it would help does not exist on this waveform. Closing the envelope needs a more robust anchor/control waveform (WS4), not a feed tweak. |

### 8. Protocol integrity

| | Value | Evidence |
|---|---|---|
| **Fractor** | WS0.5 fuzz corpus: **no silent loss, no deadlock, no double-owner, teardown converges.** WS2 fuzzer (post-2.5): `rechunk_delay` **0/1000** clean; `torture` 19/1000 = the pre-existing F1 `silent_loss_prefix` (xfail-pinned, not new). F2 (delayed-KEEPALIVE renege) **fixed** by the currency-gated `_ack_synced` safe point. F1 (silent truncation under retry exhaustion) **closed** by v4's `stream_complete` sentinel (pre-v4 streaming is therefore sim-only). | `sim` (property tests / fuzz) |
| PACTOR-4 / VARA | Table stakes (mature products) | — |
| **Par target** | 0.5 fuzz: zero silent loss / deadlock over the corpus; 24 h accelerated serve soak clean | — |
| **STATUS** | **MET in sim for the fuzz corpus** (zero silent loss/deadlock/double-owner; F1/F2 closed). The v4 wire (callsign / 3-bit version / burst-length announcement / `snr_q` sentinel) is the enabler for the field but is **WS3, unbuilt** — pre-v4 streaming is sim-only. The **24 h accelerated serve soak is not yet run** → **PENDING-WS7.2**. |

### 9. Compression · spectral occupancy · openness/cost · CPU/Pi-target

| Sub-dimension | Fractor | Incumbents | STATUS |
|---|---|---|---|
| **Compression** | Restored in `TurnSession` (compresses stream, flags every DATA frame); **1.74×** on a realistic 539 B ham message; PHY headline **6568 × 1.83 ≈ 12.0 kbps** (`sim`, re-measured 2026-09-23 at 2000 Bd; it read 7881 × ~1.8 ≈ 14.4 kbps at 2400) | P4 PMC ~1.9× (up to ~10 500 bps compressed); VARA ~7050/8489 bps compressed | **MET** — like-for-like uncompressed comparison holds; compressed headlines are theirs, not restated as ours |
| **Spectral occupancy** | ~**3.1 kHz** (single-carrier turbo-eq); the RF-bench/SSB-chain used a 3.1 kHz filter | P4 **2.4 kHz** @ −40 dB; VARA **2.4 kHz** (2.3 kHz used) | **BEHIND** — Fractor's occupancy is wider (~3.1 vs 2.4 kHz); a JA 3 kHz-NB cap tension is noted in the frequency plan |
| **Openness / cost** | **PolyForm Noncommercial 1.0.0** (source-available; free for amateur and other noncommercial use, commercial use licensed), Raspberry Pi + ~$3 sound card | P4 closed, SCS HW ~$1.5k; VARA closed (fee), sound card | **MET (ahead)** — source published and free to every amateur, on commodity hardware; the distinctive standing claim |
| **CPU / Pi real-time** | Ratios only (WS0.6 `cpu_budget.json`): anchor operating decode ~0.88 s at Pi-class (cpu_factor 10); a port would have to bring this to ≤~0.2 s, a **≥4× (4.4×)** speedup. That target is denominated in `M4_PER_SLOT_S = 0.07` s while the bench measured 0.334 s for one `receive_burst` — 4.8× apart and unreconciled, so it cannot currently carry a decision. Real-time feasibility is a Pi/port question and cannot be answered on this container. | Fielded real-time on their hardware | **PENDING (Phase 3 port).** The ≥4× decode requirement is a sim output, not a hope, but it rests on that unreconciled anchor; measured only if a port runs on Pi hardware. The 2026-09-13 owner gate chose the language (Rust), not a decision to port — Stage 0 is a kill gate. UNPROVEN-on-target until then. |

---

## What the owner must sign off (WS7.1)

### MET and ratifiable as-is (sim / wall-clock evidence class)

- ~~**Raw/peak rate** (dim. 1): 5554 bps > P4's 5512~~ — **withdrawn**, and it is listed under
  the wrong heading: the correction banner retired this comparison (raw vs *net*), and the
  narrowing took rung 0 to **4628.6 bps**, below P4's 5512 on any reading. Dimension 1's own
  STATUS cell reads **BEHIND**.
- **Cadence at the fast rungs + payload share** (dim. 3): 2.84 s ≤ 3 s (A2); 0.77 ≥ 0.70 (A4).
- **Protocol integrity, fuzz corpus** (dim. 8): zero silent loss/deadlock; F1/F2 closed
  (the 24 h soak still owed → WS7.2).
- **Compression, openness/cost** (dim. 9): compression restored; source-available (PolyForm Noncommercial) on commodity hardware.

Each is `sim` or wall-clock and carries the standing asymmetry caveat: proven in sim, not on
air. None reads as an incumbent-beating on-air result.

### Needs an owner amendment / decision

1. **The −17 dB establish target (dim. 4) — RESOLVED (option A shipped, ratify the amended
   target).** WS4.5 built the split-baud crawl family and **confirmed −17 establish / −20 hold
   at ≥100 seeds** (`robust_crawl_floor_confirm.md`) — option A, not the conservative retreat.
   What the owner ratifies is the **amended target as met**: error-free crawl DATA to −17 @
   ≤30 s / −20 @ ≤60 s on moderate (depth parity with P4, the cost being crawl airtime, not a
   goodput-at-depth claim). Three WS4.5 flags remain open (95 s deep CONNECT; min→max
   doppler-operand; station-side `engage_robust` trigger) — see STATUS.md.

1b. **The QRM frame-excision port (dim. 6 / QRN-QRM row) — a NEW gated proposal.** WS5.5 measured
   the shipped coherent stack breaking at 0 dB SIR (`qrm_ws5.md`); reaching the "survive 0 dB SIR
   carrier" target needs the measured `excise_narrowband` ported from `TurboLink` into
   `QAMTurboLink.demodulate` (off-by-default, receiver-only, but a PHY receive-path change → gated).
   The measurement is done; the owner decides whether to build it (needs a clean-channel
   no-regression leg across the full coherent ladder, incl. 16-QAM, first). Acquisition-stage
   carrier defense (C/S ±10 dB) is already reachable + measured.

2. **The anchor ≤3 s cadence target (dim. 3).** The anchor is 4.46 s (airtime-bound on the
   100%-cost ACK) and cannot reach ≤3 s without WS4's cheap control reply. Either accept
   ≤3 s as a **fast-rung-only** target (already met) or hold the anchor row PENDING-WS4.

3. **The delivered-goodput par claim (dim. 2).** Accept that the 2.18× uplift is a
   **vs-our-own-legacy** number, not a par number, and that a like-for-like delivered
   comparison against VARA/PACTOR (and Fractor's on-air goodput) is **owed by WS7.2/7.3** —
   no incumbent publishes a comparable delivered-vs-SNR curve to grade against today.

### Still PENDING a workstream, or UNPROVEN on air

- **Delay spread** (dim. 5): ≤2–3 ms today; >2 ms needs the WS5.2 dense-pilot frame (gate
  PENDING). 8.8 ms remains a PHY-harness capability, not flown.
- **Fast fading** (dim. 6): **MET in sim** — WS4 crawl delivers at 10 Hz (0/50, `fast_fade_ws5.md`);
  the live on-air Doppler feed (DopplerTracker → `sess.on_burst`) is the only remainder, deferred
  with the Hamlib station track.
- **QRM / co-channel carrier** (dim. 6 sub-row): coherent stack breaks at 0 dB SIR (`qrm_ws5.md`);
  the 0 dB SIR target needs the gated frame-excision port (decision 1b). Acquisition-stage defense
  is met to C/S ±10 dB.
- **Memory-ARQ / Chase** (dim. 7): the 2.x-a transfer measurement must run before any Chase
  claim; today no gain on the flown path.
- **CPU / Pi real-time** (dim. 9): the ≥4× port decode requirement is quantified but rests on
  an unreconciled anchor — denominated in `M4_PER_SLOT_S = 0.07` s against a measured 0.334 s
  for one `receive_burst`, 4.8× apart — so it cannot currently carry a decision, and it stays
  UNPROVEN-on-target until a port runs on a Pi. Reconciling it is Stage 0 work
  (`prd_rust_port.md` §9, a kill gate; the 2026-09-13 gate chose Rust, not to port).
- **Everything, on air** (all dims): every row is `sim` / `passband-sim` / bench at best.
  The real ionospheric path (Monkey #2) is the deferred frontier; the WS7.3 field campaign
  exists to close exactly the sim-vs-on-air asymmetry, testing only what a bench cannot answer
  (transceiver RX chain — AGC, crystal filter — real QRN, real dial drift, real busy-band).

### Headline

**9 dimensions graded.** MET in sim: **4 fully** (raw rate; compression/openness; fuzz corpus;
**establish/hold envelope** dim. 4 — WS4.5 confirmed −17/−20 at ≥100 seeds) + **2 partially**
(cadence — fast rungs yes / anchor no; **fast fading** dim. 6 — crawl delivers at 10 Hz in sim,
live Doppler feed deferred). BEHIND today: **delay spread** (dim. 5, adequate for the near-term
groundwave campaign, NVIS-limited), **Chase** (dim. 7), **spectral occupancy** (dim. 9), and the
**0 dB SIR QRM** sub-row (needs the gated excision port, decision 1b). PENDING a workstream:
delay spread >3 ms (WS5.2 dense-pilot, NVIS-gated), Chase (2.x-a), Pi real-time (Phase 3 port), the 24 h
soak (WS7.2). **Every row is UNPROVEN-on-air** — the field campaign is the whole point of WS7.3.

---

## Sources

Targets + program map: [`todo_from_review_2026-08-29.md`](todo_from_review_2026-08-29.md)
(WS7.1 table). Incumbent numbers: [`incumbent_curves.md`](incumbent_curves.md),
`results/incumbent_reference.json` (WS0.3, attributed). WS2 uplift:
[`prd_streaming_receive.md`](prd_streaming_receive.md) §6/§6b, `results/par_benchmark.json`.
WS4 envelope: [`prd_robust_mode.md`](prd_robust_mode.md) §7/§10, `results/robust_campaign_smoke.json`,
git 9f9f16f (directional settling finding). WS5.1 delay spread:
[`../bench_results/delay_spread_ws5.md`](../bench_results/delay_spread_ws5.md),
`results/delay_spread_bench.json`. Positioning + raw rates + evidence discipline:
[`../RESULTS.md`](../RESULTS.md), [`comparison.md`](comparison.md). Current state:
[`../ARCHITECTURE.md`](../ARCHITECTURE.md). CPU budget: `results/cpu_budget.json` (WS0.6).
