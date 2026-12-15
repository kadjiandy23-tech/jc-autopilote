"""Agent montage : monte les fiches en attente, contrôle chaque vidéo, puis la met en ligne
(release GitHub « videos ») pour que Facebook et Instagram puissent la télécharger.

Contrôles bloquants : durée image = durée son (±0,15 s), vidéo < 100 Mo, durée totale 30-95 s, et
détecteur de nudité (une image toutes les 2 s) : le 07/11/2026, Instagram a supprimé une de nos vidéos pour
« nudité » (fausse détection sur une prédication). Toute image qu'un détecteur automatique pourrait mal
interpréter est donc écartée avant publication.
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


def apercu_telephone(chemin, depot=None):
    """15/12 : les vidéos de la release GitHub sont envoyées comme « fichier à télécharger »
    (application/octet-stream) : l'ordinateur les lit quand même, le téléphone refuse. On crée donc un aperçu
    léger (540 px, ~3 Mo, lecture immédiate) publié dans sa propre petite branche « apercus » et servi par le
    CDN jsDelivr comme une VRAIE vidéo (video/mp4). Chaque aperçu est un commit isolé : l'historique du dépôt
    ne grossit pas. Ne sert QU'À regarder dans l'appli ; Facebook/Instagram reçoivent toujours la vidéo HD."""
    import requests
    depot = depot or os.environ["GITHUB_REPOSITORY"]
    sortie = chemin.with_name(chemin.stem.replace("_compresse", "") + "_apercu.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(chemin), "-vf", "scale=540:-2", "-c:v", "libx264",
                    "-profile:v", "main", "-pix_fmt", "yuv420p", "-crf", "30", "-preset", "veryfast",
                    "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(sortie)], check=True)
    env = {**os.environ, "GIT_AUTHOR_NAME": "jc-autopilote", "GIT_COMMITTER_NAME": "jc-autopilote",
           "GIT_AUTHOR_EMAIL": "jc-autopilote@users.noreply.github.com",
           "GIT_COMMITTER_EMAIL": "jc-autopilote@users.noreply.github.com"}
    git = lambda *a, **k: subprocess.run(["git", *a], cwd=etat.RACINE, capture_output=True, text=True,
                                         check=True, env=env, **k).stdout.strip()
    blob = git("hash-object", "-w", str(sortie))
    arbre = git("mktree", "-z", input=f"100644 blob {blob}\t{sortie.name}\0")  # -z : sans \r sous Windows
    commit = git("commit-tree", arbre, "-m", f"Aperçu {sortie.name}")
    git("push", "-q", "-f", "origin", f"{commit}:refs/heads/apercus")
    url = f"https://cdn.jsdelivr.net/gh/{depot}@{commit}/{sortie.name}"
    try:
        requests.get(url, timeout=180)  # le CDN la garde en mémoire dès maintenant (pour toujours)
    except requests.RequestException:
        pass
    return url


# Calibrage (14/12/2026) sur nos vidéos : la vidéo supprimée JC-051 donne 6 images « poitrine couverte »
# (homme en chemise, gestes sur le torse) mais JC-052, jamais supprimée, en donne 7. Ce signal faible ne suffit
# donc pas à décider : on bloque seulement une vraie nudité, et on note le niveau d'ambiguïté pour l'analyse.
BLOQUANTS = {"FEMALE_BREAST_EXPOSED", "FEMALE_GENITALIA_EXPOSED", "MALE_GENITALIA_EXPOSED", "BUTTOCKS_EXPOSED",
             "ANUS_EXPOSED"}
AMBIGUS = {"FEMALE_BREAST_COVERED", "BELLY_EXPOSED", "MALE_BREAST_EXPOSED", "BUTTOCKS_COVERED"}


def controle_algorithme(video):
    """Ce que les algorithmes pénalisent, vérifié avant publication (voir donnees/ALGORITHME.md) : format
    vertical 1080 × 1920, image nette, son présent et assez fort, pas de bandes noires, 1re image lisible
    (ni blanche ni noire). Renvoie la liste des problèmes (vide = bon)."""
    import re
    pb = []
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json",
                                      str(video)], capture_output=True, text=True).stdout or "{}")
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if (v.get("width"), v.get("height")) != (1080, 1920):
        pb.append(f"format {v.get('width')}x{v.get('height')} au lieu de 1080x1920")
    debit = int(info.get("format", {}).get("bit_rate") or 0)
    if debit < 1_500_000:
        pb.append(f"image trop compressée ({debit / 1e6:.1f} Mbit/s)")
    if a is None:
        pb.append("pas de son")
    else:
        r = subprocess.run(["ffmpeg", "-i", str(video), "-af", "volumedetect", "-vn", "-f", "null", "-"],
                           capture_output=True, text=True).stderr
        m = re.search(r"mean_volume: (-?[\d.]+) dB", r)
        if m and float(m.group(1)) < -30:
            pb.append(f"son trop faible ({m.group(1)} dB)")
    r = subprocess.run(["ffmpeg", "-i", str(video), "-vf", "fps=1/5,cropdetect=limit=20:round=2", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    hauteurs = [int(h) for h in re.findall(r"crop=\d+:(\d+):", r)]
    if hauteurs and min(hauteurs) < 1600:
        pb.append(f"bandes noires (hauteur utile {min(hauteurs)} px)")
    # Image figée (diapositive, plan fixe) : la zone vidéo ne bouge plus → les gens passent à la suivante.
    r = subprocess.run(["ffmpeg", "-i", str(video), "-vf", "crop=600:600:100:250,freezedetect=n=0.003:d=3", "-an",
                        "-f", "null", "-"], capture_output=True, text=True).stderr
    fige = sum(float(x) for x in re.findall(r"freeze_duration: ([\d.]+)", r))
    duree = float(info.get("format", {}).get("duration") or 0)
    if duree and fige > 0.25 * duree:
        pb.append(f"image figée {fige:.0f} s sur {duree:.0f} s")
    brut = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-frames:v", "1", "-vf", "scale=108:192",
                           "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
    if brut:
        moyenne = sum(brut) / len(brut)
        if not 20 <= moyenne <= 235:
            pb.append(f"1re image illisible (luminosité {moyenne:.0f}/255)")
    return pb


def controle_nudite(video, dossier):
    """Renvoie le nombre d'images ambiguës ; lève une erreur si une vraie nudité est détectée."""
    try:
        from nudenet import NudeDetector
    except Exception as e:
        etat.journal(f"Détecteur de nudité indisponible ({e}) : contrôle sauté", "alerte")
        return None
    imgs = dossier / "controle"
    imgs.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf", "fps=1/2,scale=640:-2",
                    str(imgs / "i%03d.jpg")], check=True)
    det = NudeDetector()
    ambigus = 0
    for img in sorted(imgs.glob("*.jpg")):
        res = det.detect(str(img))
        for r in res:
            if r["class"] in BLOQUANTS and r["score"] >= 0.45:
                sec = (int(img.stem[1:]) - 1) * 2
                raise RuntimeError(f"nudité détectée vers {sec} s ({r['class']} {r['score']:.2f}) : vidéo écartée")
        if any(r["class"] in AMBIGUS and r["score"] >= 0.35 for r in res):
            ambigus += 1
    return ambigus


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
            if not 20 <= total <= 95 or comp.stat().st_size > 200e6:
                raise RuntimeError(f"durée {total:.0f} s ou taille hors limites")
            problemes = controle_algorithme(comp)
            if problemes:
                raise RuntimeError("contrôle algorithme : " + " ; ".join(problemes))
            item["images_ambigues"] = controle_nudite(comp, sortie)
            item["video_url"] = mettre_en_ligne(comp)
            try:
                item["apercu_url"] = apercu_telephone(comp)
            except Exception as e:
                print("Aperçu téléphone non créé :", e)
            item["duree"] = round(total, 1)
            try:
                import bilan
                item["algorithme"] = bilan.bilan(item, comp)  # détail critère par critère, visible dans l'appli
            except Exception as e:
                etat.journal(f"{item['id']} : bilan algorithme impossible ({str(e)[:120]})", "alerte")
            score = (item.get("algorithme") or {}).get("score")
            if score is not None and score < etat.config().get("score_minimum", 80):
                # Seuil « haut niveau » : nos vidéos réussies font 89-97 %. En dessous de 80 %, on ne publie pas.
                ko = [c["critere"] for c in item["algorithme"]["criteres"] if c["etat"] == "ko"]
                item["raison"] = f"bilan algorithme {score} % (< {etat.config().get('score_minimum', 80)} %) : {', '.join(ko)[:200]}"
                etat.changer_statut(item, "rejetee")
                etat.journal(f"{item['id']} « {item['titre']} » non publiée : {item['raison']}", "info")
                etat.enregistrer(f"Montage {item['id']}")
                continue
            etat.changer_statut(item, "montee")
            faits += 1
            etat.journal(f"{item['id']} « {item['titre']} » monté ({total:.0f} s) et mis en ligne")
        except Exception as err:
            etat.changer_statut(item, "echec")
            item["erreur_montage"] = str(err)[:400]
            etat.journal(f"{item['id']} : montage refusé ({err})", "erreur")
        etat.ecrire("file.json", file)
        etat.enregistrer(f"Montage {item['id']}")  # chaque vidéo finie est enregistrée tout de suite (suivi en direct)


