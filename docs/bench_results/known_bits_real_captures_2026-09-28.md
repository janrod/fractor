# Known-bit decoding on real captures: rungs 16/17/18 re-decoded with the claim off and on

**Evidence class:** `real-HF` — KiwiSDR captures of this station's keyed sounding blocks, and
band noise cut from the unkeyed stretches of the same captures.
**Harness:** `scripts/run_known_bits_real_captures.py`, 3 workers, BLAS pinned · raw:
`results/known_bits_real_captures_2026-09-28.json` (gitignored; the harness regenerates it from
`results/active_sounding/`).
**Receiver:** the shipped split-baud receiver, bit-for-bit (`SplitBaudLink.receive_soft` once per
window, `decode_soft` per arm), with the shipped scorer's windows (`decode_sounding_session.py`:
per-repeat margins 0.5/1.0/2.0 s plus the whole-block acquisition; a slot counts if any window
returns the keyed bits exactly).

## Answer

**The prior recovers real frames the shipped receiver misses, and loses none.** On the 80
receiver-sessions that heard us, the `structural` claim decodes **9 more rung-16 frames and loses
0** (207 → 216 of 338, +4.3 %, exact McNemar **p = 0.0039**). Every won frame sits **3.4 to 12.3 dB
below rung 16's −11.0 dB floor** (median −16.3 dB@4k in-burst), which is where the `passband-sim`
+0.39 dB was predicted to show up as delivered frames. Rung 18 gains one frame (+1/−0) and rung 17
none (0/0 on 7 frames); neither is resolvable at this sample. No false accept appeared in any leg:
0 of 2451 wrong-payload decodes, 0 of 2230 noise windows, and 0 CRC-valid outputs in 4681 decodes
under the deployable's own constant claims. That count cannot resolve the 2⁻¹⁶ per-decode rate the
claim leaves (0.07 expected), so the safety case still rests on the arithmetic in
`false_accept_2026-09-27.md`.

Falsifiers were committed before the sweep (`b5c99b4`).

## What is measured, and the one thing that has to be emulated

The sounding harness keys a seeded, uniformly random 96-bit payload
(`run_active_sounding.frame_bits`), not a v4 `Frame`. The deployable's `structural` claim
(version 4, zero top bits of `length` and `burst_len`, `rate_idx` = the rung) is therefore
*false* for every frame in this corpus, and handing it to the decoder would make a correct decode
impossible. So the arms claim the **transmitted** bits at exactly the deployable's positions —
22 for `structural`, 30 for `session` (pinned against `certain_known_bits` in
`scripts/tests/test_run_known_bits_real_captures.py`). A hard claim's worth depends on how many
bits are known and where they sit in the trellis, not on their values: the code is linear. What
this measures is therefore "22 certain bits at those positions, on real audio".

`session` does not apply to a one-way sounding: there is no session and no session id. It is
run as the same positional emulation, labelled as such, to show what the 8 extra bits would add.

## Falsifiers (written before the sweep)

- **F0 — the harness reproduces the shipped scorer.** With the claim off, every slot's outcome
  equals the stored `decodes.json` `frames_decoded` for that receiver and block. A disagreement
  means the paired baseline is not the shipped receiver; it is reported per slot and the off arm
  measured here is the baseline either way.
- **F1 — a true hard claim cannot lose a frame.** Viterbi with a correct hard claim is ML over a
  subset of paths that still contains the unconstrained ML path whenever that path is the true
  one. **Any frame decoded with the claim off and lost with it on is a defect**, not a trade.
- **F2 — the claim does not manufacture frames (wrong-payload leg).** Every signal window is also
  decoded under the structural claim built from a payload that was never keyed. **If any such
  decode equals the never-keyed payload, the prior is unsafe on real audio** — it can steer the
  decoder to whatever it is told.
- **F3 — no exact match on noise.** Noise-only windows decoded with the claim off, and under each
  of the corpus's rung payloads' own emulated claims, must match none of them. Any match is a
  false accept by the sounding scorer and makes the prior unsafe.
- **F4 — the deployable's constant claim does not raise the CRC-valid rate on real audio.**
  Noise windows and signal windows (whose payloads are not frames) decoded under
  `certain_known_bits` must give CRC-valid outputs at no more than the Poisson 99.9 % bound of
  2⁻¹⁶ per decode at the trial count reached. The off arm's structure-gate pass rate on real band
  noise is reported against the AWGN figure in `false_accept_2026-09-27.md` (1.2e-3 on the 96-bit
  blocks, the 9.7-bit margin).
- **F5 — the gain transfers.** `passband-sim` put `structural` at +0.39 dB on rung 16. **If the
  claim wins no frame the shipped receiver missed on the corpus, the sim gain has not shown up on
  real audio at this sample size**; if it wins frames, their in-burst SNR should sit near or below
  the rung's floor, where a fraction of a dB moves FER. A win well above the floor would point at
  something other than the claim (an acquisition difference) and would be investigated, not
  counted.

