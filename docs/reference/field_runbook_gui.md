# Field runbook (GUI) — the human-driven two-station field day (Stages 2–3)

> **Superseded 2026-12-08 as an operating guide** (kept as the record of the August–September 2026 campaign). It
> predates the operator console, the app and frame v9: there is no session id to agree, no `--doppler` to declare, no
> `--pinned`, no QRM excision (deleted 2026-12-07). Run a station from the README's Quickstart and
> [`alpha_v0.1_spec.md`](alpha_v0.1_spec.md).

The pick-up-and-go operator sheet for [`field_campaign_v03.md`](field_campaign_v03.md) Stages 2–3,
run from the **GUI cockpit** (`scripts/gui/app.py`) — **this is the runbook the operator drives by
hand.** Its sibling [`field_runbook_scripted.md`](field_runbook_scripted.md) is the CLI path an
agent/operator drives from a shell (the bench gate, single-machine proofs, one station end,
analysis); use that to pre-flight on the bench, use this one on the two-station field day. The
bench sheet [`bench_runbook_stage1.md`](bench_runbook_stage1.md) covers Stage 1 (done); this one is
the first closed loop through two radios.

> **Honesty banner (read first).** Unlike the Stage 1 sheet, **nothing here has been run on a
> radio through the GUI yet** — the GUI keys the exact station CLI (call-shape parity, verified by
> `scripts/gui/tests/test_argv.py`), and that CLI is field-proven for single frames, but this
> GUI-driven two-station sequence is the *intended* protocol, to be verified and corrected on the
> first outing. Where a step and the code disagree, the code wins; then fix this sheet. The `why`
> for every gate lives in `field_campaign_v03.md`; this is the `do`.

The campaign is a two-operator job. **A = responder** (home end, IC-7300). **B = initiator**
(portable end, TX-500). Both run the GUI; A starts first every time.

---

## 0 — Before the trip (bench, once — the pre-air gate)

Do NOT drive to a field site to test code that has not passed the gate.

1. **Par suite green** — `python scripts/run_acceptance.py` → *ALL SECTIONS PASS*. This is the
   one command that says the deployable is worth a key-down.
2. **kill-9 PTT-safety bench test** — run `prd_hamlib_rig.md` §5 (kill -9 the station mid-key for
   CAT-via-rigctld, RTS-via-rigctld, raw `--ptt-rts`; read the rig PTT state each time).
   **Owner decision: this must pass before the first unattended daemon-path key-down.** Until it
   does, run the field day on `--ptt-rts` (raw serial, drops the line on process death).
3. Agree out-of-band (phone): **session-id** (same integer both ends), **callsign** (JA1CALL),
   **payload** (a ≥10 kB text — a short message tests nothing), and **who is A/B**.

---

## 1 — At each site: bring the station up (GUI → Setup tab)

Launch the cockpit: `python scripts/gui/app.py --port 7373` → the browser opens on the
**Operate** tab (Setup · Operate · Harness live in the header bar). The console is laid
out for a **1280x720** screen (ClockworkPi uConsole) and fits it with no page scroll —
full-screen the browser (F11) to get the whole 720 back from its address bar.

1. **Setup → Scan/discover** the rig. Confirm the model (A: IC-7300 = 3073; B: TX-500 = 2014).
2. Set the rig port and **baud** (IC-7300: **115200** only — 9600/19200/38400 are silent),
   `PTT type` (A: `rig`/CAT; B: `serial-rts` per the gate above), and **`set mode = PKTUSB`**
   (the load-bearing DATA-mode lesson — a voice-USB rig keys silence).
   **FTX-1F:** model **1051**, baud **38400**, 6 W maximum. The station runs its rigctld with
   `post_write_delay=0` by default (Hamlib's 50 ms per-command delay was most of its CAT latency;
   keyed soak 200/200 clean, 2026-09-14). Nothing to set by hand.
   **Every radio:** the station feed's `rigctld pid=…` line must read `readback_fresh=True`. If it
   reads `False`, PTT releases are unverified (reported ASSUMED); stop and fix Hamlib before keying.
   See `station_v0_03.md` → Radio control.
3. **Audio**: `auto` (signal-based resolve). On the IC-7300, macOS shows *two* "USB Audio CODEC"
   outputs and only the **second** reaches the radio — if `auto` picks wrong, pin the device by
   index (Setup → device).
4. Confirm the **preflight** line reads a real frequency + a DATA mode (the header chips show
   `rig:` state). If it warns VOICE mode, fix it (front panel or re-set PKTUSB).
