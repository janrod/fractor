#!/usr/bin/env bash
# Fractor installer — macOS (Homebrew) and Debian / Ubuntu / Raspberry Pi OS.
#
#   ./install.sh               install, asking before any system package or sudo step
#   ./install.sh --yes         do not ask (CI, or you have read this file)
#   ./install.sh --no-system   skip system packages; print the commands instead
#   ./install.sh --link        also put `fractor` on PATH (~/.local/bin)
#   ./install.sh --no-doctor   skip the final self-check (not recommended)
#   FRACTOR_PYTHON=python3.11 ./install.sh   build .venv from that interpreter
#
# Idempotent: re-running it repairs or updates an install. It never overwrites an existing
# .env. Everything it does is logged to install.log. It ends by running `fractor doctor`,
# and reports success only if doctor passes — including a station dry run (the whole stack
# on a simulated loopback; no radio is touched or keyed).
# Design: docs/reference/prd_alpha_operator_ui_and_installer.md §5.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$HERE"
LOG="$HERE/install.log"
YES=0; SYSTEM=1; LINK=0; DOCTOR=1; DOCTOR_ARGS=()
for a in "$@"; do
    case "$a" in
        --yes|-y) YES=1 ;;
        --no-system) SYSTEM=0 ;;
        --link) LINK=1 ;;
        --no-doctor) DOCTOR=0 ;;
        --doctor-no-hardware) DOCTOR_ARGS+=(--no-hardware) ;;
        -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
        *) echo "install.sh: unknown option $a" >&2; exit 2 ;;
    esac
done

: >"$LOG"
say()  { printf '\033[1m==>\033[0m %s\n' "$*"; printf '==> %s\n' "$*" >>"$LOG"; }
warn() { printf '\033[33m!!\033[0m %s\n' "$*"; printf '!! %s\n' "$*" >>"$LOG"; }
die()  { printf '\033[31mxx\033[0m %s\n' "$*" >&2; printf 'xx %s\n' "$*" >>"$LOG"; exit 1; }
run()  { printf '   $ %s\n' "$*" >>"$LOG"; "$@" >>"$LOG" 2>&1; }
ask()  { [ "$YES" = 1 ] && return 0; read -r -p "$1 [y/N] " r; [[ "$r" =~ ^[Yy] ]]; }

# Root (a container, a fresh Pi image) has no sudo and needs none.
SUDO=sudo
[ "$(id -u)" = 0 ] && SUDO=""

# --------------------------------------------------------------------------- 1. platform
OS="$(uname -s)"
PM=""
if [ "$OS" = "Darwin" ]; then
    PM=brew
    command -v brew >/dev/null 2>&1 || die "Homebrew is required on macOS: https://brew.sh — install it, then re-run ./install.sh"
elif [ -r /etc/os-release ]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    case " ${ID:-} ${ID_LIKE:-} " in
        *" debian "*|*" ubuntu "*|*" raspbian "*) PM=apt ;;
    esac
fi
[ -n "$PM" ] || die "unsupported platform ($OS ${ID:-}). Manual install: Python >= 3.11, PortAudio, Hamlib 4.x, then: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
say "platform: $OS ($PM)"

# --------------------------------------------------------------------------- 2. python
py_ok() { "$1" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; }
find_python() {
    # FRACTOR_PYTHON pins the interpreter (scripts/check_fresh_install.py --installer --python ...).
    if [ -n "${FRACTOR_PYTHON:-}" ]; then
        py_ok "$FRACTOR_PYTHON" && { command -v "$FRACTOR_PYTHON"; return 0; }
        return 1
    fi
    for c in python3.13 python3.12 python3.11 python3; do
        if command -v "$c" >/dev/null 2>&1 && py_ok "$(command -v "$c")"; then
            command -v "$c"; return 0
        fi
    done
    if [ "$PM" = brew ]; then
        for c in "$(brew --prefix)/opt/python@3.13/bin/python3.13" \
                 "$(brew --prefix)/opt/python@3.12/bin/python3.12"; do
            [ -x "$c" ] && py_ok "$c" && { echo "$c"; return 0; }
        done
    fi
    return 1
}

