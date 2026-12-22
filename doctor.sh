#!/usr/bin/env bash
# Diagnóstico rápido: verifica que youtube-lock pueda ejecutarse en esta máquina.
# Uso:
#   ./doctor.sh           # chequeo para modo escritorio (run.sh)
#   ./doctor.sh --kiosk   # además exige lo necesario para modo kiosco
set -u

MODE="desktop"
if [ "${1:-}" = "--kiosk" ]; then
    MODE="kiosk"
elif [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
    echo "Uso: ./doctor.sh [--kiosk]"
    exit 0
elif [ "${1:-}" != "" ]; then
    echo "Opción desconocida: $1" >&2
    echo "Uso: ./doctor.sh [--kiosk]" >&2
    exit 2
fi

ok=0
warn=0
fail=0

pass() { printf '[OK]   %s\n' "$1"; ok=$((ok+1)); }
warnf() { printf '[WARN] %s\n' "$1"; warn=$((warn+1)); }
failf() { printf '[FAIL] %s\n' "$1"; fail=$((fail+1)); }

have() { command -v "$1" >/dev/null 2>&1; }

printf '== youtube-lock doctor (%s) ==\n' "$MODE"

# --- Python / GTK / WebKit -------------------------------------------------
if have python3; then
    pass "python3: $(command -v python3)"
else
    failf "python3 no encontrado (instala: sudo apt install python3)"
fi

if have python3; then
    if python3 - <<'PY' >/dev/null 2>&1
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('WebKit2', '4.1')
from gi.repository import Gtk, Gdk, WebKit2  # noqa: F401
PY
    then
        ver=$(python3 - <<'PY'
import gi
gi.require_version('WebKit2', '4.1')
from gi.repository import WebKit2
print(f"{WebKit2.MAJOR_VERSION}.{WebKit2.MINOR_VERSION}.{WebKit2.MICRO_VERSION}")
PY
)
        pass "GTK/WebKit2 4.1 (gi): WebKitGTK ${ver}"
    else
        failf "Faltan bindings GTK/WebKit (instala: sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 libwebkit2gtk-4.1-0)"
    fi
fi

# --- Códecs de vídeo (GStreamer) -------------------------------------------
if have gst-inspect-1.0; then
    h264_dec=""
    for e in avdec_h264 openh264dec vaapih264dec vah264dec vtdec_h264; do
        if gst-inspect-1.0 "$e" >/dev/null 2>&1; then
            h264_dec="$e"
            break
        fi
    done
    if gst-inspect-1.0 h264parse >/dev/null 2>&1 && [ -n "$h264_dec" ]; then
        pass "GStreamer H.264: h264parse + ${h264_dec}"
    else
        failf "Faltan códecs H.264 en GStreamer (YouTube puede quedar en negro). Instala: sudo apt install gstreamer1.0-libav gstreamer1.0-plugins-bad"
    fi
else
    failf "gst-inspect-1.0 no encontrado (instala: sudo apt install gstreamer1.0-tools)"
fi

# --- Sesión gráfica / systemd ---------------------------------------------
if [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then
    pass "sesión gráfica: DISPLAY=${DISPLAY:-} WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-} (${XDG_SESSION_TYPE:-desconocido})"
    if [ "${XDG_SESSION_TYPE:-}" = "wayland" ] && [ "$MODE" != "kiosk" ]; then
        warnf "sesión Wayland: la app no puede interceptar Super/Alt+Tab del compositor; usa modo kiosco (cage) para bloqueo real"
    fi
else
    if [ "$MODE" = "kiosk" ]; then
        pass "sin DISPLAY/WAYLAND_DISPLAY (normal en TTY; cage creará la sesión)"
    else
        failf "no hay sesión gráfica (DISPLAY/WAYLAND_DISPLAY vacíos). Ejecuta en GNOME/X11 o usa modo kiosco desde TTY"
    fi
fi

if have systemd-inhibit; then
    pass "systemd-inhibit disponible (run.sh lo usa para evitar suspensión)"
else
    failf "systemd-inhibit no encontrado (instala: sudo apt install systemd)"
fi

if have loginctl; then
    pass "loginctl disponible (bloqueo automático al terminar el vídeo)"
else
    warnf "loginctl no encontrado: al terminar el vídeo no podrá bloquear la sesión automáticamente"
fi

# --- Portapapeles (opcional) ----------------------------------------------
clipboard_ok=0
if have python3; then
    if python3 - <<'PY' >/dev/null 2>&1
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gtk, Gdk  # noqa: F401
PY
    then
        clipboard_ok=1
    fi
fi
if [ "$clipboard_ok" -eq 1 ]; then
    pass "portapapeles GTK disponible (guarda.sh puede leer el portapapeles)"
elif have xclip || have wl-paste; then
    pass "portapapeles disponible vía $(have xclip && echo xclip || echo wl-paste)"
else
    warnf "sin lector de portapapeles (xclip/wl-paste). Guarda.sh puede fallar si GTK no está disponible"
fi

# --- Scripts ejecutables ---------------------------------------------------
for f in run.sh guarda.sh kiosk.sh youtube_lock.py doctor.sh; do
    if [ -x "$f" ]; then
        pass "ejecutable: $f"
    else
        warnf "no ejecutable: $f (arregla con: chmod +x $f)"
    fi
done

# --- Kiosco ----------------------------------------------------------------
if [ "$MODE" = "kiosk" ]; then
    if have cage; then
        pass "cage disponible (modo kiosco real)"
    else
        failf "cage no encontrado (instala: sudo apt install cage)"
    fi
    if [ -n "${XDG_RUNTIME_DIR:-}" ]; then
        pass "XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR}"
    else
        warnf "XDG_RUNTIME_DIR no definido (kiosk.sh intentará usar /run/user/$(id -u))"
    fi
else
    if have cage; then
        pass "cage disponible (modo kiosco opcional)"
    else
        warnf "cage no instalado: el modo kiosco no estará disponible (instala: sudo apt install cage)"
    fi
fi

# --- Config (informativo) --------------------------------------------------
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/youtube-lock"
config_file="$config_dir/config.json"
if [ -f "$config_file" ]; then
    pass "config de contraseña existe: $config_file"
else
    warnf "sin contraseña configurada aún (la primera ejecución pedirá crearla): $config_file"
fi

printf '\nResumen: %s OK, %s avisos, %s fallos\n' "$ok" "$warn" "$fail"
if [ "$fail" -gt 0 ]; then
    echo "Estado: NO LISTO. Revisa los fallos de arriba."
    exit 1
fi
echo "Estado: LISTO."
exit 0