5. **Spectrum survey** (Harness tab → the survey, or a 5 s HF+ capture): confirm **28.580 USB**
   floor-flat at *this* site before keying. Move to 28.600/28.540 if a birdie sits in-channel.

---

## 2 — Operate-tab settings (both ends, matched)

Fill the Operate tab, identically at both ends except role/message:

- **callsign** JA1CALL · **role** A=responder / B=initiator · **session id** (the agreed integer).
- A only: check **serve** (one launch per outing, multi-session).
- B only: paste the **≥10 kB payload** into message.
- **doppler = 0.1** (groundwave — omitting it silently caps the ladder at 2757 bps).
- **watts** and **distance m** for the log axis (`tag` per run, below).
- Leave **pinned / T/2 / no-chase / robust-establish** OFF for the baseline sweep (armed later).
- The ladder flown is the nine 48 kHz coherent rungs; the 4 kHz crawl family needs `--allow-cross-fs` and is not on the baseline sweep. The dry run also exercises the bring-up preflight gate and prints the PTT watchdog's bound.

Forensics are on by default — every session self-logs to `results/gui_sessions/`.

---

## 3 — Calibration (one key-up — decides the whole sweep)

1. B: **tag** = `s2-300m-cal`, **watts** = 4. A: Start (serve). B: **Start session**.
2. Watch **Monitor** (waterfall = the peer's bursts; constellation = decode quality).
3. Read the **reported SNR** in the feed / log. Then:
   - **> +25 dB** → 1 W will still top the ladder; add attenuation / detune / go longer *now*.
   - **+10…+25 dB** → the sweep will move the ladder; proceed.
   - **< +10 dB** → near the interesting region; consider a point above 4 W.

Do not skip this. One key-up is the difference between a campaign and an anecdote.

---

## 4 — The power sweep (Stage 2 core — the load-bearing comparison)

Four power points × two modes = 8 sessions. **Adaptive vs pinned at the same power is the only
measurement that shows rate adaptation is worth anything on air** — do not drop the pinned half.

For **watts ∈ {4, 3, 2, 1}**, then repeat with **pinned** checked:

1. B: set **watts** + **tag** (`s2-300m-4w`, … , `s2-300m-4w-pinned`, …).
2. A serving; B: **Start session**. Watch the Monitor; let it run to clean close.
3. `Stop` is not needed per session (the transfer closes itself); A keeps serving.
4. After each: read the row (`python scripts/analyze_field_campaign.py results/gui_sessions/*.jsonl`).

**Stage-2 gates:** clean close at every power point · rung tracks power monotonically ·
adaptive ≥ pinned goodput at ≥2 of 4 points · measured SNR falls ~6 dB across 4→1 W.

---

## 5 — New-feature validation (interleave with the sweep or as a Stage-3 pass)

Each is one deliberate run; read the log after. (QRM/excision is **not** here — it runs on the
HackRF bench with a controlled interferer, `field_campaign_v03.md` v0.4.)

| Run | Set up | Confirm | Falsifier |
|---|---|---|---|
| Callsign on wire | any session | A's log shows decoded peer callsign JA1CALL | empty → not on air |
| Forensics | force a missed reply (brief block) | an `.npy` RX-audio dump appears | none → inert |
| Honest exit | `Stop` B during CONNECT | B exits nonzero (feed `rc≠0`) | rc 0 → dishonest |
| CFO-wrap | offset B's dial ~±70 Hz | Monitor/feed shows the ±75 Hz warning | none near edge → inert |
| Robust establish | drop power / detune until the coherent CONNECT fails; check **robust-establish** both ends | the crawl CONNECT opens the link | still no link → sim-only |
| Acq-gate audit | set **acq-gate = 30** both ends (add `--acq-gate-audit 20` via CLI) | read audit counters after | gate erred → not default-ready |

---

## 6 — Teardown (every time)

- Stop via the GUI **Stop** button. It sends SIGINT — the signal the station's `_safe_off`
  handler answers by un-keying PTT, verifying the un-key and releasing the rig port — and then
  **waits out the station's whole teardown budget** before escalating once to SIGTERM. It
  **never** SIGKILLs a station that may be keyed: the handler SIGKILL removes is the only thing
  that can un-key the radio. Three outcomes appear in the feed: `clean` (exited on SIGINT — PTT
  released), `terminated` (exited on SIGTERM — teardown may not have finished, treat the radio's
  state as unknown), `unresponsive` (still running; no further signal was sent).
- While it waits, the feed prints the manual un-key commands — `rigctl -m 2 -r localhost:<port>
  T 0`, then the direct `rigctl -m <model> -r <device> T 0`, then the front panel. **Act on them
  during the wait, not after it.**
- The station's own exit code lands in the feed with what it means: `2` preflight refused (it
  never transmitted), `3` the PTT release could not be verified, `4` the PTT watchdog tripped and
  latched. **3 and 4 raise the red banner** — both are statements about the transmitter, not
  about the software.
