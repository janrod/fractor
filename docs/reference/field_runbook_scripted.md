# Field runbook (scripted) — the CLI path an agent drives from a shell

> **Superseded 2026-12-08 as an operating guide** (kept as the record of the August–September 2026 campaign). It
> predates the operator console, the app and frame v9: there is no session id to agree, no `--doppler` to declare, no
> `--pinned`, no QRM excision (deleted 2026-12-07). Run a station from the README's Quickstart and
> [`alpha_v0.1_spec.md`](alpha_v0.1_spec.md).

The command-by-command sheet for the parts of [`field_campaign_v03.md`](field_campaign_v03.md) that
run from a shell — **this is the runbook Claude (or an operator at a keyboard) drives.** Its
sibling [`field_runbook_gui.md`](field_runbook_gui.md) is the human-driven cockpit path for the
two-station on-air field day. Split by who is at the controls:

- **This sheet drives:** the pre-air par gate, the sim channel-readiness benches, the loopback
  proof, the hardware bench legs (if a radio/SDR/HackRF is on *this* machine), one station end via
  CLI (call-shape-parity with what the GUI keys), and the log analysis.
- **The GUI sheet drives:** the two operators clicking the cockpit on the field day.

> **What runs autonomously vs needs hardware.** §0–§1 need no radio and are what an agent runs to
> say "the deployable is worth a key-down." §2 needs a radio / SDR / HackRF attached to the machine
> running the command. §3 keys a real transmitter — same PTT-safety rules as the GUI (never
> `kill -9` a keyed station). Every command was written against the code at this commit; if a
> command and this sheet disagree, `--help` wins, then fix the sheet.

Run from the repo root; the station script puts the repo on `sys.path` itself. Pin BLAS threads on
the sim sweeps (`OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1`, the 2.4× the repo
documents). Callsign **JA1CALL**, dial **28.580 USB**, groundwave **`--doppler 0.1`**.

---

## §0 — Pre-air gate (no radio; agent runs this)

Nothing keys until these are green.

```bash
# 1. The par gate — the merge bar. Must print ALL SECTIONS PASS.
python scripts/run_acceptance.py            # ~60 s --quick; drop --quick for the full sweep

# 2. The sim channel-readiness evidence (what the field test is going to make real)
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  python scripts/run_fast_fade_bench.py --seeds 50        # crawl rides 10 Hz; coherent falls back
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  python scripts/run_qrm_bench.py --seeds 50              # coherent QRM cliff (excision = §2)
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  python scripts/run_delay_spread_bench.py --seeds 50     # per-rung delay reach
```

**Gate:** `run_acceptance` all PASS. This is the go/no-go for setting up any radio.

---

## §1 — Loopback proof (no radio; agent runs this)

Proves the whole v0.03 stack — ladder → turn protocol → PTT sequencing → clean close — on a mock
channel, keying nothing. Run it before every outing and after any code change.

```bash
python scripts/stations/station_v0_03.py --dry-run --dry-run-snr 20 \
    --callsign JA1CALL --session-id 5 --message "CQ DE JA1CALL FRACTOR V0.03"
# lower --dry-run-snr (e.g. -2) to exercise the failure / retransmit paths
# expect: "WIRING OK", bit-exact delivery, clean close
```

The dry run now also exercises the bring-up preflight gate and prints the PTT watchdog's bound, and
the ladder it flies is the nine 48 kHz coherent rungs — the 4 kHz crawl family needs
`--allow-cross-fs` and is not exercised by the invocations above.

**Gate:** WIRING OK, `bit_exact=True`, clean close. A red here is a code fault — fix before the field.

---

## §2 — Hardware bench legs (radio / SDR / HackRF on this machine)

Each is a pre-flight the agent runs at the bench so the field day only tests what the bench cannot.

- **kill-9 PTT-safety** (`prd_hamlib_rig.md` §5) — the outstanding gate before the first unattended
  daemon-path key-down. `kill -9` the station mid-key for each PTT type; read the rig's PTT state
  (SDR carrier / `rigctl t`). Prediction: raw `--ptt-rts` drops the line; daemon paths latch (→ rig
  TOT backstop). **Until this passes, run §3 on `--ptt-rts`.**
