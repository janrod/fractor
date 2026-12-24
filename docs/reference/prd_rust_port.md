# PRD — the Rust port (Phase 3): making the receive path fit the slot

**Status:** Proposed. Research and Solution stages only. Owner: unsigned on whether to port at
all (§10). Created 2026-09-13, the day the two-station bench measured the receive path
overrunning the turn protocol's slot on every turn of every run
([`bench_results/two_station_bench/README.md`](../bench_results/two_station_bench/README.md) §5,
evidence class `RF-bench`).

> **Owner gate taken 2026-09-13 — the port target is Rust, not C.**
>
> This replaces an assumption, not a decision. "C" was never gated: it was inherited from
> [`design.md`](../design.md) §7 Phase 3.2's "the Phase 2-validated **C core**" — an artefact
> that was never built, because Phase 1's C port was deferred (`CLAUDE.md`) — and an AI session
> then baked it into a directory name, this filename, and a Makefile. A grep of `docs/`,
> `CLAUDE.md`, `README.md` and every commit message found **no language decision anywhere**, and
> no rationale for C in this PRD.
>
> **Why Rust, on the merits.** The ported boundary parses untrusted RF input, which is where
> memory safety actually pays. `cargo`/`cross` handles aarch64 cross-compilation to the Pi more
> cleanly than hand-rolled make. And — the argument that decided it — Rust's defaults *are* §5's
> correctness gate: §5 forbids `-ffast-math`/`-Ofast`, requires FMA contraction disabled or
> validated, and makes reduction order part of the specification. In C those are hazards to be
> defended against, where one stray flag in a build file silently breaks decision-equality; Rust
> does not reassociate float arithmetic or contract FMA without explicit opt-in, and has no
> stable `-ffast-math`. The Codec2 precedent this PRD copies is a *workflow* precedent —
> reference-first, port later, keep the reference normative — and survives the language change
> untouched.
>
> **This gate does NOT authorise porting.** Stage 0 remains a kill gate (§9), and the evidence
> as of this date points at its criterion 1 — the shortfall being dominated by slot count rather
> than per-slot cost. Choosing the language was made cheap *because* it is reversible: Stage 0's
> work (profile, corpus, reconciliation, verdict) is entirely language-agnostic.

**One-line:** Move the per-slot receive kernels — and only those — from NumPy into Rust behind
the `RungLink` seam, proving each one equivalent to the Python reference on a stratified corpus
of golden vectors before it is allowed to fly, and keeping the Python implementation normative
afterwards.

**Stance:** proven, but better (`CLAUDE.md`). The baseline is Codec2's own Octave-first /
C-port-later workflow, which [`design.md`](../design.md) §7 already names as this project's model
and which every comparable amateur HF modem ships. §4 names the one narrow improvement claimed
over it, and §7 names the cost.

---

## 1. Problem, in measured numbers

### 1.1 The budget

The turn protocol fixes the turnaround as a session constant — `TurnConfig.turnaround_s = 0.5`
(`arq/turn.py`) — and the deployable charges a further fixed `PTT_ALLOWANCE_S = 0.3` into the same
span, covering CAT/relay latency and the audio device starting (`station_v0_03.py`). So **about
0.63 s of the 0.5 s slot is spent before the receiver has looked at a sample**, leaving no positive
remainder for decode. The station does not adapt to this: it polices the slot every turn and prints
the overrun as a defect with its two named fixes, `--max-burst` now and the port later. That
stance was chosen deliberately and its cost was written down at the time
([`prd_turn_protocol.md`](prd_turn_protocol.md) §9, `docs/devlog.md` 2026-08-28): turnaround
dominates delivered goodput — 792 → 109 bps as it grows 0 → 3 s (`model-sim`,
[`RESULTS.md`](../RESULTS.md) §Link-layer goodput) — so a window that grows to accommodate slow
software converts a fixable engineering defect into a permanent throughput tax.

### 1.2 What the receive path actually costs

Measured 2026-09-13 on saved real-radio captures, profiled offline on an M-series Mac (`RF-bench`
captures; the timing is a platform-named ratio, never a real-time budget, per `CLAUDE.md`):

| operation | cost | against |
|---|---|---|
| one anchor-rung (803 bps BPSK) `receive_burst` | **0.334 s** | a slot with ~0 s left after §1.1 |
| one 16-QAM rung `receive_burst` | **0.279 s** | same |
| `transmit_burst` | **0.005–0.014 s** | 2–4% of one decode |

**These costs predate T/2 becoming the default, and must be restated before they are used.** The
owner gate later the same day made `--t2` the station default, so the deployable's receive path now
runs `turbo_eq_fs` over two samples per symbol rather than the symbol-spaced equalizer these numbers
were profiled on. Every per-slot figure above, the per-rung decode ratios in §2, and the §1.4 "≥4×"
requirement are therefore denominated in a receiver the station no longer runs. Re-profiling under
the shipped default is Stage 0 work and is folded into §6's first item, alongside the unresolved
0.07 s vs 0.334 s anchor reconciliation.

The consequence measured on the wire, same day, same bench (TX-500 ↔ IC-7300, both ends
`station_v0_03` on one Mac): at the shipped 0.5 s slot the initiator went **7 of 7 turns over
slot**; raising it with the new `--turnaround 2.0` took that to **0 of 11**, and the handshake
closed on the first try. In run 8 the responder's record-end → key-up median was **6.504 s** against
a 2.0 s slot plus a 1.0 s guard, and **3 of 9 replies began 0.2–0.6 s inside the peer's next
key-down** — the responder finishing its decode just after the peer gave up listening and started
retransmitting. Half-duplex radios cannot detect that, so the session delivered 0 bytes while both
directions were decoding fine at frame level.