- **Force-kill** is a separate, confirm-gated button and the only SIGKILL in the GUI. Press it
  **only after the radio is verified un-keyed by hand** — the station cannot run its teardown
  after a SIGKILL. It also SIGTERMs the announced rigctld, because the daemon is detached and an
  orphan holding the serial port blocks both your own `rigctl … T 0` and the next Start.
- **Never `kill -9` a keyed station** from a shell (it latches the rig PTT; on the daemon path
  the rigctld holds the line even harder — the raw `--ptt-rts` path is the only one that drops
  on process death).
- A: stop serving (Stop) at the end of the outing.

---

## Exit criterion (alpha)

Three consecutive outings where every session delivers, closes cleanly, and the cadence holds —
with **zero code changes between them**. Then Stage 4 (NVIS / the ionosphere), the only question
no groundwave path answers.

---

## Station notes (moved out of the console, 2026-12-06)

The console states what is set and what to do next; the reasons live here (owner 2026-12-06, the copy review:
the UI design-system PRD §2.8a on `main`).

- **CW identification.** The station identifies in CW every 600 s and at the end of each session. It cannot be
  turned off: an amateur station must identify, and data frames are not readable by ear.
- **Band plan.** The station keys only where the chosen plan allows data at its bandwidth. Outside Japan the licence
  class decides the bands. "Not set" applies the strictest of all five plans.
- **Antenna.** The station refuses to tune or key a band the declared antenna is not for. A rig's internal tuner
  hides a mismatch (its SWR reads 1.00 into the wrong antenna), so only the operator can state it; update it each
  time the antenna changes. A resonant full-size antenna (dipole, ground plane with radials, beam) reaches the fast
  coherent rates; a short loaded whip reached only the robust rungs on DX paths, 2.6–15 bps (`real-HF`, 2026-11-07).
  A robust-only contact on screen means a weak path at one end or the other.
- **Radios that have flown.** IC-7300: 115200 baud only (9600/19200/38400 are silent); macOS lists two "USB Audio
  CODEC" devices and only the second reaches the radio. FTX-1F: 6 W maximum; if 16-QAM will not decode, use AMP1 or
  IPO, not AMP2. TX-500: no data mode; the station notes it and carries on. A voice mode keys silence on most rigs.
- **No CAT.** With RTS or DTR keying and no CAT the dial cannot be read back, so the band plan cannot be checked
  before a PTT test: test into a dummy load. VOX keys on audio and the station cannot confirm the release.
- **Sound card on macOS.** A level of all zeros means the terminal or Python lacks microphone access (System
  Settings → Privacy), or the codec came back muted or at volume 0 after a reconnect. A split codec is entered as
  `IN,OUT`.
- **Drive.** The station sets its own drive: at the start it keys a short ramp, reads the rig's ALC over CAT and keys
  at the last clean step, which keeps the signal inside its bandwidth. Manual drive replaces the calibration: aim for
  the ALC just deflecting, not zero; ALC at zero on SSB means under-driven (on the bench it cost 3 dB of power all
  night). Set it into a dummy load, watching ALC and the power meter.
- **Self-test.** Runs the whole station (ladder, turn protocol, PTT logic) on a simulated loopback; nothing is keyed.
- **Session number and partner.** Both ends use the same session number. With a partner callsign only that station
  answers; empty calls whoever is listening on the frequency with that number. An attached file is sent instead of
  the text.
- **Pat.** Fractor runs as a TNC for Pat: Pat holds the mail and does the calling, the station keys the radio
  through the same checks. In Pat's config set `varahf`'s addr to `localhost:8300`, then connect peer to peer with
  `varahf:///THEIRCALL?p2p=true` (no `/` in the calls). Pat must dial as a callsign with a confirmed Winlink
  account; an unconfirmed one loops on Pat's activation prompt.
- **Options.** Each option starts at the station's default; only changed ones are sent, on the next Start. The ⓘ
  beside each holds the technical detail.
- **Session report.** It bundles the selected contact's station log, versions, the station settings and a doctor
  report; nothing else from the machine. A contact that delivered or received is named `fractor_session_worked_*`,
  any other `fractor_report_*`; attach either to a "Session report" issue (the tester protocol).
