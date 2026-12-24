# The FT8 footprint probe: our own antenna's map, and the 14 dB miss that stops it being a level meter

**Evidence class:** `real-HF` throughout — nothing here is simulated. IC-7300 into a
centre-coil loaded HF whip, JA1CALL, PM95, 2026-09-23 JST morning.
**Probe:** `scripts/ft8_probe.py`, three FT8 transmissions on 14.074 MHz at 02:23:00,
02:23:30 and 02:24:00 UTC; record `results/ft8_probe/20260923T022944Z.json`.
**Flights:** `scripts/run_active_sounding.py`, sessions `20260923T004051Z`,
`20260923T014910Z`, `20260923T022656Z`, `20260923T024346Z`, `20260923T024530Z`,
`20260923T024724Z`, manifests under `results/active_sounding/`.
**Commits:** `6965a76` (the probe), `ec2cd1a` (the band-plan gate), `2425ae4` (footprint
selection + liveness), `fb94f74` (the skip-zone finding).

## Verdict, first line

Five results, and the most useful one is negative.

1. The station now measures **its own** footprint rather than borrowing another
   station's: probe → scrape → select → fly, with the CQ transmitted at the same
   average power the ladder runs at.
2. The footprint is narrow. **43 receivers, 5 beyond 5000 km, 3 beyond 8000 km, and
   23 of the 43 inside the home field.**
3. **An FT8 spot does not predict a KiwiSDR's in-burst SNR.** Two paths were checked
   against a later flight: one landed within 1.2 dB and one missed by 14.7 dB. The
   probe selects paths; it does not level them.
4. Three local KiwiSDRs at 12, 26 and 47 km recorded 25–36 W coherent bursts as flat
   band noise. The receivers are fine and the path is the 20 m skip zone.
5. G3 is not unblocked on this band. Rung 8's floor is 0.0 dB@4k and the best path
   measured all night is −2.3 dB in-burst, with no power left to close it.

Plus two tooling defects found and fixed, and one safety-interlock change taken
through an owner gate.

## 1. The instrument

The 2026-09-21 lesson was that choosing KiwiSDRs by geography puts receivers outside
the footprint, where silence means nothing. The fix then was to pick them by where
PSKReporter had shown this station being heard — correct, and done by hand once.
`ft8_probe.py` automates it as a four-step pipeline: **transmit a real FT8 CQ, scrape
PSKReporter for our own spots, select KiwiSDRs near the grids that answered, then fly
Fractor there.**

We re-implement nothing above the waveform. `ft8code` — WSJT-X's own reference encoder —
produces the 79 channel symbols, source encoding, 14-bit CRC and (174,91) LDPC included;
`render()` is a transcription of WSJT-X's `lib/gen_ft8wave.f90`, GFSK with BT = 2.0 and
modulation index h = 1, phase continuous. `TX_OFFSET_S = 0.5` is verified against the
decoder's own DT report rather than assumed.

The renderer is gated on WSJT-X's `jt9` decoding our rendered audio, and that gate runs
**before the radio is opened** — the standing rule that a harness which has not decoded
a known-good input is not evidence, with the incumbent as judge. The test carries its own
control: corrupting the 58 data symbols while leaving all three Costas arrays intact must
fail on the CRC. Corrupting one Costas array is not enough and still decodes, which is
measured rather than assumed.

Keying goes through `run_active_sounding`'s interlock unchanged — dial commanded and read
back, band plan checked on the read-back, PTT watchdog sized to the key-down, meters
sampled under key. The probe decides only what and when. It declares `FT8_EMISSION_HZ =
50` Hz to the guard, not the ladder's 2648, because the interlock is told the truth about
the emission rather than a number that happens to be safe.

## 2. Why it has to be our own signal

A live scrape of other JA stations on 20 m the same hour shows **Japan reaching EM, FN
and FM — the US east coast, around 11 000 km.** Our own probe reached 8828 km and stopped.

Those senders run real antennas; JA1CALL is a centre-coil loaded whip. Their spots bound
Japan's *propagation*, which is not the question. The question is what this antenna puts
into that propagation, and the only instrument that measures this antenna is this antenna.
Picking a roster off the JA map would have put the fan-out in Georgia and South Carolina,
where a silent recording says nothing at all — the 2026-09-21 mistake, one level further in.

