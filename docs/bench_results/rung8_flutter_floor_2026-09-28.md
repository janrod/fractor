# The anchor's `flutter` floor is a front-loaded-sync limit, not the equalizer: two timing classes, one selector miss

**Evidence class:** `passband-sim` for every number here (the station chain at 48 kHz, +8 Hz dial,
the frame at a random offset in a 3× window, AWGN referenced to `tx_power`); the coherence-time
arithmetic is `theory`. Nothing here has been on the air. **Date:** 2026-09-28.
**Harness:** `scripts/run_rung8_flutter_floor.py` (legs `repro`, `decompose`, `family`, `profile`,
`cost`; `--report`), tests in `scripts/tests/test_run_rung8_flutter_floor.py`. **Data
(gitignored):** `results/rung8_flutter_floor.jsonl`, `results/rung8_flutter_profile.jsonl`.
**Shipped 2026-09-28 (owner gate 11): `opt3` is the coherent receiver's default** — see
"Shipped" at the end for the validation. The measurement below was made with every option as
a receiver-only variant monkeypatched onto one `RungLink` inside the harness, and **every arm
called C in the tables below is now the harness's `pre11` arm** (`arq.phy.RX_BEFORE_OPT3`); the
bare `RungLink(rung)` is opt3. *Superseded wording, kept for the record: "Code changed in
`modem/`: none. Defaults moved: none."*

## The question

`repricing_package_2026-09-28.md` §1 measured rung 8 — the coherent BPSK anchor every session opens
on, the safe family (pilots 20/48, no Doppler gate) — through the shipped receiver on five channels
and found it flat at **FER 0.06–0.09 from +4 to +26 dB@4k on `flutter`** (0.5 ms / 10 Hz, 256
blocks/cell) while its genie-timed baseband arm reads **0.000 from +2 dB**, and `moderate`/`good`/
`poor` go to ≤ 0.02. The 2026-09-28 acquisition-gate fix had already taken that cell from 0.385
(the receiver shipped 2026-09-27) to 0.062; what was left was undiagnosed. Rungs 5/6/7 share the
framing and the missing Doppler gate, so the ladder will select all four on a channel like this
whenever the SNR allows.

Same audio, same equalizer, same code: the floor lives between the recording and the turbo loop.

## Mechanism hypothesis and falsifiers, written before the sweep

`flutter`'s 10 Hz is a 2σ Doppler width (`channel_sim/watterson.py`), so σ_f = 5 Hz and the
Gaussian autocorrelation `exp(−2π²σ_f²τ²)` falls to 0.5 at **37.5 ms = 75 symbols** at 2000 Bd
(`theory`; `moderate` 750 ms, `poor` 375 ms, `good` 3.7 s). Three front-end stages integrate
coherently over longer than that — `_fine_timing` over the 120-symbol (60 ms) PN preamble,
`_refine_cfo` over a 0.75 s baseline sized for 1 Hz, and `select_tap_lead`'s LS fit over the same
120-symbol run — and each was sized on a slow channel. Expected coherent-gain fraction over a
window, `(1/T²)∬R(t−t')`: 120 symbols keep **0.78** (−1.1 dB) on `flutter`, the 0.75 s CFO baseline
keeps **0.10**, a 20-symbol pilot run 0.99; on `poor` all three are ≥ 0.71 and on `moderate` ≥ 0.90.
The prediction was that the floor is the sum of those three, dominated by fine timing.

The falsifiers (verbatim in the harness docstring): **D1** genie timing removes ≥ 80% of C's
pooled +14…+26 floor, else timing is not dominant; **D2** genie CFO alone removes < 50%, else the
CFO stage is co-dominant; **D3** both genies pool ≤ 0.02, else something past the front end
contributes; **D4** the timing tracker moves ≤ 10 discordant blocks; **D5** rungs 5/6/7 carry the
same floor with the same cure (gT leaves ≤ 20% of C); **D6** no option arm loses a knee cell on
`awgn`/`moderate`/`good`/`poor` at exact McNemar p < 0.05, pooled losses ≤ wins; **D7** correctly
synchronised failures are < 20% of C's failures, so the within-frame profile is a footnote.

