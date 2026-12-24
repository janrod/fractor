# HackRF store-and-forward channel emulator (2026-08-23)

Turns the spare HackRF into a **channel emulator** so we can put a controlled, repeatable
CCIR/Watterson channel into the real-RF path — the rung between the flat static bench (which
can't make multipath/Doppler/fading — room delays are ns) and the real ionosphere (Monkey #2).
`scripts/bench/hackrf_channel_emulator.py`.

## Design (half-duplex → store-and-forward)

A HackRF can't RX and TX at once, so this is frame-by-frame store-and-forward, not a live
in-line emulator:

```
HackRF A (clone)  --RF-->  HackRF B (Pro) = EMULATOR                 listener
  TX modem frame            RX + capture (hop 1)                     (HackRF A, or RTL-SDR)
                            apply Watterson/CCIR channel (software)
                            re-TX distorted signal  --RF-->           RX + decode
```

The channel is our validated `channel_sim` (Watterson), applied to the **analytic (complex)
passband audio** — the standard bandpass-channel-via-analytic-signal method, so delays (ms) and
Doppler (Hz) are physical. `apply_channel()` is the shared core used by both `--dry-run` and the
hardware path.

## Status

- **Channel-insertion + decode core — BUILT & VALIDATED** (`--dry-run`, software-only, no bench).
  It applies each CCIR profile and decodes through it; the dry run reveals the *correct* physics:

  ```
  mode   | good  | moderate | poor  | flutter   (SNR@4k +12 dB)
  bpsk   |  OK   |   OK     | FAIL  | FAIL      coherent QAM link: slow-fading home; not flutter
  qpsk   |  OK   |   OK     | FAIL  | FAIL
  floor  |  OK   |  FAIL    | FAIL  |  OK       bench floor (baud 500): short-delay only
  ```

  Reading: the coherent turbo (here the QAM speed link, n_taps=3) handles good/moderate but not
  the long-delay (poor) or fast-fading (flutter) profiles; the **bench** floor mode (baud 500,
  2 ms symbol) handles good/flutter (0.5 ms delay) but not moderate/poor (1–2 ms delay ≈ a symbol
  → intra-symbol ISI) — the **deep baud-12 floor config** would (its 83 ms symbol dwarfs the delay,
  but its frame is too long to fly, `floor_mode_ota.md`). So the emulator correctly exposes each
  mode's real strengths — exactly what a channel emulator is for.

- **Hardware store-and-forward run — DONE (2026-08-24, as E1).** The full orchestration
  (A-TX → B-capture → `apply_channel` → B-re-TX → listener-RX → decode) ran on the 3-node bench as
  **E1** (`hackrf_channel_injector_e1.py`): clone TX → Pro CCIR-channel → **NESDR (`rtl_sdr`) RX** →
  decode, coherent turbo BPSK **BER 0 at good @+16.9 / moderate @+17.5 / flutter @+11.6 dB** (RX
  `n_taps=8` to span the CCIR echoes). See `docs/reference/field_testing.md` (E1).

## Honest caveat (still pedestal)

The channel is our **model** (`channel_sim`), not the ionosphere — the emulator just *radiates* it.
Versus the offline "fade-the-captures" probe it adds a real second RF hop + an independent receiver
(more convincing), not more channel realism. It de-risks and demos Monkey #2 in a controlled way;
it does not replace the real radios.

## Run (when the bench is back)

```
python scripts/bench/hackrf_channel_emulator.py --dry-run                    # software validation (now)
python scripts/bench/hackrf_channel_emulator.py --modes qpsk --profiles good # hardware, one mode×profile
```
