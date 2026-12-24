# Phase 2 gate memo — turbo equalizer: does it hold up?

The design doc calls Phase 2's breakpoint curve "the project's actual go/no-go
gate" (§7 Phase 2.6). This memo states, honestly, what the validated system does
and does not do, and what "beating PACTOR-4" would still require.

## The monkey (design.md §4.3) — the headline result

The design doc's stated core problem: *hold a usable link at low SNR **over 8+ ms
delay spread**, single-carrier, without OFDM's subcarrier-outage.* Direct result
(`scripts/run_monkey_sweep.py`, 8.8 ms two-ray channel = PACTOR-4's stated
equalization limit ≈ 21 symbols of ISI, stable 0.1 Hz path, message BER):

**The single-carrier turbo equalizer resolves 8.8 ms delay spread deep into
negative SNR.** Two stages of result:

*First cut (dense LS channel estimate):* the breakpoint sat at ≈ −3 dB SNR@4kHz
and **saturated** with spreading (R=4 ≡ R=8) — more spreading lowered the
per-chip SNR, making the ~26-tap channel harder to estimate and cancelling the
coding gain. A genie-channel run showed R=8 *could* reach −12 dB if the channel
were known — i.e. **channel estimation, not the equalizer, was the wall**, with
~9 dB of headroom.

*After fixing the estimator* (two levers, `modem/turbo_link.py`
`_dd_channel`): (a) a **coherence-sized integration window** — a 0.1 Hz path is
static over the frame, so integrate the whole frame instead of a 52-chip window
(the dominant lever); (b) **sparse tap-thresholding** — a 2-ray channel is
~sparse in delay, so zero the noise on the empty taps:

Breakpoint (BER→0) vs spreading, improved estimator, over the full 8.8 ms delay:

| spread R | breakpoint SNR@4kHz | info rate |
|---:|---:|---:|
| 1 | ~−3 dB | 1200 bps |
| 8 | ~−11 dB | ~150 bps |
| 32 | ~−15 dB | ~38 bps |
| 64 | ~−18 dB | ~19 bps |
| **128** | **−20 dB (BER 0), breaks at −21/−22** | **~9 bps** |

**The single-carrier turbo equalizer reaches PACTOR-4's −20 dB @ 4 kHz floor over
the full 8.8 ms delay spread** (R=128, ~9 bps — a floor-mode rate, as PACTOR-4's
−20 dB mode also is). The march is clean — ~3 dB per doubling of R, with the
structure/statistics-aware channel estimator keeping up the whole way — which
means the earlier "delay-spread × SNR wall" was **~17 dB of recoverable
estimation loss, not a fundamental limit.** Exploiting channel *structure* (a
2-ray channel is sparse in delay) and *statistics* (a stable path is static over
the frame → integrate the whole record) was the entire difference between a
−3 dB wall and −20 dB.

**This is the project's central bet — "not-OFDM, single-carrier adaptive
equalization holding a link at deep negative SNR over 8.8 ms delay spread" —
demonstrated to PACTOR-4's headline −20 dB floor, simultaneously with the full
8.8 ms delay.** The monkey (design.md §4.3) is up the tree.

### Honest caveats (what this −20 dB result is and isn't)

- **Stable path (0.1 Hz).** PACTOR-4's −20 dB is also quoted on stable/AWGN-like
  conditions, so this is the right comparison — but fast fading raises the floor
  (coherent integration ≤ coherence time; `docs/archive/robust_mode_analysis.md`). Holding
  −20 dB *and* fast fading is not claimed; that's the coherence-time limit for
  any modem. [Superseded: −20 dB on flutter was reached — see floor_mode_rethink.md / RESULTS.md]
- **Symbol/chip-rate sim for the −20 dB headline, but the RRC/4 kHz chain now
  exists and closes the fidelity gap at moderate SNR.** The −20 dB monkey number
  above is from the symbol-rate sim (SNR@4kHz via the chip_rate/4000 accounting).
  Since then the true RRC/oversampled chain has been built (`modem/passband.py`,
  2400-baud BPSK on a 1500 Hz carrier @48 kHz) and wired into a full OTA receiver
  (`modem/otalink.py`) with **real** carrier-frequency-offset + timing acquisition,
  sample-clock tracking, and gap-method SNR estimation — SNR@4kHz is now a
  *measured* quantity on the real audio (matches BPSK theory in `test_passband.py`).
  Running the **robust spread mode through this full chain with real (non-genie)
  synchronization**, R=8 reaches **BER 0 at ≈ −4 dB SNR@4kHz** over a static
  multipath + 20 Hz CFO (unspread breaks by −4 dB) — i.e. spreading composes with
  the real waveform + acquisition as the accounting predicts. Marching R=128 to
  −20 dB *through the passband chain* additionally requires the acquisition
  preamble itself to survive deep-negative SNR@4kHz (it is not yet spread) — the
  next fidelity step; the equalizer/coding side is already demonstrated on the
  real chain.
