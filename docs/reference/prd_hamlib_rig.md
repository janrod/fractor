# PRD — Hamlib rig abstraction: one wrapper for all major radios, held-open via rigctld

> **Update 2026-09-14 — two field findings, both now in `HamlibRig`** (operator notes:
> [`station_v0_03.md`](station_v0_03.md) → Radio control).
> - **The held-open daemon's PTT readback was a cache echo.** rigctld caches state for 500 ms and
>   stores what `set_ptt` wrote, so the verified release read back the daemon's own memory. A
>   `-vvvvv` trace proved it. `start()` now sends `\set_cache 0` (the `-C cache_timeout=0` option does
>   not work on 4.7.2), and CONFIRMED requires `ptt_readback_fresh`.
> - **Per-model rigctld `--set-conf` defaults** (`RIGCTLD_CONF_DEFAULTS`, station `--rig-conf`).
>   FTX-1 (1051) runs `post_write_delay=0`: 200/200 clean keyed cycles at 5 W, `T 1` 162 → 61 ms.

Status: **BUILT 2026-08-29 — owner go given ("full incl. rigctld"); (B) merges to the
*field* behind the §5 kill-9 bench test, still outstanding (no radio on the bench).** Gate A
(`HamlibRig` config surface + real set-freq/mode) and Gate B (rigctld transport) are
implemented in `radio/hardware.py` (`HamlibRig`), wired as the station default in
`station_v0_03.py`, exposed in `scripts/gui/`, and tested against Hamlib's dummy rig (model 1)
in `radio/tests/test_hamlib_rig.py`. The §3.2/§4 hard-kill analysis below was **corrected
during the build** (a persistent daemon holds the port, so it changes the RTS story — see the
bold note in §3.2). Prompted by the station-GUI work
(`scripts/gui/`): the GUI can already select any of Hamlib's 312 models, but the station
underneath exposes only a thin slice of Hamlib and drives PTT through two divergent code
paths. This PRD proposes (A) one `HamlibRig` that covers the full config surface — closing
the "all major Icom/Yaesu/Digirig radios" requirement — and (B) migrating rig I/O from
per-command `rigctl` to a held-open `rigctld`, which the design already names as the target
(`docs/design.md` §5.1: *"reuse the hamlib/rigctld path already proven in your shack"*).

**(A) is low-risk and delivers the stated requirement. (B) is safety-critical** — it
rewrites the T2/E1 PTT-off/serial-release logic that guarantees the transmitter cannot latch
keyed. The two are gated **separately** below so (A) need not wait on (B).

## 1. Problem

"Work with all major radios" is really three Hamlib parameters the station does not fully
expose, plus one config the incumbents' interfaces all need:

- **PTT type.** Today [`CatRig`](../../scripts/stations/station_v0_03.py) keys via CAT
  (`rigctl T`), while [`SerialPttRig`](../../scripts/stations/station_v0_03.py) keys RTS/DTR
  by opening the serial port itself with pyserial, *bypassing Hamlib*. The common Digirig
  config — **CAT freq/mode readback + hardware RTS PTT on one serial port** (FT-891, IC-705,
  most Digirig setups) — is expressible by neither: `CatRig` has readback but no hardware
  PTT, `SerialPttRig` has hardware PTT but no readback. Hamlib does this natively with
  `-P RTS -p <port>` (RTS is a modem line independent of the CAT data stream).
- **CI-V address** (`-c`). Icom-only; needed for any Icom not at its factory default or when
  two Icoms share a bus. 84 of the 312 models are Icom. Not exposed at all.
- **set_frequency / set_mode.** `CatRig.set_frequency` and `.set_mode` are **no-op stubs**,
  though [`RigctlRig`](../../radio/hardware.py) implements both and the IC-7300 caps report
  `Can set Frequency: Y` / `Can set Mode: Y`. The field campaign found mode-setting is
  load-bearing: an IC-7300 in voice USB keys silence — it must be in **PKTUSB/USB-D**
  (`field_campaign_v03.md` "Both radios in DATA mode … this is load-bearing", found the hard
  way 2026-08-28). The station *can't* set it, so it is front-panel procedure at both ends —
  an avoidable field failure.

And the cadence cost of the current transport:

- Every PTT/freq call spawns `rigctl`, which **re-opens the serial port** (~50–100 ms).
  Half-duplex burst keys twice per cycle (on, off) → ~100–200 ms/cycle of pure port-open
  against the WS2 ≤3 s cadence goal, and CI-V radios dislike constant re-opens. Every
  mainstream app (WSJT-X, fldigi, Pat, JS8Call) holds the port open via `rigctld`.