The sharpest statement of the problem is not that Python is slow. It is that **the window this
Python implementation needs cannot be expressed on the wire**: the CONNECT timing payload carries
the turnaround as 10 ms units in a single byte, so it caps at 2.55 s, and the responder needed
6.5 s. A protocol/implementation fit finding, not a bench artifact.

### 1.3 The fact that matters most: decode cost scales with the listen window, not the burst

The receiver attempts one decode per *slot*, and `n_slots` comes from the window's length, not from
what the peer transmitted:

```python
block_s = max(link.link(link.rx_rung).frame_airtime_s, 1e-6)
n_slots = max(1, int(rec.size / cap_fs / block_s) + 1)        # station_v0_03.py live()
```

Measured on the 2026-09-13 timed runs (`RF-bench`): **corr(span, slots) = +0.716**, with
**slots ≤ 8 → 1.08 s mean turnaround against slots > 8 → 3.46 s, a 3.2× step**
(`bench_results/two_station_bench/lockstep_exchange.py` header). The wall-clock sim already models
exactly this law — `n_slots × per_slot_s × cpu_factor` (`arq/wallclock_sim.CpuModel`), whose
`decode_slots` docstring records a 28 s window at rung 2 charging ~21 slot decodes — and the
acquisition-gate work measured where that time goes: the field's 8.4 s turn cadence was mostly the
receive path **decoding silence at full turbo depth**, 9–14 slots × two rung passes per listen
window, ~95% of the receive path's work ([`prd_acquisition_gate.md`](prd_acquisition_gate.md),
`real-radio-OTA`).

This splits the problem in two, and the split governs §9's negative-outcome clause. A port makes
each slot cheaper — that is true of any target language, which is why the 2026-09-13 gate on Rust
did not settle this argument and was never meant to. Window sizing, the acquisition gate and the streaming receiver make there be
**fewer slots**. The measured 3.2× step says the second lever is at least as large as the first,
and the two multiply.

### 1.4 The standing requirement, and a number that needs reconciling first

[`par_scorecard.md`](par_scorecard.md) dimension 9 carries the only quantified C-port requirement
this project has: bring the anchor operating decode from ~0.88 s at Pi-class (`CpuModel` anchor
`M4_PER_SLOT_S = 0.07` s × `cpu_factor` 10) to **≤ ~0.2 s — a ≥4× (4.4×) speedup on the decode
inner loop**, which also covers the top-rung keep-up case (rung 0's decode/airtime 2.08 falls below
1.0 at ≥2.1×). That figure is a sim output, not a hope, and it is UNPROVEN-on-target until a C port
runs on a Pi.

It also rests on an anchor that the 2026-09-13 profile appears to contradict. `M4_PER_SLOT_S = 0.07`
descends from a field-log digest ("one real burst decodes in ~70 ms on an M4 Max"); the bench
measured one anchor-rung `receive_burst` at **0.334 s on an M-series Mac** — 4.8× apart. The two may
be different quantities (one slot's turbo decode versus a whole `receive_burst` call including
acquisition, wrap scan and the slot walk), and no measurement in this repo separates them. **Naming
the port's target is therefore Stage 0 work, not an assumption**, and the ≥4× figure moves with it.
This is flagged, not resolved, and it is the first item in §6.

## 2. Goals, and what success is measured as

**Primary metric — the slot fits.** The station's own per-turn police (`timing`, `fits`) reports
`true` on every turn of a field-configuration session running on the deployment target, at the
shipped `turnaround_s = 0.5`. That metric already exists, already runs on air, and is the thing the
overrun broke.

**Secondary metric — the decode ratio, per rung, with its platform.** Per-slot cost on the target
against that rung's frame airtime, reported as a ratio with the platform named, swept not sampled,
`process_time` with BLAS pinned, repeats with the spread (`CLAUDE.md` measurement discipline). The
target is the §1.4 requirement as Stage 0 restates it.

**The gating metric — equivalence.** Every stage's C kernel reproduces the Python reference's
*decisions* exactly on the golden corpus (§5), on both the development architecture and the target.
A stage that is fast and not equivalent does not ship.

**Guardrails:**

- **No wire change, at any stage.** The frame format, the ladder, `rate_idx`, the turnaround
  constant and the acquisition geometry are untouched, so a C station and a Python station
  interoperate — which is itself a test (§6 Stage 4).
- **Never worse, and always reversible.** The C path is opt-in behind a switch at the `RungLink`
  seam and per-kernel below it; absence of a compiled library is a normal, supported state that
  falls back to NumPy.
- **The Python path stays the reference**, runnable with no compiler, and every published number
  stays reproducible from it (§7).
- **No design changes ride along.** Precision policy, FFT-vs-direct convolution, and window sizing
  each have their own measurement and their own gate.

## 3. Non-goals

- **The protocol and session layer.** `arq/turn.py`, `arq/link.py`, `arq/rate_control.py`,
  `arq/frame.py` and compression stay in Python (§4.2). Porting them inherits every open design
  question there — v5 byte-position framing, delivery-gated climbing, the mid-stream block
  transition — for no measured gain.
- **Hardware I/O and the PTT safety contract.** `radio/hardware.py` stays in Python.
- **A rewrite of the acquisition gate, the streaming receiver, or window sizing.** They attack the
  other half of §1.3 and are separately gated work; this PRD must not absorb them.
