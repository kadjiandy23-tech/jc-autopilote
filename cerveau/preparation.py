"""Préparation de la journée (31/12/2026) : à partir de 1 h du matin, tout ce qui sera publié dans la journée doit
être PRÊT (cartes dessinées, vidéo montée, aperçu lisible sur le site). Appelé chaque minute par la veille.

1. Écrit donnees/preparation.json : pour aujourd'hui et les 2 jours suivants, l'état réel de chaque publication
   (prête / en fabrication / manquante, avec le détail : voix, images x/y, montage, aperçu). Le site l'affiche.
2. Dès 1 h : si la vidéo du jour (ou de demain) n'est pas montée, relance la fabrication des images (images.yml,
   qui enchaîne le montage) — au plus une fois toutes les 2 h pour ne pas gaspiller.
3. Si à 15 h la vidéo de 18 h n'est toujours pas prête : alerte dans le journal (visible sur le site).
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

import etat

ROOT = Path(__file__).resolve().parent.parent


def _plan(jour):
    p = ROOT / "contenus_jour" / jour / "plan.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def etat_video(vid):
    """Où en est la fabrication d'une vidéo : voix, images, montage, aperçu du site."""
    mp4 = ROOT / "videos_mara" / vid / f"{vid}.mp4"
    apercu = ROOT / "docs" / "apercus" / f"{vid}.mp4"
    d = {"montee": mp4.exists(), "apercu": apercu.exists()}
    c = ROOT / "contenus_mara" / f"{vid}.json"
    if c.exists():
        try:
            cfg = json.loads(c.read_text(encoding="utf-8"))
            imgs = [i for p in cfg.get("plans", []) for i in p.get("images", [])]
            d["images"] = [sum((ROOT / i).exists() for i in imgs), len(imgs)]
            d["voix"] = (ROOT / cfg.get("voix_fichier", "")).exists()
        except Exception:
            pass
    else:
        d["texte"] = False
    if d["montee"]:
        d["etat"], d["detail"] = "prete", "Vidéo montée"
    elif d.get("texte") is False:
        d["etat"], d["detail"] = "manquante", "Texte de la vidéo pas encore écrit"
    elif not d.get("voix"):
        d["etat"], d["detail"] = "fabrication", "Voix en cours d'enregistrement"
    elif d.get("images") and d["images"][0] < d["images"][1]:
        d["etat"], d["detail"] = "fabrication", f"Images {d['images'][0]}/{d['images'][1]}"
    else:
        d["etat"], d["detail"] = "fabrication", "Montage en cours"
    return d


def mettre_a_jour(lancer_workflow=None):
    now = etat.maintenant()
    jours = [(now.date() + timedelta(days=k)).isoformat() for k in range(3)]
    rapport = {"maj": now.isoformat(timespec="seconds"), "jours": {}}
    manquantes = []
    for j in jours:
        plan = _plan(j)
        if not plan:
            rapport["jours"][j] = {"plan": False}
            continue
        pubs = []
        for p in plan.get("publications", []):
            e = {"heure": p["heure"], "format": p["format"], "id": p.get("id")}
            if p["format"] == "video_mara":
                e.update(etat_video(p["id"]))
                if not e["montee"]:
                    manquantes.append((j, p))
            elif p.get("prive"):
                e["etat"], e["detail"] = "prete", "Dans le dépôt privé"
            else:
                ok = bool(p.get("fichier")) and (ROOT / "contenus_jour" / j / p["fichier"]).exists()
                e["etat"], e["detail"] = ("prete", "Carte dessinée") if ok else ("manquante", "Carte pas encore dessinée")
            pubs.append(e)
        rapport["jours"][j] = {"plan": True, "statut": plan.get("statut"), "publications": pubs,
                               "pretes": sum(x["etat"] == "prete" for x in pubs), "total": len(pubs)}
    ancien = etat.lire("preparation.json", {})
    if {k: v for k, v in ancien.items() if k != "maj"} != {k: v for k, v in rapport.items() if k != "maj"}:
        etat.ecrire("preparation.json", rapport)
        change = True
    else:
        change = False

    # Relance de la fabrication dès 1 h du matin (aujourd'hui et demain), au plus toutes les 2 h.
    if lancer_workflow and now.hour >= 1 and manquantes:
        memo = etat.lire("orchestre.json", {})
        dernier = memo.get("preparation_images")
        if not dernier or now - datetime.fromisoformat(dernier) > timedelta(hours=2):
            try:
                lancer_workflow("images.yml")
                memo["preparation_images"] = now.isoformat(timespec="seconds")
                etat.ecrire("orchestre.json", memo)
                etat.journal("Préparation : vidéo(s) pas encore montée(s) (" + ", ".join(p["id"] for _, p in manquantes)
                             + ") → fabrication des images et du montage relancée")
                change = True
            except Exception as e:
                etat.journal(f"Préparation : relance de la fabrication impossible ({str(e)[:150]})", "alerte")
    # Alerte si la vidéo du jour n'est pas prête 3 h avant son créneau.
    for j, p in manquantes:
        if j != now.date().isoformat():
            continue
        h, m = map(int, p["heure"].split(":"))
        moment = now.replace(hour=h, minute=m, second=0, microsecond=0)
        cle = f"alerte_prep {j} {p['heure']}"
        memo = etat.lire("orchestre.json", {})
        if moment - timedelta(hours=3) <= now < moment and not memo.get(cle):
            memo[cle] = True
            etat.ecrire("orchestre.json", memo)
            etat.journal(f"Préparation : la vidéo de {p['heure']} ({p['id']}) n'est pas encore prête — fabrication relancée", "erreur")
            change = True
    # Lundi 8 h : les défis Facebook de la semaine (Tableau de bord > Progression hebdomadaire) ne sont lisibles par
    # aucune API. Si donnees/defis.json n'a pas été relu pour cette semaine, on le rappelle une fois sur le téléphone.
    if now.weekday() == 0 and now.hour >= 8:
        defis = etat.lire("defis.json", {})
        cle = f"rappel_defis {now.date()}"
        memo = etat.lire("orchestre.json", {})
        if not memo.get(cle) and (defis.get("fin") or "") < now.date().isoformat():
            memo[cle] = True
            etat.ecrire("orchestre.json", memo)
            etat.notifier_court("📊 Défis Facebook de la semaine",
                                "Envoie à Claude une capture de Tableau de bord > Progression hebdomadaire : "
                                "le programme de la semaine sera recalé dessus. En attendant, les objectifs de la "
                                "semaine dernière sont reconduits.")
            etat.journal("Défis de la semaine à relire (capture du Tableau de bord demandée) ; objectifs précédents "
                         "reconduits en attendant", "alerte")
            change = True
    return change
