"""
Pulse – własny Spotify bez reklam (Linux + Windows).
 - link z YouTube -> audio pobiera się na dysk
 - własne pliki mp3 / ogg / flac / m4a / wav / opus
 - playlisty, teksty piosenek (LRCLIB / ręcznie), Discord Rich Presence

Ten plik to serwer. Aplikację w okienku odpala pulse.py.
"""
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from contextlib import closing

from flask import Flask, jsonify, request, send_from_directory, abort

from discord_rpc import DiscordRPC, build_activity

APP_NAME = "Pulse"
VERSION = "1.1.0"
# w zbudowanej aplikacji (PyInstaller) pliki leżą w sys._MEIPASS
RES_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def default_data_dir():
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/Pulse")
    xdg = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(xdg, "pulse")


DATA_DIR = os.environ.get("PULSE_DATA") or default_data_dir()
MUSIC_DIR = os.path.join(DATA_DIR, "music")
COVER_DIR = os.path.join(DATA_DIR, "covers")
LIB_DIR = os.path.join(DATA_DIR, "lib")          # tu ląduje aktualny yt-dlp
DB_PATH = os.path.join(DATA_DIR, "pulse.db")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
AUDIO_EXT = {".mp3", ".ogg", ".oga", ".opus", ".flac", ".m4a", ".aac", ".wav", ".webm"}
for d in (MUSIC_DIR, COVER_DIR, LIB_DIR):
    os.makedirs(d, exist_ok=True)

app = Flask(__name__, static_folder=os.path.join(RES_DIR, "static"), static_url_path="/static")

# ------------------------------------------------------------------ ustawienia

DEFAULT_SETTINGS = {"discord_rpc": True, "discord_client_id": "", "ytdlp_autoupdate": True}


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            s.update(json.load(f))
    except (OSError, ValueError):
        pass
    return s


def save_settings(s):
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)


settings = load_settings()
rpc = DiscordRPC()
rpc.configure(settings["discord_rpc"], settings["discord_client_id"])

# ------------------------------------------------- yt-dlp: zawsze świeża wersja

YTDLP_ZIP = os.path.join(LIB_DIR, "yt-dlp.zip")
ytdlp_status = {"version": None, "source": None, "msg": ""}


def update_ytdlp(force=False):
    """Pobiera najnowszy yt-dlp (oficjalny zipapp z GitHuba) max raz na dobę."""
    try:
        if not force and os.path.exists(YTDLP_ZIP) and time.time() - os.path.getmtime(YTDLP_ZIP) < 86400:
            return
        url = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
        req = urllib.request.Request(url, headers={"User-Agent": "Pulse"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        if len(data) > 1_000_000:
            tmp = YTDLP_ZIP + ".part"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, YTDLP_ZIP)
            ytdlp_status["msg"] = "Zaktualizowano yt-dlp (zadziała po restarcie, jeśli już coś pobierałeś)"
    except Exception as e:  # noqa – brak internetu itp.
        ytdlp_status["msg"] = f"Nie udało się zaktualizować yt-dlp: {e}"


def import_ytdlp():
    if os.path.exists(YTDLP_ZIP) and YTDLP_ZIP not in sys.path:
        sys.path.insert(0, YTDLP_ZIP)
    try:
        import yt_dlp
    except Exception:  # noqa – uszkodzony zip -> spróbuj wersji wbudowanej
        if YTDLP_ZIP in sys.path:
            sys.path.remove(YTDLP_ZIP)
        sys.modules.pop("yt_dlp", None)
        import yt_dlp
    ytdlp_status["version"] = yt_dlp.version.__version__
    ytdlp_status["source"] = "auto" if YTDLP_ZIP in (getattr(yt_dlp, "__file__", "") or "") else "wbudowany"
    return yt_dlp

# ---------------------------------------------------------------- baza danych

def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with closing(db()) as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS tracks (
                id TEXT PRIMARY KEY,
                youtube_id TEXT UNIQUE,
                title TEXT,
                artist TEXT,
                duration INTEGER,
                thumbnail TEXT,
                filename TEXT,
                added_at REAL
            );
            CREATE TABLE IF NOT EXISTS playlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                created_at REAL
            );
            CREATE TABLE IF NOT EXISTS playlist_tracks (
                playlist_id INTEGER REFERENCES playlists(id) ON DELETE CASCADE,
                track_id TEXT REFERENCES tracks(id) ON DELETE CASCADE,
                position INTEGER,
                PRIMARY KEY (playlist_id, track_id)
            );
            """
        )
        cols = {r[1] for r in c.execute("PRAGMA table_info(tracks)")}
        if "lyrics" not in cols:
            c.execute("ALTER TABLE tracks ADD COLUMN lyrics TEXT")
        if "remote_cover" not in cols:   # publiczny URL okładki (dla Discorda)
            c.execute("ALTER TABLE tracks ADD COLUMN remote_cover TEXT")
        if "source" not in cols:
            c.execute("ALTER TABLE tracks ADD COLUMN source TEXT DEFAULT 'youtube'")
        c.commit()


def insert_track(conn, *, youtube_id, title, artist, duration, thumbnail, filename, source):
    track_id = uuid.uuid4().hex[:12]
    conn.execute(
        """INSERT INTO tracks (id, youtube_id, title, artist, duration, thumbnail,
                               filename, added_at, source)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (track_id, youtube_id, title, artist, int(duration or 0), thumbnail or "",
         filename, time.time(), source),
    )
    return track_id