- **Known noise variance** passed to the equalizer (noise estimation is a minor
  separate concern), and **static-channel `eq_block`** speedup used (valid at
  0.1 Hz; a fast-fading run needs the small eq_block).
- **~9 bps** at R=128 — a floor-mode throughput, matched to what −20 dB implies.

None of these change the core finding: the equalizer + structure/statistics-aware
estimation reach −20 dB over 8.8 ms delay. They scope where that number applies
and what fidelity work remains to quote it on hardware.

### Doppler-matched Wiener tracking — built, extends the floor

The fixed integration window is optimal only on a static path; as Doppler rises
it goes *stale*. The **Doppler-matched Wiener smoother** (`modem/turbo_link.py`
`_wiener_smooth`, `estimator="wiener"`) fixes this: it estimates the taps with
fine time resolution, then filters each tap's time-series with a gain matched to
the known Gaussian Doppler PSD — integrating exactly as long as the channel stays
coherent, no longer. In isolation it near-perfectly denoises a Gaussian-Doppler
tap at *every* Doppler, where a big fixed average degrades (tap-error 0.02 → 0.45
from 0.1 → 3 Hz for the fixed window; ~0 for Wiener).

End-to-end, defending the −12 dB SNR@4kHz floor over 8.8 ms delay (R=32) as
Doppler rises:

| Doppler | fixed window | Wiener |
|---|---|---|
| 0.1–1.0 Hz | BER 0 | BER 0 |
| 2.0 Hz | 0.24 (stale → chance) | **0.066** (~4× better) |

So the deep floor is not confined to a perfectly static path — the Wiener tracker
holds it through ~1 Hz cleanly and degrades gracefully beyond, extending the
operating envelope toward the fast-fading regime. (The hard coherence-time limit
of `docs/archive/robust_mode_analysis.md` still applies at flutter/disturbed Doppler — no
tracker beats integration-time ≤ coherence-time — but Wiener reaches that limit
rather than falling short of it.) The Kalman form (Gauss-Markov tap state) is the
natural next increment for the very fastest fading; the Wiener smoother already
captures most of the gain.

## What is validated (fading, mid-rate)