- **Re-validating the waveform.** The Rust port is an implementation change. If it changes any
  measured result, that is a defect in the port.
- **Answering the real-time question from a laptop.** Real-time feasibility is a Pi question
  (`CLAUDE.md`), and every stage's acceptance runs on the target.

## 4. Scope: the boundary, and why it sits there

### 4.1 What gets ported

The per-slot receive chain, in the order the receiver runs it:

| kernel | file | why it is hot |
|---|---|---|
| downconvert + RRC matched filter | `modem/passband.py` | two O(N·401) direct `np.convolve` passes per ungated window (`prd_acquisition_gate.md` §4.2) |
| Schmidl–Cox detect | `modem/acquisition.py`, `OTALink._detect` | ≈0.2488 × a rung-8 slot decode (`cpu_budget.json` ratio) |
| fine timing | `OTALink._fine_timing` | a per-sample Python loop — the reason the CFO wrap scan does not scale with the decode |
| fine CFO search | `OTALink._refine_cfo` | 241-point coarse + 121-point fine grid, plus the wrap scan at **0.54–0.98× of one `receive_burst` per frame** (rungs 8/3/0, laptop, pinned, `process_time`, 5 reps — [`STATUS.md`](../STATUS.md)) |
| channel estimation | `QAMTurboLink._interp_channel` / `._dd_channel` | once per turbo iteration on the decision-directed path |
| MMSE soft-IC equalizer | `modem/turbo_eq.equalize_time_varying`, `turbo_eq_fs` | an `nf×nf` solve per 8-symbol block plus `2·nf` per-symbol filter passes, ×8 turbo iterations worst case |
| soft demap | `modem/constellation.demap` | per symbol per iteration |
| BP decoder | `fec/bp_decoder.py` | up to 50 flooding iterations over the Tanner graph, inside up to 8 turbo iterations, per slot |
| slot-extent bound | `OTALink._slot_extent_skip` | cheap, but it decides which slots the above run on at all |

### 4.2 What deliberately stays in Python

- **The session and link layer.** The turn protocol's own guardrail already states it: this is
  bookkeeping, not DSP, and it was specified to stay trivially inside the Pi budget
  (`prd_turn_protocol.md` §3). It is also where all current design churn lives. Porting churn
  doubles maintenance cost against no measured cost saving.
- **Hardware I/O and PTT.** `HamlibRig`, `PttWatchdog`, `_safe_off`, the rigctld child lifecycle
  and the teardown budget were hardened through three review gates
  ([`prd_hamlib_rig.md`](prd_hamlib_rig.md) §3.2, Gate C). The one failure mode that can damage a
  transmitter or breach licence conditions is a latched PTT; rewriting that logic in C re-opens it
  for no throughput gain, since keying costs milliseconds.
- **The transmit path.** Measured at 0.005–0.014 s against a 0.279–0.334 s decode (`RF-bench`,
  2026-09-13). Porting it buys 2–4% of a turn and doubles the surface that must be proven
  bit-exact.
- **`channel_sim/` and every harness in `scripts/`.** They are the oracle. If the bench moves into
  C, the equivalence gate has nothing to grade against.
- **The SciPy calls.** `hilbert` (`modem/otalink.py`, `floor_otalink.py`, `split_baud.py`),
  `welch` (`modem/snr.py`), `resample_poly` (`arq/phy.py`), `CubicSpline`
  (`channel_sim/watterson.py`). Each is a library whose exact output the C side would have to
  reproduce bit-for-bit; where one sits outside the measured hot loop it stays in Python and the
  boundary is drawn around it. Where one sits *inside* (the analytic-signal step in the receive
  path), Stage 0's profile decides, and porting it is a stage of its own with its own vectors.
- **The crawl/floor family (rungs 9–18).** No per-slot cost has been measured for the non-coherent
  and split-baud links. They are airtime-dominated — 14.6–45.8 s per frame — which suggests but does
  not prove that decode is not the binding term. **No number, so no claim**: Stage 0 measures them,
  and only then are they in or out.

### 4.3 Where the seam is cut

The proposal is `OTALink.receive_burst` — one C entry point taking `(audio, rung config, n_frames)`
and returning, per slot, `bits / converged / channel_llr / snr4k_db` plus the `OTARxInfo` fields the
link layer consumes (`cfo_hz`, `frame_start`, `clock_ppm`, `metric`, `metric_median`, `gated`,
`cfo_wrap_resolved`, `channel_snaps`).

Four reasons for that line and not another:

1. **It is already the consolidation point.** `arq/phy.RungLink` exists precisely so no caller
   builds a waveform by hand, and the last time that rule was broken the deployed station flew a
   link that was not on the ladder and hid three defects for months (`CLAUDE.md`). A second
   implementation is exactly the hazard `RungLink` was built to contain, so it belongs *under* it,
   at one interface, both families.
2. **It is a pure function.** No I/O, no session state, no mutable configuration beyond the rung's
   own dataclass — so it is testable by vectors alone.
3. **It is the unit the cost model already charges.** `CpuModel`, `CostModel` and the station's
   slot police all measure the same thing this seam owns, so the port's effect is measurable in
   instruments that already exist.
4. **Sub-kernels can be ported independently behind it.** Each kernel in §4.1 is a drop-in for one
   NumPy function with its own vectors, so the staging in §6 never needs a big-bang switchover.

