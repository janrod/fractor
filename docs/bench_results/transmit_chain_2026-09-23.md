# The transmit chain, measured: an "80 W" session radiated 34–42 W average, and the drive ladder was an ALC ladder

**Evidence class:** `real-HF` — IC-7300 into an HF vertical, 14.118 MHz, JST morning
2026-09-23 (23:55–00:43 UTC), one station, `scripts/run_active_sounding.py`.
**Sessions:** `20260922T235549Z`, `20260923T001042Z`, `20260923T002515Z`,
`20260923T004051Z`, manifests under `results/active_sounding/`.
**Instrument:** the rig's own SWR/ALC/forward-power meters, polled over CAT under key at
~3.1 Hz and folded into each block record as `watts_mean` / `watts_peak` / `alc_mean` /
`swr_peak` (`e5d3369`). No calibrated wattmeter was used.
**Class:** characterisation of the transmit chain. The waveform is unchanged.

## Verdict, first line

Six measurements, and two of them retire numbers this project has already published.

1. At the audio drive every previous on-air session used, the rig radiated **42.2 W average
   (rung 16) and 33.8 W (rung 19) while set to 80 W** — so every link-budget figure derived
   from "75 W" or "80 W" overstates by 2.8–3.7 dB.
2. Sweeping audio drive is not a power sweep. A nominal 18.4 dB ladder measured **7.1 dB**,
   because the ALC absorbs the top of it.
3. Below the ALC knee — audio amplitude ~0.11 on this station — the range is there:
   15.6 dB, ALC at or below detection.
4. `RFPOWER` commanded over CAT is the usable power axis. It is monotonic, read back, and
   gives 16.0 dB; it is **not** linear, spanning 16.0 dB where its own scale says 12.3.
5. Rung 19 delivers **0.9 dB less average power than rung 16 at identical commanded
   `RFPOWER`**, consistently, 5 of 5 steps. The mechanism is open — the waveform's own
   crest factor does not explain it.
6. The coherent rungs are a **7.0–7.2 dB PAPR** signal, against the M-ary FSK family's
   3.05–3.09 dB, and the rig's peak meter cannot see it.

Plus one accounting defect: the sounding plan over-charges a coherent block's key-down by a
constant 3.99 s at `--repeats 8`.

## 1. What "80 W" was radiating

The rig was set to `RFPOWER` 0.8 — 80 W of a 100 W rating, and 80 W of *rated PEP*, not of
average power. Polled under key at the drive every earlier flight used
(`--tx-peak 0.45`, drive 1.00, session `20260922T235549Z`):

| rung | `watts_mean` | `watts_peak` | `alc_mean` | key-down |
|---|---|---|---|---|
| 16 | 42.2 W | 85.0 W | 0.786 | 29.71 s |
| 19 | 33.8 W | 85.0 W | 0.768 | 51.49 s |

**The peak meter reaches the rating and the average sits at 40–42% of it.** Against the
"80 W" the on-air documents quote, that is 2.8 dB at rung 16 and 3.7 dB at rung 19. A link
budget wants average power, so every figure this project has published from on-air work —
path loss, receiver-referenced SNR, the distance ladder — carries that offset.

The direction is one-sided and cannot be argued back: the overstatement is an overstatement
of *our* transmitted power, so the measured real-path performance was obtained with less
power than claimed, not more.

## 2. Audio drive is not a power axis

The drive steps in every earlier session scale the audio amplitude handed to the sound card.
Measured end to end, session `20260922T235549Z`, rung 16, `--tx-peak 0.45`:

| drive | audio amplitude | `watts_mean` | `alc_mean` | nominal from 1.00 | measured from 1.00 |
|---|---|---|---|---|---|
| 1.00 | 0.450 | 42.2 W | 0.786 | 0.0 dB | 0.0 dB |
| 0.50 | 0.225 | 32.3 W | 0.414 | −6.0 dB | −1.2 dB |
| 0.25 | 0.113 | 31.2 W | 0.021 | −12.0 dB | −1.3 dB |
| 0.12 | 0.054 | 8.2 W | — | −18.4 dB | −7.1 dB |

A nominal 18.4 dB ladder measured **7.1 dB**, and the 0.50 → 0.25 step — nominally 6.0 dB —
moved the transmitter by 1.1 W. Rung 19 on the same steps runs 33.8 / 26.4 / 20.7 / 8.0 W,
a measured 6.3 dB against the same nominal 18.4.

