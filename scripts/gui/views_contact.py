"""The Contact tab: Send, Answer calls, the link and band cards, the feed.

A mixin of :class:`operator_views.OperatorConsole` (UI review A5: one view file per page); ``self.s`` is the
console's :class:`views_common.Shared`. Moved verbatim from ``operator_views.py``.
"""
from __future__ import annotations

from views_common import (ContactView, EXIT_BANNERS, EXIT_PTT_UNVERIFIED, EXIT_WATCHDOG, MAX_PAYLOAD_BYTES, PHASE_TEXT,
                          PayloadError, STATION_API_PORT, build_monitor, check_payload, config_problems, current_dial,
                          datadir, html_escape, inbox, inbox_dir, known_calls, local_time, peer_plan_note, read_set,
                          run, rung_family, station_options, station_state, take_pending, time, ui)  # noqa: F401


class ContactPage:
    # ================================================================== CONTACT
    def build_contact(self) -> None:
        s = self.s
        form = {"message": "", "source": "", "target": "", "file": None}
        take_pending(s, form)

        with ui.row().classes("w-full gap-3 no-wrap items-stretch pane-fill op-row"):
            # ── left: the station, then Send (owner 2026-12-06, the WSJT-X model: listening from the moment the
            #    software is on; a transmission is Send, or an answer while Answer calls is on) ───────────────────
            left = ui.column().classes("op-left gap-1 pane-fill")
            with left:
                ui.html('<span class="n">01</span><i class="ph ph-radio"></i>Station',
                        sanitize=False).classes("card-head").mark("contact-station-head")
                st_line = ui.html("", sanitize=False).classes("station-state").mark("contact-station-state")
                st_detail = ui.label("").classes("text-xs text-gray-400 clip w-full").mark("contact-station-detail")
                # Wraps instead of squeezing (2026-12-07: at 1024-1366 px "Answer calls" broke over two lines and the
                # button rode over the divider below): the switch keeps its label on one line, the button drops under it.
                with ui.row().classes("items-center w-full gap-x-2 gap-y-1 wrap station-ctl-row"):
                    answer = ui.switch("Answer calls", value=s.answering).classes("nowrap-label").mark("contact-answer") \
                        .tooltip("On: the station transmits to answer anyone who calls it")
                    ui.space()
                    restart_btn = ui.button("Start station", icon="ph-power").props("dense") \
                        .classes("btn-primary").mark("contact-restart")
                ui.separator().classes("my-1")
                # unnumbered: it sits inside card 01, and 02 is the Link card (fresh-eyes UI review 2026-12-08)
                ui.html('<i class="ph ph-paper-plane-tilt"></i>Send', sanitize=False).classes("card-head")
                body = ui.column().classes("w-full gap-1 flex-1 pane-scroll pr-1")
            with body:
                # capitals as typed (callsigns are written in capitals; the station upper-cases them anyway), the
                # calls this station has worked offered (Tab completes; the recent row fills it), and whose band plan
                # the called station answers to on this dial (owner 2026-12-06)
                target = ui.input("to", placeholder="callsign", autocomplete=known_calls(s)) \
                    .bind_value(form, "target").classes("w-full call-input") \
                    .props("dense autocapitalize=characters spellcheck=false").mark("contact-target")

                def upper(e) -> None:
                    v = e.value or ""
                    if v != v.upper():
                        target.value = v.upper()
                target.on_value_change(upper)
                recent_row = ui.row().classes("w-full items-center gap-1 recent-calls").mark("contact-recent")
                peer_note = ui.label("").classes("text-xs clip w-full").mark("contact-peer-plan")
                seen_calls = {"calls": None, "note": None}

                def recent_tick() -> None:
                    calls = known_calls(s)
                    if calls != seen_calls["calls"]:
                        seen_calls["calls"] = calls
                        target.set_autocomplete(calls)
                        recent_row.clear()
                        with recent_row:
                            for c in calls[:5]:
                                ui.button(c, on_click=lambda _e=None, c=c: target.set_value(c)) \
                                    .props("flat dense no-caps").classes("recent-call")
                        recent_row.set_visibility(bool(calls))
                    level, text = peer_plan_note(form["target"], current_dial(s))
                    if (level, text) != seen_calls["note"]:
                        seen_calls["note"] = (level, text)
                        peer_note.text = ("✓ " if level == "ok" else "⚠ " if level == "warn" else "") + text
                        peer_note.tooltip("A call shows where it is licensed; a station operating abroad follows "
                                          "the rules where it is.")
                        peer_note.classes(replace="text-xs clip w-full " + {"ok": "sem-ok", "warn": "sem-warn"}
                                          .get(level, "text-gray-400"))
                recent_tick()
                ui.timer(1.0, recent_tick)
                # Messages' Resend and Reply land here after the page was built (this view is built once, so
                # reading them only at build left the form empty until a reload)
                ui.timer(0.3, lambda: take_pending(s, form))
                ui.textarea("message", placeholder="text to send") \
                    .bind_value(form, "message").classes("w-full").mark("contact-message") \
                    .props('autogrow input-style="max-height:120px"')

                async def on_upload(e) -> None:
                    data = await e.file.read()
                    try:
                        form["file"] = check_payload(data)
                        form["source"] = e.file.name
                        ui.notify(f"Attached {e.file.name}, {len(data):,} B", type="positive")
                    except PayloadError as err:
                        ui.notify(str(err), type="negative")
                    uploader.reset()
                # The Quasar uploader is a bright blue panel with its own file list — off
                # the theme and 110 px tall. Hidden here, opened by an ordinary button.
                uploader = ui.upload(auto_upload=True, max_file_size=MAX_PAYLOAD_BYTES,
                                     on_upload=on_upload,
                                     on_rejected=lambda: ui.notify(
                                         f"over the {MAX_PAYLOAD_BYTES:,}-byte limit",
                                         type="negative")) \
                    .classes("hidden")
                with ui.row().classes("w-full items-center no-wrap gap-2"):
                    ui.button("Attach file…", icon="ph-paperclip",
                              on_click=lambda: uploader.run_method("pickFiles")) \
                        .props("dense").classes("shrink-0").mark("contact-attach")
                    ui.button(icon="ph-x", on_click=lambda: form.update(file=None, source="")) \
                        .props("flat dense").classes("shrink-0").tooltip("drop the file") \
                        .bind_visibility_from(form, "file", backward=lambda f: f is not None)
                    size = ui.label("").classes("text-xs text-gray-400 clip")

                def size_tick() -> None:
                    if form["file"] is not None:
                        size.text = f"{len(form['file']):,} bytes · {form['source']}"
                        return
                    n = len(form["message"].encode("utf-8"))
                    size.text = f"{n:,} bytes" if n else ""
                ui.timer(0.5, size_tick)
            with left:
                with ui.row().classes("items-center gap-2 pt-1"):
                    start_btn = ui.button("Send", icon="phb-paper-plane-tilt").classes("btn-primary") \
                        .mark("contact-start")
                    stop_btn = ui.button("Stop", icon="ph-stop").mark("contact-stop") \
                        .tooltip("End the call or transfer in progress")
                why = ui.label("").classes("text-xs sem-warn").mark("contact-why")
                rig_note = ui.label("").classes("text-xs sem-warn").mark("contact-rig-silent")
                opts_note = ui.label("").classes("text-xs text-gray-400 cursor-pointer") \
                    .mark("contact-options") \
                    .on("click", lambda: self.tabs.set_value(self.tab_ids["options"]))
                with ui.column().classes("w-full gap-1 p-3 mt-1 hazard") as banner:
                    banner_text = ui.label().classes("text-xs font-mono sem-bad")
                    ui.label("Only once the radio is on receive: this stops the station without its own "
                             "transmitter-off step.").classes("text-xs")
                    force_btn = ui.button("Stop the station now",
                                          icon="ph-warning-octagon").classes("btn-danger")
                banner.visible = False

            # ── middle: the link ────────────────────────────────────────────
            with ui.column().classes("op-mid gap-1 pane-fill"):
                ui.html('<span class="n">02</span><i class="ph ph-link-simple"></i>Link',
                        sanitize=False).classes("card-head")
                phase = ui.label("Idle").classes("text-2xl phase").mark("contact-phase")
                detail = ui.label("").classes("text-sm")
                robust_note = ui.label("Weak signal: sending at a slow, robust speed").classes("text-xs sem-warn") \
                    .mark("contact-robust-note")
                robust_note.visible = False
                cells = {}
                # evo2's link card (owner 2026-12-06): three readings, the acknowledged share as the one big number,
                # the dotted bar and the turns, then the rest as a quiet list
                with ui.element("div").classes("kpis w-full mt-1"):
                    for key, lab, glyph in (("rate", "Rate", "ph-gauge"), ("snr_rx", "You hear them", "ph-ear"),
                                            ("snr_peer", "They hear you", "ph-speaker-high")):
                        with ui.column().classes("kpi gap-0 min-w-0"):
                            cells[key] = ui.label("—").classes("kpi-v clip")
                            if key.startswith("snr"):
                                cells[key].tooltip("SNR in 4 kHz")
                            cells[key + "_sub"] = ui.html(f'<i class="ph {glyph}"></i>{lab}',
                                                          sanitize=False).classes("kpi-l")
                with ui.row().classes("items-baseline gap-3 no-wrap w-full mt-2 min-w-0"):
                    big = ui.label("—").classes("big-num shrink-0").style("font-size:52px")
                    cells["progress"] = ui.label("").classes("text-xs text-gray-400 clip")
                pbar = ui.html('<div class="dotbar"><b style="width:0%"></b></div>', sanitize=False) \
                    .classes("w-full")
                ribbon = ui.html("", sanitize=False).classes("w-full ribbon mt-1")
                with ui.grid(columns=2).classes("w-full gap-x-4 gap-y-0 text-sm mt-2 facts"):
                    for key, lab in (("peer", "Peer"), ("outcome", "Result")):
                        ui.label(lab).classes("text-gray-400 lbl")
                        cells[key] = ui.label("—").classes("font-mono")
                # the last received message, always (owner 2026-12-06: "it should always show the last received
                # message prominently"): the inbox's newest delivery, unread until opened
                with ui.column().classes("w-full gap-1 mt-3 rx-msg").mark("contact-rx-msg") as rx_box:
                    with ui.row().classes("w-full items-center no-wrap gap-2"):
                        rx_head = ui.html("", sanitize=False).classes("card-head grow min-w-0")
                        rx_open = ui.button("Open", icon="ph-arrow-square-out").props("flat dense") \
                            .mark("contact-rx-open")
                    rx_text = ui.label("").classes("msg-body rx-big clamp3 whitespace-pre-wrap") \
                        .mark("contact-rx-text")
                rx_box.visible = False
                rx_key: dict = {"key": None}

                def open_rx() -> None:
                    if rx_key["key"]:
                        s.open_message = rx_key["key"]
                        self.tabs.set_value(self.tab_ids["messages"])
                rx_open.on_click(open_rx)

                def rx_tick() -> None:
                    d = inbox_dir(s)
                    got = next((m for m in inbox.list_received(d, include_undelivered=False)
                                if m.sidecar is not None), None) if d.is_dir() else None
                    rx_box.visible = got is not None
                    if got is None:
                        return
                    unread = got.sidecar.name not in read_set(s)
                    who = got.meta.get("peer_callsign") or "—"
                    rx_head.content = (f'<span class="udot{" on" if unread else ""}"></span>'
                                       f'<i class="ph ph-envelope-simple{"" if unread else "-open"}"></i>'
                                       f'Last received<span class="act">{who} · {local_time(got.meta.get("utc"))}'
                                       f'</span>')
                    rx_box.classes(replace="w-full gap-1 mt-3 rx-msg" + (" unread" if unread else ""))
                    if rx_key["key"] != got.sidecar.name:
                        rx_key["key"] = got.sidecar.name
                        rx_text.text = got.preview(600)
                rx_tick()
                ui.timer(2.0, rx_tick)
                # the activity list: what the station is doing, step by step, the step under way with a clock (owner
                # 2026-12-06); the raw output stays below, folded
                with ui.column().classes("w-full gap-0 mt-2 activity"):
                    act_html = ui.html("", sanitize=False).classes("w-full").mark("contact-activity")
                with ui.expansion("Raw output",
                                  icon="ph-terminal-window").classes("w-full flex-1 min-h-0"):
                    feed = ui.log(max_lines=3000).classes("w-full font-mono h-64")

            # ── right: the band ────────────────────────────────────────────
            with ui.column().classes("op-right pane-fill"):
                class _MonCfg:   # monitor.py reads audio_mode / audio_device
                    @property
                    def audio_mode(self):
                        return "device" if s.cfg.audio_device.strip().split(",")[0].isdigit() \
                            else "auto"

                    @property
                    def audio_device(self):
                        d = s.cfg.audio_device.strip().split(",")[0]
                        return int(d) if d.isdigit() else None
                mon = build_monitor(_MonCfg(), on_needs_audio=lambda: not (s.ctl.running
                                                                           or s.view_only),
                                    remote_port=lambda: STATION_API_PORT if s.ctl.running else None,
                                    always_on=True)

        # ------------------------------------------------------------ behaviour
        state = {"last_rc_shown": None, "feed_seen": 0, "key": None, "t0": time.monotonic()}

        async def start() -> None:
            """Send: the always-on station calls the partner with this message."""
            if self._blocked():
                return
            msg = form["file"] if form["file"] is not None else form["message"].encode("utf-8")
            if not msg:
                ui.notify("Write a message first", type="warning")
                return
            try:
                r = await run.io_bound(lambda: s.ctl.send(form["target"], msg,
                                                          source_name=form["source"] or "typed text"))
            except (PayloadError, ValueError) as e:
                r = {"ok": False, "error": str(e)}
            if not r.get("ok"):
                ui.notify(r.get("error") or "not sent", type="negative", multi_line=True)
                return
            state["feed_seen"] = 0
            feed.clear()
            banner.visible = False
            state["last_rc_shown"] = None

        async def stop() -> None:
            await run.io_bound(s.ctl.cancel)

        async def on_answer(e) -> None:
            s.answering = bool(e.value)
            datadir.save_state(answering=s.answering)
            await run.io_bound(lambda: s.ctl.set_answering(s.answering_live()))
        answer.on_value_change(on_answer)

        async def restart() -> None:
            if self._blocked():
                return
            r = await run.io_bound(s.start_station)
            if r:
                ui.notify(r, type="negative", multi_line=True)
        restart_btn.on_click(restart)

        def mon_follow() -> None:
            # the band runs whenever the station does (the WSJT-X model): it follows the station's own capture
            if mon is None or s.view_only:
                return
            if s.ctl.running and mon.remote is None:
                mon.ui_start()
            elif not s.ctl.running and mon.remote is not None:
                mon.ui_stop()
        ui.timer(1.0, mon_follow)

        async def force() -> None:
            res = await run.io_bound(s.ctl.force_kill)
            if res:
                ui.notify(f"force-kill: {res.outcome}", type="warning")
            banner.visible = s.ctl.running

        start_btn.on_click(start)
        stop_btn.on_click(stop)
        force_btn.on_click(force)

        def tick() -> None:
            v: ContactView | None = s.ctl.view
            running = s.ctl.running
            # the station's state, always shown (owner 2026-12-06: "be more clear about the state the station is in")
            key, title, det, dot = station_state(s, v)
            if key != state["key"]:
                state.update(key=key, t0=time.monotonic())
                # a stopped station's reason is a sentence (U5): it wraps rather than being cut at the card's edge
                st_detail.classes(remove="clip") if key == "off" else st_detail.classes(add="clip")
            secs = int(time.monotonic() - state["t0"])
            st_line.content = f'<span class="dot {dot}"></span>{title}'
            st_detail.text = det + (f" · {secs} s" if key in ("starting", "contact", "tx") else "")
            restart_btn.visible = not running and not s.view_only
            busy = key in ("contact", "tx")
            start_btn.set_enabled(key == "listening")
            stop_btn.set_enabled(busy)
            probs = config_problems(s.cfg)
            # Send is enabled only while the station listens; a greyed Send says why (fresh-eyes UI review 2026-12-08:
            # a message typed while the station was off did nothing and looked broken).
            why.text = ((probs[0][:1].upper() + probs[0][1:]) if probs and not running else
                        "Start the station to send" if key == "off" and not s.view_only else
                        "Starting: Send is ready in a few seconds" if key == "starting" else "")
            ch = s.options_changed()
            opts_note.text = ("" if not ch else
                              f"{len(ch)} option{'s' if len(ch) > 1 else ''} changed: "
                              + ", ".join(station_options.entry(o)["title"] for o in ch))
            opts_note.classes(replace="text-xs cursor-pointer " +
                              ("sem-bad" if any(o["dest"] in ("allow_voice_mode",)
                                                for o in ch) else "text-gray-400"))
            if v is None:
                return
            phase.text = PHASE_TEXT.get(v.phase, v.phase.upper())
            phase.classes(replace="text-2xl phase " + (
                "sem-ok" if v.phase in ("delivered", "received") else
                "sem-bad" if v.phase in ("failed", "refused") else ""))
            detail.text = v.detail
            cells["peer"].text = v.peer or "—"
            if v.info_bps is not None:
                cells["rate"].text = (f"{v.info_bps:,.0f}" if v.info_bps >= 10 else f"{v.info_bps:.2f}") + " bps"
                cells["rate"].tooltip(f"rung {v.rung}, {rung_family(v.rung)}" if v.rung is not None else "")
            else:
                cells["rate"].text = "—"
            # the KPI carries the number, the label its unit (the card's third clipped "+14.4 dB@…", 2026-12-06)
            # SNR in 4 kHz (the project's reference bandwidth), the unit on the value, the label one line
            cells["snr_rx"].text = "—" if v.snr_rx_db is None else f"{v.snr_rx_db:+.1f} dB"
            cells["snr_peer"].text = "—" if v.snr_peer_db is None else f"{v.snr_peer_db:+.1f} dB"
            cells["snr_peer_sub"].content = '<i class="ph ph-speaker-high"></i>they hear you'
            robust_note.visible = v.robust_only and not v.finished
            if v.progress is not None:
                # Bytes on air: the stream after compression and framing, so it differs from the message's size
                # (bench 2026-12-06: a 61-byte text showed "49 / 49 bytes").
                big.text = f"{100 * v.progress:.0f}%"
                cells["progress"].text = (f"acknowledged · {v.stream_acked or 0:,} / {v.stream_bytes:,} "
                                          "bytes on air")
            elif v.role == "responder" and v.finished and v.delivered_bytes:
                # the message's size, as the result reads (bench 2026-12-06: 66 on air beside "71 B")
                big.text = f"{v.delivered_bytes:,}"
                cells["progress"].text = "bytes received"
            elif v.role == "responder" and v.rx_frontier:
                big.text = f"{v.rx_frontier:,}"
                cells["progress"].text = "bytes received"
            else:
                big.text = "—"
                cells["progress"].text = ""
            if v.role == "initiator" and v.finished and v.stream_bytes:
                # the sender's figure is what the peer acknowledged; the record's delivered_bytes counts what
                # it received back, 0 on a one-way send (History showed "delivered, 0 bytes", 2026-12-06)
                integ = {"verified": " ✓", "failed": " · integrity failed"}.get(v.integrity, "")
                cells["outcome"].text = f"{v.stream_acked or 0:,} / {v.stream_bytes:,} B acked{integ}"
            elif v.delivered_bytes is not None:
                gp = f" · {v.goodput_bps:.0f} bps" if v.goodput_bps else ""
                integ = {"verified": " ✓", "failed": " · integrity failed"}.get(v.integrity, "")
                cells["outcome"].text = f"{v.delivered_bytes} B{gp}{integ}"
            else:
                cells["outcome"].text = "—"
            red = getattr(s.ctl, "reducer", None)
            acts = list(red.activity)[-12:] if red is not None else []
            cur = red.current if red is not None else None
            sig = (len(red.activity) if red is not None else 0, id(cur))
            if sig != state.get("act_sig") or cur is not None:
                state["act_sig"] = sig
                rows = []
                for a in acts:
                    hhmmss = time.strftime("%H:%M:%S", time.localtime(a["wall"]))
                    rows.append(f'<div class="act {a["kind"]}"><span class="ts">{hhmmss}</span>'
                                f'<span class="tx">{html_escape(a["text"])}</span></div>')
                if cur is not None:
                    el = max(0.0, time.monotonic() - cur["since"])
                    rows.append(f'<div class="act now"><span class="ts"><i class="ph ph-circle-notch spin"></i>'
                                f'</span><span class="tx">{html_escape(cur["text"])}…</span>'
                                f'<span class="el">{el:.0f} s</span></div>')
                act_html.content = ("".join(rows)
                                    or '<div class="act idle"><span class="tx">Nothing yet</span></div>')
            pct = 0 if v.progress is None else round(100 * v.progress)
            pbar.content = f'<div class="dotbar"><b style="width:{pct}%"></b></div>'
            # the turns as dotted bars: our key-downs in the accent, windows that heard something in the text
            # tone, empty windows as track; the rung rides in the tooltip
            ribbon.content = "".join(
                f"<span class='rb {'tx' if d == 'TX' else 'rx' if ok else 'nil'}' "
                f"title='{d}{'' if not isinstance(r, int) else ' · rung ' + str(r)}'></span>"
                for d, r, ok in v.turns[-24:])
            # feed
            lines = list(s.ctl.feed)
            if len(lines) < state["feed_seen"]:
                state["feed_seen"] = 0
            for ln in lines[state["feed_seen"]:]:
                feed.push(ln)
            state["feed_seen"] = len(lines)
            # notices (toasts for this client); a sleep since the last tick is one (U12)
            s.ctl.check_sleep()
            while s.ctl.notices:
                kind, text = s.ctl.notices.popleft()
                ui.notify(text, type=kind)
            # PTT hazards
            rc = s.ctl.exit_rc
            # a rig that never answered and was never keyed is a warning, not a transmitter hazard
            rig_note.text = v.ptt_alarm if v.rig_silent else ""
            if (v.ptt_alarm or rc in (EXIT_PTT_UNVERIFIED, EXIT_WATCHDOG)) and not v.rig_silent \
                    and state["last_rc_shown"] != (rc, v.ptt_alarm):
                state["last_rc_shown"] = (rc, v.ptt_alarm)
                banner_text.text = v.ptt_alarm or EXIT_BANNERS.get(rc, "")
                banner.visible = True
        ui.timer(0.2, tick)