# --------------------------------------------------------------------------- 3. system packages
if [ "$PM" = brew ]; then
    SYS_PKGS=(portaudio hamlib)
    find_python >/dev/null || SYS_PKGS+=(python@3.13)
    SYS_CMD=(brew install "${SYS_PKGS[@]}")
else
    SYS_PKGS=(python3 python3-venv libportaudio2 libhamlib-utils)
    SYS_CMD=(${SUDO} apt-get install -y "${SYS_PKGS[@]}")
fi
if [ "$SYSTEM" = 1 ]; then
    if ask "Install system packages: ${SYS_CMD[*]} ?"; then
        say "installing system packages (${SYS_PKGS[*]})"
        if [ "$PM" = apt ]; then run ${SUDO} apt-get update || die "apt-get update failed (see install.log)"; fi
        run "${SYS_CMD[@]}" || die "system package install failed (see install.log)"
    else
        warn "skipped system packages; install them yourself: ${SYS_CMD[*]}"
    fi
else
    warn "--no-system: make sure these are installed: ${SYS_CMD[*]}"
fi

PY="$(find_python)" || die "Python 3.11 or newer not found (your distribution's python3 is too old). Install 3.11+ and re-run."
say "python: $PY ($("$PY" -c 'import sys; print(sys.version.split()[0])'))"
command -v rigctld >/dev/null 2>&1 || warn "rigctld (Hamlib) not on PATH — the station cannot control a rig until it is"

# --------------------------------------------------------------------------- 4. virtualenv + deps
if [ -x .venv/bin/python ] && ! py_ok .venv/bin/python; then
    warn ".venv uses Python < 3.11 — recreating it"
    rm -rf .venv
fi
if [ ! -x .venv/bin/python ]; then
    say "creating .venv"
    run "$PY" -m venv .venv || die "could not create .venv (on Debian: sudo apt install python3-venv)"
fi
REQ=requirements.txt
[ -f requirements.lock ] && REQ=requirements.lock
say "installing Python packages from $REQ (a few minutes the first time)"
run .venv/bin/python -m pip install --upgrade pip || die "pip upgrade failed (see install.log)"
run .venv/bin/python -m pip install -r "$REQ" || die "pip install failed (see install.log)"

# --------------------------------------------------------------------------- 5. serial access
USER="${USER:-$(id -un)}"
if [ "$PM" = apt ] && [ "$(id -u)" != 0 ] && ! id -nG "$USER" | tr ' ' '\n' | grep -qx dialout; then
    warn "$USER is not in the 'dialout' group, so the rig's serial port cannot be opened"
    if ask "Add $USER to dialout now (sudo usermod -aG dialout $USER; takes effect after you log out and in)?"; then
        run ${SUDO} usermod -aG dialout "$USER" && say "added — log out and back in before keying a rig"
    fi
fi

# --------------------------------------------------------------------------- 6. config
if [ ! -f .env ]; then
    cp .env.example .env
    say "created .env from .env.example — callsign and antenna are set in the UI (Station tab)"
else
    say ".env exists — left untouched"
fi

# --------------------------------------------------------------------------- 7. launcher
chmod +x fractor
if [ "$LINK" = 1 ]; then
    mkdir -p "$HOME/.local/bin"
    ln -sf "$HERE/fractor" "$HOME/.local/bin/fractor"
    say "linked ~/.local/bin/fractor"
    case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) warn "~/.local/bin is not on your PATH";; esac
fi

# --------------------------------------------------------------------------- 8. prove it
if [ "$DOCTOR" = 1 ]; then
    say "running fractor doctor (includes a station dry run — about a minute)"
    if ./fractor doctor "${DOCTOR_ARGS[@]+"${DOCTOR_ARGS[@]}"}"; then
        say "installed. Start the console with:  ./fractor ui"
    else
        die "doctor found a problem (above). Fix it and re-run ./install.sh"
    fi
else
    warn "--no-doctor: the install was not verified"
fi
