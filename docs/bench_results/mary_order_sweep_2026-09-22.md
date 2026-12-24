# How much M-ary is left? — the payload order sweep, m = 8 → 64

**Evidence class:** `passband-sim` (real generated audio, `channel_sim` Watterson
`ccir_moderate`, **own acquisition — never genie**). **Date:** 2026-09-22.
**Harness:** `scripts/run_mary_order_sweep.py`, legs `geometry` / `sanity` / `sweep` /
`bandwidth` / `keydown` / `wav` / `decode`; raw rows in `results/mary_order_*.json`
(`results/` is git-ignored, as it was for the predecessor).
**Baseline:** the winner of
[`midladder_split_acq_2026-09-22.md`](midladder_split_acq_2026-09-22.md) — 56.68 bps at a
−10.0 dB@4k floor, FER 0.070, 25.51 s key-down, 1943 Hz at −26 dB. This harness reproduces
it (FER **0.070** at −10 dB, 128 seeds, floor −10.0, 1943.4 Hz) — the same message and
channel seed construction on the same waveform, so it is a reproduction and not an
agreement. That is the cross-check every number below rests on.

## The verdict, first line

**About half of the theory is there, and m = 32 has almost all of it.**
`docs/reference/prior_art_phy.md` §2 computes **2.34 dB** from m=8 to m=64 on AWGN at
P_b = 1e−5. Measured on `ccir_moderate` at a **held** 56.5–56.9 bps and a **held**
25.5 s key-down, through the rung's own acquisition, 128 seeds a point, arms seed-paired:

| step | theory (AWGN) | measured (`ccir_moderate`) | fraction | paired evidence |
|---|---|---|---|---|
| m8 → m16 | 1.02 dB | **0.37** | 36% | 125/36 discordant, **p = 1.0e−12** |
| m16 → m32 | 0.75 dB | **0.54** | 72% | 98/47, **p = 2.8e−05** |
| m32 → m64 | 0.58 dB | **0.14** | 24% | 52/27, p = 0.0066 |
| **m8 → m64** | **2.34 dB** | **1.08** | **46%** | |
| *of which m8 → m32* | *1.77 dB* | ***0.91–1.01*** | *51–57%* | *512 seeds: **p = 4.9e−35***  |

Read the last row against the one above it: **m = 32 delivers 87% of everything M-ary
has to give here, at the deployed `fs = 4000`.** m = 64 adds 0.14 dB and costs a doubled
sample rate and 1.64× the decode. Take m = 32 and stop.

The dB figures are differences of the FER = 0.10 crossings in the tables below, read off the
phase-continuous arms; the m8 end is the shipped baseline, which cannot be continuous. That
asymmetry is worth ≤0.11 dB — measured, in "Two clean negatives" below. Each step is
measured **within one sample rate**: m8→m16 and m16→m32 at `fs = 4000`, m32→m64 at
`fs = 8000`, because the seed pairing does not cross a sample rate.

**And a second finding, which is worth more than the first.** The baseline's occupied
bandwidth is not what it looks like. **1943 Hz at −26 dB around an 840 Hz tone comb** is
~1100 Hz of *symbol-clock splatter* — a ladder of discrete lines at exact multiples of the
payload baud, radiated because the modulator restarts each symbol's phase. Put the payload
comb on the 1/T grid and snap its lowest tone to a whole number of cycles per symbol and
the ladder disappears, **for no FER** (paired: neutral at m=32 and m=64, and *better* at
m=8, p = 2.7e−04). The same m=8 payload then measures **586.9 Hz** — 3.3× narrower at an
identical rate and key-down, and paired over the whole sweep it is **better, not worse**
(73 vs 37 discordant, p = 7.7e−04), even though its declared floor lands a dB shallower on
a 1 dB grid.

## Sanity first — the known-good input

`--leg sanity`, **all 11 arms × 32 seeds at +10 dB@4k: FER 0.000 on every one**, `acq_ok`
1.000, median timing error 1–2 samples (`results/mary_order_sanity.json`,
`all_error_free: true`). No number below comes from a harness that has not decoded a
known-good input.

## The geometry, and why it is not "raise `fs`"

Two walls bound the payload order, and neither is the sample rate:

