"""Bilan « algorithme » de chaque vidéo, critère par critère (donnees/ALGORITHME.md), affiché dans l'appli quand
on ouvre une vidéo. Chaque critère : {"groupe", "critere", "etat": "ok"|"moyen"|"ko", "detail"}.
Le score = part des critères remplis (moyen compte pour moitié).

Calculé automatiquement par la production après le montage (la vidéo est mesurée avec ffmpeg), et rattrapé
pour toute vidéo qui n'en a pas encore : python bilan.py
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import etat

APPATS = ("tape amen", "tapez amen", "écris amen", "ecris amen", "identifie", "partage sinon", "si tu ne partages",
          "like si", "10 amis", "dix amis")
MOTS_JESUS = ("jésus", "jesus", "christ", "seigneur")


def _c(groupe, critere, etat_, detail):
    return {"groupe": groupe, "critere": critere, "etat": etat_, "detail": detail}


def technique(video):
    """Mesures sur le fichier vidéo lui-même."""
    out = []
    info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json",
                                      str(video)], capture_output=True, text=True).stdout or "{}")
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    duree = float(info.get("format", {}).get("duration") or 0)
    w, h = v.get("width"), v.get("height")
    out.append(_c("Qualité", "Format vertical 1080 × 1920", "ok" if (w, h) == (1080, 1920) else "ko", f"{w} × {h}"))
    debit = int(info.get("format", {}).get("bit_rate") or 0) / 1e6
    out.append(_c("Qualité", "Image nette (≥ 3 Mbit/s)", "ok" if debit >= 3 else "moyen" if debit >= 1.5 else "ko",
                  f"{debit:.1f} Mbit/s"))
    if a is None:
        out.append(_c("Qualité", "Son clair et assez fort", "ko", "pas de son"))
    else:
        r = subprocess.run(["ffmpeg", "-i", str(video), "-af", "volumedetect", "-vn", "-f", "null", "-"],
                           capture_output=True, text=True).stderr
        m = re.search(r"mean_volume: (-?[\d.]+) dB", r)
        vol = float(m.group(1)) if m else -99
        out.append(_c("Qualité", "Son clair et assez fort", "ok" if vol >= -24 else "moyen" if vol >= -30 else "ko",
                      f"volume moyen {vol:.0f} dB"))
    r = subprocess.run(["ffmpeg", "-i", str(video), "-vf", "fps=1/5,cropdetect=limit=20:round=2", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    hauteurs = [int(x) for x in re.findall(r"crop=\d+:(\d+):", r)]
    hu = min(hauteurs) if hauteurs else 1920
    out.append(_c("Qualité", "Pas de bandes noires", "ok" if hu >= 1600 else "ko", f"hauteur utile {hu} px"))
    r = subprocess.run(["ffmpeg", "-i", str(video), "-vf", "crop=600:600:100:250,freezedetect=n=0.003:d=3", "-an",
                        "-f", "null", "-"], capture_output=True, text=True).stderr
    fige = sum(float(x) for x in re.findall(r"freeze_duration: ([\d.]+)", r))
    part = fige / duree if duree else 0
    out.append(_c("Rétention", "L'image bouge tout le temps", "ok" if part <= 0.1 else "moyen" if part <= 0.25 else "ko",
                  f"{fige:.0f} s d'image figée sur {duree:.0f} s"))
    brut = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-frames:v", "1", "-vf", "scale=108:192",
                           "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
    lum = sum(brut) / len(brut) if brut else 0
    out.append(_c("Rétention", "1re image lisible (ni blanche ni noire)", "ok" if 20 <= lum <= 235 else "ko",
                  f"luminosité {lum:.0f}/255"))
    out.append(_c("Rétention", "Courte et dense (25 à 45 s idéal)",
                  "ok" if 25 <= duree <= 45 else "moyen" if 20 <= duree <= 60 else "ko", f"{duree:.0f} s"))
    return out, duree


def editorial(item, fiche):
    out = []
    ouverture = (fiche.get("texte_ouverture") or "").strip()
    out.append(_c("Rétention", "Accroche écrite dès la 1re image", "ok" if ouverture else "ko",
                  f"« {ouverture} »" if ouverture else "aucun texte d'ouverture"))
    titre = item.get("titre", "")
    forte = "?" in titre or titre.upper().startswith(("COMMENT", "ARRÊTE", "POURQUOI", "TU ", "SI TU", "QUAND"))
    out.append(_c("Rétention", "Titre qui accroche (question, « Comment… », « Arrête… »)", "ok" if forte else "moyen", titre))
    fin = (fiche.get("structure") == "paroles fortes")
    out.append(_c("Rétention", "Pas d'écran de fin (invitation à s'abonner à l'écran)", "ok" if fin else "moyen",
                  "format « paroles fortes »" if fin else fiche.get("structure", "format ancien")))
    texte = " ".join([fiche.get("texte_final", ""), item.get("legende", ""), titre]).lower()
    out.append(_c("Message", "Jésus au centre du message", "ok" if any(m in texte for m in MOTS_JESUS) else "ko",
                  "Jésus / Christ nommé" if any(m in texte for m in MOTS_JESUS) else "Jésus n'est pas nommé"))
    leg = f"{item.get('legende', '')} {item.get('hashtags', '')}"
    out.append(_c("Pénalités évitées", "Aucun lien dans la légende", "ko" if re.search(r"https?://|www\.", leg) else "ok",
                  "aucun lien" if not re.search(r"https?://|www\.", leg) else "lien trouvé"))
    tout = (leg + " " + item.get("commentaire", "")).lower()
    appat = [a for a in APPATS if a in tout]
    out.append(_c("Pénalités évitées", "Pas d'appât à l'engagement", "ko" if appat else "ok",
                  ", ".join(appat) if appat else "rien de suspect"))
    credit = "sanogo" in tout
    out.append(_c("Pénalités évitées", "Contenu transformé + crédit au pasteur", "ok" if credit else "moyen",
                  "montage Jeune Chrétien + crédit Sanogo" if credit else "crédit au pasteur absent"))
    n = len(re.findall(r"#\w+", item.get("hashtags", "")))
    out.append(_c("Recherche", "Hashtags précis (3 à 6)", "ok" if 3 <= n <= 6 else "moyen" if n else "ko", f"{n} hashtag(s)"))
    com = item.get("commentaire", "")
    out.append(_c("Partages & commentaires", "1er commentaire = vraie question", "ok" if "?" in com else "moyen" if com else "ko",
                  com[:90] or "pas de commentaire"))
    appel = "partage" in item.get("legende", "").lower() or "partage" in etat.config().get("legende", {}).get("appel", "").lower()
    out.append(_c("Partages & commentaires", "Invite à partager à quelqu'un", "ok" if appel else "moyen",
                  "oui" if appel else "non"))
    amb = item.get("images_ambigues")
    out.append(_c("Pénalités évitées", "Aucune image pouvant être signalée", "ok" if not amb else "moyen" if amb <= 6 else "ko",
                  "contrôle nudité passé" + (f" ({amb} image(s) ambiguë(s))" if amb else "")))
    return out


def creneau(item):
    c = item.get("creneau")
    if not c:
        return [_c("Diffusion", "Publiée à une heure de forte audience", "moyen", "heure pas encore attribuée")]
    h = int(c[11:13])
    bon = h in (9, 10, 11, 12, 15, 16, 17, 18)
    return [_c("Diffusion", "Publiée à une heure de forte audience", "ok" if bon else "moyen", f"{h} h")]


MOTS_VIDES = ("et", "donc", "alors", "mais", "parce", "euh", "bon", "voilà", "ça", "là", "ou")


def objectives(item, fiche, video):
    """Mesures objectives (Mission 2) : affichées dans l'appli, NON comptées dans le score (« info »), pour ne pas
    changer le seuil de publication. Uniquement « ok » ou « moyen » : elles signalent, elles ne bloquent pas."""
    out = []
    texte = (fiche.get("texte_final") or "").strip()
    parole = sum(b - a for a, b in fiche.get("segments", [])) or 1
    cps = len(texte) / parole
    out.append(_c("Mesures objectives", "Sous-titres lisibles (≤ 17 caractères/s)", "ok" if cps <= 17 else "moyen",
                  f"{cps:.1f} caractères par seconde de parole"))
    r = subprocess.run(["ffmpeg", "-i", str(video), "-vf", "select='gt(scene,0.25)',metadata=print", "-an",
                        "-f", "null", "-"], capture_output=True, text=True).stderr
    coupes = len(re.findall(r"lavfi\.scene_score", r))
    duree = 0
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r)
    if m:
        duree = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    par_min = coupes / (duree / 60) if duree else 0
    out.append(_c("Mesures objectives", "Rythme visuel (changements de plan)", "ok" if par_min >= 3 else "moyen",
                  f"{coupes} changement(s) de plan, soit {par_min:.1f}/min (prédication filmée : souvent peu)"))
    mots = texte.split()
    debut_ok = bool(mots) and mots[0].lower().strip(",.") not in MOTS_VIDES
    fin_ok = bool(re.search(r"[.!?…»]$", texte))
    out.append(_c("Mesures objectives", "Début et fin cohérents (phrase entière)", "ok" if debut_ok and fin_ok else "moyen",
                  f"début « {' '.join(mots[:3])}… » · fin « …{' '.join(mots[-3:])} »"))
    file = etat.lire("file.json", [])
    avant = sorted((i for i in file if i.get("creneau") and item.get("creneau") and i["creneau"] < item["creneau"]
                    and i["id"] != item["id"] and i.get("statut") in ("programmee", "publiee")),
                   key=lambda i: i["creneau"])[-4:]
    th = (item.get("etiquettes") or {}).get("theme")
    memes = sum(1 for i in avant if (i.get("etiquettes") or {}).get("theme") == th)
    meme_source = bool(avant) and avant[-1].get("source_id") == item.get("source_id")
    out.append(_c("Mesures objectives", "Pas de lassitude (thème et prédication variés)",
                  "ok" if memes <= 1 and not meme_source else "moyen",
                  f"thème « {th} » {memes} fois dans les 4 vidéos précédentes"
                  + (" ; même prédication que la précédente" if meme_source else "")))
    for c in out:
        c["info"] = True
    return out


def bilan(item, video):
    fiche_p = etat.RACINE / "contenus" / f"{item['id']}.json"
    fiche = json.loads(fiche_p.read_text(encoding="utf-8")) if fiche_p.exists() else {}
    tech, _ = technique(video)
    crit = tech + editorial(item, fiche)  # l'heure de diffusion est jugée en direct par l'appli
    points = sum(1 if c["etat"] == "ok" else 0.5 if c["etat"] == "moyen" else 0 for c in crit)
    score = round(100 * points / len(crit))
    try:
        crit += objectives(item, fiche, video)
    except Exception as e:
        crit.append(_c("Mesures objectives", "Mesures objectives", "moyen", f"indisponibles ({str(e)[:80]})") | {"info": True})
    return {"score": score, "criteres": crit,
            "le": etat.maintenant().isoformat(timespec="seconds")}


def rattraper(maximum=12):
    """Calcule le bilan des vidéos qui n'en ont pas encore (téléchargées depuis leur lien de mise en ligne)."""
    import requests
    file = etat.lire("file.json", [])
    faits = 0
    for item in file:
        if faits >= maximum or item.get("algorithme") or not item.get("video_url"):
            continue
        if item.get("statut") not in ("montee", "programmee", "publiee", "echec_publication"):
            continue
        try:
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "v.mp4"
                r = requests.get(item["video_url"], timeout=300)
                r.raise_for_status()
                p.write_bytes(r.content)
                item["algorithme"] = bilan(item, p)
            faits += 1
            print(item["id"], item["algorithme"]["score"], "%", flush=True)
        except Exception as e:
            print("Bilan impossible pour", item["id"], e, flush=True)
    if faits:
        etat.ecrire("file.json", file)
        etat.enregistrer(f"Bilan algorithme de {faits} vidéo(s)")
    return faits


if __name__ == "__main__":
    rattraper(int(sys.argv[1]) if len(sys.argv) > 1 else 12)
