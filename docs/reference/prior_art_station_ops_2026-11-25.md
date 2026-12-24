# Prior art: the station and operations layer — the incumbents as products, and what Fractor runs today (2026-11-25)

Status: research step for BACKLOG 4d (O-design; owner 2026-11-25: every layer designed before the alpha). Facts with
sources; no design is proposed. Inference is labelled a hypothesis; arithmetic from logged times is labelled as such.

Read for this step:
- ARDOP: `pflarue/ardop` `e27af04` (ardopcf): `src/common/ARDOPCommon.c`, `ARDOPC.c`, `ARQ.c`, `log.c`, `log_file.c`,
  `src/linux/ALSASound.c`; `docs/Commandline_options.md`, `docs/Host_Interface_Commands.md`, `docs/USAGE_linux.md`.
- Mercury: `Rhizomatica/mercury` `33efac4`: `main.c`, `common/mercury_cli.c`, `mercury.ini.example`, `README.md`
  ("Configuration File", "Logging and timing traces"), `data_interfaces/tcp_interfaces.c`, `modem/modem.c`,
  `datalink_arq/arq.c`. GPL-3: a design reference only.
- VARA HF: Modem Specification rev 2.0.0 (2018, §2.9, §3.3–3.6); "VARA Protocol Native TNC Commands" (EA5HVK,
  2022-02-13, the PDF shipped in the Pat-Vara module); one third-party copy of a `VARA.INI` (forum post, below).
- Pat: `la5nta/pat` v1.0.0 (`app/connect.go`, `cfg/config.go`) and its VARA driver `n8jja/Pat-Vara` v1.2.0
  (`vara/vara.go`, `vara/transport.go`, `vara/conn.go`), from the local Go module cache; the re-fly 6 Pat logs
  (`~/fractor-bench-data/2026-10-25_bench/refly6/J/`).
- fldigi: the W1HKJ help pages (ID configuration, rig control, command-line switches). WSJT-X: User Guide 2.7.0 and
  `mainwindow.cpp` (local copies, `scratchpad/dl_wsjtx/`).
- Fractor: branch `rx/frame-driven-step12` at `d2e46a1`; line numbers are this branch's. Bench logs of s305/s306
  (`~/fractor-bench-data/2026-11-25_bench/`, `RF-bench`, `970cb62`) and re-fly 6 (2026-10-25, `7b362ff`).

## Part A. The incumbents as products

### A.1 ARDOP (ardopcf, pflarue `e27af04`)

| aspect | fact | source |
|---|---|---|
| process | one process, one thread: a poll loop (`PollReceivedSamples`, `WebguiPoll`, `CheckTimers`, `TCPHostPoll`, `MainPoll`) with a 10 ms sleep | `ARDOPC.c:643–693` |
| options | 19 command-line options (`getopt_long` string `l:H:mc:p:g::k:u:G:hLRyzwTd:sA`) plus three positionals: host port, capture device, playback device | `ARDOPCommon.c:96–113`, `175`; `Commandline_options.md` §1 |
| run-time settings | about 50 host commands (`MYCALL`, `DRIVELEVEL`, `CWID`, `LEADER`, `TRAILER`, `EXTRADELAY`, `BUSYBLOCK`, `LOGLEVEL`, ...); `-H "<cmd>;<cmd>"` applies them at start-up, which replaced older CLI options | `Host_Interface_Commands.md` §"Use with --hostcommands", command list `:74–638` |
| configuration persistence | none in the program; the Linux guide has the operator write a bash script holding the command line | `USAGE_linux.md:112` |
| host interface | TCP command port 8515 (default), data port +1; listens on 0.0.0.0 by default; optional web GUI on its own port (`-G`, conventionally 8514) | HelpScreen in `ARDOPCommon.c`; `Host_Interface_Commands.md:24`; `Commandline_options.md` §5 |
| PTT | RTS on a serial port (`-p`), ARM GPIO (`-g`), CAT key/unkey hex strings (`-k`/`-u`) on a CAT port (`-c`); with no radio control it sends `PTT TRUE/FALSE` to the host, which keys | `Commandline_options.md` §3; `ALSASound.c:1907–1925` |
| CAT | no dial or mode control; only `RADIOHEX` raw bytes | `Commandline_options.md:56` |
| PTT safety | `KeyPTT(FALSE)` after every play (`ALSASound.c:1849`); SIGINT/SIGTERM/SIGHUP/SIGPIPE set `blnClosing` (`ALSASound.c:371`, `567–579`). No transmit watchdog found by grep | as cited |
| station ID | a 4FSK `IDFRAME` (callsign and grid) sent after 9 minutes without one while ISS or idle (aiming at 10), and on a session's END; CW ID optional, off by default (`wantCWID = FALSE`), keyed after the ID frame when on (`CWID TRUE` two-tone or `ONOFF`) | `ARQ.c:830–858`, `1786–1789`, `1548`, `1888`, `2284`; `ARDOPC.c:79`, `1571–1625`; `Host_Interface_Commands.md` CWID |
| before the first transmission | nothing automatic. Drive is the operator's: `DRIVELEVEL` 1–100 (linear), set against the rig's ALC; `TWOTONETEST` keys 5 s of two tones to set it | `USAGE_linux.md:220–234`; `Host_Interface_Commands.md` DRIVELEVEL, TWOTONETEST |
| start-up time | not stated | — |
| logs | `ARDOPDebug<port>_<YYYYMMDD>.log` and `ARDOPSession<port>_<YYYYMMDD>.log`, rolled daily, in `--logdir` or the start directory; `-m` console only; `-w`/`-T` WAV of RX/TX audio | `log.c:86`, `101`; `log_file.c:132–165`; `Commandline_options.md` §4–5 |