* **Nyquist.** `m` tones from `f0` at spacing `s` reach `f0 + s·(m−1)`. At the shipped
  `s = 120` Hz the order caps at **m = 8** (top tone 1140; m = 16 would sit at 2100, past
  Nyquist at `fs = 4000`). That is the wall the predecessor hit.
* **Orthogonality.** Non-coherent M-FSK tones are orthogonal for `s ≥ 1/T`, and *exactly*
  orthogonal at `s = k/T`.

At the mid-ladder payload baud of 57.143 the shipped comb is **2.1× wider than
orthogonality needs** — and at a fixed info rate the baud *falls* as the order rises
(m = 64 carries 6 bits a symbol, so it keys at 57.143·3/6 = 28.571 Bd), which narrows the
minimum again. Spending that slack instead of bandwidth:

| arm | m | fs | payload baud | spacing | s·T | top tone | info bps | key-down |
|---|---|---|---|---|---|---|---|---|
| `m8-shipped` | 8 | 4000 | 57.143 | 120.000 | 2.1 | 1140.0 | 56.68 | 25.51 s |
| `m8-narrow` | 8 | 4000 | 57.143 | 57.143 | 1.0 | 742.9 | 56.68 | 25.51 s |
| `m16` | 16 | 4000 | 43.011 | 43.011 | 1.0 | 946.2 | 56.88 | 25.45 s |
| `m16-wide` | 16 | 4000 | 43.011 | 86.022 | 2.0 | 1591.4 | 56.88 | 25.45 s |
| **`m32`** | **32** | **4000** | **34.188** | **34.188** | **1.0** | **1367.5** | **56.51** | **25.56 s** |
| `m32-fs8k` | 32 | 8000 | 34.188 | 34.188 | 1.0 | 1367.5 | 56.51 | 25.56 s |
| `m64` | 64 | 8000 | 28.571 | 28.571 | 1.0 | 2114.3 | 56.68 | 25.51 s |
| `m8-fs8k` | 8 | 8000 | 57.143 | 57.143 | 1.0 | 742.9 | 56.68 | 25.51 s |

Three more arms are swept and are not in that table: `m8-narrow-d`, `m32-d` and `m64-d` are
the same geometry with `f0` left at the shipped 300 Hz — the phase-**d**iscontinuous
controls for the snap described below.

**m = 16 and m = 32 are free at the deployed `fs = 4000`.** They cost tone-comb slack, not
sample rate. Only m = 64 needs `fs = 8000`, because 64 tones at the orthogonal minimum span
1800 Hz and reach 2114 Hz against a 2000 Hz Nyquist.

Info rate spreads **0.65%** and key-down **0.4%** across every arm, so an arm-to-arm floor
difference is an *order* difference. `--leg geometry` asserts that, plus: every comb inside
Nyquist, every `s·T = 1` comb **exactly** orthogonal (Gram matrix = I to 1e−9), and the
acquisition preamble **bit-identical on every arm**.

### The preamble is bit-identical, including at fs = 8000 — asserted, not claimed

The L192 `m=2` pre-baud-23.8095 preamble is the only component in this project with
`real-HF` evidence (12 frames bit-exact to 8294 km, 2026-09-21), so it is untouched. At
`fs = 8000` the harness pins `pre_baud = 4000/168` so `_drift_free_pre_baud` snaps to
`sps = 336` — exactly twice the fs=4000 rung's 168 — rather than the 332 (24.096 Bd) a bare
`pre_baud = 24.0` would have chosen. The emitted preamble is then the fs=4000 stream at
twice the sample rate, sample for sample. `modem/tests/test_split_baud.py` keeps all three
**shipped** crawl rungs byte-for-byte unchanged at both `fs` values, and
`scripts/tests/test_mary_order_sweep.py` holds the fs=8000 identity per arm.
**Those tests are green.**

## The curves (128 seeds/point, `ccir_moderate`, own acquisition, seed-paired)

At `fs = 4000` — `results/mary_order_sweep128_fs4000.json`, 6272 trials:

| arm | −8 | −9 | −10 | −11 | −12 | −13 | −14 | floor | FER 0.10 crossing |
|---|---|---|---|---|---|---|---|---|---|
| `m8-shipped` | 0.000 | 0.016 | **0.070** | 0.312 | 0.750 | 0.961 | 1.000 | −10.0 | −10.12 |
| `m8-narrow-d` | 0.016 | 0.039 | 0.109 | 0.312 | 0.711 | 0.914 | 0.992 | −9.0 | −9.87 |
| `m8-narrow` | 0.016 | 0.031 | 0.102 | 0.219 | 0.602 | 0.875 | 0.984 | −9.0 | −9.98 |
| `m16` | 0.000 | 0.008 | 0.031 | 0.172 | 0.477 | 0.750 | 0.977 | −10.0 | −10.49 |
| `m16-wide` | 0.000 | 0.008 | 0.039 | 0.164 | 0.492 | 0.789 | 0.961 | −10.0 | −10.49 |
| `m32-d` | 0.008 | 0.008 | 0.008 | 0.070 | 0.320 | 0.719 | 0.953 | −11.0 | −11.12 |
| **`m32`** | 0.000 | 0.008 | **0.008** | **0.094** | 0.289 | 0.688 | 0.930 | **−11.0** | **−11.03** |

At `fs = 8000` — `results/mary_order_sweep128_fs8000.json`, 3584 trials. **Gains here are
read against `m8-fs8k`, never against an fs=4000 arm**: `make_profile(..., fs=fs, seed=s)`
draws a different fade at 4000 and 8000, so the seed pairing does not cross a sample rate.

| arm | −8 | −9 | −10 | −11 | −12 | −13 | −14 | floor | FER 0.10 crossing |
|---|---|---|---|---|---|---|---|---|---|
| `m8-fs8k` | 0.000 | 0.008 | 0.055 | 0.242 | 0.578 | 0.859 | 0.977 | −10.0 | −10.24 |
| `m32-fs8k` | 0.000 | 0.008 | 0.023 | 0.070 | 0.234 | 0.727 | 0.938 | −11.0 | −11.18 |
| `m64-d` | 0.000 | 0.008 | 0.031 | 0.055 | 0.227 | 0.570 | 0.930 | −11.0 | −11.26 |
| `m64` | 0.000 | 0.008 | 0.016 | 0.047 | 0.211 | 0.609 | 0.914 | −11.0 | −11.32 |

**m8 → m32 measures 0.91 dB at fs=4000 and 0.94 dB at fs=8000** — the same lever, measured
twice against two independent fade populations. That agreement is the reason the m32 → m64
step (0.14 dB, one population) can be quoted at all.

**The floor is read contiguously from the top.** A lucky deep point under a failing one is
not a floor — the crawl family's boundary-fragility lesson from
`robust_crawl_floor_confirm.md`. The `FER 0.10 crossing` column is a **linear interpolation
between the two bracketing swept points**, because the 1 dB grid quantises a floor to 1 dB
and the differences under test are 0.14–0.54 dB. Quote it with its grid; it is arithmetic
on the table to its left, not a separate measurement.

### The winner at 512 seeds — 32 is not a screening artefact

The predecessor's 32-seed order **inverted** at 128 (its leader rose to 0.117 and missed
while the runner-up fell to 0.070 and passed), so the winner is confirmed at four times the
sweep's seed count, paired against the baseline on the same fades
(`results/mary_order_confirm512.json`, 3072 trials):

| arm | FER −10 | FER −11 | FER −12 | floor | FER 0.10 crossing |
|---|---|---|---|---|---|
| `m8-shipped` | 0.0742 | 0.318 | 0.723 | −10.0 | −10.11 |
| **`m32`** | **0.0117** | **0.0762** | 0.279 | **−11.0** | **−11.12** |

**+1.01 dB**, against +0.91 at 128 seeds. The paired counts are not close: at −11 dB the
baseline failed on **126** seeds where m32 did not, against **2** the other way
(p = 4.9e−35); at −10 it is 33 against 1 (p = 4.1e−09).

**The two floors are declared on identical statistical footing.** m32 at −11 dB is
39/512 = **0.0762**, 95% CI **[0.055, 0.103]**; the baseline at its own −10 dB is
38/512 = 0.0742, CI [0.053, 0.101]. Both point estimates clear the 0.10 gate and both
intervals graze it — this rung is exactly as well-supported at −11 as the shipped one is at
−10, and no better. One dB deeper at −10 dB, m32 runs **0.0117**, a sixfold margin.

