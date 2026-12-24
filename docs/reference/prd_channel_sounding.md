# PRD — Channel sounding over real ionospheric paths (the KiwiSDR fan-out)

**Status:** **DRAFT — awaiting owner gate.** Research + solution-on-paper complete; §8 is the
adversarial review, §9 the go/no-go items. **Licence cleared 2026-09-18** (§9.1) and **equipment filing
cleared by the owner 2026-09-19** (§9.2). Outstanding before first key-down: only the
band-plan edges (§9.3) and the owner's go/no-go on the campaign itself (§9.5).

**The case for the active leg strengthened materially on 2026-09-19.** It is no longer the
next valuable step; it is the only instrument that can settle a live throughput question.
`docs/bench_results/measured_surface_2026-09-19.md`: the rate ceiling that applies to 35% of
measured channel-time costs up to **2×** if real fast-Doppler paths carry ≤0.5 ms of delay
spread, and is **correctly protecting the link from total failure** if they carry 2 ms.
Which one holds depends on delay spread, and **a carrier cannot measure delay spread** — one
tone is one tap. A 2.4 kHz transmitted waveform resolves ~400 µs, which separates those cases.
Station: **JA1CALL**, PM95tq (35.69 N, 139.62 E), 2nd class (14 MHz open, 200 W). **[gated, L]**

**One-line:** Transmit the ladder's own frames, with payloads we choose, on a real antenna, and
capture them simultaneously on many GPS-disciplined public KiwiSDR receivers spanning 22 km to
18 000 km — yielding, from one key-down, both the project's first `real-HF` per-rung decode
evidence and a measured time-varying impulse response per path to check the Watterson profiles
every result in this repo is built on.

**Stance:** proven, but better (`CLAUDE.md`). The baseline copied is **oblique HF channel
sounding** — a known waveform at one end, a receiver at the other, the impulse response
recovered by correlation. That is how Watterson's own 1970 parameters were obtained, how the
DAMSON campaigns produced the ITU-R F.1487 latitude profiles, and what every ionosonde network
does. The improvement is the receiver side: the incumbents each paid for a purpose-built
receiver at one location, so a campaign meant a handful of paths. There are **871 public
KiwiSDRs online tonight, 652 of them GPS-locked**, and a single transmission is heard by all of
them at once. The measurement is the same; the fan-out is free, and the parameter space it
covers is one no HF sounding campaign in the literature could afford.

**Scope discipline:** this is an **instrument plus a measurement campaign**, not a design
change. It touches no wire format, no ladder entry, no default. Anything it later motivates
changing is a separate gate. Per `CLAUDE.md`, building the instrument is not gated; keying
the transmitter is (§9).

---

## 1. Why — the provenance problem under every number in this repo

Every SNR breakpoint, every goodput surface, every rate-control decision, and the whole
single-carrier-not-OFDM argument (`design.md` §4) is measured against `channel_sim`'s Watterson
profiles. Those rest on two things worth stating plainly:

- **Watterson, Juroshek & Bensema (1970)** confirmed the model on a small set of recordings over
  one mid-latitude US path of roughly 1300 km, and claimed validity only for bandwidths to about
  12 kHz, over windows of about 10 minutes, while conditions stayed stationary.
- **The CCIR 520 / ITU-R F.1487 profiles** this repo quotes (`channel_sim/profiles.py`) are
  *agreed test conditions* for comparing modems. They are conventions, not measured statistics,
  and they say nothing about how often a real path looks like any of them.

That is a fine yardstick for "do we match PACTOR-4" — the incumbents publish against the same
profiles, so the comparison is apples to apples. It has never been evidence about an ionosphere.

What the model structurally cannot express, and what each gap threatens here:

| Watterson cannot express | What it threatens in Fractor | Present state |
|---|---|---|
| Conditions changing over minutes | `RateController` + the OLLA outer loop were tuned entirely on stationary surfaces; convergence rate against a moving channel is unmeasured | not modelled |
| **Different Doppler shifts on different paths** | `DopplerTracker` estimates one offset; two hops with different shifts cannot both be corrected | `WattersonTap.doppler_shift_hz` exists (`channel_sim/watterson.py:120`) but **every profile sets it to 0**, and the docstring calls such shifts "rare" |
| Each path smeared in delay rather than a spike (spread-F) | Equalizer span and tap sparsity; `--taps` / `--t2` gates were taken on two-spike channels | not modelled |
| Impulsive noise | LDPC LLRs assume Gaussian noise and go overconfident under impulses | `qrn_impulses` overlay exists |
| Interfering carriers | acquisition | `carrier` overlay exists |

