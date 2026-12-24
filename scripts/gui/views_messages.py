"""The Messages tab: Inbox and Sent.

A mixin of :class:`operator_views.OperatorConsole` (UI review A5: one view file per page); ``self.s`` is the
console's :class:`views_common.Shared`. Moved verbatim from ``operator_views.py``.
"""
from __future__ import annotations

from views_common import (datadir, inbox, inbox_dir, local_time, mark_read, read_set, reply_call, ui)  # noqa: F401


class MessagesPage:
    # ================================================================== MESSAGES
    def build_messages(self) -> None:
        with ui.row().classes("w-full gap-3 no-wrap items-stretch pane-fill"):
            with ui.column().classes("flex-1 min-w-0 pane-fill pane-card"):
                with ui.row().classes("items-center w-full"):
                    ui.html('<span class="n">01</span><i class="ph ph-tray"></i>Messages',
                            sanitize=False).classes("card-head")
                    which = ui.toggle({"inbox": "Inbox", "sent": "Sent"}, value="inbox") \
                        .props("no-caps dense")
                    ui.space()
                    ui.button(icon="ph-arrows-clockwise", on_click=lambda: refresh()).props("flat dense")
                # a mail client's list (owner 2026-12-06: "I have to click on the checkbox"): click a row to open
                # it; a received message is unread (bold, a dot) until opened
                listing = ui.column().classes("w-full gap-0 flex-1 pane-scroll msg-list").mark("messages-list")
            with ui.column().classes("flex-1 min-w-0 pane-fill pane-scroll pane-card"):
                ui.html('<span class="n">02</span><i class="ph ph-envelope-open"></i>Message',
                        sanitize=False).classes("card-head")
                meta = ui.label("No message selected").classes("text-xs text-gray-400").mark("messages-meta")
                body = ui.label("").classes("msg-body whitespace-pre-wrap break-all").mark("messages-body")
                with ui.row():
                    save_btn = ui.button("Save as…", icon="ph-download-simple")
                    resend_btn = ui.button("Resend", icon="ph-paper-plane-tilt")
                    reply_btn = ui.button("Reply", icon="ph-arrow-bend-up-left").mark("messages-reply") \
                        .tooltip("Send a message to this station: opens Send with its call filled in")
                save_btn.set_visibility(False)
        msgs: dict[str, inbox.Message] = {}


        current: dict = {"key": None}

        def refresh() -> None:
            msgs.clear()
            rows = []
            received = which.value == "inbox"
            read = read_set(self.s)
            found = (inbox.list_received(inbox_dir(self.s)) if received
                     else inbox.list_messages(datadir.path("sent")))
            for m in found:
                key = m.sidecar.name if m.sidecar else str(m.path)
                msgs[key] = m
                if received:
                    status = ("verified" if m.delivered
                              else f"nothing delivered ({m.meta.get('reason') or 'incomplete'})")
                    peer = m.meta.get("peer_callsign")
                else:
                    status, peer = m.meta.get("outcome"), m.meta.get("peer")
                rows.append({"id": key, "when": local_time(m.meta.get("utc")), "peer": peer or "—",
                             "bytes": m.size, "status": status or "",
                             "unread": received and m.sidecar is not None and m.sidecar.name not in read})
            listing.clear()
            with listing:
                if not rows:
                    ui.label("No messages yet: messages this station receives (or sends) are listed here; send one "
                             "from Contact.").classes("text-xs text-gray-400 p-2")
                for r in rows:
                    cls = "msg-row" + (" unread" if r["unread"] else "") + (" on" if r["id"] == current["key"] else "")
                    with ui.row().classes(cls + " w-full no-wrap items-center gap-3") \
                            .mark("msg-unread" if r["unread"] else "msg-row") \
                            .on("click", lambda _=None, k=r["id"]: open_msg(k)):
                        ui.html('<span class="udot"></span>', sanitize=False).classes("shrink-0")
                        ui.label(r["when"]).classes("font-mono text-sm shrink-0")
                        ui.label(r["peer"]).classes("font-mono text-sm grow clip")
                        ui.label(f"{r['bytes']:,} B").classes("font-mono text-sm shrink-0 text-right")
                        ui.label(r["status"]).classes("text-xs text-gray-400 shrink-0 w-24 clip")
            resend_btn.set_visibility(which.value == "sent" and current["key"] is not None)
            reply_btn.set_visibility(reply_call(selected()) is not None)
        which.on_value_change(lambda _: refresh())
        # A message filed by the running station appears without a click (bench 2026-12-06: the inbox stayed empty
        # until refreshed).
        seen = {"n": len(self.s.ctl.filed)}

        def follow_filed() -> None:
            n = len(self.s.ctl.filed)
            if n != seen["n"]:
                seen["n"] = n
                refresh()
            want = self.s.open_message          # "Open" on the Contact card
            if want:
                self.s.open_message = None
                if which.value != "inbox":
                    which.set_value("inbox")
                refresh()
                if want in msgs:
                    open_msg(want)
        ui.timer(1.0, follow_filed)

        def selected() -> inbox.Message | None:
            return msgs.get(current["key"]) if current["key"] else None

        def open_msg(key: str) -> None:
            current["key"] = key
            m = msgs.get(key)
            if m is not None and m.sidecar is not None and m.meta.get("direction") != "sent":
                mark_read(self.s, m.sidecar.name)
            refresh()
            show()

        def show(_=None) -> None:
            m = selected()
            if not m:
                return
            mm = m.meta
            sent = mm.get("direction") == "sent"
            peer = mm.get("peer") if sent else mm.get("peer_callsign")
            meta.text = (f"{'Sent to' if sent else 'From'} {peer or '—'} · {local_time(mm.get('utc'))} · "
                         f"session {mm.get('session_id')} · {m.size:,} B · "
                         + (f"{mm.get('outcome')}" if sent else
                            "verified" if m.delivered else
                            f"nothing delivered: {mm.get('reason') or 'incomplete'}"))
            if mm.get("sha256"):
                meta.tooltip(f"sha256 {mm.get('sha256')}")
            body.text = m.preview(4000)     # a label: rendered as text, never as HTML
            save_btn.set_visibility(m.path is not None)

        def save() -> None:
            m = selected()
            if m and m.path is not None:
                ext = ".txt" if inbox.is_text(m.path.read_bytes()[:65536]) else ".bin"
                ui.download(m.path, filename=m.path.stem + ext)
        save_btn.on_click(save)

        def resend() -> None:
            m = selected()
            if m and m.path is not None:
                self.s.pending_resend = m.path.read_bytes()
                ui.notify("Loaded into Contact", type="info")
                self.tabs.set_value(self.tab_ids["contact"])
        resend_btn.on_click(resend)

        def reply() -> None:
            call = reply_call(selected())
            if call:
                self.s.pending_reply_to = call
                self.tabs.set_value(self.tab_ids["contact"])
        reply_btn.on_click(reply)
        refresh()
