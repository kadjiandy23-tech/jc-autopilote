"""Surveillance — appelée CHAQUE MINUTE par la veille (publication.py).

1. Regarde ce qui tourne sur GitHub (production, analyse) et à quelle étape → donnees/en_direct.json, que la page
   d'accueil de l'appli affiche (« où en est-on ? »).
2. Détecte les travaux qui viennent de finir : réussite → notification « vidéos prêtes » ; échec ou arrêt →
   notification + réparation.
3. Réparation automatique du stock : s'il manque des vidéos pour les créneaux d'aujourd'hui et de demain et que
   rien n'est en train d'en fabriquer, relance la production (au plus une fois toutes les 40 min, 10 fois par jour).
   Une production qui échoue est donc relancée toute seule, sans attendre le passage suivant.
"""
import json
import os
from datetime import datetime, timedelta

import requests

import etat

DEPOT = os.environ.get("GITHUB_REPOSITORY", "kadjiandy23-tech/jc-autopilote")
SITE = "https://kadjiandy23-tech.github.io/jc-autopilote/"
NOMS = {"production.yml": "Fabrication des vidéos", "analyse.yml": "Analyse des résultats", "essai.yml": "Essai"}
PREPARATION = {"Run actions/checkout@v4": "Préparation de la machine", "Run actions/setup-python@v5": "Installation des outils",
               "Run sudo apt-get update -qq && sudo apt-get install -y -qq ffmpeg": "Installation du montage vidéo",
               "Run pip install -r requirements.txt": "Installation de l'IA"}
ETAPES = {**PREPARATION, "Nouvelles prédications": "Recherche de nouvelles prédications",
          "Bilan algorithme (vidéos sans bilan)": "Bilan algorithme des vidéos", "Gardien (la veille tourne-t-elle ?)": "Vérification finale",
          "Cerveau éditorial": "Choix des meilleurs passages (IA)",
          "Montage et mise en ligne": "Montage des vidéos",
          "Enregistrer": "Enregistrement", "Signaler un échec": "Signalement d'un problème"}


def _api(chemin):
    r = requests.get(f"https://api.github.com/repos/{DEPOT}/{chemin}", timeout=20,
                     headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                              "Accept": "application/vnd.github+json"})
    r.raise_for_status()
    return r.json()


def travaux_github():
    """(en cours, terminés récemment) pour les workflows de fabrication/analyse."""
    runs = _api("actions/runs?per_page=20").get("workflow_runs", [])
    en_cours, finis = [], []
    for r in runs:
        fichier = r.get("path", "").split("/")[-1]
        if fichier not in NOMS:
            continue
        if r["status"] in ("queued", "in_progress", "waiting", "pending", "requested"):
            info = {"id": r["id"], "nom": NOMS[fichier], "fichier": fichier, "depuis": r.get("run_started_at") or r["created_at"],
                    "url": r["html_url"], "etape": "En attente de démarrage", "n": 0, "total": 1}
            if r["status"] == "in_progress":
                try:
                    etapes = [s for j in _api(f"actions/runs/{r['id']}/jobs").get("jobs", []) for s in j.get("steps", [])]
                    utiles = [s for s in etapes if not s["name"].startswith(("Set up", "Post ", "Complete"))]
                    actuelle = next((s for s in utiles if s["status"] == "in_progress"), None)
                    faites = sum(1 for s in utiles if s["status"] == "completed")
                    info["etapes"] = [{"nom": ETAPES.get(x["name"], x["name"]), "etat": x["status"], "resultat": x.get("conclusion"),
                                       "debut": x.get("started_at"), "fin": x.get("completed_at")} for x in utiles]
                    info.update(n=faites, total=max(1, len(utiles)),
                                etape=ETAPES.get(actuelle["name"], "Préparation") if actuelle else "Préparation",
                                etape_depuis=actuelle.get("started_at") if actuelle else None)
                except Exception as e:
                    info["etape"] = f"en cours ({str(e)[:60]})"
            en_cours.append(info)
        else:
            finis.append({"id": r["id"], "fichier": fichier, "nom": NOMS[fichier], "conclusion": r.get("conclusion"),
                          "fin": r.get("updated_at"), "url": r["html_url"]})
    return en_cours, finis