Rows 1–3 have no fixture at all. They are also precisely the rows that a real path will show and
a dummy load never will.

Secondarily, this campaign attacks the project's own stated make-or-break unknown — **the real
HF ionospheric path (Monkey #2)**, `CLAUDE.md` "Known open questions". Every result in
`RESULTS.md` carries evidence class `sim`, `passband-sim`, `sound-card`, `RF-bench` or
`SSB-pair`. **`real-HF` has no rows.** One session here creates them.

## 2. Research — what exists, and what this repo already knows

**Prior art, channel models.** Watterson (1970) is the settled baseline; ITU-R F.1487 (2000)
extends it with low/mid/high-latitude quiet/moderate/disturbed parameters derived from later
sounding work. The main physics-based successor is **Vogler & Hoffmeyer** (NTIA report series
1988–1992; Radio Science 28(6), 1993), which gives each propagation mode its own delay spread
with Doppler varying across that spread, covers bandwidths far past 12 kHz, and represents
spread-F — the three things the table above marks unmodelled. ITS built a hardware simulator on
it (Mastrangelo et al., 1997). Ray-tracing approaches (PHaRLAP + IRI) give real per-mode
geometry with stochastic fading layered on.

**Prior art, sounding method.** Oblique sounding with a known wideband waveform; the DAMSON
network (UK, 1990s) as the campaign that produced high-latitude and equatorial statistics the
mid-latitude profiles missed. HamSCI's Grape receivers do GPS-disciplined narrowband Doppler
measurement continuously — adjacent to this, and a reason to believe the passive leg (§5.1)
works.

**What this repo already knows and this campaign must not re-litigate.** The full-ladder TX
campaign is a solved harness: `scripts/bench/two_station_bench/run_direction.py` already
stages a direction (readiness → level sweep → pick the highest clean peak → confirm all rungs),
and its expensively-learned lesson governs here — *a direction measured at the wrong level
measures the receiver's overload, not its channel*. The SDR receive path exists and is
unit-tested: `radio/sdr_rx.py` (`read_iq`, `coarse_tune_hz`, `sdr_iq_to_audio`) feeding
`OTALink` / `FloorOTALink`, wired in `scripts/sdr_capture_decode.py`.

## 3. The waveform: the ladder's own frames, not a new probe

**We do not build a sounding waveform.** `CLAUDE.md`'s consolidation rule exists because the one
time a caller wired its own PHY, the station flew a link that was not on the ladder and hid three
defects for months. A rung index goes into `RungLink` and a link comes out; that holds for
instruments too.

This costs nothing, because **we choose the payload**. A frame with a known payload is known end
to end, so the entire frame — not just its preamble — is a known sequence to correlate against.
Frame-length processing gain, zero new code, and the probe is by construction the exact waveform
whose behaviour we care about.

The consequence is that every transmitted frame does two jobs at once:

1. **A decode trial** at a known rung over a real path → per-rung frame error rate, `real-HF`.
2. **A channel probe** of frame duration → an estimate of `h(τ, t)` over that frame.

A rung sweep is therefore also a delay-spread sweep, and the two are measured on the same
samples, so they cannot disagree about which channel they saw.

**Delay resolution, stated up front.** Resolution is about 1/BW. Through an SSB radio at ~2.4 kHz
that is ~400 µs, so the 8.8 ms we design against resolves into roughly 20 bins, not a smooth
profile. This is poor as ionospheric physics and correct for our purpose: it is the channel at
the resolution our own equalizer works in, T/2 taps included. No claim in this campaign's output
may be phrased as a physical measurement of the ionosphere.

## 4. The receive fan-out

Source of receivers: the public KiwiSDR directory at `http://kiwisdr.com/public/` (the old
`rx.kiwisdr.com` redirects there). It sits behind a click-gate that is one HTTP header, and each
entry carries machine-readable fields — `gps=(lat,lon)`, `grid`, `gps_good`, `clk_ext_gps`,
`bands`, `snr`, `users/users_max`, `antenna`, `asl`, `adc_ov`. Parser: `scripts/kiwi_directory.py`.

**GPS lock is the selection criterion that matters.** A GPS-disciplined receiver clock means a
measured frequency shift is Doppler on the path and not the receiver's oscillator drifting. Without
it the two are inseparable and half the measurement is lost. 652 of 871 qualify.

Capture: `kiwirecorder.py` from `jks-prv/kiwiclient`, IQ mode with GNSS timestamps
(`-m iq --kiwi-wav --station=<name>`). Timestamps are applied at the receiver, so the
`proxy.kiwisdr.com` hosts' network jitter does not corrupt timing. One recording takes one user
slot; the campaign opens one slot per receiver and no more.

**AGC must be pinned off** (§8.1). A Kiwi running AGC measures its own gain control, not the
channel's fading.

## 5. The legs, and what each is meant to falsify

Ranked live from PM95tq on 20m; GPS-lock count and slot state as parsed. Full ranking regenerable
per band from `scripts/kiwi_directory.py`.

| Leg | Path | Receiver | Falsifies |
|---|---|---|---|
| **22 km** | ground wave / direct | `jk1lot.ham-radio-op.net:8073` (PM95rn, GPS 7) | **the instrument.** Delay spread here must read ≈ 0. Anything else is our pipeline or the Kiwi's filters, not the ionosphere |
| 36 km | same, second opinion | `jp1odj.proxy.kiwisdr.com` (GPS 10) | instrument, independently |
| 150–384 km | steep single hop (NVIS) | `ja0veu.proxy.kiwisdr.com`, `nr601sdrnet.ddns.net:4400` | small-delay-spread end of the ladder; `good` profile |
| **796–835 km** | classic one hop | `kiwi.web-sdr.net` (PM53pn, GPS 6), `sdrsapporo.ddns.net:8073` | the `moderate` profile; the **nonstationarity** row — repeat hourly |
| 1108–2068 km | two hops overlapping | `hik.iptime.org:8074` (Korea), `jplin53a.proxy.kiwisdr.com` (Taiwan, GPS 9) | the **differential-Doppler** row: two hops, two shifts, one tracker |
| **3244–4144 km** | crosses the magnetic equator | `dx6ran.ddns.net:8073` (Philippines, GPS 5), `21023.proxy.kiwisdr.com` (Thailand, GPS 6) | the **spread-F / per-path smearing** row. Run 1–3 h after *their* sunset |
| **5665 km** | auroral | `northernfrontier2.proxy.kiwisdr.com` (Fairbanks, GPS 7) | the `flutter` (10 Hz) and `disturbed` (30 Hz) profiles, never once checked against a real auroral path |
| 6380–7780 km | all-sea, trans-equatorial | `22215.proxy.kiwisdr.com` (Hawaii), `kiwisdr.areg.org.au:8073` (Adelaide, GPS 7) | long single/double hop with low noise |
| 9168 km | many hops | `pb8w.proxy.kiwisdr.com` (GPS 8) | the deep end: does anything on the ladder survive |
| 17753 km | near-antipodal | `190.123.83.42:8073` (Argentina, GPS 6) | long-path ambiguity; expect it to fail and say why |

PM95tq reaches both the equatorial and the auroral regime, which is the pairing that produced
F.1487's split from the mid-latitude profiles. Few locations in the world reach both easily.

### 5.1 The passive leg — and it reaches further than this section first claimed

BPM (China, 2733 km to Tokyo, on 5/10/15 MHz), RWM (Taldom, 4.996/9.996/14.996 MHz) and
WWV/WWVH transmit continuously from atomic references. Recording them on a GPS-locked Kiwi
yields Doppler spread, shift, fading statistics and hour-to-hour drift with no transmission, no
licence exposure and no waiting on §9. Delay spread stays out of reach — the signals are narrow.
**Run this first**: it debugs the extraction pipeline on free data before a watt is keyed, and
it did (§8.1 and the defects in `docs/bench_results/carrier_doppler_2026-09-18.md`).

**The revision, 2026-09-18.** This section originally treated the distance ladder as the active
leg's job. That was wrong by an argument the draft missed: a time station radiates
continuously, so **every receiver that hears it is the far end of a different path from that one
transmitter**. Capturing the same carrier across a spread of receivers is a distance ladder of
real paths, passively. Two rows of §5 move here as a result:

- **The auroral leg.** A carrier into Fairbanks is an auroral path, and Doppler spread — the
  thing `flutter` (10 Hz) and `disturbed` (30 Hz) assert and nothing here has ever checked — is
  exactly what a carrier measures well.
- **The equatorial crossings**, via receivers in the Philippines and Thailand.

`scripts/run_sounding_campaign.py` runs this: a roster spanning a short leg to ~9000 km, on an
interval, with per-receiver occupancy checks. What remains uniquely the active leg's is delay
spread at our own bandwidth, and per-rung decode over a real path — the Monkey #2 question.

**Path ambiguity on shared frequencies.** 10.000 MHz carries BPM, WWV and WWVH at once, so a
distant receiver on that frequency may be hearing a different transmitter than the near one, and
the path length attributed to it would then be wrong. Records store which station was *aimed
at*, never which was heard. RWM's offset frequencies are unshared and unambiguous; they are the
better science when the path is open, which is why the campaign runs both.

## 6. Session structure

**The concrete plan for our own station — band, transmitter, distance ladder from PM95tq and
the gates — is [`field_campaign_v03.md`](field_campaign_v03.md) Stage 4a**, so it sits with the
rest of the radio day rather than in a document of its own. This section stays the general
design.

Attended automation: the operator is at the computer and can abort, so a scheduled script is
acceptable. The harness must have a hard abort and a maximum key-down guard; PTT fail-closed,
as `run_direction.py` already does.

**Power ladder per session.** One transmission serves every receiver, so the dynamic range from
22 km to 9168 km lands inside one key-down. If the near receiver's front end clips, the control
leg — the one thing validating the pipeline — is what we lose. Each session transmits the rung
set at descending drive (e.g. 200 / 50 / 5 W); each receiver is analysed at the highest level
still clean. This is the `run_direction.py` level-sweep pattern with the OOB detector, carried
over. Kiwi `adc_ov` is readable from the directory as a check on whether we cooked a front end.

**Schedule** (each repeated, since one point is a hypothesis — `CLAUDE.md` measurement
discipline): local midday, local night, local sunrise/sunset terminator, and a slot 1–3 h after
sunset at the equatorial receivers' end.

## 7. Deliverables

1. `scripts/kiwi_directory.py` — directory parser + distance/GPS/band ranking. *(instrument, built)*
1b. `scripts/run_carrier_doppler.py` + `modem/carrier_channel.py` — single-capture passive
   measurement. *(instrument, built; first result 2026-09-18)*
1c. `scripts/run_sounding_campaign.py` + `scripts/analyze_sounding_campaign.py` — the
   multi-receiver ladder over hours. *(instrument, built)*
2. `scripts/active_sounding_plan.py` — the active session costed and checked against the PTT
   watchdog bound, a session budget and a duty cap. *(built; transmits nothing)*
2b. `scripts/run_active_sounding.py` — **the session driver**, which keys a plan while the
   KiwiSDR fan-out records and writes the UTC manifest that lets the analysis find each keyed
   block inside a 20-minute recording. *(built 2026-09-19)* It **refuses to transmit** without
   `--i-have-the-owner-gate`; the flag records that the owner took the §9.5 gate rather than
   granting it. `--dry-run` costs and checks the plan touching nothing; `--no-tx` rehearses the
   receiver fan-out and the full schedule without keying. It also refuses without a dial
   frequency, on a plan its own checker rejects, and when no receiver is actually recording —
   a session keyed into nothing is airtime spent for no measurement.

   **The default session:** rungs 0–8, 3 frames each, at drive 1.00 / 0.35 / 0.10 —
   **81 frames, 1.2 min keyed, 3.4 min wall, 36% duty, longest key-down 5.0 s.**
3. `modem/wideband_channel.py` + `scripts/extract_sounding_channel.py` — **the extraction**:
   known-payload least squares → `h(τ, t)` → delay spread, Doppler spread **per path**, per-path
   Doppler *shift*, the scattering function, and the per-rung decode from the same samples.
   *(built 2026-09-20)*

   **Validated without a radio.** `modem/tests/test_wideband_channel.py` and
   `scripts/tests/test_extract_sounding_channel.py` synthesise a KiwiSDR-shaped recording from
   our own transmitted audio — delayed, frequency-shifted, faded, noisy, written as the
   many-`data`-chunk WAV kiwirecorder actually produces — and require a channel they built to
   come back out, tap positions, per-tap Doppler, differential shift and all.

   **The resolution, measured rather than claimed.** The recovered taps are the *effective*
   channel — transmit RRC ⊗ path ⊗ receive RRC sampled at T — so pulse shaping alone
   manufactures apparent delay spread. `delay_spread_floor_s` measures that floor for this
   geometry: **257 µs**, stable across tap counts. Against it, 0.5 ms is 1.9× and 2 ms is 7.8×,
   so the active leg genuinely separates the two cases that decide the §9b.4 ceiling question.
   An estimate at or below the floor means "flat within our resolution", never "flat".
4. `docs/bench_results/channel_sounding_<date>.md` — results, evidence class **`real-HF`**.
5. A replay fixture in `channel_sim` driven by measured `h(τ, t)`, alongside the synthetic
   profiles. **Adding it is in scope; changing any profile, default or ladder entry on the
   strength of it is a separate gate.**

## 8. Adversarial review — what would make this wrong or meaningless

**8.1 The Kiwi's AGC would measure itself.** With AGC on, the recorded envelope is the gain
control's, and every fading statistic is fiction. Mitigation: pin gain manually in
`kiwirecorder`; verify on the 22 km leg, where a stable path must produce a stable envelope.
**This is the single most likely way to get a confident, wrong answer**, and it has this repo's
exact prior signature — the 7.78 dB noise-calibration error that "once produced a clean,
confident, meaningless null result" (`channel_sim/profiles.py`).

**8.2 The Kiwi's own passband filters add delay structure.** Its IQ channel is filtered and
decimated; that group delay appears in every impulse response we extract. The 22 km control leg
is the calibration: whatever delay structure shows up there is instrument, and is subtracted.
If the control leg does *not* read ≈ 0, **the campaign stops** and nothing is published.

**8.3 Receiver siting is biased.** KiwiSDRs are where people live, often electrically noisy urban
sites with compromise antennas. Absolute SNR at a Kiwi is not our SNR. Therefore: **report FER
against the SNR measured at that receiver**, never against distance alone, and never treat a
Kiwi's noise floor as representative of a deployed Fractor station.

**8.4 This measures one-way PHY only.** No ARQ, no turn-taking, no `TurnSession`. It cannot speak
to the late CONNECT_ACK, the idle blind gap, or any orchestration failure — the very things
Phase 3 is paused on. Claiming otherwise would repeat the "measured at one operating point,
stated as general" error this repo has made three times.

**8.5 Our own antenna is a variable.** Near-field coupling at PM95tq affects radiated power and
pattern, so absolute link budget is uncertain; delay and Doppler *structure* is not affected.

**8.6 The falsifier, stated as required.** The campaign's core claim — "the shipped profiles
misrepresent real paths in ways that matter to Fractor" — is **refuted** if, across the legs,
measured delay spread and Doppler spread fall inside the `good`/`moderate`/`poor`/`flutter`
envelopes, per-path Doppler shifts are indistinguishable from zero, and per-rung FER against
measured SNR tracks the simulated breakpoint curves. That outcome is a real possibility and a
genuinely valuable result: it would convert the profiles from convention to evidence, and it
must be published as prominently as the alternative.

## 9. Gate — go/no-go items for the owner

1. **Licence — not blocking. Resolved 2026-09-18 against the primary sources.** An earlier
   draft of this section was wrong, and the error is worth recording because it is the same
   shape as several in `RESULTS.md`: a fact true of the *superseded* regime, stated as current.
   - The old 一括記載コード table (`2HA`/`3HA`: A1A, A3C, A3E, D3C, F1B, F1D, F3C, F3F, G1B,
     G1D, H3E, J3E, J3F, R3E) genuinely lacks `J2D`/`J2B`. It was **abolished 2023-09-24** and
     replaced by 一括表示記号 (令和5年総務省告示第77号, in force 2023-09-25).
   - The new symbols are nine — `1AF`/`1AM` … `4AF`/`4AM`, `ATR` — one per operator class and
     mobility. A 2nd-class fixed station is **`2AF`**. The symbol bundles emission type,
     frequency and power, and designates **the full range allocatable to an amateur station**
     within the class's limits, rather than the minimum group matching the filed equipment.
   - Licences issued before the change were **read across automatically** by operation of law
     (「施行日に、お手元の無線局免許状等に記載された周波数等は、法令により、周波数等の
     一括表示記号に読み替えが行われております」), so an older 免許状 showing `2HA` needs no action.
   - The mechanism that settles the data-over-SSB question is the **アマチュア局特定附属装置**
     provision: an accessory device on the transmitter's external input is presumed present on
     every amateur station, and when connected **its emission types may be used even if they do
     not appear in the 工事設計書**. A sound-card/TNC feeding audio into the rig is exactly that.
     No 変更申請 for the waveform. (総務省 電波利用ポータル,「周波数等の一括表示記号」補足事項.)
2. **Equipment filing — CLEARED by the owner 2026-09-19** ("all paperwork, filing check is no
   problem"). Recorded here so a later reader does not re-open it. The rule it clears: 一括表示記号 simplified the
   licence's *wording*, not the equipment rules: 「工事設計書に記載された無線設備が発射可能な
   周波数等以外は、使用できません」. A newly bought 技適 rig requires a **届出** before use
   (取替・増設・撤去 are now 届出 rather than 申請), and it may not be used until the filing
   reaches the 総合通信局. **Owner: confirm the FTX-1F and IC-7300 are on the station's filing.**
3. **Band plan is law, not etiquette** (無線局運用規則第258条の２; 令和5年総務省告示第80号, in
   force 2023-09-25). Its stated principle is minimal restriction — exclusive segments only for
   repeaters, satellite, CW, EME and the 144/430 wideband entry bands, and 「上記以外は、全電波
   型式とする」. For 20m that means the CW-exclusive segment at the band bottom is the only
   thing to stay clear of. Confirm the exact edges against 告示第80号 before the first session.
4. **Occupied bandwidth must stay inside the band** (無線局運用規則第257条) — and this is not a
   formality here. The megatest measured the FTX-1F emitting **+10…+16 dB of out-of-band energy
   at full drive, falling to +0.9 dB at the −9 dB step** (`megatest_2026-09-15.md`). The §6
   power ladder therefore serves three purposes at once: it keeps the near receivers out of
   overload, it finds each path's usable level, and it keeps the transmission legal.

   **Instrumented as of 2026-09-20, in two halves.** An earlier draft of this item said "the
   existing OOB detector is the instrument for the third"; there was no such instrument — the
   megatest's figures came from ad-hoc AirSpy analysis
   (`scripts/bench/two_station_bench/qam_diagnose.py`), and nothing ran during a session.

   - **Software half, needs no radio.** `run_active_sounding.py` measures the occupied
     bandwidth and PAPR of the audio it has rendered, at the loudest drive step, and
     **refuses to key** (exit 5) on clipping or on a −26 dB width past `MAX_OCCUPIED_BW_HZ`
     (4 kHz). The drive ladder cannot fix a signal already splattering in software. Measured
     for the shipped waveform: **3047–3070 Hz at −26 dB**, PAPR **8.06 dB** (BPSK) to
     **11.56 dB** (16-QAM).
   - **Hardware half: the fan-out is the detector.** The transmitted figures go into the
     manifest, and `extract_sounding_channel.py` measures the same quantity on the received
     copy and differences them. The excess is the transmitter's contribution, with no spectrum
     analyser involved. **Read it on the strongest capture only** — noise raises the floor
     across the band, so a weak receiver reports its own noise as splatter.
5. **Go/no-go on the campaign itself**, recorded here.

Not gated, proceeding: §7.1 and §7.2 instruments, and the §5.1 passive leg.

## 9a. Field notes — what the equipment actually does (2026-09-18)

Measured, not assumed, and each one changed the design:

- **The public directory throttles.** Re-fetching its 1.6 MB every round fell to 316 kB in 45 s.
  Each receiver serves the same field format at its own `/status` for a few hundred bytes, with
  current rather than minutes-stale occupancy. The campaign no longer touches the directory.
- **`proxy.kiwisdr.com` is one shared host.** Four roster entries behind it meant four streams
  through one proxy: three captures truncated, five hung. Direct hosts are preferred now.
- **Captures truncate under link congestion.** 45 s requested, 14.3 s delivered, 72 s wall, on a
  Japanese residential line at 23:30 local. The GNSS stamps showed that record spanning 14.2 s
  — it stopped early and lost nothing in the middle. So: request long, accept short, and use
  `capture_continuity` to tell that benign case from a stalled-and-resumed stream, which would
  hand the estimators a record with hidden gaps and a wrong lag spacing.
- **AGC off is one flag** (`-g`), and the noise blanker is off by default and must stay off.

## 9b. What the passive campaign found (2026-09-18/19)

Full record: `docs/bench_results/sounding_campaign_2026-09-18.md`. 48 captures, 38 usable,
three paths, two carriers. Summarised here because it changes what the active leg is for.

1. **No path stayed inside one profile.** Over ~3 h: equatorial 88.8x, auroral 71.9x,
   mid-latitude 26.6x. The first two crossed from below `good` to above `poor`. Within a
   single capture the channel is far steadier (interquartile window ratio 1.30 against a
   1.15 static-channel floor on a 400 s, 2131-fade record) — **stationary over minutes,
   moving tens of times over the hour.**
2. **The Doppler spectrum is not Gaussian**, which `channel_sim.watterson` assumes it is:
   4-8x a width-matched control, every path, both carriers, and it is the *diffuse* spectrum
   rather than a specular line (K = 0.00 captures still score 5.6x).
3. **Bulk Doppler shift is real but harmless** (median 0.249 Hz, 24 captures at 3 sigma+),
   because CFO tracking removes it. **No differential Doppler anywhere** at 0.2 Hz
   resolution — a null result on the row that would actually hurt.

**What this does to the active leg.** Two of the three §1 rows are now addressed passively, so
the active leg's remaining unique contribution narrows to exactly what §3 said it was: delay
spread at our own bandwidth, and per-rung decode over a real path. Finding (1) also sharpens
the session design — a channel that holds still for minutes and not for hours means an active
session must capture its own channel measurement *concurrently* with the decode trials, not
infer it from a sounding run half an hour earlier.

4. **Half of daylight channel-time is off the shipped FER surface.** A second corpus
   (123 captures, 100 usable, 02Z-12Z = JST 11:00-21:00,
   `docs/bench_results/sounding_diurnal_2026-09-19.md`) replicates (1) over ten hours and puts
   **49% of captures above 0.5 Hz**, against 35% overnight. Above that the rate controller
   abandons goodput for the error-free rule at a hard ceiling of r5 = 2757 bps. Whether that
   ceiling protects or costs depends on delay spread, which a carrier cannot measure — so this
   is the strongest argument the passive leg can make *for* the active one.

**What it does NOT license.** Nothing here changes a profile, a default or a ladder entry.
Finding (2) motivates a cheap sim experiment (replay a measured spectrum against the pilot
spacing, see whether estimates go stale faster than the Gaussian model predicts); that
experiment is an instrument, its conclusion would be a separate gate.

### 9b.1 A measured limit of the passive method: spread resolution

The gain process is decimated to `DEFAULT_GAIN_FS` (200 Hz, or 100 Hz on WWV/WWVH to clear the
subcarrier), and a spread is only a measurement if +/-5*fd fits inside that band. So the
passive leg resolves **fd <= gain_fs/10** — 20 Hz at 200 Hz, 10 Hz at 100 Hz.

That is above everything observed (corpus max 2.757 Hz) and **below the CCIR `disturbed` class
(30 Hz)**. Measuring an auroral-disturbed path passively would need `gain_fs >= 300`, which is
not free: the gain process then integrates proportionally more noise, and on WWV/WWVH it folds
the 100 Hz subcarrier's sidebands into the fading.

This is not a formality. It was found because two captures reported 27.9 and 34.7 Hz *from an
empty channel* while clearing the 20 dB presence gate, and `modem.carrier_channel.
spread_is_resolvable` is the guard that resulted. The guard is **partial** — it catches 38% of
pure-noise records, and 28% of them report something under 3 Hz that no test distinguishes from
a real measurement. Nothing downstream may read "passed the gate" as "is a carrier".

## 10. Open questions

- `kiwirecorder` flags for pinning gain and the exact IQ sample rates available per Kiwi model —
  to be confirmed against `kiwirecorder.py --help`, not assumed.
- Whether frame-length correlation against a known payload gives usable `h(τ, t)` time resolution
  at the fastest Doppler legs (auroral, 30 Hz class), or whether the frame must be subdivided —
  a sim question, answerable before transmitting.
- Whether any leg supports a wider probe than 2.4 kHz (better delay resolution) within the
  licence and band plan. Probably not through an SSB radio; noted, not assumed.
