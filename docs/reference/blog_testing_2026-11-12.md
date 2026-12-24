# Six ways to be wrong about a modem: how Fractor tests itself

**Status: draft for the owner, 2026-11-12; not published.** Numbers link to their records in the repo.

Fractor is a free HF data modem: a single-carrier waveform with turbo equalization, a robust FSK family for the
deep end, and an ARQ link layer that copies PACTOR, VARA, ARDOP and Mercury. Its interesting failures happen at
−15 dB on a fading path. They often hit while one station's CPU is busy decoding and the other has given up
waiting. That is a bad place to debug, and a single test environment cannot reach it.

So the project tests on six rungs of a ladder. Each rung catches mistakes the others cannot, and each has its own way
of lying. The discipline is less about any single rung than about never letting a result from one rung read as if it
came from another.

## The ladder

| class | what runs | what it can see | what it cannot |
|---|---|---|---|
| `sim` | the PHY at sample rate over a Watterson or AWGN channel model, or the protocol on a virtual clock (protosim) | frame error rates, floors, protocol logic over thousands of seeded sessions | real time, real CPUs, any radio |
| `passband-sim` | the real audio chain: the waveform a radio would emit, at a sound-card rate | resampling, filtering, the transmit peak | the radio itself |
| `stack-sim` | the deployable stations, unmodified, on separate machines, in real time, over a software medium | timing, collisions, late replies, the station's own CPU | fading (the medium is AWGN on a schedule), the radio |
| `sound-card` | real converters: DAC → cable → ADC between two independently clocked USB sound cards, the channel injected in software | sample-clock drift, converter levels, real audio timing | the radio's own filters and PA |
| `RF-bench` | two transceivers into dummy loads, an SDR watching | the transmit chain, PTT, CAT, occupied bandwidth through the PA | the ionosphere |
| `real-HF` | the station on the air, received by public KiwiSDRs worldwide | the real channel, real noise, real distance | two-way sessions over that path (still open) |

Every claim in the repo carries one of these tags, in the results table, in commit messages, in code comments. A
`sim` number never appears without its tag. A result's evidence class is part of the result, as its operating
point is. "32% of Shannon" means nothing; "32% at the top rung, burst 16, `sim`" means something.

## `sim`: fast, cheap, and the easiest to fool yourself with

The PHY simulations produce the frame-error surfaces every rate decision rests on. They are quick enough to sweep:
a change that moves a floor is measured across SNR, fading regime and seed, not at one point.

The trap is the channel model. Watterson's CCIR profiles (`good`, `moderate`, `poor`) are conventions, not data.
So before trusting them the project went and measured. One time-station carrier was captured simultaneously on
GPS-disciplined KiwiSDRs on several continents, over a night and a working day. Over three hours no path stayed
inside one CCIR profile: Doppler spread ranges of 26.6–88.8× per path. The Doppler spectrum was not the Gaussian
the model assumes: 4–8× a width-matched control on every path. Then the question that matters: does that cost the modem anything? Re-running the
decoder through the measured fading moved the frame error rate by −0.0020 ± 0.0056 over 48 paired points, under
about 0.15 dB. The model is wrong in a way that does not matter here, and that is now a measurement rather than a
hope ([`RESULTS.md`](../RESULTS.md), "The channel itself").

Real noise went the other way. Captured HF noise left a residual error floor above the waterfall that AWGN does not
have: 7.5% against 1.0% on the same frames, p = 2.4e-07. A sweep that only measured where the waterfall sits would
have reported the wrong headline.

**protosim** is the protocol's `sim`. It runs the production link-layer code, every rate decision, every timer,
every control route, on a virtual clock. Only the air interface is swapped for a replay that draws frame outcomes
from the measured surfaces. A test pins that: the simulator's link must inherit the production decisions, not
reimplement them. Two codebases describing one system with no test between them is how a model drifts from what
it models.

It still drifts, and twice in one day this week. The deep-fade work first found that protosim's scenarios defaulted
to robust control off, while the station has shipped it on since October. Every fade measurement for a month, a
strict known-failure test among them, had been measuring a station nobody runs. With the default corrected the
"failure" passed on its own measurement. That evening a trace of a slow session found the second one. When a burst's
last frame is lost, the station has answered at the burst's announced end since October; protosim's responder sat
silent for 130 s instead. Each gap now has a test that ties the simulator to the station's default
([record](../bench_results/deep_fade_design_d_2026-11-12.md)). A simulator's defaults are configuration, and
configuration drifts.

## `stack-sim`: the real code, a real clock, a channel to the decibel

A simulator with a virtual clock never charges for CPU: a decode that takes 14 s costs it nothing. A bench of two
radios charges for everything, but gives little control of the channel, with no calibrated attenuators and no
repeatable fade. The failures that matter at depth live between the two.

stack-sim runs the deployable stations unmodified, each on its own machine, in real time
([protocol](stacksim_test_protocol.md)). Two things are swapped at the operating-system boundary: the sound-card
library becomes a TCP stream to a medium process, and the rig is Hamlib's Dummy. Preflight, the band-plan interlock,
the PTT guard and every keying path run as shipped. The medium, on a third machine, owns the clock. It sums keyed
audio, so collisions are real collisions. It places each key-down at its scheduled SNR, with each direction
scripted independently: a 12 dB step fade for ten minutes, a random walk with the statistics of 1611 real readings,
or a recorded ionospheric path replayed.

