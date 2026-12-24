# PRD — Acquisition-gated receive (skip the turbo decoder when nobody is transmitting)

Status: **v4 — reconciled 2026-08-29 after the CFAR survivors-median fix (WS1 task 1.6,
review `adversarial_review_2026-08-29.md`). Shipped k = 30, default OFF
(`--acq-gate 30 --acq-gate-audit 20`); default-on is the owner's call.** Measured, M4 Max:

- ROC (§6, re-run 2026-08-29 post-CFAR-fix, 400 noise + 120 signal trials/leg): the k
  window at the **−8 dB design point** (the CI margin test + field regression's pin, not
  the superseded −6 dB rule whose k = 38.3 would gate genuine −8 dB bursts) is
  [noise-max, signal-min] = **[27.7, 33.1]**, binding at the 4 s leg (the "−8 dB" label is a
  realised **−4.66 dB flat / −3.51 dB active** — relabelled 2026-09-07, §6.5) — the deployed ~5 s
  idle window's own length (2/8/14 s legs: [18.1…19.7, 33.1]). **k = 30 is the binding
  leg's geometric mean; both margins ≈ 1.1× and window-length-dependent** — a
  window-length-aware k is the recorded design question (§10). Impulsive noise no longer
  saturates the statistic (was ~1e10 ≈ 100 % fail-open; now median 1–8, q99 ≈ 240, so
  ~1 % of static crashes still pass — bounded). The 2026-08-28 v3 numbers below this line
  predate the CFAR fix where they concern noise ratios. Steady carrier: measured much worse than
  predicted — a carrier even 10 dB *below* the signal pinned the ratio to ≈1 (0/20 CONNECT
  detections), because a tone floors the whole trace. **Resolved by an escalation ladder**
  (2026-08-28, same night): when the gate would fire, subtract spectral lines by exact
  projection (`_subtract_tones`, leakage-free — bin-nulling `excise_narrowband` was
  measured insufficient over long windows) and re-detect; a recovered preamble keeps the
  tone-free baseband for the decode too. Measured: **20/20 CONNECT detections at C/S −10…
  +10 dB**, noise and carrier-only windows still gate, clean windows never pay the cost.
  Boundary, named: C/S ≥ +20 dB (SIR −20, undecodable regardless) remains gated.
- Field IQ (§7): **17/17 real bursts** detected (faded CONNECT included);
  **0/14 false alarms** on real 28 MHz band noise; attenuated re-embedding **113/113 at
  −5, −6 and −8 dB** each.
- End-to-end (§8): gated station sim **byte-identical to baseline** — 5/5 bit-exact, same
  key-downs, same goodput.
- CPU (M4 Max, ratios per the timing discipline): IDLE 8 s/9-slot window 0.507 → 0.049 s
  (**10×**); in-session field-shape window 0.734 → 0.160 s (**4.6×**, via the slot-extent
  bound); 518-test suite green. Pi numbers remain unanswered (Phase 3 port track).

Review fallback rule (adopted, v2): if the ROC had overlapped at −6 dB, no default-on —
misses are channel-correlated, not i.i.d.; a peer below the detection floor is unreachable,
and the shared coherent preamble leaves no rescue beneath it. The measured window made the
rule moot for AWGN; fading pulls the in-session margin (see v3 below), which is why the
window gate is IDLE-only.

**v2 changes from review:** CFAR threshold instead of an absolute constant (F8); zero-miss
criterion extended to −6 dB, the Chase-proven region (F2); audit mode — every Nth
gate-eligible window runs ungated so field misses are observable (F8); three pre-existing
defects land first, ungated, so the gate is measured against a working baseline (F3, F11);
`np.convolve` kept — the oaconvolve swap would invalidate existing bit-exactness results and
is filed separately for the Pi track (F7, F12); ROC upgraded per F4/F5/F6/F9; station-sim
merge gate added (F11); mixed-deployment note (F10); Pi numbers flagged unanswered (F12).

**v3 change, forced by the §8 sim gate:** the first gated sim run cost 6 → 11 key-downs at
+6 dB — two windows holding *decodable* bursts measured CFAR ratios 23.5 and 25.4, far
below the AWGN −6 dB minimum of 70, because **fading decorrelates the Schmidl-Cox repeats
between blocks**: the metric degrades with Doppler spread, not just SNR, which the
AWGN-only ROC could not see. Final mechanism is therefore two-tier, which is review F1's
proposal executed fully:

- **Window-level CFAR gate fires only in IDLE** (`AdaptiveLink.receive(..., idle=...)`,
  state supplied by the station, which owns the session). That is where the field cost
  lived (~430 idle windows) and where a miss is cheapest (one retried CONNECT, bounded).
- **In-session windows are never window-gated.** Their saving comes from a **per-slot
  extent bound** inside `receive_burst`: after acquisition locks, slots whose energy sits
  at the window's own floor are skipped — guarded by a bimodality test (some slots must be
  ≫ floor), so at deep SNR, where per-slot energy is flat, *every* slot decodes exactly as
  today. The extent bound never makes a presence decision; it bounds a burst it already
  found. Re-run sim gate: 5/5 bit-exact, key-downs restored to the ungated counts.

## 1. Problem, measured

The first v0.03 field contact ([`../bench_results/ota_10m_field_v03.md`](../bench_results/ota_10m_field_v03.md))
showed the receive path spending its time decoding **silence**: every listen window walks
9–14 slots through the full turbo demodulator, and when silent it does it **twice** (expected
rung, then anchor rescue) — ≈1.3 s on an M4 Max, ≈3.3 s on an M2 Pro, against a 0.2 s
effective compute budget (0.5 s slot − 0.3 s PTT allowance). Consequences on air: an 8.4 s
turn cadence (design ~2.5 s), 2-of-10 decode rates both directions, three RF collisions. A
real burst decodes in ~70 ms — the waste is ~95 % of the receive path's work. On the
deployment targets this matters more, not less: the project's stated TNC is a Raspberry Pi 4,
and operators run older hardware still.

## 2. Baseline copied

Every HF incumbent gates its heavy demodulation on a cheap always-on detector: ARDOP runs a
leader/busy detector and only decodes after it fires; PACTOR's synchronous cycle syncs on a
header before data demodulation; VARA behaves the same way on its channel-busy detection
([`prior_art_arq.md`](prior_art_arq.md)). Nobody demodulates noise at full depth. Fractor
already computes the detection statistic these designs need — the **Schmidl-Cox normalized
correlation peak** (`OTARxInfo.metric` ∈ [0, 1], `modem/acquisition.py`) — on every window,
and then ignores it.

## 3. The improvement on that baseline

Two properties the incumbents' detectors lack, both already in hand:

- **A calibrated evaluator.** The 4 kHz-referenced bench can measure the detector's ROC —
  false-alarm rate on noise vs missed-detection rate at any SNR — instead of hand-tuning a
  squelch. The threshold ships with its measured operating point.
- **A real-path validation set.** The field IQ (`results/field_s2_400m/`, 103 s at 768 kS/s)
  contains 20 genuine bursts — including one CONNECT that aired **in a fade** and still
  decoded — plus ~80 s of genuine 28 MHz band noise between them. The gate must pass all 20
  and fire on ~none of the quiet stretches, on real data, before it ships.

## 4. Design

### 4.1 Mechanism (receiver-only; no wire change)

`OTALinkConfig` gains `acq_gate_k: float | None = None` (None = off, current behaviour).
The threshold is **CFAR-style, per window** (review F8): the detection statistic is the
metric-trace **peak over its own trimmed median** (peak neighbourhood excluded), and the
window is gated when `peak < acq_gate_k × median`. This self-calibrates across window
lengths and real (non-AWGN) band noise, controls false alarm without encoding today's
breakpoint as a constant, and lets miss behaviour degrade with physics rather than policy.
`receive_burst` splits its acquisition:

1. **Detect** (cheap): downconvert + one matched filter + `estimate_cfo_timing` → the
   metric trace's peak and trimmed median (both new, cheap outputs).
2. If `acq_gate_k` is set and the CFAR test fails: return `([None] × n_frames, info)` with
   `info.gated = True` — **no fine timing, no per-slot demodulation, no SNR estimate**.
3. Otherwise: continue exactly as today (de-rotate, re-filter, fine timing, slot walk).