The mechanism is visible in the same table. `alc_mean` falls 0.786 → 0.414 → 0.021 across
the three loud steps, so the ALC is giving back almost exactly the attenuation the drive
step applied. **The clean knee is `alc_mean` ≈ 0 at an audio amplitude of ~0.11**, which on
this station is `--tx-peak 0.45 × drive 0.25`, or equivalently `--tx-peak 0.11` with drive
left at 1.00.

An `alc_mean` that is absent from a block record means no sample read ALC above zero — the
summariser drops non-positive readings before averaging, so the field is a mean over
deflections, not a duty-weighted mean, and its absence is the stronger statement.

## 3. Below the knee the range is there

Session `20260923T001042Z` repeats the sweep entirely below the knee, same `--tx-peak 0.45`:

| drive | audio amplitude | rung 16 `watts_mean` | rung 19 `watts_mean` | `alc_mean` (r16) |
|---|---|---|---|---|
| 0.25 | 0.113 | 29.2 W | 22.5 W | 0.028 |
| 0.15 | 0.068 | 15.2 W | 12.7 W | — |
| 0.09 | 0.041 | 4.7 W | 3.7 W | — |
| 0.05 | 0.023 | 0.8 W | 0.6 W | — |

**15.6 dB of usable range at rung 16 and 15.7 dB at rung 19**, against a nominal 14.0 dB,
with the ALC at or below detection on every block but the first. Nothing is being compressed
away here, which is the whole difference from §2.

It is monotonic rather than proportional. The individual steps measure 2.8 / 5.1 / 7.7 dB
against nominal 4.4 / 4.4 / 5.1 dB, and the deepest step ends at 0.8 W, near the bottom of
the rig's own meter scale where its quantisation is coarsest. Treat the span as real and any
one step as approximate.

## 4. `RFPOWER` is the power axis, and it is not linear

ALC is read-only over CAT — `rigctld` lists it under `Get level` and not under `Set level` —
so it can be observed and never commanded. `RFPOWER` is settable across 0.05–1.0 and
`set_power_and_verify` already commanded and read it back, refusing to key at an unverified
power; it was simply applied once per session rather than per block. `--drive-as-rf-power`
(`3f3b7c3`) reinterprets each drive step as an `RFPOWER` setting and holds the audio at
`--tx-peak`, recording the verified `rf_power` alongside the `audio_scale` actually used.

Session `20260923T002515Z`, `--tx-peak 0.25`, both rungs at every step:

| commanded | read back | r16 `watts_mean` | r16 `watts_peak` | r19 `watts_mean` | r19 `watts_peak` |
|---|---|---|---|---|---|
| 0.80 | 0.8000 | 31.9 W | 79.2 W | 29.1 W | 85.8 W |
| 0.40 | 0.4000 | 14.3 W | 34.4 W | 11.2 W | 34.4 W |
| 0.20 | 0.2000 | 5.6 W | 13.9 W | 4.9 W | 14.8 W |
| 0.10 | 0.0980 | 2.5 W | 8.0 W | 1.9 W | 8.6 W |
| 0.05 | 0.0471 | 0.8 W | 2.1 W | 0.6 W | 2.6 W |

**16.0 dB of range at rung 16 and 16.9 dB at rung 19**, monotonic at every step and verified
per block. The read-back shows the rig quantising its own setting — 0.10 returns 0.0980 and
0.05 returns 0.0471, the 25/255 and 12/255 of an 8-bit CAT scale.

The flag's help text calls this axis linear and the data does not support that word. As a
fraction of rating, 0.80 → 0.0471 is 12.3 dB; the transmitter moved 16.0. The rig delivers
less than proportional at low settings, so a commanded ratio is not a dB. What the axis does
give — monotonic, repeatable, read back, and 16 dB wide where audio drive gave 7 — is what a
sounding ladder needs.

One caveat on this session specifically: it ran at `audio_scale` 0.25, above the ~0.11 knee,
so `alc_mean` sat at 0.16–0.48 throughout. The power ladder is clean because `RFPOWER` acts
after the ALC, but these blocks are not ALC-free and should not be cited as such.

## 5. Rung 19 runs ~0.9 dB below rung 16 at the same commanded power

From the same table, at identical commanded `RFPOWER` and identical audio amplitude, rung 16
delivers more average power than rung 19 at every step: 0.40, 1.06, 0.58, 1.19, 1.25 dB,
mean **0.90 dB**, 5 of 5 in the same direction.

This matters because `channel_sim` normalises on average power. A simulated comparison of
the two rungs at one SNR@4k is a comparison at equal average power, which a peak-limited SSB
transmitter does not deliver — so the bench gives rung 19 a fairer fight than the radio does.

