# Bench handoff — two-Digirig audio bring-up (read me first)

> **ARCHIVED.** Superseded by `docs/reference/live_operation.md` and
> `docs/bench_results/audio_bench_2026-08-20.md` (which record how the two-Digirig audio bench
> actually ran). Kept for history only.

You are Claude Code running **locally on the operator's Mac** (via VS Code), so your Bash
executes on the Mac and **can drive the two Digirig USB sound cards** plugged into it. The prior
work was done in a cloud session that could not reach the hardware; this handoff is so you pick up
exactly where it left off. Everything is committed on branch `claude/work-session-zd503p`.

## The task, right now

Run a **rigorous, safety-first characterization of the AUDIO path** between two Digirigs
cross-wired on this one Mac — everything the analog DAC→cable→ADC path must pass **before** a
single modem frame. The operator is deliberately cautious: **do not burn an ADC or amp.** The
tooling is already built to be safe by construction; your job is to run it, read the numbers, and
diagnose. Do **not** jump to modem frames until the audio bench is all green.

## Environment setup (once)

```bash
brew install portaudio
pip3 install sounddevice scipy numpy pytest
```

Confirm the sim still passes (no hardware needed) so you know the checkout is sound:
```bash
python3 -m pytest radio/ -q
python3 scripts/run_audio_bench.py --dry-run     # see the staged report through a mock cable
```

## Wiring (verify with the operator before driving signal)

Each Digirig audio jack is **TRRS**: `Tip = RIG_AFOUT (out)`, `Ring1 = RIG_AFIN (in)`,
`Ring2 = PTT (leave n/c)`, `Sleeve = GND`. With the TRRS→2×TRS breakouts, the crossover is:

- **A.Tip (OUT) → B.Ring1 (IN)**
- **B.Tip (OUT) → A.Ring1 (IN)**
- sleeves/grounds common; PTT (Ring2) unconnected.

**NEVER join the two OUTs (Tip↔Tip)** — a plain headset splitter does exactly that. Ask the
operator to set both Digirig output volumes to ~20–30 % in macOS Sound settings first.

## Run order (each step rules out one layer — do them in sequence)

```bash
# 1) identify the two cards (they enumerate as "Digirig" or "USB Audio CODEC"):
python3 scripts/run_soundcard_loopback.py --list-devices

# 2) the safety-first staged AUDIO bench (auto-detects the two Digirigs, or pass indices):
python3 scripts/run_audio_bench.py                    # or --dev-a <A> --dev-b <B>

# 3) ONLY once the audio bench is all green — the modem self-test (tone both legs + a real
#    floor-mode frame each way, channel injected in software to a deep SNR):
python3 scripts/run_digirig_selftest.py --snr4k -12
```

`scripts/run_audio_bench.py` runs these stages, escalating and safe (opens with **zero output**,
first tone is **−34 dBFS**, the level ramp **stops the instant the far input clips**):

0. discovery · 1. input noise floor (no output) · 2. −34 dBFS first tone A→B (crossover connected?)
· 3. level ramp → recommended operating drive (input ≈ −12 dBFS) · 4. both crossover legs
· 5. frequency response across the 400–2800 Hz tone band · 6. the two cards' **sample-clock offset
in ppm** (must sit inside the modem timing tracker's ±1500 ppm) · 7. PN-burst integrity/delay.

## How to read the results (diagnose, don't just report)

- **Noise floor** RMS should be < −40 dBFS. Higher → hum / ground loop; suggest an inline audio
  ground-loop isolator, and check both cards share a USB ground.
- **First light** must show the tone at the sent frequency with tone/rest > ~10 dB. If not, a
  crossover conductor is wrong (OUT not reaching the far IN) — have the operator recheck A.Tip→B.Ring1.
- **Level ramp**: confirm it found a non-clipping operating drive giving input ≈ −12 dBFS. If it
  clips even at the lowest drive, the OS output volume is too high — turn it down, don't push on.
- **Frequency response**: < ~6 dB ripple across 400–2800 Hz is fine; a deep notch suggests a wiring
  or level issue.
- **Clock offset**: report the ppm; two USB cards are typically tens of ppm, well inside ±1500.
- **Integrity**: peak correlation should be strong (> ~0.3) with a small, stable delay.

If a **modem** leg (step 3) fails but its **tone** leg passed, the cable is fine — it's a level/SNR
issue (raise `--snr4k` toward 0, check gains). If a **tone** leg fails, that crossover conductor is
wrong. Operate the floor mode in its regime for step 3: inject **−6 … −18 dB** (above ~0 dB the
floor-mode acquisition can mis-lock; that's expected, not a bug).

## Ground rules

- Start every hardware step at low level; never drive blindly toward full scale.
- Read each stage's numbers and explain them to the operator before escalating.
- Commit any fixes/new tooling to `claude/work-session-zd503p` and keep the sim tests green
  (`python3 -m pytest -q`).
- Full state and rationale live in `CLAUDE.md`; the operator guide is `docs/reference/live_operation.md` §3.

## Where the project stands (context)

Hybrid PHY, validated in simulation, matches or beats PACTOR-4 on every headline metric
(−20 dB/8.8 ms floor met and beaten to −30 dB; 7881 bps @ +15.8 dB AWGN, 1.43× PACTOR-4;
+ compression ≈ 14 kbps effective on text). 339 unit tests pass. The **only** thing left is the
over-the-air / over-the-cable hardware validation this bench begins. That is why the audio path
must be proven rigorously and safely before any RF.
