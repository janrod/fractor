# Station v0.03 — architecture of the deployable

The generation-specific companion to [`ARCHITECTURE.md`](../ARCHITECTURE.md): that document
describes the system's layers, and the [protocol specification](../PROTOCOL.md)
describes the wire; this one describes **the program that puts them on a radio** —
`scripts/stations/station_v0_03.py` — its runtime loops, its wire behaviour, its log format,
and its operational envelope. Lineage and interop rules:
[`station_versions.md`](station_versions.md). The on-air test protocol for this generation:
[`field_campaign_v03.md`](field_campaign_v03.md).

**This document is paired with the code by a test.** The fenced block at the bottom is parsed
by `radio/tests/test_station_v0_03_doc.py` and every line is asserted against the live
modules, in the same spirit as
`test_cost_model_burst_structure_matches_what_the_phy_transmits` — because the last time this
project let a description and an implementation coexist without a test between them, they
drifted and every published goodput figure was optimistic (`CLAUDE.md`, measurement
discipline). If you change a pinned constant, the test fails until you update this file, which
is the point.

## What it is

One file, both roles (`--role initiator|responder`), the anchor-rate ladder. It assembles
exactly three objects and owns none of the protocol logic itself:

```python
link = AdaptiveLink(frac_spaced=--t2,
                    n_taps=--taps,          # 12 at the station; the constructor default None
                                            # keeps each rung's shipped span (6)
                    rungs=<all 14 selectable rungs (rungs v4-1, v4-2, v4-4, v4-5, v4-7 retired); rungs 0-3 and 10-13 with --no-allow-cross-fs>)
sess = TurnSession(role, data=message, k=link.k, callsign=--callsign,
                   declared_doppler=--doppler,
                   config=TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s))
rig  = HamlibRig(...) | raw RTS/DTR PTT | VoxRig()
```

`frame_airtime_s` is taken from the **anchor rung** because every derived listen ceiling
widens from it and the anchor is where a session opens; once the peer is heard, the ceiling is
priced at the peer's actual rung. The station never names a waveform: rungs come from
`AdaptiveLink`, which gets them from `arq.phy.RungLink`.

The live ladder keeps every selectable rung by default since the owner gate of 2026-10-06: rungs 0–14 and rung 15, the 64-QAM top (on by default in a calibrated station since 2026-12-11, `--no-top-rung` the opt-out; a band with no calibration is limp mode, without rungs 0 and 15; rungs v4-1, v4-2, v4-4, v4-5, v4-7 retired 2026-10-09…12):
the 48 kHz coherent rungs (0–3, 10–13) and the 4 kHz split-baud rungs 4–9, because real DX paths sit below
rung 3's 0 dB floor. `--no-allow-cross-fs` restores the one-rate ladder (the selectable coherent rungs), and
`--robust-establish` (also on by default) is inert without the robust rungs; the station says so.

v0.03 does **not** interoperate with v0.01/v0.02 (deleted; `git show a3c6b46:<path>`, `station_versions.md`):
the protocol *and* the waveform differ, and a mismatched pair hears nothing — a clean failure,
but a wasted trip. Both ends of any test must run v0.03.

## The key-down loop

One iteration = one turn. The same loop drives `--dry-run` (mock rig + `make_hf_channel`
loopback) and `live` (sound card + PTT); only the I/O differs.

```
action.frames?  ──►  audio, rung = link.transmit(frames, built_k)   control → anchor; DATA → the
                     PTT up → play → PTT down                       rung the peer's report commands

burst = capture_burst(cap, action)                  streaming ring (default): capture STOPS at the
heard, meas, used = burst.heard, burst.meas, ...    peer's burst end; action.listen_s is only the
                                                    CEILING. Decodes at the rung our newest report
                                                    commanded, then the previous one, then the
                                                    anchor if neither was it (control: anchor
                                                    first)

doppler = link.last_doppler_hz or sess.negotiated_doppler_hz
action  = absorb_window(link, sess, heard, meas, doppler, feed):
            sess.ingest(heard, meas, doppler)       the peer's report of OUR path comes off the wire
            link.on_peer_report(peer snr, doppler)  → our transmit rung
            sess.rechunk(link.tx_k, ...)            re-cut if the rate crossed a block size
            action = sess.advance()                 build the next burst
            feed_outer_loop(...)                    receive-side OLLA: decoded vs announced burst_len
            sess.snr_report_offset_db = offset      the correction rides our next report
```

