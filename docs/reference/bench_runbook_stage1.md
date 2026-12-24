# Stage 1 bench runbook — TX-500 → dummy load → RSPdx-R2

The pick-up-and-go sheet for [`field_campaign_v03.md`](field_campaign_v03.md) Stage 1. Every
command below has been run against the code at the commit this file ships with — nothing here
is aspirational. If a command and this sheet disagree, the script's `--help` wins; then fix
this sheet.

**The question:** does a multi-frame *burst* survive a real SSB chain? Every radio result so
far sent single frames. The burst receiver serves a whole key-down from **one** acquisition,
re-tracking timing per frame — a real crystal filter and a real TX/RX clock offset are exactly
what decides whether that holds.

**The gate:** ≥ 7/8 frames bit-exact at `--frames 8` on QPSK. Then Stage 2 is a go.

> **Ran 2026-08-28 — Stage 1 GO.** Full result and the as-run setup in
> [`../bench_results/burst_ssb_chain_stage1.md`](../bench_results/burst_ssb_chain_stage1.md):
> **all 8 runs bit-exact, 55/55 frames**, one acquisition per key-down (qpsk f8 = 8/8; even
> f16 = 16/16). **As-run values differ from this sheet** — it was run on the **6 m antenna in
> place: 50.153 MHz USB, RSPdx Antenna B + Bias-T, SDR gain 45** (the sheet's 14.075 MHz /
> Antenna A / no Bias-T is the campaign's HF plan; swap `--freq 50.153e6 --antenna "Antenna B"
> --bias-t --gain 45` on every command below for a 6 m repeat). Read the **SDRplay USB
> stability** note in §7 before a long sweep — it bit us three times.

---

## 0. Before leaving the network (5 min)

```bash
git pull origin main        # this laptop must be on the current main
source .venv/bin/activate   # the repo venv (numpy/scipy/sounddevice)
```

Two sanity checks, both offline, both must be green:

```bash
# whole synthetic chain: frame -> USB -> SDR IQ -> decode
python scripts/sdr_capture_decode.py --synth
#   expect: "1/1 CRC-valid ... frame 1: OK payload=b'CQ DE FRACTOR'"

# TX wiring + burst decode on the mock rig
python scripts/bench/run_e2_dummyload.py --dry-run --frames 8 --constellation qpsk
#   expect: "burst: 8/8 frames bit-exact behind one preamble"
#           "*** PASS (WIRING ONLY — mock rig + synthetic channel, ...) ***"
```

Capture runs under **brew python** (that's where the SoapySDR binding lives on macOS), decode
under the repo `.venv`. Verify the SDR side is alive too:

```bash
python3 scripts/bench/soapy_capture.py --probe
#   expect: "probe OK — device responds" (needs the SDRplay API service running)
```

## 1. Kit

- TX-500 + power (set to **2 W**)
- Dummy load + coax to the TX-500 antenna port
- Digirig + its audio (TRRS) and serial cables → laptop USB
- RSPdx-R2 + USB cable; a short whip or a bare SMA ~30 cm from the dummy load
  (the load's leakage is plenty at that range)
- Laptop with this repo on current `main`

## 2. Wiring and radio settings

- TX-500 → coax → dummy load. Digirig audio to the TX-500 audio jack, Digirig USB to laptop.
- RSPdx-R2 on USB, whip near the load. No attenuator needed — this is leakage pickup, but
  **watch the `peak=` printed by every capture**; if it says CLIPPING, move the whip away or
  raise the `--gain` number (SDRplay "gain" here = IF gain *reduction*).
- TX-500: **14.075 MHz, USB (data/USB mode), 2 W, speech processor OFF**. Set it on the front
  panel; the commands below pass no `--freq`, which leaves CAT out of it entirely.
- Find the Digirig serial port and the TX audio device index:

```bash
ls /dev/tty.usbserial* /dev/cu.usbserial* 2>/dev/null      # -> PTT port
python -c "import sounddevice as sd; print(sd.query_devices())"   # -> Digirig output index
```

Below, `PTT=/dev/tty.usbserial-0003` and `DEV=N` stand for what you found.

**PTT in `--tx-only` mode is the Digirig RTS line — CAT keying is not wired on this path.**
Always pass `--ptt rts --ptt-port $PTT` (or set the radio's VOX and pass `--ptt vox`).

## 3. First key-up: a plain tone

Proves keying, drive level and that the SDR hears the radio — before risking a modem frame.
Terminal A (brew python) captures, terminal B (venv) transmits:

```bash
# A — capture (start first)
python3 scripts/bench/soapy_capture.py --freq 14.075e6 --fs 192000 --secs 15 --out tone.iq

# B — transmit
python scripts/bench/run_e2_dummyload.py --tx-only --tone \
    --ptt rts --ptt-port $PTT --tx-device $DEV
```

Look at the capture's `peak=` line: comfortably above the noise, below 0.99. Adjust whip
distance / `--gain` now, not during the sweep.

## 4. Single-frame regression

Repeats the already-proven E2 result on today's setup — separates "setup is wrong today" from
"bursts don't work" before the sweep.

```bash
# A
python3 scripts/bench/soapy_capture.py --freq 14.075e6 --fs 192000 --secs 15 --out s1_qpsk_f1.iq
# B
python scripts/bench/run_e2_dummyload.py --tx-only --frames 1 \
    --constellation qpsk --code-rate 1/2 --amp 0.85 --loops 3 \
    --ptt rts --ptt-port $PTT --tx-device $DEV
# decode (venv)
python scripts/sdr_capture_decode.py --capture s1_qpsk_f1.iq --fmt cf32 \
    --sdr-fs 192000 --auto-tune --frames 1 --constellation qpsk --code-rate 1/2
```

If this fails, stop and read §7 — the sweep cannot pass.

## 5. The sweep

Two axes, eight runs. Same TX command shape as above — only `--frames`, `--constellation` and
the file name change. The TX script prints the exact airtime and the minimum capture length
(`>>> ensure the Pi is already capturing >= Ns <<<`); the `--secs` below are those numbers
plus start-lag margin (3 loops at 50 % duty, measured at HEAD):

| run | TX flags | capture `--secs` | file |
|---|---|---|---|
| 1 | `--frames 1  --constellation qpsk` | 15 | `s1_qpsk_f1.iq` |
| 2 | `--frames 2  --constellation qpsk` | 17 | `s1_qpsk_f2.iq` |
| 3 | `--frames 4  --constellation qpsk` | 25 | `s1_qpsk_f4.iq` |
| 4 | `--frames 8  --constellation qpsk` | 40 | `s1_qpsk_f8.iq` |
| 5 | `--frames 16 --constellation qpsk` | 70 | `s1_qpsk_f16.iq` |
| 6 | `--frames 8  --constellation bpsk` | 80 | `s1_bpsk_f8.iq` |
| 7 | `--frames 8  --constellation 8psk` | 30 | `s1_8psk_f8.iq` |
| 8 | `--frames 8  --constellation 16qam` | 25 | `s1_16qam_f8.iq` |

All at `--code-rate 1/2`, `--amp 0.85`, `--loops 3`. Decode each with the matching flags:

```bash
python scripts/sdr_capture_decode.py --capture s1_qpsk_f8.iq --fmt cf32 \
    --sdr-fs 192000 --auto-tune --frames 8 --constellation qpsk --code-rate 1/2
```

Doing many captures back to back on a Mac/Pi USB hub can wedge the SDRplay API service after
~25 rapid open/close cycles. Eight one-shots is normally fine; if captures start failing,
either replug the SDR or switch to `--session` mode (device stays open; commands on stdin —
header of `soapy_capture.py` has the recipe).

## 6. Results — fill in on site

Record frames-decoded / frames-sent per run (the decode prints `N/M CRC-valid` and per-frame
OK/FAIL), plus the reported CFO and SNR@4k.

Filled in 2026-08-28 (6 m as-run; see the result doc). SNR@4k is omitted — the decoder's
estimate was erratic on this near-field capture (+7…+45 dB across runs that all decode
bit-exact), so it is not a meaningful link figure here. CFO is the consistent, real number.

| run | frames decoded | CFO (Hz) | SNR@4k (dB) | notes |
|---|---|---|---|---|
| qpsk f1 | **1/1** | +12.8 | n/a | single-frame regression |
| qpsk f2 | **2/2** | +14.6 | n/a | |
| qpsk f4 | **4/4** | +11.2 | n/a | |
| qpsk f8 | **8/8** | +9.9 | n/a | **gate row: ≥ 7/8 → PASS** |
| qpsk f16 | **16/16** | +11.8 | n/a | one acquisition holds 16 frames |
| bpsk f8 | **8/8** | +6.9 | n/a | |
| 8psk f8 | **8/8** | +8.5 | n/a | |
| 16qam f8 | **8/8** | +18.7 | n/a | |

Keep the `.iq` files — they are the evidence, and any failure can be re-analysed at home
(`--tune` by hand, different `n_taps`, etc.). ~0.5 GB for the full sweep at 192 k cf32
(454 MB as-run 2026-08-28; the earlier "~2.9 GB" estimate was wrong — the `--secs` column
sums to ~300 s × 192 k × 8 B).

## 7. Reading a failure

- **Nothing decodes, tone was fine** → level or sideband. Check `peak=` (clipping?), check the
  radio is on USB not LSB (`--lsb` on the decode if it genuinely is LSB), try `--tune 0` vs
  `--auto-tune` in case auto-tune locked to a spur.
- **Frame 1 decodes, later frames don't** → the interesting result. One acquisition is not
  holding through the key-down on a real chain — per-frame timing re-tracking is losing the
  clock offset. This is precisely what Stage 1 exists to catch; it is far cheaper to learn
  here than at 5 km. Bring the capture home before concluding anything.
- **Everything decodes except 16qam** → drive level. ALC compressing the larger constellation;
  drop `--amp` toward 0.5 and re-run that row.
- **Capture fails to start / crashes mid-run** → SDRplay API service latch-up. On this Mac it
  wedges after **~3–4 back-to-back captures**: `readStream err -1` warnings first, then
  `sdrplay_api_Fail` on the next `activateStream`, then a `ServiceNotResponding` abort
  mid-`ReleaseDevice()` that SIGABRTs the capture process. **A service restart is not enough** —
  the USB device stays stuck; only a **physical replug** clears it. And `--probe` does **not**
  confirm recovery — it opens/closes the device without streaming, so it passes while streaming
  still fails; use a short real capture (`--secs 2`) as the recovery check. Mitigations, none a
  full fix: run in `--session` mode (device opens once, one segment per stdin line over a FIFO —
  fewer open/close cycles); after a replug, take the first/longest capture immediately while the
  device is freshest. Observed 2026-08-28 across the Stage 1 sweep (three replugs).

## 8. Safety

- 50 % TX duty is built into the TX script (`_duty50`) — do not defeat it by looping externally
  without gaps; the TX-500 PA is keyed into a dummy load for the whole run.
- **Never `kill -9` a keyed station** — it latches PTT. Ctrl-C is safe: PTT-off runs on exit.
- The dummy load gets hot at the long rows (bpsk f8 is ~70 s of 50 % duty at 2 W — fine, but
  touch-check between runs).
