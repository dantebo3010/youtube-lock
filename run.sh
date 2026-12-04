#!/usr/bin/env bash
# Lanza YouTube Lock en la sesión gráfica actual.
# Uso: ./run.sh [URL_DE_YOUTUBE]
set -euo pipefail
cd "$(dirname "$0")"

# Sin argumentos: usar el último vídeo guardado con ./guarda.sh
# (si no hay, la app usa su vídeo de demostración).
if [ "$#" -eq 0 ]; then
    ULTIMO="${XDG_CONFIG_HOME:-$HOME/.config}/youtube-lock/ultimo_video.txt"
    if [ -s "$ULTIMO" ]; then
        set -- "$(cat "$ULTIMO")"
        echo "Último vídeo guardado: $1"
    fi
fi

exec systemd-inhibit \
    --what=idle:sleep \
    --who="youtube-lock" \
    --why="Vídeo en pantalla completa para niños" \
    python3 youtube_lock.py "$@"