### Acquisition is not the limiter, again

`acq_ok` — timing within a quarter payload symbol of truth — is **1.000 at every SNR on
every arm, down to −14 dB**, three dB below the deepest payload floor. The predecessor's
finding holds at every order: the preamble is acquisition-rich and the payload is the sole
limiter. Detection is measured here rather than asserted; the predecessor's `detect` column
was `isfinite(metric)`, which is true by construction.

## Two clean negatives that license the geometry

Both are what make m ≥ 16 possible, so both had to be shown to cost nothing.

**1. Comb width is not a lever.** Narrowing m=8 from the shipped 120 Hz to the orthogonal
minimum 57.143 Hz, both arms phase-discontinuous: pooled over 7 SNRs, **52 vs 50 discordant
pairs, p = 0.92.** Doubling m=16's comb from 645 to 1291 Hz, the same test: **38 vs 43,
p = 0.66.** Nothing, in either direction, at either order. That is what `modem/fsk_floor.py`
predicts for energy detection — the wrong bins hold noise only, so extra spacing buys no
per-bit diversity — and it is now measured rather than inherited.

**2. The phase snap is free, and at m=8 it helps.** Moving `f0` to a whole number of cycles
per symbol, comb and order held:

| order | pooled discordant (disc./cont.) | p | FER 0.10 shift |
|---|---|---|---|
| m = 8 | 59 / 25 | **2.7e−04** | +0.11 dB |
| m = 32 | 34 / 25 | 0.30 | −0.09 dB |
| m = 64 | 29 / 27 | 0.89 | +0.06 dB |

Never worse than neutral, significantly better at m=8, and the magnitudes are ≤0.11 dB
against a −26 dB width that falls **2.9× at m=8, 1.5× at m=32 and 1.8× at m=64**.

**Taken together at m=8** — narrow comb *and* snap, the full geometry change, paired
directly against the shipped waveform: **73 vs 37 discordant, p = 7.7e−04 in the new
geometry's favour**, at 3.3× less bandwidth. Its *declared* floor is still a dB shallower
(−9.0 against −10.0), because the two curves cross near the gate and its −10 dB point is
**0.102 — one frame out of 128 above the 0.10 line.** Both facts are true and the note
reports both; that is what a 1 dB grid and a hard threshold do to a curve.

## Occupied bandwidth — and where the baseline's 1943 Hz actually comes from

`--leg bandwidth`, off the **real generated payload audio**, ≥40 000 symbols of continuous
modulation — never one keyed burst (the 2026-09-20 error). Welch `nperseg` scales with `fs`
so every arm is measured at the same 0.977 Hz resolution. Jurisdiction stated, per
CLAUDE.md: the USA measures the **−26 dB** width (47 CFR §97.3(a)(8)) and §97.307 caps data
at **2800 Hz** on 160–10 m.

| arm | tone comb | **−26 dB** | 99% power | −3 dB | PAPR | ≤2800 |
|---|---|---|---|---|---|---|
| `m8-shipped` (the baseline) | 840 Hz | 1943.4 | 1315.2 | 858.4 | 2.98 | yes |
| `m8-narrow-d` | 400 Hz | 1715.8 | 742.5 | 171.9 | 2.95 | yes |
| **`m8-narrow`** | 400 Hz | **586.9** | 466.5 | 400.4 | 3.01 | yes |
| `m16` | 645 Hz | 872.1 | 688.9 | 645.5 | 3.01 | yes |
| `m16-wide` | 1291 Hz | 1515.6 | 1333.1 | 1291.0 | 3.01 | yes |
| **`m32`** | **1060 Hz** | **1342.8** | 1087.0 | 1070.3 | 3.01 | **yes** |
| `m32-d` | 1060 Hz | 1950.2 | 1187.5 | 479.5 | 2.98 | yes |
| `m8-fs8k` | 400 Hz | 586.9 | 466.6 | 400.4 | 3.01 | yes |
| `m32-fs8k` | 1060 Hz | 1371.1 | 1087.5 | 1070.3 | 3.01 | yes |
| `m64` | 1800 Hz | **2150.4** | 1813.0 | 1817.4 | 3.01 | yes |
| `m64-d` | 1800 Hz | **3972.7** | 1994.5 | 1829.1 | 3.01 | **NO** |

