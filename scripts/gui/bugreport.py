"""`Export bug report` — everything a developer needs from one contact, in one zip.

`prd_alpha_operator_ui_and_installer.md` §4.6. The base is the station's own report
(`scripts/bug_report.py`, O-bug: versions, platform, the ``FRACTOR_*`` settings and the session log),
so the UI and the command line send the same thing. The UI adds what only it knows: the version line
with the frame and log-schema versions, its readiness memory, the forensic files the station wrote
beside the log (same stem), and a no-hardware, no-dry-run `doctor` report. Allow-listed throughout;
nothing else from the machine.
"""
from __future__ import annotations

import importlib.util
import io
import json
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

import datadir
import version

REPO = Path(__file__).resolve().parents[2]
_FORENSIC_MAX_BYTES = 64 * 1024 * 1024


def _station_report():
    spec = importlib.util.spec_from_file_location("_fractor_bug_report", REPO / "scripts" / "bug_report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def worked_outcome(outcome: str | None) -> bool:
    """A contact that delivered (we sent) or received (we answered): its report is a session report, not a bug."""
    return outcome in ("delivered", "received")


def make(log_path: Path | None, out_dir: Path | None = None, *, worked: bool = False) -> Path:
    """The zip for one contact. ``worked``: the contact delivered, so the zip is named a session report (the
    tester protocol, `docs/reference/prd_tester_protocol_2026-12-06.md` §2); the contents are the same."""
    out_dir = out_dir or datadir.path("reports")
    lp = Path(log_path) if log_path is not None and Path(log_path).exists() else None
    out = _station_report().build(out_dir, [lp] if lp else [], root=REPO, worked=worked)
    with zipfile.ZipFile(out, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr("version.json", json.dumps(version.summary(), indent=1))
        z.writestr("ui_state.json", json.dumps(datadir.load_state(), indent=1))
        if lp is not None:
            for sib in sorted(lp.parent.glob(lp.stem + "*")):
                if sib != lp and sib.is_file() and sib.stat().st_size < _FORENSIC_MAX_BYTES:
                    z.write(sib, f"logs/{sib.name}")
        try:
            import doctor  # noqa: PLC0415
            buf = io.StringIO()
            with redirect_stdout(buf):
                doctor.main(["--no-hardware", "--no-dry-run"])
            z.writestr("doctor.txt", buf.getvalue())
        except Exception as e:  # noqa: BLE001 - a report without doctor beats no report
            z.writestr("doctor.txt", f"doctor failed: {e!r}")
    return out
