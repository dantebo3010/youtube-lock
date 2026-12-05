#!/usr/bin/env bash
# guardar el vídeo actual del portapapeles como "último vídeo"
# Flujo: copias la URL en Brave (Ctrl+C) → ejecutas esto en GNOME →
#       cambias a la TTY (Ctrl+Alt+F3) → "./kiosk.sh" sin argumentos.
# Uso: ./guarda.sh [--quiet]   (--quiet: sin mensajes de éxito; lo usa run.sh)
set -euo pipefail
cd "$(dirname "$0")"

QUIETO=0
for arg in "$@"; do
    case "$arg" in
        -q|--quiet)
            QUIETO=1
            ;;
        -h|--help)
            echo "Uso: ./guarda.sh [--quiet]"
            echo "Guarda la URL de YouTube del portapapeles como último vídeo"
            echo "(${XDG_CONFIG_HOME:-$HOME/.config}/youtube-lock/ultimo_video.txt)."
            exit 0
            ;;
        *)
            echo "Opción desconocida: $arg (prueba --quiet)" >&2
            exit 2
            ;;
    esac
done

CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/youtube-lock"
ULTIMO="$CONFIG_DIR/ultimo_video.txt"

# --- 1. leer el portapapeles ------------------------------------------------
# Primero vía GTK (funciona en Wayland y ve lo que copian las apps Wayland y
# XWayland); si no, xclip; si no, wl-paste.
TEXT=""
if command -v python3 >/dev/null 2>&1; then
    TEXT=$(python3 - <<'PY' 2>/dev/null || true
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk
text = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text()
print(text if text else "", end="")
PY
)
fi
if [ -z "$TEXT" ] && command -v xclip >/dev/null 2>&1; then
    TEXT=$(xclip -o -selection clipboard 2>/dev/null || true)
fi
if [ -z "$TEXT" ] && command -v wl-paste >/dev/null 2>&1; then
    TEXT=$(wl-paste --no-newline 2>/dev/null || true)
fi

TEXT=$(printf '%s' "$TEXT" | tr -d '\r' | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')
if [ -z "$TEXT" ]; then
    echo "El portapapeles está vacío. Copia la URL del vídeo (Ctrl+C) y vuelve a probar." >&2
    exit 1
fi

# --- 2. extraer el ID de vídeo (11 caracteres) ------------------------------
ID=""
if [[ "$TEXT" =~ ^[A-Za-z0-9_-]{11}$ ]]; then
    ID="$TEXT"
elif [[ "$TEXT" =~ [?\&]v=([A-Za-z0-9_-]{11}) ]]; then
    ID="${BASH_REMATCH[1]}"
elif [[ "$TEXT" =~ youtu\.be/([A-Za-z0-9_-]{11}) ]]; then
    ID="${BASH_REMATCH[1]}"
elif [[ "$TEXT" =~ /(shorts|embed|live)/([A-Za-z0-9_-]{11}) ]]; then
    ID="${BASH_REMATCH[2]}"
elif [[ "$TEXT" =~ [A-Za-z0-9_-]{11} ]]; then
    # último recurso: primer grupo con forma de ID
    ID="${BASH_REMATCH[1]}"
else
    echo "No reconozco un vídeo de YouTube en lo copiado:" >&2
    echo "  $TEXT" >&2
    echo "Copia la dirección del vídeo (https://www.youtube.com/watch?v=...)." >&2
    exit 1
fi

# --- 3. guardar -------------------------------------------------------------
mkdir -p "$CONFIG_DIR"
printf '%s\n' "$ID" > "$ULTIMO"
if [ "$QUIETO" -eq 0 ]; then
    echo "Último vídeo guardado: $ID"
    echo "En la TTY: ./kiosk.sh   (sin argumentos usa este vídeo)"
fi