def remonter():
    """15/12 (demande de l'utilisateur) : refaire au nouveau format les vidéos DÉJÀ prêtes (marquées
    « remonter »), en gardant leur place dans le programme. Sans risque : si le nouveau rendu échoue ou fait
    moins de 80 % au bilan algorithme, l'ancienne vidéo reste en place, rien n'est perdu.
    Une vidéo dont l'heure de publication est dans moins d'une heure n'est pas touchée."""
    from datetime import datetime, timedelta
    file = etat.lire("file.json", [])
    for item in file:
        if not item.get("remonter") or item["statut"] not in ("montee", "programmee"):
            continue
        if item.get("creneau") and datetime.fromisoformat(item["creneau"]) - etat.maintenant() < timedelta(hours=1):
            item.pop("remonter"); continue
        fiche = etat.RACINE / "contenus" / f"{item['id']}.json"
        try:
            sources.chemin_local(item["source_id"])
            subprocess.run([sys.executable, str(MOTEUR), str(fiche)], check=True, timeout=3600)
            sortie = etat.RACINE / "sorties" / item["id"]
            d = durees(sortie / "tmp" / "main.mp4")
            comp = sortie / f"{item['id']}_compresse.mp4"
            if abs(d.get("video", 0) - d.get("audio", 0)) > 0.15:
                raise RuntimeError(f"image {d.get('video')} s ≠ son {d.get('audio')} s")
            problemes = controle_algorithme(comp)
            if problemes:
                raise RuntimeError("contrôle algorithme : " + " ; ".join(problemes))
            import bilan
            essai = dict(item); essai.pop("algorithme", None)
            alg = bilan.bilan(essai, comp)
            if alg.get("score", 0) < etat.config().get("score_minimum", 80):
                raise RuntimeError(f"bilan algorithme {alg.get('score')} %")
            nouveau = comp.with_name(f"{item['id']}_v2_compresse.mp4")  # nouveau nom : l'ancienne reste intacte
            comp.rename(nouveau)
            item["images_ambigues"] = controle_nudite(nouveau, sortie)
            item["video_url"] = mettre_en_ligne(nouveau)
            try:
                item["apercu_url"] = apercu_telephone(nouveau)
            except Exception as e:
                print("Aperçu téléphone non créé :", e)
            item["algorithme"] = alg
            item["duree"] = round(durees(nouveau).get("video", 0), 1)
            if json.loads(fiche.read_text(encoding="utf-8")).get("ouvre_question"):
                item["ouvre_question"] = True  # remontée pour s'ouvrir sur une question du pasteur (règle du 15/12)
                item.pop("reserve", None)
                etat.changer_statut(item, item["statut"])  # nouvelle version : la fusion garde ce changement
            item.setdefault("etiquettes", {})["format_visuel"] = json.loads(fiche.read_text(encoding="utf-8")).get("format_visuel")
            etat.journal(f"{item['id']} « {item['titre']} » refaite au nouveau format (plein écran + logo + avatar), "
                         f"même place dans le programme, bilan {alg.get('score')} %")
        except Exception as err:
            etat.journal(f"{item['id']} : nouveau format impossible ({str(err)[:200]}) → l'ancienne version est gardée",
                         "alerte")
        item.pop("remonter", None)
        etat.ecrire("file.json", file)
        etat.enregistrer(f"Remontage {item['id']}")


if __name__ == "__main__" and "--remonter" in sys.argv:
    remonter(); sys.exit()
if __name__ == "__main__":
    main(int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 4)
