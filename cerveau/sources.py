"""Agent sources, en deux rôles.

• Sur le PC (`python cerveau/sources.py --pc`, tâche Windows quotidienne) : liste les nouveaux enseignements des
  chaînes autorisées, les télécharge (YouTube refuse les serveurs de GitHub, pas un PC ordinaire) et les dépose
  dans la release GitHub « sources ». Rien d'autre ne tourne sur le PC.
• Sur GitHub (`python cerveau/sources.py`) : télécharge lui-même les émissions de la Page Facebook de Sanogo
  (liste écrite chaque soir par la tâche cloud Metricool dans donnees/sources_facebook.json, la plus populaire
  d'abord — GitHub a le droit de télécharger les vidéos Facebook publiques, testé le 14/12/2026), puis transcrit
  mot à mot les vidéos pas encore transcrites. Aucun PC n'est nécessaire.
  Registre : donnees/sources.json ; transcriptions : donnees/transcriptions/<id>.json.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import requests

import etat

DOSSIER = etat.RACINE / "sources_externes" / "auto"
RELEASE = "sources"


def depot():
    if os.environ.get("GITHUB_REPOSITORY"):
        return os.environ["GITHUB_REPOSITORY"]
    r = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
                       capture_output=True, text=True, cwd=etat.RACINE, check=True)
    return r.stdout.strip()


def sources_autorisees(cfg):
    interdits = [x.lower() for x in cfg.get("sources_interdites", [])]
    return [s for s in cfg.get("sources", []) if s.get("autorise") and s.get("url")
            and not any(x in (s.get("nom", "") + s["url"]).lower() for x in interdits)]


def lister(source, limite=40):
    if source.get("type") == "facebook_liste":
        # yt-dlp ne sait pas lister une Page Facebook : la liste est relevée chaque soir dans Metricool par la
        # tâche cloud (donnees/sources_facebook.json), puis filtrée ici sur les titres (Sanogo uniquement).
        p = etat.RACINE / source["liste"]
        items = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
        out = []
        for it in items[:limite]:
            titre = it.get("titre", "").lower()
            # Un « clip » (extrait court de Sanogo, ≥ 2000 réactions) est retenu par la tâche Metricool elle-même.
            if it.get("type") != "clip" and not any(x in titre for x in source.get("titre_contient", [])):
                continue
            if any(x in titre for x in source.get("titre_exclut", [])):
                continue
            vid = "fb_" + it["url"].rstrip("/").split("/")[-1]
            out.append({"id": vid, "title": it.get("titre"), "duration": it.get("duree"), "url": it["url"],
                        "duree_max": source.get("duree_max"),
                        "score": (it.get("reactions") or 0) + 3 * (it.get("partages") or 0)})
        return out
    r = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "-J", "--playlist-end", str(limite),
                        source["url"]], capture_output=True, text=True, timeout=600)
    if r.returncode:
        etat.journal(f"Source « {source['nom']} » illisible : {r.stderr[-300:]}", "erreur")
        return []
    return [e for e in (json.loads(r.stdout).get("entries") or []) if e.get("id")]


def deja_deposees():
    r = subprocess.run(["gh", "release", "view", RELEASE, "--json", "assets", "-q", ".assets[].name", "-R", depot()],
                       capture_output=True, text=True)
    return {n.rsplit(".", 1)[0] for n in r.stdout.split()} if r.returncode == 0 else set()


# ---------- Rôle PC ----------

def role_pc(maximum=3):
    cfg = etat.config()
    repo = depot()
    if subprocess.run(["gh", "release", "view", RELEASE, "-R", repo], capture_output=True).returncode:
        subprocess.run(["gh", "release", "create", RELEASE, "-R", repo, "--title", "Prédications sources",
                        "--notes", "Déposées automatiquement par le PC"], check=True)
    faites = deja_deposees() | set(etat.lire("sources.json", {}))
    interdits = [x.lower() for x in cfg.get("sources_interdites", [])]
    deposees = 0
    for source in sources_autorisees(cfg):
        for e in lister(source):
            if deposees >= maximum:
                return
            if e["id"] in faites or any(x in (e.get("title") or "").lower() for x in interdits):
                continue
            if e.get("duration") and not 120 <= e["duration"] <= (e.get("duree_max") or 2400):
                continue  # trop court pour un extrait d'une minute, ou trop long à transcrire
            with tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / f"{e['id']}.mp4"
                facebook = e["id"].startswith("fb_")
                hauteur = 720 if facebook else 1080  # émissions Facebook de 2-3 h : 720p pour rester < 2 Go
                r = subprocess.run([sys.executable, "-m", "yt_dlp", "-f", f"bv*[height<={hauteur}]+ba/b[height<={hauteur}]/b",
                                    "--merge-output-format", "mp4", "-o", str(dest),
                                    e.get("url") or f"https://www.youtube.com/watch?v={e['id']}"], timeout=3 * 3600)
                if r.returncode or not dest.exists():
                    print(f"échec téléchargement {e['id']}")
                    continue
                subprocess.run(["gh", "release", "upload", RELEASE, str(dest), "--clobber", "-R", repo], check=True)
            print(f"déposé : {e['id']} {e.get('title')}")
            deposees += 1


# ---------- Rôle GitHub ----------

def transcrire(chemin, sortie):
    import numpy as np
    from faster_whisper import WhisperModel  # lourd : importé seulement ici
    # Le son est décodé par FFmpeg (16 kHz mono) : évite les incompatibilités de versions de PyAV.
    brut = subprocess.run(["ffmpeg", "-v", "error", "-i", str(chemin), "-vn", "-ac", "1", "-ar", "16000",
                           "-f", "s16le", "-"], capture_output=True, check=True).stdout
    audio = np.frombuffer(brut, dtype=np.int16).astype(np.float32) / 32768
    modele = WhisperModel("small", device="cpu", compute_type="int8")
    segs, _ = modele.transcribe(audio, language="fr", vad_filter=True, word_timestamps=True)
    res = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
            "words": [{"w": w.word.strip(), "s": round(w.start, 2), "e": round(w.end, 2)} for w in s.words]}
           for s in segs]
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(json.dumps(res, ensure_ascii=False, indent=0), encoding="utf-8")


def chemin_local(vid):
    """Retrouve la vidéo source (déposée dans la release) sur la machine du moment."""
    DOSSIER.mkdir(parents=True, exist_ok=True)
    dest = DOSSIER / f"{vid}.mp4"
    if not dest.exists():
        url = f"https://github.com/{depot()}/releases/download/{RELEASE}/{vid}.mp4"
        with requests.get(url, stream=True, timeout=600) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for bloc in r.iter_content(1 << 20):
                    f.write(bloc)
    return dest


def score_succes(vid):
    """Succès de la vidéo source chez Sanogo (réactions + 3 × partages), d'après la liste Metricool."""
    try:
        liste = json.loads((etat.DONNEES / "sources_facebook.json").read_text(encoding="utf-8"))
    except Exception:
        return 0
    for it in liste:
        if vid == "fb_" + it["url"].rstrip("/").split("/")[-1]:
            return (it.get("reactions") or 0) + 3 * (it.get("partages") or 0)
    return 0


