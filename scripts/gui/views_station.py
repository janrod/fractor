"""The Station tab: the station's cards, in order (identity to display), and Save.

A mixin of :class:`operator_views.OperatorConsole` (UI review A5: one view file per page); ``self.s`` is the
console's :class:`views_common.Shared`. Moved verbatim from ``operator_views.py``.
"""
from __future__ import annotations

from views_common import (DISPLAY_SIZES, JURISDICTIONS, MANUAL_DRIVE_WARNING, PALETTES, PRESET_NOTES, PTT_METHODS,
                          TNC_PORT, _antenna_options, _callsign_verdict, _card_head, _fastest_mode, _head_html,
                          _typeable, audio_options, config_store, datadir, dial_ranges, discovery, drive_summary,
                          fields, json, palette_choice, parse_mhz, readiness, rig_profile, run, set_palette_choice,
                          time, ui)  # noqa: F401


class StationPage:
    # ================================================================== STATION
    def build_station(self) -> None:
        s = self.s
        cfg = s.cfg
        self._step_titles: dict = {}
        with ui.column().classes("w-full gap-2 pane-scroll pane-fill pr-1"):
            # Unsaved edits, said at the top (fresh-eyes UI review 2026-12-08: the only Save sat below every card, and an
            # edit took effect in this console before it was saved and was lost on a restart).
            with ui.row().classes("w-full items-center gap-2 no-wrap unsaved-bar").mark("station-unsaved") as unsaved:
                ui.icon("ph-pencil-simple").classes("sem-warn")
                ui.label("Unsaved changes").classes("text-sm grow")
                ui.button("Discard", icon="ph-arrow-counter-clockwise", on_click=self._discard) \
                    .props("flat dense").tooltip("Back to the saved station file")
                ui.button("Save", icon="ph-floppy-disk", on_click=self._save).props("dense").classes("btn-primary")
            unsaved.visible = False

            def unsaved_tick() -> None:
                try:
                    unsaved.visible = config_store.load() != cfg
                except OSError:
                    unsaved.visible = False
            ui.timer(0.5, unsaved_tick)
            if cfg.needs_wizard:
                with ui.card().classes("w-full"):
                    ui.label("Set up your station").classes("text-sm font-bold")
                    ui.label("Fill in each card, then Save.").classes("text-xs")
            # UI review U8: one column in the cards' own order (two columns read 01, 02, 04, 08 down the left and 03, 05,
            # 06, 07 down the right), at a width a form reads well at
            with ui.column().classes("w-full gap-2").style("max-width:880px").mark("station-cards"):
                self._identity_card()
                self._antenna_card()
                self._rig_card()
                self._audio_card()
                self._txlevel_card()
                self._selftest_card()
                with ui.card().classes("w-full"):
                    _card_head("07", "ph-envelope-simple", "Pat")
                    ui.label(f"varahf addr localhost:{TNC_PORT}").classes("text-xs font-mono") \
                        .mark("station-pat-config")
                self._display_card()
            def tick_steps() -> None:
                for lbl, base, done in self._step_titles.values():
                    state = done()
                    # the evo2 card head: a complete step gets the success dot, an open one the idle ring, and a step
                    # filled in but not yet tested (the rig before its PTT test) a hollow green ring: green meant
                    # "filled in" and read as "working" (fresh-eyes UI review 2026-12-08, owner GO)
                    cls = "set" if state == "set" else ("ok" if state else "idle")
                    tip = {"set": "set, not yet tested: run PTT test", "ok": "done", "idle": "to do"}[cls]
                    lbl.content = base + f'<span class="act" title="{tip}"><span class="dot {cls}"></span></span>'
            tick_steps()
            ui.timer(0.5, tick_steps)
            with ui.row().classes("items-center gap-3"):
                ui.button("Save", icon="ph-floppy-disk", on_click=self._save) \
                    .classes("btn-primary").tooltip(str(config_store.dotenv_path()))

    def _discard(self) -> None:
        """Every Station field back to the saved file (the console's bound controls follow)."""
        saved = config_store.load()
        for f in fields(saved):
            setattr(self.s.cfg, f.name, getattr(saved, f.name))
        ui.notify("Back to the saved station", type="info")

    def _save(self) -> None:
        if self._in_contact():
            return
        config_store.save(self.s.cfg)
        # the always-on station runs on the saved config: restart it (PTT-safe stop, then start)
        err = self.s.restart_station() if not self.s.view_only else None
        ui.notify(err or "Saved; the station restarted", type="warning" if err else "positive")
        if not self.s.cfg.needs_wizard:
            self.tabs.set_value(self.tab_ids["contact"])

    def _identity_card(self) -> None:
        cfg = self.s.cfg
        with ui.card().classes("w-full"):
            t = _card_head("01", "ph-identification-card", "Identity")
            self._step_titles["identity"] = (t, _head_html("01", "ph-identification-card", "Identity"),
                                             lambda: _callsign_verdict(cfg.callsign)[0])
            with ui.row().classes("w-full no-wrap gap-2"):
                ui.input("callsign", placeholder="e.g. JA1XYZ").bind_value(cfg, "callsign") \
                    .classes("grow").props("autocapitalize=characters")
                ui.input("grid", placeholder="PM95").bind_value(cfg, "grid").classes("w-28")
            verdict = ui.label().classes("text-xs")

            def tick():
                ok, text = _callsign_verdict(cfg.callsign)
                verdict.text = ("✓ " if ok else "✗ ") + text
                verdict.classes(replace="text-xs " + ("sem-ok" if ok else "sem-bad"))
            tick()
            ui.timer(0.5, tick)
            # Whose band plan the station's keying interlock applies (radio/jurisdictions.py).
            plans = {"": "Not set (strictest)",
                     "JA": "Japan (JARL plan)"}
            plans.update({k: j.name for k, j in JURISDICTIONS.items()})
            if cfg.jurisdiction and cfg.jurisdiction not in plans:
                plans[cfg.jurisdiction] = f"{cfg.jurisdiction} (unknown)"

            def classes_for(code: str) -> dict:
                j = JURISDICTIONS.get((code or "").upper())
                return {"": "—"} | ({c: c for c in j.classes} if j else {})
            with ui.row().classes("w-full no-wrap gap-2"):
                plan = ui.select(plans, label="band plan") \
                    .bind_value(cfg, "jurisdiction").classes("grow").mark("station-jurisdiction")
                lic = ui.select(classes_for(cfg.jurisdiction), label="licence class") \
                    .bind_value(cfg, "licence_class").classes("w-40").mark("station-licence")
                lic.bind_visibility_from(cfg, "jurisdiction",
                                         backward=lambda c: (c or "").upper() in JURISDICTIONS)

            def on_plan(_=None) -> None:
                opts = classes_for(cfg.jurisdiction)
                lic.set_options(opts, value=cfg.licence_class if cfg.licence_class in opts else "")
            plan.on_value_change(on_plan)

    def _antenna_card(self) -> None:
        cfg = self.s.cfg
        with ui.card().classes("w-full"):
            t = _card_head("02", "ph-cell-tower", "Antenna")
            self._step_titles["antenna"] = (t, _head_html("02", "ph-cell-tower", "Antenna"), lambda: bool(cfg.antenna))
            opts = _antenna_options()
            if cfg.antenna not in opts:          # a hand-typed .env value the UI does not know
                opts[cfg.antenna] = f"{cfg.antenna} (unknown)"
            ui.select(opts, label="connected now") \
                .bind_value(cfg, "antenna").classes("w-full")

    def _rig_card(self) -> None:
        s, cfg = self.s, self.s.cfg
        with ui.card().classes("w-full"):
            title = _card_head("03", "ph-radio", "Rig")
            def rig_step():
                filled = bool(cfg.ptt_method == "vox" or ((cfg.rig_port or cfg.ptt_port)
                                                          and (cfg.rig_model or cfg.ptt_method.startswith("serial"))))
                if not filled:
                    return False
                if cfg.ptt_method == "vox":
                    return True                      # nothing to test (readiness says the same)
                st = datadir.load_state()
                t = st.get("ptt_tested_at")
                tested = (st.get("ptt_tested_sig") == readiness.rig_signature(cfg) and t is not None
                          and time.time() - float(t) <= readiness.PTT_TEST_VALID_S)
                return True if tested else "set"
            self._step_titles["rig"] = (title, _head_html("03", "ph-radio", "Rig"), rig_step)

            # ---- the radio: one choice fills the connection ------------------------
            def radio_options() -> dict:
                opts = {"": "—"}
                for num, p in rig_profile.PROVEN.items():
                    gap = rig_profile.hamlib_gap(num, s.rig_models, s.rigctl_version)
                    opts[str(num)] = p["name"] + (f"  ·  {gap}" if gap else "")
                for m in s.rig_models:
                    key = str(m.number)
                    if key not in opts:
                        opts[key] = f"{m.mfg} {m.model}  ·  Hamlib {m.number}"
                if cfg.rig_model and cfg.rig_model not in opts:
                    opts[cfg.rig_model] = f"Hamlib {cfg.rig_model}"
                opts["serial-rts"] = "No CAT, RTS PTT"
                opts["vox"] = "No CAT, VOX"
                return opts

            current = ("vox" if cfg.ptt_method == "vox" else
                       "serial-rts" if cfg.ptt_method.startswith("serial") else cfg.rig_model)
            radio = {"choice": current}
            radio_sel = _typeable(ui.select(radio_options(), label="radio", with_input=True,
                                            value=current).classes("w-full").props("dense")) \
                .mark("rig-radio")
            note = ui.label("").classes("text-xs sem-warn")
            with ui.row().classes("w-full items-center no-wrap gap-2"):
                port_sel = _typeable(ui.select({"": "— none —", **({cfg.rig_port: cfg.rig_port}
                                                                   if cfg.rig_port else {})},
                                               label="serial port", new_value_mode="add-unique",
                                               with_input=True)).bind_value(cfg, "rig_port") \
                    .classes("grow min-w-0").props("dense")
                scan_btn = ui.button("Scan", icon="ph-magnifying-glass").props("dense").classes("shrink-0") \
                    .tooltip("Find ports and sound cards")
            # Every bound select carries an explicit "" option: with no matching option NiceGUI
            # writes None, the config coerces it back to "", and the binding ping-pongs.

            # ---- what the station will be told, in one line; edit on demand --------
            with ui.row().classes("w-full items-center no-wrap gap-2"):
                ui.icon("ph-plug").classes("text-gray-400 shrink-0")
                summ = ui.label("").classes("font-mono text-xs clip grow").mark("rig-summary")
                src = ui.label("").classes("text-xs text-gray-400 shrink-0")
            with ui.expansion("Connection", icon="ph-plugs") \
                    .classes("w-full").props("dense"):
                with ui.row().classes("w-full no-wrap gap-2"):
                    ui.input("Hamlib model").bind_value(cfg, "rig_model") \
                        .classes("w-28").props("dense")
                    _typeable(ui.select({"": "default", **{b: b for b in
                               ("4800", "9600", "19200", "38400", "57600", "115200")}},
                              label="baud", new_value_mode="add-unique")) \
                        .bind_value(cfg, "rig_baud").classes("w-28").props("dense")
                    ui.input("CI-V", placeholder="default").bind_value(cfg, "civaddr") \
                        .classes("w-28").props("dense")
                    ui.input("data mode", placeholder="PKTUSB").bind_value(cfg, "set_mode") \
                        .classes("grow").props("dense")
                with ui.row().classes("w-full no-wrap gap-2"):
                    if cfg.ptt_method not in PTT_METHODS:
                        cfg.ptt_method = "rig"
                    ui.select(PTT_METHODS, label="PTT").bind_value(cfg, "ptt_method") \
                        .classes("grow").props("dense")
                    ui.input("separate PTT port", placeholder="same as CAT") \
                        .bind_value(cfg, "ptt_port").classes("grow").props("dense")
            with ui.row().classes("items-center gap-2"):
                cat_btn = ui.button("Test CAT", icon="ph-plugs-connected")
                ptt_btn = ui.button("PTT test", icon="ph-broadcast").classes("btn-danger") \
                    .tooltip("Keys the transmitter briefly, into a dummy load or a clear frequency")
            info = ui.label("").classes("font-mono text-xs clip w-full")
            self._freq_row()

            def refresh_summary() -> None:
                summ.text = rig_profile.summary(cfg)
                summ.tooltip(summ.text)
            refresh_summary()
            ui.timer(0.5, refresh_summary)

            async def on_radio(e) -> None:
                v = e.value or ""
                note.text = ""
                if v == "vox":
                    cfg.ptt_method, cfg.rig_model = "vox", ""
                    note.text = PRESET_NOTES["VOX (no PTT line)"]
                    src.text = ""
                    return
                if v == "serial-rts":
                    cfg.ptt_method, cfg.rig_model = "serial-rts", ""
                    note.text = PRESET_NOTES["Interface with RTS PTT, no CAT"]
                    src.text = ""
                    return
                if not v.isdigit():
                    return
                cfg.rig_model = v
                caps = None
                if int(v) not in rig_profile.PROVEN:
                    src.text = "reading Hamlib…"
                    caps = await run.io_bound(discovery.dump_caps, v)   # no radio involved
                prof = rig_profile.profile_for(int(v), caps)
                for k, val in prof.values.items():
                    setattr(cfg, k, val)
                note.text = prof.note
                gap = rig_profile.hamlib_gap(v, s.rig_models, s.rigctl_version)
                if gap:
                    note.text = f"Model {v}: {gap}. The station cannot start on this radio until Hamlib is updated."
                kinds = set(prof.source.values())
                src.text = ("proven settings" if kinds == {"proven"} else
                            "from Hamlib's table" if "hamlib" in kinds else "Hamlib defaults")
                refresh_summary()
            radio_sel.on_value_change(on_radio)

            def models_loaded() -> None:
                if s.rig_models and len(radio_sel.options) < 10:
                    radio_sel.options = radio_options()
                    radio_sel.update()
                    gap = rig_profile.hamlib_gap(cfg.rig_model, s.rig_models, s.rigctl_version)
                    if gap and not note.text:
                        note.text = (f"Model {cfg.rig_model}: {gap}. The station cannot start on this radio "
                                     "until Hamlib is updated.")
            ui.timer(1.0, models_loaded)

            async def do_scan() -> None:
                if self._blocked():
                    return
                scan_btn.disable()
                try:
                    s.scan = await run.io_bound(discovery.scan_all)
                    port_sel.options = {"": "— none —", **{
                        p.device: f"{'★ ' if p.device == s.scan.suggested_serial else ''}"
                                  f"{p.device} — {p.description}" for p in s.scan.serial}}
                    if cfg.rig_port and cfg.rig_port not in port_sel.options:
                        port_sel.options[cfg.rig_port] = cfg.rig_port
                    if not cfg.rig_port and s.scan.suggested_serial:
                        cfg.rig_port = s.scan.suggested_serial
                    port_sel.update()
                    info.text = (f"{len(s.scan.serial)} serial ports, {len(s.scan.audio)} audio "
                                 f"devices, {s.scan.rigctl_version or 'rigctl NOT FOUND'}")
                    self._refresh_audio_options()
                finally:
                    scan_btn.enable()

            async def do_cat() -> None:
                if self._blocked():
                    return
                cat_btn.disable()
                try:
                    if s.ctl.running:
                        # the station owns the rig: ask it (its check, between contacts; nothing keys)
                        r = await run.io_bound(s.ctl.station_check)
                        d = {"ok": bool(r.get("dial_hz")), "freq_hz": r.get("dial_hz"), "mode": r.get("mode"),
                             "detail": r.get("error") or "; ".join(r.get("problems") or [])}
                    else:
                        d = await run.io_bound(readiness.read_dial, cfg)
                finally:
                    cat_btn.enable()
                s.dial = d
                if d.get("ok") and d.get("freq_hz"):
                    info.text = f"{d['freq_hz'] / 1e6:.6f} MHz  {d.get('mode') or ''}"
                    ui.notify("CAT OK", type="positive")
                else:
                    info.text = str(d.get("detail") or "no answer")
                    ui.notify("CAT failed", type="negative")

            with ui.dialog() as confirm, ui.card():
                ui.label("Key the transmitter for 0.5 s?").classes("font-bold")
                ui.label("Into a dummy load or a clear frequency.").classes("text-xs")
                with ui.row():
                    ui.button("Key it", color="red", on_click=lambda: confirm.submit(True))
                    ui.button("Cancel", on_click=lambda: confirm.submit(False))

            async def do_ptt() -> None:
                if self._blocked():
                    return
                if not await confirm:
                    return
                ptt_btn.disable()
                try:
                    if s.ctl.running:
                        r = await run.io_bound(s.ctl.station_ptt_test)
                        ok = bool(r.get("ok"))
                        msg = ("PTT keyed and released" if ok else f"PTT test: {r.get('error') or 'failed'}")
                    else:
                        ok, msg = await run.io_bound(readiness.guarded_ptt_test, cfg)
                finally:
                    ptt_btn.enable()
                info.text = msg
                ui.notify(msg, type="positive" if ok else "negative")
                if ok:
                    datadir.save_state(ptt_tested_at=time.time(),
                                       ptt_tested_sig=readiness.rig_signature(cfg))
                    if s.ctl.running and s.answering_live():
                        await run.io_bound(lambda: s.ctl.set_answering(True))   # U11: the switch now acts

            scan_btn.on_click(do_scan)
            cat_btn.on_click(do_cat)
            ptt_btn.on_click(do_ptt)

    def _freq_row(self, mark: str = "rig", heading: bool = True) -> None:
        """The frequency selector (owner 2026-12-06): one CAT "set to", offering only the bands and dials the declared
        jurisdiction's band plan and the declared antenna let the station key on. The station then transmits on
        whatever dial the rig reads back, set here or by hand; nothing is stored in the station's config."""
        s, cfg = self.s, self.s.cfg
        if heading:
            ui.label("Frequency").classes("text-xs text-gray-400 w-full")
        with ui.row().classes("w-full items-center no-wrap gap-2"):
            band_sel = ui.select({"": "—"}, value="", label="band").classes("w-28 shrink-0").props("dense") \
                .mark(f"{mark}-band")
            freq_in = ui.input("dial MHz", placeholder="28.580").classes("grow min-w-0").props("dense") \
                .mark(f"{mark}-freq")
            set_btn = ui.button("Set radio", icon="ph-sliders-horizontal").classes("shrink-0").mark(f"{mark}-set-freq")
        note = ui.label("").classes("text-xs clip w-full").mark(f"{mark}-freq-note")
        seen = {"sig": None}

        def ranges():
            return dial_ranges(cfg)

        def remembered(band: str) -> int | None:
            hz = (datadir.load_state().get("dial_by_band") or {}).get(band)
            return int(hz) if hz and not readiness.dial_problems(cfg, hz) else None

        def fill(band: str) -> None:
            from radio.band_plan import suggest_dial  # noqa: PLC0415
            hz = remembered(band) or suggest_dial(ranges(), band)
            freq_in.value = f"{hz / 1e6:.4f}" if hz else ""
            check()

        def check() -> float | None:
            hz = parse_mhz(freq_in.value)
            if hz is None:
                note.text = "Type a dial in MHz" if (freq_in.value or "").strip() else ""
                note.classes(replace="text-xs clip w-full text-gray-400")
                set_btn.disable()
                return None
            bad = readiness.dial_problems(cfg, hz)
            r = next((r for r in ranges() if r.lo_hz <= hz <= r.hi_hz), None)
            note.text = ("✓ " + f"{r.lo_hz / 1e6:.3f}–{r.hi_hz / 1e6:.3f} MHz: data allowed here under your band plan" if not bad and r else
                         "✓ in the band plan" if not bad else "✗ " + bad[0])
            note.tooltip("; ".join(bad) if bad else "")
            note.classes(replace="text-xs clip w-full " + ("sem-ok" if not bad else "sem-bad"))
            set_btn.enable() if not bad else set_btn.disable()
            return None if bad else hz

        def refresh() -> None:
            sig = (cfg.jurisdiction, cfg.licence_class, cfg.antenna)
            if sig == seen["sig"]:
                return
            seen["sig"] = sig
            bands = list(dict.fromkeys(r.band for r in ranges()))
            band_sel.options = {"": "—", **{b: b.replace("m", " m") for b in bands}}
            dial = (s.dial or {}).get("freq_hz")
            from radio.antenna import band_of  # noqa: PLC0415
            last = datadir.load_state().get("dial_band")
            want = (band_sel.value if band_sel.value in bands else
                    band_of(dial) if dial and band_of(dial) in bands else
                    last if last in bands else bands[0] if bands else "")
            band_sel.update()
            if want != band_sel.value:
                band_sel.value = want             # fills through on_value_change
            else:
                fill(want) if want and not freq_in.value else check()
            if not bands:
                note.text = "✗ no band the band plan and the antenna both allow: check Identity and Antenna"
                note.classes(replace="text-xs clip w-full sem-bad")
        band_sel.on_value_change(lambda e: fill(e.value) if e.value else None)
        freq_in.on_value_change(lambda _: check())
        refresh()
        ui.timer(0.5, refresh)

        async def do_set() -> None:
            if self._blocked():
                return
            hz = check()
            if hz is None:
                return
            set_btn.disable()
            try:
                if s.ctl.running:
                    r = await run.io_bound(s.ctl.station_tune, hz)
                else:
                    r = await run.io_bound(readiness.set_dial, cfg, hz)
            finally:
                check()
            if r.get("dial_hz"):
                s.dial = {"ok": True, "freq_hz": r["dial_hz"], "mode": r.get("mode")}
            if r.get("ok"):
                from radio.antenna import band_of  # noqa: PLC0415
                band = band_of(hz)
                by = dict(datadir.load_state().get("dial_by_band") or {})
                by[band] = int(round(hz))
                datadir.save_state(dial_by_band=by, dial_band=band)
                ui.notify(f"Radio set to {float(r['dial_hz']) / 1e6:.4f} MHz", type="positive")
            else:
                ui.notify(str(r.get("error") or "not set"), type="negative", multi_line=True)
        set_btn.on_click(do_set)

    def _refresh_audio_options(self) -> None:
        sel = getattr(self, "_audio_sel", None)
        if sel is None:
            return
        sel.options = audio_options(self.s.scan, self.s.cfg.audio_device)
        sel.update()

    def _display_card(self) -> None:
        """How this console draws the band (owner 2026-12-07: the palette moved here off the Band card, which it crowded).
        Applied at once and kept in the UI's own state, not the station's configuration: nothing restarts."""
        with ui.card().classes("w-full"):
            _card_head("08", "ph-palette", "Display")
            sel = ui.select(PALETTES, value=palette_choice(), label="Waterfall palette") \
                .classes("w-full").mark("station-palette")
            sel.on_value_change(lambda e: set_palette_choice(e.value))
            # Display size (owner 2026-12-07, screens of every size): kept in this browser's storage, so each screen
            # that opens the console keeps its own; the theme's head script applies it (`theme._SCALE`).
            size = ui.select(DISPLAY_SIZES, value="auto", label="Display size").classes("w-full") \
                .mark("station-display-size").tooltip("Auto fills a large screen; the layout is drawn for 1280x720")
            size.on_value_change(lambda e: ui.run_javascript(
                f"try{{localStorage.setItem('fractor-scale',{json.dumps(str(e.value))})}}catch(e){{}};"
                "window.fractorScale&&window.fractorScale()"))

            async def _current() -> None:
                try:
                    v = await ui.run_javascript("localStorage.getItem('fractor-scale')||'auto'", timeout=3.0)
                except Exception:  # noqa: BLE001 - a page that never answers keeps "auto" shown
                    return
                if v in DISPLAY_SIZES and v != size.value:
                    size.value = v
            ui.timer(0.5, _current, once=True)

    def _audio_card(self) -> None:
        s, cfg = self.s, self.s.cfg
        with ui.card().classes("w-full"):
            _card_head("04", "ph-speaker-simple-high", "Audio")
            # The configured device is an option BEFORE the value binds (bench 2026-12-06, 6a M4): a select built with
            # "auto" alone reset the bound `.env` value to auto and wrote it back, so the menu offered only auto and a
            # Save would have emptied FRACTOR_AUDIO_DEVICE.
            self._audio_sel = _typeable(ui.select(audio_options(s.scan, cfg.audio_device), label="sound card",
                                                  new_value_mode="add-unique")) \
                .bind_value(cfg, "audio_device").classes("w-full")
            self._refresh_audio_options()
            with ui.row().classes("items-center gap-2 no-wrap w-full"):
                meter_btn = ui.button("Level", icon="ph-waveform").classes("shrink-0")
                probe_btn = ui.button("Find radio input", icon="ph-magnifying-glass").classes("shrink-0") \
                    .tooltip("Find the input that hears the radio")
                bar = ui.linear_progress(value=0, show_value=False).classes("grow")
                db = ui.label("—").classes("font-mono text-xs shrink-0")

            def tick():
                if not s.meter.stream:
                    return
                v = s.meter.dbfs
                bar.value = max(0.0, min(1.0, (v + 60) / 60))
                db.text = ("silent: mic permission or mute?"
                           if s.meter.zeros else f"{v:6.1f} dBFS")
            ui.timer(0.2, tick)

            def toggle():
                if self._blocked():
                    return
                if s.meter.stream:
                    s.meter.stop()
                    meter_btn.text, db.text, bar.value = "Level", "—", 0
                    return
                if s.ctl.running:
                    ui.notify("a station is running and owns the sound card", type="warning")
                    return
                dev = cfg.audio_device.split(",")[0].strip() if cfg.audio_device else None
                try:
                    s.meter.start(int(dev) if dev and dev.isdigit() else None)
                    meter_btn.text = "Stop"
                except Exception as e:  # noqa: BLE001
                    ui.notify(f"meter failed: {e}", type="negative")

            async def probe():
                if self._blocked():
                    return
                if s.ctl.running:
                    ui.notify("a station is running and owns the sound card", type="warning")
                    return
                if not s.scan:
                    ui.notify("Scan first (Rig → Scan)", type="warning")
                    return
                s.meter.stop()
                probe_btn.disable()
                try:
                    best, best_rms = None, 0.0
                    for d in [d for d in s.scan.audio if d.inputs > 0 and d.score > 0]:
                        rms = await run.io_bound(discovery.probe_input_rms, d.index)
                        if rms and rms > best_rms:
                            best, best_rms = d, rms
                    if best is not None:
                        cfg.audio_device = str(best.index)
                        self._refresh_audio_options()
                        ui.notify(f"picked {best.index}: {best.name}", type="positive")
                    else:
                        ui.notify("No input heard the radio",
                                  type="warning")
                finally:
                    probe_btn.enable()

            meter_btn.on_click(toggle)
            probe_btn.on_click(probe)

    def _txlevel_card(self) -> None:
        """Drive as a slider: % of full scale (the station's --tx-peak), with the dBFS it
        means. Off = the modem's natural peak (no --tx-peak), which is the station default."""
        cfg = self.s.cfg
        try:
            cur = float(cfg.tx_peak) if cfg.tx_peak.strip() else None
        except ValueError:
            cur = None
        st = {"limit": cur is not None, "pct": round((cur if cur else 0.25) * 100, 1)}
        with ui.card().classes("w-full"):
            _card_head("05", "ph-gauge", "Transmit drive")
            # calibrated once per band and stored (owner 2026-12-06, the incumbents' Tune); a band without one keys
            # at the safe peak
            last = ui.label(drive_summary()).classes("text-xs font-mono").mark("tx-last-calibration")
            with ui.row().classes("items-center gap-2"):
                cal_btn = ui.button("Calibrate drive", icon="ph-sliders").classes("btn-danger") \
                    .mark("tx-calibrate")
                cal_out = ui.label("").classes("text-xs clip")
            with ui.dialog() as cal_confirm, ui.card():
                ui.label("Calibrate the drive on this band?").classes("font-bold")
                ui.label("Keys a CW ID and a short ramp, about 15 s. Into a dummy load or a clear frequency.") \
                    .classes("text-xs")
                with ui.row():
                    ui.button("Key it", icon="ph-broadcast",
                              on_click=lambda: cal_confirm.submit(True)).classes("btn-danger")
                    ui.button("Cancel", on_click=lambda: cal_confirm.submit(False))

            async def calibrate() -> None:
                if self._blocked():
                    return
                if not self.s.ctl.running:
                    ui.notify("Start the station first (Contact)", type="warning")
                    return
                if not await cal_confirm:
                    return
                cal_btn.disable()
                cal_out.text = "calibrating…"
                try:
                    r = await run.io_bound(self.s.ctl.station_calibrate)
                finally:
                    cal_btn.enable()
                if r.get("ok"):
                    pk = "natural drive" if r.get("natural_ok") else f"peak {float(r.get('peak') or 0):.3f}"
                    cal_out.text = f"{r.get('band')}: {pk}{_fastest_mode(r)}"
                    ui.notify(f"Drive calibrated for {r.get('band')}", type="positive")
                else:
                    cal_out.text = str(r.get("error") or "failed")
                    ui.notify(cal_out.text, type="negative", multi_line=True)
                last.text = drive_summary()
            cal_btn.on_click(calibrate)
            # UI review U7: a manual drive is the station's --tx-peak, which replaces the per-band calibration on every
            # band (station_v0_03's drive table is skipped while it is set), so it sits in a fold and says so while on
            with ui.expansion("Override", icon="ph-warning", value=st["limit"]).classes("w-full") \
                    .props("dense").mark("tx-override"):
                with ui.row().classes("w-full items-center no-wrap gap-3"):
                    sw = ui.switch("Manual drive").bind_value(st, "limit") \
                        .classes("shrink-0").mark("tx-limit")
                    sl = ui.slider(min=1, max=100, step=0.5).bind_value(st, "pct") \
                        .classes("grow").mark("tx-slider").bind_enabled_from(st, "limit")
                    read = ui.label("").classes("font-mono text-xs w-32 shrink-0 text-right")
                ui.label(MANUAL_DRIVE_WARNING).classes("text-xs sem-warn").mark("tx-override-warning") \
                    .bind_visibility_from(st, "limit")

            def apply(_=None) -> None:
                import math
                if st["limit"]:
                    peak = max(0.01, min(1.0, float(st["pct"]) / 100.0))
                    cfg.tx_peak = f"{peak:.3f}"
                    read.text = f"{st['pct']:.1f}% · {20 * math.log10(peak):+.1f} dBFS"
                else:
                    cfg.tx_peak = ""
                    read.text = "automatic"   # the stored per-band drive, else the safe level: never full scale
            sw.on_value_change(apply)
            sl.on_value_change(apply)
            apply()
            ui.timer(30.0, lambda: setattr(last, "text", drive_summary()))

    def _selftest_card(self) -> None:
        with ui.card().classes("w-full"):
            _card_head("06", "ph-flask", "Self-test")
            ui.label("Simulated; nothing is keyed. About 2 min.").classes("text-xs text-gray-400")
            btn = ui.button("Run", icon="ph-play")
            out = ui.label("").classes("font-mono text-xs")

            async def go():
                if self._blocked():
                    return
                import doctor  # noqa: PLC0415
                btn.disable()
                out.text = "running…"
                try:
                    c = await run.io_bound(doctor._dry_run, 300.0)
                finally:
                    btn.enable()
                out.text = ("✓ " if c.ok else "✗ ") + c.detail
                ui.notify("self-test passed" if c.ok else "self-test FAILED",
                          type="positive" if c.ok else "negative")
            btn.on_click(go)
