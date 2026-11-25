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
    """Połączenie IPC z Discordem."""

    def __init__(self):
        self.sock = None
        self.f = None

    @staticmethod
    def _unix_paths():
        bases = [os.environ.get(k) for k in ("XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP")]
        bases = [b for b in bases if b] + ["/tmp"]
        subs = ["", "app/com.discordapp.Discord", "app/com.discordapp.DiscordCanary",
                "snap.discord", "snap.discord-canary",
                ".flatpak/dev.vencord.Vesktop/xdg-run", "app/dev.vencord.Vesktop"]
        for b in bases:
            for s in subs:
                for i in range(10):
                    yield os.path.join(b, s, f"discord-ipc-{i}")

    def connect(self):
        if sys.platform == "win32":
            for i in range(10):
                try:
                    self.f = open(rf"\\.\pipe\discord-ipc-{i}", "r+b", buffering=0)
                    return True
                except OSError:
                    continue
            return False
        for path in self._unix_paths():
            if not os.path.exists(path):
                continue
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.settimeout(3)
                s.connect(path)
                self.sock = s
                return True
            except OSError:
                continue
        return False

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


class DiscordRPC:
    """
    Wątek w tle: trzyma najnowszy stan i wysyła go do Discorda
    (max ~1 aktualizacja / 2 s, żeby nie wpaść w limit Discorda).
    """

    def __init__(self):
        self.client_id = ""
        self.enabled = False
        self.pipe = None
        self.connected_id = None
        self.pending = None          # najnowsza aktywność do wysłania (None = wyczyść)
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
    def _disconnect(self):
        if self.pipe:
            self.pipe.close()
        self.pipe = None
        self.connected_id = None

    def _ensure(self):
        if self.pipe and self.connected_id == self.client_id:
            return True
        self._disconnect()
        p = _Pipe()
        if not p.connect():
            self.status = "Discord nie jest uruchomiony"
            return False
        try:
            r = p.send(OP_HANDSHAKE, {"v": 1, "client_id": self.client_id})
            if r.get("evt") != "READY":
                raise ConnectionError(r)
        except Exception as e:  # noqa
            p.close()
            self.status = f"Błąd połączenia: {e}"
            return False
        self.pipe, self.connected_id = p, self.client_id
        user = (r.get("data") or {}).get("user") or {}
        self.status = f"Połączono jako {user.get('username', '?')}"
        return True

    def _push(self, activity):
        resp = self.pipe.send(OP_FRAME, {
            "cmd": "SET_ACTIVITY",
            "args": {"pid": os.getpid(), "activity": activity},
            "nonce": str(uuid.uuid4()),
        })
        if resp.get("evt") == "ERROR":
            raise ValueError((resp.get("data") or {}).get("message"))

    def _loop(self):
        while True:
            with self.cv:
                while not self.dirty:
                    # co 15 s sprawdzamy, czy Discord się nie pojawił / nie zniknął
                    if not self.cv.wait(timeout=15) and self.enabled and self.pending and not self.pipe:
                        self.dirty = True
                self.dirty = False
                enabled, activity = self.enabled, self.pending
            try:
                if not enabled:
                    if self.pipe:
                        try:
                            self._push(None)
                        except Exception:  # noqa
                            pass
                    self._disconnect()
                    self.status = "wyłączone"
                elif self._ensure():
                    self._push(activity)
            except ValueError as e:
                self.status = f"Discord odrzucił dane: {e}"
            except Exception:  # noqa – Discord zamknięty w trakcie
                self._disconnect()
                self.status = "Rozłączono – spróbuję ponownie"
            time.sleep(2)


def build_activity(track, playing, position):
    """Zamienia utwór z bazy na aktywność Discorda."""
    if not track or not playing:
        return None
    def fit(s, fallback):
        s = (s or "").strip() or fallback
        return (s + "  ")[:128] if len(s) < 2 else s[:128]
    now = int(time.time() * 1000)
    start = now - int(position * 1000)
    act = {
        "type": 2,  # "Słucha"
        "details": fit(track["title"], "Nieznany utwór"),
        "state": fit(track["artist"], "Pulse"),
        "timestamps": {"start": start},
        "assets": {
            "large_image": "logo",
            "large_text": fit(track["title"], "Pulse"),
            "small_image": "logo",
            "small_text": "Pulse",
        },
    }
    if track.get("duration"):
        act["timestamps"]["end"] = start + int(track["duration"]) * 1000
    thumb = track.get("thumbnail") or ""
    if thumb.startswith("https://"):          # okładki z YouTube Discord pobierze sam
        act["assets"]["large_image"] = thumb
    if track.get("youtube_id"):
        act["buttons"] = [{"label": "Posłuchaj na YouTube",
                           "url": f"https://www.youtube.com/watch?v={track['youtube_id']}"}]
    return act
