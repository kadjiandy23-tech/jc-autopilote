"""Agent publication — tourne toutes les heures.

1. Attribue chaque vidéo montée (statut « montee ») au prochain créneau libre (config : 08/10/12/14 h, heure d'Abidjan).
2. Lancé 25 et 10 min avant chaque heure : si un créneau tombe dans les 40 prochaines minutes, le script ATTEND
   l'heure exacte puis envoie (au plus 90 min de retard sinon la vidéo est reprogrammée) ; il envoie la vidéo au scénario Make
   « jc-autopilote publication » (secret MAKE_WEBHOOK_URL), qui publie le Reel sur la Page Facebook puis sur
   Instagram, et poste le premier commentaire de la Page sous chaque vidéo avec les comptes connectés dans Make. Aucune clé Meta n'est nécessaire ici.
Une vidéo n'est envoyée qu'une seule fois ; toute erreur est notée dans le journal.
"""
import json
import os
import time
from pathlib import Path
from datetime import datetime

import requests

import etat


def legende(item, cfg):
    return f"{item['legende']} {cfg['legende']['appel']} {item['hashtags']}".strip()


def prevision(item):
    """Note de prévision d'une vidéo : ce que les leçons des jours précédents disent de ses choix (thème, type
    d'accroche, durée, légende, format), plus le succès de la vidéo source chez Sanogo."""
    import math
    import experiences
    import sources
    opts = experiences.charger()["options"]
    note = 0.0
    for var, val in (item.get("etiquettes") or {}).items():
        scores = opts.get(var, {}).get(val) or []
        if scores:
            note += sum(scores) / len(scores)
    gagnants = {g.get("theme") for g in etat.lire("lecons.json", {}).get("gagnants", [])}
    if (item.get("etiquettes") or {}).get("theme") in gagnants:
        note += 0.5  # thème d'un Reel qui a fait plus de 3 fois la médiane
    note += 0.1 * math.log1p(sources.score_succes(item.get("source_id", "")))
    return round(note, 3)


def attribuer_creneaux(file, cfg):
    """Plan du jour (fait au premier passage après minuit, juste après l'analyse de 23 h 30 et la production) :
    seuls les créneaux d'AUJOURD'HUI sont attribués, et les vidéos les mieux notées par les leçons d'hier vont
    aux meilleures heures (config « ordre_creneaux », d'après nos vrais chiffres : 08 h puis 12 h)."""
    pris = {i["creneau"] for i in file if i.get("creneau")}
    ordre = cfg.get("ordre_creneaux", cfg["creneaux"])
    libres = sorted((c for c in etat.prochains_creneaux(0) if c.isoformat() not in pris),
                    key=lambda c: ordre.index(f"{c:%H:%M}") if f"{c:%H:%M}" in ordre else 99)
    pretes = [i for i in file if i["statut"] == "montee" and not i.get("creneau")]
    for i in pretes:
        i["prevision"] = prevision(i)
    pretes.sort(key=lambda i: (-i["prevision"], i["id"]))
    plan = []
    for item, c in zip(pretes, libres):
        item["creneau"] = c.isoformat()
        item["statut"] = "programmee"
        plan.append(f"{c:%Hh%M} {item['id']} « {item['titre']} » (note {item['prevision']:+.2f})")
    if plan:
        etat.journal("Plan du jour : " + " · ".join(sorted(plan)))


def envoyer_a_make(item, cfg):
    r = requests.post(etat.secret("MAKE_WEBHOOK_URL"), timeout=60, json={
        "id": item["id"], "titre": item["titre"], "video_url": item["video_url"],
        "legende": legende(item, cfg),
        "commentaire": item.get("commentaire") or f"Quelle phrase t'a le plus touché ? 🙏 {cfg['legende']['appel']}",
        "facebook": bool(cfg["plateformes"].get("facebook")), "instagram": bool(cfg["plateformes"].get("instagram")),
    })
    if r.status_code >= 300:
        raise RuntimeError(f"Make a répondu {r.status_code} : {r.text[:200]}")


def synchroniser(message=None):
    """Sur GitHub : enregistre l'état tout de suite (notification et appli à jour sans attendre la fin) et récupère
    les changements des autres tâches (production…) pour ne jamais écraser leurs vidéos avec une copie ancienne."""
    if not os.environ.get("CI"):
        return
    import subprocess
    racine = Path(__file__).resolve().parent.parent  # le script tourne depuis cerveau/ : Git doit partir de la racine
    run = lambda *c: subprocess.run(c, capture_output=True, text=True, cwd=racine)
    if not run("git", "config", "user.email").stdout.strip():
        run("git", "config", "user.name", "jc-autopilote")
        run("git", "config", "user.email", "jc-autopilote@users.noreply.github.com")
    run("git", "add", "donnees", "contenus")
    if message:
        run("git", "commit", "-m", message)
    for _ in range(3):
        run("git", "pull", "--rebase", "-X", "theirs")
        r = run("git", "push")
        if r.returncode == 0 or not message:
            break
        print("Enregistrement GitHub refusé :", r.stderr[-300:], flush=True)


AGENDA = [("analyse.yml", "23:30"), ("production.yml", "00:05"), ("production.yml", "13:30")]  # heures UTC = Abidjan