## 3. Why FT8 is a fair proxy for the ladder

Two properties, both measured on this station.

The rendered FT8 audio's **PAPR is 3.02 dB, against the ladder's measured 3.05 dB at rung
19 and 3.09 dB at rung 16** (`transmit_chain_2026-09-23.md` §5). Constant-envelope GFSK
and the split-baud waveform load the PA almost identically, so at the same `--tx-peak` and
the same `RFPOWER` the probe radiates the average power the robust ladder does.

Measured on air rather than argued. The three probe transmissions read **31.9, 30.5 and
30.4 W mean** at SWR 1.00, 40 meter samples each, with no `alc_mean` field in any of the
three records — meaning no sample read ALC above zero. Against the coherent rungs keyed at
the same `--tx-peak 0.11` and `RFPOWER` 0.8 two hours earlier (session `20260923T004051Z`:
33.8 W at rung 4, 29.1 W at rung 7, 35.1 W at rung 8), the probe sits inside the same 29–35 W
band. Each transmission keyed 12.98–13.03 s against the waveform's 12.64 s, the difference
being the PTT bracket.

This is a fairness claim about *average power only*. It says nothing about coding gain,
occupied bandwidth or acquisition, and FT8's own sensitivity is not the ladder's.

## 4. The footprint

43 distinct receivers reported the CQ. The shape is the finding.

| receiver | grid | field | km | FT8 SNR |
|---|---|---|---|---|
| N7QXB | DN40cq50 | DN | 8828 | −12 |
| KM6JBI | CM98ju84 | CM | 8355 | −25 |
| NT6V | CM87uv | CM | 8336 | −15 |
| KL7X | BP51FH | BP | 5635 | −15 |
| KL3RR | BP51ad18 | BP | 5614 | **−5** |
| BG7XWF | OL42et | OL | 3273 | −9 |
| VR2USP | OL72ch | OL | 2811 | −13 |
| UA0IFC | QO59jn | QO | 2809 | −19 |

By field: **PM 23, QM 4, OL 3, PN 3, BP 2, CM 2, OM 2, PL 2, DN 1, QO 1.** Twenty-three of
forty-three are local Japan, and only five spots lie beyond 5000 km.

**Alaska is the standout.** KL3RR at 5614 km reported −5 dB, which is 10 dB better than any
other DX path on the list and 7 dB better than the two 8300 km California spots. Alaska has
never been in a Fractor fan-out chosen on evidence — `northernfrontier` has sat on the
roster since 2026-09-21, picked by distance bin.

**A defect in the probe, found while writing this and since fixed.** The `km` column was
computed from the same grid the CQ carries, and an FT8 standard message holds only four
characters — so `home` was the PM95 *field centre*, (35.50, 139.00), which is **60.2 km**
from PM95tq's (35.69, 139.62). The error was invisible where it did not matter and gross
where it did: 0.6% on the 8828 km path, and 3–5× on the short ones. 7M3CFM at +10 dB
printed as 64 km and is 20.0 km away; JM1ISX at +1 dB printed as 75 km and is 15.1 km.
Those two are the spots §6 uses to argue a local path could carry a coherent rung, so the
error sat precisely on the conclusion it could have broken.

The message still truncates to four characters and distances now use the full locator;
both halves are pinned by `test_the_cq_carries_four_characters_and_distances_use_the_full_locator`.
Every distance in this document is the corrected one. The saved record
`results/ft8_probe/20260923T022944Z.json` predates the fix and its `km` column is the
uncorrected one.

The record's selection hand-off is a printed command: `kiwi_directory.py --mirror --near`
the grid prefixes of the twelve furthest spots, `--within 500`, on the Fractor dial for the
band. Roster entries added from it are `alaska_bp51` (65 km from the −5 dB spot) and `utah2`
(the DN40 leg at 8735 km).

## 5. FT8 SNR does not predict a Kiwi's in-burst SNR

This is the limitation to read before using anything above.

