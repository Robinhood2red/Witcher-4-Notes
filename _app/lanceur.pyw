"""Lanceur du carnet de notes Ciri - The Witcher.

Démarre un petit serveur local (127.0.0.1 uniquement) qui :
  - sert l'application (index.html et assets/) ;
  - lit les notes .md du dossier parent et de ses sous-dossiers ;
  - enregistre les notes modifiées dans l'application (avec une sauvegarde de l'ancienne version) ;
  - permet à l'application de repérer les fichiers modifiés et de se rafraîchir toute seule ;
  - ouvre le mode « en jeu » dans une petite fenêtre toujours au premier plan.
Le serveur s'arrête tout seul quelques secondes après la fermeture de la dernière fenêtre.
"""

import ctypes
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import unicodedata
import urllib.request
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

PORT = 47361
APP_DIR = Path(__file__).resolve().parent
NOTES_DIR = APP_DIR.parent
BACKUP_DIR = APP_DIR / "sauvegardes"
PREFS_FILE = APP_DIR / "prefs.json"
LOG_FILE = APP_DIR / "carnet.log"
BACKUPS_KEPT = 30

TOKEN = secrets.token_urlsafe(24)
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
COMPACT_TITLE = "Mode jeu · Carnet"

EDGE_CANDIDATES = [
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
]

MUSIC = [
    {"id": "ciris-song", "title": "Ciri's Song (Concept Theme)"},
    {"id": "ciri-battle-theme", "title": "Ciri Battle Theme (The Witcher 3)"},
    {"id": "w4-trailer", "title": "The Witcher 4 – Trailer"},
]


def log(msg):
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}\n")
    except OSError:
        pass


# ---------------------------------------------------------------- notes

def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


META_RE = re.compile(r"^\s*<!--\s*carnet\b(.*?)-->", re.S | re.I)


def parse_meta(text):
    """Lit le bloc <!-- carnet ... --> en tête de note (catégorie, bannière)."""
    meta = {}
    m = META_RE.match(text)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[strip_accents(k.strip().lower())] = v.strip()
    return meta


def note_files():
    files = []
    for p in NOTES_DIR.rglob("*.md"):
        rel = p.relative_to(NOTES_DIR)
        if any(part.startswith(("_", ".")) for part in rel.parts[:-1]):
            continue
        if len(rel.parts) == 1 and p.name.lower() == "readme.md":      # page d'accueil du dépôt GitHub
            continue
        files.append(p)
    return sorted(files, key=lambda p: str(p.relative_to(NOTES_DIR)).lower())


def read_notes():
    notes = []
    for p in note_files():
        text = p.read_text(encoding="utf-8")
        st = p.stat()
        rel = p.relative_to(NOTES_DIR)
        meta = parse_meta(text)
        title = p.stem
        for line in text.splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
        category = meta.get("categorie") or (rel.parts[0] if len(rel.parts) > 1 else "Divers")
        notes.append({
            "file": rel.as_posix(),
            "title": title,
            "category": category,
            "banner": meta.get("banniere", ""),
            "modified": datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M"),
            "mtime": str(st.st_mtime_ns),
            "content": text,
        })
    return notes


def notes_version():
    h = hashlib.sha1()
    for p in note_files():
        st = p.stat()
        h.update(f"{p}|{st.st_mtime_ns}|{st.st_size}\n".encode("utf-8", "surrogatepass"))
    return h.hexdigest()


def banners():
    return sorted(p.stem for p in (APP_DIR / "assets" / "bannieres").glob("*.webp"))


def resolve_note(rel):
    """Chemin d'une note existante, strictement dans le dossier des notes (hors _app)."""
    if not isinstance(rel, str) or not rel.endswith(".md"):
        raise ValueError("fichier invalide")
    root = NOTES_DIR.resolve()
    path = (root / rel).resolve()
    if root not in path.parents or not path.is_file():
        raise ValueError("fichier introuvable")
    if any(part.startswith(("_", ".")) for part in path.relative_to(root).parts[:-1]):
        raise ValueError("fichier non autorisé")
    return path