- **Single-radio burst through the SSB chain** (Stage 1, done — the recipe if repeating):
  [`bench_runbook_stage1.md`](bench_runbook_stage1.md) — `run_e2_dummyload.py --tx-only` +
  `sdr_capture_decode.py`.
- **Spectrum survey** — confirm 28.580 floor-flat before keying (per the frequency plan):
  ```bash
  airspyhf_rx -r survey.iq -f 28.580 -a 768000 -g on -n 3840000   # ~5 s on the HF+ Discovery
  ```
- **QRM / excision on the HackRF (the off-air leg pulled from the field, owner decision).** The
  *measured* evidence today is `run_qrm_bench.py` (sim, §0) + the `test_excision_qam.py`
  no-regression + 0 dB SIR recovery. The on-air version — inject a controlled carrier with a
  HackRF while the station receives, `excise` on vs off — **needs a harness that is not built
  yet.** Flag/build before claiming an on-air QRM number; do not improvise it in the field.

---

## §3 — Drive one station end via CLI (keys a real radio)

The exact commands the GUI keys under the hood (`scripts/gui/app.py:station_argv`, call-shape
parity). Use these when co-located, or to drive one end while the other operator runs the GUI. A
starts first. Both ends must match `--session-id` and `--doppler`.

```bash
# A — responder (home, IC-7300; CAT PTT once the kill-9 gate passes, else --ptt-rts)
python scripts/stations/station_v0_03.py --role responder --serve --auto-audio \
    --callsign JA1CALL --session-id 42 \
    --rig-model 3073 --rig-port /dev/cu.usbserial-0003 --rig-baud 115200 --set-mode PKTUSB \
    --doppler 0.1 --tag s2-300m-4w --watts 4 --distance-m 300
    # forensics are on by default → results/field_JA1CALL_<ts>_s42.jsonl

# B — initiator (portable, TX-500; raw RTS PTT — drops the line on process death)
python scripts/stations/station_v0_03.py --role initiator --auto-audio \
    --callsign JA1CALL --session-id 42 \
    --rig-model 2014 --ptt-rts /dev/cu.usbserial-0003 \
    --doppler 0.1 --message "$(cat payload_10k.txt)" \
    --tag s2-300m-4w --watts 4 --distance-m 300

# FTX-1F end (model 1051, 38400 baud, 6 W max). rigctld gets post_write_delay=0 by default
# (radio.hardware.RIGCTLD_CONF_DEFAULTS; keyed soak 200/200 clean, 2026-09-14); --rig-conf overrides.
#   ... --rig-model 1051 --rig-port /dev/cu.usbserial-0003 --rig-baud 38400 --set-mode PKTUSB --watts 5
# Before keying, every end: the `rigctld pid=…` line must show readback_fresh=True (else PTT
# releases are unverified: ASSUMED). See station_v0_03.md → Radio control.

# arm the new features on a validation run (both ends set --robust-establish; see the GUI sheet §5)
#   ... --robust-establish            # deep-path CONNECT fallback
#   ... --acq-gate 30 --acq-gate-audit 20   # CFAR gate + audit counters
```

Sweep `--watts 4 3 2 1`, then repeat with `--pinned` both ends (change `--tag` to match). Payload
must be **≥10 kB** or the session is over in a handful of key-downs and tests nothing.

**Teardown:** Ctrl-C once (SIGINT → the station's `_safe_off` un-keys PTT, verifies it, releases
the port). Let it finish — a second Ctrl-C is dropped by the handler, and the teardown is bounded.
If it prints `PTT MAY STILL BE KEYED`, un-key by hand with the `rigctl … T 0` command it prints, or
the front panel. Exit `3` means the release could not be verified and `4` means the PTT watchdog
tripped; treat both as "check the transmitter". **Never `kill -9` a keyed station.**

---

## §4 — Read the result (agent runs this)

```bash
python scripts/analyze_field_campaign.py results/field_JA1CALL_*.jsonl   # or ~/captures/*.jsonl
```

**Gates** (same as the campaign): clean close at every power point · rung tracks power monotonically
· adaptive ≥ pinned goodput at ≥2 of 4 points · measured SNR falls ~6 dB across 4 → 1 W. If nothing
fails to close, say so plainly — the sweep did not reach the breakpoint; do not report a floor it
never found.