`AdaptiveLink.receive` treats `gated` as authoritative for the whole coherent family: the
acquisition preamble is **shared across all coherent rungs** (same `ls=16, m=16` PN from one
`OTALinkConfig`), so one detection decision covers the expected rung *and* the anchor —
**the anchor rescue is skipped on a gated window**. On a non-gated window that fails to
decode, the anchor rescue runs as today (the gate must not change any behaviour past
detection). The link exposes `gate_skips`, the last peak/median pair, and an **audit mode**
(`acq_gate_audit_n`: every Nth gate-eligible window runs the full ungated path and logs
whether the gate would have erred) — so field misses are observable, never silent. The
station logs all of it per window.

**Why gating every window is acceptable (review F1):** the gate's detection floor (≈−12 to
−14 dB@4k by preamble geometry, measured in §6) sits far below the deepest *decodable* live
operating point (breakpoint ≈−5 dB solo, ≈−6 dB with Chase). Provided §6 confirms ~zero
miss down to −6 dB, no session the decoder could have carried can be blocked by the
detector. The audit mode is the running check that this stays true in the field. Should the
coherent ladder ever reach deeper than the detection floor, the CI margin test (§6.5) fails
loudly rather than letting the gate become a silent ceiling.

### 4.2 The detector's cost, and the weak-hardware budget

The detect pass reuses work the ungated path does anyway: downconvert, the **first** matched
filter (`mf0`), and `estimate_cfo_timing` — a gated window then stops; a passing window
continues with zero duplicated work. `np.convolve` is **kept** (review F7): swapping to FFT
convolution touches the decode chain (`mf` feeds fine timing and the equalizer) and would
invalidate every existing bit-exactness result until the full regression suite is re-run —
filed as a separate, measured change on the Pi track. Consequence, stated honestly (F12):
on a Raspberry Pi the detect pass itself (two O(N·401) direct convolutions per *ungated*
window today; one for a gated window) is likely already over the 0.2 s compute budget —
**Pi real-time remains a port question and cannot be answered on this machine**. What the
gate delivers on weak hardware is the removal of the 9–14 turbo decodes per silent window —
the dominant term everywhere measured — not a Pi real-time guarantee.

### 4.3 Choosing k (the CFAR multiplier)

The asymmetry is explicit: a false alarm costs ~0.1–0.2 s of CPU (one wasted decode pass);
a missed detection costs a retransmit cycle at best and — because misses are
channel-correlated — an unreachable peer at worst. `k` is therefore chosen conservative-low
from the §6 sweep: the largest k with **zero misses at −6 dB** across all window durations
and both noise legs (AWGN + impulsive), then validated on the attenuated-real-burst leg
(§7). If no such k beats ~1 % false alarm on noise, the gate ships **default-off** and the
finding is recorded; there is no publish-the-miss-rate fallback.

### 4.4 Scale invariance

`metric = |P|²/R²` is invariant to input gain, so the gate is unaffected by audio level,
radio AGC state, or codec volume — the failure modes this field day actually produced.
The near-silence guard in `estimate_cfo_timing` is **changed from max-relative to
median-relative** (pre-work defect fix, review F5): the current `R < 0.5·max(R)` cut lets a
single ~50 ms static crash veto the true preamble's metric across the whole window —
a guaranteed miss mechanism on real 28 MHz band noise, invisible to AWGN testing. A
median-relative floor preserves the guard's 0/0 purpose without letting one loud event
zero everything else.

### 4.5 Pre-work: three defects that land first, ungated (review F3, F11)

Measuring the gate against today's code would measure it against a broken baseline:

1. **Chase accumulator poisoning** — every silent window feeds noise LLRs into
   `_combiners[slot]`, which never expire; the responder's ~430 idle windows buried every
   low slot index in garbage, so the first real look combined against a mountain of noise.
   (The gate then prevents re-poisoning; the defect fix stops the mechanism.)
2. **Cross-rung slot aliasing** — `_combiners` is keyed by slot only; a rate change mid-slot
   sums two different codes' LLRs, and a codeword-length mismatch raises an uncaught
   `ValueError` in a live station. Key by `(rung, slot)`.
3. **`_reported_snr` corrupted by silence** — `_decode_at` stores the SNR estimate even when
   nothing decoded, so noise-vs-noise garbage shifts `rx_rung` off what was actually sent.
   Condition the update on ≥1 decoded frame.