## 2. Baseline copied, improvement made

**Baseline (A):** Hamlib itself — the settled, four-decade answer for radio control across
312 models. We copy it exactly: no per-radio logic of our own, Hamlib dispatches by model id.
**Improvement (A):** none attempted, and that is correct per the engineering stance — where
a proven answer exists we copy it and move on. The only "improvement" is *exposure*: surface
`ptt_type`, `ptt_port`, `civaddr`, and real set-freq/mode so the operator reaches Hamlib's
existing capability instead of a hardcoded subset.

**Baseline (B):** the held-open-port pattern every HF app uses (rigctld / a persistent CAT
handle), already named as our target in `design.md` §5.1. **Improvement (B):** none on the
mechanism — the improvement we owe is *not regressing the safety property the incumbents'
GUI apps don't guarantee*: an unattended station that can never leave the transmitter keyed.
That is the whole risk surface and the whole design work below.

## 3. Design

### 3.1 The `HamlibRig` class (A)

One class replaces `CatRig` and the CAT half of the config, parameterized by what Hamlib
varies:

```
HamlibRig(model, port, baud=None, ptt_type="RIG", ptt_port=None, civaddr=None,
          set_mode_on_start=None)   # e.g. "PKTUSB" to enforce USB-D
```

- `ptt_type="RIG"` → CAT PTT (`T`), today's IC-7300 path, field-proven.
- `ptt_type="RTS"|"DTR"` → hardware PTT via Hamlib, **with CAT readback still live** — the
  Digirig gap closed. `ptt_port` defaults to `port` (Digirig one-port case).
- `ptt_type="CM108"` → the Digirig/sound-chip GPIO PTT, for setups that use it.
- `civaddr` passed as `-c` for Icom.
- `set_frequency`/`set_mode` become real (delegate to the same `F`/`M` verbs `RigctlRig`
  already uses). `set_mode_on_start` lets the station put the rig in PKTUSB at bring-up
  instead of relying on front-panel procedure.

`SerialPttRig` (raw pyserial RTS/DTR, no Hamlib) is **kept** as the escape hatch — the
TX-500's CAT was unreliable at first field bring-up while raw RTS keyed every run
(`station_v0_03.py:239`). `VoxRig` kept. So the rig-type selection becomes: HamlibRig
(CAT and/or Hamlib-hardware PTT) · SerialPttRig (raw-serial, no CAT) · VoxRig.

This much is coverage-complete for "all major radios" and needs no daemon.

### 3.2 The rigctld migration (B) — and the safety contract it must not break

**The invariant, stated first because it governs everything:** the transmitter must end up
un-keyed and the port released on *every* exit path — clean, SIGINT/SIGTERM, per-session in
`serve()`, session error, and hard death (`kill -9`, power loss). Today paths 1–4 are
guaranteed by `_safe_off` (PTT-off then serial close) wired to atexit + signal handlers
(T2/E1); path 5 **latches PTT** and the runbook rule is the mitigation: *"Never `kill -9` a
keyed station"* (`bench_runbook_stage1.md:200`, repeated in four docs).

Holding the port open in a daemon **changes this failure surface, and can make it worse**:

- **Orphaned daemon keying the TX.** If the station dies mid-key while a *separately-owned*
  rigctld survives, the daemon holds the port AND may hold PTT asserted, with no station left
  to drop it. This is strictly worse than today, where killing the station at least closes
  its own handle.
- **Daemon death mid-session.** If rigctld dies while the station lives, NET calls fail; the
  station must fail closed (treat PTT state as unknown, stop transmitting, surface the fault)
  rather than spin.

The design that preserves the invariant:

1. **The station owns rigctld as a child, in its own session.** Not a pre-existing shack
   daemon. **CORRECTED DURING BUILD — the original claim here was backwards.** It said
   `os.setsid`/process-group spawn means "any signal that kills the station reaps rigctld
   too". It means the opposite: `subprocess.Popen(..., start_new_session=True)`
   (`radio/hardware.py`, `HamlibRig.start`) gives the daemon its **own** session and process
   group, so **no signal sent to the station's group reaches it** — which is deliberate,
   because a terminal Ctrl-C must not race the station's own un-key. The daemon is therefore
   reaped **explicitly**, by pid, after PTT is down: `HamlibRig._kill_daemon` looks its pgid
   up and signals it, and the GUI SIGTERMs the announced pid after an operator-confirmed
   force-kill (`scripts/gui/procs.ProcRunner._kill_announced_daemon`). The cost of that
   choice is the orphan: a `kill -9` of the station leaves the daemon alive holding the port,
   which is why the station announces `rigctld pid=… tcp=…` on stdout and in the JSONL
   `start` record. A shared long-lived rigctld is still explicitly rejected for the
   unattended station (lifecycle would belong to the operator, reintroducing the orphan
   without the announcement that makes it recoverable).