## Known-good first: the harness reproduces the published rows block for block

Arm C is the bare `RungLink(8)` of today (peak gate 0.05, fallback alignment). Against the stored
records behind `repricing_package_2026-09-28.md` (same seeds, first 128 blocks of each 256-block
cell), every `ok` array is **identical, 128/128, on all seven cells**: `awgn` +20 (0.000), `good`
+20 (0.000), `moderate` +8/+20 (0.000/0.000 — the published 0.004/0.008 are 1 and 2 blocks in the
second half), `poor` +20 (0.016), `flutter` +8 (0.062) and +20 (0.047; the published 0.062 is
16/256 of which 6 sit in the first 128).

## Decomposition — rung 8 `flutter`, 256 blocks/cell, every arm on the same audio

Paired win/lose is exact McNemar over the whole +8…+26 grid (1024 blocks per arm).

| arm | +8 | +14 | +20 | +26 | pooled +14…+26 | vs C w/l (p) |
|---|---|---|---|---|---|---|
| **C** shipped | 0.082 | 0.066 | 0.062 | 0.062 | **0.064** (49/768) | — |
| noFC (fine CFO off) | 0.066 | 0.070 | 0.078 | 0.051 | 0.066 | 17/15 (0.86) |
| gCFO (genie CFO) | 0.074 | 0.078 | 0.066 | 0.051 | 0.065 | 19/18 (1) |
| **gT (genie timing)** | 0.012 | 0.008 | 0.000 | 0.012 | **0.007** (5/768) | **68/6 (2e−14)** |
| gT+gCFO | 0.016 | 0.008 | 0.008 | 0.008 | 0.008 | 65/5 (2e−14) |
| noTrack (tracker off) | 0.070 | 0.070 | 0.066 | 0.059 | 0.065 | 6/4 (0.75) |
| noAlign (`tap_lead_max=0`) | 0.469 | 0.438 | 0.469 | 0.445 | 0.451 | 0/396 (1e−119) |
| legacy gate | 0.082 | 0.414 | 0.367 | 0.398 | 0.393 | 5/258 (1e−69) |
| segT (segmented PN correlation) | 0.055 | 0.070 | 0.082 | 0.066 | 0.073 | 19/19 (1) |
| fcb (CFO baseline 0.05 s) | 0.070 | 0.074 | 0.070 | 0.051 | 0.065 | 14/12 (0.85) |
| **fbAll (fallback tries every lead)** | 0.039 | 0.039 | 0.047 | 0.039 | **0.042** | **28/0 (7.5e−9)** |
| opt (segT + fcb + fbAll) | 0.027 | 0.039 | 0.059 | 0.043 | 0.047 | 42/15 (5e−4) |
| wideT (fine window +136 sym) | 0.082 | 0.059 | 0.051 | 0.047 | 0.052 | 17/8 (0.11) |
| **pilotT (timing from all known symbols)** | 0.016 | 0.027 | 0.016 | 0.023 | **0.022** | **52/3 (1.5e−12)** |
| opt2 (pilotT + fcb + fbAll) | 0.000 | 0.004 | 0.000 | 0.000 | **0.001** | 69/0 (3.4e−21) |
| **opt3 (pilotT + fbAll)** | 0.000 | 0.004 | 0.000 | 0.000 | **0.001** (1/768) | **69/0 (3.4e−21)** |