## 5. Cost, risks, what it forecloses

- **Wire:** nothing. Receiver-only; either end may run it alone.
- **Risk 1 — missed detection at deep SNR.** The S&C preamble is designed to be found below
  the audible floor, but "designed to" is a hypothesis; §6 measures it. Known hard case: the
  field's faded CONNECT (§7).
- **Risk 2 — noise-metric drift with real-world interference.** A steady carrier or FT8-like
  tone in-channel could raise the noise metric (self-similar signal!). S&C correlates at lag
  `ls` — a pure carrier is self-similar at *every* lag and will score high. **The gate will
  pass steady carriers to the decoder**, which then fails CRC as today — cost is CPU on a
  busy channel, not correctness. Measured in §6 with a carrier-in-noise case; if a busy
  channel pins CPU at today's cost, nothing got worse.
- **Risk 3 — floor family not covered.** The non-coherent floor rungs use different
  acquisition; they keep today's behaviour. Documented, out of scope (their frames are
  162–5184 s — never in a live turn loop).
- **Forecloses:** nothing. `acq_gate=None` restores today's path bit-for-bit.

## 6. Merge gate — the ROC sweep (`scripts/run_acq_gate_roc.py`)

Synthetic legs, 4 kHz-calibrated AWGN convention. Window axis in **seconds** (review F9:
slot counts alias ~5× in duration across rungs), swept to the true `_recovery_listen`
maximum computed from the turn config.

1. **Noise-only**, AWGN: false-alarm rate vs `k` per window duration. Tail treated
   properly (review F4): ≥20 k windows per duration *or* a Gumbel fit to the peak/median
   statistic with a goodness-of-fit check — one statistic, used consistently everywhere.
2. **Noise + impulses** (review F5): repeat leg 1 with static-crash impulses (10–50 ms,
   3–20× floor energy) — both the false-alarm side (impulses through the RRC are
   self-similar at lag < filter span) and the miss side (the energy-guard fix) are measured.
3. **Frame-in-window** at SNR@4k ∈ {−10, −8, −7, −6, −5, −4, −2, 0, +4, +12}: detection
   rate vs `k`. The sweep continues **below** the pass region until detection collapses —
   the collapse point is published in RESULTS as the named detection floor of this preamble
   geometry (review F8).
4. **Carrier interferer**: steady carrier ± noise (documents Risk 2's false-alarm cost).
5. **CI margin test**: an automated test asserting the shipped `k`'s detection floor sits
   ≥3 dB below the deepest live-ladder breakpoint, so any future deeper rung breaks the
   build instead of silently hitting the gate (review F8).
6. **CPU**: station-realistic silent window, gated vs ungated, and detect-pass alone —
   ratios with platform named. Pi numbers are *not* claimed (review F12).

Pass criteria: a `k` exists with **0 misses at −6 dB** (the Chase-proven region, review F2)
across all durations and both noise legs, false alarm ≤1 % at the longest window, and CPU
on silent windows down ≥10×.

### 6.5 Relabel record — the ROC's signal legs (2026-09-07, runbook step 1)

`results/acq_gate_roc.json` (2026-08-31) was generated with the pre-P1 noise line, which scaled
48 kHz audio noise by a 4000/2400 symbol-rate factor instead of `(fs/2)/4000`: every signal leg
ran **+3.34 dB hotter than its label** on the flat-power basis, **+4.49 dB** on the active-power
basis the script now uses (the anchor burst is 23.2% silence). The noise legs, the CFAR ratios
and the k windows are unaffected, so this is a **pure relabel, no re-run**: the artefact carries a
`relabel_2026-09-07` block with the realised SNR of every leg. Tripwire held
(`signal_min_at_-8 = 33.06` vs `noise_max = 27.73`). Consequences:

- The design point "−8 dB" is a realised **−4.66 dB flat / −3.51 dB active**; the published
  detection floor "≈ −8.5 dB@4k" is **≈ −5.2 / −4.0 dB@4k**.
- The CI margin test's premise (§6 item 5: the floor ≥ 3 dB below the deepest live breakpoint,
  −5 dB) does not hold: the margin is **≈ 0.2 dB flat, −1.0 dB active**.