def telecharger_facebook(cfg, deja, maximum=1):
    """Télécharge sur GitHub la (les) émission(s) Facebook de Sanogo la(les) plus populaire(s) pas encore traitée(s)."""
    repo = depot()
    if subprocess.run(["gh", "release", "view", RELEASE, "-R", repo], capture_output=True).returncode:
        subprocess.run(["gh", "release", "create", RELEASE, "-R", repo, "--title", "Prédications sources",
                        "--notes", "Déposées automatiquement"], check=True)
    candidats = [e for s in sources_autorisees(cfg) if s.get("type") == "facebook_liste" for e in lister(s, 200)]
    candidats = [e for e in candidats if e["id"] not in deja]
    candidats.sort(key=lambda e: -(e.get("score") or 0))
    faits = 0
    for e in candidats:
        if faits >= maximum:
            break
        try:
            info = subprocess.run([sys.executable, "-m", "yt_dlp", "--skip-download", "--print", "%(duration)s",
                                   e["url"]], capture_output=True, text=True, timeout=300)
            duree = float((info.stdout.strip().splitlines() or ["0"])[-1] or 0)
        except Exception:
            duree = 0
        if not 30 <= duree <= (e.get("duree_max") or 10800):
            etat.journal(f"Émission Facebook ignorée (durée {duree:.0f} s) : {e.get('title', '')[:60]}")
            deja.add(e["id"])
            continue
        DOSSIER.mkdir(parents=True, exist_ok=True)
        dest = DOSSIER / f"{e['id']}.mp4"
        h = 1080 if duree <= 3600 else 720  # une release GitHub est limitée à 2 Go par fichier
        r = subprocess.run([sys.executable, "-m", "yt_dlp", "-f", f"bv*[height<={h}]+ba/b[height<={h}]/b",
                            "--merge-output-format", "mp4", "-o", str(dest), e["url"]], timeout=3 * 3600)
        if r.returncode or not dest.exists():
            etat.journal(f"Téléchargement Facebook impossible : {e.get('title', '')[:60]}", "alerte")
            continue
        subprocess.run(["gh", "release", "upload", RELEASE, str(dest), "--clobber", "-R", repo], check=True)
        etat.journal(f"Émission Facebook téléchargée : {e.get('title', '')[:80]} ({duree / 60:.0f} min)")
        deja.add(e["id"])
        faits += 1


def role_github(maximum=2):
    if etat.config().get("pause") and not os.environ.get("FORCE"):
        print("Pause activée.")
        return
    cfg = etat.config()
    reg = etat.lire("sources.json", {})
    vues = {e["id"]: e for s in sources_autorisees(cfg) for e in lister(s, 80)}
    titres = {k: e.get("title", "") for k, e in vues.items()}
    deposees = deja_deposees()
    if not (deposees - set(reg)):
        try:
            telecharger_facebook(cfg, deposees | set(reg), maximum=1)
        except Exception as err:
            etat.journal(f"Recherche Facebook : échec ({str(err)[:200]})", "erreur")
        deposees = deja_deposees()
    nouvelles = sorted(deposees - set(reg), key=lambda v: -score_succes(v))  # ce qui a le mieux marché d'abord
    if not nouvelles:
        etat.journal("Aucune nouvelle prédication à transcrire aujourd’hui (on continue avec celles déjà en réserve).", "info")
    for vid in nouvelles[:maximum]:
        try:
            transcrire(chemin_local(vid), etat.DONNEES / "transcriptions" / f"{vid}.json")
            reg[vid] = {"titre": titres.get(vid, ""), "utilise": [],
                        "url": vues.get(vid, {}).get("url") or f"https://www.youtube.com/watch?v={vid}"}
            etat.journal(f"Prédication transcrite : {titres.get(vid, vid)}")
        except Exception as err:
            etat.journal(f"Transcription {vid} : échec ({err})", "erreur")
        etat.ecrire("sources.json", reg)


if __name__ == "__main__":
    n = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else None
    if "--pc" in sys.argv:
        role_pc(n or 3)
    else:
        role_github(n or 2)
