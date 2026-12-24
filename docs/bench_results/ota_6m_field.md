# 6 m real-radio OTA field test — first Fractor contact between two transceivers

**Evidence class `real-radio-OTA`** (new): a complete Fractor link between two **independent
transceivers over the air** — Lab599 **TX-500** ↔ Icom **IC-7300** on **50.153 MHz (6 m)**, a
DigiRig (audio + CP2102 CAT/PTT) at each end. Real radios, real RF path, real oscillator
offset — but a 6 m short urban path (Tokyo), **not** an HF ionospheric channel (that is still
`real-HF`, Monkey #2). It sits one rung above `RF-bench` (HackRF, no radio) and `SSB-chain`
(one transceiver into a dummy load): here it is two real transceivers, radiated, over km.

## Result

Complete ARQ exchange — delivered and acknowledged — over the air:
`CONNECT → CONNECT_ACK → DATA → ACK → DISCONNECT → session done`.

| Path | Runs | Outcome |
|---|---|---|
| ~400 m (nearby) | 2 | run 1 clean full cycle; run 2 **delivered** the message (the receiver logged `received: 'FRACTOR RUN 2 CONFIRM'`) but the initiator missed the final ACK → retransmit storm, no clean close (see *half-duplex* below) |
| **5 km** (Honancho ↔ Yoyogi Park) | 3 | **3/3 clean full cycles**, every one closed cleanly and shut down PTT-safe |

**Two-sided confirmation** — the initiator logged `session done: True` on all three 5 km runs,
and the responder log (Honancho) independently logged the exact message received each time:
`received: 'FRACTOR 5KM YOYOGI DE HONANCHO'`, `'5KM CONFIRM 2 DE FRACTOR'`, `'5KM FINAL DE
FRACTOR 73'` (12:47 / 12:51 / 12:55 JST, all at −38 Hz). The 400 m run-2 storm is also in the
responder log: it received + re-ACKed the same DATA ~10× (12:04–12:08) while the initiator kept
retransmitting a lost final ACK — the half-duplex gap, captured from both ends.

Coherent **BPSK rate-1/2** (the E2 waveform), ~1.5 s/frame, **4 W both ends** (IC-7300 and
TX-500), **+38–43 Hz** measured oscillator offset (trivial for acquisition). The 5 km path took
**1–3 CONNECTs** as the signal varied near threshold — graceful degradation with distance, the
ARQ retry riding over it, exactly as the 6 m link budget predicted (~19 dB less free-space loss
than 70 cm, where a 5 W HT was marginal on the same path). 5 km at 4 W is a comfortable margin.

## Stack

This run was made by **station generation v0.01** (stop-and-wait); the lineage and the
versioning rule are in [`../station_versions.md`](../reference/station_versions.md).

- **Responder** (IC-7300, Mac mini, home): `scripts/stations/station_v0_01_responder.py` —
  autonomous, runs unattended for hours, listens → ACK → handshake → receive.
- **Initiator** (TX-500, laptop, portable):
  `scripts/stations/station_v0_01_initiator.py --role initiator`.
- Same `ArqSession` state machine (CONNECT→ACK→DATA/ACK→DISCONNECT) as `run_live_station.py`,
  but on the **coherent** PHY (`OTALink`/`TurboLink` BPSK r1/2, ~1.5 s frames) instead of the
  floor mode (655 s/frame — unusable for a live handshake).

## Learnings (all real, all cost time)

- **Floor mode is unusable for live ARQ** — one frame is 655 s (k=972 at 1.5 bps) and
  acquisition threw *"recording too short for the preamble"*. Use the coherent PHY for a contact.
- **Half-duplex final-ACK / two-generals problem** — the DATA *delivers* reliably, but if the
  responder's final ACK slips outside the initiator's fixed listen window, the initiator
  retransmits into the void (400 m run 2). Stop-and-wait + a fixed listen window is
  timing-fragile for multi-frame transfer. The fix is the **burst-mode half-duplex turn protocol**
  (piggybacked ACKs + explicit turn handoff), scoped by this run into its own PRD:
  [`../prd_turn_protocol.md`](../reference/prd_turn_protocol.md) — the clear next build target, and later the
  foundation for the IP/TCP tunnel.
- **Never `kill -9` a station mid-TX** — it latches the rig PTT and CAT could not recover it (a
  physical power-cycle was needed). Both stations now register **PTT-off-on-exit** (signal +
  atexit) and the initiator has a **`--max-frames` bounded loop**, so it self-terminates cleanly
  and a normal signal drops PTT.
- **macOS is hostile to unattended audio capture:** mic access (TCC) works only in a GUI
  Terminal, never over SSH (sshd records exact zeros); the IC-7300 codec enumerates as *split*
  input-only / output-only devices; and indices reshuffle on any change (AirPods/replug). The
  responder therefore resolves the codec by **signal** (which USB codec actually hears the
  radio), pairs its **verified** output, uses **explicit device indices** (never `sd.default`),
  reinitialises PortAudio, and re-resolves on any change — it ran an hour unattended cleanly.
- **DigiRig gotchas:** it drops off USB intermittently (audio + CAT both vanish → replug); the
  TX-500 CAT is Hamlib model **2014** (TS-2000) at **9600** baud; and its CAT `t` (PTT-state
  read) is **unreliable** (reads keyed when it is not) — use the DigiRig RX audio level as ground
  truth (rms ~0.25 = radio receiving, safe; ~0 = actually keyed or off).

## Reproduce

Both radios on **50.153 MHz USB-data**; IC-7300 **MOD source = USB/ACC**, USB MOD level > 0.

- Responder (IC-7300 machine, **GUI Terminal** — mic):
  `python3 scripts/stations/station_v0_01_responder.py`
  (edit the `RIG_MODEL`/`RIG_PORT` constants at the top for the machine; auto-resolves the codec).
  This script now lives in `scripts/stations/archive/` and **refuses to transmit** unless
  `FRACTOR_ARCHIVE_TX=1` is set — it can leave the radio keyed on Ctrl-C (todo 0.3); reproduce
  with `station_v0_03.py --serve --pinned` instead.
- Initiator (TX-500 machine): `python3 scripts/stations/station_v0_01_initiator.py --role initiator
  --message "CQ DE FRACTOR" --auto-audio --rig-model 2014 --rig-port /dev/cu.usbserial-0003
  --rig-baud 9600 --max-frames 8`.
