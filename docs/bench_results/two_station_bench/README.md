# Two-station bench — real RX chain + full-ladder TX campaign

**Evidence class `SSB-chain`.** Bench 2026-09-11: Lab599 **TX-500** and Yaesu **FTX-1F**, each into a
dummy load ~1 m apart, an **AirSpy HF+** antenna between them, all on 28.580 MHz USB. 1 W, PTT
fail-closed (dropped in `finally`, verified `t`=0 after every key-down). Two results here: the real
transceiver **receive** chain (previously unproven, CLAUDE.md), and a full-ladder transmit campaign.

## 1. Real transceiver receive chain — PROVEN (`ftx_rx_chain.py`)

TX-500 transmits a Fractor frame; the **FTX-1F receives it through its own SSB RX chain** (AGC,
crystal filter, USB codec) and decodes: **`OK b'CQ DE FRACTOR'`**, CFO −37 Hz (two-radio dial
offset, absorbed by acquisition), SNR@4k +5.7 dB. This closes the "a real transceiver's receive
chain is still unproven" open item — every prior RX was an SDR (RSPdx/AirSpy), never a radio's own
receiver.

**Reverse (FTX-1F→TX-500) CLOSES — with the robust deep-SNR crawl (2026-09-11, updated).**
The full bidirectional two-station link works: forward via the coherent rungs, reverse via the
robust crawl. The reverse was NOT closable with a *coherent* rung — the leakage-coupled FTX signal
lands at ~−15 dB SNR@4k (the TX-500's RX noise floor is ~5× the FTX-1F's, rms 0.0116 vs 0.0023, and
more FTX power doesn't lift it), which is well below any coherent rung's cliff. But −15 dB is not
Fractor's floor: the **robust convolutional crawl (rung 18, "crawl-hold") decoded bit-exact 3/3
through the TX-500's marginal receiver** (`reverse_link_log.json`), with the AirSpy monitor
confirming 3/3 independently. Rung 17 wasn't enough (0/2 through the TX-500 RX, though 2/2 on the
clean AirSpy) and rung 16 gave bit errors — the *deepest* crawl is what the marginal RX needs. Two
things the robust waveform shrugs off that stop the coherent rung: the deep SNR (it's designed for
−17/−20 dB) and the TX-500's receive-CFO wander (non-coherent FSK acquisition, CFO-tolerant — the
earlier per-burst "CFO ±150–600 Hz" was the coherent detector choking on the buried signal; a steady
10 s tone integrates to a clean +38 Hz, i.e. the RX osc is usable, just noisy). **Field-campaign
takeaway: the TX-500 is a good transmitter but a marginal receiver — a link to it must fall to the
robust crawl (as the establishment path already does), or pair its transmit with a better receiver
(the FTX-1F). More coupling (attenuated coax) would let the reverse use faster rungs.**

### The bug that hid it — `sd.play`/`sd.rec` share one global stream

For most of the session the FTX-1F "couldn't hear" the TX-500 — RX audio collapsed ~65 dB whenever
the TX-500 keyed. It looked like RF overload / RFI, and survived moving the radios and dropping
power. **It was software:** `sounddevice.play()` and `sounddevice.rec()` share sounddevice's single
global stream, so starting playback on the TX codec *stopped* the recording on the FTX codec — the
collapse coincided with playback even with **no PTT / no RF at all** (recording went to −120 dB).
Fix: explicit concurrent `InputStream` + `OutputStream` (`concurrent_io.py`). With that, the tone
came through at **+40 dB over floor** and the frame decoded. Lesson for any two-codec bench: never
use `sd.play`/`sd.rec` for simultaneous play+record — use separate stream objects.

## 2. Full-ladder transmit campaign — 41/41 frames bit-exact (`ladder_campaign.py`)

TX-500 → AirSpy, every deployable rung, logged to `ladder_campaign_log.json`, every IQ recorded
(1.1 GB, in the session scratchpad — not committed). **22/22 transmissions delivered every frame:**

- **A — all 9 coherent rungs** (0–8, 16QAM-r¾ 3949 bps … BPSK 738 bps): 1/1 each, SNR@4k ~+36.7 dB.
- **B — multi-frame bursts** (longer TX, one acquisition per key-down): rung 8 ×8 = 8/8, rung 4 ×8 =
  8/8, rung 0 ×6 = 6/6.
- **C — robust rungs** (16–18, the deep-floor short-frame waveforms): 1/1 each, SNR ~+46–47 dB.
- **D — speed-switching sequence** (rungs 8→6→4→2→1→0, each decoded): 6/6.

**Skipped: floor rungs 9–15** — k=972 at 6 bps is **162 s per frame**, impractical to transmit and
not a real data waveform (the deep floor carries k=96 control = the robust rungs, which are tested).

## 3. Forward two-radio link + 16QAM through the FTX-1F (2026-09-11/12)

**Current state — night revision 2026-09-12, both directions staged and re-measured.** Read this
before the account below: its *dispersion* explanation is retired. The overload finding and the level
discipline stand.

Both directions were re-run with `run_direction.py`, which stages the transmit level by the OOB
detector *before* characterising the ladder, so nothing here was measured in overload. Four bursts
per rung; every comparison is receiver-only on identical transmitted waveforms.

| direction | chosen peak (OOB) | snr4k | rung 2 | rung 1 | rung 0 (5554 bps) |
|---|---|---|---|---|---|
| FTX-1F → TX-500, shipping n6 | 0.45 (−1.9 dB) | 15.6 | 4/4 | 4/4 | 4/4 |
| TX-500 → FTX-1F, shipping n6 | 0.16 (+4.7 dB) | 23.2 | 4/4 | 1/4 | 0/4 |
| TX-500 → FTX-1F, shipped `--t2` (6 taps) | 0.16 | 23.2 | 4/4 | 4/4 | 4/4 |

FTX-1F → TX-500 is **48/48 bit-exact** over every rung and every equalizer configuration, so the
FTX-1F's *transmit* chain is clean and the fault is its **receiver alone**.

- **An error floor, not an SNR shortfall** — the failing direction ran at **7.6 dB more SNR** than the
  passing one (23.2 against 15.6).
- **Span buys nothing** — symbol-spaced n12 equals n6 (rung 0: 0/4 both).
- **`--t2` at its shipping 6 taps is the entire fix**; no tap-count change is needed.
- **The dispersion account is retired.** The 41→161 tap gain reads **+0.37 dB on the failing direction
  against +2.83 dB on the working one** — larger where it works. That metric is also SNR-confounded,
  and the ±0.7 / +4.1 / +6 dB figures quoted later in this section were taken with `ls41` at
  `nblocks=6` against `ls161` at `nblocks=1` — a free-parameter confound. They are not comparable with
  any `nblocks=1` figure and the two conventions must never share a table.