Three things to read off it.

**The width is splatter, not comb.** `m8-shipped` occupies 1943 Hz around a comb that runs
300–1140. Resolved at 0.977 Hz, it has **28 separate regions above −26 dB, spanning 56.6 to
2000.0 Hz — and 20 of them lie outside the comb**, at 0.99, 1.98, 2.97, 3.54 … 34.98 times
the payload baud. That is a **ladder of discrete lines at multiples of the symbol rate**.
`NoncoherentFSK` keys each symbol as `exp(2πj·f·t/fs)` with `t` restarting at 0, so unless
every tone completes a whole number of cycles in one symbol the phase steps at each
boundary — and that step repeats at the baud rate. `m8-narrow`, the same order and rate on
the 1/T grid with `f0` snapped, has **3 regions spanning 250.0 to 836.9 Hz.**

**The shipped comb cannot be fixed:** `120·T = 2.1` at sps 70, so no `f0` makes it
continuous. Its splatter is irreducible without moving the comb.

**So the fs=4000 figure was also fs-limited** — `m8-shipped`'s topmost region above −26 dB
sits at **exactly 2000.0 Hz, the Nyquist edge**, so the measurement stops before the
emission does. The same m=8 waveform measures 1601.6 /
1943.4 / 2057.6 / 2171.9 Hz at fs 4000 / 8000 / 16000 / 32000 — it never converges, because
the ladder runs past whatever band the analysis has. A continuous-phase comb is
**fs-invariant**: `m8-narrow` measures **586.9 Hz at both 4000 and 8000**, and `m32` 1342.8
against `m32-fs8k`'s 1371.1. That, not the comb arithmetic, is why `m64-d` busts the cap at
3972.7 Hz and `m64` clears it at 2150.4.

**Every continuous arm is legal, with margin.** The winner `m32` sits at **1342.8 Hz, 1457
Hz under the FCC cap and 1305 Hz narrower than the coherent ladder's 2648** it shares a
channel with. PAPR is 3.01 dB — unchanged, still effectively constant-envelope, so no extra
transmitter backoff and no IMD re-widening. Measured payload-only because the payload is
what changed; the preamble is the shipped `m=2` L192 comb and is narrower.

## Airtime, delivered bits, and decode cost

`--leg keydown`. Every arm: preamble 8.06 s, payload 17.09–17.20 s, **key-down
25.45–25.56 s** against the 64 s `MAX_ROBUST_FRAME_AIRTIME_S`, 972 bits, **38.02–38.19
delivered bps per key-down** against the baseline's 38.10 and rung 16's 6.57 (5.8×). That
is the point of the experiment: rate and airtime are held and the floor is what moves.

Decode cost of one 972-bit frame, `time.process_time`, BLAS pinned to one thread, median of
5 with min/max inside ±20%, on a shared 12-core arm64 box carrying other agents' sweeps at
load ~15–20 — **a ratio with its platform, never a budget; real-time feasibility is a Pi
question and a Python timing on this box bounds nothing**:

| arm | median s | × `m8-shipped` |
|---|---|---|
| `m8-shipped` (fs 4000) | 0.124 | 1.00 |
| `m16` (fs 4000) | 0.129 | 1.04 |
| **`m32` (fs 4000)** | **0.115** | **0.93** |
| `m8-fs8k` (fs 8000) | 0.179 | 1.44 |
| `m32-fs8k` (fs 8000) | 0.199 | 1.61 |
| `m64` (fs 8000) | 0.293 | 2.36 |

**M-ary order is free in compute at a fixed `fs`** — the matched-filter bank grows as M
while the symbol count falls as log2(M), and the Viterbi that dominates is order-blind.
What costs is the sample rate: 1.44× for `fs = 8000` before any order change, and m = 64 on
top of that is 1.64× its own fs=8000 control. One more reason to stop at m = 32.

## The flyable variant

**`m32` — 8-FSK's successor at the same rate, one dB deeper, 600 Hz narrower, at the
deployed `fs = 4000` with no resampling.**

