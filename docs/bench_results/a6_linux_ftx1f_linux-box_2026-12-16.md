# A6 on a real rig under Linux: the packaged station drives the FTX-1F on Ubuntu 24.04, and its PTT guard never ran, 2026-12-16

Dated record; not edited after the fact. Owner 06:2x: "FTX1F is on linux-box (ubuntu core i5, ssh available)", then
"go ahead, build it yourself, all allowed, 7300 up too". This is A6's Linux leg with a real rig. It is the FTX-1F on
Ubuntu 24.04, not the IC-7300 on 26.04 the morning runbook planned: the IC-7300 stayed on the Mac mini. Driver,
falsifiers and the minute-by-minute notes: `~/fractor-bench-data/2026-12-16_A6p/` (`f.zsh`, `leg.sh`, `k9.sh`,
`NOTES.md`). Falsifiers registered in the driver before any key-down (06:3x), amended in `NOTES.md` at 06:46 and 07:10
before the sessions they cover.

## Set-up (`RF-bench`)

- **linux-box:** Ubuntu 24.04.5, i5-8350U, the owner's Docker services running. Its distribution Hamlib is 4.5.5, which
  has no model 1051 at all. Hamlib 4.7.2 was built from the release tarball (sha256 `ae1fcf2d…`) into
  `~/opt/hamlib-4.7.2` with no sudo; `rigctl -l` lists 1051 as the FTX-1.
- **The station:** the amd64 package `bc0b2623` (sha256 `46b1f235…`, the one staged on x86-box), unpacked with
  `dpkg-deb -x` into `~/opt`, no sudo. The unpacked `usr/bin/fractor` is an absolute symlink to `/opt/fractor/fractor`,
  which on linux-box was an older installed package (`13a01367`); the binary was called by its unpacked path, whose
  `version` reads `bc0b2623`. Later `466088bc`, the same package built with the fixes below.
- **Config:** `~/a6/ftx1f.env` through `FRACTOR_ENV`, copied from the bench-b's: model 1051, 38400, the CP2105's first
  interface (`…if00-port0`, `/dev/ttyUSB0`), codec "USB Audio Device", JA, dummy load. `fractor doctor`: install OK.
- **Peer:** the IC-7300 on the Mac mini, clone `0e3e7356`, code-identical to `bc0b2623`.
- **Rigs:** 28.580 MHz PKTUSB into the dummy loads, no band change. At 06:32 the IC-7300 read 0.047 with preamp 1,
  the FTX-1F 0.5 with preamp 10, its supply 11.76 V. From s522: IC-7300 0.149 (about 15 W) and FTX-1F 1.0 (10 W), both
  measured clean at those powers before. Rigs off 07:19.

## Results

| check | outcome |
|---|---|
| L3: Hamlib 4.5.5 first on PATH | refused model 1051 before any rigctld launched, naming 4.5.5; but as a 24-line traceback with exit 1, saying 4.5.5 has another radio at 1051 (it has none). Both fixed (below) |
| s520, IC calls, 4 kB | **L1 fired.** The FTX-1F's drive ramp found no safe drive: 3.32 W at its top (0.320), the ALC still on its floor. The station refused to transmit, as designed. Cause: PipeWire's default sink volume 0.40 sets the codec's hardware mixer, Speaker Playback 14/37 = −23 dB. After `wpctl set-volume <sink> 1.0` (0 dB) the ramp calibrates at 0.045 at 5 W and 0.066 at 10 W; the bench-b calibrates the same rig at 0.150 |
| s521, IC calls, 4 kB | bit-exact 4096/4096 in 395 s, rung 7 only, 3 retransmits |
| s522, IC calls, 8 kB | bit-exact 8192/8192 in 369 s, rung 7 only, 0 retransmits |
| s523, FTX calls, 8 kB | bit-exact 8192/8192 in 150 s, data on coherent rung 10, 0 retransmits |
| s524, FTX calls, 8 kB, `466088bc` | bit-exact 8192/8192 in 157 s, rung 10, 0 retransmits; the guard ran all session |
| s525, FTX calls, `466088bc`, K9 | `kill -9` of the station 3.5–4.5 s into a 14.66 s data key-down. The guard logged the station gone 0.15 s later and confirmed `T 0` with `t -> '0'` 0.27 s after the kill, then stopped rigctld. Nothing was left running 10 s later, and CAT reads PTT 0. The IC-7300's window for that burst was a decode miss (the burst cut). **L4 holds** |

On s521–s524 every PTT release was confirmed, with PTT 0 on both rigs after each session. The two stations never keyed
at once, and both had 0 capture and output xruns and 0 tracebacks: **L1 and L2 hold**.

**The path.** At the same levels as bench M (2026-12-14), both directions read about 10 dB lower:

| direction | bench M | today |
|---|---|---|
| IC→FTX, CONNECT | +1.4 to +1.8 dB | −8.2 dB |
| FTX→IC, CONNECT_ACK | +13.1 to +13.3 dB | +1.9 dB |

Equal in both directions, so it is the coupling between the dummy loads, which moved with the FTX-1F, not linux-box's
capture. The power step (×3.2 at the IC-7300, ×2 at the FTX-1F) recovered 2–3 dB. Hence robust rung 7 IC→FTX and the
8 kB payloads, not the 20 kB of earlier benches. One FTX PTT read by the driver timed out at 06:38, after the s520
responder had exited with its release confirmed; it read 0 a minute later and never recurred. Unexplained.

## Three defects, fixed on `fix/a6-hamlib-refusal`

1. **The packaged app's PTT guard never ran (safety, every platform).** `HamlibRig` spawns
   `[sys.executable, "-m", "radio.ptt_guard", …]`. Frozen, `sys.executable` is the `fractor` binary, whose entry
   point had no `-m`: the guard's log read `fractor: unknown command '-m'` and the guard exited 2. Meanwhile the
   station printed `PTT guard: pid=…`. O1's protection against a hard kill was absent from every alpha package; the
   rig's TX timer was the only backstop. Fix `466088bc`:
   - the entry point runs `-m MODULE` as Python does;
   - the guard prints a ready line, and `HamlibRig` waits for it (bounded 10 s), dropping and naming a guard that exits
     first, so the station's "NOT running" line is true.

   Shown on the rig by s524 and s525 above.
2. **An old Hamlib's refusal was a traceback.** Now `HamlibTooOld` is caught at bring-up: one `*** REFUSED` line and
   exit 2, which the console shows as the station's reason. The wording reads "another radio or none".
3. **A ramp whose ALC never moves pointed at `--tx-peak`.** It now names the sound card's output volume (`789ca29d`).

Every new test fails on `main` and passes on the branch. Blast radius on `789ca29d`: 2857 passed, 1 failed. The
failure was the deployable's import-closure pin (69 → 70: `radio/ptt_guard.py` joined through `radio.hardware`),
moved deliberately (`82fcdab9`); reachability then 184 passed.

## What this leaves for A6

- **For an FTX-1/FTX-1F on Linux,** an operator builds Hamlib 4.7+, as here: neither Ubuntu LTS ships it. The README
  says so.
- **Every Linux operator sets the codec's output volume.** PipeWire's default (40% here, −23 dB on this C-Media codec)
  leaves the drive ramp short. The README says so, and the station now names it when the ramp fails.
- **Left:** the IC-7300 on Ubuntu 26.04's own Hamlib (x86-box, the cable move and a sudo install), and Gatekeeper's
  Open Anyway on a Mac (the owner's click). The bench-b was unreachable over ssh this morning.
