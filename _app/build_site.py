"""Construit la version en ligne du carnet (lecture seule) pour GitHub Pages.

Usage : python _app/build_site.py [dossier_de_sortie]   (par défaut : _site)

Le site contient index.html (en mode lecture seule), notes.json (toutes les notes),
le service worker et les images. La musique n'est ajoutée que si ses fichiers sont présents
(elle n'est pas publiée sur GitHub).
"""

import importlib.machinery
import importlib.util
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    PARIS = ZoneInfo("Europe/Paris")      # heure française, même sur les serveurs de GitHub
except Exception:
    PARIS = None                          # Windows sans base des fuseaux : heure locale du PC

APP_DIR = Path(__file__).resolve().parent
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else APP_DIR.parent / "_site"

# Réutilise la lecture des notes du lanceur (même catégories, bannières, titres).
loader = importlib.machinery.SourceFileLoader("lanceur", str(APP_DIR / "lanceur.pyw"))
spec = importlib.util.spec_from_loader("lanceur", loader)
lanceur = importlib.util.module_from_spec(spec)
loader.exec_module(lanceur)


def git_date(rel):
    """Date du dernier commit du fichier (sur GitHub, la date du fichier n'a pas de sens)."""
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%cI", "--", rel], cwd=lanceur.NOTES_DIR,
                             capture_output=True, text=True, timeout=30).stdout.strip()
        return datetime.fromisoformat(out).astimezone(PARIS).strftime("%d/%m/%Y %H:%M") if out else None
    except Exception:
        return None


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for p in OUT.iterdir():                      # vide le dossier sans le supprimer
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    (OUT / "assets").mkdir()

    notes = lanceur.read_notes()
    for n in notes:
        n["modified"] = git_date(n["file"]) or n["modified"]
        n.pop("mtime", None)
    music = [m for m in lanceur.MUSIC if (APP_DIR / "assets" / "musique" / f"{m['id']}.mp3").exists()]
    build = datetime.now().strftime("%Y%m%d%H%M%S")
    data = {"notes": notes, "version": build, "banners": lanceur.banners(), "music": music}
    (OUT / "notes.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    html = (APP_DIR / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", "__STATIC__").replace("__BUILD__", build)
    (OUT / "index.html").write_text(html, encoding="utf-8")
    sw = (APP_DIR / "sw.js").read_text(encoding="utf-8").replace("__BUILD__", build)
    (OUT / "sw.js").write_text(sw, encoding="utf-8")

    src = APP_DIR / "assets"
    for p in src.iterdir():
        if p.is_file():
            shutil.copy2(p, OUT / "assets" / p.name)
    shutil.copytree(src / "bannieres", OUT / "assets" / "bannieres")
    if music:
        (OUT / "assets" / "musique").mkdir()
        for m in music:
            for ext in ("mp3", "jpg"):
                f = src / "musique" / f"{m['id']}.{ext}"
                if f.exists():
                    shutil.copy2(f, OUT / "assets" / "musique" / f.name)
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    print(f"Site construit dans {OUT} : {len(notes)} notes, {len(music)} morceaux.")


if __name__ == "__main__":
    main()