- **The gated question this surfaces, and does not answer:** no k satisfies §6 at a *true*
  −8 dB@4k. The −12-label leg (realised −8.66 / −7.51 dB) reads signal-min 7.66 against
  noise-max 27.73; interpolated to a true −8 dB the signal minimum is ≈ 8.6. Either the design
  point moves up to what the geometry delivers, or the preamble geometry changes (§10's
  window-length-aware k does not close a 3.6× gap). Owner's call; §1's status bullet stands
  until then.

## 7. Merge gate — the field-IQ regression (with teeth — review F6)

The 20 captured bursts decode at +12.6…+20 dB, so passing them tests little. Two legs:

1. **As-captured**: 20/20 bursts clear the gate; the ~80 s of quiet stretches produce
   ~zero gate-passes (real-band false-alarm rate).
2. **Attenuated re-embedding**: real bursts scaled down and re-embedded into the real
   captured band noise at −5 / −6 / −8 dB SNR@4k, ≥100 embeddings per point → detection
   rate vs `k` on a real preamble through a real radio chain in real noise. The synthetic
   ROC does not override this leg.

## 8. Merge gate — end-to-end (review F11)

`run_station_sim.py` with the gate **on** must stay 5/5 bit-exact with a clean close — the
detector legs test the statistic; only this tests the modified control flow (`gated`
propagation, anchor-skip, the no-SNR path into `sess.on_burst`). Existing turn tests and
the IDLE-responder regression must pass unchanged.

## 9. Deployment note (review F10)

Field runs should run the gate on **both ends or neither**: a gated end replies in ~ms where
an ungated end adds 1.3–3.3 s of variable latency — larger than the engineered
seize-timeout asymmetry, so mixed deployment re-opens the simultaneous-seize case during
transition. (The gate does not shorten listen windows — `dev.record` blocks regardless — it
removes post-window latency, restoring the timing regime the sim gate validated.)

## 9a. Gate record — the reported SNR's noise-bandwidth convention (P2 2.11)

**Status: awaiting the owner's go/no-go.** Built and green in the tree; the falsifier is a rig
step, not a sim gate, and is written up as the pre-step to the Stage-2 power sweep
(`field_campaign_v03.md` §"Calibration first").

**What changes.** `modem/snr.py`'s `estimate_snr4k_db` gains `noise_band_hz=`. Given a band it
measures `N0` as the mean Welch PSD there instead of assuming `σ²/(fs/2)`, and the three call
sites — `modem/otalink.py` (coherent: `carrier_hz ± symbol_rate/2`, i.e. the RRC's own −3 dB
band, since `|H(1/2T)| = 1/√2` at every roll-off), `modem/floor_otalink.py` and
`modem/split_baud.py` (`FSKPassband.occupied_bw_hz()`) — now pass one. This is the **default**,
not a flag: a default-off correctness fix is how the orphan class grows, and "keep the old
default" is not the conservative choice here because the old default is wrong on every real
capture in the repo, in a direction the equipment does not predict (+9.5 dB modelled through an
SSB filter at fs 48000; **−2.65 dB** on this repo's own Digirig card gaps, which are coloured,
not white).

**Why it needs a gate.** `snr_q` is the sole input to `AdaptiveLink._rung_for` on air, so this
changes what the byte on the wire *means* and therefore which rung the peer selects. Measured
error under the old convention: **1–2 rungs high above +10 dB@4k and 9–10 rungs high below
+2 dB@4k** — worst exactly where Fractor's deep-SNR claim lives.

**Why no sim gate can see it.** The in-band value is only believed when it differs from
flat-to-Nyquist by more than its own sampling spread (4σ of `4.343/√(B·T)`); the bench's AWGN is
generated white, so on every simulated capture the two agree and the flat number is returned
**bit-identically**. `test_in_band_psd_matches_the_flat_formula_on_white_noise` pins that with
exact equality. No `RESULTS.md` row, acceptance gate or curve moves.