| | value |
|---|---|
| waveform | split-baud **L192 `m=2` preamble, bit-identical** + `k9_r13` payload at **`payload_m` = 32** |
| payload baud / comb / f0 | 34.188 Bd, spacing **34.188 Hz** (= 1/T, exactly orthogonal), **f0 307.692 Hz** (9 cycles/symbol) |
| block / repeat | `message_len` 972, R1 |
| **info rate** | **56.51 bps** |
| **floor** | **−11.0 dB@4k** on `ccir_moderate` |
| **FER at the floor** | **0.076** (39/512, 95% CI [0.055, 0.103]); **0.012 at −10 dB** |
| **seeds at the floor** | **512** |
| gain over the baseline | **+1.01 dB** at the same rate, paired, **p = 4.9e−35** at −11 dB |
| acquisition | **own**, `acq_ok` 1.000 at every swept SNR |
| key-down | **25.56 s** (cap 64.0) |
| delivered | **38.02 bps per key-down**, 5.78× rung 16 |
| occupied bandwidth | **1342.8 Hz at −26 dB**, 1087.0 Hz at 99% power |
| PAPR | 3.01 dB |
| sample rate | **4000 Hz — the deployed robust rate**, no `_resample` in the path |
| decode cost | 0.93× the baseline |

### How to fly it

```
# emit one key-down (writes a file; transmits nothing)
scripts/run_mary_order_sweep.py --leg wav --arm m32 --wav m32_flight.wav

# decode a capture at any receiver rate (a KiwiSDR hands back 12 kHz)
scripts/run_mary_order_sweep.py --leg decode --arm m32 --wav capture.wav
```

The decoder re-derives the payload from `FLIGHT_MSG_SEED`, so **bit-exactness is checkable
without the bits travelling with the recording** — the construction
`run_active_sounding.py` uses for its transmitted reference. `--leg decode` reports
`bit_exact`, `bit_errors`, `acq_metric`, `cfo_hz` and `snr4k_inburst_db`. **Read
`bit_exact`, not `acq_metric`:** the receiver is the gate, not the correlator.

**The whole path is tested, not asserted.**
`test_the_flight_wav_round_trips_through_a_resampled_capture` emits the WAV, fades it on
`ccir_moderate` at −9 dB@4k, resamples to 12 kHz, writes a capture and decodes it
**bit-exact** — the KiwiSDR loop end to end, with no radio.

### The actual flight WAV, through the actual chain

The emitted file, over 32 independent fades at each SNR, each one written out as a 12 kHz
capture and decoded back:

| SNR@4k | bit-exact | FER | in-burst SNR reported (median) |
|---|---|---|---|
| −9 | **32/32** | 0.000 | −9.21 |
| −10 | **32/32** | 0.000 | −10.21 |
| −11 | **32/32** | 0.000 | −11.22 |
| −12 | 22/32 | 0.312 | −12.22 |

**Read that as "this key-down is not an unlucky one", not as a deeper floor.** It is *one*
972-bit message over 32 fades; the −11 dB floor of 0.076 is 512 *different* messages, and
message-to-message variation is exactly what the two experiments differ by. The 16-bit WAV
quantisation and the 4000 → 12000 → 4000 resample cost nothing detectable. `snr4k_inburst_db`
tracks the channel's truth to **0.21–0.22 dB** through the whole chain, which is the
telemetry a Kiwi capture is read with.

**Keying is the operator's, through the interlock.** This harness has no radio in it. Every
keying path goes through `radio.band_plan.check_transmit` on the dial the rig **reads
back**. Checked for this waveform: `check_transmit(14.118e6, 1087.0, emission_span_hz=1342.8)`
returns clean, and correctly refuses 14.074 (FT8) and 7.100 (IARU R3 emergency).

## What bounded the result

* **One channel.** `ccir_moderate` only. `good`, `poor` and `flutter` are unswept, and this
  rung's family is `frozenset({"slow","fast"})`.
* **The order gain is measured at one rate and one code.** 56.5 bps, `k9_r13`, R1,
  `message_len` 972. Whether the m8 → m32 dB holds at rung 16's 15.4 bps or rung 18's 2.56 is
  not measured; the M-ary mechanism is per-symbol energy and should carry, but that is a
  hypothesis here.
* **m32 → m64 rests on one fade population.** The m8 → m32 step was measured twice
  independently and agreed to 0.03 dB; the 0.14 dB m64 step was not.
