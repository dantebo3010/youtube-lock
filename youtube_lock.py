#!/usr/bin/env python3
"""youtube-lock: vídeo de YouTube a pantalla completa con desbloqueo por contraseña.

Pensado para dejar la pantalla "fija" a los niños: el vídeo se reproduce a
pantalla completa, se bloquean ratón y teclado, y solo se sale con la
contraseña (Ctrl+Alt+Shift+P). Al terminar el vídeo se bloquea la sesión
del sistema y la app se cierra sola.

Requiere GTK3 + WebKitGTK 4.1 (paquetes gir1.2-webkit2-4.1 en Ubuntu).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")

from gi.repository import Gdk, GLib, Gtk, WebKit2  # noqa: E402

APP_ID = "org.daniel.YoutubeLock"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "youtube-lock"
CONFIG_FILE = CONFIG_DIR / "config.json"

# Atajo secreto para que aparezca el panel de contraseña.
UNLOCK_COMBO = "<Control><Alt><Shift>p"

# Vídeo de demostración (Big Buck Bunny, Creative Commons y embebible).
DEFAULT_VIDEO = "aqz-KE-bpKQ"

PBKDF2_ITERATIONS = 260_000

DEBUG = os.environ.get("YT_LOCK_DEBUG") == "1"

# WebKit nuevo (>= 2.40) deprecó run_javascript en favor de evaluate_javascript.
HAS_EVAL_JS = hasattr(WebKit2.WebView, "evaluate_javascript")


def debug(*args: object) -> None:
    if DEBUG:
        print("[youtube-lock]", *args, file=sys.stderr, flush=True)


# Lanza el vídeo desde el proceso de la aplicación: el parámetro autoplay no
# basta y un script dentro de la página recibe NotAllowedError, pero
# run_javascript() sí tiene permiso de reproducción.
# "terminado" se comprueba antes que nada: si no, el play() de abajo
# reiniciaría el vídeo desde el principio cuando ya había acabado.
KICK_JS = """
(() => {
    try {
        var frame = document.querySelector("iframe");
        var video = frame && frame.contentDocument
            && frame.contentDocument.querySelector("video");
        if (!video) { return "sin-video"; }
        if (video.ended) { return "terminado"; }
        if (!video.paused) { return "sonando"; }
        var p = video.play();
        if (p && p.catch) { p.catch(function () {}); }
        return "lanzado";
    } catch (e) { return String(e); }
})()
"""

CSS = b"""
.lock-window { background-color: #000000; }
.input-shield { background-color: transparent; }
.lock-panel {
    background-color: rgba(14, 14, 20, 0.97);
    border-radius: 18px;
    border: 1px solid rgba(255, 255, 255, 0.14);
    padding: 28px 32px;
}
.lock-title { color: #ffffff; font-size: 22px; font-weight: 700; }
.lock-sub { color: #b9b9c6; font-size: 13px; }
.lock-error { color: #ff6b6b; font-size: 13px; }
.lock-entry { font-size: 18px; padding: 9px 11px; border-radius: 8px; }
.lock-button { font-size: 16px; padding: 9px 20px; border-radius: 8px; }
"""


# ---------------------------------------------------------------------------
# Contraseña
# ---------------------------------------------------------------------------

def hash_password(password: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    return salt, digest


def save_config(password: str) -> None:
    salt, digest = hash_password(password)
    cfg = {
        "salt": base64.b64encode(salt).decode("ascii"),
        "hash": base64.b64encode(digest).decode("ascii"),
        "iterations": PBKDF2_ITERATIONS,
    }
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(CONFIG_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
        fh.write("\n")


def load_config() -> dict | None:
    try:
        with CONFIG_FILE.open("r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return None
    if not {"salt", "hash", "iterations"} <= set(cfg):
        return None
    return cfg


def check_password(cfg: dict, password: str) -> bool:
    try:
        salt = base64.b64decode(cfg["salt"])
        expected = base64.b64decode(cfg["hash"])
        iterations = int(cfg["iterations"])
    except (KeyError, ValueError, TypeError):
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )
    return hmac.compare_digest(digest, expected)


# ---------------------------------------------------------------------------
# URL de YouTube
# ---------------------------------------------------------------------------

def youtube_embed(url: str) -> str:
    """Convierte un ID o una URL de YouTube en URL de embed con autoplay y bucle."""
    url = url.strip()
    video_id: str | None = None

    if re.fullmatch(r"[\w-]{11}", url):
        video_id = url
    else:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if host.endswith("youtu.be"):
            video_id = parsed.path.strip("/").split("/")[0]
        elif host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
            if parsed.path.startswith("/watch"):
                video_id = parse_qs_value(parsed.query, "v")
            elif parsed.path.startswith(("/embed/", "/shorts/", "/live/")):
                video_id = parsed.path.strip("/").split("/")[1]
        if video_id and not re.fullmatch(r"[\w-]{11}", video_id):
            video_id = None

    if not video_id:
        return url

    params = {
        "autoplay": "1",
        "controls": "0",
        "rel": "0",
        "disablekb": "1",
        "fs": "0",
        "iv_load_policy": "3",
        "modestbranding": "1",
        "playsinline": "1",
    }
    query = "&".join(f"{key}={value}" for key, value in params.items())
    # Sin bucle (loop/playlist): el vídeo se reproduce una sola vez para que
    # "al terminar" se pueda detectar y bloquear la máquina.
    # nocookie en vez de www: el dominio www devuelve "Error 152-4" (vídeo no
    # disponible) cuando el embed se sirve desde un documento load_html.
    return f"https://www.youtube-nocookie.com/embed/{video_id}?{query}"


def parse_qs_value(query: str, key: str) -> str | None:
    for part in query.split("&"):
        name, _, value = part.partition("=")
        if name == key:
            return value
    return None


# ---------------------------------------------------------------------------
# Bloqueo de sesión
# ---------------------------------------------------------------------------

def lock_session() -> bool:
    """Bloquea la sesión gráfica del usuario. Devuelve True si el sistema lo aceptó."""
    session = os.environ.get("XDG_SESSION_ID")
    attempts = [
        ["loginctl", "lock-session"] + ([session] if session else []),
        ["loginctl", "lock-sessions"],
        ["gnome-screensaver-command", "-l"],
    ]
    for cmd in attempts:
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=10)
        except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
            continue  # herramienta no instalada: probar la siguiente
        if proc.returncode == 0:
            debug("sesión bloqueada con:", " ".join(cmd))
            return True
        debug(
            "no bloqueó", cmd[0] + ":",
            proc.stderr.decode(errors="replace").strip() or f"código {proc.returncode}",
        )
    return False


# ---------------------------------------------------------------------------
# Ventana
# ---------------------------------------------------------------------------

class LockWindow(Gtk.Window):
    def __init__(self, app: Gtk.Application, cfg: dict | None, video_url: str,
                 windowed: bool = False):
        super().__init__(title="YouTube Lock")
        self.app = app
        self.cfg = cfg
        self.video_url = video_url
        self.windowed = windowed
        self.panel_visible = False
        self.video_loaded = False
        self._kick_attempts = 0
        self._keyboard_grabbed = False

        self.get_style_context().add_class("lock-window")
        self.set_decorated(False)
        self.set_default_size(1280, 720)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.connect("delete-event", self._on_delete)
        self.connect("destroy", self._on_window_destroy)
        self.connect("key-press-event", self._on_key)
        self.connect("window-state-event", self._on_window_state)

        self._build_ui()
        self._build_panel()

    # -- construcción -------------------------------------------------------

    def _build_ui(self) -> None:
        self.webview = WebKit2.WebView()
        self.webview.set_background_color(Gdk.RGBA(0, 0, 0, 1))
        settings = self.webview.get_settings()
        settings.set_media_playback_requires_user_gesture(False)
        settings.set_media_playback_allows_inline(True)
        settings.set_enable_webaudio(True)
        settings.set_enable_developer_extras(False)
        settings.set_enable_fullscreen(False)
        settings.set_javascript_can_open_windows_automatically(False)
        self.webview.connect("context-menu", lambda *args: True)
        self.webview.connect("create", self._on_create)
        self.webview.connect("key-press-event", self._on_key)
        self.webview.connect("load-changed", self._on_load_changed)
        self.webview.connect("load-failed", self._on_load_failed)
        try:
            self.webview.connect("console-message", self._on_console_message)
        except TypeError:
            pass

        self.shield = Gtk.EventBox()
        self.shield.get_style_context().add_class("input-shield")
        self.shield.set_halign(Gtk.Align.FILL)
        self.shield.set_valign(Gtk.Align.FILL)
        self.shield.set_hexpand(True)
        self.shield.set_vexpand(True)
        self.shield.set_can_focus(False)
        mask = (
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.SMOOTH_SCROLL_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.TOUCH_MASK
        )
        touchpad = getattr(Gdk.EventMask, "TOUCHPAD_GESTURE_MASK", 0)
        self.shield.add_events(mask | touchpad)
        for signal in (
            "button-press-event",
            "button-release-event",
            "scroll-event",
            "smooth-scroll-event",
            "motion-notify-event",
            "touch-event",
            "touchpad-gesture-event",
        ):
            try:
                self.shield.connect(signal, lambda *args: True)
            except TypeError:
                pass  # señal no disponible en esta versión de GTK
        self.shield.connect("realize", self._on_shield_realize)

        self.panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.panel.get_style_context().add_class("lock-panel")
        self.panel.set_halign(Gtk.Align.CENTER)
        self.panel.set_valign(Gtk.Align.CENTER)
        self.panel.set_size_request(440, -1)
        self.panel.set_no_show_all(True)

        overlay = Gtk.Overlay()
        overlay.add(self.webview)
        overlay.add_overlay(self.shield)
        overlay.add_overlay(self.panel)
        self.add(overlay)

    def _build_panel(self) -> None:
        for child in list(self.panel.get_children()):
            self.panel.remove(child)

        setup = self.cfg is None
        title = "Configura el bloqueo" if setup else "Pantalla bloqueada"
        subtitle = (
            "Crea una contraseña para poder salir del vídeo."
            if setup
            else "Introduce la contraseña para salir."
        )

        title_label = Gtk.Label(label=title, xalign=0)
        title_label.get_style_context().add_class("lock-title")
        sub_label = Gtk.Label(label=subtitle, xalign=0)
        sub_label.get_style_context().add_class("lock-sub")
        sub_label.set_line_wrap(True)

        self.entry = self._make_entry("Contraseña")
        self.panel.pack_start(title_label, False, False, 0)
        self.panel.pack_start(sub_label, False, False, 0)
        self.panel.pack_start(self.entry, False, False, 4)

        self.entry2 = None
        if setup:
            self.entry2 = self._make_entry("Repite la contraseña")
            self.panel.pack_start(self.entry2, False, False, 0)

        self.error = Gtk.Label(label="", xalign=0)
        self.error.get_style_context().add_class("lock-error")
        self.error.set_line_wrap(True)
        self.panel.pack_start(self.error, False, False, 0)

        button = Gtk.Button(label="Guardar contraseña" if setup else "Desbloquear")
        button.get_style_context().add_class("lock-button")
        button.set_can_default(True)
        button.connect("clicked", self._on_submit)
        self.panel.pack_start(button, False, False, 4)

        self.entry.connect("activate", self._on_submit)
        if self.entry2 is not None:
            self.entry2.connect("activate", self._on_submit)
        self.panel.hide()

    def _make_entry(self, placeholder: str) -> Gtk.Entry:
        entry = Gtk.Entry()
        entry.get_style_context().add_class("lock-entry")
        entry.set_visibility(False)
        entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        entry.set_placeholder_text(placeholder)
        entry.set_width_chars(24)
        entry.set_activates_default(True)
        entry.connect("key-press-event", self._on_entry_key)
        return entry

    # -- vídeo --------------------------------------------------------------

    def load_video(self) -> None:
        if self.video_loaded or self.cfg is None:
            return
        self.video_loaded = True
        debug("cargando vídeo:", self.video_url)
        # YouTube rechaza el embed como documento principal (error 153) si no
        # hay Referer. Cargamos una página contenedora con origen de YouTube.
        wrapper = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="referrer" content="origin">
<style>
html, body {{
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    background: #000;
    overflow: hidden;
}}
iframe {{
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    border: 0;
}}
</style>
</head>
<body>
<iframe src="{html.escape(self.video_url, quote=True)}"
        allow="autoplay; encrypted-media; picture-in-picture"
        allowfullscreen></iframe>
</body>
</html>"""
        # Base = origen del iframe: mismo origen (para poder arrancar el
        # reproductor desde aquí) y Referer válido de YouTube.
        self.webview.load_html(wrapper, "https://www.youtube-nocookie.com/")

    # -- eventos ------------------------------------------------------------

    def _on_create(self, _webview, _action):
        return None  # bloquea ventanas emergentes

    def _on_load_changed(self, _webview, event):
        debug("load-changed:", event)
        if event == WebKit2.LoadEvent.FINISHED and self._kick_attempts == 0:
            # Primer intento de arranque; los siguientes se reprograman solos.
            GLib.timeout_add(1500, self._kick_playback)

    def _eval_js(self, script: str, callback) -> None:
        """Ejecuta JS en el frame principal (evaluate_javascript si existe)."""
        if HAS_EVAL_JS:
            self.webview.evaluate_javascript(script, -1, None, None, None, callback, None)
        else:
            self.webview.run_javascript(script, None, callback, None)

    def _kick_playback(self):
        self._kick_attempts += 1
        try:
            self._eval_js(KICK_JS, self._on_kick_done)
        except (GLib.Error, TypeError) as exc:
            debug("kick no enviado:", exc)
        return False

    def _on_kick_done(self, _webview, res, _user):
        try:
            if HAS_EVAL_JS:
                value = self.webview.evaluate_javascript_finish(res)
            else:
                value = self.webview.run_javascript_finish(res)
                if hasattr(value, "get_js_value"):
                    value = value.get_js_value()
            result = value.to_string()
        except (GLib.Error, TypeError, AttributeError) as exc:
            debug("kick error:", exc)
            result = "error"
        debug(f"kick #{self._kick_attempts}:", result)
        if result == "terminado":
            # Fin del vídeo: bloquear la máquina y dejar de reprogramar kicks.
            GLib.idle_add(self._on_video_finished)
            return False
        # Revisar menos a menudo cuando ya suena, para reanudar si YouTube lo
        # pausa (anuncios, por ejemplo).
        GLib.timeout_add(6000 if result == "sonando" else 2500, self._kick_playback)

    def _on_video_finished(self) -> None:
        """El vídeo terminó: bloquear la sesión del sistema y cerrar la app."""
        debug("vídeo terminado")
        # Modo ventana (pruebas): no se bloquea, para no encerrar al que prueba.
        if self.windowed:
            debug("modo ventana: no se bloquea la sesión")
            return
        # Modo kiosco (cage): no hay pantalla de bloqueo de GNOME y salir
        # dejaría la TTY a la vista; la propia app sigue siendo el candado.
        if os.environ.get("YT_LOCK_KIOSK") == "1":
            debug("modo kiosco: la app sigue activa como candado")
            return
        if lock_session():
            # Dejar tiempo a que aparezca la pantalla de bloqueo antes de
            # cerrar, para que no se vea el escritorio por un instante.
            GLib.timeout_add(1500, self.app.quit)
        else:
            # Sin bloqueo posible: la app sigue ahí, protegida por contraseña.
            debug("no se pudo bloquear la sesión: la app se queda activa")

    def _on_load_failed(self, _webview, event, uri, error):
        debug("load-failed:", event, uri, error.message)
        return False

    def _on_console_message(self, _webview, *args):
        debug("console:", *args)
        return False

    def _grab_keyboard(self):
        """Atrapa TODO el teclado a nivel X11/Wayland mientras el panel está oculto.

        Sin esto, el compositor (Cinnamon/GNOME) procesa Super, Alt+Tab, etc.
        antes de que la ventana reciba la tecla.
        """
        if self.windowed or self.panel_visible or self._keyboard_grabbed:
            return False
        gdk_window = self.get_window()
        if gdk_window is None:
            return False
        display = self.get_display()
        seat = display.get_default_seat() if display is not None else None
        if seat is None:
            return False
        try:
            status = seat.grab(
                gdk_window,
                Gdk.SeatCapabilities.KEYBOARD,
                False,
                None, None, None, None,
            )
        except (GLib.Error, TypeError) as exc:
            debug("keyboard grab error:", exc)
            return False
        self._keyboard_grabbed = status == Gdk.GrabStatus.SUCCESS
        debug("keyboard grab:", status)
        return False

    def _ungrab_keyboard(self):
        if not self._keyboard_grabbed:
            return
        display = self.get_display()
        seat = display.get_default_seat() if display is not None else None
        if seat is not None:
            try:
                seat.ungrab()
            except (GLib.Error, TypeError):
                pass
        self._keyboard_grabbed = False
        debug("keyboard ungrab")

    def _on_window_destroy(self, *_args):
        self._ungrab_keyboard()

    def _on_delete(self, *_args):
        return False if self.windowed else True

    def _on_window_state(self, _widget, event):
        if not self.windowed and not (event.new_window_state & Gdk.WindowState.FULLSCREEN):
            GLib.idle_add(self._ensure_fullscreen)
        elif not self.windowed:
            GLib.timeout_add(300, self._grab_keyboard)
        return False

    def _ensure_fullscreen(self):
        if not self.windowed:
            self.fullscreen()
        return False

    def _on_shield_realize(self, widget):
        GLib.idle_add(self._blank_cursor, widget)
        return False

    def _blank_cursor(self, widget):
        try:
            cursor = Gdk.Cursor.new_for_display(
                widget.get_display(), Gdk.CursorType.BLANK_CURSOR
            )
            window = widget.get_window()
            if window is not None:
                window.set_cursor(cursor)
        except (TypeError, AttributeError):
            pass
        return False

    def _on_key(self, _widget, event):
        state = event.state & Gtk.accelerator_get_default_mod_mask()
        combo_key, combo_mods = Gtk.accelerator_parse(UNLOCK_COMBO)

        if event.keyval == Gdk.KEY_Escape:
            return True

        if (
            combo_key
            and Gdk.keyval_to_lower(event.keyval) == Gdk.keyval_to_lower(combo_key)
            and state == combo_mods
        ):
            if not self.panel_visible:
                self.show_panel()
            return True

        if self.panel_visible:
            # Dejar escribir en el campo, pero bloquear atajos con Ctrl/Alt.
            if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK):
                return True
            return False

        return True  # con el panel oculto, se traga todo el teclado

    def _on_entry_key(self, _widget, event):
        if event.keyval == Gdk.KEY_Escape:
            return True
        return False

    def show_panel(self) -> None:
        if self.panel_visible:
            return
        self._ungrab_keyboard()
        self.panel_visible = True
        # El panel tiene no_show_all para que no aparezca al mostrar la
        # ventana; hay que desactivarlo temporalmente para poder mostrarlo.
        self.panel.set_no_show_all(False)
        self.panel.show_all()
        self.panel.set_no_show_all(True)
        self.error.set_text("")
        self.entry.set_text("")
        if self.entry2 is not None:
            self.entry2.set_text("")
        GLib.idle_add(self.entry.grab_focus)
        self.entry.grab_focus()

    def hide_panel(self) -> None:
        self.panel_visible = False
        self.panel.hide()
        self.webview.grab_focus()
        if not self.windowed:
            GLib.timeout_add(150, self._grab_keyboard)

    def _on_submit(self, *_args) -> None:
        if self.cfg is None:
            password = self.entry.get_text()
            repeated = self.entry2.get_text() if self.entry2 is not None else password
            if len(password) < 4:
                self.error.set_text("Usa al menos 4 caracteres.")
                return
            if password != repeated:
                self.error.set_text("Las contraseñas no coinciden.")
                self.entry2.set_text("")
                self.entry2.grab_focus()
                return
            try:
                save_config(password)
            except OSError as exc:
                self.error.set_text(f"No se pudo guardar: {exc}")
                return
            self.cfg = load_config()
            if self.cfg is None:
                self.error.set_text("No se pudo leer la configuración guardada.")
                return
            self.hide_panel()
            self.load_video()
            return

        if check_password(self.cfg, self.entry.get_text()):
            self.app.quit()
        else:
            self.error.set_text("Contraseña incorrecta.")
            self.entry.set_text("")
            self.entry.grab_focus()


# ---------------------------------------------------------------------------
# Aplicación
# ---------------------------------------------------------------------------

class LockApp(Gtk.Application):
    def __init__(self, cfg: dict | None, video_url: str, windowed: bool):
        super().__init__(application_id=APP_ID)
        self.cfg = cfg
        self.video_url = video_url
        self.windowed = windowed
        self.window: LockWindow | None = None
        self.inhibit_cookie = 0

    def do_activate(self) -> None:
        if self.window is None:
            self.window = LockWindow(self, self.cfg, self.video_url, self.windowed)
            self.add_window(self.window)
            self.window.connect("destroy", self._on_destroy)

        self.window.show_all()
        self.window.present()
        if not self.windowed:
            self.window.fullscreen()
            GLib.timeout_add(300, self.window._grab_keyboard)

        try:
            self.inhibit_cookie = self.inhibit(
                self.window,
                Gtk.ApplicationInhibitFlags.IDLE | Gtk.ApplicationInhibitFlags.SUSPEND,
                "Reproduciendo vídeo en pantalla completa",
            )
        except GLib.Error:
            self.inhibit_cookie = 0

        if self.cfg is None:
            self.window.show_panel()
        else:
            self.window.load_video()
            self.window.webview.grab_focus()

    def _on_destroy(self, *_args) -> None:
        if self.inhibit_cookie:
            self.uninhibit(self.inhibit_cookie)
            self.inhibit_cookie = 0


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Vídeo de YouTube a pantalla completa con desbloqueo por contraseña."
    )
    parser.add_argument(
        "url",
        nargs="?",
        help="URL o ID de YouTube (por defecto, un vídeo de demostración).",
    )
    parser.add_argument(
        "--windowed",
        action="store_true",
        help="Ventana normal en vez de pantalla completa (para probar).",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Borra la contraseña guardada y sale.",
    )
    args = parser.parse_args()

    if args.reset:
        try:
            CONFIG_FILE.unlink()
        except FileNotFoundError:
            print("No había contraseña guardada.")
        else:
            print(f"Contraseña eliminada ({CONFIG_FILE}).")
        return 0

    Gtk.init([])
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(),
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )

    cfg = load_config()
    url = youtube_embed(args.url) if args.url else youtube_embed(DEFAULT_VIDEO)
    app = LockApp(cfg, url, args.windowed)
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