2. **Ordering in `_safe_off`: PTT-off over NET, confirm, *then* stop the daemon.** Never
   stop rigctld while keyed. `_safe_off` gains a step; its contract (idempotent, never
   raises, releases the resource) is unchanged.
3. **CORRECTED DURING BUILD — a persistent daemon inverts the RTS safety story.** The
   original claim was "prefer Hamlib RTS PTT for unattended TX; the OS drops the line when the
   port closes." That is true only when the *station* holds the serial port. With rigctld, the
   **daemon** holds it, so a `kill -9` of the station leaves the daemon alive with RTS still
   asserted — RTS now latches on hard-kill just like CAT. The property "the keying line drops
   when the station process dies" belongs to the **raw-serial `SerialPttRig`** (pyserial
   handle owned by the station), *not* to `HamlibRig`-RTS. So the guidance is now: **for an
   unattended CAT-dead radio where hard-kill safety dominates, use `--ptt-rts` (raw serial),
   not `--ptt-type rts`.** For all daemon-backed modes the hard-kill backstop is the rig's own
   TX timeout (TOT) — a config-time procedure, documented in the runbook, not coded. This
   correction is mirrored in the `HamlibRig` docstring so code and PRD agree.
4. **A PTT watchdog is out of scope for v1** (a separate heartbeat process that drops PTT if
   the station stops pinging). Noted as the future hard-death fix; today's `kill -9` rule
   stands, and (3) narrows its blast radius to CAT-PTT radios only.

`serve()`'s per-session `cleanups` registry and the "never call `atexit._run_exitfuncs()`"
rule (T2) are untouched — the daemon handle is released through the *same* per-session
callback path the serial port is, so the fix's structure carries over intact.

## 4. Failure modes enumerated

| Mode | Today | Under this design |
|---|---|---|
| Clean exit / Ctrl-C mid-key | PTT-off runs (atexit+signal) | unchanged: PTT-off → daemon stop |
| `serve()` next session | port released via `cleanups` | daemon+port released via same `cleanups` |
| Session error | re-listen, port freed | re-listen; daemon reaped or reused (decide: reuse if alive) |
| `kill -9`, CAT via rigctld | **latches** (runbook rule) | **latches** — needs rig TOT; documented, not solved. The daemon is in its own session, so it is *not* reaped by the signal either: recover it by the announced pid (§3.2.1) |
| `kill -9`, RTS via rigctld | (was raw serial: dropped) | **latches** — daemon holds the port (corrected §3.2.3); use raw `--ptt-rts` if hard-kill safety matters |
| `kill -9`, raw-serial `--ptt-rts` | line drops on close | **line drops** — station owns the pyserial handle; the safe unattended choice for a CAT-dead radio |
| Daemon dies mid-session | n/a | station fails closed (PTT unknown → stop TX, surface) — tested |
| Two Icoms / non-default CI-V | unreachable | `civaddr` selects the rig |

## 5. Adversarial review — the measurements that would prove it wrong

Per discipline, name the measurement that falsifies each claim; a claim without one is a
hypothesis and does not merge.

