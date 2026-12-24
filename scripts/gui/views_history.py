"""The History tab: past contacts.

A mixin of :class:`operator_views.OperatorConsole` (UI review A5: one view file per page); ``self.s`` is the
console's :class:`views_common.Shared`. Moved verbatim from ``operator_views.py``.
"""
from __future__ import annotations

from views_common import (Path, datadir, inbox, run, ui)  # noqa: F401


class HistoryPage:
    # ================================================================== HISTORY
    def build_history(self) -> None:
        import bugreport  # noqa: PLC0415
        with ui.column().classes("w-full pane-fill gap-1"):
            with ui.row().classes("items-center w-full"):
                ui.html('<i class="ph ph-clock-counter-clockwise"></i>Contact history',
                        sanitize=False).classes("card-head")
                ui.space()
                report_btn = ui.button("Session report", icon="ph-file-zip") \
                    .tooltip("The selected contact's log, versions, settings and a doctor report, in one zip: "
                             "attach it to a Session report issue, for contacts that worked as well as failed")
                ui.button(icon="ph-arrows-clockwise", on_click=lambda: refresh()).props("flat dense")
            table = ui.table(columns=[
                {"name": "started", "label": "started", "field": "started", "align": "left"},
                {"name": "role", "label": "role", "field": "role", "align": "left"},
                {"name": "peer", "label": "peer", "field": "peer", "align": "left"},
                {"name": "dial", "label": "dial MHz", "field": "dial"},
                {"name": "outcome", "label": "result", "field": "outcome", "align": "left"},
                {"name": "bytes", "label": "bytes", "field": "bytes"},
                {"name": "goodput", "label": "speed bps", "field": "goodput"},
                {"name": "keydowns", "label": "transmissions", "field": "keydowns"},
                {"name": "rungs", "label": "modes", "field": "rungs", "align": "left"},
            ], rows=[], row_key="id", selection="single") \
                .props('dense flat no-data-label="No contacts yet: each one is listed here when it ends"') \
                .classes("w-full flex-1")
        logs: dict[str, Path] = {}

        def refresh() -> None:
            logs.clear()
            rows = []
            for i, h in enumerate(inbox.history(datadir.path("sessions"))):
                key = f"{i}:{h.log.name}"
                logs[key] = h.log
                rows.append({"id": key, "started": h.started[:19].replace("T", " ") or h.log.stem,
                             "role": {"initiator": "called", "responder": "answered"}.get(h.role, h.role),
                             "peer": h.peer or "—",
                             "dial": f"{h.dial_hz / 1e6:.4f}" if h.dial_hz else "—",
                             "outcome": h.outcome,
                             "bytes": "—" if h.delivered_bytes is None else h.delivered_bytes,
                             "goodput": "—" if not h.goodput_bps else f"{h.goodput_bps:.0f}",
                             "keydowns": h.keydowns if h.keydowns is not None else "—",
                             "rungs": ",".join(map(str, h.rungs))})
            table.rows = rows
            table.update()

        async def report() -> None:
            if self._blocked():
                return
            sel = table.selected
            log = logs.get(sel[0]["id"]) if sel else None
            worked = bool(sel) and bugreport.worked_outcome(sel[0].get("outcome"))
            report_btn.disable()
            try:
                out = await run.io_bound(lambda: bugreport.make(log, worked=worked))
            finally:
                report_btn.enable()
            ui.notify(f"report written: {out}", type="positive", multi_line=True)
            ui.download(out)
        report_btn.on_click(report)
        refresh()