**The attribution to PAPR is not supported by the waveform.** Both rungs are peak-normalised
to the same `sample_peak` (0.2828 in this session), and the rendered audio PAPR is 3.09 dB at
rung 16 against 3.05 dB at rung 19 — a 0.04 dB difference, and in the wrong direction, since
rung 19 carries marginally the higher mean-square for the same peak. The rig's meter says
otherwise, giving a peak/mean ratio averaging 4.19 dB at rung 16 and 5.46 dB at rung 19, but
§6 shows that ratio is not a crest-factor instrument.

Three mechanisms remain live, none measured: the peak-hold meter observes rung 19 for 1.72×
as long (51.4 s against 29.9 s, 158 samples against 91) and so catches a higher extreme,
worth roughly 0.5 dB on the peak column by itself; the ALC acts on envelope dynamics in time,
which differ between the two rungs even though their crest factors do not; and `watts_mean`
is a mean of peak-hold readings rather than a true average. **The effect is measured and the
cause is a hypothesis.** The falsifier is an average-reading wattmeter on both rungs at one
commanded `RFPOWER`.

## 6. The coherent family is a 7 dB PAPR signal, and the meter cannot see it

The renderer reports PAPR **7.21 dB at rung 4, 7.09 at rung 7 and 7.00 at rung 8**, against
3.09 / 3.05 for rungs 16 / 19. Excluding the silence brackets the figures are 6.75 / 6.68 /
6.53 and 2.87 / 2.96, so the gap is the waveform, not the keying structure.

Session `20260923T004051Z` keyed all three at `RFPOWER` 0.8 with `--tx-peak 0.11` — at the
knee from §2 — and measured 33.8 W (rung 4), 29.1 W (rung 7) and 35.1 W (rung 8) average,
with `alc_mean` absent from all three blocks: no ALC deflection anywhere, which is the check
the knee was chosen to pass.

The peak column is the one to distrust. The meter's peak/mean ratio reads 3.23 / 2.72 /
2.87 dB on those three blocks against the waveform's true 7.0–7.2, so it **under-reads the
crest by about 4 dB** — its response cannot follow the peaks of a 7 dB PAPR signal. On the
FSK rungs the same ratio reads 4.19 / 5.46 dB against a true 3.05–3.09, over-reading by
1–2.4 dB. Disagreeing in both directions, the meter's peak/mean ratio is not a PAPR
measurement; `watts_mean` is the trustworthy column and `watts_peak` is a rough ceiling only.

This is also the operating-procedure input A1 wants. A 7 dB PAPR signal held to a given
average power demands 4 dB more PA headroom than the FSK family at the same average, and
IMD3 at −25…−35 dBc is what lands on the −26 dB emission threshold.

## 7. The plan over-charges a coherent block's key-down by a constant 3.99 s

Session `20260923T004051Z`, `--repeats 8`:

| rung | planned `airtime_s` | emitted audio | measured key-down | plan / measured |
|---|---|---|---|---|
| 4 | 9.228 s | 5.242 s | 5.919 s | 1.56× |
| 7 | 10.652 s | 6.666 s | 7.206 s | 1.48× |
| 8 | 16.140 s | 12.154 s | 12.709 s | 1.27× |

The over-charge is not a percentage. Plan minus emitted is **3.986 s on all three rungs** to
within 0.5 ms, so it is a per-block constant whose *fraction* shrinks as the block lengthens
— 56% of rung 4's key-down, 27% of rung 8's.

It decomposes exactly. `Transmission.keyed_s` charges `repeats × frame_airtime_s +
(repeats − 1) × FRAME_GAP_S`, while `render_repeats` hands the coherent family a single
`transmit_burst(msgs)` — one genuine multi-frame burst, because `max_burst_frames > 1`. So, at
`--repeats 8` and independent of rung:

* **+3.500 s** — seven 0.5 s inter-frame gaps, charged and never emitted.
* **+0.896 s** — the 0.128 s acquisition preamble charged to all eight frames when one is
  transmitted.
* **−0.410 s** — the keying bracket the plan omits entirely.

Measured per-burst fixed overhead is 0.538 s on rungs 4, 7 and 8 alike, which is that 0.410 s
bracket plus that 0.128 s preamble.