def save_note(rel, content, expected_mtime, force):
    path = resolve_note(rel)
    current = str(path.stat().st_mtime_ns)
    if expected_mtime and expected_mtime != current and not force:
        return 409, {"error": "conflit", "message": "La note a été modifiée ailleurs depuis son ouverture."}
    # Sauvegarde de la version précédente
    BACKUP_DIR.mkdir(exist_ok=True)
    stem = rel.replace("/", " ~ ")[:-3]
    shutil.copy2(path, BACKUP_DIR / f"{stem}  {datetime.now():%Y-%m-%d %H-%M-%S}.md")
    olds = sorted(BACKUP_DIR.glob(f"{glob_escape(stem)}  *.md"))
    for old in olds[:-BACKUPS_KEPT]:
        old.unlink(missing_ok=True)
    # Écriture atomique
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        f.write(content)
    os.replace(tmp, path)
    return 200, {"ok": True, "mtime": str(path.stat().st_mtime_ns)}


def glob_escape(s):
    return re.sub(r"([\[\]*?])", r"[\1]", s)


def load_prefs():
    try:
        return json.loads(PREFS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- GitHub

SYNC_DELAY = 30          # secondes sans nouvelle modification avant d'envoyer
sync_state = {"status": "off", "detail": ""}      # off | ok | pending | error


def git(*args, timeout=120):
    flags = 0x08000000 if sys.platform == "win32" else 0          # CREATE_NO_WINDOW
    return subprocess.run(["git", *args], cwd=NOTES_DIR, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, creationflags=flags)


def git_enabled():
    try:
        return (NOTES_DIR / ".git").exists() and git("remote", "get-url", "origin", timeout=15).returncode == 0
    except Exception:
        return False


def sync_once():
    """Enregistre les changements dans git et les envoie sur GitHub. Renvoie True si tout est à jour."""
    changes = git("status", "--porcelain").stdout.strip()
    if changes:
        git("add", "-A")
        r = git("commit", "-m", f"Carnet : mise à jour du {datetime.now():%d/%m/%Y %H:%M}")
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or r.stdout.strip())
    ahead = git("rev-list", "--count", "@{u}..HEAD").stdout.strip()
    if changes or ahead not in ("", "0") or git("rev-parse", "--abbrev-ref", "@{u}").returncode != 0:
        r = git("push", "-u", "origin", "HEAD")
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip())
    return True


def sync_loop(stop):
    """Surveille le dossier et envoie les modifications une fois qu'elles sont stables."""
    if not git_enabled():
        return
    sync_state["status"] = "ok"
    last, since = None, 0.0
    while not stop.is_set():
        try:
            changes = git("status", "--porcelain", timeout=30).stdout
            now = time.time()
            if changes != last:
                last, since = changes, now
            if changes.strip():
                sync_state["status"] = "pending"
            if (changes.strip() and now - since >= SYNC_DELAY) or sync_state["status"] == "error":
                sync_once()
                sync_state.update(status="ok", detail="")
                last = None
        except Exception as e:
            sync_state.update(status="error", detail=str(e)[:300])
            log(f"Envoi GitHub impossible : {e}")
            stop.wait(60)
        stop.wait(5)


def final_sync():
    if git_enabled():
        try:
            sync_once()
        except Exception as e:
            log(f"Envoi GitHub impossible à la fermeture : {e}")


# ---------------------------------------------------------------- fenêtres

def find_edge():
    return next((p for p in EDGE_CANDIDATES if p.exists()), None) or shutil.which("msedge")


def open_window(url, size):
    if os.environ.get("CARNET_SANS_FENETRE"):          # pour les tests
        return
    edge = find_edge()
    if edge:
        subprocess.Popen([str(edge), f"--app={url}", f"--window-size={size}"])
    else:
        os.startfile(url)