def stock():
    file = etat.lire("file.json", [])
    now = etat.maintenant()
    aujourd_hui = [c for c in etat.prochains_creneaux(0) if c.date() == now.date()]
    prog = [i for i in file if i.get("statut") == "programmee" and i.get("creneau")
            and datetime.fromisoformat(i["creneau"]) > now]
    pretes = [i for i in file if i.get("statut") == "montee" and not i.get("creneau")]
    fiches = [i for i in file if i.get("statut") == "fiche"]
    return {"creneaux_restants": len(aujourd_hui), "programmees": len(prog), "pretes": len(pretes),
            "en_montage": len(fiches),
            # Règle du 15/12 : seules les vidéos qui s'ouvrent sur une question du pasteur comptent pour décider de
            # relancer la fabrication (les anciennes restent en réserve, publiées seulement s'il n'y a rien d'autre).
            "conformes": sum(1 for i in prog + pretes + fiches if i.get("ouvre_question")),
            # Réserve (15/12) : toujours aujourd'hui + 2 JOURS d'avance. Si le cerveau ralentit un jour, les
            # publications continuent sur la réserve pendant qu'il rattrape.
            "besoin": len(aujourd_hui) + 2 * len(etat.config()["creneaux"])}


def reparer(en_cours, st, memo):
    """Relance la production s'il manque des vidéos et que rien n'en fabrique."""
    import publication
    # 30/12 : nouvelle DA (1 vidéo MARA/jour faite par montage_mara.yml) : l'ancienne fabrication est désactivée
    if not etat.config().get("ancienne_fabrication"):
        return None
    if etat.config().get("pause") or any(t["fichier"] == "production.yml" for t in en_cours):
        return None
    dispo = st["programmees"] + st["pretes"] + st["en_montage"]  # 15/12 soir : toutes les vidéos comptent
    if dispo >= st["besoin"]:
        return None
    now = etat.maintenant()
    jour = now.date().isoformat()
    rep = memo.setdefault("reparations", {})
    if rep.get("jour") != jour:
        rep.clear(); rep["jour"] = jour; rep["nombre"] = 0
    derniere = rep.get("derniere")
    if derniere and now - datetime.fromisoformat(derniere) < timedelta(minutes=40):
        return None
    if rep["nombre"] >= 10:
        return None
    publication.lancer_workflow("production.yml")
    rep["nombre"] += 1
    rep["derniere"] = now.isoformat(timespec="seconds")
    msg = (f"Réparation automatique : {dispo} vidéo(s) disponible(s) pour {st['besoin']} créneaux "
           f"(aujourd'hui + demain) → fabrication relancée")
    etat.journal(msg, "alerte" if st["programmees"] < st["creneaux_restants"] else "info")
    return msg


def prevenir(st, memo):
    """Te prévient TOUT DE SUITE sur le téléphone (15/12) — sans que tu aies à aller vérifier :
    - réserve basse (moins d'un jour d'avance) : une fois toutes les 6 h, avec ce que le système fait ;
    - réserve rétablie : une fois, quand tout est revenu à la normale ;
    - prochain créneau (dans moins de 3 h) sans aucune vidéo : une fois par créneau."""
    if not etat.config().get("ancienne_fabrication"):
        return  # 30/12 : nouvelle DA, les créneaux 09/12/15 h sont des cartes et des photos, pas des vidéos
    now = etat.maintenant()
    par_jour = max(1, len(etat.config()["creneaux"]))
    dispo = st["programmees"] + st["pretes"]
    avance = (dispo - st["creneaux_restants"]) / par_jour
    p = memo.setdefault("prevention", {})
    if dispo < st["creneaux_restants"] + par_jour:
        dernier = p.get("basse")
        if not dernier or now - datetime.fromisoformat(dernier) > timedelta(hours=6):
            p["basse"] = now.isoformat(timespec="seconds")
            etat.notifier_court("⚠️ Réserve de vidéos basse",
                                f"{dispo} vidéo(s) prête(s) pour {st['creneaux_restants']} créneau(x) aujourd'hui + "
                                f"{par_jour} demain ; {st['en_montage']} en montage. La fabrication est relancée "
                                "automatiquement ; je te préviens dès que la réserve est rétablie.")
            etat.journal(f"Réserve basse : {dispo} vidéo(s) prête(s), notification envoyée", "alerte")
    elif p.get("basse") and avance >= 1:
        p.pop("basse")
        etat.notifier_court("✅ Réserve rétablie", f"{dispo} vidéos prêtes ({avance:.1f} jour(s) d'avance).")
        etat.journal(f"Réserve rétablie : {dispo} vidéos prêtes")
    file = etat.lire("file.json", [])
    for c in etat.prochains_creneaux(0):
        if not timedelta(0) < c - now <= timedelta(hours=3):
            continue
        pris = any(i.get("creneau") == c.isoformat() and i.get("statut") in ("programmee", "publiee") for i in file)
        cle = c.isoformat()
        if not pris and st["pretes"] == 0 and p.get("creneau_vide") != cle:
            p["creneau_vide"] = cle
            etat.notifier_court("⚠️ Créneau sans vidéo", f"Aucune vidéo prête pour {c:%H:%M}. La fabrication "
                                "travaille ; si rien n'est prêt à temps, ce créneau sera simplement sauté.")
            etat.journal(f"Créneau {c:%H:%M} sans vidéo prête : notification envoyée", "alerte")


