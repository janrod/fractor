# Fractor — project tracker & strategy

Living strategy + backlog doc. Detailed *execution* state lives in `CLAUDE.md` and the
per-phase docs under `docs/`; this file tracks **the monkey, the pedestal, and what we do next**.
Keep it current (see [[bank-learnings-with-links]] habit).

## The monkey and the pedestal (Astro Teller / X, #MonkeyFirst)

To get a monkey to recite Shakespeare on a pedestal, there are two jobs: **train the monkey**
(hard, maybe impossible) and **build the pedestal** (trivial). The instinct is to build the pedestal
first — it *feels* like progress — but you learn nothing about whether the project is viable, and you
start a sunk-cost trap. **#MonkeyFirst: attack the part most likely to kill the project first.**
Refs: [Inc/BI](https://www.inc.com/business-insider/alphabet-google-x-moonshot-labs-how-people-work-productivity-monkey-first.html),
[X blog](https://x.company/blog/posts/the-monkey-the-tiger-beetle-and-the-language-of-innovation/).

## Where the monkey is (2026-08-27)

- **Monkey #1 — the deep-SNR / fast-fading waveform (design.md §4.3): CAUGHT.** −20 dB on
  10 Hz flutter reached, then beaten to −30 dB (non-coherent floor mode). It has since flown
  bit-exact over real RF on the HackRF bench and through a real SSB transceiver chain. The
  project's original research risk is retired.
- **Monkey #2 — reframed on 2026-08-27 by a literature probe.** It was "match PACTOR-4 *and*
  VARA on speed." The probe (see [`docs/reference/comparison.md`](../reference/comparison.md) for the cited detail) moved
  the target and the metric:

  **The peak-rate race is already close, and it was measured against the wrong number.** VARA's
  ~7–8.5 kbps headline is *compressed* best-case; its uncompressed net peak is ~5629 bps at a
  benign ~14.5 dB SNR@4k, and its one credible on-air measurement is **180–600 bps**. Fractor's
  uncompressed raw ceiling (6480 bps, 16-QAM r7/8) already sits between VARA's uncompressed peak
  and PACTOR-4's coded raw (7500). The "1.7× behind VARA" framing compared our uncompressed raw
  to VARA's compressed marketing peak — retired.

  **The architecture is vindicated, not contrarian.** PACTOR-4 dropped multicarrier for
  single-carrier + adaptive equalization; STANAG 4539 / MIL-STD-188-110C are single-carrier
  serial-tone at 2400 baud up to 64-QAM (110C Appendix D scales single-carrier to 120 kbps), and
  4539 receivers use the *same* turbo-equalization loop Fractor built, for a measured 6–10 dB
  gain. Fractor copies the highest-rate military HF standard. OFDM (VARA) wins only on
  quiet/high-SNR channels; single-carrier wins the disturbed/deep-SNR/power-limited regime —
  Fractor's design point.

  **So Monkey #2 is now: robustness on real dispersive HF paths at realistic SNR (~3–20 dB),
  not peak rate.** That is also where OFDM's advantage lives, where even PACTOR-4 gets beaten by
  VARA (moderate/poor multipath), and where the frontier work points — a fractionally-spaced
  equalizer (the proven HF baseline, ~2–3 dB where delay spread bites, and a possible route to
  reviving 64-QAM) and the real-ionosphere field test. The good-channel +26 dB figures below are
  a favourable-conditions ceiling; new work is judged on `moderate`/`poor`.

  | | Fractor uncompressed raw | VARA HF | PACTOR-4 |
  |---|---|---|---|
  | peak raw (good ch. / benign) | **6480 bps** (16-QAM r7/8) | ~5629 net uncompr. | 7500 coded |
  | occupied bandwidth | 3.1 kHz | 2.3 kHz | 2.4 kHz |
  | architecture | single-carrier turbo-eq | OFDM 52×42 baud | single-carrier + eq |
  | real-world on-air | *unproven (Monkey #2)* | ~180–600 bps | not published comparably |

  Numbers and sources: [`docs/reference/comparison.md`](../reference/comparison.md). Fractor's delivered goodput on the
  good channel is in `RESULTS.md`; the honest contest is the fading-path head-to-head, not these
  peaks.

- **Everything else is the PEDESTAL** — the software→hardware bridge, the ARQ/turn layer, the
  bench tooling. The link-layer work was *blocking* pedestal (the 6 m field session could not
  close without it) and it is done: burst mode delivers 2.77× stop-and-wait with selective
  repeat, Chase combining and a bounded teardown. But it is pedestal, and the speed gap above
  is what remains.

- **The real-HF field test is cheap and stays available.** The 5 km two-radio run has been
  done once and takes minutes to set up; sound-card loopbacks with an injected channel run any
  time. Sequencing it *after* the speed work is a choice about what makes the test worth
  running, not a statement that it is hard.

## The speed roadmap (Monkey #2)

Ranked by measured leverage against the gap above. Each is a `sim` target first — parity has
to be reached on the bench before a field trip means anything.

1. **One acquisition preamble per burst, not per frame — DONE, ×1.32 at the top rung.**
   `OTALink.transmit_burst` / `receive_burst`: synchronise once on the leading preamble, then
   walk the burst, re-tracking timing per frame against its own known symbols so drift across
   a long key-down is followed rather than assumed away. Measured **31.8% of airtime saved**
   at 16 frames on the top rung, all 16 bit-exact through a real HF channel with 8 Hz CFO.
   Station v0.02 transmits and receives this way. (Measured at 13% earlier — that was the
   2757 rung at burst 8, the wrong operating point for a speed claim.)
2. **☑ Rate selection on expected delivered goodput, not an error-free floor — DONE,
   ×1.26–1.75 on `moderate`, ×1.17–1.40 on `good`.** `RateController(criterion="goodput")`
   prices every rung as `rate × (1 − FER)` through the real burst structure, reading FER off a
   measured surface (`arq/fer_surface.py`, 512 blocks/point, common random numbers across
   rungs) with the wide equalizer geometry adopted (receiver-only — see below). Retransmissions
   charged full airtime and Chase combining ignored, so both figures are lower bounds. The
   pre-registered adoption rule was met on `moderate` over the whole +4…+26 dB span at
   P(gain ≥ 1.15×) = 100% every point.

   **The mechanism is not what the audit assumed, and this is the part worth carrying
   forward.** Changing the criterion while holding the ladder and the Doppler gate fixed is
   worth **1.00× above +14 dB**. All of the gain comes from admitting rungs the error-free
   rule *structurally cannot*: `turbo-good-16qam-r34-5554bps`, whose FER settles at 0.04–0.10
   and reaches zero at no SNR, and the lean rungs on `moderate`, which the Doppler gate
   excludes for precisely that reason. So **the Doppler gate is the error-free criterion
   wearing a different hat**, and under a goodput criterion it is redundant wherever the rung
   was measured on the path in question — a rung that cannot hold there scores badly on its
   own numbers. Off the measured surface the gate still applies; a fading curve stretched past
   its data is a guess.

   Two things this also settled. **64-QAM never wins on delivered goodput** at any SNR on
   either profile (r3/4 delivers 3303 bps at +26 dB on `good` against 16-QAM r3/4's 3789), so
   lever 2 does **not** unlock lever 3's ×1.81 — that prize does not survive its frame-error
   rate. And the ladder's tabulated error-free floors are **optimistic**, by a knowable
   mechanism: read off N=16 sweeps, where a rung at FER 0.05 shows zero errors nearly half the
   time.

   The outer loop is built too (`RateController.observe`). The table is a *seed*, measured on
   Watterson; every incumbent corrects one against observed delivery (PACTOR speed levels,
   VARA ACK2/ACK3, Mercury's OLLA), which is the design lens's price for optimising against an
   oracle. Ours converges on the surface's own prediction rather than a fixed target FER,
   because under a goodput criterion the optimal error rate differs per rung and a
   fixed-target loop would fight the criterion. Measured: recovers −8, −6 and −3 dB shifts to
   within 2.5 dB. What it deliberately does *not* do is invent a correction it cannot see —
   above a rung's waterfall the FER curve flattens, the offset stops being identifiable, and a
   leak term rests it at zero. Untested against a real path, which is the point of the field
   run.

3. **◐ The high-order wall is a geometry choice, not physics — and the prize is on the
   *incumbent* rung.** Lever 3 was written as "make 64-QAM survive fading, ×1.81". Two
   measurements have redirected it.

   `run_csi_wall_diagnosis.py` (N=64, AWGN control included) ruled out the obvious causes: on
   AWGN every 64-QAM rung including r3/4 at 7881 bps decodes bit-exact from +18 dB, so
   constellation, code and turbo loop are sound; on fading the same rung floors at FER
   0.36–0.64 and handing the receiver **perfect decisions** barely moves it, so it is not
   channel-estimation error either. What was left was the equalizer's ability to invert a
   time-varying channel — its *geometry*.

   `run_equalizer_geometry_sweep.py` (N=128, +10…+26 dB) then found the gain, but not where
   the roadmap put it. 64-QAM still never wins. **16-QAM r3/4 — the rung the goodput criterion
   already selects — gains 1.47–2.02× on `moderate` from a wider equalizer window**, while on
   `good` the shipped geometry is within 5% of optimal across every combination tried. That
   asymmetry is the whole finding: `n_taps` and `half_window` were chosen once, for `good`,
   one factor at a time, and were never re-swept for the other channel. Exactly the shape the
   design lens below says to go looking for, and it was found within an hour of looking.

   **☑ Adopted 2026-08-27** (`n_taps` 4→6, `half_window` 8→20 for the good-channel rungs),
   after re-measuring the full FER surface at 512 blocks/point confirmed the `moderate` gain
   held. It is receiver-only — a 4/8 and a 6/20 station emit a bit-identical stream
   (`test_taps_and_window_are_receiver_only`) — so not a new rung, not a wire change, adoptable
   by one end alone, and the goodput figures in item 2 already fold it in. Adopting it exposed a
   **rung flap** at goodput ties (two rungs tie to <1% where a crossover lands on the operating
   point, and the bang-bang outer-loop offset random-walks across it); fixed by ranking on a
   smoothed offset. See [`devlog.md`](../devlog.md) (2026-08-27).

   **It is not free, but it is cheaper than first reported.** The wider window costs **1.44×**
   decode work at the worst case (all 8 turbo iterations), measured single-threaded in
   CPU-seconds with repeats: 0.066 → 0.095 CPU-s against a 0.26 s frame on an Intel Xeon
   2.10 GHz vCPU, so decode goes from ~25% to ~37% of frame airtime. An earlier figure here
   said 1.83× and claimed decode was *already* at 160% of airtime — that was measured with
   multithreaded BLAS, on a box at load 14, at `nice -n 19` behind a saturating sweep, and it
   was wrong in the alarming direction.

   Only the ratio transfers. This project's compute is a shared, resource-constrained cloud
   container; a Raspberry Pi 4 is several times slower per core at NumPy, and the deployment
   target is the C port (Phase 3) rather than Python. **Whether any geometry fits a real-time
   budget cannot be answered here** — it needs the Pi, and burst mode gives slack besides,
   since decoding may lag and catch up during the turnaround and the peer's transmission.

   Also found on the way, and fixed: a channel-estimator guard that made `n_taps` 7–10 decode
   to **noise on a clean AWGN channel at any SNR**. Nothing shipped used those values, and
   nothing had ever swept between the two that do.

4. **Roll-off 0.35 → ~0.15** — ×1.12 bits per Hz, and it brings the occupied band inside a
   standard SSB channel. Measured, not assumed: `run_rolloff_sweep.py` reproduces the
   documented 3088 Hz at beta 0.35 (3082 Hz) and gives 2742 Hz at beta 0.15. **Not free,
   though** — PAPR rises 8.8 → 9.4 dB, and on an SSB transmitter that is paid as PA backoff,
   in the same dB the narrower filter wins. The end-to-end decode leg is wired and not yet
   run.

Compounded, 1–4 put the top rung around 7 kbps delivered — VARA territory. That is the
target: **parity in sim, then beat it, then go to the ionosphere.**

## Design lens — where the machine has an unfair advantage (2026-08-26)

A companion to the "proven, but better" stance in `CLAUDE.md`. That one asks *what to copy*;
this one asks *where we can attempt something the incumbents could not have attempted*. PACTOR,
VARA and ARDOP were designed by small teams working with pencil, intuition and a spectrum
analyser. Copying their answers is right. Copying the **shape of their search** is not
automatically right, and that shape is the thing worth examining.

The test has three parts, and all three have to hold:

1. The design space is too large to **name** — not merely large, but large in a way that forces
   a human to compress it into rules of thumb before reasoning about it.
2. We own a cheap, faithful evaluator that can score a candidate without a human in the loop.
3. The binding constraint on the human method is comprehensibility, not physics.

Two places in Fractor pass.

**The rate ladder is hand-sized for a reason that is not physical.** `DEFAULT_LADDER` has eight
coherent rungs. The space behind it is constellation x code rate x puncturing x pilot density x
preamble length x interleaver depth x burst size x equalizer taps x turbo iterations — call it
10^7–10^9 points. It has eight because a person must name each rung, defend it in a spec and
hold the ladder in their head while debugging. Every one of those parameters was chosen
one-factor-at-a-time with the rest pinned, which is the only way a person can reason about it —
yet pilot density, burst size and code rate all interact through coherence time. Nothing about
the channel says the ladder must be small or its rungs separable. `run_goodput_selection_campaign.py`
is the crude first step and still falls short of the lens: its eleven candidates were picked by
hand, on the same heuristics. The version that passes lets the search choose the candidate set.

**The CSI bootstrap is the deeper one.** Lever 3 is stuck because a dense constellation needs a
channel estimate to decode and the estimate needs decoded symbols. The two human escapes are
pilots (expensive) and decision-directed tracking (fragile), and they are the escapes because
they are the ones you can write in closed form and prove something about. `design.md` §4.2 calls
this "the hard, undetermined part", which is a careful engineer's way of saying the search does
not close analytically. That is the shape exactly.

What fails the test: anything gated on a real HF path. There is no cheap oracle for the
ionosphere, which is why lever 3 being hard is a fact about research rather than about compute,
and why no amount of bench time substitutes for the 5 km run.

**The matching failure mode is ours alone.** Optimising hard against a simulator overfits the
simulator. AlphaFold's oracle was physics; ours is Watterson — a *model* of a channel we have
never transmitted through. Part of what looks like throughput left on the table by VARA and
PACTOR is robustness to model error, bought deliberately. A design tuned over 10^8 evaluations
of our bench could beat every incumbent on the bench and lose on the first real path, and it
would fail diagnostically badly, because no single choice would be defensibly wrong.

So the field test is not only a milestone — under this lens it is **regularisation**, and the
two scale together. The standing rule: *push search hard wherever we own a faithful oracle, and
buy a real-path sample in proportion to how hard we pushed.*

## Strategic decision — BENCH-FIRST (2026-08-23, user directive)

**Squeeze every gain we can from the HackRF bench before moving to real HF radios.** The real-radio
monkey (#2) is deliberately **deferred** — not abandoned; we switch to it once the bench is exhausted.
Rationale: the bench iterates far cheaper/faster than an HF-radio setup, and several monkey-*adjacent*
questions are bench-answerable (does the floor waveform survive real analog RF? does the speed ceiling
close over real RF?). So: **bench-only focus now; keep this tracker current; flip to real radios later.**

Honest caveat kept in view: the 915 MHz HackRF bench has **no ionospheric multipath/Doppler and no HF
SSB radio chain** — so it can prove "survives a real analog RF front-end / transmit-receive chain" but
NOT "survives a real HF channel." The latter only falls to the real radios. We're extracting the former.

## Bench backlog — squeeze every gain (prioritized, living)

Status: ☐ todo · ◐ in progress · ☑ done

1. **◐ Floor mode over the air (HackRF).** — **Core result DONE (2026-08-23,
   `docs/bench_results/floor_mode_ota.md`):** floor mode is **bit-exact over real RF** (BFSK, 972 info
   bits, +28.5 dB), and the injected-noise sweep on the real-RF-captured frame shows the waveform costs
   only ~2 dB through real RF (genie-acq floor ~0 dB vs sim −2 dB), because it needs no channel/phase
   estimate. (An earlier reading pitched this as ~13 dB more robust than the coherent mode's "~15 dB
   phase-noise loss = hybrid-PHY thesis on hardware" — that comparison is retired: the follow-up bench
   found the coherent RF penalty was a marginal capture + receiver bugs, ~1 dB after the fixes; see
   `coherent_depth_ota.md`.) The OTA limiter is **acquisition** (the 24-symbol tone preamble under
   noise; full-receive floor +6 dB). **Acquisition hardening DONE:** diagnosed as a timing mislock
   (processing-gain problem); flew a 192-sym preamble and a prefix sweep showed a longer preamble walks
   the OTA floor down to the ~0 dB genie/decode floor — penalty eliminated. `FloorOTAConfig.preamble_len`
   default raised 24 → 96 (140 floor tests pass). **Remaining (◐):** the deep −20 dB *flutter* rungs stay
   sim/passband-validated (their full frames are 0.6–2.6 GB at 2 Msps + higher baud breaks FSK
   orthogonality — infeasible to fly; the static bench validates the real-RF chain + immunity + sync).
2. **☑ Speed ceiling over the air — DONE (`docs/bench_results/speed_ceiling_ota.md`).** The ENTIRE
   coherent ladder is **bit-exact over real RF**: QPSK, 8-PSK, 16-QAM (r1/2 & r3/4), and **64-QAM (r2/3 &
   r3/4)** all decode BER 0 at +24–27 dB — 5644 bps (64-QAM r3/4, this framing) matching PACTOR-4's 5512
   raw at less SNR, with headroom to the 7881 sim ceiling. Key finding: **phase noise did NOT smear the
   high constellations** — short pilot-dense frames + two-stage fine-CFO + DD tracking track the wander
   out (phase noise is a *deep-SNR* problem, not a *high-rate* one). No new OTA code needed. Optional
   follow-up: per-constellation real-RF SNR floor (noise-sweep vs sim threshold).
3. **☑ Coherent OTA depth squeeze — DONE (both fixes shipped) (`coherent_depth_ota.md`).**
   Premise (a new phase tracker) was wrong: the existing pilot+DD estimator already tracks the phase
   wander (the complex tap absorbs phase). The real limiter is **`n_taps` over-fitting a near-flat
   channel** — matching n_taps to the delay spread (2 on the bench, was 8) recovers **~2 dB** (floor
   +2 → ~0 dB, ~1 dB from the sim floor). DD tap-thresholding doesn't substitute (pilot-LS is the
   bottleneck). Residual high-SNR error floor (~3/16 at +8) is occasional Schmidl-Cox **timing** mislock
   (metric 0.83 vs 0.998; CFO fine) = acquisition, not decode. **Follow-on (a) SHIPPED:** adaptive tap selection
   (`TurboLinkConfig.auto_taps`) auto-picks n_taps from the pilot delay-power profile — on the real-RF
   capture it selects L=2 and exactly matches fixed n_taps=2 (full ~2 dB recovered), safe on a multipath
   sim, off by default (411 tests pass). **Follow-on (b) DONE (different root cause):** the high-SNR floor was NOT acquisition
   — timing lands exact (0/20 mislock at all SNR); it was the pilot-aided timing *tracker* over-fitting
   noise when the real drift is sub-sample. Shipped a **self-validating gate** (apply the drift ramp only
   if it improves the pilot correlation): recovers floor +2 → ~0 dB AND kills the high-SNR floor, while
   still tracking genuine multi-ppm drift (411 tests). **Coherent floor now ~0 dB, ~1 dB from sim.**
4. **☑ Full adaptive-rate ARQ over the air — DONE (capstone, `docs/bench_results/adaptive_arq_ota.md`).**
   The whole hybrid PHY as one adaptive link over real RF: the `RateController` descends 8PSK→QPSK→BPSK→
   floor as the measured SNR fades, retransmits on a CRC failure, and climbs back — every rung decoded
   over the real HackRF link with real Frame/CRC, a 4-fragment message reassembled **bit-exact across all
   four PHY families** ('FRACTOR adaptive rate over-the-air!'). Forward link over RF + real per-frame SNR
   feedback; bidirectional handshake (fixed mode) + full closed-loop adaptive ARQ validated separately
   (prior OTA + `two_station_sim`).
5. **☐ Per-unit TCXO (hardware).** 0.5 ppm TCXO per HackRF to cut phase-noise wander at the source;
   re-test coherent depth. Needs a purchase (cheapest: Nooelec Tiny TCXO $19.95, clone only). Lowest
   bench priority — the software fixes (auto_taps + timing gate) already got coherent to ~1 dB from sim,
   the floor mode needs no phase ref, and the real radios bring their own references.
6. **✅ 2.4 GHz worst-case phase-noise run — DONE (2026-08-24).** Ran the coherent breakpoint at 2.45 GHz
   (~+8 dB phase noise vs 915 MHz): pilot **skirt ~0.22**, robust rungs (QPSK, 16-QAM r1/2) survive
   bit-exact while the high-order ceiling is phase-noise-limited — so the coherent floor is phase-noise-robust
   across the UHF range and a non-issue at the real HF target. Radiated, small antennas, fully safe. (Carrier
   freq only changes phase-noise level + interference; it can't create multipath/Doppler/fading — room delays
   are ns, unresolvable at 2400 baud.) See the 2026-08-24 log below and `docs/reference/field_testing.md` (E1).
7. **✅ HackRF store-and-forward channel emulator — DONE on hardware (2026-08-24, as E1).**
   Spare HackRF (Pro) emulates a CCIR/Watterson channel over real RF: A(clone) TX → B(Pro) capture →
   apply `channel_sim` (software) → B re-TX → listener RX → decode (half-duplex → store-and-forward).
   The channel-insertion + decode core was first validated in `--dry-run`
   (`scripts/bench/hackrf_channel_emulator.py` + `channel_emulator.md`), then the full 3-node
   hardware path ran as **E1** (`hackrf_channel_injector_e1.py`): **clone TX → Pro CCIR-channel →
   NESDR (`rtl_sdr`) RX → decode**, coherent turbo BPSK **BER 0 at good @+16.9 / moderate @+17.5 /
   flutter @+11.6 dB** (key: RX `n_taps=8` spans the CCIR echoes). The `--listener rtl` (NESDR) path is
   wired. Honest: the channel is our model radiated over RF, not the ionosphere — de-risks/demos Monkey
   #2, doesn't replace the real radios. See `docs/reference/field_testing.md` (E1) and the 2026-08-24 log below.

## Immediate experiments (existing gear, solo) — E1/E2/E3

Near-term, no purchases, no partner: **`docs/reference/field_testing.md`** (each framed prove/falsify).
- **E1** — HackRF channel injector (store-and-forward emulator) + 2.4 GHz phase-noise bookend → retires
  the HackRF bench. Kills: sim→RF gap, phase-noise worst case.
- **E2** — TX-500 → **dummy load** → FTX-1F RX on a **short whip** (detects the near-field leak) → decode.
  Kills the big real-radio unknown: does a real **SSB audio chain** (ALC/compander/filters/codec) mangle
  the waveform? No new gear/software.
- **E3** — rooftop **350 m, 6 m (50 MHz) LOS** hop: TX-500+MA350J (1 W) → RSPdx/FTX-1F on a 6 m vertical.
  First real OTA — real antennas/air/noise (flat channel). Needs an outing; RSPdx RX needs the SDR
  capture→decode enabler (offline-buildable now; AirSpy HF+ can't do 50 MHz).

## Next build — the windowed half-duplex turn protocol

`docs/reference/prd_turn_protocol.md` (**Proposed**). The 6 m field test delivered a message at 400 m but
could not close the session: the responder's final ACK fell outside the initiator's fixed listen
window and the initiator retransmitted without bound. That is four link-layer defects — a blind
listen window, implicit turn ownership, a turnaround per frame, and an unbudgeted teardown — and
the PRD scopes explicit turn ownership with windowed, piggybacked ACKs to replace stop-and-wait.
Bench-provable end to end; only the final on-air confirmation needs the radios. Formerly "piece #2"
of the SSH/IP stretch goal, spun out because it stands on its own field evidence.

## Deferred — the real-radio monkey (#2)

FTX-1F ↔ TX-500 HF SSB link over a real ionospheric path. **Full staged plan with conditions,
equipment specs, and logistics: `docs/reference/field_testing.md`** (also `docs/archive/acquisition_progress.md`,
`docs/reference/live_operation.md`). The bench work above is the rehearsal; this is the
performance. Key logistics from the roadmap:
- **Solo on a bench (R1–R3):** one radio→dummy load, then two radios **conducted via attenuators**
  (flat AWGN breakpoint), then **conducted + injected `channel_sim`/HackRF channel** (controlled
  fading through the real radios) — the bulk of the validation, no partner needed.
  **Buy now (~$150):** a **≥25 W, 30–40 dB power attenuator + a 0–90 dB step attenuator** + coax/
  adapters/dummy loads. Golden rule: max attenuation before every key-up; RX must never see > −10 dBm.
- **Partner + distance (R5):** real **NVIS OTA**, ~**50–300 km**, **40 m day / 80 m night**, QRP, low
  NVIS dipoles, a **second licensed operator** at the far site — the long-lead item; start arranging
  in parallel. This is the only step that needs another person / the real ionosphere.

## Stretch goals (post-field-tests)

- **SSH / IP over the radio link** — `docs/archive/ssh_over_radio.md`. The IP-over-ham-radio problem
  (proven by Winlink/VARA/PACTOR-IP-Bridge): TUN tunnel → reliable *bidirectional windowed* ARQ
  stream → Fractor PHY; **mosh** for interactive (half-duplex latency), ssh/scp for bulk. Have: ARQ
  reliability + adaptive rate + PHY. Gap: the TUN glue. First milestone: `ping` across the radio.
  Not near-term — and no longer the gate on the turn protocol, which moved to its own PRD below.

## Bench facts / tooling

Devices, winning recipe, clock verdict, remote reboot: `docs/bench_results/` +
[[hackrf-ota-bench-quirks]]. Remote reboot+recover for both units:
`scripts/bench/hackrf_recover.py`.

## Strategic decision log

- **2026-08-23** — Monkey #1 (deep-SNR waveform) confirmed caught in sim; named Monkey #2 (real-world
  HF viability). User directive: **bench-first** — exhaust HackRF bench gains before real radios.
- **2026-08-23** — Clock-sharing ruled out for two-box coherence (red herring; see
  `hackrf_clock_sharing_investigation.md`). Free-running + software recovery is the architecture.
- **2026-08-23** — Shipped two-stage fine-CFO (recovers several-Hz RF residual; 10× FER cut @ +30 dB).
- **2026-08-23** — **Floor mode flown over real RF for the first time — bit-exact**; waveform ~2 dB
  real-RF penalty (needs no channel estimate). Floor OTA limiter = acquisition. Bench item #1 core
  done; next floor task = acquisition hardening. (`floor_mode_ota.md`) — NOTE: the original entry
  framed this as ~13 dB more robust than a "~15 dB coherent phase-noise loss"; that comparison was
  retired once the coherent penalty was shown to be ~1 dB (`coherent_depth_ota.md`).
- **2026-08-23** — **Floor acquisition hardened:** timing-mislock (processing-gain) diagnosis → longer
  preamble walks the OTA floor to the 0 dB decode floor (prefix sweep, real RF). `preamble_len` default
  24 → 96. Bench #1 acquisition sub-task done.
- **2026-08-23** — **Speed ceiling over the air — bench #2 DONE.** Whole coherent ladder QPSK→64-QAM r3/4
  bit-exact over real RF; phase noise doesn't smear high-order QAM (short pilot-dense frames). Both
  headline claims (deep floor + speed ceiling) now hold on hardware. (`speed_ceiling_ota.md`)
- **2026-08-23** — **Coherent depth squeeze — bench #3.** Limiter is n_taps over-fitting (not phase
  noise); matching n_taps=2 recovers ~2 dB (floor ~0 dB, ~1 dB from sim). High-SNR floor = acquisition
  timing mislock. (`coherent_depth_ota.md`)
- **2026-08-23** — **Adaptive tap selection SHIPPED** (`auto_taps`): auto-recovers the ~2 dB on real RF
  (selects L=2 = fixed n_taps=2), safe on multipath, off by default (411 tests). Bench #3 follow-on (a) done.
- **2026-08-23** — **CAPSTONE: adaptive-rate ARQ over real RF** (bench #4). RateController drives
  8PSK→QPSK→BPSK→floor from real measured SNR as the channel fades; CRC-fail→retransmit→recover; 4-fragment
  message reassembled bit-exact across all PHY families. **Bench backlog exhausted (1-4 done; #5 = TCXO
  needs hardware) — next is Monkey #2, the real HF radios.** (`adaptive_arq_ota.md`)
- **2026-08-23** — **Timing-tracker gate SHIPPED** (bench #3 follow-on b): the high-SNR floor was the
  drift tracker over-fitting sub-sample drift, NOT acquisition (timing lands exact). Self-validating gate
  (apply ramp only if it improves pilot correlation) → coherent floor +2 → ~0 dB, high-SNR floor gone,
  genuine ppm drift still tracked. Coherent link now ~1 dB from sim. (`coherent_depth_ota.md`)
- **2026-08-24** — **E1 DONE → HackRF BENCH RETIRED.** Channel injector validated on the 3-node bench
  (clone TX → Pro CCIR-channel → NESDR RX): good/moderate/flutter decode BER 0 over real RF (Phase-2
  holds through a real 2-hop chain; key = n_taps=8 for the CCIR echoes). 2.4 GHz bookend: skirt 0.22
  (~8 dB worse phase noise) — robust rungs (QPSK, 16-QAM r1/2) survive, high-order ceiling phase-noise-
  limited; coherent floor phase-noise-robust across UHF, a non-issue at HF. **Bench exhausted; next is
  the real radios (E2/E3).** (`docs/reference/field_testing.md`, `hackrf_channel_injector_e1.py`)