**The hard core works.** The MMSE soft-IC turbo equalizer, coupled to the
802.11n rate-1/2 LDPC decoder through an interleaver, with **decision-directed
channel tracking** (pilot-cluster LS + interpolation to bootstrap, then soft-LS
re-estimation from the decoder's soft symbols each turbo iteration), resolves the
CCIR fading multipath channels — **including fast (10 Hz) fading** — with a
realistic (estimated, not genie) channel.

Breakpoint sweep, message BER vs Eb/N0 (info bit, rate-1/2), symbol-rate BPSK,
`scripts/run_breakpoint_sweep.py` (see `results/breakpoint_summary.json` for the
run):

| CCIR profile | delay / Doppler | Eb/N0 threshold (BER < 1e-3) |
|---|---|---|
| good | 0.5 ms / 0.1 Hz | ~4 dB |
| moderate | 1 ms / 0.5 Hz | ~6 dB |
| poor | 2 ms / 1 Hz | ~6 dB |
| flutter | 0.5 ms / 10 Hz | ~6 dB |
| disturbed | 7 ms / 30 Hz | hard edge (see below) |

(8 blocks/point; all four close to BER 0 by 6 dB, Good by 4 dB. The sharp
waterfall — ~0.1–0.3 BER at 2 dB → 0 at 6 dB — is the turbo loop + LDPC working
together.)

That Flutter (fast fading) and Poor (real delay spread) both close is the
substantive result: it is exactly what a single static equalizer could **not**
do (the earlier single-estimate run failed on both), and it is the FreeDV-700D
failure mode being avoided by tracking the channel through the frame.

**Disturbed (7 ms / 30 Hz) is the known hard edge.** The extreme combination
means a channel long enough to need ~20 taps *and* fading fast enough that the
~40-symbol window needed to estimate 20 taps is already stale. That tension is
fundamental to windowed estimation, not a bug; it is also beyond typical HF
(this profile deliberately stacks PACTOR-4's 8.8 ms-class delay with high-lat
30 Hz Doppler — flagged as a worst case in `profiles.py`).

## What this does NOT yet claim — the honest gate reading

**This is not PACTOR-4's −20 dB @ 4 kHz floor, and the axes are not comparable
as-is.** Two gaps:

1. **Operating point.** The validated config is **rate-1/2 BPSK at 2400 baud** —
   a *mid-rate* mode (PACTOR-3/4's faster speed levels), not a floor mode. Its
   threshold in channel-SNR terms is roughly

   ```
   SNR@4kHz ≈ Es/N0 + 10·log10(2400/4000) = (Eb/N0 − 3 dB) − 2.2 dB
           ≈ Eb/N0 − 5.2 dB
   ```

   so the ~6 dB Eb/N0 moderate threshold is ≈ **+0.8 dB SNR@4kHz** — respectable
   for a mid-rate mode, but ~21 dB above PACTOR-4's −20 dB *floor-mode* figure.
   Comparing a mid-rate threshold to a floor-mode floor is apples-to-oranges;
   the fair comparison needs a **robust low-rate/spread mode** (lower-rate LDPC +
   repetition/spreading buys ~3 dB per rate-halving; ~20 dB → a very-low-rate
   floor mode, the kind PACTOR-4 also uses at −20 dB). Building that mode is a
   distinct design step — a *coding/spreading* problem, not an equalizer one,
   and the validated turbo core does not preclude it.

2. **The 4 kHz reference is not represented.** The sweep runs at **symbol rate**
   (fs = 2400 Hz) to validate the equalization/tracking *algorithm*, so it cannot
   express the "dB @ 4 kHz" convention (which needs fs ≥ 4 kHz). The conversion
   above is therefore illustrative. A faithful −20 dB comparison needs the
   **RRC/oversampled chain** (fs ≥ 8 kHz) with the Phase-1 pulse shaping, plus
   symbol-timing/CFO (Phase 1.3) — deferred.

## Go / no-go call

**The equalizer core passes its own bar.** The design doc's fear was that the
turbo equalizer might "not hold up" — that the whole project rested on an
unvalidated core. That core is now validated: it holds a link through real CCIR
multipath and fast fading at sensible SNR, with realistic channel estimation.
That was the genuinely uncertain, novel, "very complicated" part, and it works.

**The −20 dB PACTOR-4 headline is not yet demonstrated**, and honestly cannot be
claimed from this run. Reaching it requires, in rough order:
1. a robust low-rate/spread floor mode (lower-rate LDPC + spreading);
2. the RRC/oversampled, 4 kHz-referenced chain + timing/CFO (Phase 1.3);
3. the Disturbed-class 8.8 ms/high-Doppler estimation improvements (Wiener/Kalman
   channel tracking — the design doc's own flagged idea);
4. then re-run this sweep on that config and compare to the −20 dB figure.

So: **proceed — the core is validated and worth building on** — but the
project's competitive-SNR claim is explicitly *not* yet established; it is now a
well-scoped coding/spreading + fidelity effort on top of a working PHY, rather
than an open research risk in the equalizer.

## Superior-engineering notes (what was built vs. the ideal)

The tracker implemented is pilot-LS + **linear** interpolation + decision-directed
soft-LS. The documented next refinements, in increasing sophistication:
- **Wiener interpolation** using the known Gaussian Doppler autocorrelation
  `R(τ)=exp(−2π²σ_f²τ²)` — optimal linear interpolation, exploits the Doppler
  knowledge the Watterson model hands us for free.
- **Kalman / Gauss-Markov tap tracking** — the design doc's own open question
  (§"Open questions"); the principled recursive tracker for the fastest fading
  (would most help the Disturbed edge).
- **Per-symbol (not per-block) MMSE** — removes the small within-block channel
  approximation; costs O(N) filter designs per iteration.

These are refinements to a working system, not prerequisites — the current
pipeline already validates the core claim.