* **D1 holds: timing is the floor.** Handed the true frame start and nothing else, 0.064 → 0.007
  (68 won, 6 lost). The genie's residual 5–6/768 is within a few blocks of the published baseband
  genie (0/768), so **D3 holds** too: nothing past synchronisation contributes — the equalizer,
  the DD window, the pilot spacing and the noise-variance estimate all track 10 Hz once the frame
  is found, which is what the baseband row already said and `fast_fade_ws5.md`'s "Doppler-limited"
  reading of this cell had wrong.
* **D2 holds: the CFO stage is inert here.** The fine-CFO stage does read the fade as a carrier
  (median |error| 2.1 Hz, 90th percentile 4.3–4.8 Hz against 1.0/2.6 with the stage off or the
  baseline at 50 ms), exactly as the 0.10 coherent-gain fraction predicts — but BPSK with a
  64-symbol DD window absorbs a few Hz, and the genie CFO changes 19/18 blocks either way.
* **D4 holds:** the tracker is 6/4.
* `noAlign` and `legacy` are the two receiver defects fixed 2026-09-27/28 seen from this channel:
  without the fallback alignment 45% of frames fail (half the frames anchor +1 symbol late on
  the 0.5 ms echo), and the legacy gate loses 0.39 from +14 up.
* CPU, median per decode as a ratio to C (a ratio, never a budget; macOS arm64, BLAS pinned):
  segT 1.02×, fcb 1.00×, fbAll 1.00×, opt 1.01× — none of the options is a second receiver.

### Where C's failures go, from its own traces

| SNR | failures | gross timing (|err| ≥ 2 sym) | +1 late, selector chose lead 0 | +1 late, lead tried | fade read as CFO | synchronised but failed |
|---|---|---|---|---|---|---|
| +8 | 21 | 10 | 9 | 0 | 1 | 1 |
| +14 | 17 | 10 | 7 | 0 | 0 | 0 |
| +20 | 16 | 12 | 4 | 0 | 0 | 0 |
| +26 | 16 | 10 | 5 | 0 | 1 | 0 |

**D7 holds**: 1 of 70 failures is synchronised, so the within-frame error profile is a footnote
(below). The floor is two classes:

**(i) The late anchor the selector misses — ~2.5% of frames, and `fbAll` removes it.** On every
fading profile the PN argmax lands on the second path about half the time (`timing_under_fading_
2026-09-22.md`); here 117–120 of 256 frames anchor +1.04 symbols late at every SNR. The fallback
alignment rescues them when `select_tap_lead` picks a lead ≥ 1 from the preamble's wide-window LS
fit — on `flutter` that fit is a 60 ms average of a channel that turns in 37 ms, and on 4–9 blocks
per 256 it reads no pre-cursor energy and returns 0, so the fallback pass is never spent. Trying
every lead 1…4 on a failed P=0 pass instead of only the selected one takes 0.064 → 0.042, **28/0**,
at 1.00× median CPU because it only runs on failing frames.

**(ii) Gross mis-timing — ~4% of frames, in two sub-classes, and the segmented correlation does
not touch it** (segT 19/19). Read directly on the 42 gross blocks:

| SNR | gross | (A) coarse timing early by > 8 sym, true start OUTSIDE the fine window | (B) inside the window, true peak outranked | B: preamble fade depth (median, dB rel. frame) | B: rank of the true start |
|---|---|---|---|---|---|
| +8 | 10 | 3 | 7 | −5.8 | 114 |
| +14 | 10 | 5 | 5 | −7.1 | 4048 |
| +20 | 12 | 4 | 8 | −5.3 | 114 |
| +26 | 10 | 6 | 4 | −8.1 | 1049 |

*(A), 18 of 42.* The Schmidl-Cox plateau of a 16×16 repeated preamble is 256 symbols long and
fading inside it moves the argmax: on `flutter` +20 the coarse error is < −8 symbols on **4/256**
blocks (0/256 on `moderate`; medians +0.6/+0.9, 95th percentiles +2.6 on both), and the measured
class-A errors are 47–84 symbols early. `_fine_timing` searches `coarse − 4 … coarse + 264`
symbols, so a coarse estimate more than 8 symbols early puts the true start past the window's
edge and a sidelobe wins — with the true correlation 2–5× stronger than the one chosen (86 vs 44,
64 vs 30, 122 vs 30, 114 vs 24). This is a window constant, and `wideT` prices widening it.

