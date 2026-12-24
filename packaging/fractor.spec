# PyInstaller spec, spike (build/packaging): one onedir app whose executable runs the repo's scripts.
#   .venv/bin/pyinstaller --noconfirm packaging/fractor.spec
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).parent
PACKAGES = ["arq", "modem", "fec", "radio", "channel_sim", "net"]

hidden, datas, binaries = [], [], []
for pkg in PACKAGES:
    hidden += [m for m in collect_submodules(pkg) if ".tests" not in m]
# the scripts run from files (runpy); list their modules so PyInstaller traces what they import
for d in ("scripts/gui", "scripts/stations", "scripts"):
    hidden += [p.stem for p in (ROOT / d).glob("*.py") if not p.stem.startswith("test_")]
import importlib.util as _iu
for name in ("nicegui", "serial", "webview"):
    if _iu.find_spec(name) is None:          # pywebview: macOS only (the native window); Linux opens the browser
        continue
    d, b, h = collect_all(name)
    datas += d; binaries += b; hidden += h
# the scripts themselves, as files
datas.append((str(ROOT / "scripts" / "fractor.py"), "scripts"))
for d in ("scripts/gui", "scripts/stations"):
    for p in (ROOT / d).rglob("*"):
        if p.is_file() and "tests" not in p.parts and "__pycache__" not in p.parts:
            datas.append((str(p), str(p.parent.relative_to(ROOT))))
# Hamlib's tools beside the app (the entry puts this folder first on PATH); PyInstaller collects their
# libraries (libhamlib, libusb) and points them at the bundle's copies.
import shutil as _sh
for tool in ("rigctld", "rigctl"):
    found = _sh.which(tool)
    if found and sys.platform == "darwin":   # Linux: the distribution's Hamlib, a dependency of the .deb
        binaries.append((str(Path(found).resolve()), "hamlib"))
build_commit = ROOT / "packaging" / "build" / "BUILD_COMMIT"
if build_commit.exists():
    datas.append((str(build_commit), "."))
for f in (".env.example", "fractor.example.toml", "pyproject.toml", "LICENSE"):
    if (ROOT / f).exists():
        datas.append((str(ROOT / f), "."))

a = Analysis(
    [str(ROOT / "packaging" / "fractor_entry.py")],
    pathex=[str(ROOT), str(ROOT / "scripts" / "gui"), str(ROOT / "scripts" / "stations"), str(ROOT / "scripts")],
    datas=datas, binaries=binaries, hiddenimports=hidden,
    excludes=["matplotlib", "pytest", "tkinter", "IPython"],
    # station_config reads its own docstrings with inspect.getsource: keep our packages' source beside the bytecode
    module_collection_mode={pkg: "pyz+py" for pkg in PACKAGES},
)
# the scripts were analysed only to collect their imports; they run from their files, so paths from __file__ hold
a.pure = [e for e in a.pure if "/scripts/" not in str(e[1])]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="fractor", console=True)
coll = COLLECT(exe, a.binaries, a.datas, name="fractor")
if sys.platform == "darwin":
    app = BUNDLE(coll, name="Fractor.app", bundle_identifier="org.fractor.station",
                 info_plist={"NSMicrophoneUsageDescription":
                             "Fractor receives the radio's audio through the sound card.",
                             "LSMinimumSystemVersion": "13.0"})