### A.2 Mercury (Rhizomatica `33efac4`)

| aspect | fact | source |
|---|---|---|
| process | one daemon, many threads: the logger worker, the ARQ event loop with command and payload bridges, modem TX and RX threads with RX workers, the TCP reactor and servers, a forced-exit unkey thread; `main` sleeps 500 ms servicing `radio_io` | `hermes_log.c:416`; `arq.c:1612–1621`; `modem.c:1207–1208`, `3181`, `3258–3259`; `tcp_interfaces.c:2746`, `2777`; `main.c:106–138`, `343` |
| options | 33 single-letter options (`hc:s:m:f:H:k:li:o:x:p:b:zvtrL:JP:R:U:A:C:SKWGQTVdF:`) and an INI file of 43 keys in 8 sections (`[main] [ptt] [audio] [arq] [channel] [tnc] [store] [hl2]`); the command line wins over the file | `mercury_cli.c:130`; `mercury.ini.example:1–6`, sections at `11`, `110`, `156`, `186`, `255`, `315`, `331`, `346` |
| configuration persistence | `-C <file>`, else `./mercury.ini`, `$XDG_CONFIG_HOME/mercury/mercury.ini`, `/etc/mercury/mercury.ini`; a file that cannot be read in full stops the modem before it starts ("could open the wrong sound device or key the wrong radio") | README "Configuration File"; `mercury_cli.c:101` |
| GUI | optional WebSocket UI server (`-G`, port 10000) for mercury-qt; a Fyne GUI build | `mercury_cli.c` usage; README "Graphical Interfaces" |
| host interface | VARA-compatible TCP, control 8300 and data 8301 (`-p`); `IAMALIVE` every `keepalive_s` (60), `BUFFER` every `buffer_report_ms` (1000); answers `VERSION` as `VERSION VARA HF v4.9.0`, because Pat waits with no timeout for a line starting `VERSION` | `mercury.ini.example:315–325`; `tcp_interfaces.c:975–993` |
| PTT | `none`, `hamlib`, `serial` (RTS, DTR or both, invertible), `cm108` GPIO, `hermes_shm`; RTS and DTR held low on a CAT port because "many rigs ... transmit for as long as the port is open"; `-Q` keys the backend for one second and exits (a PTT test) | `mercury.ini.example:110–155`; `mercury_cli.c` usage |
| PTT safety | a second signal more than 1 s after the first goes through a thread that unkeys before `_exit`, bounded by a 10 s `alarm`; a 10 s shutdown watchdog; `TUNE` (VARA's syntax) has a 60 s hard unkey deadline; `max_keydown_s` caps each key-down (default the protocol's 30 s round) | `main.c:67–138`, `357`; `modem.c:205–224`; `mercury.ini.example:242–253` |
| station ID | none: "Mercury keys no CW ID and no periodic ID: only a CALL or CQ carries the sender's callsign, so identifying the station is up to the operator or the host"; `CWID ON` is accepted and logged | `tcp_interfaces.c:1020–1038` |
| before the first transmission | nothing automatic found; `TUNE` is host- or operator-triggered | `modem.c:205–224` |
| start-up time | not stated | — |
| logs | console at INFO, `-v` DEBUG, `-d` TRACE; `-L <file>` (TIMING and above), `-J` JSONL; capped at `log_max_mb` (20) with one rollover file; `log_utc` | README "Logging and timing traces" |

### A.3 VARA HF (closed source; only published documents read)