*(B), 24 of 42.* Coarse timing right (±2 symbols), the true start inside the window, and the
120-symbol preamble in a −5…−8 dB fade with its phase turning inside the run: the true correlation
ranks 13th to 4048th among the candidates. No metric on the preamble alone recovers this — it is
the front-loaded-sync limit `prior_art_phy.md` §11 names (*"sync spread through the frame, not
front-loaded"*: FT8's three Costas arrays, STANAG 4285's sync every 106.67 ms, MIL-STD's mini-
probes). The frame carries 47 pilot runs 34 ms apart that see the channel at 47 more instants,
and `_timing_score` already scores timing that way to gate the tracker; `pilotT` prices using it
as the timing estimator.

**Measured, the two sub-classes separate exactly as read.** `wideT` (the PN correlation over the
wider window) takes the gross count from 10–12 to 6–10 per 256 — class A only — and the floor
0.064 → 0.052 (17/8, n.s.). `pilotT` takes the gross count to **0, 1, 0, 0 per 256** at the four
SNRs, both classes, and the floor to **0.022 (52/3)**; what it leaves is the selector-0 class
(its +1-late count is unchanged at 118–134, as it must be: the score's argmax lands on the
stronger path exactly as the PN correlation does), which is `fbAll`'s. Together — `opt3`, run
after the cost leg priced the fixed CFO baseline out — the floor is **0.001 (1/768, 69/0
against C)** against the genie's 0.007: 0.000 / 0.004 / 0.000 / 0.000 at +8/+14/+20/+26, and
`opt2` (the same plus the 50 ms baseline) reads the identical 0.001, so on the anchor the CFO
stage needs no change at all.

## The rest of the safe family — rungs 5/6/7 `flutter`, 128 blocks/cell

**D5 fires on all three: the mechanism is constellation-dependent.** Pooled +20…+26 FER (256
blocks), paired win/lose against C over +14…+26:

| rung | C | gT | gCFO | gT+gCFO | B (baseband genie, `sim`) | fbAll | fcb | wideT | pilotT | opt2 | opt3 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 `safe-16qam` | 0.566 | 0.570 (49/47) | **0.309** (104/13) | 0.289 (117/14) | **0.145** | 0.406 (55/0) | 0.438 (78/36) | 0.547 (6/0) | 0.535 (40/22) | 0.270 (127/11) | **0.398** (80/11) |
| 6 `safe-8psk` | 0.254 | 0.281 (38/51) | **0.148** (61/18) | 0.105 (72/24) | **0.008** | 0.172 (29/0) | 0.195 (46/30) | 0.238 (6/2) | 0.207 (34/16) | 0.074 (71/7) | **0.133** (50/6) |
| 7 `safe-qpsk` | 0.102 | 0.062 (27/12) | 0.113 (13/14) | **0.023** (36/10) | **0.000** | 0.074 (15/0) | 0.102 (12/12) | 0.066 (12/1) | 0.047 (23/3) | 0.012 (36/2) | **0.016** (34/0) |
| 8 `bpsk` (256 blocks) | 0.064 | **0.007** (68/6) | 0.065 (19/18) | 0.008 (65/5) | **0.000** | 0.042 (28/0) | 0.065 | 0.052 (17/8) | 0.022 (52/3) | 0.001 (69/0) | **0.001** (69/0) |

