"""Agent sources : repère les nouvelles prédications (sources autorisées de donnees/config.json), les télécharge
et les transcrit mot à mot. Registre : donnees/sources.json ; transcriptions : donnees/transcriptions/<id>.json.

Usage : python cerveau/sources.py [--max 2]
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import etat

DOSSIER = etat.RACINE / "sources_externes" / "auto"


def lister_nouvelles(source, deja, maximum):
    """Liste les vidéos d'une page/chaîne sans les télécharger (yt-dlp --flat-playlist)."""
    if not source.get("url"):
        return []
    r = subprocess.run(["yt-dlp", "--flat-playlist", "-J", "--playlist-end", "40", source["url"]],
                       capture_output=True, text=True, timeout=600)
    if r.returncode:
        etat.journal(f"Source « {source['nom']} » illisible : {r.stderr[-300:]}", "erreur")
        return []
    entrees = json.loads(r.stdout).get("entries") or []
    nouv = [e for e in entrees if e.get("id") and e["id"] not in deja]
    return nouv[:maximum]


def telecharger(video_id, url):
    DOSSIER.mkdir(parents=True, exist_ok=True)
    dest = DOSSIER / f"{video_id}.mp4"
    if not dest.exists():
        subprocess.run(["yt-dlp", "-f", "bv*[height<=1080]+ba/b", "--merge-output-format", "mp4",
                        "-o", str(dest), url], check=True, timeout=3600)
    return dest


def transcrire(chemin, sortie):
    from faster_whisper import WhisperModel  # import tardif : lourd, seulement ici
    modele = WhisperModel("small", device="cpu", compute_type="int8")
    segs, _ = modele.transcribe(str(chemin), language="fr", vad_filter=True, word_timestamps=True)
    res = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
            "words": [{"w": w.word.strip(), "s": round(w.start, 2), "e": round(w.end, 2)} for w in s.words]}
           for s in segs]
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(json.dumps(res, ensure_ascii=False, indent=0), encoding="utf-8")


def main(maximum=2):
    if etat.config().get("pause") and not os.environ.get("FORCE"):
        print("Pause activée."); return
    cfg = etat.config()
    reg = etat.lire("sources.json", {})
    interdits = [x.lower() for x in cfg.get("sources_interdites", [])]
    faits = 0
    for source in cfg.get("sources", []):
        if not source.get("autorise") or any(x in (source.get("nom", "") + source.get("url", "")).lower()
                                             for x in interdits):
            continue
        for e in lister_nouvelles(source, reg, maximum - faits):
            vid, url = e["id"], e.get("url") or e.get("webpage_url")
            if any(x in (e.get("title") or "").lower() for x in interdits):
                continue
            try:
                chemin = telecharger(vid, url)
                transcrire(chemin, etat.DONNEES / "transcriptions" / f"{vid}.json")
                reg[vid] = {"url": url, "titre": e.get("title", ""), "source": source["nom"], "utilise": []}
                etat.journal(f"Nouvelle prédication transcrite : {e.get('title', vid)}")
                faits += 1
            except Exception as err:  # une vidéo ratée ne doit pas arrêter les autres
                etat.journal(f"Source {vid} : échec ({err})", "erreur")
            etat.ecrire("sources.json", reg)
            if faits >= maximum:
                return


def chemin_local(vid):
    """Pour le montage : retrouve (ou retélécharge) la vidéo source sur la machine du moment."""
    reg = etat.lire("sources.json", {})
    return telecharger(vid, reg[vid]["url"])


if __name__ == "__main__":
    main(int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 2)
