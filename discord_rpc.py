"""
Discord Rich Presence bez zewnętrznych bibliotek (Windows + Linux).
Gada z lokalnym Discordem przez IPC (named pipe / unix socket).
Pokazuje "Słucha Pulse" z tytułem, wykonawcą, okładką i paskiem czasu.
"""
import json
import os
import socket
import struct
import sys
import threading
import time
import uuid

OP_HANDSHAKE, OP_FRAME, OP_CLOSE = 0, 1, 2


class _Pipe:
    """Jedno połączenie IPC z jednym klientem Discorda."""

    def __init__(self, path):
        self.path = path
        self.sock = None
        self.f = None
        self.user = "?"

    def open(self):
        if sys.platform == "win32":
            self.f = open(self.path, "r+b", buffering=0)
        else:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(3)
            s.connect(self.path)
            self.sock = s

    def _write(self, data):
        if self.f:
            self.f.write(data)
        else:
            self.sock.sendall(data)

    def _read(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.f.read(n - len(buf)) if self.f else self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("Discord zamknął połączenie")
            buf += chunk
        return buf

    def send(self, op, payload):
        data = json.dumps(payload).encode()
        self._write(struct.pack("<II", op, len(data)) + data)
        op_r, length = struct.unpack("<II", self._read(8))
        resp = json.loads(self._read(length).decode() or "{}")
        if op_r == OP_CLOSE:
            raise ConnectionError(resp.get("message", "zamknięte"))
        return resp

    def close(self):
        for x in (self.f, self.sock):
            try:
                if x:
                    x.close()
            except OSError:
                pass
        self.f = self.sock = None


def _all_ipc_paths():
    """Wszystkie gniazda Discorda na komputerze (oficjalny, flatpak, snap, Vesktop, arRPC...)."""
    if sys.platform == "win32":
        return [rf"\\.\pipe\discord-ipc-{i}" for i in range(10)]
    bases = [os.environ.get(k) for k in ("XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP")]
    bases = [b for b in bases if b] + ["/tmp", f"/run/user/{os.getuid()}"]
    subs = ["", "app/com.discordapp.Discord", "app/com.discordapp.DiscordCanary",
            "app/com.discordapp.DiscordPTB", "snap.discord", "snap.discord-canary",
            ".flatpak/dev.vencord.Vesktop/xdg-run", "app/dev.vencord.Vesktop"]
    seen, out = set(), []
    for b in bases:
        for s in subs:
            for i in range(10):
                p = os.path.join(b, s, f"discord-ipc-{i}")
                if os.path.exists(p):
                    real = os.path.realpath(p)
                    if real not in seen:
                        seen.add(real)
                        out.append(p)
    return out


class DiscordRPC:
    """
    Wątek w tle. Łączy się z KAŻDYM uruchomionym Discordem naraz
    (np. Discord + drugi klient na multikoncie, albo Discord + arRPC)
    i wysyła mu najnowszy stan (max ~1 aktualizacja / 2 s).
    """

    def __init__(self):
        self.client_id = ""
        self.enabled = False
        self.pipes = {}              # path -> _Pipe
        self.connected_id = None
        self.pending = None          # najnowsza aktywność (None = wyczyść)
        self.dirty = False
        self.status = "wyłączone"
        self.cv = threading.Condition()
        threading.Thread(target=self._loop, daemon=True).start()

    # ---- API dla aplikacji
    def configure(self, enabled, client_id):
        with self.cv:
            self.enabled = bool(enabled and client_id)
            self.client_id = (client_id or "").strip()
            self.dirty = True
            self.cv.notify()

    def set_activity(self, activity):
        with self.cv:
            self.pending = activity
            self.dirty = True
            self.cv.notify()

    def clear(self):
        self.set_activity(None)

    # ---- wnętrze
    def _drop(self, path):
        p = self.pipes.pop(path, None)
        if p:
            p.close()

    def _disconnect_all(self):
        for path in list(self.pipes):
            self._drop(path)
        self.connected_id = None

    def _scan(self):
        """Dołącza nowe klienty Discorda, które pojawiły się od ostatniego razu."""
        if self.connected_id != self.client_id:
            self._disconnect_all()
            self.connected_id = self.client_id
        new = []
        for path in _all_ipc_paths():
            if path in self.pipes:
                continue
            p = _Pipe(path)
            try:
                p.open()
                r = p.send(OP_HANDSHAKE, {"v": 1, "client_id": self.client_id})
                if r.get("evt") != "READY":
                    raise ConnectionError(r)
                p.user = ((r.get("data") or {}).get("user") or {}).get("username", "?")
                self.pipes[path] = p
                new.append(p)
            except Exception:  # noqa – zajęte / martwe gniazdo
                p.close()
        return new

    def _update_status(self):
        if not self.enabled:
            self.status = "wyłączone"
        elif not self.pipes:
            self.status = "Discord nie jest uruchomiony"
        else:
            self.status = "Połączono: " + ", ".join(p.user for p in self.pipes.values())

    def _push_all(self, activity):
        for path, p in list(self.pipes.items()):
            try:
                resp = p.send(OP_FRAME, {
                    "cmd": "SET_ACTIVITY",
                    "args": {"pid": os.getpid(), "activity": activity},
                    "nonce": str(uuid.uuid4()),
                })
                if resp.get("evt") == "ERROR":
                    self.status = f"Discord odrzucił dane: {(resp.get('data') or {}).get('message')}"
            except Exception:  # noqa – ten klient się zamknął
                self._drop(path)

    def _loop(self):
        while True:
            with self.cv:
                if not self.dirty:
                    self.cv.wait(timeout=15)
                force = self.dirty
                self.dirty = False
                enabled, activity = self.enabled, self.pending
            try:
                if not enabled:
                    if self.pipes:
                        self._push_all(None)
                    self._disconnect_all()
                else:
                    new = self._scan()
                    if force:
                        self._push_all(activity)
                    elif new and activity:
                        # nowy Discord włączony w trakcie słuchania
                        for p in new:
                            try:
                                p.send(OP_FRAME, {"cmd": "SET_ACTIVITY",
                                                  "args": {"pid": os.getpid(), "activity": activity},
                                                  "nonce": str(uuid.uuid4())})
                            except Exception:  # noqa
                                self._drop(p.path)
            except Exception:  # noqa
                pass
            self._update_status()
            time.sleep(2)


def cover_url(track):
    """Okładka, którą Discord da radę pobrać (publiczny https, jpg/png)."""
    if track.get("youtube_id"):
        # stały jpg 16:9 bez czarnych pasów (yt-dlp często daje .webp, którego Discord nie łyka)
        return f"https://i.ytimg.com/vi/{track['youtube_id']}/mqdefault.jpg"
    if track.get("remote_cover"):
        return track["remote_cover"]       # znaleziona w iTunes / Deezer
    thumb = track.get("thumbnail") or ""
    if thumb.startswith("https://") and not thumb.lower().split("?")[0].endswith(".webp") and len(thumb) < 250:
        return thumb
    return None   # nic nie znaleziono – zostaje logo Pulse


def build_activity(track, playing, position):
    """Zamienia utwór z bazy na aktywność Discorda (wygląd jak Spotify)."""
    if not track or not playing:
        return None

    def fit(s, fallback):
        s = (s or "").strip() or fallback
        return (s + "  ")[:128] if len(s) < 2 else s[:128]

    now = int(time.time() * 1000)
    start = now - int(position * 1000)
    cover = cover_url(track)
    act = {
        "type": 2,                    # "Słucha ..."
        "status_display_type": 1,     # pod nickiem: wykonawca (jak Spotify), nie nazwa aplikacji
        "details": fit(track["title"], "Nieznany utwór"),
        "state": fit(track["artist"], "Nieznany wykonawca"),
        "timestamps": {"start": start},
        "assets": {"large_image": cover or "logo"},
    }
    if cover:
        act["assets"].update(small_image="logo", small_text="Pulse")
    if track.get("duration"):
        act["timestamps"]["end"] = start + int(track["duration"]) * 1000
    if track.get("youtube_id"):
        act["buttons"] = [{"label": "Posłuchaj na YouTube",
                           "url": f"https://www.youtube.com/watch?v={track['youtube_id']}"}]
    return act