The two front-end errors are the same on every rung — the timing classes above, and the fine-CFO
stage reading the fade as a 2–5 Hz carrier offset — but what each constellation can absorb is
not. BPSK with a 64-symbol DD window shrugs off a few Hz, so on rung 8 only timing shows. QPSK
needs both (0.102 → 0.062 with genie timing, → 0.023 with both genies, and the baseband genie is
0.000). 8-PSK and 16-QAM are dominated by the CFO mis-read (genie CFO alone 0.254 → 0.148 and
0.566 → 0.309; genie timing alone changes nothing). The baseband genie column bounds what the
front end can ever give back: 8-PSK's own limit at 10 Hz is **0.008**, so the whole 0.254 is
front end and `opt2` reaches 0.074; 16-QAM's is **0.145** (`sim`, 384 blocks) — the higher-order
equalizer is itself Doppler-limited at 10 Hz, and the best front end tried leaves 0.27. `fbAll`
wins on every rung (55/0, 29/0, 15/0, 28/0); `pilotT` wins on every rung; the 50 ms CFO baseline
(`fcb`) helps 16-QAM (78/36) and 8-PSK (46/30), is neutral on QPSK and BPSK, and is priced below.

## The cost of each option — every coherent rung at its knee, 64 blocks/cell

Rungs 0–8 × {`awgn`, `moderate`, `good`, `poor`} × three SNRs bracketing each rung's chain
crossing (`repricing_package_2026-09-28.md` §2), 108 cells, option against C on identical audio.
Pooled won/lost per channel (exact McNemar p); no cell anywhere was lost at p < 0.05.

| option | awgn | moderate | good | poor | D6 |
|---|---|---|---|---|---|
| `fbAll` | 0/0 | **27/0** (1.5e−8) | **38/0** (7.3e−12) | **25/0** (6e−8) | holds — never loses a block, wins at every fading knee |
| `pilotT` | 0/0 | 12/8 (0.5) | 15/13 (0.85) | **14/1** (0.001) | holds |
| `wideT` | 1/0 | 3/0 | 0/0 | 4/0 | holds |
| `opt2` (pilotT + fcb + fbAll) | 0/0 | 32/4 (1.9e−6) | 33/15 (0.013) | 37/12 (5e−4) | holds — but `fbAll`'s wins mask `fcb`'s losses inside it |
| **`opt3` (pilotT + fbAll)** | 0/0 | **33/1** (4.1e−9) | **40/5** (7.9e−8) | **39/1** (7.5e−11) | holds — the honest combination, no cell lost, wins at every fading knee |
| `fcb` (CFO baseline 0.05 s) | 0/0 | 11/18 (0.26) | **7/36** (9e−6) | 10/19 (0.14) | **fires**: a baseline sized for 10 Hz loses on slow channels |
| `segT` | 0/0 | 2/0 | 4/2 | 2/3 | fires (pooled `poor` 2/3, n.s.) and buys nothing on `flutter` |

Two of the three timing options are free at the knee on every channel. The list-decoding
fallback is better than free: on `moderate`/`good`/`poor` at the knee it recovers 90 blocks and
loses none, because the same selector miss that costs 2.5% on `flutter` happens on the slow
channels too, less often. The fixed 50 ms CFO baseline repeats the fixed-tap-lead lesson
(`tap_lead_column_2026-09-23.md`): right for the channel it was sized on, wrong elsewhere — the
0.75 s shipped value is the same kind of constant with the opposite channel in mind, and the
answer is a baseline that follows the measured Doppler, not a different constant. Receive CPU on
the `flutter` grid, median ratio to C: `fbAll` 1.00×, `pilotT` 1.02×, `wideT` 1.03×, `opt2` 1.01×
(1.56× at +8 dB where more frames take the second pass), `opt3` 1.22× (1.13–1.30 across the four SNRs; measured at load 11–14 with other agents' sweeps running, so read the spread, not the digit) — none is a second receiver.

## Footnote: the within-frame profile

Rung 8 `flutter` +20 dB, all 256 blocks, first-iteration channel-LLR sign-error rate per pilot
block (68 symbols) against the block's fade envelope, for every failed frame (16 under C, none
under gT at this cell). The twelve gross-timing frames read **0.48–0.52 in every position
decile** — a frame decoded 91–244 symbols from where it starts is noise end to end, and their
envelope deciles (−8…+3 dB) carry no structure. The four late-anchor frames the selector missed
read **0.17–0.22 mean, patchy by position (0.00–0.46 per decile)** with no relation to the fade
envelope (Pearson over their 47 blocks not computable at n = 4 frames; by eye the deciles at
−3…−5 dB are no worse than those at +1). That is the signature of the +1-symbol anchor, not of a
fade: the unmodelled first path's contribution varies with the two taps' relative phase per
pilot block, so the errors track the path ratio rather than the envelope. No frame in this cell
failed with correct timing, so there is no per-position tracking loss to profile. Data:
`results/rung8_flutter_profile.jsonl`.