# ------------------------------------------------------------- pobieranie (yt-dlp)

jobs = {}           # job_id -> {status, title, progress, error, playlist_id}
jobs_lock = threading.Lock()


def set_job(job_id, **kw):
    with jobs_lock:
        jobs[job_id].update(kw)


def add_to_playlist(conn, playlist_id, track_id):
    if not playlist_id:
        return
    pos = conn.execute(
        "SELECT COALESCE(MAX(position), -1) + 1 FROM playlist_tracks WHERE playlist_id=?",
        (playlist_id,),
    ).fetchone()[0]
    conn.execute(
        "INSERT OR IGNORE INTO playlist_tracks VALUES (?,?,?)",
        (playlist_id, track_id, pos),
    )


def download_worker(job_id, url, playlist_id):
    try:
        yt_dlp = import_ytdlp()
    except ImportError:
        set_job(job_id, status="error", error="Brak yt-dlp. Zrób: pip install yt-dlp")
        return

    def hook(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            pct = int(d.get("downloaded_bytes", 0) * 100 / total) if total else 0
            set_job(job_id, progress=pct, status="downloading")
        elif d["status"] == "finished":
            set_job(job_id, progress=100, status="processing")

    errors = []

    class Log:
        def debug(self, m): pass
        def info(self, m): pass
        def warning(self, m): pass
        def error(self, m): errors.append(re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?", "", m).split(";")[0][:200])

    opts = {
        "logger": Log(),
        # bestaudio -> zwykle .webm (opus) albo .m4a, oba grają w przeglądarce
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": os.path.join(MUSIC_DIR, "%(id)s.%(ext)s"),
        "noplaylist": False,          # link do playlisty YT = pobierze całą
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook],
        "ignoreerrors": True,
        # YouTube wymaga dziś skryptów JS (deno/node) – yt-dlp dociągnie je sam
        "remote_components": {"ejs:github"},
    }

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            set_job(job_id, status="fetching")
            info = ydl.extract_info(url, download=False)
            if info is None:
                raise RuntimeError(errors[-1] if errors else "Nie udało się odczytać linku")

            entries = info.get("entries") or [info]
            entries = [e for e in entries if e]
            total = len(entries)

            for i, entry in enumerate(entries, 1):
                yt_id = entry.get("id")
                title = entry.get("title") or yt_id
                set_job(job_id, title=title, progress=0,
                        status="downloading", item=f"{i}/{total}")

                with closing(db()) as conn:
                    row = conn.execute(
                        "SELECT id FROM tracks WHERE youtube_id=?", (yt_id,)
                    ).fetchone()
                    if row:  # już mamy ten utwór – tylko dorzuć do playlisty
                        add_to_playlist(conn, playlist_id, row["id"])
                        conn.commit()
                        continue

                full = ydl.extract_info(
                    entry.get("webpage_url") or entry.get("url") or yt_id,
                    download=True,
                )
                if not full:
                    continue
                filename = os.path.basename(ydl.prepare_filename(full))
                if not os.path.exists(os.path.join(MUSIC_DIR, filename)):
                    # yt-dlp mógł zmienić rozszerzenie
                    matches = [f for f in os.listdir(MUSIC_DIR) if f.startswith(full["id"] + ".")]
                    if not matches:
                        continue
                    filename = matches[0]

                thumbs = full.get("thumbnails") or []
                thumb = full.get("thumbnail") or (thumbs[-1]["url"] if thumbs else "")
                with closing(db()) as conn:
                    track_id = insert_track(
                        conn,
                        youtube_id=full["id"],
                        title=full.get("track") or full.get("title"),
                        artist=full.get("artist") or full.get("uploader") or full.get("channel") or "",
                        duration=full.get("duration"),
                        thumbnail=thumb,
                        filename=filename,
                        source="youtube",
                    )
                    add_to_playlist(conn, playlist_id, track_id)
                    conn.commit()

        set_job(job_id, status="done", progress=100)
    except Exception as e:  # noqa
        set_job(job_id, status="error", error=str(e))


# ----------------------------------------------------------------------- API

def track_dict(r):
    d = dict(r)
    d["url"] = f"/media/{d['filename']}"
    return d


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/media/<path:fname>")
def media(fname):
    # send_from_directory obsługuje Range -> przewijanie działa
    return send_from_directory(MUSIC_DIR, fname, conditional=True)


@app.get("/api/tracks")
def list_tracks():
    q = request.args.get("q", "").strip()
    with closing(db()) as c:
        if q:
            rows = c.execute(
                "SELECT * FROM tracks WHERE title LIKE ? OR artist LIKE ? ORDER BY added_at DESC",
                (f"%{q}%", f"%{q}%"),
            ).fetchall()
        else:
            rows = c.execute("SELECT * FROM tracks ORDER BY added_at DESC").fetchall()
    return jsonify([track_dict(r) for r in rows])


@app.delete("/api/tracks/<track_id>")
def delete_track(track_id):
    with closing(db()) as c:
        r = c.execute("SELECT filename FROM tracks WHERE id=?", (track_id,)).fetchone()
        if not r:
            abort(404)
        c.execute("DELETE FROM tracks WHERE id=?", (track_id,))
        c.commit()
    try:
        os.remove(os.path.join(MUSIC_DIR, r["filename"]))
    except OSError:
        pass
    return jsonify(ok=True)


@app.patch("/api/tracks/<track_id>")
def edit_track(track_id):
    data = request.get_json(force=True)
    with closing(db()) as c:
        for field in ("title", "artist"):
            if field in data:
                c.execute(f"UPDATE tracks SET {field}=? WHERE id=?", (data[field], track_id))
        c.commit()
    return jsonify(ok=True)


@app.get("/api/playlists")
def list_playlists():
    with closing(db()) as c:
        rows = c.execute(
            """SELECT p.id, p.name,
                      (SELECT COUNT(*) FROM playlist_tracks pt WHERE pt.playlist_id=p.id) AS count,
                      (SELECT t.thumbnail FROM playlist_tracks pt JOIN tracks t ON t.id=pt.track_id
                        WHERE pt.playlist_id=p.id ORDER BY pt.position LIMIT 1) AS cover
               FROM playlists p ORDER BY p.created_at"""
        ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.post("/api/playlists")
def create_playlist():
    name = (request.get_json(force=True).get("name") or "").strip() or "Nowa playlista"
    with closing(db()) as c:
        cur = c.execute("INSERT INTO playlists (name, created_at) VALUES (?,?)", (name, time.time()))
        c.commit()
        return jsonify(id=cur.lastrowid, name=name)


@app.patch("/api/playlists/<int:pid>")
def rename_playlist(pid):
    name = (request.get_json(force=True).get("name") or "").strip()
    if not name:
        abort(400)
    with closing(db()) as c:
        c.execute("UPDATE playlists SET name=? WHERE id=?", (name, pid))
        c.commit()
    return jsonify(ok=True)


@app.delete("/api/playlists/<int:pid>")
def delete_playlist(pid):
    with closing(db()) as c:
        c.execute("DELETE FROM playlists WHERE id=?", (pid,))
        c.commit()
    return jsonify(ok=True)


@app.get("/api/playlists/<int:pid>")
def get_playlist(pid):
    with closing(db()) as c:
        p = c.execute("SELECT * FROM playlists WHERE id=?", (pid,)).fetchone()
        if not p:
            abort(404)
        rows = c.execute(
            """SELECT t.* FROM playlist_tracks pt JOIN tracks t ON t.id=pt.track_id
               WHERE pt.playlist_id=? ORDER BY pt.position""",
            (pid,),
        ).fetchall()
    return jsonify(id=p["id"], name=p["name"], tracks=[track_dict(r) for r in rows])


@app.post("/api/playlists/<int:pid>/tracks")
def playlist_add(pid):
    track_id = request.get_json(force=True).get("track_id")
    with closing(db()) as c:
        add_to_playlist(c, pid, track_id)
        c.commit()
    return jsonify(ok=True)


@app.delete("/api/playlists/<int:pid>/tracks/<track_id>")
def playlist_remove(pid, track_id):
    with closing(db()) as c:
        c.execute("DELETE FROM playlist_tracks WHERE playlist_id=? AND track_id=?", (pid, track_id))
        c.commit()
    return jsonify(ok=True)


@app.put("/api/playlists/<int:pid>/order")
def playlist_order(pid):
    order = request.get_json(force=True).get("track_ids", [])
    with closing(db()) as c:
        for i, tid in enumerate(order):
            c.execute(
                "UPDATE playlist_tracks SET position=? WHERE playlist_id=? AND track_id=?",
                (i, pid, tid),
            )
        c.commit()
    return jsonify(ok=True)


@app.post("/api/download")
def start_download():
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        return jsonify(error="To nie wygląda na link"), 400
    playlist_id = data.get("playlist_id") or None
    job_id = uuid.uuid4().hex[:8]
    with jobs_lock:
        jobs[job_id] = {"id": job_id, "status": "queued", "title": url,
                        "progress": 0, "error": None, "item": ""}
    threading.Thread(target=download_worker, args=(job_id, url, playlist_id), daemon=True).start()
    return jsonify(job_id=job_id)


@app.get("/api/jobs")
def list_jobs():
    with jobs_lock:
        return jsonify(list(jobs.values()))


@app.delete("/api/jobs/<job_id>")
def clear_job(job_id):
    with jobs_lock:
        jobs.pop(job_id, None)
    return jsonify(ok=True)


# ------------------------------------------------------- wgrywanie własnych plików

def read_tags(path, fallback_name):
    """Tytuł / wykonawca / długość / okładka z tagów (mutagen opcjonalny)."""
    stem = os.path.splitext(fallback_name)[0]
    title, artist = stem, ""
    if " - " in stem:                      # "Wykonawca - Tytuł.mp3"
        artist, title = [s.strip() for s in stem.split(" - ", 1)]
    meta = {"title": title, "artist": artist, "duration": 0, "cover": None}
    try:
        import mutagen
    except ImportError:
        return meta
    try:
        f = mutagen.File(path)
        if f is None:
            return meta
        if f.info and getattr(f.info, "length", None):
            meta["duration"] = f.info.length
        easy = mutagen.File(path, easy=True)
        if easy and easy.tags:
            meta["title"] = (easy.tags.get("title") or [meta["title"]])[0]
            meta["artist"] = (easy.tags.get("artist") or [meta["artist"]])[0]
        # okładka: ID3 (mp3), FLAC pictures, MP4 covr
        pic = None
        tags = f.tags
        if tags is not None:
            for k in getattr(tags, "keys", lambda: [])():
                if str(k).startswith("APIC"):
                    pic = (tags[k].data, tags[k].mime)
                    break
            if pic is None and "covr" in tags:
                pic = (bytes(tags["covr"][0]), "image/jpeg")
        if pic is None and getattr(f, "pictures", None):
            pic = (f.pictures[0].data, f.pictures[0].mime)
        if pic:
            ext = ".png" if "png" in (pic[1] or "") else ".jpg"
            name = uuid.uuid4().hex[:12] + ext
            with open(os.path.join(COVER_DIR, name), "wb") as out:
                out.write(pic[0])
            meta["cover"] = f"/covers/{name}"
    except Exception:  # noqa – uszkodzone tagi nie mogą blokować wgrania
        pass
    return meta


@app.post("/api/upload")
def upload():
    files = request.files.getlist("files")
    playlist_id = request.form.get("playlist_id") or None
    added, skipped = [], []
    for fs in files:
        orig = os.path.basename(fs.filename or "plik")
        ext = os.path.splitext(orig)[1].lower()
        if ext not in AUDIO_EXT:
            skipped.append(orig)
            continue
        filename = uuid.uuid4().hex[:12] + ext
        path = os.path.join(MUSIC_DIR, filename)
        fs.save(path)
        meta = read_tags(path, orig)
        with closing(db()) as conn:
            tid = insert_track(conn, youtube_id=None, title=meta["title"], artist=meta["artist"],
                               duration=meta["duration"], thumbnail=meta["cover"],
                               filename=filename, source="local")
            add_to_playlist(conn, playlist_id, tid)
            conn.commit()
        added.append(meta["title"])
    return jsonify(added=added, skipped=skipped)


@app.post("/api/tracks/<track_id>/duration")
def set_duration(track_id):
    """Przeglądarka zna długość pliku – zapisujemy, jeśli tagów nie było."""
    d = int(float(request.get_json(force=True).get("duration") or 0))
    with closing(db()) as c:
        c.execute("UPDATE tracks SET duration=? WHERE id=? AND (duration IS NULL OR duration=0)",
                  (d, track_id))
        c.commit()
    return jsonify(ok=True)


@app.get("/covers/<path:fname>")
def covers(fname):
    return send_from_directory(COVER_DIR, fname)


# -------------------------------------------------------------- teksty piosenek

JUNK = re.compile(
    r"[\(\[][^\)\]]*(official|video|audio|lyrics?|tekst|teledysk|hd|4k|visuali[sz]er|"
    r"music|mv|prod\.?|remaster)[^\)\]]*[\)\]]", re.I)


def clean_for_search(title, artist):
    t = JUNK.sub("", title or "").strip()
    a = re.sub(r"\s*-\s*Topic$|VEVO$", "", artist or "", flags=re.I).strip()
    if " - " in t:                       # "Artysta - Tytuł" w tytule z YT
        a, t = [s.strip() for s in t.split(" - ", 1)]
    t = re.sub(r"\s+(ft\.?|feat\.?)\s+.*$", "", t, flags=re.I).strip()
    return t, a


def lrclib(path, params):
    url = "https://lrclib.net/api/" + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "Pulse/1.0"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read().decode())


def find_lyrics(title, artist, duration):
    t, a = clean_for_search(title, artist)
    try:
        if a:
            try:
                hit = lrclib("get", {"track_name": t, "artist_name": a, "duration": duration or ""})
                if hit and (hit.get("syncedLyrics") or hit.get("plainLyrics")):
                    return hit.get("syncedLyrics") or hit.get("plainLyrics")
            except Exception:
                pass
        res = lrclib("search", {"q": f"{a} {t}".strip()})
        for hit in res or []:
            if hit.get("syncedLyrics") or hit.get("plainLyrics"):
                return hit.get("syncedLyrics") or hit.get("plainLyrics")
    except Exception:
        return None
    return None


@app.get("/api/tracks/<track_id>/lyrics")
def get_lyrics(track_id):
    with closing(db()) as c:
        r = c.execute("SELECT * FROM tracks WHERE id=?", (track_id,)).fetchone()
        if not r:
            abort(404)
        if r["lyrics"] and request.args.get("refresh") != "1":
            return jsonify(lyrics=r["lyrics"])
        lyr = find_lyrics(r["title"], r["artist"], r["duration"])
        if lyr:
            c.execute("UPDATE tracks SET lyrics=? WHERE id=?", (lyr, track_id))
            c.commit()
    return jsonify(lyrics=lyr)


@app.put("/api/tracks/<track_id>/lyrics")
def put_lyrics(track_id):
    lyr = request.get_json(force=True).get("lyrics") or None
    with closing(db()) as c:
        c.execute("UPDATE tracks SET lyrics=? WHERE id=?", (lyr, track_id))
        c.commit()
    return jsonify(ok=True)


# --------------------------------------------------- ustawienia + Discord RPC

@app.get("/api/settings")
def get_settings():
    return jsonify(**settings, rpc_status=rpc.status, data_dir=DATA_DIR, version=VERSION,
                   ytdlp=ytdlp_status, app=APP_NAME)


@app.put("/api/settings")
def put_settings():
    data = request.get_json(force=True)
    for k in DEFAULT_SETTINGS:
        if k in data:
            settings[k] = data[k]
    save_settings(settings)
    rpc.configure(settings["discord_rpc"], settings["discord_client_id"])
    return get_settings()


def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Pulse/1.0"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())


def lookup_cover(title, artist):
    """Szuka okładki w internecie (iTunes, potem Deezer). Zwraca publiczny URL albo ""."""
    t, a = clean_for_search(title, artist)
    q = f"{a} {t}".strip()
    if not q:
        return ""
    try:
        res = http_json("https://itunes.apple.com/search?" + urllib.parse.urlencode(
            {"term": q, "entity": "song", "limit": 5}))
        for hit in res.get("results", []):
            if hit.get("artworkUrl100"):
                return hit["artworkUrl100"].replace("100x100bb", "600x600bb")
    except Exception:  # noqa
        pass
    try:
        dq = f'artist:"{a}" track:"{t}"' if a else t
        res = http_json("https://api.deezer.com/search?" + urllib.parse.urlencode({"q": dq}))
        for hit in res.get("data", []):
            cover = (hit.get("album") or {}).get("cover_xl")
            if cover:
                return cover
    except Exception:  # noqa
        pass
    return ""


def ensure_remote_cover(track):
    """Dla własnych plików: znajdź okładkę raz i zapamiętaj (też jako okładkę w aplikacji, jeśli brak)."""
    if track.get("youtube_id") or track.get("remote_cover") is not None:
        return track
    url = lookup_cover(track["title"], track["artist"])
    with closing(db()) as c:
        c.execute("UPDATE tracks SET remote_cover=? WHERE id=?", (url, track["id"]))
        if url and not track.get("thumbnail"):
            c.execute("UPDATE tracks SET thumbnail=? WHERE id=?", (url, track["id"]))
        c.commit()
    track["remote_cover"] = url
    return track


@app.post("/api/presence")
def presence():
    data = request.get_json(force=True)
    track = None
    if data.get("track_id"):
        with closing(db()) as c:
            r = c.execute("SELECT * FROM tracks WHERE id=?", (data["track_id"],)).fetchone()
            track = dict(r) if r else None
        if track and data.get("playing") and settings.get("discord_rpc"):
            track = ensure_remote_cover(track)
    rpc.set_activity(build_activity(track, data.get("playing"), float(data.get("position") or 0)))
    return jsonify(ok=True)


STATE_PATH = os.path.join(DATA_DIR, "state.json")


@app.get("/api/state")
def get_state():
    """Co grało przy zamknięciu: kolejka, utwór, minuta, głośność, losowo/powtarzanie."""
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return jsonify(json.load(f))
    except (OSError, ValueError):
        return jsonify({})


@app.route("/api/state", methods=["PUT", "POST"])   # POST = sendBeacon przy zamykaniu
def put_state():
    data = request.get_json(force=True, silent=True) or {}
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, STATE_PATH)       # atomowo – zamknięcie w trakcie zapisu nic nie zepsuje
    return jsonify(ok=True)


@app.post("/api/ytdlp/update")
def ytdlp_update():
    update_ytdlp(force=True)
    return jsonify(ytdlp_status)


init_db()
if settings.get("ytdlp_autoupdate", True):
    threading.Thread(target=update_ytdlp, daemon=True).start()

if __name__ == "__main__":
    # tryb serwerowy (bez okienka), np. na Proxmoxie:  python app.py
    port = int(os.environ.get("PORT", 8080))
    print(f"\n  Pulse (serwer) ->  http://localhost:{port}\n  dane: {DATA_DIR}\n")
    app.run(host=os.environ.get("HOST", "0.0.0.0"), port=port, threaded=True)