**Where it does not reach.** The gate's threshold is 4σ of the in-band measurement's own spread,
and for the floor family that threshold exceeds the bias: B·T ≈ 124 (`floor_otalink`) → 4σ =
1.56 dB, B·T ≈ 20 (`split_baud`) → 4σ = 3.91 dB, against a ≈ 1 dB effect at fs 4000–8000. Those
two call sites pass the kwarg and get the flat form back; **only the coherent family (B·T ≈ 700,
~60σ) is corrected.** A longer gap or a wider band is the only way to bring the floor rungs in;
neither is proposed here (P2 review must-fix 5 corrected Lane D's "rarely fires" to "inert").

**Evidence class.** The +9.5 dB figure is `sim` (a modelled Butterworth-6 300–2700 Hz filter on
the flown PHY, rungs 0 and 8) until step 4 of the calibration pre-step yields an `RF-bench`
number. `modem/tests/test_otalink.py::test_reported_snr_survives_an_ssb_receive_filter` is the
fails-before/passes-after test and reproduces the +9.52 dB defect when the correction is disabled.

**If the owner declines**, the kwarg stays and the three call sites drop it; Lane C's 2.10(b)
(deriving the decoder's `noise_var` from `info.snr4k_db`) must be deferred with it, since it
would otherwise propagate a +9.5 dB bias into the LLR scale on a real receiver.

## 9b. Gate record — CFO wrap-candidate resolution, default on (P2 2.7)

**What changes.** `OTALinkConfig.cfo_wrap_candidates = 1`: after Schmidl–Cox acquisition the
receiver de-rotates a short window by the estimate and by its ±1 aliases (±`fs/(Ls·sps)` =
±150 Hz), matched-filters that window only, and keeps the alias with the largest fine-timing
correlation. `OTARxInfo.cfo_capture_hz` (75 Hz) and `cfo_wrap_resolved` report it.

**Why it needs a gate.** It is a receiver-side change on the acquisition path of every coherent
frame: 90/120/150/−120 Hz dial offsets now decode where they wrapped silently before (+120 Hz read
−32.9 Hz at metric 0.982); inside ±75 Hz the result is bit-identical with the scan off, by
construction (the winning alias is re-run on the full capture). The cost is real: **0.54× / 0.98× /
0.85× of one `receive_burst` per frame at rungs 8 / 3 / 0** (laptop, `process_time`, threads
pinned, 5 reps, dial 0 Hz, SNR@4k 20 dB), i.e. 10% of a 16-frame rung-0 burst — 2–3× the design
memo's estimate, whose denominator was the cloud container's slower decode. Two levers measured,
not shipped: drop the confirmation pass (≈ ¼ of the cost; forfeits bit-identity by construction),
or stride the ranking loop by 4 (40.0 → 12.9 ms; argmax margin unchanged, 5.26× at 20 dB, 2.86×
at −3 dB@4k).

**Evidence class.** `sim`, on the flown PHY; no on-air capture with a >75 Hz offset exists yet.
`modem/tests/test_otalink.py::test_cfo_beyond_the_capture_range_decodes` is the
fails-before/passes-after test.

**If the owner declines**, set the default to 0; the instrumentation fields stay.

## 10. Out of scope, named — plus recorded cleanups from the night-shift review

Recorded, not yet done (review 2026-08-29): the ~22-line gate-escalation block is
duplicated between `receive_burst` and `receive_burst_fs` (factor into one helper — the
`would_gate` probe already encapsulates the decision half); `Frame.robust` is a python-side
flag whose invariant survives only along object identity (the cleaner carrier is the
transmit call — make a mixed burst unrepresentable rather than a ValueError);
`_subtract_tones` deserves modem-level numerical tests of its own docstring claims and a
possible move to `modem/excision.py`; the acquisition energy guard's strong-hum residual
(energy cannot separate a floor-level preamble from an above-floor coherent tone) is
documented in `modem/acquisition.py` — the mitigation is wiring tone subtraction into
ungated in-session acquisition, gated on its own measurement.

LDPC early-exit on hopeless LLRs; floor-family gating; the Phase 3 port and the
oaconvolve/oscillator-precompute perf items (Pi track); revisiting the 0.3 s PTT allowance
inside the 0.5 s slot (turn-protocol constant — separate PRD if touched); the slot-police
telemetry keying (review F13 — `timing` log entries gain a `gated` flag so `worst_span`
keeps naming the port debt on windows that actually decoded).