Telemetry on the wire is **measured** (`meas` is the receiver's gap-based SNR@4k, accurate to
~0.1–0.5 dB in sim) — v0.01/v0.02 hardcoded 10.0 dB here. A window that decoded nothing of
ours carries no measurement (NaN), and the session keeps its last real one.

Rate adaptation feeds the link the peer's wire report of our path (`sess.peer_snr_db`), not
our own `meas` of the peer (the reverse path): the first field session had this inverted and
sent three DISCONNECTs at rung 0 over a +12.7 dB path
([`adversarial_review_2026-08-29.md`](adversarial_review_2026-08-29.md);
`prd_turn_protocol.md` M7).

The **turnaround is not measured into the protocol — it is policed against it**. Design
stance (2026-08-28): *the slot is the budget* — the turnaround is a fixed constant, and
processing must fit it. The loop times its real span to the next key-up every turn — from the
peer's **burst end** under streaming, from the **record end** on a device with no streaming capture, named in the
record's `span_from` — and a span over the slot is logged (`timing`, `fits: false`) and printed
as a defect with its fix: lower `--max-burst` (decode of fewer frames fits) or faster processing
(the Phase 3 port). The session summary prints the worst span vs the budget. Windows never
widen to accommodate slow code: turnaround dominates goodput, so an elastic window pays for slow
software with everyone's throughput. The elastic alternative was built and reverted the same day
(`2c2f539`; `test_the_slot_is_a_session_constant` pins the stance). What a station allows its *peer* is another
number since frame v9 (4b): nothing is declared in the CONNECT; a station allows `TURNAROUND_COLD_S` (2.55 s) until it
has decoded two of the peer's replies, then the 90th percentile of their measured starts plus 0.1 s.

**Doppler is measured.** `AdaptiveLink` runs a `DopplerTracker` over every winning coherent
decode and reports an estimate after ~15 frames. Until then the station uses the negotiated
operand: the smaller of the two ends' `--doppler` declarations, exchanged in CONNECT. Unknown
keeps the good-channel rungs 0–1 locked, capping the ladder at 2757 bps, so a groundwave field
run should still pass `--doppler 0.1` to open them before the tracker warms up
([`field_campaign_v03.md`](field_campaign_v03.md)).

## The switches

All receiver-only — both settings decode the same transmitted stream, so one end may flip
them alone, which is what makes on-air A/Bs cheap.

The `default` column below is the **station's** CLI default. The `pinned` block further down
records `AdaptiveLink`'s *constructor* defaults, which is what
`radio/tests/test_station_v0_03_doc.py` asserts against the live modules — and the two
deliberately differ for T/2 and the equalizer span. `--t2` defaults on and `--taps` to 12 in
the deployable while `AdaptiveLink(frac_spaced=False, n_taps=None)` stays the constructor
default, so sims, tests and the published results corpus are unchanged by the 2026-09-13 gates.
`pinned: default_t2` therefore reads `off` and is correct.

