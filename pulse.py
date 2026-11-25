#!/usr/bin/env python3
"""
Pulse – aplikacja w okienku (jak Spotify).

    pulse              -> okno aplikacji
    pulse --browser    -> otwórz w przeglądarce zamiast okna
    pulse --server     -> sam serwer na 0.0.0.0:8080 (np. Proxmox / kontener)

Okno:
  Linux   -> GTK + WebKit z repozytoriów (Arch: webkit2gtk-4.1, Debian: gir1.2-webkit2-4.1)
  Windows -> pywebview (Edge WebView2, wbudowany w Windows 10/11)
  awaryjnie -> zwykła przeglądarka
"""
import os
import socket
import sys
import threading
import urllib.request
import webbrowser

# zbudowana aplikacja bez konsoli (Windows) nie ma stdout/stderr
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

# częsta przyczyna białego/czarnego okna WebKitGTK na NVIDII / Waylandzie
os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
DESKTOP_PORT = 47823


def already_running(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/settings", timeout=1) as r:
            return b"Pulse" in r.read()
    except Exception:  # noqa
        return False


def port_free(port):
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def icon_path():
    for p in (os.path.join(HERE, "assets", "pulse-256.png"),
              "/usr/share/icons/hicolor/256x256/apps/pulse-music.png"):
        if os.path.exists(p):
            return p
    return None


# ------------------------------------------------------------------ okna

def gtk_window(url, data_dir):
    import gi
    for v in ("4.1", "4.0"):
        try:
            gi.require_version("WebKit2", v)
            break
        except ValueError:
            continue
    else:
        raise ImportError("brak WebKit2GTK")
    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk, WebKit2

    GLib.set_prgname("pulse-music")    # = StartupWMClass w pulse-music.desktop
    GLib.set_application_name("Pulse")

    store = os.path.join(data_dir, "webview")
    mgr = WebKit2.WebsiteDataManager(base_data_directory=store,
                                     base_cache_directory=os.path.join(store, "cache"))
    ctx = WebKit2.WebContext.new_with_website_data_manager(mgr)
    view = WebKit2.WebView.new_with_context(ctx)
    st = view.get_settings()
    st.set_media_playback_requires_user_gesture(False)
    st.set_javascript_can_access_clipboard(True)
    st.set_enable_developer_extras(True)       # PPM -> Zbadaj element

    def on_policy(_view, decision, kind):
        # linki "otwórz na YouTube" -> systemowa przeglądarka
        if kind == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
            webbrowser.open(decision.get_navigation_action().get_request().get_uri())
            decision.ignore()
            return True
        return False

    view.connect("decide-policy", on_policy)

    win = Gtk.Window(title="Pulse")
    win.set_default_size(1280, 800)
    if icon_path():
        win.set_icon_from_file(icon_path())
    win.add(view)
    win.connect("destroy", Gtk.main_quit)
    view.load_uri(url)
    win.show_all()
    Gtk.main()


def pywebview_window(url, data_dir):
    import webview
    webview.create_window("Pulse", url, width=1280, height=800, min_size=(380, 560),
                          background_color="#0b0b0f", text_select=False)
    webview.start(private_mode=False, storage_path=os.path.join(data_dir, "webview"),
                  icon=icon_path())


def browser_window(url):
    webbrowser.open(url)
    print(f"Pulse działa w przeglądarce: {url}\nZamknij to okno / Ctrl+C, żeby wyłączyć.")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass


def open_window(url, data_dir, force_browser=False):
    if not force_browser:
        order = [pywebview_window] if sys.platform == "win32" else [gtk_window, pywebview_window]
        for fn in order:
            try:
                fn(url, data_dir)
                return
            except Exception as e:  # noqa
                print(f"[pulse] {fn.__name__} niedostępne: {e}", file=sys.stderr)
    browser_window(url)


# ------------------------------------------------------------------ start

def main():
    args = sys.argv[1:]
    if "--server" in args:
        os.environ.setdefault("HOST", "0.0.0.0")
        import app as pulse_app
        port = int(os.environ.get("PORT", 8080))
        print(f"Pulse (serwer) -> http://0.0.0.0:{port}  dane: {pulse_app.DATA_DIR}")
        pulse_app.app.run(host=os.environ["HOST"], port=port, threaded=True)
        return

    port = int(os.environ.get("PULSE_PORT", DESKTOP_PORT))
    url = f"http://127.0.0.1:{port}/"

    if not port_free(port) and already_running(port):
        # Pulse już działa (np. drugie kliknięcie ikony) – tylko nowe okno
        from app import DATA_DIR
        open_window(url, DATA_DIR, "--browser" in args)
        return

    import app as pulse_app
    from werkzeug.serving import make_server

    srv = make_server("127.0.0.1", port, pulse_app.app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        open_window(url, pulse_app.DATA_DIR, "--browser" in args)
    finally:
        pulse_app.rpc.clear()
        srv.shutdown()


if __name__ == "__main__":
    main()