## Classification

**Design, not a defect — with one half that is arguably a defect fix, and nothing shipped here.**

The floor is not the equalizer, the pilot spacing, the DD window, the noise variance or the
chain's channel path: with the frame found, rung 8 decodes 10 Hz flutter at the genie's 0.007
(D3). It is the coherent front end sized for slow fading: the 120-symbol PN preamble as the sole
timing reference, the 0.75 s residual-CFO baseline, and the lead selector's 60 ms LS fit. Each is
a constant that was right for `moderate` and is carried onto a channel whose coherence time is
20× shorter — the same shape as P11's preamble ("sized for the deepest rung and carried
everywhere") and the fixed tap lead. That is a limitation of the design, and every remedy changes
what the receiver does on every channel, so it is a gate, not a repair. `fast_fade_ws5.md`'s
reading of this cell — *"Doppler-limited at 10 Hz… the tracking loss ARQ cannot rescue"* — is
withdrawn for BPSK/QPSK/8-PSK by the genie arms (baseband genie 0.000/0.000/0.008) and stands
only for 16-QAM (0.145).

Options, each receiver-only, no wire change, priced above:

1. **List-decode over the alignment hypotheses (`fbAll`).** On a failed P=0 pass, try every lead
   1…`tap_lead_max` rather than only the selected one. Strictly no worse than shipped on any frame
   (a frame shipped decodes is returned unchanged), 90/0 at the fading knees and 28/0 on `flutter`
   rung 8, 1.00× median CPU. **Closest to a defect fix**: the fallback exists to rescue the late
   anchor and the selector's job is to tell it which lead — on `flutter` the selector is wrong
   4–9 times in 256 and the fallback then never runs. It still widens the CPU tail (up to four
   extra passes on a frame that fails every lead) and is a behaviour change on every rung, so it
   is recorded as a gate with the measurement that makes it cheap to take.
2. **Timing from every known symbol (`pilotT`).** Replace the 120-symbol PN correlation with the
   per-run non-coherent score over preamble + 47 pilot runs, on the wide window. Removes both
   gross classes (0–1 gross per 256), 52/3 on `flutter`, never loses a knee cell (12/8, 15/13,
   14/1), 1.02× CPU. Design cost: it is the timing estimator on every frame; `_resolve_cfo_wrap`
   still ranks wrap hypotheses on the PN correlation of a short segment (unchanged here); a frame
   that does not fit inside the filter falls back to the PN rule; and the score's sidelobe
   structure at the deep-SNR end (rung 8 at −2…0 dB was inside the cost grid and read 5/0) is
   measured only at the knee, not below it.
3. **Widen the fine-timing window (`wideT`).** +136 symbols on the upper edge: class A only,
   17/8 on `flutter`, free elsewhere (8/0). Subsumed by 2, which searches the same window.