**The mechanism is still unexplained, and one more candidate is now a dead end.** Aliased spectral
nulls — a T-spaced equalizer folds `H` coherently and can cancel, a T/2 equalizer folds `|H|²` and
cannot — predict every observation: an error floor, span-independence, and a 6-tap T/2 fix. It does
not survive measurement. Ground-truthed against the shipped decoder over 17 synthetic two-ray
channels (`fold_validate.py`), the sweep produced exactly **one** cell where symbol-spaced fails and
T/2 decodes, and no summary of the fold metric separates it in the right direction: +0.09 dB at the
best sampling phase, and 3.05 dB *backwards* at the worst — the cell that breaks symbol-spaced is the
**less** alias-damaged one. The model also predicts only a −0.35 dB T-spaced penalty on the real FTX
channel, where the real receiver scores 0/4. A model that predicts success where the hardware fails
is not measuring the effect, so it is recorded as dead rather than quietly dropped. The likeliest
reason it is blind: it is an *infinite-length* MMSE limit, while the receiver runs 6 taps. Two earlier
versions of the instrument failed their own self-tests before this one (`min |H|` scores a 161-tap
FIR's zeros rather than the channel; folding `H` without the RRC pulse admits out-of-band noise) —
both are recorded in `fold_null.py` so they are not rebuilt. **That probe was then run, and is inconclusive** (`genie_span.py`): a genie known-channel equalizer
swept against span, symbol-spaced against T/2, on twins refitted from both the peak-0.11 and the
staged peak-0.16 captures. Its flat-channel control passes (symbol-spaced saturates at 26.67 dB
against a nominal 26), and it establishes a **+2.46 dB harness floor** that has nothing to do with
any radio — white noise spans the 9600 Hz baseband, so symbol-rate sampling folds it ×4 against
T/2's ×2, and only *excess* over that floor is evidence. But a second control rejects both twin
rows: the best T/2 genie SINR reaches only **7.9 / 6.9 dB from a 26 dB input**, on a channel through
which the real receiver decodes 16QAM r3/4 bit-exact. Fitting the twin unbanded lifted that from
4.7 to 7.9 dB, so the `prep` band-limiting was *part* of the problem but not all of it. Two suspects
remain for the next session: `to_baseband`'s 1750 Hz lowpass still shapes the signal's ±1620 Hz
edges, and the radio's own band-edge roll-off puts a near-null there that an LS fit turns into large
noise enhancement. **And the gate itself may be too strict** — it compares a *linear* genie bound
against a *turbo* receiver whose FEC-aided decision feedback can beat that bound by several dB, so
"twin implausible" may partly be "bound not comparable". The mechanism therefore stays **open**; no
verdict is claimed either way.

**The timing-tracker patch is a no-op at clean levels.** Re-decoding all 48 fresh captures with
`track_slope_t_min = 4` against the shipped receiver gives **identical results in every cell**
(`redecode.py`). The patch is therefore safe, but this is *not* new evidence for T = 4: the earlier
"+3 captures recovered" came from *overloaded* captures, where the per-run offset scatter makes the
tracker misfire. At a clean level it never misfires, so there is nothing for the gate to reject, and
the threshold remains validated only on its original training set.

**The OOB detector's absolute band is session-specific.** The "+45…+58 dB" recorded below no longer
describes this bench — the same radio read +19…20 dB at the same peak 0.45 tonight, after its AF/RF
staging changed. Use OOB as a within-session *trend* against a known-clean reference, never as an
absolute signature of a radio.

The forward link **TX-500 → FTX-1F's own receiver** (not the SDR) carries the coherent ladder to
8PSK rung 3 (2901 bps) with the shipping equalizer — BPSK/QPSK/8PSK bit-exact at +12–22 dB SNR@4k —
and 16QAM with a wider fractionally spaced equalizer (below). Two receiver settings were decisive:

- **The FTX-1F needs IPO=AMP2** (maximum preamp) to hear the weak dummy-load coupling at all. At
  IPO/no-preamp the coupled signal sat in the noise (RXpk 0.03, SNR −inf, no frame); AMP2 lifted it to
  RXpk 0.12 / +4.4 dB and it decoded. The radio was never deaf/broken — the radiated dummy-to-dummy
  path is just weak. (AMP1 and IPO consistently starve the SNR ~7–14 dB below AMP2.)
- **AGC must be OFF for QAM.** AGC AUTO (and Hamlib "SLOW") cap SNR@4k at ~+12.5 dB regardless of TX
  power — the AGC rides the data envelope. AGC off lets the level (and SNR) scale with power.

**16QAM (rungs 0/1/2): the wall was the equalizer's span, not the radio (resolved 2026-09-12).**
*Superseded by the night revision above — span is not the variable, and the dispersion measured in
this paragraph is a metric artifact. Kept for the method and for the overload finding.*
The FTX-1F's receive filters (crystal/DSP) disperse the 2400-Bd signal over ~5–6 symbols: a linear fit
of the capture against the known TX keeps improving out to 161 taps (±8.4 ms at 9.6 kHz), and the
in-band group delay spreads ~2.3–2.4 ms near both edges (450–900 and 2100–2650 Hz), where the AirSpy
path is flat to ±0.2 ms. The good-channel 16QAM rungs ship `n_taps=6`, and the leftover ISI kills
dense 16QAM while sparing 8PSK. The gap-based `snr4k_db` cannot see ISI — the FTX reads +20–24 dB
while its true SINR is 15–19 dB — which is why 09-11 looked like "+20 dB and still failing".

Live, 12 bursts at digital peak 0.45 (`qam_eq_sweep.py`, SSB-chain), every burst decoded several
ways. Receiver-only: the transmitted waveform is identical in every row.

| equalizer (FTX-1F) | rung 2, 3703 bps | rung 1, 4344 bps | rung 0, 5554 bps |
|---|---|---|---|
| shipping (symbol-spaced, n6) | 0/4 | 0/4 | 0/4 |
| shipped `--t2` (T/2, n6) | 0/4 | 0/4 | 0/4 |
| symbol-spaced n12 / n16 | 2/4 | 0/4 | 0/4 |
| T/2 n12 | 4/4 | 3/4 | 2/4 |
| T/2 n20 (offline, same captures) | 4/4 | 3/4 | 3/4 |
| AirSpy control (shipping) | 4/4 | 4/4 | 4/4 |

A channel twin — the measured FTX channel applied in sim (`qam_ftx_twin.py`) — reproduces the
pattern and at +23 dB@4k gives T/2 n12 6/6, 6/6, 5/6. Live rungs 1/0 run about one burst in four short
of that, because a second impairment sits on top of the dispersion:

**The extra ~9 dB is a level-triggered overload *after* the FTX's IF filter, and the fix is level.**
Across 38 FTX bursts from seven capture sets, LS-SINR tracks received level at **−2.4 dB per dB**
(corr −0.99 over a 3.1 dB span), and the split is sharp: every burst at rms ≤ −15.7 dBFS (RXpk ≤
0.395) decodes rung 0, every burst at ≥ −15.0 dBFS fails. The stepped-tone captures show the trigger
directly — a **1.5 dB** level step takes the 3300–3900 Hz floor from −125 dB/Hz (the gap floor) to
−86, and third-harmonic distortion from −86…−96 dBc to −33, with no even-order change. That is a
symmetric audio-domain nonlinearity engaging abruptly, and the energy lands where the IF filter is
50 dB down, so it is generated **after** the filter. A Wiener model (nonlinearity after the channel)
recovers +4.0…4.5 dB; the Hammerstein form (before it) only +0.6…1.0. The TX-500 and IC-7300
receivers show none of it (out-of-band floor flat within 0.1 dB across all seven steps).
**Operational fix:** run the FTX ≥3 dB (ideally 6 dB) below RXpk ≈ 0.40 using a lever *upstream* of
that stage (RF gain or TX power). **Field-usable detector:** compare the in-burst 3300–3900 Hz floor with the same
band in the keyed gap. Calibrated across every capture held (`qam_level_sweep.levels`): IC-7300
receiving −4.8…−0.8 dB, TX-500 receiving −5.1…+2.9 dB, FTX-1F +45…+58 dB. It separates radios by ~50 dB
with no overlap. One caveat that matters operationally: the FTX-1F reads dirty in *every* capture we
hold, including the set where rung 0 mostly decoded (+45…+53 vs +53…+58 for the failing set), so on
that radio the useful reading is the trend — minimise OOB — not an absolute ≈0, which may be
unreachable at any level that still delivers usable SNR. A blind
Volterra post-compensator trained on decodable bursts is a secondary lever only — it buys +1.0…1.6 dB
and takes rung 0 from 0/8 to 5/8 — because ~60 % of the residual is not predictable from the signal.

**Revision (2026-09-12 evening) — most of the "dispersion" was the overload.** Running the same link
at a level where the detector says the receiver is clean (burst peak 0.11, OOB −0.3 dB) changes the
picture: over 12 fresh bursts the **41→161 tap fit gain collapses to −0.57 dB** (range −1.00…−0.10),
which is what the clean receivers read (IC-7300 −1.0, TX-500 +0.1) and nothing like the **+4.1 dB**
measured this morning at peak 0.45. The FTX-1F's channel is *short* once it is out of overload, so the
earlier "receive filters smear a symbol over ~5–6 symbols, group delay 2.3 ms" reading was largely
produced by the overload, not by its filters. It follows that `qam_ftx_twin.py`'s channel — fitted
from an overloaded capture — encodes overload artifacts, so the sim gate's *upside* column
(44/480 → 415/480) measures recovery from those, not from genuine radio dispersion. The gate's *cost*
column (clean and faded channels) is unaffected, since no FTX capture enters it.

What survives, and is now cleaner: **T/2 spacing is what matters, not span.** At the clean level,
rung 0 decodes 4/4 with the *shipped* `--t2` switch at its default 6 taps, while symbol-spaced fails
4/4 at both 6 and 12 taps:

| PEAK 0.11, 12 bursts | n6 ship | n12 | T2 ship (6) | T2 n12 | T2 n20 | AirSpy |
|---|---|---|---|---|---|---|
| rung 2 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 | 4/4 |
| rung 1 | 2/4 | 2/4 | 4/4 | 4/4 | 4/4 | 4/4 |
| rung 0 (5554 bps) | 0/4 | 0/4 | **4/4** | 4/4 | 4/4 | 4/4 |

So the FTX-1F carries the full coherent ladder, and the fix needs no tap-count change — only the
fractionally spaced option that already ships. The level is the other half: at peak 0.45 (OOB +19.9)
rung 0 fails on every configuration.

**Refitting the twin from a clean capture confirms it and names the mechanism** (`eq_clean_twin.py`).
*Caveat added 2026-09-12 night — this table is suspect and should be re-derived before it is cited.*
`eq_clean_twin` builds its channel through `qam_structure.prep`, which applies sinr_tools' 150–3050 Hz
scoring window, i.e. baseband −1350…+1550 Hz. The 2400 Bd RRC signal occupies **±1620 Hz**, so a twin
built that way carries a brick-wall notch across the signal's own excess bandwidth — a property of the
fitting pipeline, not of the radio. The contamination is measurable: on such a twin a *genie*
equalizer reaches only 2.4–4.7 dB output SINR from a 26 dB input, on a channel through which the real
receiver decodes 16QAM r3/4 bit-exact, and both cannot be true. Note also that agreement with the live
result is **not** proof of faithfulness here — an artifact that happens to break symbol-spaced while
sparing T/2 reproduces exactly that agreement. `genie_span.py` fits its twin unbanded for this reason.
Rebuilding the channel from tonight's clean burst (its own LS41 SINR 20.7 dB) and running 12 paired
trials per cell:

| clean FTX twin | n6 | n12 | T2 n6 | T2 n12 |
|---|---|---|---|---|
| rung 0 @ +18 / +22 / +26 dB | 0/12 | 0/12 | **12/12** | **12/12** |
| rung 1 @ +18 / +22 / +26 dB | 0–3/12 | 0–3/12 | **12/12** | **12/12** |
| rung 2 | 12/12 | 12/12 | 12/12 | 12/12 |

It reproduces the live result (rung 0: symbol-spaced 0/4, T/2 4/4), so the clean twin is faithful. Two
things follow. **Span buys nothing** — T/2 at 6 taps equals T/2 at 12. And **more SNR never rescues the
symbol-spaced equalizer**: 0/12 at +26 dB just as at +18. That is an error floor rather than an SNR
shortfall. The obvious mechanism is sampling phase — what a fractionally spaced equalizer exists to fix
(Gitlin & Weinstein: an FSE synthesises the correct sampling phase, while a symbol-spaced equalizer
aliases and cannot) — **but the direct test of that failed** (`eq_phase.py`). Injecting a random
fractional sample offset into the sim channels, which should hand T/2 exactly the advantage it is
supposed to have, instead made T/2 look *worse* (T2 n6 −14 decodes, p=0.0005, against −6 with exact
sampling), and left the symbol-spaced equalizer essentially unchanged (414 → 417 of 648). That last
number is the informative one: the receiver's per-frame timing re-anchoring already absorbs a static
fractional delay, so the sims were never enjoying unrealistically perfect timing, and the gate's cost
measurement stands as it is.

So the honest position is a tension between two solid measurements. On the real FTX-1F at a clean
level, symbol-spaced hits a floor no SNR clears; in sim on clean and faded channels, symbol-spaced is
slightly *better* than T/2. The clean twin — fitted from the FTX's measured response — reproduces the
real behaviour, which places the discriminator in that radio's actual channel response rather than in
noise, fading, or a static timing offset. Naming it more precisely than that is unfinished business;
a static fractional delay is ruled out, and "sampling phase" survives only as an unproven label.

**Two corrections this produced.** The preamp sweep (AMP2/AMP1/IPO) was **inert**: all three sets have
the same gap noise (−44.7 ±0.1 dBFS), burst rms (within 0.4 dB) and RXpk (0.40), so the CAT preamp
command changed nothing at the audio and that sweep never tested front-end level — "front-end overload
ruled out" does not follow from it (the overload we did find is post-filter). And the FTX's AM/AM is
flat only at the *lower* levels measured earlier; in the failing set it compresses −0.4 dB at the
median and −3.8 dB at the 99.9th percentile.

**A separate defect in our own receiver, found on the way:** two bursts fail even with the residual
set to zero (54 and 140 bit errors at e=0), and both report a spurious acquisition `clock_ppm` of 405
and 582 where every decoding burst reports 0 — an acquisition/re-anchoring fault in
`receive_burst_fs`, independent of anything the radio does.

The analysis that established all of this is in [`ftx_overload/`](ftx_overload/) — the level table
(`s15_levels.py`), the stepped-tone trigger (`s5_tones.py`, `s11_oob.py`) and the post-compensator
(`s8_postcomp.py`). It runs entirely offline on saved captures.

**The fault is specific to the FTX-1F's receiver, not a property of real SSB receivers.**
*(Superseded in detail: the reverse direction was re-run at a staged level on the night of
2026-09-12 and is now 48/48 bit-exact — see the night revision above. The 3/3-at-peak-0.16 figures
here predate level staging, and the tap-fit figures use the `nblocks=6/1` convention.)* The
same sweep the other way — FTX-1F transmitting, TX-500 receiving, 12 bursts at peak 0.16 — decoded
every 16QAM rung 3/3 *with the shipping 6-tap equalizer*, rung 0 (5554 bps) included, at only
+14.6…15.3 dB gap SNR, where the FTX-1F had +23 dB and failed. The channel fits say why: through the
TX-500 the 41-tap and 161-tap fits agree within ±0.7 dB (18.1…19.1 dB) — a short channel — while
through the FTX-1F they differ by 4.1 dB (15.5 → 19.6). This also retires "TX-500 = marginal
receiver" from §1: that was the weak radiated coupling (−15 dB SNR), not its receive chain.

An **IC-7300 as a third receiver settles it**: TX-500 → IC-7300, 12 bursts, decoded every 16QAM rung
**4/4 with the shipping 6-tap equalizer** — rung 0 (5554 bps) included — at +19.4…19.8 dB gap SNR,
where the FTX-1F fails at +23…25. Its channel shows no dispersion (41-tap 21.7 → 161-tap 20.7 dB, i.e.
nothing to recover) and its LS-SINR *exceeds* its gap SNR, so it carries no hidden in-burst impairment
either. Three real receivers, one outlier:

| receiver | 16QAM, shipping equalizer | gap SNR | 41 → 161 tap fit |
|---|---|---|---|
| IC-7300 (AGC slow, no preamp) | 12/12 | +19.7 | 21.7 → 20.7 (none) |
| TX-500 (DIG, FIL-1 3.1 kHz, preamp on) | 12/12 | +14.6…15.3 | 18.5 → 18.6 (none) |
| FTX-1F (AGC off, AMP2) | 0/12 | +23…25 | 15.5 → 19.6 (+4.1) |

That reads as an FTX-1F quirk until the fourth direction, which reverses it: the **IC-7300's transmit
chain is dispersive too**.
*Caveat added 2026-09-12 night, RESOLVED 2026-09-13 — see the confirmation below.* The claim
originally rested on the **41 → 161 tap fit gain**, the same metric that collapsed for the FTX-1F on
the night sweep: SNR-confounded, reading larger on a direction that works than on one that fails, and
using an `ls41` nblocks=6 / `ls161` nblocks=1 convention not comparable with a matched-nblocks one.
The IC-7300 transmission was also never OOB level-staged. Since "two of three radios need the wide
equalizer somewhere" is a load-bearing leg of the argument for making `--t2` the **default**, that
leg was flagged unsupported and the default decision was not to lean on it until re-measured.

**Confirmed 2026-09-13 by direct measurement from an independent SDR.** Re-decoding the *saved
AirSpy captures of the IC-7300's own transmissions* four ways isolates the transmit chain — the SDR
runs at fixed gain (`-g off`) and is immune to any receiving radio's AGC or overload, so nothing
about the far end can contaminate it:

| receiver config | rungs 8,7,6,4,3 | 5 (2757) | 2 (3703) | 1 (4344) | 0 (5554) |
|---|---|---|---|---|---|
| shipped `n6` | 3/3 | **1/3** | **1/3** | **0/3** | **0/3** |
| `n12` | 3/3 | 3/3 | 3/3 | 2/3 | **0/3** |
| `T2n6` | 3/3 | 3/3 | 3/3 | 3/3 | 2/3 |
| `T2n12` | 3/3 | 3/3 | 3/3 | 3/3 | **3/3** |

Same captures, same SDR, only the receiver configuration changed: **with T/2 every rung decodes 3/3
including 5554 bps, while shipped `n6` loses the 16QAM family.** It also replicates the §3 shape on
different hardware — at rung 0, `n12` (symbol-spaced, wider) gets 0/3 while `T2n6` (fractional,
narrow) gets 2/3, so it is **spacing, not span**. The load-bearing leg is restored on evidence
rather than on the collapsed metric.

Method worth reusing: decoding a saved SDR capture several ways is the cleanest way to separate a
**transmit** fault from a **receive** one. It cost nothing, needed no radios, and settled in minutes
a question a confounded metric had left open for a day.
Its transmitted signal is as clean as the TX-500's in SINR terms (AirSpy
LS-SINR 27.0–29.4 dB, distortion −30…−34 dBc, against the TX-500's 27.4–28.4 and −29), but its 41-tap
fit sits ~6 dB below its 161-tap fit (21.6…22.4 → 27.0…29.4) where the TX-500's does not — the same
smearing signature, on the transmit side. Re-decoding the AirSpy captures of that transmission, a clean
SDR at +32 dB so SNR cannot be the limit, makes it explicit:

| decoding the IC-7300's transmission, AirSpy @ +32 dB | rung 2 | rung 1 | rung 0 |
|---|---|---|---|
| shipping 6-tap | 4/4 | 0/4 | 0/4 |
| T/2 n12 / n20 / n32 | 4/4 | 4/4 | 4/4 |
| TX-500 transmitting (control) | 4/4 | 4/4 | 4/4 |

Two of the three radios therefore need the wide equalizer somewhere — the FTX-1F receiving, the
IC-7300 transmitting — and one receiver-only change covers both. A station cannot choose what the
other end transmits, so on this evidence the wide T/2 equalizer is the better **default** for the QAM
rungs, not an opt-in for one odd radio.

**Gated and taken, 2026-09-13: T/2 is now the station default.** `--t2` is
`argparse.BooleanOptionalAction, default=True`, with `--no-t2` to disable, and the `frac_spaced_rx`
reachability row moves `opt_in` → `required`. `AdaptiveLink`'s own constructor default stays `False`,
so sims, tests and the published results corpus are unchanged — only the deployable's behaviour moves.
**Tap count is not part of this** and stays at the shipped `turbo_config` value. It was excluded as
"genuinely mixed" on one cell — rung 0 on the IC-7300 transmit path, `T2n6` 2/3 against `T2n12` 3/3 in
the table above. **A second, independent SDR capture on 2026-09-13 removes that cell's ambiguity and
moves the question elsewhere.** Re-decoding the kept fixed-gain AirSpy IQ of the IC-7300's bursts
(captured during the IC-7300 → FTX-1F run, so a different coupling and a different session's drive
staging) gives `n6` 0/7, **`T2n6` 7/7, `T2n12` 7/7, `T2n20` 7/7 — rung 0 included**. Pooled with the
earlier table that is 5/6 for `T2n6` at rung 0, and span buys nothing on the transmit side at any rung.

So **spacing alone is the whole transmit-side fix, and this gate is sufficient for that radio.** But
the same session's end-to-end path tells the opposite story about the *receiver*: IC-7300 → FTX-1F
measures `T2n6` **0/9** against `T2n12` 6/9 (rungs 2 and 1 both 3/3, rung 0 0/3 at n12 and n20, 2/3
only at n32). Since `T2n6` decodes that identical transmission 7/7 off the SDR, the extra taps are
compensating for a **second, independent impairment in the FTX-1F's receive chain**, stacked on the
transmit one — not for the IC-7300. Tap count is therefore an open **receive-side** question.

**The station can now fly the answer (2026-09-13).** `--taps N` overrides the coherent rungs'
equalizer span — receiver-only and safe at one end, the same shape as `--t2`, threaded
`n_taps=getattr(args, "taps", None)` → `AdaptiveLink.n_taps` → `RungLink` → `replace(cfg, n_taps=…)`,
with register row `eq_span_override` (`opt_in`). **It is unset by default**, so each rung keeps its
shipped `turbo_config` value and nothing moves unless asked: verified directly — `RungLink(0, t2,
n_taps=None)` still builds 6 taps while 12 and 20 build 12 and 20. The flag rejects anything outside
2–64, quoting the measured band. Changing the ladder's own **default** remains an owner gate and has
not been taken.

Why the earlier evidence could not separate these: that test compared `n6` against `T2n12`/`n20`/`n32`
and never ran `T2n6`, so spacing and span moved together in a single comparison. Break a two-factor
claim with the cheap one-factor cell. The measured cost stays on record — the sim gate's −26 paired (p&lt;0.0001) on
`ccir_moderate` is why `--no-t2` exists and why this is worth revisiting against the first real
ionospheric path.

**Verified 2026-09-13 — four legs, all green.** The flag round-trips through the station's own parser
(no argv → `True`, `--t2` → `True`, `--no-t2` → `False`) and reaches the link as
`frac_spaced=args.t2`; `AdaptiveLink.__init__` still reports `frac_spaced=False`, so the narrow scope
held; the station suite (`test_station_v0_03_doc`, `test_preflight_gate`, `test_station_serve`) and the
reachability register both exit 0; and `run_station_sim.py` passes **with the new default active** —
5/5 points bit-exact, clean close, top rung climbing 803 → 1984 → 2901 → 5554 bps across +2…+22 dB,
wire SNR within 0.2 dB. That last leg is the informative one: the gate is green *with T/2 on*, so the
`ccir_moderate` penalty above does not surface on these profiles, which is consistent with the cost
being fading-specific rather than general. Gate on the exit code, not pytest's summary line — it
reaches `[100%]` here without printing one.

Ruled out on the way, each with a measurement (`16qam_battle_plan.md` §1, harnesses below): TX-500 ALC,
AGC, the Mac codec (clip 0.0 %), band-edge filtering and carrier offset (sim), LO phase noise (the
gain-error PSD is flat, not low-pass, and the tone's close-in pedestal does not rise with level),
sample clock (±100 ppm resampling flat within 0.2 dB; the decoder tolerates ±420 ppm),
noise-variance miscalibration, keying RFI, spurs, longer linear fits (161→641 taps buys ≤0.2 dB) and a
widely-linear fit for I/Q imbalance (+0.16 dB against a +0.07 null). Note the two claims that did
*not* survive, above: the preamp sweep was inert, and FTX compression is level-dependent rather than
absent. The
09-11 "dynamic-range squeeze / receiver overload" account and its level bracket are superseded: that
bracket was ISI-limited scatter at one or three trials per point, not an overload curve.

*Both of the next steps named here are now done (2026-09-13).* T/2 went through the owner gate and is
the station default — see the stamp above and §6; the tap count did **not** go with it. And the
IC-7300 cross-check ran: as a *receiver* it is clean (135/135 across the full ladder), but its
**transmitter** needs T/2, which an SDR re-decode isolated from any receiving radio. Harnesses:
`qam_diagnose.py` (step 0), `drive_knee.py` (TX-500 gain staging), `sinr_tools.py` (distortion-aware
SINR), `qam_structure.py`, `qam_eq_sweep.py`, `qam_eq_offline.py`, `qam_ftx_twin.py`,
`qam_airspy_control.py`, `qam_level_bracket.py`, `qam_spectrum_diag.py`, `why_*.py` (sims).

## 4. Sim gate — should the wide equalizer be the default? Sim said choose per link; the owner gate said default ON (2026-09-12, decided 2026-09-13)

**Superseded conclusion, intact evidence.** This section's sim gate concluded "do not default, select
per link", and on its own data that reading was right. The owner gate on 2026-09-13 went the other
way on **real-radio** evidence this section did not have: two of three bench radios *require* T/2
somewhere — the FTX-1F receiving (an error floor no SNR clears) and the IC-7300 **transmitting**
(isolated from any receiver by re-decoding a fixed-gain SDR capture four ways) — and a station cannot
choose what the far end transmits. Everything below still stands as the best fading data the project
has, and its measured cost is precisely why `--no-t2` exists and why this deserves revisiting against
the first real ionospheric path. The decision changed; the measurement did not.

**Evidence class `sim`** (on one *measured* channel for the upside). ~20 k decodes, all **paired**:
each configuration sees the identical waveform, fade and noise realisation, so the comparison is
McNemar on discordant trials, not two independent samples. Scripts + raw logs:
`eq_gate_sweep.py`, `eq_gate_paired.py`, `eq_cost_curve.py`, `eq_twin_upside.py` and their `*_log.jsonl`.

**The cost, where the radio adds no dispersion** (16QAM rungs, SNR 14/18/22, two independent runs
pooled, 2880 paired trials): shipping 6-tap 1871/2880 vs T/2 n12 1841/2880 — **b=58, c=28,
p=0.0016**. Small but real, and not uniform: **flat is exactly zero cost** (720/720 both), ccir_good
and ccir_poor are not significant, and the whole loss sits in **ccir_moderate (−26, p<0.0001)**.
Symbol-spaced widening is the opposite: n8 costs nothing on fading (+8, p=0.115).

**The upside, on the FTX-1F receive channel measured on the bench** (480 paired trials): shipping
44/480 → **T/2 n12 415/480**. Per rung: rung 1 **0/160 → 160/160**, rung 0 **0/160 → 95/160**.

**The two cannot be reconciled by a gentler setting.** Symbol-spaced n8/n10/n12 — the configurations
that are free on fading — recover **0/160 on rungs 1 and 0** of the dispersive channel. Only T/2
recovers them, and T/2 is precisely what costs on `ccir_moderate`. There is no free-lunch span.

So the ladder default stays as shipped and the wide T/2 equalizer is **not** switched on globally.
The obvious next move — pick one per link from a dispersion measurement — turns out to be the wrong
shape. **Decoding with both and keeping the CRC-valid frame dominates every fixed choice**, on the
same paired trials:

| | shipping n6 | T/2 n12 | either |
|---|---|---|---|
| no radio dispersion, 16QAM (3360 trials) | 62.4 % | 61.3 % | **63.3 %** (+31 over the better one) |
| ccir_poor | 41.4 % | 40.4 % | **43.3 %** (+16) |
| ccir_good | 53.7 % | 54.0 % | **55.1 %** (+9) |
| flat | 100 % | 99.6 % | **100 %** |
| QPSK rung 4 | 79.4 % | 83.0 % | **83.3 %** |
| measured FTX channel | 9.2 % | 86.5 % | **86.5 %** |

The T/2 cost disappears and the dispersion upside is kept whole, because in these simulated cells the
two equalizers fail on *different* frames.

**That last part does not reproduce on the real captures, and the claim should not be leaned on.**
Re-decoding all 69 real 16QAM bursts from the four on-air directions plus the AirSpy reference:
shipping 25/69 (36.2 %), T/2 n12 54/69 (78.3 %), **either 54/69 — a gain of exactly zero**. There is
not one real capture where the shipping equalizer decoded and T/2 n12 did not, in any direction. So
on air T/2 n12 simply dominates, and the decode-both advantage is so far a property of the simulated
fading cells near threshold (where both equalizers are marginal), not something measured on a radio.
Treat "run both" as insurance whose benefit is unproven on air, and T/2's dominance on real links as
the better-supported result.

Run as an ordered fallback — decode once, retry with the other only when the CRC
fails — the outcome is identical and the cost is well under 2×: **1.00 decodes/frame on flat, 1.38
across the no-dispersion 16QAM set, 1.46–1.59 on the faded profiles**, and on the FTX channel
T/2-first costs **1.14** (1.00 on rungs 1 and 2, 1.41 on rung 0). The cheap order differs by link —
shipping-first on a clean one, T/2-first on a dispersive one — and a link that has decoded once
already knows which, so steady state trends toward one decode per frame with the retry as the
exception. It buys this with CPU rather than SNR or airtime; whether that fits the deployment budget
is a port/Pi question this box cannot answer.

That matters because the measurement-based selector is fragile. On the genie statistic (fitting
against the known TX, so an upper bound on any pilot-based estimator, `eq_selector_safety.py`) the
41→161 tap gain does separate radio dispersion from ionospheric multipath, but only just: pooled
`ftx_twin` p10 = 1.80 dB against `ccir_poor` p90 = 1.57 dB. It also rises with SNR on every channel,
so `ftx_twin` at +14 dB (min 1.69) overlaps `ccir_poor` at +22 dB (max 1.79) — any fixed threshold
misclassifies, and misclassifying switches T/2 on exactly where the gate measured it losing.

One asymmetry survives either way: on QPSK (rung 4) T/2 wins even without radio dispersion (+21,
p<0.0001). Still owner-gated, and it needs a reachability row plus a station flag — `--t2` exists but
the tap count became settable on 2026-09-13 — `--taps N`, opt-in and unset by default — so today's
winning configuration can now be flown without moving any default.

**Prior art backs the mechanism and the fix.** Gitlin & Weinstein, *Fractionally-Spaced Equalization:
An Improved Digital Transversal Equalizer* (Bell System Technical Journal, 1981): a fractionally
spaced equalizer compensates *more severe delay distortion* than a symbol-spaced one, which suffers
aliasing, worth 2–3 dB on worst-case channels, and it equalizes the transmit and receive filters, not
just the channel — exactly the case here. Voiceband modems (V.32/V.34) adopted FSE for the same
reason. Audio-band filters typically contribute 3–5 ms of group delay, most of it in the bandpass
filter, which is the right order for the 2.3 ms measured across the FTX-1F's band edges.

## 5. Two-station exchange through real radios (2026-09-13) — two station faults fixed, one radio mis-set

`station_v0_03` at both ends on one Mac, TX-500 ↔ IC-7300 into dummy loads, a 3533-byte
Winlink-style payload, five runs, AirSpy control on the last three
(`two_station_exchange.py`). **Every run delivered 0 bytes**, and the reason changed three times.
Evidence class `RF-bench`; every SNR below is **uncalibrated** (the Stage 2 calibration — AGC off, a
band-noise recording, a gated calibration frame — was not run).

**Fault 1, fixed: the station had no transmit drive control.** `AdaptiveLink.transmit` →
`RungLink.transmit_burst` → `SoundDeviceAudio.play` pass the waveform through untouched, so the
station keyed at the modem's natural peak — measured **0.35–0.43** across the ladder against the
**0.90** the bench sweeps normalise to, i.e. **6.3–8.3 dB** of unrecoverable drive. That predicted
the weak link at ~3.2 dB where the exchange measured its CONNECT_ACK at 2.27 dB, agreeing within a
dB from an independent path. Added `--tx-peak` (opt-in, default off so existing callers key
byte-identically, range-guarded, and logged per key-down).

**Fault 2, fixed: the turnaround could not fit the 0.5 s slot, on any turn of any run.** Profiled
offline on saved captures: one anchor-rung `receive_burst` costs **0.334 s**, and the station adds a
fixed **0.3 s** `PTT_ALLOWANCE_S` into the same span — **~0.63 s before anything else happens**.
Added `--turnaround` (opt-in; capped at **2.55 s** because the CONNECT payload carries the
turnaround as 10 ms units in a single byte, so a larger value clamps on the wire and the two ends
silently disagree). At 2.0 s the handshake closed on the **first** try and the initiator went
**0/11 turns over slot**, from 7/7. A Python timing on one box bounds nothing about a Phase 3
port (CLAUDE.md) — this is a knob for the implementation actually running.

**Fault 3 — the IC-7300 was transmitting 29.8 dB low, and it is a RADIO SETTING, not the bench.**
*(This paragraph replaces an earlier reading that called it a "~20 dB path asymmetry" and named
tighter dummy-load coupling as the fix. That was wrong, and the coupling advice was tested and made
things worse — moving the dummies closer dropped the weak direction from −2 to −9 dB, because the
coupling lifted the noise floor more than the very weak signal.)*

The AirSpy control capture settles it from outside both radios' AGC and ALC (`airspy_tx_quality.py`,
run 6 direction B). Two burst clusters against a −52 dB floor, identified by the duration fingerprint
in each station's own log rather than by guessing:

| cluster | level | detected duration | logged key-downs | radio |
|---|---|---|---|---|
| upper | **+11.2 dB** | 1.3–1.4 s | TX-500: 4 × 1.73 s | TX-500 |
| lower | **−18.6 dB** | 4.8–6.6 s | IC-7300: 9 × 7.78 s | IC-7300 |

Nothing but the IC-7300 keys longer than 1.73 s in that direction, so the mapping is unambiguous;
detected durations run short because `_bracket` pads each burst with lead/tail silence. **Separation
29.8 dB.** Both signals are clean — 63 dB and 34 dB above the SDR noise floor — so this is low
*output*, not a dirty transmitter: audio drive too low to bring the ALC up. Fix is the radio's **USB
MOD Level**, front-panel state CAT cannot read.

This retroactively explains the whole campaign: why +1.1 dB of RF power changed nothing (the power
setting is irrelevant when drive never reaches the ALC), why `--tx-peak 0.9` did not rescue it, why
closer coupling made the measured SNR *worse*, and why five exchanges died on the ACK return path.
At frame level the responder decoded DATA six times at ~20 dB and replied each time while the
initiator heard the peer **twice in twelve key-downs** — delivery is counted at the SENDER, so data
that arrives and is never acknowledged reads as 0 B.

**Fix applied and VERIFIED ON AIR (2026-09-13).** Operator raised the Mac's output for that codec
−18 → −10 dBFS and the radio's **USB MOD Level 15 → 50**. The same AirSpy measurement then shows the
transmitter separation collapsing **29.8 dB → 7.1 dB** (IC-7300 −18.6 → +2.6 dB, about **+21 dB** of
on-air output), with both transmitters clean at 62 and 54 dB above the noise floor. Bench-side the
weak direction's fit-based SINR rose **6.7–6.9 → 14.4–14.8 dB** at peak 0.32. Note the operator's
front-panel observation ("the audio display barely moves") found this; seven runs of software
diagnosis did not, because every measurement available to the station sits *inside* the AGC/ALC
loops the fault was hiding behind.

**Delivery is still 0 B, so the chain is not yet closed** — reply hit-rate 3/22, and the remaining
blocker is open at the time of writing. Two things to carry forward:

- **`snr4k` is contaminated once the far transmitter runs at real power.** It estimates noise from
  the keyed silence *before* a burst, which is exactly where that transmitter's PA noise floor lands,
  so it read **−8…−10 dB** on a path whose LS-SINR is **+14.4 dB**. Worse, the station reports this
  figure on the wire and **rate control consumes it** — both sessions collapsed to the anchor rung
  while the link was in fact 14 dB. Judge these paths on LS-SINR; treat a reported `snr4k` from a
  close-coupled bench pair as unreliable.
- **Receive overload at the TX-500 was real but secondary**: `RXpk` pinned at 0.364–0.368 and OOB
  7.0 dB at drive 0.45. Confirmed by dropping the IC-7300 from 9.41 W to 1.96 W — a **6.7 dB power
  cut left LS-SINR unchanged** (14.6 → 13.9 dB mean, within the 1.9 dB spread of a single condition)
  while OOB fell 3.1–3.3 → 0.6–1.3. All that extra power was becoming distortion, not signal. **Less
  power is strictly better on this pair**, which is also why +1.1 dB earlier and closer dummy loads
  both failed to help.

**RESOLVED (run 8): the remaining failure is HALF-DUPLEX COLLISION, not the radio link.** The AirSpy
inventory of direction B closes exactly — **9 TX-500 transmissions on air against 9 logged
key-downs**, all at +10.0…+11.0 dB, and **14 IC-7300 key-downs against 14 logged**. Nothing is
missing and nothing is weak. But **3 of the 9 TX-500 replies began while the IC-7300 was still
transmitting**, found two independent ways that agree to under 0.1 s: as a +14.7…+15.9 dB step
*inside* a long IC-7300 burst, and as a strong-signal run starting mid-burst (t = 56.70, 123.55,
166.90 s). Each collision starts only **0.2–0.6 s into** the peer's key-down — the responder finishes
decoding and keys its reply just after the peer has given up listening and begun retransmitting.

So data crosses cleanly both ways and is decoded (the TX-500 took 6-frame bursts in 8 of 12 windows);
the reply is transmitted at full strength; and it lands where the peer is transmitting rather than
listening. **No amount of power, drive, SNR or acquisition tuning can fix that** — which is why eight
runs of level work did not. The responder's record-end→key-up median was **6.504 s** against a 2.0 s
slot plus 1.0 s guard, and the **turnaround wire field caps at 2.55 s** (10 ms units in one byte), so
the protocol cannot express the window this Python implementation needs. That is a genuine
protocol/implementation fit finding, not a bench artifact.

**UNTIMED LOCKSTEP: the full payload delivers, bit-exact (2026-09-13).** Evidence class `RF-bench`.
With the wall clock removed — each turn starting when the previous decode finishes, which is what a
single-machine bench can do and what a Phase 3 port would change anyway — the same two radios, same
drive, same 2 W carried the whole 3533-byte Winlink-style payload:

| | |
|---|---|
| delivered | **3533 / 3533 bytes, bit-exact** |
| retransmits | **0** |
| close | clean at both ends (`done=True` / `done=True`) |
| cost | 16 key-downs, 23 turns, 208 s |

`lockstep_exchange.py` drives the deployable's own stack — it reuses `station_v0_03.build()`, so the
ladder, `TurnConfig` and session wiring are identical to the station's — and calls the PHY
**burst-wise** (`link.transmit` → one keyed capture → `link.receive` → `sess.on_burst`). It does not
reuse `arq.two_station_sim.run_turn_session`, whose channel is invoked once per *frame*: a real-radio
adapter behind that interface would key once per frame and destroy the one-acquisition-per-key-down
property Stage 1 proved. Here that property held — 6-frame bursts decoded complete in a single
key-down, repeatedly.

**What this settles.** The ten timed exchanges failed on ORCHESTRATION alone. There is no
session-layer fault: the suspicion that 35 decoded DATA frames delivering 0 bytes implied a broken
reassembly, sequence window or re-chunk guard is now dead — the same code path delivers bit-exact
with zero retransmits once the scheduling is removed. Waveform, FEC, framing, CRC, ARQ accounting,
cumulative ACKs and the DISCONNECT/ACK close are all correct through two real SSB chains.

**What this does NOT establish, and must not be read as establishing.** (1) Timing: listen windows,
recovery ceilings and the role-asymmetric collision avoidance are deliberately bypassed, so a pass
here says nothing about them. (2) The fast rungs: delivery happened entirely at **rung 8 (803 bps)**,
the anchor, because rate control consumes the gap-contaminated `snr4k` that reads ~0 dB on this
close-coupled pair. Whether rungs 7→0 close end-to-end is a separate measurement. (3) The close took
three attempts (DISCONNECT unheard on turns 9/11/13, landing on 15), so the return path remains
marginal by that same contaminated measure even while decoding correctly.

**Tested and rejected as causes** (each cost a run): `--max-burst` 16 → 6 made spans slightly
*worse*; the acquisition gate fired **2 times in 36 windows** with `gate_audit_wrong = 0`; and raising
the IC-7300's drive to 0.9 made its link *worse*, because its ALC clamps — `RXpk` stays pinned at
0.20–0.27 across a 4× drive change.

**Two method notes.** A "merged timeline" across two stations' JSONLs is **not time-aligned**: each
`t` is relative to that station's own start and the responder launches ~4 s earlier, so a naive merge
shows the initiator receiving an ACK before the responder sent it. Per-station ordering is valid;
cross-station causality from the merge is not. And **transmit drive staging is session-specific** —
a stale note claiming the IC-7300 clamps at 0.03–0.05 cost a whole sweep direction; it measured
linear to 0.9 the next day, because front-panel USB MOD GAIN is state CAT cannot read.

## 6. Full ladder through two real SSB transceivers — it closes (2026-09-13)

Evidence class `RF-bench`. Both directions, rungs **8 → 0** (803 → 5554 bps), three bursts per rung,
each capture decoded four ways (shipping `n6`, `n12`, shipped `--t2`, `T2 n12`) **and** simultaneously
by an AirSpy HF+ as an independent control (`run_direction.py AIRSPY=1`). IC-7300 at 2.0 W, drive
staged per radio against the OOB detector, both rigs into dummy loads.

**TX-500 → IC-7300: 135 decodes, 135 successes.** Every rung, every configuration, every AirSpy
control — including **rung 0 (16QAM r3/4, 5554 bps) 3/3 on stock `n6`**, with no T/2 required.

**IC-7300 → TX-500**, the weak direction:

| rung | bps | n6 | n12 | T2n6 | T2n12 | AirSpy |
|---|---|---|---|---|---|---|
| 8, 7, 6, 5, 4, 3 | 803–2901 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| 2 | 3703 | 0/3 | 3/3 | 3/3 | 3/3 | 2/3 |
| 1 | 4344 | 0/3 | 0/3 | 0/3 | 2/3 | 0/3 |
| 0 | 5554 | 0/3 | 0/3 | 0/3 | 1/3 | 0/3 |

**The difference between the two directions is SNR, not the waveform.** LS-SINR runs 20.8–25.1 dB
one way and 11.4–15.7 dB the other; rungs 1 and 0 want roughly 15–20 dB. Same code, same radios,
same waveform — the ladder closes completely at 20 dB and falls short of the top two rungs at 11 dB.

**The AirSpy control is what makes that safe to claim.** In the weak direction the SDR fails on
rungs 1 and 0 as well (0/3), which clears the TX-500's receive chain: unlike the FTX-1F in §3, both
a real radio and a clean SDR see the same shortfall, so the limit is the link. On rung 2 the radio
actually beat the SDR (3/3 against 2/3).

**T/2 is again the lever at the margin**, now on a second, unrelated radio pair: it is the only
configuration that takes rung 1 or rung 0 at all in the weak direction, and the only one that lifts
rung 2 from 0/3 to 3/3. That reproduces the §3 FTX-1F finding across different hardware and is
relevant to the owner-gated question of whether `--t2` should be the default on the QAM rungs.

Not claimed here: that the fast rungs carry a live *exchange*. The untimed lockstep run in §5
delivered its payload entirely at rung 8, because rate control consumes the gap-contaminated
`snr4k` (~0 dB on this pair) rather than the LS-SINR. Single-burst ladder closure and exchange
throughput are separate measurements.

**Second pair, same result — FTX-1F → IC-7300: 135 decodes, 135 successes.** Every rung, every
configuration, every AirSpy control, **rung 0 (5554 bps) 3/3 on stock `n6`**. With the TX-500 pair
above that is **270/270 across two independent radio pairings**, so full-ladder closure through a
real SSB chain is not a property of one pair of radios.

It also lands the prediction the §3 finding implies: this direction needs **no T/2** (`n6` 3/3
throughout), because the FTX-1F is *transmitting* and the clean IC-7300 is receiving. T/2 is a
property of the FTX-1F's **receive** chain, so it is the reverse direction that should require it —
and that direction is the third independent test of the owner-gated `--t2` default question.
Supporting the same reading: snr4k ≈ 19.7 dB with a 41→161 tap gain of only **+1.67 dB**, i.e. a
short clean channel, against the +7.5 dB seen when the weak TX-500 path was the receiver.

## THE COUPLING IS LEAKAGE AND IT IS NOT A STABLE CHANNEL (2026-09-25) — read this first

**Measured: 20 dB between adjacent key-downs.** Four consecutive 2 s blocks, IC-7300 → FTX-1F,
seconds apart, nothing touched between them:

    RXpk  0.168   0.027   0.278   0.241
    SNR      —   -37.9   +24.1   +26.5   dB@4k

The two rigs sit in dummy loads and the path between them is whatever leaks across the table.
Stray paths do this. No thermal drift, PA fault, oscillator drift or compression produces a 20 dB
step in seconds, and a software selftest passes 1/1 throughout.

**What that costs.** Every level this bench has ever produced rests on that coupling. The tight
0.8 dB spreads it also shows are what it looks like *while the path happens to sit still for a few
minutes*, not a property of the bench. A single unpaired measurement here is close to worthless;
even a paired one needs its arms interleaved on a timescale shorter than the wander, which is of
order a minute.

**The fix is not more diagnosis — it is to stop using leakage as the channel.** Run a cable
between the two rigs through a fixed attenuator chain (≈40–60 dB, with the IC-7300's 20 dB pad
staying in line). That makes the path repeatable to a fraction of a dB and makes a drive→SNR
calibration mean something. Radiated leakage across a table cannot be calibrated, only sampled.

**A whole evening was spent chasing deterministic causes for this**, each one measured and
falsified in turn: transmit frequency drift (stable to 0.09 Hz over 4 minutes, +16.66 Hz fixed
two-radio offset), PA broadband noise when keyed (+0.1 dB), a risen noise floor (unchanged,
−49.1 dBFS against −48.2 earlier), the AirSpy's USB streaming (fails identically with it idle),
transmit compression (0/4 at every drive from 0.083 down to 0.022), and the IC-7300's receive
configuration (RF gain full, ATT 20, NB/NR/ANF off). Those falsifications are worth keeping —
they are why the leakage explanation is the one left standing, and they are cheap to re-check.

## RETRACTED — the operator effect is not demonstrated (2026-09-25)

An earlier version of this section reported that the operator's body took the link from 0/6 to
6/6 (Fisher p = 0.0022) and called it confirmed. **That does not survive the variability above.**
If the path wanders on a timescale of a minute, a run of six bad blocks followed by six good ones
is an ordinary draw, and the intervention cannot be separated from the wander. The hypothesis is
plausible — a seated adult is ~0.17 wavelength of lossy dielectric in the near field at 28.58 MHz
— and it is *unproven*. `operator_in_the_path.sh` cannot settle it either, for the same reason;
settling it needs the wired path above, after which a body in the room should do nothing at all.

## OPEN — the operator may be part of the channel (2026-09-25, UNTESTED)

**Read this before trusting a level measured on this bench.** The two dummy loads sit on opposite
sides of a table and the coupling between them is leakage across it — so anything in that path is
part of the channel, including the person at the table. At 28.58 MHz a seated adult is ~0.17
wavelength of lossy dielectric in the near field.

Two observations from 2026-09-25 that raised it, and they are not equally strong:

* **A slow ~2.5 dB loss across an evening**, measured on the high-SNR direction where the
  estimator is nowhere near its own noise (FTX-1F hearing the IC-7300: 27.5 → 25.0). This is
  equally consistent with thermal, supply sag, or an operator who sat down and stayed. It does
  **not** discriminate.
* **One key-down at −15.6 dB between neighbours at +1.5 dB** (`rung_trials`, rung 8, peak 0.083,
  5/6). Thermal and battery sag cannot produce a 17 dB notch for two seconds and then recover.
  A moving absorber in a leakage path can, and deep brief nulls are exactly what near-field
  coupling with partly-cancelling contributions does.

`operator_in_the_path.sh` tests it: 4 blocks seated, 4 clear of the table, twice over. The
alternation is the design — it cancels monotonic drift, so any surviving difference is the body
and not the hour. Falsifier written first: if seated and away agree inside the block-to-block
spread a healthy bench shows (**0.8 dB** over 8 key-downs, measured the same evening), the
operator is not the mechanism and the drift is an equipment question.

**Why it matters beyond one session.** If real, every level on this bench carries an uncontrolled
operator-position term, and paired/alternating designs stop being a nicety. The counter-evidence
is that earlier campaigns held session-wide spreads of 0.08–0.99 dB, tighter than a 2 dB body
effect allows — so if the operator was seated throughout those, it was at least *consistently*
seated, which would make this a procedure item (fix and note the operator's position) rather than
something that invalidates the corpus. Until it is run, treat a single unpaired level on this
bench as ±2 dB.

## Method learnings (2026-09-12)

Most of the day went to measurement errors, not to the radios. Each of these produced a confident
wrong answer before it was caught, and each is now handled in the harnesses:

- **`snr4k_db` is gap-based and cannot see in-burst impairment.** It measures noise in the silence
  before the burst, so dispersion, distortion and anything else riding the signal counts as *signal*.
  The FTX-1F read +20…25 dB while its true SINR was 14…19. Measure against the known transmitted
  waveform instead (`sinr_tools.ls_sinr`), and **fit long**: 41 taps under-fits a dispersive receiver
  and reports its ISI as "−20 dBc distortion". The 41-tap vs 161-tap gap *is* the dispersion metric.
- **Tone-based gain-staging under-estimates the backoff a burst needs by ~5 dB.** A tone has 3 dB
  peak-to-average; a 16QAM burst has 8.4. `drive_knee.py` finds the ALC knee, but confirm the
  transmitter on an actual burst (AirSpy LS-SINR) before trusting the level.
- **Anchor a stepped-tone comb by tone-to-gap contrast plus onset refinement**, never by "the last
  detected run" and never by plain correlation: 7 equal tones correlate almost as well one period
  off, and a 0.25 s slip puts the gap windows onto tones — which once read as a 34 dB noise rise.
- **Lock in at the tone frequency the capture actually shows.** A receiver 37 Hz off loses ~20 dB in
  a short window at the nominal frequency, which faked "the FTX is levelling its output".
- **Controls decide things; single captures do not.** An SNR-matched control (clean capture noised
  down to the suspect chain's SINR) killed three hypotheses in minutes, and re-decoding at +32 dB
  removed SNR from the argument entirely. Save every capture — offline re-decodes answered most
  questions without airtime, and equalizer variants cost nothing once the captures exist.
- **Test both directions, and swap in a third radio.** Dispersion turned up on the FTX-1F's *receive*
  side and the IC-7300's *transmit* side. One pair in one direction would have given the wrong answer
  twice: first "the FTX is broken", then "it's an FTX quirk, leave the default alone".
- **Free software levers before physics.** The wider-equalizer re-decode (§B step 2 of the battle
  plan) was the step that found the cause, and it was available from the first saved capture.

CAT quirks worth knowing: the TX-500 won't report power, ALC, compressor or meters (front panel only)
and its AGC is a time constant 1–10 with no OFF; the FTX-1F clamps RFPOWER at its maximum and its
"SLOW" AGC still rides data; the IC-7300 won't take AGC OFF over CAT (FAST/SLOW only), splits its
audio into two CoreAudio devices, and is a 100 W radio — `bench_rigs` caps it at 10 W and refuses to
key above that or when power cannot be read.

## Reproduce / gotchas

Run with BLAS threads pinned. `ladder_campaign.py` auto-detects the TX-500 codec (a `USB Audio
Device` with output channels) and gates on a coupling pre-check (aborts if <8 dB over floor, i.e.
the TX-500 is too far from the AirSpy antenna). Two recurring bench gotchas:

- **The sounddevice index shifts every session** (AirPods connecting, radios re-plugged) — always
  auto-detect by name + verify, never hardcode. A wrong index silently transmits into a keyed radio
  with no audio (looks like "no coupling").
- **Coupling depends on TX-500↔AirSpy-antenna distance** — moving the radios apart dropped it 26→3 dB
  (undecodable). Keep the transmitting radio near the AirSpy antenna for the SDR-monitored campaign.