Two fields must cross the seam or features go dead and the reachability register catches it:
`channel_llr` (Chase combining — the enabler whose absence made `--no-chase` a no-op for months)
and `channel_snaps` (the live Doppler feed that unlocks rungs 0–4). Both get a row in
`scripts/tests/reachability.py`.

## 5. The correctness gate

This project's credibility is numerical, and its own worst-outcome rule applies directly: a
plausible-but-wrong result is worse than a crash (`CLAUDE.md`). The gate is therefore
decision-equality on a stratified corpus, not a spot check.

### 5.1 The golden corpus

Committed vectors, frozen from the Python reference **before any C exists**, each an
`(input, output)` pair with its operating point recorded. The inputs are reproducible from
constants or from captures already in the repo: the transmit side is deterministic
(`QAMTurboConfig.pn_seed` via `np.random.default_rng`, `OTALinkConfig.preamble_seed = 0xACE1`,
`Interleaver`'s seeded permutation), and the receive side can be pinned to saved audio — the
two-station bench, the SSB-chain and HackRF captures under `docs/bench_results/`.

Stratification is the whole point, because equality on easy frames proves nothing. Every kernel's
corpus must span, at minimum:

- **clean** (high SNR, few turbo iterations — the decoder's early-exit path);
- **at the waterfall** (the rung's own `snr_floor_db`, FER ~0.05–0.2 — where the deployed station
  actually operates and where a last-bit difference can flip a decode);
- **below the floor** (full iteration budget, CRC fails — the "real but undecodable" path
  `run_cpu_budget.py` already distinguishes);
- **empty air** (no preamble — the bimodal spurious-peak path, and the gated path);
- **real captures**, including the FTX-1F dispersion and overload sets, which contain impairments
  no channel model generated.

### 5.2 Two tiers of equality, and which quantity is in which

**Bit-exact, no tolerance, any mismatch is a build failure:** decoded message bits, `converged`,
the CRC verdict, the integer acquisition timing index, `frame_start`, the `_slot_extent_skip` mask,
`gated`, `cfo_wrap_resolved`, hard-decided codeword bits, and the decoder's iteration count. These
are discrete decisions; there is no numerical argument for them differing.

**Tolerance, justified by a measured consequence:** `channel_llr`, posterior LLRs, `snr4k_db`,
`cfo_hz`, `clock_ppm`, channel taps, `metric` / `metric_median`. A tolerance here is set by the
decision the quantity feeds, never by taste — the in-repo precedent is `MMSE_RIDGE`, whose value was
sized by measurement after 1e-10 was shown to flip a knife-edge decode and 1e-12 was chosen to keep
two orders of margin (`modem/turbo_eq.py`). Concretely, and each to be confirmed by measurement
rather than assumed:

- `snr4k_db` is quantised to half-dB before it reaches the wire (`Frame.snr_q`), so agreement well
  inside one quantisation step cannot change a transmitted byte; the gate is that the quantised
  value is *identical*, which is a discrete test again.
- `cfo_hz` must agree within the fine search grid step (0.01 Hz at the default range) and must
  select the same wrap candidate.
- `channel_llr` is graded by the decision it feeds: the Chase sum over the corpus's repeat pairs
  must produce the same CRC verdicts.

**The tolerance is validated, not asserted.** For every continuous quantity the acceptance test is
that the *downstream decisions are identical across the whole stratified corpus*, with the
waterfall stratum weighted heaviest. A tolerance that passes on clean frames and is never exercised
at threshold has proven nothing.

### 5.3 Architecture, and the things that silently change arithmetic

The vectors run on **both** the development machine and the target, because the divergence risks
here are architectural:

- IEEE double throughout. No `-ffast-math`, no `-Ofast`, and FMA contraction either disabled or
  explicitly validated — a fused multiply-add changes the last bits, and near threshold that flips
  decodes.
- **Reduction order is part of the specification.** `BPDecoder` uses scatter-adds (`np.add.at`) and
  a two-smallest-magnitude pass per check; `equalize_time_varying` accumulates `2·nf` filter taps
  per symbol. NEON vectorisation reorders exactly these reductions. The C implementation states its
  order and the vectors prove it.
- The FFT-versus-direct convolution question is already on file as a change that "would invalidate
  every existing bit-exactness result" (`prd_acquisition_gate.md` §4.2, review F7). The port does
  not get to make it silently: if the port wants FFT convolution, it is a separate measured change
  with its own gate, and the golden corpus is what makes that decision cheap to evaluate.

### 5.4 What happens when they disagree

1. **The Python reference wins.** The C path is disabled at its own switch — one kernel, not the
   station — and the station keeps flying.
2. The divergence is reduced to a **minimal failing vector**, which is committed to the corpus
   permanently, whichever way the fix goes.
3. **Widening a tolerance to make a failure pass is forbidden** unless the widening is itself
   justified by a measurement showing the downstream decision cannot change — reviewed as a design
   change, not as maintenance.
4. A divergence that cannot be localised to a kernel leaves the suite red. It does not become a
   documented quirk.
5. No fix lands in C alone (§7).

### 5.5 The gates the port does not get to redefine

`scripts/run_acceptance.py` sections A–G, `run_station_sim.py`, the full pytest suite and
`scripts/tests/test_reachability.py` must pass **with the C path on and with it off**, and the
acceptance verdicts (rung selection, clean close, reported-SNR accuracy) must match between the two
runs. The par-scorecard CPU row is updated only from a measurement taken on the target.

## 6. Staging

Each stage is independently verifiable, leaves the system working, and is individually reversible.
The default stays Python until Stage 4's gate passes on the target.

**Stage 0 — measure, before porting anything (instrument work; ungated per `CLAUDE.md`'s
exception).**
- Reconcile the §1.4 anchors: what exactly is 0.07 s and what is 0.334 s, and which one the ≥4×
  requirement is denominated in. Re-emit `results/cpu_budget.json` on the dev machine *and* on the
  target, BLAS pinned, `process_time`, ≥5 reps, ratios with platforms.
- Apportion one `receive_burst` among the §4.1 kernels. **Nothing is ported before its share is
  measured** — the existing ratios (detect ≈0.2488 of a slot; the wrap scan 0.54–0.98 of a
  `receive_burst`; the wide window 1.44×) will re-rank once the split is measured directly.
- Measure the crawl family's per-slot cost, which decides §4.2's open scope question.
- Stand a Pi 4 up running today's Python station and measure the real `cpu_factor` rather than the
  assumed 9–10. `scripts/pi_bench_node.py` already provides the audio endpoint.
- Build the golden-vector harness and freeze the corpus (§5.1). This has standalone value: it pins
  the Python reference against its own refactors.
- *Gate:* a published table of per-kernel cost with platform and spread, and a frozen corpus. This
  stage can also **kill the port** — see §9.

**Stage 1 — the BP decoder.** Most self-contained (parity-check matrix + LLRs in, bits + posteriors
out), most repeated, clearest vector contract. *Gate:* bit-exact hard bits and iteration counts
across the corpus on both architectures; posteriors within a tolerance validated by identical
decode outcomes; measured ratio per platform; acceptance green both ways.

**Stage 2 — the equalizer and demap.** `equalize_time_varying` (including the scale-relative
`MMSE_RIDGE` and the small dense solve per block), `Constellation.demap`, `soft_symbol`, and the
channel estimators. *Gate:* as Stage 1, plus the T/2 path (`turbo_eq_fs`), which is now
**unconditionally in scope** — the 2026-09-13 owner gate made T/2 the station default, so
`turbo_eq_fs` is the equalizer the deployable actually runs and the golden corpus must cover it.

**Stage 3 — the front end and acquisition.** Downconvert, matched filter, Schmidl–Cox, fine timing,
fine CFO, the wrap scan. The integer timing index must match exactly, or every downstream vector
shifts — which makes this the stage where the corpus earns its keep. *Gate:* as above, plus the
acquisition-gate ROC legs re-run through the C detector with detection rates matching the Python
ROC.

**Stage 4 — the whole `receive_burst` in C**, with Python holding only the `RungLink` adapter: the
slot loop, per-frame timing re-tracking, `_noise_var_for`, `_slot_extent_skip`, `channel_snaps`.
*Gate:* the §5.5 gates; a station run on the target at the field configuration with `fits: true`
every turn at `turnaround_s = 0.5`; and a **cross-implementation session** — one end C, one end
Python — delivering bit-exact and closing cleanly, which is the concrete proof that no wire
behaviour moved.

**Stage 5 — real-time on the target.** `design.md` §7 3.1–3.5 as written: PREEMPT_RT and a
`cyclictest` baseline first, then low-latency ALSA and `SCHED_FIFO` on the audio/DSP threads, then
the loopback validation — channel-impaired audio through the real-time chain, BER matching the
offline curve. Design.md's own warning stands: **the real risk here is jitter, not FLOPS**, so a
port that hits the compute target can still miss the deadline, and this stage is where that is
found.

Interoperability note spanning every stage: because no stage changes the wire, none of them bumps
`STATION_VERSION` under [`station_versions.md`](station_versions.md)'s rule. The C path is a switch
on the current generation, not a new one.

## 7. Risks and failure modes

**Numerical divergence near threshold.** The worst class: silent, operating-point-dependent, and
invisible on the easy vectors anyone writes first. Mitigated by §5's stratification, the
decision-equality rule, forbidding fast-math, specifying reduction order, and running the corpus on
the target architecture — not by hoping.

**Build and portability on the Pi.** The repo has never had a compiler in the loop: `pyproject.toml`
configures no build backend and says so ("a research codebase, not a distributable"). A C extension
introduces cross-compilation or on-target builds, a NumPy ABI coupling if it is a CPython extension,
and a CI question this project has not had to answer (an aarch64 runner, or none). The mitigation
shapes the design: plain C99 with a Makefile, no external DSP dependency, loaded through
`ctypes`/`cffi` against a shared object, with **absence of the library a supported state** that
falls back to NumPy. That also makes the opt-in switch free. The residual cost is real and belongs
in the openness column: today a user needs Python and NumPy, and afterwards a user who wants the
fast path needs a toolchain.

**Two implementations drift.** This repo has recorded the failure twice: `CostModel.burst_s`
charging one preamble per burst while the station transmitted one per frame, making every published
goodput figure optimistic; and the ladder's `turbo-bpsk-803bps` sitting ~16% from the BPSK link the
station actually flew. Both went undetected because two descriptions of one system had no test
between them. Mitigated by running the golden corpus against **both** implementations in the same
test, so a change to the Python reference that is not mirrored fails immediately.

**The ported path silently becoming the only correct one.** The specific thing to prevent, because it is
what happened to the incumbents and it would cost this project its oracle. Four rules: the Python
path is normative and is what the docs describe; **no fix lands in Rust alone** — it lands in Python,
the vectors are regenerated, then it is mirrored; every sweep and harness keeps running the Python
path, so no published number requires a compiler to reproduce; and a periodic reference-only
acceptance run (C disabled) must stay green, with a red one treated as a ship blocker rather than a
known state. If the Python path is ever allowed to rot, the equivalence gate becomes theatre.

**Scope creep into the protocol layer.** A port that begins editing `arq/turn.py` inherits v5, the
climb, and the mid-stream block transition. §3 makes it a non-goal; §4.3's seam makes it
structurally awkward, which is the better defence.

**Opportunity cost against the real frontier.** The outstanding make-or-break question is the
ionospheric path, not compute ([`BACKLOG.md`](../BACKLOG.md)). Porting before the
waveform settles risks re-porting. The counter-argument is new and specific: the 2026-09-13 bench
says the timing layer is what is blocking two-station delivery on real radios *today*, which puts
the port on the field campaign's critical path rather than after it. Both readings are defensible;
§10 puts the choice to the owner rather than deciding it here.

**An inflated turnaround contaminates comparisons.** Field results taken at `--turnaround 2.0` are
not comparable to a 0.5 s configuration, and goodput is dominated by that term. Every number
measured during the port carries its turnaround as an operating point, in prose and in the log —
`CLAUDE.md`'s "no ratio without its operating point", applied to the one parameter this work moves.

## 8. Definition of done

A Pi 4 running the deployable with the C receive path decodes a field-configuration session with
`fits: true` on every turn at the shipped 0.5 s slot; the golden corpus is bit-exact on both
architectures at both tiers of §5.2; `run_acceptance.py` A–G, `run_station_sim.py`, the full suite
and the reachability register are green with the C path on **and** off, with matching verdicts; a
cross-implementation two-station session delivers bit-exact; and the measured per-rung decode ratio
is published in [`RESULTS.md`](../RESULTS.md) with its platform named and the `par_scorecard.md`
dimension-9 row updated from that measurement rather than from a sim output.

## 9. The negative outcome that closes this PRD

Stage 0 can kill it, and should be allowed to. Two results would do so:

1. **The shortfall is dominated by slot count, not per-slot cost.** §1.3 already points this way —
   corr(span, slots) = +0.716, a 3.2× step across the slots-8 boundary, and ~95% of the receive
   path's work spent decoding silence. If the profile says the deployable's real problem is that it
   attempts 9–21 decodes per window when the peer sent two, then the correct fixes are the
   acquisition gate, window sizing and the streaming receiver — all of which exist in some state
   today — and the port is deferred until they are exhausted. The honest framing is that the two
   levers multiply, so the order should follow the measured sizes.

   **Direct evidence for this criterion arrived on the same bench.** An untimed lockstep exchange —
   each turn started when the previous decode finished, so no listen window could expire — delivered
   **3533/3533 bytes bit-exact with 0 retransmits and a clean close** (`SSB-pair`,
   [`../RESULTS.md`](../RESULTS.md) §Two-transceiver SSB bench). The same pair of radios, running the
   same PHY and session layer under the *timed* schedule, delivered 0 bytes (§1.2). Removing the
   timing schedule alone converted total failure into a complete, clean transfer, which localises the
   2026-09-13 delivery failure to the slot schedule rather than to per-slot decode cost. That is the
   shape criterion 1 describes, and it should weigh heavily in Stage 0's go/no-go.

   **A second, independent piece of evidence for criterion 1 was measured the same day.** A
   matched-filter windowing optimisation against `modem/otalink.py` — windowing the two redundant
   full-length matched filters in `_complete_acquire` and `_refine_cfo`, with `_detect_bb`
   deliberately untouched — is bit-exact against the unwindowed path: 96 single-frame decodes plus
   12 multi-frame cases (rungs 0 and 8 × frames 2/4/8 × both the symbol-spaced and T/2 receive
   paths), identical on bits, `converged`, `snr`, `frame_start`, `cfo_hz`, `gated` and `clock_ppm`,
   with window-vs-full-filter `max_abs_diff = 0.0` exactly and `modem/tests` plus `arq/tests` green.
   It buys 1.58–1.71× *at a capture-to-burst ratio of 17.7–19.8×* — today's bench captures run
   6.74 s of recording around a 0.34–0.38 s burst, measured across all nine confirmation captures.
   The operating point is the whole claim: the gain tracks capture-length / burst-span and not frame
   count, so with the burst filling the recording it collapses to 1.00–1.02×. Worst case is 1.00×,
   so it is never a regression.

   Why it bears on criterion 1: this is pure Python touching no kernel arithmetic, and it buys 1.6×
   at the bench operating point purely by not processing empty air. That says the receive path's
   cost is dominated by how much silence the listen window makes it chew through — the same reading
   as §1.3's corr(span, slots) = +0.716 and the 3.2× step at slots > 8. Taken with the lockstep
   result above, the evidence increasingly points at window sizing and orchestration rather than at
   NumPy being too slow per slot. This is **not** a recommendation to cancel the port: that is the
   owner's call under Q1, and Stage 0 exists to make it on a measured per-kernel split. Two caveats
   stay on the record — the `_refine_cfo` windowed branch has multi-frame coverage of only 4 of 12
   cases (elsewhere the coarse Schmidl-Cox estimate absorbed the test offset and the unchanged
   early-return path ran), and all multi-frame evidence is synthetic because the repo holds no real
   multi-frame capture.

   **A third piece, and the one that most changes the arithmetic.** Restating the profile under the
   T/2 default made `_fine_timing` the hottest subsystem at 36–37% — but it was 0.440 s *self* time
   of 0.523 s cumulative, i.e. ~84% in its own bytecode, because it looped over candidate offsets
   doing a strided gather and a 120-point `np.vdot` each pass. Replacing the loop with one gather
   and a single matrix–vector product buys **12.7–21.1× on the kernel and 1.39× (rung 8, T/2) to
   1.57× (rung 0, T/2) on the whole `receive_burst`**, measured paired and interleaved in one
   process with BLAS pinned. Gate: all 6 decodes (3 captures × both receive paths) identical on
   bits, `converged`, `snr4k_db`, `frame_start`, `cfo_hz`, `gated`, `clock_ppm`; `best_s` identical
   on 24/24 real calls; suite exit 0; sim gate 5/5 bit-exact with a clean close.

   One deliberate exception, recorded because §5 makes reduction order specification-level: the
   correlation *value* differs by ≤7.1e-15 (~1 ULP). A vectorised reduction cannot reproduce 5360
   separate `zdotc` calls' summation order — four formulations were tried, none does — and `best_c`
   only ranks CFO-wrap candidates, where the measured margin is 3.9×. `best_s`, which sets the frame
   start, is exact.

   **Why this matters more than the other two.** It is the second pure-Python change in a day to
   take a large bite out of per-slot cost without touching kernel arithmetic, and it means **rung 8
   on the shipped path now decodes in 115 ms**. §1.4's requirement is denominated in
   `M4_PER_SLOT_S = 0.07 s`; the gap is now **1.64×**, where this PRD was written around 4.8×. Most
   of what §1.4 set out to reconcile was removable work, not a disagreement about the constant.
   Do not multiply the two speedups into one figure — they were measured under different conditions,
   and compounding ratios across conditions is precisely how this project once published 1.83× for a
   real 1.44×. The 115 ms is direct.

   What still cuts the other way, and should be weighed against the above: criterion 2 is **not**
   met (the split remains peaked, ~65% across two kernels), and none of this has been measured on a
   Pi, where the real-time question actually lives.

   An earlier revision of this paragraph also named `_wide_fine_timing` in
   `modem/turbo_robust_acq.py` as a remaining candidate of the same scalar-scan shape. **That was
   wrong and is retracted.** The module is not on the robust crawl path — rungs 16/17/18 build
   `modem/split_baud.SplitBaudLink`, a bit-exact rung-16 decode contains no frames from it, and the
   reachability register carries it `parked`. On the one path that does call it, it is 0.11% of a
   decode. The claim was made from code shape without checking the call path; only the call path
   decides whether a transformation is worth making. Relatedly, a real rung-16 crawl decode of
   14.6 s of audio takes **31 ms**, so establishment on the deep rungs is not a contributor to the
   slot overruns of §1.2.
2. **The per-kernel split is flat.** If no kernel dominates, a port becomes a whole-PHY rewrite with
   a whole-PHY equivalence surface, and the cost/benefit is a different proposal than this one.

Either way Stage 0's outputs — a per-kernel cost table, a real Pi `cpu_factor`, and a frozen golden
corpus — are worth having, which is why it is staged first and gated separately.

**Status of those three, 2026-09-13.** The **per-kernel cost table** is done and has been restated
once already, against the T/2 default and post-windowing (`rust/PROFILE.md`); its original headline
named the wrong hottest kernel, which is the clearest argument for having staged this first. The
**golden corpus** exists and is now reproducible — its source captures were sourcing from a session
scratchpad and have been copied into `rust/captures/` — but it is **not yet stratified** (three
clean real captures from one radio pair, two kernels) and does not cover `turbo_eq_fs`, which §5
requires now that T/2 ships. The **Pi `cpu_factor` has not been measured** and cannot be on this
machine. So Stage 0 is roughly half done, and the half that is missing is the half that bears on
real-time feasibility rather than on relative cost.

## 10. Open questions — owner decisions

Nothing below merges on a session's judgment (`CLAUDE.md`). Each names what a decision turns on.

- [x] **Q1 — ANSWERED 2026-09-13 (owner): PAUSED. Stages 1+ do not proceed until the
  orchestration failure is understood.** The port would optimise the half of the system that
  already works. The PHY is proven — 270/270 frames bit-exact through two real receive chains, and
  an untimed lockstep run delivered 3533/3533 bytes with a clean close — while the failures sit in
  the turn-taking layer: five of six failed-receive captures contain **silence** (the receiver
  opened a window and nothing was transmitted into it), and the sixth **decodes offline at every
  tap count** having been missed live. Neither is something a faster implementation language can
  reach. Per-slot cost has meanwhile fallen twice over in pure Python (anchor `receive_burst`
  0.334 s → 0.115 s), which is what made the orchestration failures visible rather than buried.
  This is a pause, not a cancellation: Stage 0's remaining outputs (a Pi `cpu_factor`, a stratified
  corpus) stay worth having, and the language gate on Rust stands. Resume the question once the
  turn protocol is diagnosed — the original framing follows.
  §7 states both readings: the frontier
  argument defers it; the 2026-09-13 delivery failure puts it on the critical path. Stage 0 is
  cheap and useful under either answer, so the minimal decision is whether Stages 1+ proceed.
  **Re-framed by Stage 0's own results, later on 2026-09-13** — decide on these, not on the
  numbers this PRD was drafted with. The delivery failure has been localised to the *timing
  schedule*, not per-slot cost: the same radios and the same PHY delivered 3533/3533 bytes with a
  clean close once the schedule was removed. Per-slot cost then fell twice over in pure Python —
  anchor-rung `receive_burst` is now **115 ms**, and the gap to `M4_PER_SLOT_S = 0.07 s` is
  **1.64×** rather than the 4.8× that motivated §1.4. On the measured evidence the case for
  Stages 1+ is weaker than when this was written; the counterweights are that criterion 2 is
  still unmet and that nothing here has run on a Pi.
  *Owner:* ______  *Verdict:* ______
- [ ] **Q2 — The seam.** `OTALink.receive_burst` (proposed, §4.3), versus finer per-kernel seams
  only, versus a standalone C TNC process that Python talks to over a socket — which `design.md`
  §5.2's "TNC daemon" wording arguably anticipates. Design-touching; it sets the shape of
  everything after. *Owner:* ______  *Verdict:* ______
- [ ] **Q3 — The binding mechanism.** `ctypes`/`cffi` against a plain shared object (proposed —
  no build backend, graceful absence, per-kernel switches) versus a CPython extension versus a
  separate process. Q2 and Q3 interact. *Owner:* ______  *Verdict:* ______
- [ ] **Q4 — Precision policy.** IEEE double throughout (proposed) versus single precision or
  fixed point for NEON throughput. A precision change is a design change with its own measurement;
  it must not arrive as a side effect of an optimisation. *Owner:* ______  *Verdict:* ______
- [ ] **Q5 — The tolerance policy.** Decision-equality on a stratified corpus (proposed, §5.2)
  versus fixed numeric tolerances per quantity, and who signs off on each tolerance and on any
  later widening. *Owner:* ______  *Verdict:* ______
- [ ] **Q6 — Which implementation is normative after Stage 4.** Python forever (proposed, §7)
  versus the incumbents' answer — C becomes normative and Python becomes a harness. This decides
  whether the oracle survives. *Owner:* ______  *Verdict:* ______
- [ ] **Q7 — Transmit path in or out.** Out (proposed) on the measured 0.005–0.014 s against a
  0.279–0.334 s decode. *Owner:* ______  *Verdict:* ______
- [ ] **Q8 — The crawl/floor family in or out.** Unmeasured today; Stage 0 supplies the number.
  Flagged so it is not silently excluded by the coherent-rung framing of §1.
  *Owner:* ______  *Verdict:* ______
- [ ] **Q9 — Target hardware pinned.** Pi 4 with PREEMPT_RT (`design.md` §7 3.1) versus a Pi 5
  versus a stock kernel. Every ratio and the whole §1.4 requirement are denominated in it.
  *Owner:* ______  *Verdict:* ______
- [ ] **Q10 — The turnaround constant after the port.** If the port succeeds, does the slot return
  to 0.5 s, and what becomes of results taken at 2.0 s? A protocol-touching question that the port
  forces but does not itself answer. *Owner:* ______  *Verdict:* ______

## 11. Prior art — the baseline copied, the improvement claimed

**What comparable projects do.** Every open amateur HF/packet modem of this class ships its DSP in
C or C++ with a higher-level layer above it: Direwolf is a C sound-card TNC that runs on a Pi;
ardopcf is C, and `design.md` §5 already cites it (with WSJT-X and Codec2/FreeDV) as the existence
proof that this workload runs in real time on a Pi 4; WSJT-X is a C++/Fortran DSP core under a Qt
interface; fldigi is C++ with its own UI. PACTOR itself is the extreme of the same answer — SCS's
DR-7800 runs a 400 MHz quad-core DSP rated 6400 MIPS, dedicated hardware engineered to fit a fixed
1.25 s cycle, which is the same "engineer processing to fit the slot" branch this project took at
the protocol layer (`prd_turn_protocol.md` §9).

**Baseline copied, exactly and without improvement:** Codec2's Octave-first / C-port-later workflow,
which this project adopted at the outset — `design.md` §7 Phase 0 names it in the tooling note, and
Phase 1.6 already specifies the cross-check ("Octave/Python and C outputs cross-checked bit-identical
on the same test vectors before trusting the C path"). Also copied: keeping the high-level layers in
the high-level language, which is what every project above does, and which §4.2's boundary
reproduces.

**The improvement claimed, and it is narrow.** The incumbents cross-check a port on test vectors,
then re-validate the result against a channel model and move on. This project has assets they did
not: a validated NumPy reference, an integrated acceptance pipeline that runs the whole deployable
end to end, a measured FER surface, a cost model already asserted against the PHY, and a growing
corpus of real two-radio captures including two radios' own impairments. So the improvement is
**stratified decision-equality rather than re-validation** — vectors chosen at the operating points
where a last-bit difference can change a decode, run on the target architecture, with the Python
implementation kept alive as the permanent normative reference rather than deleted after the port.

**The falsifier, per the discipline.** If the two-implementation gate is red more often than green,
or if the Python path stops being exercised by real work, the improvement has failed and the right
move is the incumbents' answer — C becomes normative, Python becomes a harness. That is Q6, and it
is a question rather than a claim precisely because it can be settled by observation.

## 12. Cost, and what this forecloses

- A second implementation of the hottest, most subtle code in the project, maintained in parallel,
  with a gate that must be kept green. This is the price of §11's improvement and the subject of
  §7's third and fourth risks.
- A toolchain in the loop for the first time, and a build story the project has deliberately not
  had.
- Optimisations that would change arithmetic — FFT convolution, fast-math, reduced precision — are
  each pushed behind their own gate rather than absorbed into the port, so the port is slower to
  deliver its best number than a free-hand rewrite would be. That is intentional.
- It does not foreclose the protocol-side half of §1.3. If anything the measurement it produces is
  what tells the project which of the two levers to pull first.