This is the same plan-versus-emitter class as `frame_airtime_s` itself, already documented in
`arq/tests/test_frame_airtime_is_a_price_not_a_measurement.py`: the ladder's `frame_airtime_s`
is a *price* for a rung and not the emitted length, it charges the preamble per frame, and it
omits the bracket. That test also records the asymmetry seen here — the robust rungs declare
emitter truth and agree, so plan minus emitted on rungs 16 and 19 is exactly the 0.500 s of
one charged inter-frame gap, 1.7% and 1.0% of their key-downs. A duty-cycle or band-time
calculation validated on a robust rung will look correct and then overstate a coherent
session's key-down by half.

The measured key-down exceeds the emitted audio by 0.54–0.68 s on all three, which is the
PTT lead and tail around the playback and is real airtime the plan does not model either.

## 8. Nothing in the transmit chain was distorting the waveform

Read back over CAT while investigating: the speech compressor is **off** — `u COMP` returns
0, and the `l COMP` reading of 0.50 is a stored level the rig is not applying — as are VOX,
NB, NR and ANF. So the ALC deflection in §2 is genuine audio overdrive at the modulator and
not a compressor artefact, and the waveform reaching the PA is the waveform the renderer
produced.

These are operator readings taken interactively at the rig; unlike everything else here they
are not recorded in any manifest.

## Two fields in these manifests that will mislead a reader

* **`tx_spectrum[*].bw26_hz` / `bw99_hz` / `bw3_hz` are a geometry constant, not a per-rung
  measurement.** `spectral_report` measures occupied bandwidth from continuous BPSK through
  `PassbandModem`, deliberately, because a keyed burst's transients and short PSD read ~3.2
  kHz against a true 2798. The consequence is that every rung in every one of these manifests
  reports the identical 2648.4 / 2332.6 / 1992.2 Hz — rungs 4, 7, 8, 16 and 19 alike. Rung
  19's own −26 dB width is 1219.0 Hz, so reading that field as rung 19's emission overstates
  it by 1.4 kHz.
* **`papr_db` *is* per-waveform** and is the figure §5 and §6 use. It is computed over the
  whole rendered key-down, silence brackets included.

## What this corrects

`docs/bench_results/rung19_first_ionospheric_2026-09-23.md` presents six drive-referenced
floor brackets from sessions `20260922T231923Z` and `20260922T233330Z`. Neither session
recorded a watt — the meter plumbing landed afterwards — and both used the audio-drive axis
at `--tx-peak 0.45`, the one §2 measures as compressed. That document has been amended in
place rather than appended to.

Two corrections were made there. The drive column spans a nominal 20 dB from 1.00 to 0.10 and
the measured span at the same `--tx-peak` is about 8 dB, with the four loudest steps
(1.00 → 0.18) nearly flat: 42.2 W at drive 1.00 against 31.2 W at drive 0.25 is 1.3 dB
measured against 12.0 dB nominal, at rung 16. And its rung-16-versus-rung-19 head-to-head —
discordant pairs 5–1, McNemar p = 0.219 — was never run at equal power, because §5 shows rung
19 ~0.9 dB down on rung 16 at identical commanded settings. That is a confound alongside the
burst-length mechanism that document proposes, and it points the same way as the observed
difference, so it cannot be dismissed as noise.

## What this does NOT establish

* **One station, one rig, one band, one morning.** IC-7300 into one HF vertical on 14.118
  MHz. The ALC knee at audio ~0.11, the ~0.9 dB inter-rung difference and the `RFPOWER`
  curve are this station's, and none of them transfers to another rig without remeasurement.
* **The instrument is the rig's own meters, not a calibrated wattmeter.** They are
  peak-reading on this rig, so `watts_mean` is a mean of peak-hold readings rather than a
  true average, sampled at ~3.1 Hz and with non-positive readings dropped before averaging.
  Its bias is unquantified. Every absolute watt figure here is therefore approximate, and the
  §1 correction is the *direction* — rated PEP is not average power — with the magnitude good
  to perhaps a dB.
* **`watts_peak` is not PEP.** §6 measures it under-reading a 7 dB PAPR signal's crest by
  ~4 dB and over-reading a 3 dB one's by 1–2.4 dB, both against the renderer's own PAPR.
* **The rung-19 power handicap has no mechanism.** It is measured, consistent and unexplained;
  the PAPR attribution is falsified by the waveform's own crest factor.
* **No emission measurement.** Nothing here is a −26 dB bandwidth through the PA. A1 is
  unchanged: that needs a drive sweep with a spectrum analyser on the output, and the
  7 dB PAPR of the coherent family is an input to it, not a substitute.
* **No decode outcome is attributed to power here.** These sessions were flown to measure the
  transmitter; the decode results belong to `rung19_first_ionospheric_2026-09-23.md` and the
  corrections above narrow what that document can claim rather than adding to it.