| aspect | fact | source |
|---|---|---|
| PTT | three methods: CAT command, COM (RTS or DTR), VOX; timing tolerates up to 100 ms of PTT delay | spec rev 2.0.0 §2.9, §3.5 |
| audio | any 16-bit sound card supporting 48 kHz | §3.3 |
| host interface | TCP, command 8300 and data 8301 by default; verbs `CONNECT`, `LISTEN ON/OFF`, `MYCALL` (up to 5 calls), `DISCONNECT` ("once the TX buffer is empty"), `ABORT`, `COMPRESSION`, `BW500/2300/2750`, `CHAT`, `CQFRAME`, `WINLINK SESSION` (4.0 s retry cycle), `P2P SESSION` (4.6 s); VARA → host: `CONNECTED`, `DISCONNECTED`, `PTT ON/OFF`, `BUFFER`, `PENDING`, `CANCELPENDING`, `BUSY ON/OFF`, `REGISTERED`, `IAMALIVE` every 60 s, `MISSING SOUNDCARD` | Native TNC Commands PDF (2022-02-13) |
| configuration | a GUI with a `VARA.INI` behind it. One third-party copy shows `[Soundcard]` (device names, `ALC Drive Level`), `[PTT]` (`Rig`, `PTTPort`, `CATPort`, `Baud`, `RTS`, `DTR`, `Via`), `[Setup]` (`CW ID`, `TCP Command Port=8300`, `Retries=15`, `Enable KISS`) | https://forum.digirig.net/t/digirig-mobile-ft857d-cat-via-mic-input-doesnt-work-on-vara-hf/5321 (third-party, version unknown) |
| station ID | a `CW ID` setting exists in `VARA.INI` (above); whether it is forced for some calls was seen only in a search summary of a third-party guide, unverified | as above |
| before the first transmission, start-up time, logs, process structure | unread | — |

### A.4 Pat and Winlink Express: what the host expects of a TNC

