"""Agent montage : monte les fiches en attente, contrôle chaque vidéo, puis la met en ligne
(release GitHub « videos ») pour que Facebook et Instagram puissent la télécharger.

Contrôles bloquants : durée image = durée son (±0,15 s), vidéo < 100 Mo, durée totale 40-95 s.
Usage : python cerveau/montage.py [--max 4]
"""
import json
import os
import subprocess
import sys

import etat
import sources

MOTEUR = etat.RACINE / "moteur" / "extrait_avatar.py"


def durees(chemin):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json",
                        str(chemin)], capture_output=True, text=True, check=True)
    d = {}
    for s in json.loads(r.stdout)["streams"]:
        d.setdefault(s["codec_type"], float(s.get("duration", 0)))
    return d


def mettre_en_ligne(chemin):
    depot = os.environ["GITHUB_REPOSITORY"]
    if subprocess.run(["gh", "release", "view", "videos"], capture_output=True).returncode:
        subprocess.run(["gh", "release", "create", "videos", "--title", "Vidéos publiées",
                        "--notes", "Stock automatique"], check=True)
    subprocess.run(["gh", "release", "upload", "videos", str(chemin), "--clobber"], check=True)
    return f"https://github.com/{depot}/releases/download/videos/{chemin.name}"


def main(maximum=4):
    if etat.config().get("pause") and not os.environ.get("FORCE"):
        print("Pause activée."); return
    file = etat.lire("file.json", [])
    faits = 0
    for item in file:
        if item["statut"] != "fiche" or faits >= maximum:
            continue
        fiche = etat.RACINE / "contenus" / f"{item['id']}.json"
        try:
            sources.chemin_local(item["source_id"])
            subprocess.run([sys.executable, str(MOTEUR), str(fiche)], check=True, timeout=3600)
            sortie = etat.RACINE / "sorties" / item["id"]
            d = durees(sortie / "tmp" / "main.mp4")
            comp = sortie / f"{item['id']}_compresse.mp4"
            total = durees(comp).get("video", 0)
            if abs(d.get("video", 0) - d.get("audio", 0)) > 0.15:
                raise RuntimeError(f"image {d.get('video')} s ≠ son {d.get('audio')} s")
            if not 40 <= total <= 95 or comp.stat().st_size > 100e6:
                raise RuntimeError(f"durée {total:.0f} s ou taille hors limites")
            item["video_url"] = mettre_en_ligne(comp)
            item["duree"] = round(total, 1)
            item["statut"] = "montee"
            faits += 1
            etat.journal(f"{item['id']} « {item['titre']} » monté ({total:.0f} s) et mis en ligne")
        except Exception as err:
            item["statut"] = "echec"
            item["erreur_montage"] = str(err)[:400]
            etat.journal(f"{item['id']} : montage refusé ({err})", "erreur")
        etat.ecrire("file.json", file)


if __name__ == "__main__":
    main(int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 4)