FT8 SNR is referenced to 2500 Hz, so converting to this project's SNR@4k means subtracting
10·log₁₀(4000/2500) = 2.04 dB. Applying that to two spots and comparing against what a
Kiwi near each of them measured in-burst during session `20260923T022656Z`:

| path | FT8 spot | predicted SNR@4k | Kiwi | measured in-burst | error |
|---|---|---|---|---|---|
| California | NT6V −15 dB | −17.0 | halfmoonbay | −18.2 dB | 1.2 dB |
| Korea | HL5NTR −15 dB | −17.0 | daegu | −2.3 dB | **14.7 dB** |

One hit and one very large miss, n = 2. The Korean path measured 14.7 dB *better* than its
FT8 spot implied, which is the direction that would have made a coherent rung look
impossible when it was merely short.

The reasons are structural rather than fixable by calibration. The spotting station and the
KiwiSDR are different receivers — HL5NTR's antenna is not daegu's 85 m loop — so the
mapping conflates the path with the receiving station; WSJT-X's SNR estimate is itself an
uncalibrated per-receiver figure; and the two measurements are separated in time on a path
that moves 5–7 dB/hour (`rung_ceiling_moves_within_the_hour`, 2026-09-21).

**So the probe is a selection tool for which paths are open, and not a level-prediction
tool.** A spot says a path carried a signal from this antenna; it does not say at what
SNR@4k a Fractor burst will arrive at a different receiver on that bearing. Any rung
decision still needs `snr4k_inburst_db` from a frame that actually decoded — *the receiver
is the gate, not the correlator.*

## 6. The local legs are the skip zone, not broken receivers

Three KiwiSDRs at 12 km (`tokyo_gnss`), 26 km (`tokyo_26km`) and 47 km (`chiba`) recorded
coherent bursts of 25–36 W average and saw **nothing**. In session `20260923T024724Z` —
rungs 3, 4 and 8 at 36.0, 25.4 and 28.0 W — all three recordings run 62.8–62.9 s with a
maximum rise of **+0.3 to +0.5 dB** over the median in any half-second block, and no
clipping: 0.000% of samples within 2% of peak. Sessions `20260923T024346Z` and
`20260923T024530Z` are the same. That rules out both window misalignment and front-end
overload, which are the two explanations a null this deep usually has.

The control settles it. `tokyo_gnss` recorded 20 s at 14.074 and 20 s at 14.118 back to
back at the same gain: **FT8 peaked at 286× the mean, +26 dB peak-to-median, while 14.118
was noise at 4.5×.** Its noise floor in the control matches its noise floor during our
session exactly. The receiver works, it hears 20 m, and our transmitter is not reaching it.

That is the 20 m skip zone. At 14 MHz the ground wave from a compromised whip is gone
within a few kilometres and NVIS does not return — high-angle energy passes through F2
rather than reflecting. The local hams who spotted the FT8 CQ at 15–24 km confirm the
transmitter is radiating (7M3CFM at +10 dB, JM1ISX at +1 dB); they have real antennas, and
a public Kiwi on a small whip does not. **No amount of power fixes a skip zone.**

The control recording was run interactively at the operator's console and is not in any
manifest, unlike everything else here.

## 7. What this means for G3

G3 wants a two-way exchange with turn-taking and a multi-frame burst. Only the coherent
rungs have `max_burst_frames > 1`, so the burst protocol cannot be exercised on air until a
coherent rung closes, and rung 8 — `turbo-bpsk`, 669.4 bps — is the easiest of them at a
**0.0 dB@4k floor**.

Against that, tonight's whole map:

* **daegu, −2.3 dB in-burst.** The best measured path of the night, and 2.3 dB short.
* **Alaska, KL3RR at −5 dB FT8 ≈ −7 dB@4k.** By §5 that conversion is a bound of unknown
  tightness, but it is the strongest DX spot on the list and it is 7 dB short.
* **Local paths: no signal at all**, per §6.

Power cannot close it. The station runs about 30 W clean average, and `RFPOWER` 0.8 into an
ALC-free audio level is already the clean ceiling (`transmit_chain_2026-09-23.md` §1–§4).
The coherent family's 7.0–7.2 dB PAPR (§6 of that document) means that 2.3 dB more average
power — about 51 W — would demand roughly 260 W PEP from a 100 W rig. That is arithmetic,
not a measurement, but the direction is not arguable.