| expectation | fact | source |
|---|---|---|
| start-up commands | on connecting both ports Pat sends `PUBLIC ON`, `CWID ON` (VARA HF only), `COMPRESSION TEXT`, `MYCALL`, `LISTEN OFF`, then `VERSION` and waits for a `VERSION` or `WRONG` line | Pat-Vara `vara.go:107–145`, `359–370`; re-fly 6 `J/connect.log` |
| before each call | `BW<n>`, then `P2P SESSION` or `WINLINK SESSION`, then a wait while the modem reports `BUSY ON` (through Pat's busy callback), then `CONNECT <mycall> <target>` | `transport.go:24–69`, `166` |
| connect timeout | none in the dial path: Pat's context is `WithCancel` and Pat-Vara blocks until `CONNECTED` or `DISCONNECTED`; a `DISCONNECTED` while connecting is reported as the error text "connect timeout" | Pat `app/connect.go:162`, `196`; Pat-Vara `transport.go:72–104` |
| liveness | Pat closes the modem after 2 minutes without a command-port line (it relies on `IAMALIVE` every 60 s) | `vara.go:245–247` |
| disconnect and flush | Pat waits 60 s for `DISCONNECTED` after `DISCONNECT`, then aborts; a write or flush fails after 1 minute without a `BUFFER` change | `conn.go:40–60`, `124`, `201–224`; `vara.go:192` |
| PTT | when `ptt_ctrl` is set Pat keys its own Hamlib rig on the modem's `PTT ON/OFF` lines; otherwise the modem keys | `vara.go:273–276`, `322`; `app/connect.go:403–408` |
| configuration | Pat's JSON config: `varahf.addr` (default `localhost:8300`), `bandwidth` (default 2300), `rig`, `ptt_ctrl` | `cfg/config.go:231–243`, `429–432` |
| Winlink Express | unread (Mercury's comments record that it sends a `DISCONNECT` 300 s after each write while the modem still sends, `mercury.ini.example:326–330`) | — |

The re-fly 6 logs show what ended that call (`RF-bench`, 2026-10-25, `7b362ff`). Pat sent `CONNECT` at 08:52:36.55.
It received `DISCONNECTED` from the Fractor TNC at 08:55:13.15 and printed "Unable to establish connection to remote:
connect timeout" (`J/connect.log:26–28`). The FTX-1F station's last record is a `ptt_release` at t = 143.4 s, about
08:55:11, with no `session` record (`ftx.jsonl`); the record says the owner paused the run after 2.7 min. So the
157 s that BACKLOG 3f and `connect_reprice_2026-10-25.md` call "Pat's connect timeout" was a `DISCONNECTED` from our
own TNC, not a Pat timer (Pat v1.0.0 has none in the source read). Hypothesis: the stop of the station produced it,
through `RadioEngine.run_forever`'s `finally` (`fractor_tnc.py:280–282`).

### A.5 fldigi and WSJT-X as station software

| aspect | fldigi | WSJT-X 2.7 |
|---|---|---|
| options and where | GUI configuration; about 35 command-line switches, `--config-dir` (default `~/.fldigi/`) | GUI Settings tabs; settings in `WSJT-X.ini` (`~/Library/Preferences/`, `~/.config/`, `%LOCALAPPDATA%\WSJT-X\`), one file per `--rig-name` instance; named Configurations switchable at run time |
| PTT methods | CAT (RigCAT or Hamlib), serial RTS/DTR, parallel port, μH Router, a 1000 Hz audio tone on the right channel, Raspberry Pi GPIO, C-Media GPIO, none (VOX) | VOX, CAT, DTR, RTS; "Test CAT" and "Test PTT" buttons before use |
| rig control | flrig over XML-RPC, RigCAT XML files (`~/.fldigi/rigs`), Hamlib; an XML-RPC server always runs | Hamlib, or a proxy (DX Lab Commander, flrig, HRD, Hamlib NET) |
| station ID | optional: RSID at start and/or end, video text preamble, a CW postamble with the callsign | CW ID optional and never in FT8/FT4 (`mainwindow.cpp:4554`) |
| TX safety | not read | a Tx watchdog that stops transmitting after N minutes without operator activity, not a PTT-hang guard (`mainwindow.cpp:1158–1162`; guide `:4762–4765`) |
| before the first transmission | nothing automatic read | the Tune button keys an unmodulated carrier for drive and ATU setup, operator-triggered; a per-band "Tune" option (guide `:2058–2074`, `:4155–4159`) |
| sources | https://www.w1hkj.org/FldigiHelp/id_configuration_page.html, `.../rig_config_page.html`, `.../command_line_switches_page.html` | `guide.txt:1440–1509`, `:5732–5812`; `mainwindow.cpp` as cited |

### A.6 What the incumbents share (read across A.1–A.5)

- The modem is a long-running daemon: started once, it holds the sound card and the radio across sessions (ARDOP's
  loop, Mercury's engine, VARA's application); a host connects to it over TCP.
- Drive level is set by the operator against the rig's ALC, with a tone or tune aid (ARDOP `TWOTONETEST`, Mercury and
  VARA `TUNE`, WSJT-X Tune). None read keys a calibration automatically.
- Station identification is the modem's in ARDOP (a frame, CW optional) and the operator's or host's in Mercury; CW ID
  is an option in every product that has one.
- Configuration lives in one place per product: Mercury an INI with CLI override, VARA a GUI over `VARA.INI`, WSJT-X
  and fldigi their settings files, ARDOP the command line plus `-H`.
- The modem reports `PTT` and `BUSY` to the host (ARDOP, VARA, Mercury), and Pat can key from `PTT ON`.

## Part B. Fractor today

### B.1 The options

`station_v0_03.py` has 67 `add_argument` calls in one flat parser (`2715–3105`), no argument groups; the flag
audit's split into operator and expert help (`prd_flag_audit_2026-10-21.md` §3 item 4) is not in the parser. `.env`
(`radio/station_env.py`, loaded first at `2711`) supplies 10 station keys (`.env.example`): precedence flag > real
environment > file, the file never overwriting (`station_env.py:10–16`, `77–94`).

| group | options (default) | who sets them |
|---|---|---|
| radio and CAT (6) | `--rig-model` (.env, else 3073), `--rig-port` (.env, else a bench path), `--rig-baud`, `--rig-conf`, `--civaddr`, `--set-mode` | operator; .env for model, port, baud |
| audio (2) | `--audio-device` (.env), `--auto-audio` | operator |
| PTT and safety (10) | `--vox`, `--ptt-type rig`, `--ptt-port` (.env), `--ptt-rts`, `--ptt-dtr`, `--jurisdiction` (.env), `--licence-class` (.env), `--allow-voice-mode`, `--no-preflight`, `--lbt` (on) | operator; `--lbt` a default never changed on the bench |
| drive (3) | `--calibrate-drive` (on), `--tx-peak`, `--top-rung` (off) | operator; `--no-calibrate-drive` a bench override (`leg.sh:18`) |
| identification (1) | `--callsign` (.env, N0CALL refused); no flag for the CW ID or its 600 s interval, by design (`1589–1592`) | operator |
| session and payload (8) | `--role`, `--message`, `--message-file`, `--inbox` (.env), `--session-id` (random), `--target`, `--serve`, `--max-keydowns 40` | operator; the TNC overrides several (B.4) |
| rate, protocol, receiver (25) | `--t2`, `--taps`, `--known-bits crawl`, `--ceiling-upshift 5`, `--no-progress-s`, `--fade-hold-s`, `--detected-ack`, `--scheduled-end`, `--robust-dd-retry`, `--robust-establish`, `--allow-cross-fs`, `--doppler`, `--max-burst 16`, `--expected-end-decode`, `--reply-sized-search`, `--anchor-slot-cap 2`, `--declare-turnaround`, `--turnaround-state`, `--turnaround`, `--listen-guard`, `--continuous-rx`, `--final-decode-budget` (off), `--shape-decode` (dack), `--crawl-detector`, `--crawl-detector-scope all` | defaults that never change in the latest bench driver, which passes only `--role`, `--message-file`, `--log`, `--session-id`, `--turnaround-state` (`2026-11-25_bench/leg.sh`, `fd_bench_W4.zsh`); `--final-decode-budget` is an A/B awaiting falsifiers |
| research switches, default off (5) | `--acq-gate`, `--acq-gate-audit`, `--whiten`, `--whiten-fallback`, `--whiten-fallback-trigger` | A/B arms; the main-line GUI still offers `--acq-gate` (`scripts/gui/app.py:127`) |
| logging and instruments (7) | `--log` (auto path), `--no-log`, `--tag`, `--watts`, `--distance-m`, `--dry-run`, `--dry-run-snr 8` | operator and campaigns |

Environment switches outside the parser. Station keys read through `.env`: `FRACTOR_CALLSIGN`, `_RIG_MODEL`,
`_RIG_PORT`, `_RIG_BAUD`, `_PTT_PORT`, `_AUDIO_DEVICE`, `_JURISDICTION`, `_LICENCE_CLASS`, `_INBOX`, and
`FRACTOR_ANTENNA_BAND`, which has no flag and is read only from the environment (`radio/antenna.py:41`, `64–67`).
Research and A/B arms read in the deployable's import graph: `FRACTOR_FINAL_DECODE_BUDGET`, `_SHAPE_DECODE`,
`_SCHEDULED_END`, `_MIRROR_CEILING` (`arq/streaming_rx.py:277`, `995`, `1022`), `_DACK_BEFORE_SWEEP`, `_NO_BURST_STOP`
(`arq/link.py:173`, `226`), `_EQ_DENSE`, `_EQ_LOOP` (`modem/turbo_eq_fs.py:39–41`), `_TRACK_LOOP`
(`modem/otalink.py:76`), `_DIRECT_CONV` (`modem/passband.py:65`), `_BP_LEGACY` (`fec/bp_decoder.py:82`),
`_WIRE_STRICT` (`fec/wire_rng.py:107`). Instrument dumps: `FRACTOR_DUMP_ALL_RX` (`station:218`, `689`),
`FRACTOR_RAMP_LBT_DUMP` (`1763`).

Reachable only from tests or hand-built namespaces:
- the blocking-record receive path (`2599–2626`): `--legacy-rx` was deleted 2026-10-21, and the path runs only when
  the audio device has no `streaming_capture` (`2373–2379`), which the test mocks are;
- `idle_close_s` (`station:1104`, `arq/turn.py:565–575`): no flag and no TNC field sets it, only
  `arq/tests/test_stream_session.py:126`; the TNC's docstring promises a session that "idles out" (`fractor_tnc.py:12–14`);
- `MockRig`/`MockAudio` (`radio/hardware.py:1741`, `1797`) and `--dry-run`'s mock loopback (`dry_run`, `1144`).

### B.2 Run loops: who owns what

Processes per session: the station's Python process, a `rigctld` it spawns in its own session (`hardware.py:774–790`),
and a PTT guard (`python -m radio.ptt_guard`, also its own session, polling every 0.2 s; `hardware.py:1216–1232`,
`ptt_guard.py:1–15`). Threads in the station: the main thread runs the whole loop; PortAudio's callback fills the
streaming ring (`radio/streaming.py:365–484`); the PTT watchdog thread (`hardware.py:1703`); a capture-close thread at
teardown (`station:2383–2391`).

| role | owner | where |
|---|---|---|
| audio device | `SoundDeviceAudio`, resolved per session (`pick_audio`) | `2048`; `1449` |
| receive loop | `RxTurn.receive_streaming` on one persistent ring capture per session, opened after calibration | `2348–2394`, `2586–2598` |
| transmit path | `link.transmit` → CW ID prepended when due → drive scaling → `run_transaction` (PTT on, play, verified release in `finally`, fail closed on an unverified release) | `2470–2575`; `hardware.py:2083–2136` |
| PTT watchdog | `PttWatchdog` wrapping the rig, bound `1.5 × max(max_burst_s, worst frame) + ID + 5 s`, tightened per key-down by `expect_key`, un-keying out of band on its own rigctld connection, latching | `2101–2120`, `2564`; `hardware.py:1543–1720` |
| PTT guard | the guard process: station dead and rigctld alive → `T 0`, read back, SIGTERM rigctld | `hardware.py:1222–1232`; `prd_ptt_guard_2026-10-18.md` §3 |
| teardown | `_safe_off` once per session inside `TEARDOWN_BUDGET_S` (25 s): `release_ptt`, watchdog close, rig close; on atexit, SIGTERM, SIGINT (non-re-entrant) | `2122–2195`; `hardware.py:94–98` |
| service loop | `serve()` re-runs `live()` forever; exit 3 (PTT unverified) and 4 (watchdog latched) stop it, exit 2 waits 15 s, other faults 2 s | `1918–1993`; exit codes `77–81` |

What runs before the first key-down, in order, inside `live()`:

1. Callsign refusal (`2014–2023`; also in `main`, `3167–3176`).
2. `build(args)`: the ladder link, the LBT detector and its console notice, `TurnConfig`, `TurnSession` (`2025`, `951–1133`).
3. The session log opens (`2040–2047`); audio device resolved (`2048`).
4. Rig: `rigctld` spawned, cache disabled, PTT guard started, optional `--set-mode` (`2054–2071`; `hardware.py:774–820`).
5. Watchdog armed, teardown and signal handlers installed, banner and `start` record (`2101–2205`).
6. Antenna interlock on the read-back dial (`2207–2237`); preflight and band plan (`2239–2279`).
7. Drive calibration (default on, both roles): ramp listen-before-talk (a 6 s blocking record, re-listened up to
   180 s; `1740–1777`), a CW ID (`2307`), the ALC ramp of anchor-rung bursts (`2310–2321`), refusal if no drive qualifies.
8. Streaming capture opened (`2367–2381`); optional `t_symiter` calibration under `--final-decode-budget` (`2399–2408`).

Measured on the latest bench (`RF-bench`, 2026-11-25, s305/s306, `970cb62`, both roles, times from the session log's
clock): ramp listen 6.3–6.7 s, CW ID 5.585 s, ramp 11.2 s on the IC-7300 (3 readings, R3 uncapped) and 27.2 s on the
FTX-1F (7 readings, capped 0.150); first key-down at t = 24.1–24.6 s (IC-7300) and 41.2 s (FTX-1F). Steps 1–2 precede
the log's clock: on re-fly 6 (`7b362ff`, TNC) the log opened 10–11 s after Pat's `CONNECT` (arithmetic from
`J/connect.log` and `ftx.jsonl`), so that CONNECT keyed about 52 s after the host asked. Which of parse, ladder build
or rig start dominates the 10–11 s is not measured.

### B.3 The interlocks and where each is enforced

| interlock | enforced at | excused by | note |
|---|---|---|---|
| callsign (no ID, no key) | `main` `3167–3176`; `live` `2014–2023`; `StationId` raises (`1615–1619`) | `--dry-run` only | interval fixed at 600 s, `radio/station_id.py:46` |
| antenna declaration | `live` `2207–2237`: unset refuses; a rig that cannot report its dial refuses unless `dummy` | nothing | `FRACTOR_ANTENNA_BAND` env only; one check per session ("never retunes mid-session", `2211`) |
| band plan and jurisdiction (`check_transmit`) | data: `_preflight_block` (`1855–1886`) from the preflight (`2251–2260`), on the read-back dial, with the ID's own width; ID key-downs: `_key_closing_id` re-reads the dial (`1819–1834`) | see the first conflict in B.6 | undeclared jurisdiction = all five plans (`3124–3127`; `band_plan.py:172–176`) |
| preflight (CAT dead, no frequency, already keyed, voice mode) | `2239–2279` | `--allow-voice-mode` (mode), `--no-preflight` (all) | fails closed |
| drive | `2290–2330`: no ALC meter or no qualifying drive refuses | `--tx-peak`, `--no-calibrate-drive` | |
| listen-before-talk | CONNECT and its retries (`arq/turn.py`), the ramp (`1747–1777`) | `--no-lbt` | fails open |
| PTT release | `run_transaction` (`hardware.py:2083–2136`), watchdog, guard, teardown (B.2) | none | serve stops on exit 3/4 |

### B.4 The TNC wrapper

`scripts/stations/fractor_tnc.py` (562 lines) is one process: four daemon threads (command port, data port, a 60 s
`IAMALIVE` heartbeat, a 15 s `BUFFER` refresh; `320–337`) and the sessions on the main thread, because `live()`
installs signal handlers (`202–209`, `260–287`). Each `CONNECT` or re-armed `LISTEN` queues a job; each job re-runs the
station's `main()` on its private module copy with `live` stubbed out to capture the parsed args (`225–237`), then
sets `--role`, `--callsign`, `target`, `message=""`, `max_keydowns = 10**9` and the stream host (`239–250`), and calls
`live()`: rig spawn, preflight and calibration on every session. Defaults: binds 127.0.0.1:8300/8301 (`529–533`);
`PTT` is refused (`489–490`); VARA's settings verbs, `CWID` included, answer `OK` and change nothing (`49–50`, `491–492`);
`VERSION` answers `VERSION FRACTOR-TNC 0.2 ...` (`45`, `438–441`). Besides `IAMALIVE` and command replies it sends only
`CONNECTED`, `DISCONNECTED` and `BUFFER`: no `PTT`, `BUSY` or `PENDING`. A failed or stopped session reports
`DISCONNECTED` to a connecting host (`356–363`, `280–282`). `radio/tnc.py` is not part of it: it is a WAV and loopback
wrapper over `OTALink` with the sim channels (`radio/tnc.py:1–27`), imported by sims and tests
(`scripts/run_acceptance.py:69`, `scripts/run_two_station_sim.py:97`).

### B.5 Where Fractor departs from every incumbent

| departure | incumbents | repo evidence |
|---|---|---|
| a transmitted calibration (CW ID + ALC ramp, 11–27 s of key-down after a 6 s listen) before every session, both roles, also under `--serve` and the TNC | none read keys a calibration; drive is the operator's, with a tune or two-tone aid (A.6) | for the ramp, G2 (`drive_calibration_landing_2026-10-18.md`, `ftx1f_10w_ramp_2026-10-22.md`, `RF-bench`); for per session, none found. The PRD's design was "once at bring-up, and keep the result per rig (`.env` `FRACTOR_TX_PEAK`)" (`prd_drive_calibration_2026-10-18.md` §2–3); no code reads `FRACTOR_TX_PEAK` |
| a mandatory CW ID with no off switch, keyed at calibration, every 600 s and at session end; the station refuses to start without a callsign | ARDOP identifies with a 4FSK frame, CW optional and off; Mercury does not identify; fldigi and WSJT-X make CW ID optional | owner gate A8 2026-09-27 (`prd_station_identification.md` option C-cw); a rule, not a measurement |
| a band-plan and jurisdiction interlock on the read-back dial, plus a declared antenna | none read checks the dial; ARDOP has no dial control, Mercury only an HL2 dial | the 2026-09-21 keying of 14.050/14.300/7.100 and the 14.074 read-back case (`station:1543–1553`); `jurisdiction_survey_2026-10-17.md` |
| PTT safety in three layers: watchdog thread, verified release, a guard process for a hard kill | the rig's TX timer (`prd_ptt_guard_2026-10-18.md` §2); Mercury a second-signal unkey thread, a 10 s shutdown alarm, `max_keydown_s`, a 60 s TUNE limit | `o1_kill9_ptt_latch_2026-10-17.md`, `ptt_guard_2026-10-18.md` (`RF-bench`) |
| a process per session: rigctld, guard, ladder build and calibration re-done for every session, in `--serve` and in the TNC | ARDOP, Mercury and VARA start once and hold the radio across sessions | for it: the `serve()` docstring's v0.01 anecdote (`1919–1925`); against it: 3f (BACKLOG item 11) |
| the TNC reports no `PTT`, `BUSY` or `PENDING` to the host | VARA, ARDOP and Mercury report them; Pat waits on `BUSY ON` before dialling | none found |
| configuration split over 67 flags, 10 `.env` keys, an env-only antenna key and 13 env A/B arms; nothing persisted but `results/turnaround_state.json` | one settings home per product (A.6); Mercury's CLI-over-INI is the same precedence as ours | none found for the split |

Not departures, with their baselines: the VARA verb set on 8300/8301 (Mercury); Hamlib through a station-owned
`rigctld` (WSJT-X, fldigi, Pat; `prd_hamlib_rig.md`); CAT, RTS/DTR, CM108 and VOX PTT (VARA §3.5, Mercury, WSJT-X);
CLI over file precedence (Mercury); JSONL logs (Mercury `-J`); the modem keys, the host never does (VARA with
`ptt_ctrl` off, Mercury).

### B.6 Overlaps and conflicts inside the layer

1. **`--no-preflight` skips the band plan for data key-downs.** In `live()` the preflight branch never calls
   `rig.preflight()` (`2244–2249`), so `_preflight_block`, the only data-path caller of `check_transmit`, never runs;
   the antenna interlock and the ID key-downs still check the dial. The tests and the register assert the opposite on
   the pure function only (`radio/tests/test_preflight_gate.py:435–458`; `scripts/tests/reachability.py:159`), and
   `test_no_preflight_skips_every_check_and_logs_that_it_did` (`:233–246`) asserts no frequency was read. A VOX or
   raw-serial rig has no `preflight` at all (`1481–1511`), so with `FRACTOR_ANTENNA_BAND=dummy` no band-plan check
   runs on data (code reading; not run).
2. **The drive is set in four places**: `--tx-peak` disables calibration (`2290`), calibration sets the coherent peak
   (`2331`), `--top-rung` re-caps it (`1787–1803`, `2341`), and `cap_natural_drive` scales any key-down with none set
   (`2500–2510`).
3. **`--lbt` drives two gates**: the CONNECT gate and the ramp's listen (`1014`, `1753`).
4. **Turnaround has three sources**: `--turnaround` overrides the A5 declaration from `--turnaround-state` history,
   which overrides `TurnConfig`'s 0.5 s (`1064–1067`, `1295–1315`).
5. **Calibration and the receiver share the bring-up**: the capture opens after the ramp (`2306`, `2373`), so for 24–41 s
   the station hears only the ramp's 6 s listen; the responder's ramp keys while a caller may be calling (H-ramp).
6. **Checks in two places**: the callsign (`3167` and `2014`); the jurisdiction read as the flag's default (`2824`) and
   by `band_plan.declared_jurisdiction()` for other tools (`band_plan.py:179–189`); the emission width as
   `STATION_OBW_HZ` (`1532`), `radio/channels.py:56` and `run_active_sounding.py:155` (2336 Hz), and 2648 Hz in
   `run_differential_rungs.py:158`.
7. **The TNC re-runs `main()` per session**: `.env` reload, the LBT notice and a new random session id each time
   (`3132–3136`), and the station's `--max-keydowns` overridden to 10⁹ (`fractor_tnc.py:247`).
8. **Two front ends build station argv**: the main-line GUI (`scripts/gui/app.py:87–133`, including `--acq-gate`,
   `--doppler`, `--no-robust-establish`, `--max-burst`) and the TNC's `--` passthrough; the release UI on
   `ws-ui/release` was not read.
9. **Instruments in the deployable**: the window, link-constant and Doppler dumps (`198–327`; the 2026-11-25 bench
   directory holds `init_const_*.npy` from them), `FRACTOR_DUMP_ALL_RX`, `FRACTOR_RAMP_LBT_DUMP`, the `--tag`,
   `--watts`, `--distance-m` campaign fields, `--acq-gate-audit`, and 13 A/B env arms (B.1).
10. **Documents that disagree with the code**: `station_v0_03.md` "The switches" gives `--taps` default 12 (code: unset,
    the ladder's 6; `2807–2823`), `--lbt` off (code on; `2891–2902`) and an `--idle-edge-span` the parser no longer
    has; `docs/ARCHITECTURE.md:57` lists `radio/tnc.py` as host-interface code (B.4); the TNC docstring's idle-out is
    never set (B.1); BACKLOG 3f's "Pat's 157 s connect timeout" was our TNC's `DISCONNECTED` (A.4).
11. **Logs live in three places**: the session JSONL and RX dumps under `results/` relative to the working directory
    (`171–179`, `2584–2585`), the guard log in the system temp directory (`hardware.py:1227–1228`), rigctld's stderr in
    an unnamed temporary file (`hardware.py:784`); no rotation, against ARDOP's daily files and Mercury's size cap.

## Not read, or not established

- VARA HF's application: its settings dialogs, process structure, start-up time, logs, `TUNE` and CW ID behaviour
  (only a third-party `VARA.INI` copy and the 2018 spec and 2022 command list were read).
- Winlink Express's TNC expectations (no source read; one second-hand fact via Mercury's comments).
- fldigi's TX safety and settings file format; JS8Call; PACTOR controllers as products (`ptc3` manual not re-read here).
- ARDOP's and Mercury's start-up times (not stated in what was read); ARDOP's `webgui/` and Windows audio paths.
- The release UI and installer (`ws-ui/release`), and how it builds station options.
- Which part of the 10–11 s before the session log opens dominates; the cause of re-fly 6's `DISCONNECTED`
  (hypothesis: the station was stopped).