- **Claim: rigctld does not regress the PTT-safety invariant.** *Test:* on the bench, for
  each PTT type (CAT-via-rigctld, RTS-via-rigctld), `kill -9` the station **mid-key** and
  read PTT state (`rigctl t` against the rig, or an SDR watching for carrier / the rig's TX
  indicator). Prediction: RTS drops when the process group dies; CAT latches (→ documented
  TOT requirement). Any RTS *latch* kills the "prefer RTS" claim. This is the go/no-go
  bench gate for (B).

  **Sharpened 2026-09-06 (P1), because half of it can be settled off-bench and half cannot.**
  What was measurable here: pyserial 3.5 contains no reference to HUPCL anywhere, the only
  cflag write in `_reconfigure_port` is `cflag |= (CLOCAL | CREAD)`, and on a pty HUPCL
  survives the open. So the worry that *pyserial clears HUPCL* is **unfounded** — and that is
  the whole of what a machine without a radio can settle. It does **not** follow that closing
  the port drops RTS. Four observations are required before the §5 verdict exists, and before
  1.17 (the GUI un-key probe) is buildable at all:
  1. For each of the three PTT wirings (CAT-via-rigctld, `-P RTS`-via-rigctld, raw
     `--ptt-rts`), `kill -9` the station **mid-key** and read the transmitter two ways that do
     not share a failure mode — `rigctl t` **and** an independent carrier observation (SDR, or
     the rig's TX lamp).
  2. For the probe's serial branch, open the port from a **fresh** process after the station
     is dead and record whether RTS/DTR were **already** low *before* that open. Reading them
     after the probe's own open is worthless: the open asserts lines on many drivers, which is
     why `SerialPttRig.__init__` does `self.ptt(False)`.
  3. `cflag & HUPCL` on the **real** device (`stty -f /dev/cu.… -a`, or `termios.tcgetattr`),
     before and after a pyserial open, **per adapter** used in the campaign. The pty result
     does not transfer, and it is the USB-serial driver — not termios — that decides whether
     **RTS** is deasserted (POSIX HUPCL is specified for DTR).
  4. The cadence ratio the next bullet asks for: `time.process_time`, thread-pinned, quoted as
     a ratio with its platform.

  Any RTS latch on the raw path kills the "prefer `--ptt-rts` for unattended" guidance that
  four docs now repeat.
- **Claim: the daemon actually buys cadence.** *Test:* per-command vs daemon PTT round-trip
  latency, measured `time.process_time`, thread-pinned, reported as a **ratio with the
  platform** (CLAUDE.md: timing is a ratio, never a budget). Prediction ~2× fewer port-opens
  per cycle. If the ratio is ~1 (OS caches the open), (B)'s justification evaporates and only
  (A) is worth shipping.
- **Claim: CAT+RTS-on-one-port works.** *Test:* on a Digirig+FT-891 (or the TX-500), confirm
  freq readback (`rigctl f`) and RTS PTT keying **simultaneously** through one `-r`/`-p`
  port. Falsified if enabling RTS PTT breaks readback.
- **Claim: (A) is coverage-complete.** *Test:* the GUI's `--dump-caps` probe across the
  Icom/Yaesu/Kenwood sample set shows set-freq/mode/PTT reachable; no major model needs a
  parameter the class can't express.
- **Regression guard:** the existing fuzz/soak (`run_turn_fuzz.py`) and the 3-consecutive-
  serve-session test (T2) stay green with the daemon-backed rig. The "unbudgeted teardown"
  fuzz property (`fuzz_findings_2026-08-29.md:258`) must not regress.

## 6. Acceptance

- **(A)** GUI + station drive an IC-7300 (CAT PTT) and a Digirig-class radio (CAT readback +
  RTS PTT, one port) from one `HamlibRig`; `set_mode_on_start="PKTUSB"` puts the IC-7300 in
  USB-D without front-panel intervention; CI-V field selects a non-default Icom. Model-flag
  cross-check (already in the GUI smoke) stays green.
- **(B)** the §5 kill-9 bench test passes with the predicted signatures and is written into
  the runbook; the cadence ratio is measured and recorded with its platform; fuzz + serve
  soak green.

## 7. Cost / what this forecloses

- `SerialPttRig` stays, so no capability is lost, but there are now **two** ways to key RTS
  (Hamlib `-P RTS` and raw pyserial). Document when to use which (raw = CAT-dead radios only).
- Spawning/owning a child daemon adds process-lifecycle code to the station — the exact area
  T2/E1 hardened. This is the risk; it is why (B) is gated and bench-gated on §5.
- `set_mode_on_start` writes to the rig at bring-up — a new side effect on the operator's
  radio; must be opt-in and logged.

## 8. Gate — owner go/no-go (sign here)

Two decisions, staged so the requirement ships without waiting on the risky part:

- [ ] **Gate A — `HamlibRig` config unification + real set-freq/mode.** Low risk, delivers
  "all major radios," no daemon. *Owner:* ______  *Verdict:* ______
- [ ] **Gate B — rigctld migration.** Proceed to *implementation behind the §5 bench test*,
  which is itself the merge gate: (B) does not merge unless the kill-9 signatures come back
  as predicted and the cadence ratio justifies it. *Owner:* ______  *Verdict:* ______

Owner scope note (2026-08-29): the operator has already chosen "full including rigctld
daemon" as the direction; this memo exists so the safety contract (§3.2) and the falsifying
bench test (§5) are recorded *before* the T2/E1 logic is touched — the discipline's whole
point after the turnaround revert.

### Gate C — P1 1.14 / 1.15 / 1.16, the PTT-release seams (built 2026-09-06, sign here)

Three defect fixes and one budget move. The first two restore existing intent and are
ungated under CLAUDE.md's exception; the design-touching halves are listed for veto.

- **1.14 — the watchdog releases out of band.** `PttWatchdog._run` shared
  `HamlibRig._sock` with a main thread blocked inside `_send`. Measured against a stub
  daemon: the replies rotated by one command in **11 of 20** trials (16/20 on the tighter
  stub now in `test_ptt_watchdog.py`), and the watchdog then returned **ASSUMED** — a
  CONFIRMED-class verdict that prints **no hazard banner** — on a rig answering `PTT: 1`. A
  false all-clear on the one path whose whole job is to un-key a transmitter nothing else can
  reach. Fixed with `HamlibRig._send_oob`/`ptt_off_oob`/`get_ptt_oob`, a private connection
  per command, copied from `_mode_list`'s own documented pattern; `release_ptt(...,
  out_of_band=True)`. The todo's own proposal (`_try_reconnect` before attempt 1) was
  **rejected**: `_reconnect` mutates `self._sock`, which moves the race one step later rather
  than closing it. *Design-touching half:* rigs with no OOB hooks (`MockRig`, `SerialPttRig`,
  `VoxRig`, `CatRig`) **fall back** to today's bounded hooks — documented, not silently
  equivalent; a serial TNC has no multi-client equivalent.
- **1.15 — `close()` un-keys a poisoned rig.** The guard was `if self._sock is not None`,
  which skipped the un-key on exactly the rig state most likely to be latched keyed (a
  timed-out command drops and poisons the socket). It is now a condition on whether an un-key
  is *possible* — the daemon — and `release_ptt` repairs a known-broken transport before its
  first attempt, so `close()`'s single attempt is a real one. *Design-touching half:* up to
  3.0 s added to the `__del__` and `start()`-failure paths that previously returned at once.
  Both are inside `RIG_CLOSE_BUDGET_S`; the alternative is a `__del__` that leaves a rig keyed.
- **1.16 — `TEARDOWN_BUDGET_S` 20.0 → 25.0.** The sum omitted `PttWatchdog.close()`'s join,
  which is not free with a trip in flight. Measured end to end against a mute daemon:
  **23.0 s against the 20.0 s budget**, so the station printed a false "teardown overran …
  PTT MAY STILL BE KEYED" and the GUI escalated to SIGTERM mid-teardown and reported
  `terminated` instead of `clean`. Now `WATCHDOG_JOIN_BUDGET_S = 5.0` is a named term of the
  sum, the watchdog's own release is bounded at `RIG_CLOSE_BUDGET_S`, and
  `scripts/gui/procs.SIGINT_GRACE_S` is 27.0. *Design-touching half, for veto:* **worst Stop
  before `unresponsive` goes 25 s → 30 s.** That worst case needs three things at once — a rig
  that will not un-key in 12 s, a trip in flight, **and** a station ignoring SIGINT — and
  during the wait the operator gets the hazard banner at ~12 s and the manual `rigctl … T 0`
  lines at the SIGTERM boundary.
- [ ] *Owner:* ______  *Verdict:* ______

### Gate D — P1 1.17 (GUI un-key probe): NOT BUILDABLE YET

§5's bench gate above is unsigned, and the four observations it now names have not been made
on any adapter. pyserial's behaviour settles only the *library* half; the driver half —
whether a real CP2102/CH340/FT232 deasserts **RTS**, not just DTR, on last close — cannot be
observed without a radio. Until then every branch of the probe would report "unknown +
manual recovery", which P0 already prints, so the cost of waiting is low.

- [ ] Blocked on §5 items (1)–(4), per adapter. *Owner:* ______  *Verdict:* ______

### Gate E — P1 1.18 (cumulative TX budget): RECOMMEND WON'T-BUILD

No duty-cycle requirement exists in this repo or in `prior_art_arq.md`. The only lifetime
protection named anywhere is the rig's own TOT, and it is deliberately operator procedure
(§3.2.3); `radio/hardware.py`'s `PttWatchdog` docstring already records the P0 decision that
the hazard is a *latched* transmitter, not lifetime duty cycle. A number invented here is a
hypothesis that silently stops an unattended station. To un-block, the owner must name one
of: a rig-plate rating **plus its averaging window**, a regulatory limit, or an explicit
operator policy. Absent one, `PttWatchdog.tx_total_s` stays telemetry.

- [ ] *Owner:* ______  *Verdict:* ______