**20 m cannot unblock G3 from this station.** A lower band where a short path is strong
rather than absent can: 40 m NVIS is the obvious candidate, and it needs the antenna
changed. That is a hypothesis with no measurement behind it yet — `ft8_probe --band 40m` is
the instrument that would test it, and it measures the footprint, not the rung.

## 8. Correcting the record on drive

The 00:40 (`20260923T004051Z`) and 01:49 (`20260923T014910Z`) coherent attempts were
**not** compressed. Both ran `--tx-peak 0.11` at `RFPOWER` 0.8 with 29–35 W average and no
`alc_mean` field in any block, which is the ALC-free condition §2 of the transmit-chain
document picked that level to satisfy. They were fair tests of the coherent rungs and they
failed on level, not on distortion.

Something in the audio path gained about 9 dB between 01:49 and 02:43. The ALC caught it:
the 02:43 session `20260923T024346Z` reads `alc_mean` 0.478 at rung 4 and 0.506 at rung 8,
at the same `--tx-peak 0.11` that had been clean an hour earlier. An audio ladder at rung 8
(session `20260923T024530Z`, drive scaling the 0.11 peak) re-found the knee:

| drive | audio peak | `alc_mean` | `watts_mean` |
|---|---|---|---|
| 1.00 | 0.1100 | 0.503 | 44.1 W |
| 0.60 | 0.0660 | 0.213 | 49.2 W |
| 0.35 | 0.0385 | — | 21.6 W |
| 0.20 | 0.0220 | — | 11.4 W |
| 0.12 | 0.0132 | — | 3.2 W |

The clean point moved from `--tx-peak 0.11` to **0.0385**, which is the 9.1 dB shift, and
the session after it (`20260923T024724Z`) ran there. A dash means no sample read ALC above
zero.

The ladder reproduces A4's central finding independently: **past the knee, more drive gives
less power** — 49.2 W at audio peak 0.066 against 44.1 W at 0.110. Audio amplitude is not a
power axis on this station, and a level that was clean last hour is not clean this hour.

## 9. Two tooling defects, and one that a fix does not cover

**(a) The directory stopped serving the list.** `kiwisdr.com/public` is behind a click-gate
that had begun returning the landing page to `kiwi_directory --fetch`, so it reported
`entries=0` — an empty roster that reads as a dead directory rather than a failed fetch.
`fetch_mirror()` reads the dyatlov map-maker's JSON mirror at
`http://rx.linkfanel.net/kiwisdr_com.js` instead, in the same record shape, and it carries
`users`/`users_max` on top: **863 live receivers, 646 GPS-locked, 803 with a free channel.**
A full Kiwi does not refuse a recorder, it blocks, so `free_slot()` filtering on those two
fields is the cheap half of A2b.