* **Theory and measurement are not the same criterion.** The 2.34 dB table is uncoded
  P_b = 1e−5 on AWGN; this is FER ≤ 0.10 after `k9_r13` on a fading channel. The "fraction
  of theory" column compares a *shape*, not a like-for-like quantity — the useful reading is
  that the steps shrink faster than theory as M rises, not the percentage itself.
* **`f0` moved by 1–43 Hz** on the continuous arms. It stays ≥300 Hz so the comb is still in
  the SSB passband, and the acquirer's ±60 Hz CFO handoff absorbs it — but no real
  transceiver has passed this waveform.
* **No `real-HF` evidence for any payload here**, and this note claims none. The preamble
  has crossed the ionosphere; nothing behind it has.
* **No FER surface row.** `arq/fer_surface_crawl.py` has nothing for this waveform, so a
  rung would be priced on `snr_floor_db` until `run_crawl_fer_surface.py` is re-run with it.
* **DATA only**, single frame. Establishment, close, Chase-on-crawl and the multi-frame
  burst are all unmeasured at these orders. The predecessor measured `max_burst_frames = 2`
  at m=8; that is not carried over.

## Nothing is on the ladder

`DEFAULT_LADDER` is untouched and appending to it is a separate owner gate. `payload_m`,
`payload_tone_spacing` and `payload_f0` each carry their own `parked` row in
`scripts/tests/reachability.py` (`split_baud_mary_payload`, `split_baud_payload_comb`,
`split_baud_payload_f0`) and a `PARKED:` banner in `modem/split_baud.py`: built, measured,
and reached by nothing the station runs. Every shipped crawl rung leaves all three `None`,
which is asserted byte-for-byte against the waveform `robust_crawl_floor_confirm.md`
measured, at both `fs` values.

**The source change is two new optional fields and nothing else.**
`SplitBaudConfig.payload_tone_spacing` and `.payload_f0`, both defaulting to `None` = the
preamble's value, alongside the existing `.payload_m`. No new acquisition, no new
modulation, no new code: `NoncoherentFSK`, `ConvFloorLink`, `FSKAcquirer` and
`STANDARD_POLYS` are consumed as they stand.

## Where this leaves the band

| SNR@4k | rung 16 today | baseline (mid-ladder) | **this note's m32** | VARA (their curve) |
|---|---|---|---|---|
| −7.7 | 15.4 bps | 56.7 | 56.5 | 529 |
| −10.9 | 15.4 bps | 15.4 | **56.5** | 260 |

The hole narrows by one more dB: **−11 dB@4k moves from 15.4 bps to 56.5**, which is the
SNR at which VARA claims 260. Against G1's 50%-of-Shannon criterion this is still a
single-digit percentage, and the honest claim is unchanged from the predecessor's — the
first credible step in the band where every receiver on the 2026-09-21 ionospheric contact
actually sat, now one dB deeper and 600 Hz narrower for nothing.

## What this opens, and did not chase

* **The bandwidth dividend is unspent.** `m8-narrow` carries the shipped rung's rate and
  key-down in **586.9 Hz instead of 1943.4** — 3.3× narrower — and, paired directly against
  it over the whole sweep, is **significantly better, not worse: 73 vs 37 discordant,
  p = 7.7e−04.** Its *declared* floor is nonetheless a dB shallower, because the two curves
  cross near the gate and its −10 dB point is **0.102, one frame out of 128 above the
  0.10 line** — a good illustration of why a single threshold is a poor summary of a curve
  and why this note reports both. The whole crawl family's combs sit on the same 2.1/T grid
  and splatter the same way; re-combing rungs 16/17/18 is a wire change and a gate, not a
  measurement, but the measurement says what it would be worth.
* **Spend the dB on rate instead of depth.** m = 32 buys ~1 dB at a fixed rate; the same
  order could hold the −10 dB floor and raise the rate instead. The predecessor measured the
  rate frontier as steep (56.7 bps passes, 65.3 fails at −10), and a dB of margin is exactly
  the currency that frontier is priced in. Unswept.
* **`freq_hopping` has one less argument for it.** The parked hopping row rests on frequency
  diversity; the comb-width negatives here (p = 0.92 and p = 0.66) say that spreading the
  tones of *this* waveform wider buys nothing on `ccir_moderate`. That is not the same
  experiment as per-symbol hopping across bands, but it is evidence against the mechanism.
