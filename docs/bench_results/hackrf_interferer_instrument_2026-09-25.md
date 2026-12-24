# A band-plan-gated HackRF interferer, and how hard it can push the bench

**2026-09-25** · `RF-bench` · `two_station_bench/hackrf_interferer.py`,
`two_station_bench/hackrf_coupling_probe.py` · instrument, so ungated (CLAUDE.md's own exception)

## Why

The bench into dummy loads is a *static* channel: it can change the level and nothing else. C1's
fade cliff is specifically a channel where **the SNR reads healthy while frames die**, which a
level change cannot produce — lower the drive and the SNR reading falls with the delivery. A
third transmitter can, and the owner has a HackRF on the bench.

## The safety design, verified rather than trusted

The tool is the only new keying path added to this repo since the 2026-09-21 rule that *every*
keying path goes through `radio.band_plan.check_transmit` on the dial the hardware reads back.
It was written by a delegated agent; I exercised the refusals myself before keying it:

| probe | expected | got |
|---|---|---|
| bench run, 28.580 MHz, pulse | PASS, transmit nothing (`--dry-run`) | PASS, occupied 1650 Hz |
| `--dial 14300000` (Maritime Mobile keep-out) | refuse | **rc=2** |
| `--dial 28074000` (FT8 sub-band) | refuse | **rc=2** |
| `--dial 28100000` (legal, off-bench) | refuse without override | **rc=3** |
| `--duration 600` (over the 300 s cap) | refuse | **rc=1** |

Re-verified after `pulse-noise` was added, since that widened a band-plan code path: all three
modes PASS on the bench dial (rc 0), and `pulse-noise` inherits every refusal — Maritime Mobile
rc 2, FT8 sub-band rc 2, off-bench rc 3, over-wide noise (4000 Hz at 2000 Hz offset) rc 2.

**One wart, found by making the mistake.** `argparse` exits **2** on a usage error, which is the
same code the band plan uses for a refusal, so a malformed invocation is indistinguishable from
a principled refusal by exit code alone. A first pass at the table above used zsh's `set -- $spec`
— which does not word-split, unlike bash — so every call received one mangled `--mode` argument,
exited 2, and read as "every gate refuses, including the ones that should pass". Read the printed
plan, not just the code; or give the refusals a code argparse does not use.

Band plan is absolute and has no override; the bench-dial equality gate is overridable
(`--allow-off-bench`) but only *after* the band plan has already passed. Transmission is bounded
three ways — `hackrf_transfer -n <num_samples>` (a firmware stop that survives a SIGKILL of the
parent), a watchdog at `duration + 5 s`, and a `finally` that terminates the child on signal or
exception. An exclusive `flock` refuses a second instance. RF amp forced off, TX VGA capped at
20 dB because the PA works into a 0.067 λ whip.

## How hard it can push: +6.5 dB, and that is enough

The HackRF feeds a 70 cm whip at 28.58 MHz — a severe mismatch — and the bench radios are in
dummy loads, so the coupling is leakage and not predictable. Measured at the IC-7300's own
codec, band-noise rms against the receiver's floor, bench radios never keyed:

| HackRF TX VGA | IC-7300 rms | rise over floor |
|---|---|---|
| — (off) | −48.2 dBFS | — |
| 0 dB | −48.1 dBFS | +0.1 dB |
| 10 dB | −47.0 dBFS | +1.2 dB |
| 20 dB (the cap) | −41.7 dBFS | **+6.5 dB** |

Monotonic, and ~5.3 dB for the last 10 dB of gain rather than 10 — the whip's mismatch, not a
fault. **+6.5 dB is the usable ceiling and it is enough for the question it was built for**: the
C1 descent budget is **3.5 dB** (`c1_the_descent_budget_2026-09-25.md`), so the interferer can
move the link further than the controller's entire authority to respond. Against tonight's
calibration (peak 0.083 → +2.7 dB@4k, `f5_crossfs_on_radios_2026-09-25.md`) it can take a
healthy link to roughly −3.8 dB, across rung 8's floor and into the region where the same
calibration measured 0/6.

## The design detail that makes it a C1 instrument rather than just noise

From `modem/snr.py` and `split_baud.py`: the gap estimator measures noise **only in the lead
silence** — 0.3 s coherent (`LEAD_SILENCE_S`), 0.2 s split-baud — and `grown_noise_gap` stops the
moment it meets interferer energy. So the *phase* of a pulsed interferer decides what the
receiver believes:

* ON during the gap → measured as noise. The SNR report is honest and falls. Not the C1 case.
* OFF through the gap, ON during payload → **invisible to the estimator**, and its power is even
  credited to signal via `S = P − σ²`. The report stays healthy while frames die.

The second is the fade-cliff signature, and it is reproducible on demand by choosing `--off-s`
shorter than the lead silence. The tool prints whether the chosen OFF covers the coherent gap so
the arm cannot be run by accident in the wrong phase.

## First session under it: a pulsed carrier does not degrade the link, it deletes it

Three arms at peak 0.083 (+2.7 dB@4k clean), 3 kB, pulsed carrier at the 20 dB cap,
`c1_estimator_blindness.sh`:

| arm | interferer | wall | delivered | initiator `peer_snr` |
|---|---|---|---|---|
| clean | none | 72.6 s | **3072 B**, retx 0 | +2.5 dB |
| visible | pulse, OFF 0.15 s (93% duty) | 31.2 s | **0 B**, both ends no session record | none |
| blind | pulse, OFF 0.50 s (80% duty) | 52.4 s | **0 B**, both ends no session record | none |

The clean arm's +2.5 dB matches the instrument's +2.7 dB and last arm's +3.0 — three consistent
readings, so the bench is not what moved.

**The two interference arms answer a different question than the one they were built for, and
the reason is the stimulus.** A pulsed *carrier* at +6.5 dB over the noise floor did not lower
the SNR into the partial-loss regime; it removed the link entirely at a drive where the same
level of *noise* would still decode (the calibration has rung 8 at 6/6 down to −3.1 dB). That is
the carrier-versus-acquisition regime this repo already knows from `sim` — a carrier defeats
Schmidl-Cox acquisition rather than the equalizer, which is `whiten_qrm`'s whole reason for
existing — reproduced on real radios for the first time. Neither arm produced an SNR report at
all, so neither can say anything about estimator blindness.

**So the estimator question is NOT answered, and the instrument was missing the mode it needs.**
`pulse` gates a carrier and `noise` runs continuously; continuous noise is present in the lead
silence and therefore always measured honestly, and a carrier is the wrong stimulus. The one
stimulus that can be *absent from the 0.3 s gap and present during the payload* is **gated
noise**, which is now added as `--mode pulse-noise` and validated off the air: exact block
length, peak 0.70 with no int8 clipping, 49.8 dB in-band confinement, and an OFF tail that is
identically zero — the gap has to be genuinely silent or the arm is not blind.

One measured caution for anyone setting the level: Gaussian noise at the same *peak* carries
**9.5 dB less average power** than a carrier (rms 0.235 against 0.70), so the +6.5 dB measured
with CW does not transfer to `pulse-noise` at the same `--tx-gain` and must be re-measured.

## Not yet done

The gated-noise arm has not been run, so the hardware test of the 3.5 dB descent budget is still
open. It needs its own coupling measurement first (above), and a drive chosen so the interferer
lands the link in partial loss rather than the collapse that made both carrier arms mute.