## Results

Corpus: 50 sessions with a rung 16/17/18 block (including the P11 `16-L48`/`16-L192` arms, pooled
into rung 16 below — same block and code, only the preamble differs). Of 254 receiver-sessions,
214 wrote a capture. **Included** means the receiver-session decoded something with the shipped
receiver or the CW-ID control called it `heard` (the CW ID exists only on the 2026-09-27 sessions):
80 receiver-sessions. CPU: 921 s `process_time` for the whole sweep, 3 workers.

### Won and lost frames, paired per slot

| rung | set | frames | off | `structural` | won / lost | McNemar p | `session` (emulated) | won / lost | p |
|---|---|---|---|---|---|---|---|---|---|
| 16 (all preamble arms) | included | 338 | 207 | 216 | **9 / 0** | **0.0039** | 217 | 10 / 0 | 0.0020 |
| 16 | all captures | 734 | 207 | 220 | 13 / 0 | 0.00024 | 221 | 14 / 0 | 0.00012 |
| 17 | included | 7 | 6 | 6 | 0 / 0 | 1 | 6 | 0 / 0 | 1 |
| 17 | all captures | 35 | 6 | 6 | 0 / 0 | 1 | 6 | 0 / 0 | 1 |
| 18 | included | 19 | 18 | 19 | 1 / 0 | 1 | 19 | 1 / 0 | 1 |
| 18 | all captures | 48 | 18 | 19 | 1 / 0 | 1 | 19 | 1 / 0 | 1 |

The four extra wins in "all captures" come from three receiver-sessions where the shipped receiver
decoded nothing and no CW ID existed (loganlake_bc 2026-09-22 23:33 ×2, halfmoonbay and pointreyes
2026-09-21 05:57). A 96-bit exact match with 22 bits claimed leaves 74 bits to chance, 2⁻⁷⁴ per
decode, so each is proof of reception — three receiver-sessions newly shown to have heard the
station. They are kept out of the headline because the inclusion rule was fixed before the sweep.

### Where the won frames sit