**(b) The liveness check.** `responds()` asks each candidate for `/status` on the port
`endpoint()` derives from its published browser URL — the port a recorder actually
connects to — and `check_all()` runs it concurrently. It dropped **54 of 796** candidates on
its first run. `kiwi.kf7k.com` is the case that motivated it: 63 km from the furthest point
our signal reached, listed live with a free channel and a GPS lock, and reachable only on
443 behind a CDN. It went on the roster on the directory's word and came back `SKIP
(absent)` on the air. A browser URL is not a WebSocket endpoint.

**(c) A liveness check is necessary and not sufficient.** `alaska_bp51` answered its status
probe, carried the directory's "Limits" flag, and then wrote **zero bytes** in session
`20260923T022656Z` — a 0-byte stderr and no WAV at all. That is the same hang A2b recorded
on 2026-09-22 at a roster of four, and it survives the check. The three local receivers
added afterwards were chosen partly on being free of the "Limits" flag, which is a
heuristic and not a fix.

## 10. The band-plan owner gate

`KEEP_OUT` reserves narrow shared frequencies because Fractor's emission is 2648 Hz wide
and would wipe out a 50 Hz calling frequency. The table modelled position and width only,
so it could not tell two very different things apart on 14.074: the ladder landing there —
the defect `tune_and_verify` exists to prevent — and a conforming FT8 signal, which is what
the sub-band is for and which the station now sends deliberately.

Each `KEEP_OUT` range gained `reserved_for`, and `check_transmit` gained `emission_mode`.
An overlap stays a violation unless the caller declares the range's own mode **and** the
emission is narrow enough to be that mode.

That second condition is the whole safety of the change, and writing the falsifier list is
what found it missing. The first draft required only that the emission fit inside the
reserved range — and the 14.074 guard band is 8 kHz wide, so **Fractor's 2648 Hz waveform
fits inside it and was permitted**: precisely the emission the range exists to exclude.
`MODE_MAX_HZ` (FT8 100 Hz, FT4 150 Hz, MSK144 1500 Hz) is the fix, and
`test_a_wide_emission_cannot_declare_its_way_into_a_watering_hole` is its regression.
Fitting the guard band is not being the mode. Ranges carrying `reserved_for=None` —
emergency traffic, DX calling, the NCDXF and IBP beacon chains — admit no declaration from
any mode, pinned separately because the 14.300 / 7.100 incident is what that half of the
table is for.

A declared mode is a claim `check_transmit` cannot verify, so the caller must establish it
independently. `ft8_probe` does, by requiring `jt9` to decode its own rendered audio before
the radio is opened.

Two findings fell out of deriving the probe's band table **from** the guard rather than
restating it next to it.

* **12 m is not available to this licence.** JARL's 24 MHz CW-exclusive segment runs to
  24.920, so the world-standard 12 m FT8 frequency at 24.915 sits inside it. `ft8_probe`
  offers nine bands and `--list-bands` says why the tenth is missing.
* **The published 160 m Fractor channel sits on 160 m FT8**, 1.840 MHz dial for dial with
  the same span. Every other published channel is sited away from its watering hole — 80 m
  3.535 against 3.573, 40 m 7.040 against 7.074, 20 m 14.105 against 14.074 — so this reads
  as an oversight, and it was invisible because no keep-out range covered 160 m at all.
  `check_transmit` now refuses it, which is correct. Moving a published channel has to be
  re-verified in two jurisdictions, so it is registered as a strict xfail
  (`test_the_160m_channel_does_not_sit_on_the_ft8_watering_hole`) that will XPASS and turn
  the suite red the moment the channel moves.

## What this does NOT establish

* **The FT8 → SNR@4k mapping is not validated and must not be used as one.** Two paths,
  one within 1.2 dB and one out by 14.7 dB. Every use of the probe in this document is
  selection — which bearings carried a signal from this antenna — and every level statement
  comes from `snr4k_inburst_db` on a frame that decoded.
* **The coherent rung question is still open.** No coherent rung decoded anywhere tonight,
  at any distance. Rung 8 is 2.3 dB short on the best path measured and the station has no
  clean power left, so `max_burst_frames > 1` remains untested on air and G3 is unchanged.
  That 40 m NVIS would close it is a hypothesis with no measurement behind it.
* **One band, one antenna, one 90-second window.** The footprint is 20 m on a centre-coil
  loaded whip, spotted across 02:23:00–02:24:00 UTC. The antenna is changed by hand between
  bands, which is why the probe takes exactly one `--band` per run, and a footprint on
  another band would be a different shape measured through a different antenna.
* **PSKReporter maps receivers, not propagation.** A field with no spot may have had no
  listener rather than no path, and the FT8 SNRs are WSJT-X's own per-receiver estimator,
  uncalibrated between stations.
* **No receiver chosen by this probe has yet produced a Fractor decode.** `alaska_bp51`,
  the first roster entry picked from the footprint, wrote zero bytes on its first outing.
* **The skip-zone attribution rests on one control receiver and three recordings.** No
  ionosonde, no oblique sounding, and no measurement of the whip's elevation pattern. What
  is established is that three local receivers hear 20 m and do not hear us.
* **Nothing here is an emission measurement.** A1 is unchanged; no −26 dB width through the
  PA was taken, and the probe's 50 Hz declaration is a fact about FT8, not about the ladder.
