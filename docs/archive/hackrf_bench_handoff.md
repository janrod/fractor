# Bench handoff — two-HackRF radiated bring-up (read me first)

> **ARCHIVED / SUPERSEDED — do not follow as-is.** This describes a *planned* **2.4 GHz**,
> **two-Raspberry-Pi**, **shared-10-MHz-clock** setup that the actual bench abandoned. The real
> HackRF bench ran **915 MHz, free-running crystals, on Mac hosts** — see
> `docs/bench_results/ota_915_hackrf2hackrf_2026-08-22.md` and
> `docs/bench_results/hackrf_clock_sharing_investigation.md`. Kept for history only.

You are Claude Code running **locally on the operator's Mac** (via VS Code). Your Bash
runs on the Mac, and you can **SSH into the two Raspberry Pis**, each of which has one
HackRF One on USB. The prior work was done in a cloud session with no hardware access;
this handoff is so you pick up exactly where it left off. Everything is committed on
branch **`claude/work-session-zd503p`** (latest bench commit: the `HackRFRadio` backend).

The operator is **wiring the bench right now** and is deliberately cautious: the top
priority is **NO WAY OF FRYING THE HACKRFs.** The tooling is built to be safe by
construction. Your job is to drive it stage by stage, read the numbers, and diagnose —
**never skip ahead of a passing stage.**

---

## The setup

- **2 × Raspberry Pi 4**, each with **1 × HackRF One** on USB, on the same LAN as the Mac.
- **RF: through the air** — a whip on each HackRF ANT port, the two units **2 m apart**.
  There is **NO cable between the ANT ports.** This is what makes frying impossible.
- **Clock: one SMA cable** — `HackRF-2 CLKOUT → HackRF-1 CLKIN` (the only cable; carries
  the 10 MHz reference, not RF power).
- Full wiring diagram + physics: **`docs/archive/hackrf_radiated_bench.md`** — read it before
  driving anything.

### The one safety rule (non-negotiable)

**2.4 GHz, ≥ 2 m apart, every transmit starts at TX-VGA 0 with the +14 dB amp OFF
(`-a 0`).** At 2.4 GHz / 2 m the worst-case received level (even at full gain) is
−25 dBm — 25 dB below the HackRF's damage line, the same margin a 40 dB pad gives.
**Never** put a cable between the two ANT ports. **Never** pass `-a 1`. If anything reads
hot, **increase the distance** — it's free, instant margin.

---

## Step 0 — get access & confirm the checkout

**Ask the operator for the two Pis' SSH targets** (hostname or IP, and user), e.g.
`pi@pi1.local` and `pi@pi2.local`. Confirm you can reach both:

```bash
ssh pi@pi1.local 'hostname; lsusb | grep -i hackrf'
ssh pi@pi2.local 'hostname; lsusb | grep -i hackrf'
```

Each should list a "Great Scott Gadgets HackRF One". Decide a stable naming: **Pi-1 =
unit #1 (TX first, CLKIN)**, **Pi-2 = unit #2 (RX first, CLKOUT)** — matching the wiring.

On each Pi, make sure the repo and tools are present (do this once):

```bash
ssh pi@pi1.local '
  cd ~/fractor 2>/dev/null || git clone <REPO_URL> ~/fractor && cd ~/fractor
  git fetch origin claude/work-session-zd503p && git checkout claude/work-session-zd503p && git pull
  which hackrf_info hackrf_transfer || sudo apt-get install -y hackrf
  python3 -c "import numpy, scipy" || pip3 install numpy scipy
'
```

(Repeat for `pi2.local`. Get `<REPO_URL>` from the operator or `git remote -v` on the Mac.)
Sanity-check the DSP on the Mac (no hardware needed) so you know the code is sound:

```bash
python3 -m pytest radio/tests/test_hackrf.py radio/tests/test_hackrf_iq.py \
                  radio/tests/test_hackrf_radio.py -q
python3 scripts/run_hackrf_ota_validation.py --rate 6.0 --snr4k -14 -n 6   # expect FER 0
```

---

## The staged bench (drive these in order; each gates the next)

Run the runbook's own stage list live for the guarantee:
```bash
python3 scripts/run_hackrf_preflight.py --radiated 2450 2       # must print CLEARED
```

### T1 — enumerate  *(no RF yet)*
```bash
ssh pi@pi1.local 'hackrf_info'      # one board, note the serial (call it SER1)
ssh pi@pi2.local 'hackrf_info'      # note the serial (SER2); SER1 != SER2
```
PASS: both enumerate, distinct serials, firmware present.

