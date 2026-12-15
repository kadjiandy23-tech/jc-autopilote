"""Agent publication — tourne toutes les heures.

1. Attribue chaque vidéo montée (statut « montee ») au prochain créneau libre (config : 08/10/12/14 h, heure d'Abidjan).
2. Lancé 25 et 10 min avant chaque heure : si un créneau tombe dans les 40 prochaines minutes, le script ATTEND
   l'heure exacte puis envoie (au plus 90 min de retard sinon la vidéo est reprogrammée) ; il envoie la vidéo au scénario Make
   « jc-autopilote publication » (secret MAKE_WEBHOOK_URL), qui publie le Reel sur la Page Facebook puis sur
   Instagram, et poste le premier commentaire de la Page sous chaque vidéo avec les comptes connectés dans Make. Aucune clé Meta n'est nécessaire ici.
Une vidéo n'est envoyée qu'une seule fois ; toute erreur est notée dans le journal.
"""
import os
import time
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
    run = lambda *c: subprocess.run(c, capture_output=True, text=True)
    run("git", "add", "donnees", "contenus")
    if message:
        run("git", "commit", "-m", message)
    for _ in range(3):
        run("git", "pull", "--rebase", "-X", "theirs")
        if run("git", "push").returncode == 0 or not message:
            break


def main():
    cfg = etat.config()
    if cfg.get("pause"):
        print("Pause activée : aucune publication.")
        return
    # Durée pendant laquelle ce passage peut rester à attendre les créneaux suivants (un déclencheur du matin
    # couvre 08 h, 10 h et 12 h ; celui de midi couvre 14 h). Par défaut 40 min.
    budget = float(os.environ.get("RESTER_MIN") or 40) * 60
    debut = time.time()
    synchroniser()
    file = etat.lire("file.json", [])
    attribuer_creneaux(file, cfg)
    etat.ecrire("file.json", file)  # créneaux attribués enregistrés avant l'attente
    synchroniser("Plan du jour")
    while True:
        file = etat.lire("file.json", [])
        a_venir = sorted((i for i in file if i["statut"] == "programmee" and i.get("creneau")),
                         key=lambda i: i["creneau"])
        if not a_venir:
            break
        item = a_venir[0]
        attente = (datetime.fromisoformat(item["creneau"]) - etat.maintenant()).total_seconds()
        if attente > 40 * 60 and time.time() - debut + attente > budget:
            break  # créneau trop lointain pour ce passage : un prochain s'en chargera
        if attente > 0:
            print(f"{item['id']} : attente de {attente / 60:.1f} min jusqu'à {item['creneau']}", flush=True)
            time.sleep(attente + 5)
        synchroniser()  # relire l'état le plus récent avant d'agir
        file = etat.lire("file.json", [])
        item = next((i for i in file if i["id"] == item["id"]), None)
        if not item or item["statut"] != "programmee":
            continue
        now = etat.maintenant()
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


if __name__ == "__main__":
    main()