def lancer_workflow(fichier):
    """Lance un workflow du dépôt. Avec le jeton GitHub de la tâche, seul ce type de lancement (« dispatch ») est
    autorisé à démarrer un autre workflow : c'est ce qui rend le système autonome sans le planificateur de GitHub."""
    depot = os.environ.get("GITHUB_REPOSITORY", "kadjiandy23-tech/jc-autopilote")
    r = requests.post(f"https://api.github.com/repos/{depot}/actions/workflows/{fichier}/dispatches", timeout=30,
                      headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                               "Accept": "application/vnd.github+json"}, json={"ref": "main"})
    if r.status_code >= 300:
        raise RuntimeError(f"{r.status_code} {r.text[:200]}")


def orchestrer():
    """Chef d'orchestre : lance l'analyse (23 h 30) et la production (00 h 05, 13 h 30) une fois par jour."""
    if not (os.environ.get("CI") and os.environ.get("GITHUB_TOKEN")):
        return
    from datetime import timedelta
    now = etat.maintenant()
    fait = etat.lire("orchestre.json", {})
    for fichier, heure in AGENDA:
        h, m = map(int, heure.split(":"))
        moment = now.replace(hour=h, minute=m, second=0, microsecond=0)
        cle = f"{fichier} {heure}"
        if moment <= now < moment + timedelta(hours=3) and fait.get(cle) != now.date().isoformat():
            try:
                lancer_workflow(fichier)
                fait[cle] = now.date().isoformat()
                etat.ecrire("orchestre.json", fait)
                etat.journal(f"Chef d'orchestre : {fichier} lancé ({heure})")
                synchroniser(f"Orchestre {cle}")
            except Exception as e:
                etat.journal(f"Chef d'orchestre : impossible de lancer {fichier} ({e})", "erreur")


def publier_dus(cfg):
    """Attribue les créneaux du jour aux vidéos prêtes, puis envoie à Make celles dont l'heure est arrivée."""
    file = etat.lire("file.json", [])
    avant = json.dumps(file, sort_keys=True)
    attribuer_creneaux(file, cfg)
    if json.dumps(file, sort_keys=True) != avant:
        etat.ecrire("file.json", file)
        synchroniser("Plan du jour")
    for item in sorted((i for i in file if i["statut"] == "programmee" and i.get("creneau")),
                       key=lambda i: i["creneau"]):
        now = etat.maintenant()
        if datetime.fromisoformat(item["creneau"]) > now:
            break
        retard = (now - datetime.fromisoformat(item["creneau"])).total_seconds()
        if retard > 90 * 60:
            item["statut"] = "montee"  # créneau manqué : la vidéo est reprogrammée au prochain créneau libre
            item.pop("creneau", None)
            etat.journal(f"{item['id']} : créneau manqué, reprogrammé", "alerte")
        else:
            try:
                envoyer_a_make(item, cfg)
                item["statut"] = "publiee"
                item["envoye_le"] = now.isoformat(timespec="seconds")
                etat.journal(f"{item['id']} « {item['titre']} » envoyé à Make pour publication Facebook + Instagram")
            except Exception as e:
                item["statut"] = "echec_publication"
                item["erreur_publication"] = str(e)[:300]
                etat.journal(f"{item['id']} : envoi à Make impossible ({e})", "erreur")
        etat.ecrire("file.json", file)
        try:
            import partage
            partage.main()  # kit de partage + notification tout de suite
        except Exception as e:
            etat.journal(f"Notification de partage impossible ({e})", "alerte")
        synchroniser(f"Publication {item['id']}")
        file = etat.lire("file.json", [])


def prochain_creneau():
    file = etat.lire("file.json", [])
    heures = [datetime.fromisoformat(i["creneau"]) for i in file if i["statut"] == "programmee" and i.get("creneau")]
    return min(heures) if heures else None


def main():
    """Veille active : toutes les ~5 min (et pile à l'heure de chaque créneau), publie ce qui est dû et lance
    l'analyse / la production à leur heure. Dure RESTER_MIN minutes ; avec RELANCER=1, relance un passage identique
    à la fin → le système tourne en continu, même si le planificateur de GitHub ne déclenche rien."""
    budget = float(os.environ.get("RESTER_MIN") or 40) * 60
    debut = time.time()
    if os.environ.get("RELANCER"):
        # Signal de vie : la tâche cloud du matin relance la veille si « fin_prevue » est dépassée.
        from datetime import timedelta
        maintenant = etat.maintenant()
        etat.ecrire("veille.json", {"debut": maintenant.isoformat(timespec="seconds"),
                                    "fin_prevue": (maintenant + timedelta(seconds=budget)).isoformat(timespec="seconds")})
        synchroniser("Veille démarrée")
    while True:
        synchroniser()
        orchestrer()
        if os.environ.get("VAPID_PRIVATE"):
            try:
                import push
                push.recuperer_abonnes()
                synchroniser("Abonnés aux notifications")
            except Exception as e:
                print("Abonnés aux notifications :", e)
        cfg = etat.config()
        if not cfg.get("pause"):
            publier_dus(cfg)
        reste = budget - (time.time() - debut)
        if reste < 60:
            break
        pause = 300
        p = prochain_creneau()
        if p is not None and not cfg.get("pause"):
            pause = min(pause, max(5, (p - etat.maintenant()).total_seconds() + 3))
        time.sleep(min(pause, reste - 30))
    if os.environ.get("RELANCER") and os.environ.get("GITHUB_TOKEN"):
        try:
            lancer_workflow("publication.yml")
        except Exception as e:
            etat.journal(f"Relance de la veille impossible ({e})", "erreur")
            synchroniser("Relance impossible")


if __name__ == "__main__":
    main()
