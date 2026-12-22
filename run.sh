#!/usr/bin/env bash
# Lanza YouTube Lock en la sesión gráfica actual.
# Uso: ./run.sh [URL_DE_YOUTUBE]
#
# Sin argumentos: guarda automáticamente el vídeo que tengas copiado en el
# portapapeles (lo que hacía ./guarda.sh a mano) y lo reproduce. Si el
# portapapeles no tiene una URL de YouTube, se usa el último vídeo guardado
# o, en su defecto, la demostración.
set -euo pipefail
cd "$(dirname "$0")"

if [ "$#" -eq 0 ]; then
    # Guardar el portapapeles automáticamente. --quiet: sin salida propia;
    # los errores se descartan y aquí se avisa con un mensaje claro.
    if bash ./guarda.sh --quiet 2>/dev/null; then
        ORIGEN="portapapeles"
    else
        ORIGEN="último guardado"
        echo "Aviso: no había una URL de YouTube en el portapapeles." >&2
    fi

    ULTIMO="${XDG_CONFIG_HOME:-$HOME/.config}/youtube-lock/ultimo_video.txt"
    if [ -s "$ULTIMO" ]; then
        set -- "$(cat "$ULTIMO")"
        echo "Vídeo ($ORIGEN): $1"
    else
        echo "Sin vídeo guardado: se usará la demostración." >&2
    fi
fi

exec systemd-inhibit \
    --what=idle:sleep \
    --who="youtube-lock" \
    --why="Vídeo en pantalla completa para niños" \
    python3 youtube_lock.py "$@"