In-burst SNR (`snr4k_inburst_db` on the decoded frame's tones), `structural` arm, included set:

| session | receiver | rung | slot | SNR@4k | vs floor |
|---|---|---|---|---|---|
| 2026-09-22 23:55 | philippines | 16 | 0 | −14.4 | −3.4 |
| 2026-09-22 22:56 | chelan_wa | 16 | 2 | −16.3 | −5.3 |
| 2026-09-23 06:59 | newzealand_9212km | 16 | 1 | −15.8 | −4.8 |
| 2026-09-23 07:33 | tokyo_gnss | 16 | 0 | −16.6 | −5.6 |
| 2026-09-23 07:33 | tokyo_gnss | 16 | 1 | −17.1 | −6.1 |
| 2026-09-23 08:08 | newzealand_9212km | 16 | 0 | −23.3 | −12.3 |
| 2026-09-23 08:08 | newzealand_9212km | 16 | 1 | −15.9 | −4.9 |
| 2026-09-27 02:12 | adelaide | 16-L48 | 0 | −15.3 | −4.3 |
| 2026-09-27 02:12 | adelaide | 16-L48 | 3 | −19.4 | −8.4 |
| 2026-09-23 06:59 | philippines | 18 | 1 | −16.5 | **+3.5** |

For scale, the shipped receiver's 207 rung-16 decodes have median −8.2 dB, 10th percentile
−14.6 and deepest −17.6. The claim's wins are the tail beyond that. Most sit in a block where a
neighbouring slot decoded with the claim off, so the path was open and these frames were just
under threshold. Tokyo_gnss is the local receiver A5 once said could not hear this station; with the claim it gives 3
of 3 frames in that block instead of 1.

The rung-18 win sits 3.5 dB **above** its floor, which F5 said to investigate. It cannot be an
acquisition difference: every arm decodes the same `SplitBaudSoft`, so acquisition, CFO and
demodulation are shared, and only the trellis constraint differs. A 45.8 s frame that fails
above its floor is the slow-fading scatter C3 measured (a 5.5–9.4 dB transition on `good`).
The in-burst figure averages over the fade, and the claim rescued the frame's worst stretch.
It is counted.

### Falsifiers

| | result |
|---|---|
| F0 | **holds.** The off arm matches stored `decodes.json` on 792 of 793 slots (all captures). The one disagreement (20260922T215927Z loganlake_bc, block 2 slot 2) comes from the stored file, which predates the scorer's multi-window fix. Re-running today's `decode_sounding_session.py` on that receiver decodes it, just as the off arm here does. |
| F1 | **holds.** No frame was lost to the claim, on any rung or in either set (0 of 231 off-arm decodes lost). |
| F2 | **holds.** 0 of 2451 signal windows decoded under a never-keyed payload's claim returned that payload, and 0 returned the true one. |
| F3 | **holds.** 0 of 2230 noise windows matched any of the 64 seeded payloads per rung, with the claim off or under each payload's own emulated claim. |
| F4 | **holds at the resolution reached, which is not 2⁻¹⁶.** CRC-valid outputs: 0 off, 0 `structural`, 0 `session`, across 4681 decodes per arm (2230 noise + 2451 signal windows). Expected at 2⁻¹⁶ is 0.07, with a 99.9 % bound of 2. Under the deployed claim the structure gate passes 4681/4681, as designed. With the claim off it passes on 5/2230 noise windows (2.2e-3, 95 % CI 0.7e-3–5.2e-3). That is not distinguishable from the AWGN figure of 1.2e-3 (14/12 000, Fisher p = 0.20), so real band noise does not thin the crawl block's measured ~9.7-bit parser margin at this resolution. |
| F5 | **the gain transfers.** 9/0 on the included rung-16 set, all 3.4–12.3 dB below the floor. The one above-floor win is on rung 18 and is explained above. |

## Recommendation

> **Taken 2026-09-28 (owner gate 15) and shipped.** The station's `--known-bits` now defaults to
> a new tier, `crawl`: the `structural` claim on rungs 16/17/18's 96-bit blocks only. That covers
> crawl data and lean control, the block and code measured here. It never touches the 972-bit mid
> rungs, the short rung-19 control frame or the 232-bit robust CONNECT block. It runs in-session
> only, since `known_for` makes no claim on an IDLE window, which also covers the
> `--robust-establish` idle candidates. `session` stays opt-in, and `--known-bits off` disables
> it. `AdaptiveLink`'s own default stays `off`, so the simulators are unchanged; protosim's
> `StatRung` cannot price a claim. Re-checked through the same harness
> (`run_known_bits_rung16.py gain`, `passband-sim`, 32 paired trials per cell, 19 cells):
> `structural` lost **0** frames on every rung and won 4 / 10 / 7 on 16 / 17 / 18. The
> reachability row `known_bit_apriori_decode` is `required`.

**The evidence supports enabling `structural` on the crawl rungs for in-session decodes, and not
for idle or `--robust-establish` candidates. That is an owner gate on a default, so it is not
taken here.**

- The prior is worth frames on real paths: about 4 % more rung-16 frames among receivers that heard
  us, all below the floor, with none lost. That fits P7's reading that the gain is
  delivery below the floor rather than a floor the controller could select on.
- No false accept appeared on real audio. That measurement bounds the rate only at ~1e-3 per
  window, so it is necessary, not sufficient. The cost on record still stands: `structural`
  removes the version and length gates. On the crawl block that leaves CRC-16 alone,
  **2⁻¹⁶ per decode**, against ~2⁻²⁶ measured with the claim off (`false_accept_2026-09-27.md`).
  That doc prices the idle case, `--robust-establish --known-bits structural`, at one false
  CONNECT per ~54 days after its fix. Those decodes have no session-id filter behind them.
  In session the id filter adds 8 bits (2⁻²⁴ to session state), which is why the scope above
  is in-session.
- Rungs 17 and 18 carry too few frames here (7 and 19 included) to say anything beyond "no harm".
  They share the block and the code, so the rung-16 result is the evidence for all three.
- Leave `session` off. It does not apply to a one-way sounding at all. As a positional emulation
  it adds 1 frame to `structural`'s 9, matching the 0.07–0.11 dB `passband-sim` put on it, while
  its cost (the session filter) is the one that matters.
- The corrupt-payload row in `false_accept_2026-09-27.md` is unchanged. A decode with an intact
  header and a wrong payload passes CRC-16 at 2⁻¹⁶ with or without the claim. The end-to-end
  message check proposed there is the one remedy, and a prior that decodes more frames below the
  floor makes it a little more pressing, not less.

## What this does NOT establish

- **The deployable's own claim on its own frames.** The sounding payload is random, so the claim
  is emulated at the right positions with the transmitted values. Information-equivalent on a
  linear code, but no real v4 frame decoded with `certain_known_bits` has crossed the ionosphere.
- **A rate below 1e-3 per window for any false-accept class.** 2451 signal and 2230 noise windows
  bound CRC-valid outputs at roughly that level. Resolving 2⁻¹⁶ would need ~10⁶ real-audio decodes.
- **A session effect.** More frames below the floor is a PHY fact. Whether it moves delivery,
  key-downs or the fade rescue is a protosim question, and `StatRung` refuses a claim.
- Rungs 17 and 18 individually, for lack of frames.