4. **A CFO baseline that follows the Doppler.** The fixed 50 ms baseline wins on 16-QAM/8-PSK
   under flutter and loses 7/36 on `good`; the shipped 0.75 s is the mirror image. The station
   knows its Doppler after the first coherent decode (`last_doppler_hz`, the C3 estimator), so the
   baseline could be `min(0.75 s, k/σ_f)` per session — unmeasured, and the only route to the
   8-PSK/16-QAM half of the family's floor. Not an option for the anchor, which does not need it.
5. **Gate rungs 5–8 on Doppler as rungs 0–4 are.** The ladder's own lever, no receiver change:
   16-QAM is equalizer-limited at 0.145 on 10 Hz regardless of the front end, so a
   `max_doppler_hz` on rung 5 at least is a pricing question for WS-C rather than a PHY one.

Recommended shape if the owner takes any of it: 1 + 2 (`opt3`: rung 8 `flutter` 0.064 → 0.001, the family 0.566/0.254/0.102 → 0.398/0.133/0.016, 112/7 at the knees) with 4 as a
follow-up sized by the Doppler estimator; the segmented correlation and the fixed baseline are
closed negative by D6. **Taken as owner gate 11 (2026-09-28), 1 + 2 exactly; 4 and 5 stay
separate work.**

## Shipped — owner gate 11, 2026-09-28

**What shipped, receiver-only, no wire change.** Two fields, each with a switch that rebuilds the
receiver before the gate, together `arq.phy.RX_BEFORE_OPT3 = {"tap_lead_fallback_all": False,
"fine_timing_ref": "preamble"}`:

* `QAMTurboConfig.tap_lead_fallback_all` (the `fbAll` half), `True` on every coherent rung via
  `arq.rate_control.TAP_LEAD_FALLBACK_ALL_DEFAULT`, `False` on a bare `QAMTurboConfig()`. A
  failed P=0 pass is followed by every lead 1…`tap_lead_max` in turn, the selector never
  consulted; the first the decoder accepts is kept; a double failure returns the P=0 result.
  Mirrored on the T/2 path (`modem/turbo_qam_fs.py`), which is what the station flies.