def set_topmost(title_part, on=True, wait=0.0):
    """Met (ou retire) une fenêtre au premier plan permanent, trouvée par son titre."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    deadline = time.time() + wait
    while True:
        found = []

        def cb(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                n = user32.GetWindowTextLengthW(hwnd)
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if title_part in buf.value:
                    found.append(hwnd)
            return True

        user32.EnumWindows(proc(cb), 0)
        if found:
            for hwnd in found:
                user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1 if on else -2), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
            return True
        if time.time() >= deadline:
            return False
        time.sleep(0.3)


# ---------------------------------------------------------------- serveur

clients = {}
clients_lock = threading.Lock()
state = {"seen_client": False, "empty_since": time.time()}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(APP_DIR), **kw)

    def log_message(self, *a):
        pass

    # -- utilitaires
    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 5_000_000:
            raise ValueError("trop gros")
        return json.loads(self.rfile.read(n) or b"{}")

    def host_ok(self):
        return self.headers.get("Host", "") in ALLOWED_HOSTS

    def token_ok(self, body=None):
        return secrets.compare_digest(self.headers.get("X-Carnet-Token", "") or (body or {}).get("token", ""), TOKEN)

    # -- GET
    def do_GET(self):
        if not self.host_ok():
            return self.send_error(403)
        path = urlparse(self.path).path
        if path == "/api/alive":
            return self.send_json(200, {"app": "carnet-ciri"})
        if path.startswith("/api/"):
            if not self.token_ok():
                return self.send_error(403)
            try:
                if path == "/api/notes":
                    return self.send_json(200, {"notes": read_notes(), "version": notes_version(),
                                                "banners": banners(), "music": MUSIC})
                if path == "/api/version":
                    return self.send_json(200, {"version": notes_version(), "sync": sync_state})
                if path == "/api/prefs":
                    return self.send_json(200, load_prefs())
            except Exception:
                log(traceback.format_exc())
                return self.send_json(500, {"error": "erreur interne"})
            return self.send_error(404)
        if path in ("/", "/index.html"):
            html = (APP_DIR / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if not path.startswith("/assets/"):
            return self.send_error(404)
        return super().do_GET()

    # -- POST
    def do_POST(self):
        if not self.host_ok():
            return self.send_error(403)
        path = urlparse(self.path).path
        try:
            body = self.read_json()
        except ValueError:
            return self.send_error(400)
        if not self.token_ok(body):
            return self.send_error(403)
        try:
            if path == "/api/ping":
                with clients_lock:
                    clients[str(body.get("id"))] = time.time()
                    state["seen_client"] = True
                return self.send_json(200, {"ok": True})
            if path == "/api/bye":
                with clients_lock:
                    clients.pop(str(body.get("id")), None)
                    if not clients:
                        state["empty_since"] = time.time()
                return self.send_json(200, {"ok": True})
            if path == "/api/note":
                code, res = save_note(body.get("file"), body.get("content", ""), body.get("mtime"), body.get("force"))
                return self.send_json(code, res)
            if path == "/api/prefs":
                prefs = load_prefs()
                prefs.update(body.get("prefs") or {})
                PREFS_FILE.write_text(json.dumps(prefs, ensure_ascii=False, indent=2), encoding="utf-8")
                return self.send_json(200, prefs)
            if path == "/api/compact":
                if set_topmost(COMPACT_TITLE, True):          # déjà ouverte : on la ramène devant
                    return self.send_json(200, {"ok": True, "existing": True})
                open_window(f"http://127.0.0.1:{PORT}/?mode=jeu", "460,820")
                threading.Thread(target=set_topmost, args=(COMPACT_TITLE, True, 15), daemon=True).start()
                return self.send_json(200, {"ok": True})
            if path == "/api/topmost":
                return self.send_json(200, {"ok": set_topmost(COMPACT_TITLE, bool(body.get("on")))})
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        except Exception:
            log(traceback.format_exc())
            return self.send_json(500, {"error": "erreur interne"})
        return self.send_error(404)


def watchdog(server):
    """Arrête le serveur quand plus aucune fenêtre n'est ouverte."""
    started = time.time()
    while True:
        time.sleep(3)
        now = time.time()
        with clients_lock:
            for cid, seen in list(clients.items()):
                if now - seen > 200:            # fenêtre réduite très longtemps ou disparue
                    clients.pop(cid, None)
                    if not clients:
                        state["empty_since"] = now
            empty = not clients
        if not state["seen_client"] and now - started > 90:
            break
        if state["seen_client"] and empty and now - state["empty_since"] > 12:
            break
    server.shutdown()


def already_running():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/alive", timeout=1.5) as r:
            return json.load(r).get("app") == "carnet-ciri"
    except Exception:
        return False


def main():
    url = f"http://127.0.0.1:{PORT}/"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        if already_running():
            open_window(url, "1320,880")
        else:
            log(f"Le port {PORT} est occupé par un autre programme.")
        return
    threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    stop = threading.Event()
    threading.Thread(target=sync_loop, args=(stop,), daemon=True).start()
    open_window(url, "1320,880")
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        stop.set()
        final_sync()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log(traceback.format_exc())
