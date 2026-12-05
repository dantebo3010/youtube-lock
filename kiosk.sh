#!/usr/bin/env bash
# Modo kiosco real: ejecutar desde una TTY (Ctrl+Alt+F3), no desde GNOME.
# cage -s permite volver a GNOME con Ctrl+Alt+F2 (escape de seguridad).
# Quita -s si quieres bloqueo máximo (¡ojo: sin salida si olvidas la contraseña!).
set -euo pipefail
cd "$(dirname "$0")"

# Sin argumentos: usar el último vídeo guardado con ./guarda.sh
# (copiar URL en el navegador → ./guarda.sh en GNOME → aquí sin argumentos).
if [ "$#" -eq 0 ]; then
    ULTIMO="${XDG_CONFIG_HOME:-$HOME/.config}/youtube-lock/ultimo_video.txt"
    if [ -s "$ULTIMO" ]; then
        set -- "$(cat "$ULTIMO")"
        echo "Último vídeo guardado: $1"
    fi
fi

if ! command -v cage >/dev/null 2>&1; then
    echo "Falta cage. Instálalo con: sudo apt install cage" >&2
    exit 1
fi

# Entorno mínimo si se lanza desde una TTY.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "$XDG_RUNTIME_DIR/bus" ]; then
    export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
fi
# Distribución de teclado para que la contraseña se escriba igual que en GNOME.
export XKB_DEFAULT_LAYOUT="${XKB_DEFAULT_LAYOUT:-es}"
# La app sabe que está en kiosco: al terminar el vídeo no intenta bloquear la
# sesión (aquí no hay pantalla de bloqueo de GNOME) y sigue ella como candado.
export YT_LOCK_KIOSK=1

exec cage -s -- python3 youtube_lock.py "$@"
