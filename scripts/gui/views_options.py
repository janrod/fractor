"""The Options tab: the station's protocol options, grouped.

A mixin of :class:`operator_views.OperatorConsole` (UI review A5: one view file per page); ``self.s`` is the
console's :class:`views_common.Shared`. Moved verbatim from ``operator_views.py``.
"""
from __future__ import annotations

from views_common import (GROUP_ICONS, datadir, run, station_options, ui)  # noqa: F401


class OptionsPage:
    # ================================================================== OPTIONS
    def build_options(self) -> None:
        """Every station option, generated from the station's own parser. Each starts at the station's default; only
        changed ones are sent, and Apply restarts the station with them (its parser judges them first). Saved across
        restarts.

        Layout (owner 2026-12-06: "messy and not really easy to understand"): a settings app's two panes. On the left
        the sections, each with its count of changed options, and "Changed" listing every changed option; on the right
        the chosen section as one list, a row an option: its title and one line on what it does, the default and the
        flag in small type below, the control on the right with its reset slot always reserved, so a switch never
        moves. Typing in the filter searches every section.
        """
        s = self.s
        with ui.column().classes("w-full gap-2 pane-fill"):
            with ui.row().classes("items-center w-full no-wrap gap-2"):
                ui.html('<i class="ph ph-sliders-horizontal"></i>Station options',
                        sanitize=False).classes("card-head shrink-0")
                summary = ui.label("").classes("text-xs text-gray-400 clip grow") \
                    .mark("options-summary")
                filt = ui.input(placeholder="search options").props("dense clearable") \
                    .classes("w-56 shrink-0").mark("options-filter")
                reset_btn = ui.button("Reset all", icon="ph-arrow-counter-clockwise").props("flat dense") \
                    .classes("shrink-0").tooltip("Every option back to the station default")
                apply_btn = ui.button("Apply", icon="ph-check").props("dense").classes("shrink-0 btn-primary") \
                    .tooltip("Restart the station with these options").mark("options-apply")

                async def apply_options() -> None:
                    if self._blocked() or self._in_contact():
                        return
                    apply_btn.disable()
                    try:
                        err = await run.io_bound(s.restart_station)
                    finally:
                        apply_btn.enable()
                    ui.notify(err or "Applied; the station restarted", type="negative" if err else "positive",
                              multi_line=True)
                apply_btn.on_click(apply_options)
            if s.dev:
                ui.label("Includes bench and research flags (--dev).").classes("text-xs text-gray-400")
            with ui.row().classes("w-full flex-1 no-wrap gap-3 min-h-0 items-stretch"):
                nav = ui.column().classes("opt-nav shrink-0 gap-1 pane-scroll").mark("options-nav")
                body = ui.column().classes("opt-pane flex-1 min-w-0 pane-scroll gap-0")

        rows: dict[str, object] = {}     # dest -> option row
        undos: dict[str, object] = {}    # dest -> its reset button
        panels: dict[str, tuple] = {}    # group name -> (panel, [(row, option)])
        nav_items: dict[str, tuple] = {}  # group name -> (item, badge)
        CHANGED = "Changed"
        sel = {"name": datadir.load_state().get("options_section") or ""}

        def is_changed(o) -> bool:
            return station_options.is_changed(o, s.options_values.get(o["dest"]))

        def matches(o, q: str) -> bool:
            e = station_options.entry(o)
            return (not q or q in o["flag"] or q in o["help"].lower() or q in e["title"].lower()
                    or q in (e.get("about") or "").lower())

        def refresh_summary() -> None:
            if not s.options_spec:
                summary.text = s.options_error or "Loading options…"
                return
            n = len(station_options.visible(s.options_spec, s.dev))
            ch = s.options_changed()
            summary.text = f"{n} options · {len(ch)} changed"
            total = 0
            for name, (item, badge) in nav_items.items():
                if name == CHANGED:
                    continue
                k = sum(1 for _r, o in panels.get(name, (None, []))[1] if is_changed(o))
                total += k
                badge.text = str(k) if k else ""
                badge.set_visibility(bool(k))
            if CHANGED in nav_items:
                nav_items[CHANGED][1].text = str(total)
                nav_items[CHANGED][1].set_visibility(bool(total))

        def show() -> None:
            """Which panel and rows are on screen: the chosen section, or every match while searching or on Changed."""
            q = (filt.value or "").strip().lower()
            many = bool(q) or sel["name"] == CHANGED
            for name, (panel, prow) in panels.items():
                any_shown = False
                for r, o in prow:
                    vis = matches(o, q) and (sel["name"] != CHANGED or is_changed(o))
                    r.set_visibility(vis)
                    any_shown |= vis
                panel.set_visibility(any_shown if many else name == sel["name"])
            for name, (item, _b) in nav_items.items():
                on = (name == sel["name"]) and not q
                item.classes(add="active") if on else item.classes(remove="active")

        def pick(name: str) -> None:
            sel["name"] = name
            datadir.save_state(options_section=name)
            if filt.value:
                filt.value = ""          # show() runs from the filter's change
            else:
                show()

        def changed_hook(o: dict) -> None:
            station_options.save_values(s.options_values)
            ch = is_changed(o)
            row, undo = rows.get(o["dest"]), undos.get(o["dest"])
            if row is not None:
                row.classes(add="changed") if ch else row.classes(remove="changed")
            if undo is not None:      # visibility, not display: its slot never collapses
                undo.classes(remove="invisible") if ch else undo.classes(add="invisible")
            refresh_summary()

        def default_text(o: dict) -> str:
            e = station_options.entry(o)
            k, d = o["kind"], o["default"]
            if k in ("store_true", "store_false") or (k == "bool_optional" and d is not None):
                on = bool(d) != bool(e.get("invert"))
                return "on by default" if on else "off by default"
            if k == "bool_optional":
                return "default: automatic"
            if e.get("default_label"):
                return f"default: {e['default_label']}"
            if d in (None, ""):
                return "default: none"
            unit = e.get("unit")
            return f"default: {d}" + (f" {unit}" if unit else "")

        def control(o: dict) -> None:
            k, d = o["kind"], o["dest"]
            if d not in s.options_values:
                s.options_values[d] = station_options.default_value(o)
            hook = lambda _e, o=o: changed_hook(o)  # noqa: E731
            if k in ("store_true", "store_false") or (k == "bool_optional"
                                                      and o["default"] is not None):
                if station_options.entry(o).get("invert"):
                    # "Combine repeated frames" ON == --no-chase absent: show the positive
                    ui.switch().bind_value(s.options_values, d,
                                           forward=lambda v: not v, backward=lambda v: not v) \
                        .on_value_change(hook).mark(f"opt-{d}")
                else:
                    ui.switch().bind_value(s.options_values, d).on_value_change(hook) \
                        .mark(f"opt-{d}")
            elif k == "bool_optional":
                ui.toggle({"": "auto", "on": "on", "off": "off"}) \
                    .bind_value(s.options_values, d).on_value_change(hook) \
                    .props("dense no-caps").mark(f"opt-{d}")
            elif k == "choice":
                opts = {c: c for c in o["choices"]}
                if str(s.options_values.get(d, "")) not in opts:
                    s.options_values[d] = station_options.default_value(o)
                if len(opts) <= 4 and sum(len(c) for c in opts) <= 26:
                    ui.toggle(opts).bind_value(s.options_values, d).on_value_change(hook) \
                        .props("dense no-caps").mark(f"opt-{d}")
                else:
                    ui.select(opts).bind_value(s.options_values, d).on_value_change(hook) \
                        .props("dense options-dense").classes("opt-field").mark(f"opt-{d}")
            elif o.get("numeric"):
                cur = s.options_values.get(d)
                st = {"v": float(cur) if str(cur or "").strip() else None}
                step = 1 if o["numeric"] == "int" else 0.1

                def num_changed(e, o=o, d=d) -> None:
                    v = e.value
                    if v is None or v == "":
                        s.options_values[d] = ""
                    elif o["numeric"] == "int":
                        s.options_values[d] = str(int(round(float(v))))
                    else:
                        s.options_values[d] = f"{float(v):g}"
                    changed_hook(o)
                unit = station_options.entry(o).get("unit")
                ui.number(placeholder="default", step=step,
                          format="%.0f" if o["numeric"] == "int" else None,
                          suffix=unit) \
                    .bind_value(st, "v").on_value_change(num_changed) \
                    .props("dense").classes("opt-field").mark(f"opt-{d}")
            else:
                ui.input(placeholder="default") \
                    .bind_value(s.options_values, d).on_value_change(hook) \
                    .props("dense").classes("opt-field").mark(f"opt-{d}")

        def reset_one(o: dict) -> None:
            s.options_values[o["dest"]] = station_options.default_value(o)
            station_options.save_values(s.options_values)
            render()

        def render() -> None:
            body.clear()
            nav.clear()
            rows.clear()
            undos.clear()
            panels.clear()
            nav_items.clear()
            if not s.options_spec:
                with body:
                    ui.label(s.options_error or "Loading options…") \
                        .classes("text-xs " + ("sem-bad" if s.options_error else "text-gray-400"))
                refresh_summary()
                return
            groups = station_options.grouped(s.options_spec, s.dev)
            names = [g[0] for g in groups]
            if sel["name"] not in names + [CHANGED]:
                sel["name"] = names[0] if names else ""
            with nav:
                for name in names + [CHANGED]:
                    if name == CHANGED:
                        ui.separator().classes("my-1")
                    icon = "ph-pencil-simple" if name == CHANGED else GROUP_ICONS.get(name, "ph-sliders-horizontal")
                    with ui.element("div").classes("opt-nav-item" + (" safety" if name == station_options.BENCH_GROUP
                                                                     else "")) \
                            .on("click", lambda _e=None, n=name: pick(n)) \
                            .mark("opt-nav-" + "".join(c if c.isalnum() else "-" for c in name.lower())) as item:
                        ui.icon(icon).classes("opt-nav-icon")
                        ui.label(name).classes("grow clip")
                        badge = ui.label("").classes("opt-nav-badge")
                    nav_items[name] = (item, badge)
            with body:
                for name, blurb, opts in groups:
                    safety = name == station_options.BENCH_GROUP
                    with ui.element("div").classes("opt-panel w-full" + (" safety" if safety else "")) as panel:
                        with ui.element("div").classes("opt-panel-head"):
                            ui.label(name).classes("opt-section-title")
                            ui.label(blurb).classes("opt-section-blurb")
                        prow = []
                        with ui.element("div").classes("opt-list w-full"):
                            for o in opts:
                                e = station_options.entry(o)
                                with ui.element("div").classes(
                                        "opt-row" + (" changed" if is_changed(o) else "")) as row:
                                    with ui.element("div").classes("opt-text"):
                                        ui.label(e["title"]).classes("opt-flag" if e.get("raw") else "opt-title")
                                        about = e.get("about") or ""
                                        if about:
                                            ui.label(about).classes("opt-help")
                                        with ui.element("div").classes("opt-meta"):
                                            ui.label(default_text(o)).classes("opt-default")
                                            if e.get("status") == "experimental":
                                                ui.label("experimental").classes("opt-default opt-exp") \
                                                    .tooltip("opt-in: not yet proven on the air")
                                            if not e.get("raw"):
                                                # PRD §2.8a: the ⓘ holds the flag and its detail (it was printed
                                                # inline under every option; fresh-eyes UI review 2026-12-08)
                                                flag = o["flag"] if not e.get("invert") else o["flag"] + " (off)"
                                                ui.icon("ph-info").classes("opt-info").mark("opt-info") \
                                                    .tooltip(f"{flag}: {o['help']}" if o["help"] else flag)
                                    with ui.element("div").classes("opt-head"):
                                        undo = ui.button(icon="ph-arrow-counter-clockwise",
                                                         on_click=lambda o=o: reset_one(o)) \
                                            .props("flat dense size=sm") \
                                            .classes("opt-undo" + ("" if is_changed(o) else " invisible")) \
                                            .tooltip("back to the station default")
                                        with ui.element("div").classes("opt-ctl"):
                                            control(o)
                                rows[o["dest"]] = row
                                undos[o["dest"]] = undo
                                prow.append((row, o))
                    panels[name] = (panel, prow)
            show()
            refresh_summary()

        def reset() -> None:
            s.options_values.clear()
            station_options.save_values({})
            render()
            ui.notify("All options reset", type="info")

        filt.on_value_change(lambda _e: show())
        reset_btn.on_click(reset)
        render()
        waiting = {"done": s.options_spec is not None}

        def wait_for_spec() -> None:
            if not waiting["done"] and (s.options_spec is not None or s.options_error):
                waiting["done"] = True
                render()
        ui.timer(0.5, wait_for_spec)
