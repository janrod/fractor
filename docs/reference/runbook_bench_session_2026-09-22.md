# Bench session runbook — three gated questions, one sitting at the radio

**Status:** ready to run. All three items are **owner-gated and approved** (2026-09-22); none
needs a further decision before the radio is keyed. Nothing here is exploratory — each item
has a stated question, a stated method, and a stated thing it would falsify.

**Why one session:** A1, D2 and D3c all need the same setup (the IC-7300 ↔ FTX-1F bench
pair, CAT keying, an SDR or the second radio listening) and none of them can be answered in
sim. Running them together is the difference between one bench hour and three.

---

## Before anything is keyed

- [ ] **`pgrep -fl rigctld`** — every `HamlibRig.start()` leaks a detached `rigctld`, and
      several at once make the radio key with **no RF** while the logs look perfect, then
      wedge CAT until the cable is replugged.
- [ ] **`pgrep -f kiwirecorder`** — same discipline; a hung recorder holds a user slot on
      somebody else's receiver.
- [ ] **Check the FTX-1F's codec volume and mute.** macOS has made it the default output at
      volume 0 before; the station keyed, emitted no RF, and every stamp looked normal.
- [ ] **Every keying path goes through `radio.band_plan.check_transmit`**, on the dial the
      rig **reads back** — never one the caller intended. Never key from a one-off script.
- [ ] **Fresh captures at 2000 Bd.** The surviving two-radio captures predate the
      2026-09-21 narrowing and **the shipped receiver decodes 0 of 3**; reaching them
      needs the retired 2400 Bd geometry. Every future real-capture arm depends on
      replacing them, and `rust/tools/dump_vectors.py` can no longer regenerate
      `rust/vectors/` for the same reason. **Capture generously.**

---

## Item 1 — A1: measure the emission through the PA (WS-A, gates G2)

**The question.** Is the narrowed waveform legal *as transmitted*? 47 CFR §97.3(a)(8)
measures amateur bandwidth at **−26 dB** and §97.307 caps HF data at **2.8 kHz**. We
measure **2648 Hz — on generated audio.** The rule governs the emission, PA
intermodulation widens it, and **this has never been measured at any geometry.**

**Method.** Key a continuous modulated carrier at the operating drive level and measure the
−26 dB width off the **received** signal, not the modulator. `out_of_band_excess` and the
KiwiSDR fan-out both exist for this. Measure occupied bandwidth **from waveform geometry
over tens of thousands of symbols, never from one burst** — a 2026-09-20 session measured a
single keyed burst, caught preamble and keying transients, and briefly recorded the
opposite as a finding.

**What would falsify our compliance claim.** A −26 dB width above 2800 Hz at the drive
level we actually use. **Sweep drive**, because IMD is drive-dependent and the answer at
40 W need not hold at 100 W.

**Record:** −26 dB width and 99% width, at ≥3 drive levels, per band used.

---

## Item 2 — D2's prerequisite: is the lead and the turnaround one event or two? (WS-H)

**The question.** `RungLink` emits a **0.3 s lead** and `TurnConfig` allows a **0.5 s
turnaround**. Measured reply latency is **0.30 s (IC-7300) / 0.53 s (FTX-1F)** with CAT
keying — suspiciously close to the sum's components. If the two are charging the same
physical event twice, that is pure recoverable airtime. **It is a hypothesis, and D2 cannot
proceed until it is settled.**

**Method.** Key each radio and record **PTT-assert → RF-present**, on both, at ≥20
repetitions each. An SDR on the bench gives RF-present directly; the second radio's
received-signal edge works too.

**Watch for.** The 0.3 s lead is doing **two jobs** — PTT settling *and* the receiver's
noise-floor measurement window (`modem/snr.py`), which is what drives rate adaptation on
the wire. A shortened lead that keeps the first job may destroy the second, and
`grown_noise_gap` grows backwards from a *guaranteed* 0.3 s.

**Record:** PTT-assert → RF-present distribution per radio (median, p90, max), and whether
the sum of lead + turnaround exceeds the measured settling by a recoverable margin.

---

## Item 3 — D3c: the reply-arrival distribution (WS-H, the largest pedestal lever)

**The question.** D3c narrows the receiver's acquisition search to the *predicted* reply
time, which removes the compact control frame's ~10 dB penalty at its cause — the penalty
is a **search** cost, not a code cost. **How narrow can the window be?** That is set by how
tightly reply arrival is distributed, which only the bench can say.

**Method.** Run ordinary two-station exchanges and record, per turn, the **arrival time of
the reply relative to the predicted instant**. Enough turns for a p99, not a mean.

**The known hazard, stated up front.** The two radios' measured reply latencies differ by
**0.23 s (0.30 vs 0.53)**, which is already most of an acquisition plateau. If the spread
between *different* radios is wider than the window D3c needs, then the window has to be
negotiated rather than predicted — and that is a different design.

**And the failure mode is silent.** A mis-predicted window looks exactly like a lost reply.
Whatever window is chosen must be validated against a control that uses the full search, on
the same recordings, or a regression will be invisible.

**Record:** reply-arrival distribution per radio and per pairing (median, p99, max spread),
and the narrowest window that still contains p99 on both radios.

---

## Also worth doing while the radios are warm

- [ ] **Fly one 2000 Bd frame** on any rung that closes — nothing at the shipped symbol
      rate has ever been transmitted (WS-A, A2).
- [ ] **One `spread-bpsk-r8` probe, 9 s.** A decode anywhere is 120.7 bps where the ladder
      offers 15.4; a clean null bounds the family against a real path.
- [ ] **Capture for the tap-lead arm.** `docs/reference/prd_tap_alignment_2026-09-22.md`
      §3 item 5 wants real captures, and the existing three are saturated at P=0 and
      decode only under the retired geometry. A capture with **measurable delay spread** is
      what would test the lead against something that is not Watterson.

---

## Packing up

- [ ] `pgrep -fl rigctld` and `pgrep -f kiwirecorder` again — kill **by PID**, never by
      pattern.
- [ ] Recordings off the scratchpad and somewhere durable. 25 GB of scratchpad-only
      recordings were nearly lost once.

## Sources

`docs/reference/prd_pedestal_2026-09-21.md` §D2/§D3 and §8 (the gates),
`docs/reference/roadmap_worldwide_standard.md` P0.2 (A1),
`docs/reference/prd_tap_alignment_2026-09-22.md` §3,
`docs/bench_results/two_station_bench/`, `CLAUDE.md` "Standing rules earned the hard way".
