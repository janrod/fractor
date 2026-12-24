# Fractor v0.1-alpha — what it is, and what must be true first

> **Re-checked 2026-12-08** (the product is the per-OS app, owner 2026-12-07; the Pi; the drive path; attended
> operation; blockers 1 and 5 trimmed). Before: **2026-12-05** (the capability table; the blockers below were last brought to 2026-10-23, and what still
> stands between today and the alpha is the one list in [`../BACKLOG.md`](../BACKLOG.md), "Part 1 — the alpha"). Before: re-checked 2026-10-23 (the scope
> itself is unchanged except where marked). The product per workstream is in the seven product PRDs linked from
> [`../BACKLOG.md`](../BACKLOG.md). Current status: [`../ARCHITECTURE.md`](../ARCHITECTURE.md#release-readiness--v01-alpha).

Written 2026-09-21, the day the waveform first crossed the ionosphere. This
file is the **scope contract** for a first public alpha: what it does, what it
deliberately does not, and the short list of things that must be true before it
ships. Status lives in [`../ARCHITECTURE.md`](../ARCHITECTURE.md#release-readiness--v01-alpha); numbers in
[`../RESULTS.md`](../RESULTS.md); this is neither.

## Who it is for

Two licensed amateur operators, each with an SSB transceiver, a sound-card
interface (Digirig or equivalent) and CAT/PTT through Hamlib, on a **laptop or
desktop**, macOS or Linux (a Raspberry Pi 5 joins a later build). They want to move text or a small file over HF without
proprietary hardware, and they accept that this is research code. (Files: Send's Attach file in the console, or
`--message-file` and `--inbox` on the station's command line, [PRD](prd_file_send_2026-11-06.md); a 120 kB file was sent
from the console on the bench on 2026-12-06 (DECISIONS); Winlink attachments through Pat, 20 kB measured on the bench.)

It is explicitly **not** for: unattended stations, gateway/mailbox operation,
emergency traffic, or anyone who needs interoperability with existing networks.

Its purpose (owner 2026-11-22): other operators test it on air and so provide the on-air reference that the
bench and the simulators cannot. It ships per platform (owner 2026-12-07): `Fractor.app` for macOS and a `.deb` for
Debian, Ubuntu and 64-bit Raspberry Pi OS, both unsigned (the `.deb` installs on a Pi; a Pi as a station is not in this
alpha). Unattended gateway operation is a v1 stretch goal, not in this alpha.

## What v0.1-alpha does

The product is the app: the operator console (`scripts/gui/`) on one always-on station
(`scripts/stations/fractor_tnc.py` running `station_v0_03.py`, with its local API), frozen per platform
(`packaging/`). The command line stays underneath for scripts and the bench. The alpha is that station, its ladder and
its turn protocol, with honest documentation, not new capability.

| # | Capability | State today |
|---|---|---|
| 1 | Two-station half-duplex text/file transfer over SSB audio | **works** (`RF-bench`: the shipped defaults strong and deep both ways, bit-exact, 12 of 12 in the 2026-12-03 A/B, deep 3 kB delivered at -19 dB@4k on 2026-12-04/05; files through Pat) |
| 2 | 16-rung adaptive ladder (`rate_idx` 0–15, v5), **receiver-commanded** rate (PACTOR CS4/CS5 model) | **works**; wire report measured unbiased to ≤0.33 dB; the station measures Doppler itself since 2026-11-15 and keeps it across a rung switch since 2026-12-05 (no declared `--doppler` needed) |
| 3 | Burst-mode turn protocol: selective repeat, SACK, bounded teardown; stream sessions for a host | **works** in sim + bench |
| 4 | Frame v9 wire format (byte offsets, the turn layer, the receiver's command, the short CONNECT), specified in [`../PROTOCOL.md`](../PROTOCOL.md) and versioned on the wire | **works** on `RF-bench` (every bench session since 2026-11-29) |
| 5 | Hamlib CAT + PTT, sound-card I/O, split-codec support, the PTT guard | **works**, with earned gotchas documented; the guard runs in the packages since 2026-12-16 (it never started in a frozen app before; a `kill -9`ed station un-keyed in 0.27 s, `RF-bench`, [record](../bench_results/a6_linux_ftx1f_linux-box_2026-12-16.md)) |
| 6 | Station config in one file, `station.env` in the data directory (a clone's `.env` in a checkout), written by the console's Station tab | **works** (the app: `sim` and a local launch; [record](../bench_results/packaging_linux_2026-12-07.md)) |
| 7 | A reproducible acceptance run (`scripts/run_acceptance.py`) | **works** |
| 8 | **Band-plan safety interlock on every keying path** | **works** — inside the station, on the read-back dial (Blocker 1 closed) |
| 9 | Drive calibration once per band from the console (stored; an uncalibrated band keys at the safe peak 0.066 in limp mode, rungs 0 and 15 withheld and named on the console, `RF-bench` 2026-12-12; its links climb to coherent rungs by one-frame probes and it answers on the robust call's geometry, `stack-sim` 2026-12-13); the command line without a drive table ramps at start | **works** (`RF-bench`: both bench rigs within 2.8 kHz at −26 dB) |
| 10 | A VARA-compatible host interface (`fractor_tnc.py`) for Pat | **works** (`RF-bench`: Winlink P2P both ways, 20 kB, deep; Pat's redial fixed and flown 2026-12-01) |

## Explicit non-goals for v0.1

Stating these is half the point of an alpha spec; each is a thing a user would
otherwise assume.

* **No on-air interoperability.** Not with PACTOR, VARA, ARDOP or anything else;
  clean-sheet by design (`design.md` §4), two Fractor stations only. A Winlink client
  (Pat) drives Fractor through the host interface; the radio side stays Fractor's.
* **No Pi build yet, and no Windows.** A Raspberry Pi 5 (a CM5) decodes every rung inside real time (worst 0.55x) and
  holds a simulated session as the answering station (`stack-sim`); it joins a later alpha build (BACKLOG 8b). The Pi 4
  is deferred to a later experiment with the Rust kernels (owner 2026-11-22). The alpha states a measured desktop
  envelope or it does not ship.
* **The floor rungs are gone.** The v4 floor family (170–5187 s per frame) was deleted
  on 2026-10-11 and has no v5 index.
* **No unattended operation.** The open console answers calls while "Answer calls" is on (the default), so the
  operator stays at the station while it is open. The interlock is deliberately stricter than the law for this reason.
* **Compression is opportunistic**, not a guaranteed rate multiplier.
* **One-way ionospheric evidence only** (below). No claim that a *link* closes
  over the ionosphere.

## What the on-air work established, and what it did not

On 2026-09-21 twelve frames crossed a real ionospheric path and were recovered
bit-exact at up to 8294 km, and the ladder's `sim` SNR floors held to ~2 dB
([`../bench_results/first_ionospheric_decode_2026-09-21.md`](../bench_results/first_ionospheric_decode_2026-09-21.md)).

That is **one direction, one frame per key-down, no ARQ, no session**. It proves
the waveform and the floors. It does not prove the protocol. An alpha that
implied otherwise would be misleading, so the README says so in the same
sentence as the result.

## Station requirements — the part users will get wrong

The 2026-09-21 campaign is the first honest data on what antenna buys what, and
it is not flattering:

| station | result |
|---|---|
| IC-7300, **1.4 m 0.13 λ base-loaded whip**, 80 W, 20 m | **crawl rungs only** — 2.56–15.38 bps. Coherent rungs closed nowhere. *Superseded 2026-11-07: the same whip at 100 W reached the coherent rungs on the evening path to New Zealand (README, "What your station needs").* |
| what the coherent rungs need | **0…+16 dB SNR@4k**, against −9…−22 dB measured on that station |

A short loaded vertical is roughly 15–20 dB short of the coherent ladder on a DX
path, and its overhead null rules out NVIS for short paths regardless of band.
**The alpha must tell a user what to expect from their antenna**, or the first
report will be "it only does 2.56 bps and PACTOR does 5512".

Guidance the alpha should carry: a resonant full-size antenna (dipole, ground
plane with radials, or a beam) is what puts the coherent rungs in reach; a
mobile whip gets the crawl rungs and little else.

## Blockers — what must be true before v0.1-alpha ships

Ranked. Each is a yes/no, not a judgement call.

1. **Every keying path goes through `radio.band_plan.check_transmit`.** *Closed: inside the station, on the read-back
   dial, its refusal tested.* (The rule dates from the 14.300 incident: an alpha must not key an emergency frequency
   because an operator typed a wrong dial.)
2. **One two-way ARQ session over a real ionospheric path.** The make-or-break.
   Needs a second transmitting station — a KiwiSDR fan-out is receive-only and
   structurally cannot answer it. Until this exists the alpha ships with
   "ionospheric link: unproven" in the maturity section, which may be acceptable
   for an *alpha* but must be stated, not omitted.
3. **A stated real-time envelope.** *Closed: [`../RESULTS.md`](../RESULTS.md#the-real-time-envelope-alpha-blocker-3).* Measure the receiver on named desktop
   hardware and publish "X× real time at rung N". Without it a user cannot tell
   whether their machine will keep up, and the project's own rule is that a ratio
   is quoted with its platform.
4. **Antenna/link-budget guidance in the README**, per the section above. *Closed: "What your station needs".*
5. **No `known_dead` register row.** *Closed 2026-12-07: all seven deleted (T2), none left
   ([`../ARCHITECTURE.md`](../ARCHITECTURE.md)).* A `known_dead` row is a capability the deployable cannot reach.

## Everything else that is open

What is open is the one list in [`../BACKLOG.md`](../BACKLOG.md), "Part 1 — the alpha". Two items from the 2026-09-21 sweep
([`open_workstreams_2026-09-21.md`](open_workstreams_2026-09-21.md), a record) bore directly on this spec:

* *Closed 2026-10-18 (the PTT guard un-keys within 0.35 s).* **`prd_hamlib_rig.md` §5, the kill-9 bench test** — it tests
  that a hard-killed station does not latch PTT. That is a safety property, and it
  should not ship in an alpha untested. Treat it as a sixth blocker if the alpha is
  to be handed to anyone else.
* *Closed: 2648 Hz at 2000 Bd since 2026-09-21, and drive calibration keeps the PA inside it.* **The occupied-bandwidth margin** — 2798 Hz against the FCC's 2800 Hz is 2 Hz,
  and narrowing it means a lower symbol rate (a ladder-wide owner gate). An alpha
  aimed at US operators should decide this deliberately rather than by default.

## Acceptance — how we know the alpha is ready

* Blockers 1, 3, 4 and 5 closed; blocker 2 either closed **or** stated plainly in
  the README's maturity section.
* `scripts/run_acceptance.py` green, full suite green, and the reachability
  register has no unexplained `known_dead`.
* The app installed from its package (and a clone, for developers), its `station.env`, and a quickstart a tester can
  follow without reading the devlog.
* The README's headline table carries no claim whose evidence class is weaker
  than the claim's wording.
