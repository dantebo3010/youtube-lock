# Cómo contribuir

¡Gracias por querer mejorar `youtube-lock`! Las contribuciones de cualquier
tipo son bienvenidas: reportar fallos, probar en otros sistemas, mejorar la
documentación o enviar código.

## Antes de empezar

- Para bugs o dudas, abre un **issue** usando la plantilla correspondiente.
- Para cambios grandes (nuevas funciones, refactors importantes), abre primero
  un issue para comentar el enfoque y evitar trabajo duplicado.
- Para cambios pequeños y claros, puedes enviar directamente un **pull request**.

## Entorno de desarrollo

Requisitos: Linux con Python 3, GTK 3, WebKit2GTK 4.1 y GStreamer con códecs
H.264. `cage` solo hace falta para el modo kiosco.

```bash
make setup    # instala dependencias en Ubuntu/Debian (requiere sudo)
make doctor   # comprueba que el entorno está listo
make check    # comprobación rápida de sintaxis
```

Prueba tu cambio en la sesión gráfica con:

```bash
./run.sh "https://www.youtube.com/watch?v=aqz-KE-bpKQ"
```

## Pautas para pull requests

1. Mantén los cambios centrados en un único tema.
2. Sigue el estilo del código existente (Python 3, sin dependencias nuevas si
   se pueden evitar).
3. Ejecuta `make check` antes de enviar el PR.
4. Explica en el PR **qué** cambias y **cómo** lo has probado, indicando
   distribución, versión de GNOME/Wayland/X11 y si usaste modo kiosco.
5. Actualiza el `README.md` si cambias el comportamiento o la instalación.

## Ideas de contribución

¿No sabes por dónde empezar? Revisa los issues con la etiqueta
[`good first issue`](https://github.com/dncfer/youtube-lock/labels/good%20first%20issue)
o [`help wanted`](https://github.com/dncfer/youtube-lock/labels/help%20wanted).
Algunas áreas donde hace falta ayuda:

- Probar en Wayland, X11 y distintos compositores/escritorios.
- Empaquetado (`.deb`, Flatpak, AUR, etc.).
- Traducciones de la interfaz.
- Tests automatizados y mejoras del `doctor.sh`.
- Documentación y vídeos/capturas de demostración.

## Código de conducta

Sé respetuoso y constructivo. Este es un proyecto pequeño y mantenido en tiempo
libre: la paciencia y la buena fe ayudan mucho.