Its first night found what neither neighbour could. At −6 dB both stations spent 3–14 s decoding windows that held
only an acknowledgement. The late replies that followed were exactly when the peer, its own timer expired, keyed
into them. It also found defects in itself first, each now with a test: audio paced from a Python thread and
starved by the station's own decode, which left 50–110 ms holes in bursts; macOS refusing LAN access to an
ssh-started Python; log directories reused across runs, which doubled scores. An instrument is code, and it is
tested like code.

The two simulators disagree in a way that teaches something. In a ten-minute fade to −13 dB, protosim moves several
hundred bytes during the fade; the real stations on stack-sim move none. The reason is CPU, which protosim does not
charge for. A station listening at depth decodes noise speculatively, and its silent windows overran their own
deadlines by a median 7–46 s, on 11–50 s of decode per window. Every silent turn cost 1.5–2.5× its nominal length, so
the fallback that walks one rung per three silent windows walks at less than half the simulated speed
([record](../bench_results/deep_fade_design_d_2026-11-12.md)). The same night stack-sim also caught a station that
had decoded its peer once and then went deaf to it for 450 s on a +6 dB path. Protosim, once given a one-way fade
to look for it, reproduced it.

## `RF-bench`: the radio is part of the modem

Two transceivers into dummy loads, an IC-7300 and an FTX-1F, with an AirSpy HF+ as an independent receiver. The
bench proves what simulations cannot touch: the transmit chain, the receive chain, PTT and CAT behaviour, and
occupied bandwidth measured through the power amplifier.

That last one is the legal question, and the bench answered it with numbers rather than assumptions. The IC-7300 is
clean at its default drive. The FTX-1F at the station's default drive splattered the coherent rungs to 2910–4780 Hz
at −26 dB, a US fail, which is why drive calibration now ships on by default
([`CLAUDE.md`](../../CLAUDE.md), G2). A compliance claim carries its jurisdiction, as a result carries its evidence
class: Japan measures 99% power bandwidth, the USA the −26 dB width, and the same signal can pass one and fail the
other.

The bench also taught that a guard is only as good as what it reads. The band-plan check once cleared 14.118 MHz
while the rig keyed on 14.074, because the driver had never commanded the dial: the guard validated a number, not
a transmitter. Now every keying path checks the frequency the rig reads back. PTT readback through rigctld turned
out to be a 500 ms cache echo, so "confirmed" now means a fresh read. And receiving S9+ with SWR 1.00 is compatible
with an antenna 20 dB down on transmit. Only a distant receiver can tell radiating from a warm dummy load.

## `real-HF`: the sky, through other people's receivers

There is no second station across an ocean. There are public KiwiSDRs, and they make the ionosphere testable for
the cost of a schedule. The station keys a known payload, often several rungs in one flight, and the
recordings come back to be decoded offline.

The first Fractor frame across the ionosphere was received in Daegu, Korea, 1100 km, at 80 W. It was proven by
decoding it bit-exact and by running a wrong-payload control on the same recording, which separated at 30.7
standard deviations. By 2026-11-07, 14 of the 16 rungs had decoded on the air, the longest path New Zealand at
9213 km on 100 W ([record](../bench_results/sky_tests_2026-11-07_20m.md)). Simulated floors held on real paths to
within about 2 dB, on the conservative side.

KiwiSDRs are also the measurement limit. They sit 10–15 dB below a real station's receiver. A full or IQ-restricted
receiver hangs rather than refuses, and at least seven failure modes all look like silence. So every flight carries
a known-good control rung, and silence on the test rung means something only when the control decoded. Before
claiming the station is not on the air, run the incumbent: transmit an FT8 CQ and read PSKReporter. An early
preflight detector called a radiating station "not on the air". It turned out to be about 24 dB blunter than FT8,
and nobody had computed its sensitivity.

Every capture is kept. The corpus is re-decoded whenever the receiver changes, so a receiver improvement is
measured against thousands of real frames, not a recollection. The decode-speed work of November flipped 4 of
4303 real frame outcomes, net −2, not significant, and that is the evidence it was judged on.

## The habits that hold it together

- **The falsifier is written before the run.** What result would prove the change wrong goes into the proposal,
  and is committed, before the sweep starts. A fired falsifier is recorded as fired: this week three candidate
  fixes for a fade problem fired theirs and went nowhere, and the records say so
  ([C1, C2](../bench_results/fade_rung_lock_2026-11-12.md), [C3](../bench_results/fade_control_route_2026-11-12.md)).
- **Never trust a harness that has not decoded a known-good input.** A bare `except` counting an API error as a
  frame error has printed FER 1.000 across an entire sweep, twice.
- **The receiver is the gate, not the correlator.** A burst that correlated at 0.005 decoded bit-exact. To ask
  whether a frame arrived, run the decode.
- **Model and implementation assert against each other.** Where a cost model or a simulator describes the PHY, a
  test checks it against what the PHY actually transmits.
- **Reachability means called, never works.** A test proves the deployable reaches every feature. Code that
  nothing reaches is deleted, not kept runnable, because the next person (or agent) latches onto it.
- **Test the blast radius.** Before `main` moves, every test whose imports or named paths reach a changed file runs
  on the exact tree. The full suite belongs to release qualification.

## Why bother

Much of Fractor is written with an AI collaborator, and that sharpens a problem every project has. A cheap,
confident evaluator invites overfitting the simulator: tune until the numbers look right, then discover the numbers
were measuring a configuration nobody ships. The ladder is the answer. A claim climbs it or it says where it
stopped. Today the link layer's claims stop at `RF-bench`. Two-way sessions over a real ionospheric path are still
the open acceptance condition, and the repo says so in the same table that lists everything that passed.