### T2 — clock link
Have the operator connect the SMA cable **HackRF-2 CLKOUT → HackRF-1 CLKIN** (one
direction only). If the firmware has `hackrf_clock`, `ssh pi@pi1.local 'hackrf_clock -i'`
may show an external input; if not, skip — the shared clock is confirmed later by the
near-zero CFO. **Do not** also wire the reverse direction.

### T3 — tone link at MINIMUM gain  *(the first transmit)*
Generate the tone on the Mac and copy it to Pi-1; capture on Pi-2. **Start the RX capture
just before the TX** (they must overlap — the TX is a fixed-length file):

```bash
# on the Mac:
python3 scripts/run_hackrf_link_check.py --make-tone /tmp/tone.iq --rate 2000000 --seconds 3
scp /tmp/tone.iq pi@pi1.local:/tmp/tone.iq

# start RX on Pi-2 in the background, then TX on Pi-1 (overlap):
ssh pi@pi2.local 'hackrf_transfer -r /tmp/rx.iq -f 2450000000 -s 2000000 -l 8 -g 20 -a 0 -n 6000000' &
sleep 1
ssh pi@pi1.local 'hackrf_transfer -t /tmp/tone.iq -f 2450000000 -s 2000000 -x 0 -a 0'
wait

# pull the capture back and analyze on the Mac:
scp pi@pi2.local:/tmp/rx.iq /tmp/rx.iq
python3 scripts/run_hackrf_link_check.py --analyze /tmp/rx.iq --rate 2000000
```

PASS: `[ OK ] tone present and not clipping`, a clear peak near +50 kHz.
**STOP conditions:** `clipping=True` → you're already at TX-VGA 0, so **increase the
distance** (do not raise gain); no tone → check whips seated, band, and that TX actually
ran (overlap timing).

### T4 — gentle ramp
Repeat T3 raising Pi-1's TX-VGA in steps: `-x 0 → 8 → 16 → 24 …`, re-analyzing each
capture. Watch `peak dBFS` climb. **Stop the instant `clipping=True` and step back one.**
Record the highest clean TX-VGA. **Never** enable `-a 1`.

### T5 — reverse direction
Swap roles: TX on Pi-2, RX-capture on Pi-1. Same commands with the hosts swapped. PASS:
symmetric — both transmit, both receive.

### T6 — modem frame over the air
The DSP is already validated in the cloud (`run_hackrf_ota_validation.py`). On hardware,
the same `FloorOTALink` runs over `radio.hackrf.HackRFRadio`, one per Pi. The clean way to
drive two Pis is to run a small Python driver on each (TX side transmits a known frame; RX
side captures and decodes). If a two-node driver isn't wired yet, do the **file-based**
version first, mirroring T3: build the frame audio → `audio_to_iq` → transmit the `.iq` on
Pi-1, capture on Pi-2, pull it back, `iq_to_audio` → `FloorOTALink.receive`. Ask the cloud
session (me) to add the two-Pi live runner if you want the hands-off version — that's the
next queued build.

PASS: the frame decodes bit-exact; reported CFO ≈ 0 (shared clock).

---

## Reporting protocol

After each stage, report back to the operator (and note for the cloud session):
- **T1:** the two serials + firmware.
- **T3–T5:** the `run_hackrf_link_check.py` block verbatim (peak Hz, power/peak dBFS,
  clipping, tone SNR) and the highest clean TX-VGA from T4.
- **T6:** decoded? BER, CFO.
- **Any STOP condition hit** — say which stage and the exact numbers, and **do not
  proceed**. Increasing distance is always the safe first response to a hot reading.

Keep every captured `.iq` (they're the raw record — any run can be re-analyzed later).

## Guardrails (print these)

1. **2.4 GHz, ≥ 2 m, TX-VGA 0 to start, `-a 0` always.** Preflight must say CLEARED first.
2. **No cable between the ANT ports, ever.** Only the clock cable (CLKOUT → CLKIN, one way).
3. **Watch clipping every ramp step; stop and step back the instant it clips.**
4. **Never enable the +14 dB amp** on a 2 m bench.
5. **Hot reading → more distance first**, never more gain.

## What the cloud session is building next

- **Coarse-CFO stage** for the no-clock case (T8): free-running crystals are ~50–100 kHz
  apart at 2.4 GHz, past the ±60 Hz fine acquisition — a wide FFT search folds it in.
- **Two-Pi live runner** so an actual `ArqSession` runs over the air, hands-off.

Ping the cloud session (leave a note in this file or the commit) with the T1–T5 numbers so
the hardware reality feeds back into the sim.