| flag | default | effect |
|---|---|---|
| `--calibrate-drive` / `--no-calibrate-drive` | **on** (since 2026-10-22, owner A1) | at bring-up, listen, then key a CW ID and an ALC ramp of anchor bursts, and key the coherent rungs uncapped (a gradual ALC, the IC-7300) or capped where the ALC jumps (a limiter, the FTX-1F: 0.22 at 5 and 10 W); refuses to transmit if no drive qualifies, so a rig without a CAT ALC meter needs `--tx-peak` or `--no-calibrate-drive` ([record](../bench_results/ftx1f_10w_ramp_2026-10-22.md)) |
| `--t2` / `--no-t2` | **on** (since 2026-09-13) | fractionally-spaced (T/2) receive. Default on by owner gate: two of three bench radios need it somewhere and a station cannot choose what the far end transmits. Known cost, and the reason `--no-t2` exists: −26 paired on `ccir_moderate` fading (`sim`), never yet checked against a real ionospheric path |
| `--taps N` | **12** (since 2026-09-13) | equalizer **span** on the coherent rungs (`turbo_config.n_taps`); receiver-only and safe at one end, the same shape as `--t2`. `--taps 6` restores the ladder's shipped value. 12 is a measured optimum, not "wider is better": 2560 paired trials (McNemar) put 6 → 12 free (p=0.136) and 12 → 20 at −50 (p=1.65e-13). On the IC-7300 → FTX-1F path the shipped 6 taps score 0/3 on rungs v4-2 and v4-1 where 12 score 3/3. Values outside 2..64 are rejected. Moving the *ladder's* default is a separate owner gate, not taken |
| `--idle-edge-span` / `--no-idle-edge-span` | **on** (since 2026-09-17) | streaming receive, idle windows only: with no confident CFAR onset and a latched carrier edge, decode from that edge minus 1.4 s instead of the whole buffer (option b-wide, owner gate 2026-09-17, [`prd_streaming_receive.md`](prd_streaming_receive.md) §9.1). Keeps a Pi-class CONNECT_ACK inside the initiator's 2.88 s window (`sim`, cpu_factor 10 a ratio). In-session receive is unchanged. `--no-idle-edge-span` is the on-air A/B, and the switch to throw if a real faded carrier latches more than 1.7 s after a CONNECT starts (measured in sim only). The `rx` record's `span_anchor` reads `carrier_edge` when it fired |
| `--allow-cross-fs` / `--no-allow-cross-fs` | **on** (since 2026-10-06) | keep the 4 kHz split-baud rungs **4–9** on the live ladder. One cross-rate session completed on the bench (2026-09-25); not yet on air *as a negotiated session rung* — but all six have decoded bit-exact over real ionospheric paths when keyed directly by the sounding harness, so the waveforms are `real-HF` and only the cross-rate capture/resample path inside a session is untested |
| `--robust-establish` / `--no-robust-establish` | **on** (since 2026-10-06) | advertise `robust_control`: the call flies the robust family from its first CONNECT (rung 7, then 5, then 6; 4b), and a callee that reads it at or above +6 dB@4k answers on rung 3; a negotiated capability (both ends), and it needs the robust rungs (`--allow-cross-fs`) |
| `--continuous-rx` / `--no-continuous-rx` | **on** (since 2026-10-06) | an idle window that follows an idle window which decoded nothing opens one longest-robust-preamble (18.1 s) in the past, from the capture's history ring, so a robust frame straddling the window boundary is not lost. Receiver-only; never after our own key-down. The `rx` record's `lookback_s` shows when it applied ([evidence](../bench_results/continuous_receive_2026-10-06.md)) |
| `--crawl-detector` / `--no-crawl-detector`, `--crawl-detector-scope` | **on, `all`** (on since 2026-10-06; every window since 2026-10-10, G12-r) | the split-baud preamble detector resolves a crawl burst at its detected end instead of the window ceiling (gate 12). With continuous receive every straddling 84 s CONNECT decodes 0.28 s after it ends; on every window, full-ladder sessions finish 22–25% sooner at less total CPU from −12 dB@4k down (`idle` was the default until the hot-drive sim was corrected). Receiver-only |
| `--whiten` | off | narrowband QRM prewhitening front end on the coherent rungs; sim- and bench-measured only (`--excise`, `--pinned`, `--no-chase`, `--legacy-rx` and `--legacy-cat` were deleted 2026-10-21, `prd_flag_audit_2026-10-21.md`) |
| `--listen-before-talk` / `--lbt` | off | **not receiver-only — this one gates a transmission** (A8, owner gate 2026-09-25, bound 2026-09-26). Yields a session-*opening* transmission, the first CONNECT and its retries, to an occupied channel; ARDOP's scope exactly, never in-session data, because breaking a live ARQ exchange to yield is worse for both stations than the collision it avoids. **Fails OPEN**: a detector that errors or reports anything but a clean busy is treated as clear. Calibrated — 0/40 false busy on pure band noise, 50% busy at ≈**−1 dB@4k** on rung 3 — and **deaf to weak-signal occupants**: rungs 4/7/6 at their own floors read 0/10 and no threshold rescues them, because an energy detector has no processing gain. So it protects an SSB over, a PACTOR/VARA/ARDOP session or a coherent Fractor station, and **not** FT8, WSPR or a Fractor crawl rung. `sim` only; a real receiver's AGC has never seen it |
| `--doppler HZ` | unknown | the declared Doppler operand, sent in CONNECT; the fallback until the tracker measures one. Gates rungs 0–1 |
| `--peer-paths PATH` | none | keep the peer memory (each peer's last measured path; a fresh coherent reading at or above +6 dB@4k calls that peer coherent first) in this file across processes; without it the memory lives in the process |
| `--turnaround S` | 2.55 | the cold turnaround this station allows its peer until it has measured the peer's (frame v9: no wire field, no negotiation) |
| `--listen-guard S` | 1.0 | local margin added to every listen ceiling; not negotiated, so set it at both ends |
| `--dry-run-snr DB` | +8.0 | loopback SNR@4k; lower it (≈ −5) to exercise the failure paths |
| `--max-burst N` | 16 | frames per key-down cap — **the fit knob for the slot budget**; lower it until the slot check says FITS on this machine |

Compression is on by default inside `TurnSession` (stream-compressed before chunking,
flagged on every DATA frame, adopted only if smaller).

## The session log

`--log FILE` appends JSONL, one record per event, each self-describing via the campaign
metadata flags (`--tag`, `--watts`, `--distance-m`). With no `--log` a timestamped file is
written anyway (`--no-log` opts out). `scripts/analyze_field_campaign.py` tabulates any set of
these files into the campaign table and brackets the breakpoint.

Every record carries `t` (seconds since the log opened), `event`, and **`schema`**, the log's schema
version (`LOG_SCHEMA_VERSION`, 1 since 2026-10-16). The version moves when a field is removed or
renamed or its meaning changes; a new field or event does not move it. Every event the station logs
is in the table below, and `radio/tests/test_station_v0_03_doc.py` fails when one is not.

| event | fields |
|---|---|
| `start` | ladder, anchor, k (+ `dry_run` in pre-flight) |
| `peer` | the peer's callsign, capability byte and the negotiated Doppler operand, once per session |
| `tx` | n, rung, info_bps, frame types, airtime_s, station_id_s (the CW ID this key-down led with, 0 if none); since 2026-11-21 (O10) the byte progress at this key-down: stream_acked / stream_bytes (the send stream's acknowledged frontier and its length, framing and seal included) and rx_frontier (bytes received in order). Written just before the key command; with `turn_timing` (written after the verified release) it is the keying pair the operator UI's TX indicator follows |
| `station_id` | position (`periodic` / `closing` / `deferred` / `calibration`), text, mode, wpm, tone_hz, keyed_s, count; a closing ID adds dial_hz, or `keyed: false` and the reason it was refused; a closing ID that heard the channel busy logs `keyed: false, deferred: true` (a long-lived station, with defer_max_s: owed to its next session, keyed there as `deferred` or dropped when a CONNECT comes first) or waited_s (a one-shot station's wait before keying) |
| `rx` | n, rung_used, slots, heard, snr4k_db, combines, anchor_rescues, control_rung_rescues (bursts only the peer's-control-rung pass decoded), crawl (the streaming receiver's detection counters, cumulative for the session) |
| `timing` | n, span_s, slot_s (the session's turnaround: cold, then the peer's as measured, frame v9; the pair's adopted value 2026-10-18 to 2026-11-28), fits, span_from. `span_s` is burst end → reply built **plus a fixed 0.3 s PTT allowance that nothing measured**; read `turn_timing` for real numbers |
| `ptt` | a key-down outside the data loop (a CW ID keyed on its own, each drive-ramp step): on (true), what (`id` / `ramp`), airtime_s, logged before the key-down; then on (false), what, after the release verified. A data key-down's bracket is `tx` / `turn_timing` |
| `turn_timing` | one per key-down. Receive side: burst_end_to_resolve_s, localize_s, decode_s, decode_passes, decode_slots, speculative_decodes, stop_s, after_decode_s. Transmit side: out_xruns (the duplex playback's output under/overflows), tx_build_s, ptt_on_s, play_s, play_overhead_s, first_feed_delay_s and dac_wait_s (duplex audio), release_s, release_verdict, keyed_s. Headline: **reply_latency_s**, from the peer's burst end to this transmitter confirmed keyed. Plus stamps_mono |
| `rx` (streaming) | adds cap_xruns (the streaming capture's input over/underflows this window), window_open/close_mono, burst_end_mono, burst_end_reason, elapsed_at_stop_s, onset_s, onset_cfar, span_start_s, span_anchor (`cfar` / `energy` / `carrier_edge` / `whole`) |
| `audio_devices` | the index, name and channel count this process opened, per direction |
| `session` | done, keydowns, airtime_s (CW IDs included), retransmits, rung_changes, combines, delivered_bytes, goodput_bps, tx_rung_final, peer_snr_final, station_ids, closing_id_s, dup_closes_answered (a held station: duplicate DISCONNECTs of the previous, closed session answered from this listening session, ARDOP's close, owner 2026-12-06); ended_mono (this process's monotonic clock at the session's end, after the closing ID and the PTT release) |
| `drive_calibration` | with the calibration (default on; skipped by `--tx-peak` or `--no-calibrate-drive`): the ramp's readings `[[peak, alc], ...]`, the chosen peak for the coherent rungs (or null, and the station refuses to transmit unless `uncapped`), reason, rule (`R1`, or `R3` with `--drive-rule r3`), `uncapped` (R3: a gradual ALC, the natural drive) |
| `drive_top_rung` | after the ramp (A13, the per-rung drive): the output power read at each step (`power_w`) and at the natural drive (`natural_w`), rung 15's own drive (`top_peak`, R1's pick), the power drop `d_db` it costs, and `max_drop_db` (1.0): bit 6 is sent only where `d_db` is at most that; the `drive` line then also carries `top_peak` and `d_db` from the table |
| `ramp_lbt` | with the calibration: the listen before the ramp; `clear` (false at the 180 s bound, where the ramp keys anyway; null on a record failure, with `attempt`: the second ends the station on exit 5), `waited_s`, and a `reason` on a record failure or the bound |
| `final_decode_budget_calibration` | with `--final-decode-budget` (B4, off): `t_symiter` measured once before the first key-down on a fixed seeded anchor burst (`arq.streaming_rx.calibrate_t_symiter`): t_symiter_s, how, wall_s |
| `slow_decode_dump` | a window whose decode took at least `SLOW_DECODE_DUMP_S` (1.5 s) was saved as `<log stem>_slow_<n>.npy`, at most `SLOW_DECODE_DUMP_CAP` (3) per session: n, decode_s, path |
| `late_resolve_dump` | a window that resolved at least `LATE_RESOLVE_DUMP_S` (10 s) after its decoded burst went off the air was saved as `<log stem>_late_<n>.npy`, at most `LATE_RESOLVE_DUMP_CAP` (3) per session: n, late_s, path |
| `doppler_record_dump` | once per decoded burst the Doppler tracker was fed, its buffered per-frame channel snapshots, burst ids and spacing, with both estimators' answers on that input, were saved as `<log stem>_dopsnaps_<n>.npz`, at most `DOPPLER_RECORD_DUMP_CAP` (8) per session (2p bench diagnosis, 2026-11-21; behaviour unchanged): n, path, snapshots |
| `connect_window_dump` | the window a CONNECT decoded in ran at least `CONNECT_WINDOW_DUMP_S` (15 s), so it may hold CONNECTs it missed; saved as `<log stem>_connect_1.npy`, once per session: n, stop_s, path |
| `calibrated_drive` | the station keys at a calibrated drive, rung 15's own drive within 1 dB (or `--tx-peak`), and advertises `CAP_CALIBRATED_DRIVE`, so the direction it transmits may fly rung 15; `source` is `calibrate-drive` or `tx-peak`; `uncapped` when R3 keys the natural drive |
| `limp_mode` | no calibration on this band (no stored drive, no ramp, no `--tx-peak`): the station clears `CAP_CALIBRATED_FAMILY` (bit 3) and sends no bit 6, so its transmissions fly neither rung 0 nor rung 15 (`withheld`); `band`, `source` (`safe` or none) and the `peak` it keys |
| `late_reply_deferred` | H-overlap rule R (`TurnConfig.defer_late_reply`, off by default): a reply to a burst we heard was ready `lateness_s` after that burst ended, past the peer's listen ceiling for it, so it was withdrawn and the station listens for the peer's repeat |
| `drive` | with `--drive-table` (owner 2026-12-06): the drive a session keys at, from the stored calibration for its band (`source: table`) or the safe peak 0.066 for a band with none (`source: safe`): band, peak, natural_ok, source; no ramp runs at runtime (the API's `calibrate` stores a band) |
| `listen_ended` | a TNC-hosted responder ended its idle listen because its host dialled (BACKLOG 4d D1c, 2026-12-06): reason; the session ends and the host's queued CONNECT runs next on the same bring-up |
| `check` | the station daemon API's read-only readiness (`prd_ui_design_system_2026-12-06.md` §2.10a), between sessions: ok, dial_hz (read back), mode, antenna, problems (the antenna interlock, the band plan and the station ID's emission on that dial, the rig's preflight); nothing keyed |
| `ptt_test` | the API's guarded PTT test: seconds, dial_hz, verdict (`release_ptt`'s); keyed only after a passing `check` on the read-back dial |
| `tune` | the API's one CAT "set to" (owner 2026-12-06), between sessions: ok, requested_hz, dial_hz (read back, within 10 Hz), or problems (the antenna interlock and the band plan refuse before any CAT command) or error; nothing keyed, and the station keys on whatever dial the rig reads back afterwards |
| `antenna` | the antenna-band interlock's verdict before the first key-down: setting (`FRACTOR_ANTENNA_BAND`), dial_hz, blocked, reason |
| `bring_up_kept` | under `--serve`, a session after the first runs on the bring-up already held (the rig, its rigctld, the PTT guard, the calibrated drive, the capture): `session` (the pass number), `daemon_pid`; the antenna interlock and the preflight run again on the dial read back, the drive ramp only on a new band (`prd_station_ops_2026-11-25.md` §8) |
| `session_gc` | a held station (`--serve`, the TNC) collected the finished session's reference cycles before building the next: `session`, `collected` (objects), `s` (seconds); the link stack is cyclic by design, so without it a long-lived station kept each finished session's rung arrays until CPython's count-scheduled full collection ([soak](../bench_results/daemon_soak_2026-12-14.md)) |
| `preflight` | the rig preflight on the read-back radio: freq_hz, mode, ptt_on, data_modes, problems, notes, blocked, skipped (always false since `--no-preflight` was deleted, 2026-11-25), overrides (`allow_voice_mode`) |
| `rx_mode` | rx_mode (the receive path in use), audio_duplex, requested (`streaming` or `legacy`) |
| `closing_id_listen` | the closing ID's listen failed (error); the ID keyed as before, failing open |
| `listen_before_call` | an initiator, before its opening CONNECT (4f): warm_before, listened_s, counted_s (audio the detector polled, digital silence excluded), warm, busy, cold_defers (heard audio but never warmed: the call defers), floor_db |
| `peer_path` | an initiator, before its call: target, coherent_first (the peer memory read a fresh coherent reading at or above +6 dB@4k), entry |
| `peer_paths_write_failed` | `--peer-paths` could not be written at the session's end; error |
| `dead_input` | a capture window of exact zeros: n, consecutive, samples (the station aborts after a run of them) |
| `peer_version_mismatch` | once per process: a CRC-valid frame from a peer on another frame version (`seen`, `ours`); its frames are ignored |
| `ptt_unverified` | the PTT release could not be confirmed by a fresh readback: model, device, ptt_type, attempts, last_error (exit code 3) |
| `ptt_watchdog_trip` | the PTT watchdog un-keyed a key-down that ran too long: reason, max_key_s, keyed_s (exit code 4) |

The logger never raises: a logging fault must not take a station off the air.

## Radio control (rigctld)

The station owns one `rigctld` per session (`radio.hardware.HamlibRig`) and prints a line when it
starts. Check that line before keying:

```
rigctld pid=… tcp=… device=… ptt_type=rig conf=post_write_delay=0 readback_fresh=True
```

**`readback_fresh=True` is required for a trustworthy PTT release.** rigctld (Hamlib 4.x) caches
rig state for 500 ms and stores what `set_ptt` just wrote. Without intervention, the PTT readback
taken right after an un-key is the daemon's own memory, not the radio. Every "confirmed" release
was that echo until 2026-09-14. The station now sends `\set_cache 0` at start; the command-line
option `-C cache_timeout=0` does **not** disable the cache on Hamlib 4.7.2. `readback_fresh=False`
means the daemon refused, and every release is then reported **ASSUMED**, never CONFIRMED. Treat
it as unverified PTT. The cost is a real readback: about 55 ms per release on the FTX-1F, about 3 ms
on the IC-7300.

**`--rig-conf PARM=VAL[,...]`** passes rigctld `--set-conf`. Unset, the station uses the model's
entry in `radio.hardware.RIGCTLD_CONF_DEFAULTS`; `--rig-conf ''` runs with none; any other value
replaces the entry. Every entry names its evidence.

| radio | Hamlib model | CAT baud | rigctld conf (default) | notes |
|---|---|---|---|---|
| IC-7300 | 3073 | **115200** only (9600/19200/38400 are silent) | none | 100 W radio: this bench caps it at 10 W |
| FTX-1F | 1051 | 38400 | **`post_write_delay=0`** | 6 W maximum. Hamlib's FTX-1 backend adds 50 ms after every command, which was most of this radio's CAT latency |
| TX-500 | 2014 | — | none | field initiator, raw RTS PTT |

The FTX-1F default comes from an owner-approved keyed soak (2026-09-14): 5 W into a dummy load,
through the station's own path (HamlibRig with the cache off, PttWatchdog, duplex audio). With
`post_write_delay=0`, 200/200 cycles were clean. Every key read back ON from the radio, every release
was CONFIRMED, every readback after release was OFF, and there were no CAT errors. Measured: `T 1`
162 → 61 ms, release 269 → 122 ms. If an FTX-1F ever drops a CAT command, go back to Hamlib's delay
with `--rig-conf post_write_delay=50` and record it
(`docs/bench_results/ws2_on_air_2026-09-14.md`, `~/fractor-bench-data/2026-09-14_ftx1f_keyed_cat_soak/`).

## Pre-flight and safety

- `--dry-run` runs the **whole stack** — ladder, turn protocol, PHY, PTT sequencing — on a
  mock loopback and must print `WIRING OK` with a rung change (the wiring test asserts the
  change: a dry run that never leaves the anchor proves nothing about v0.03's point).
  What it does *not* prove: real audio levels, real PTT latency, a real SSB chain.
- The live preflight refuses a rig in a voice mode or with unreadable state
  (`--allow-voice-mode` overrides the mode checks only; `--no-preflight` was deleted 2026-11-25,
  because it skipped the band plan for data key-downs).
- PTT-off on exit is registered via `atexit` **and** SIGTERM/SIGINT — a `kill -9` mid-TX once
  latched a rig keyed and needed a power cycle. Use Ctrl-C. PTT release is verified by
  readback and fails closed; a watchdog trips a hung key-down.
- A sound card that stops answering during a key-down (a macOS screen lock or a coreaudiod fault: AUHAL err 35,
  PortAudio −9986) ends the station on **exit 5** with one `*** STOPPING: the sound card stopped ...` line, after the
  PTT release: a play or record that has not finished `audio + 5 s` after it began raises, and a drive ramp whose
  listen-before-talk cannot record twice does not key. The service loop and the TNC do not re-listen, because the card
  returns only when coreaudiod restarts or the codec is replugged (BACKLOG 2af, owner 2026-12-11).
- A session is bounded by its own clocks (the time-bounded hold; `--max-keydowns` caps it only when given, BACKLOG 4h); teardown is bounded by the protocol
  (`disconnect_retries`, linger) so a lost final ACK costs silence, not a storm.
- The callsign defaults to `$FRACTOR_CALLSIGN`, else `N0CALL`, and a live run **refuses** to
  start as `N0CALL` or with no callsign (exit 2, nothing opened or keyed; A8, owner gate
  2026-09-27). `--dry-run` only notes it.
- A config file (`FRACTOR_CONFIG`, `radio/station_config.py`) that cannot be read, is not TOML, or names an unknown
  setting or a bad value **refuses** the start by name on the same convention (`*** REFUSED: the config file ...`, exit 2;
  the TNC daemon checks it at its own start; owner 2026-12-11).
- **Station ID (A8).** A CW identifier, `DE <CALL>` at 20 WPM on the 1500 Hz carrier
  (`StationId`, rendered by `radio/station_id.py`). The first key-down anchors a 600 s
  interval (its CONNECT/CONNECT_ACK carries the callsign on the wire); any later key-down that
  would end past it carries the ID **in front of its burst, in the same key-down**, so the ID
  keys only while the station holds the turn and inherits that key-down's LBT gate and
  band-plan interlock. A session that keyed ends with a **closing ID**, its own key-down, on a
  dial read back from the rig where the rig can report one. It listens first (the capture's last 1.5 s): busy, a
  long-lived station owes it to its next session, keyed there once the channel clears or 60 s have passed unless a
  CONNECT comes first, and a one-shot station waits up to 60 s for clear (`prd_closing_id_listen_2026-11-28.md`). No flag disables it and the
  interval is not a flag. Cost: ~5.8 s per 600 s of session (~1%). A keyed tone in a decode
  span defeats coherent acquisition, so the receiver removes the peer's ID -- found by the
  keying pattern of `DE <peer call>`, never by the tone alone -- and trims a window that
  opens on one (`AdaptiveLink.pre_receive`, installed by `build`), and waits one peer ID
  longer before a ceiling fires only when the window opened on one
  (`StreamingReceiver.ceiling_extension`). `docs/bench_results/station_id_tolerance_2026-09-27.md`.

## Known limits of this generation

- **Chase is called but not yet shown to deliver** inside the live protocol. Retransmits are
  bit-identical (M8) except the final frame of a multi-frame burst; effectiveness is still
  unproven (reachability row `chase_combining`). CRC-guarded; ineffective, not unsafe.
- **The live ladder is every selectable rung by default (0–14; 15 opt-in)** (since 2026-10-06; rungs v4-1, v4-2, v4-4, v4-5 retired 2026-10-09…11): coherent
  rungs 0–3 down to rung 3 at **669 bps** (the 803 in the rung's *name* is the retired 2400 Bd
  rate), rung 10 (344 bps, rung 3's waveform with a 5G NR r1/4 code, since 2026-10-08) and the six
  robust rungs 4–9 down to rung 6 at −22.5 dB@4k. The floor rungs v4 9–15 are unkeyable
  (162–5184 s/frame). `--no-allow-cross-fs` keeps the 48 kHz rungs 0–3 and 10 only.
- **Two turn-protocol behaviours are newer than the rest of this document and are `sim`-only on
  air.** A burst built before a rung drop is **re-cut** at the new cap rather than refused
  (H6, 2026-09-25) — a trim was the obvious fix and is wrong three ways, because shortening a
  burst moves `end_of_turn`, `more_fragments`/`more_queued` and `stream_complete` on every kept
  frame. And after 3 consecutive silent windows the sender keys a **pre-agreed robust fallback
  rung** instead of stepping toward one (C1 S2, enabled 2026-09-26), because 0.5 dB per silent
  window against a 7-window give-up budget is 3.5 dB of authority against an 11.0 dB gap. S2
  costs airtime when it false-fires and the trade was taken deliberately: a false fire is
  recoverable by any decode, a missed fire loses the session.
- **The FTX-1F's replies run at or just over the 0.5 s slot.** Measured as reply latency (`turn_timing`,
  burst end to RF), per-session medians on the 2026-09-14 night bench were 0.38–0.55 s for the FTX-1F and
  0.28–0.50 s for the IC-7300 (evidence `SSB-pair`, sessions 141–143); no reply was late. The FTX-1F's
  extra time is CAT keying and playback overhead, not decode. The earlier "every turn overruns
  (0.53–1.25 s)" figure was `span_s`, which includes a fixed, unmeasured 0.3 s allowance.
- **Streaming falls back to ceiling timing below about +7 dB@4k** in sim: its detector
  measures the full 48 kHz band.
- One half-duplex session at a time; no relay, no multi-session.

## Pinned facts (asserted by `radio/tests/test_station_v0_03_doc.py`)

```pinned
station_version: 0.03
frame_format_version: 10
session_rungs: 3,10,13,11,2,12,0,15,8,9,7,4,14,5,6
anchor_rung: 3
anchor_k_bits: 972
rung0_k_bits: 1458
max_frame_airtime_s: 15.0
max_burst_frames: 16
sack_width: 8
turnaround_seed_s: 0.5
listen_guard_s: 1.0
max_burst_retries: 6
lead_silence_s: 0.3
tail_silence_s: 0.1
default_adaptive: on
default_chase: on
default_t2: off
default_compression: on
```