* `OTALinkConfig.fine_timing_ref = "known"` (the `pilotT` half): `OTALink._fine_timing_known`
  scores every known symbol of the frame over a window `fine_timing_extra_symbols = 136` wider
  on its upper edge, symbol grid then sample; the frame's `meta` is threaded from the receive
  paths into `_complete_acquire`, and the windowed matched filter is widened by the same 136
  symbols so the wide search never reads zeros — the one thing the harness patch could not do.
  A call with no `meta` (the CFO-wrap scan's segment, a bare `acquire()`) and `"preamble"`
  run the PN rule to the sample (`_fine_timing_pn`, the old body with an `extra` argument).

**Validation, falsifiers written first** (`python scripts/run_rung8_flutter_floor.py gate11`
then `--report`, "gate 11" section; `passband-sim`; the harness's arm C is now the bare rung and
every other arm builds on `pre11`):

1. *The refactor must not move the PN path*: fresh `pre11` against the stored arm-C records
   behind the tables above — **9088/9088 blocks identical over all 121 cells** (decompose,
   family, cost).
2. *The shipped implementation must be the harness's design*: fresh `C` against the stored
   `opt3` patch — **9088/9088 identical over 121 cells**; the matched-filter widening changed
   no block in this grid.
3. *The document's numbers must reproduce from the shipped default*: rung 8 `flutter`
   **0.000 / 0.004 / 0.000 / 0.000** at +8/+14/+20/+26 (pooled +14…+26 **1/768 = 0.001**,
   **69/0** against `pre11`, p = 3.4e−21); rungs 5/6/7 pooled +20…+26 **0.398 / 0.133 /
   0.016** against 0.566 / 0.254 / 0.102 (family pooled 164/17, p = 2.3e−31).
4. *D6, the shipped receiver as the option*, rungs 0–8 × `awgn`/`moderate`/`good`/`poor` ×
   three knee SNRs, 64 blocks/cell: **no cell lost at p < 0.05**; pooled `awgn` **0/0**
   (identical decisions on every AWGN block), `moderate` **33/1** (4.1e−9), `good` **40/5**
   (7.9e−8), `poor` **39/1** (7.5e−11). The five `good` losses and one each on `moderate`/`poor`
   are single blocks in cells of 64 (p = 1 each).
5. *CPU* (macOS arm64, BLAS pinned, `process_time`, load 10–15 with other agents' sweeps
   running — a ratio, never a budget): median per decode **1.00×** `pre11` (IQR 0.95–1.06 over
   the 121 cells; `awgn` 1.00×, `flutter` 0.98×). The **mean** per decode is **1.40×** (median
   over cells; up to 2.3× on rung 5 `poor` +10 and rung 8 `poor` −2): the list decode spends
   up to four extra passes on a frame that fails every lead, so the tail widens exactly where
   frames were already failing, and a cell with many failures pays it. On a clean or a
   flutter cell the extra passes are not spent and the known-symbol timing is the whole cost.
6. *Real captures* (`real-HF`, `scripts/redecode_coherent_captures.py` over the coherent
   sky sessions, arms `pre_opt3` / `current` at both spacings): **NOT YET RUN** (WIP 2026-09-28,
   the session was stopped for usage limits; resume with the command in the commit message).
7. *The chain column* regenerated on the shipped receiver
   (`scripts/run_surface_through_chain.py --arms C`, 256 blocks/cell, `moderate`/`good`/`awgn`
   for rungs 0–8 plus rung 8 on `poor`/`flutter`, the pre-gate column kept as arm Q so the two
   pair block for block): **PARTIAL — 56 of 435 cells regenerated, `arq/fer_surface_chain.py`
   NOT re-emitted and `ladder_scorecard.md` not regenerated** (WIP; the pre-gate column is
   parked as arm Q in this worktree's `results/surface_through_chain.jsonl`).

**What it re-pins.** `arq/fer_surface_chain.py` (`FER_SURFACE_CHAIN` is the new receiver; the
legacy column is unchanged), `docs/reference/ladder_scorecard.md`, and every harness that named
the receiver of its own date now names `RX_BEFORE_OPT3` explicitly (`run_surface_through_chain`
arms Q/L/G/P/T/A/F, `run_acq_gate_validation`, `run_adaptive_alignment`,
`run_anchor_rising_floor`, `run_chain_burst_structure`, `redecode_coherent_captures`, whose
`shipped@2026-09-28` stamp maps to `pre_opt3` and whose new stamp is
`shipped@2026-09-28-opt3`). Tests: `modem/tests/test_opt3_front_end.py` pins the mechanism
(walk order, selector never consulted, P=0 LLRs on a double failure, the T/2 mirror, the
known-symbol rule recovering a coarse estimate 60 symbols early where the PN window cannot,
the widened filter, the truncated-frame fallback).

## What this does not settle

* Everything here is `passband-sim` on Watterson two-tap profiles at one delay spread
  (0.5 ms). `flutter`'s 10 Hz is a 2σ width; a real disturbed path also brings delay spread,
  which the class-B mechanism (preamble in a fade) does not depend on but the late-anchor class
  does. No real capture in the corpus is a 10 Hz path, so none of the options has an on-air arm.
* The cost leg brackets each rung's knee only; the deep end (rung 8 at −2…0 dB) is in the grid
  but 64 blocks/cell, and `pilotT`'s behaviour on pure noise (false timing on an empty window)
  was not measured — the presence gate is what refuses empty windows, and it is opt-in.
* `opt2`'s 0.001 on rung 8 includes the fixed baseline that D6 rejects; `opt3` is the honest
  combination and its numbers are the ones to read.
* The 16-QAM floor at 10 Hz (0.145 baseband genie) is the equalizer's, not the front end's, and
  is outside this document's question.