def tour(debut_veille=None, budget=None):
    if not (os.environ.get("CI") and os.environ.get("GITHUB_TOKEN")):
        return
    memo = etat.lire("orchestre.json", {})
    vus = set(memo.get("runs_vus", []))
    try:
        en_cours, finis = travaux_github()
    except Exception as e:
        en_cours, finis = [], []
        print("API GitHub indisponible :", e)
    premier = not vus
    for f in finis:
        if f["id"] in vus:
            continue
        vus.add(f["id"])
        if premier:
            continue  # premier passage : on mémorise sans renotifier l'historique
        if f["conclusion"] == "success":
            if f["fichier"] == "production.yml":
                st = stock()
                etat.notifier_court("🎬 Vidéos prêtes", f"Fabrication terminée : {st['programmees'] + st['pretes']} vidéo(s) "
                                    f"en stock pour les prochains créneaux.")
                etat.journal(f"Fabrication terminée avec succès ({st['programmees'] + st['pretes']} vidéo(s) en stock)")
        elif f["conclusion"] in ("failure", "cancelled", "timed_out"):
            etat.journal(f"{f['nom']} : arrêt anormal ({f['conclusion']}). Réparation automatique en cours.", "erreur")
    memo["runs_vus"] = sorted(vus)[-60:]
    st = stock()
    reparation = None
    try:
        reparation = reparer(en_cours, st, memo)
    except Exception as e:
        etat.journal(f"Réparation automatique impossible ({str(e)[:150]})", "erreur")
    try:
        prevenir(st, memo)
    except Exception as e:
        print("Prévention :", e)
    etat.ecrire("orchestre.json", memo)

    now = etat.maintenant()
    file = etat.lire("file.json", [])
    prochaine = min((i for i in file if i.get("statut") == "programmee" and i.get("creneau")),
                    key=lambda i: i["creneau"], default=None)
    direct = {
        "veille": etat.lire("veille.json", {}),
        "travaux": en_cours,
        "stock": st,
        "prochaine": {k: prochaine.get(k) for k in ("id", "titre", "creneau")} if prochaine else None,
        "derniere_reparation": memo.get("reparations", {}).get("derniere"),
    }
    ancien = etat.lire("en_direct.json", {})
    change = {k: v for k, v in ancien.items() if k != "maj"} != json.loads(json.dumps(direct))
    # Tout changement est écrit tout de suite (l'appli le voit en 15 s). Sans changement, un signe de vie toutes
    # les 5 min : chaque enregistrement relance une publication GitHub Pages (limite ~10/heure), une écriture par
    # minute les saturait. Les horloges de l'appli, elles, défilent à la seconde côté téléphone.
    vieux = not ancien.get("maj") or now - datetime.fromisoformat(ancien["maj"]) > timedelta(minutes=5)
    if change or vieux or reparation:
        direct["maj"] = now.isoformat(timespec="seconds")
        etat.ecrire("en_direct.json", direct)
        etat.enregistrer("Suivi en direct")
