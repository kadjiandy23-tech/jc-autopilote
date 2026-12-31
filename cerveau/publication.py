"""Agent publication — veille continue (tour chaque minute).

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
from datetime import datetime, timedelta

import requests

import etat


MAX_LEGENDE = 110  # demande du 15/12/2026 : texte de la légende ≤ 110 caractères (hashtags à part)


def couper(texte, maxi):
    """Raccourcit proprement : on garde les phrases entières qui tiennent ; sinon on coupe à la fin d'un mot."""
    import re
    texte = " ".join(texte.split())
    if len(texte) <= maxi:
        return texte
    garde = ""
    for phrase in re.findall(r"[^.!?…]+[.!?…]+\S*|[^.!?…]+$", texte):  # (l'emoji reste collé à sa phrase)
        if len((garde + " " + phrase.strip()).strip()) > maxi:
            break
        garde = (garde + " " + phrase.strip()).strip()
    if len(garde) >= maxi * 0.4:
        return garde
    return texte[:maxi - 1].rsplit(" ", 1)[0].rstrip(" ,;:-–") + "…"


def texte_legende(item, cfg):
    """Légende ≤ 110 caractères : le texte de la vidéo, puis l'appel à partager s'il tient encore."""
    texte = couper(item.get("legende", ""), MAX_LEGENDE)
    appel = cfg["legende"].get("appel_court") or cfg["legende"]["appel"]
    if len(texte) + 1 + len(appel) <= MAX_LEGENDE:
        texte = f"{texte} {appel}"
    return texte


def legende(item, cfg):
    return f"{texte_legende(item, cfg)} {item['hashtags']}".strip()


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
    # Règle du 15/12 : une vidéo qui s'ouvre sur une question PRONONCÉE par le pasteur passe toujours avant une
    # vidéo de réserve (ancienne, sans question). Une réserve déjà programmée cède sa place (plus de 30 min avant
    # l'heure) dès qu'une vidéo conforme est prête : on ne publie une réserve que s'il n'y a rien d'autre.
    conformes = [i for i in pretes if i.get("ouvre_question")]
    bientot = (etat.maintenant() + timedelta(minutes=30)).isoformat()
    for r in sorted((i for i in file if i["statut"] == "programmee" and not i.get("ouvre_question")
                     and (i.get("creneau") or "") > bientot), key=lambda i: i["creneau"]):
        if not conformes:
            break
        c = conformes.pop(0)
        c["creneau"] = r.pop("creneau")
        etat.changer_statut(c, "programmee")
        etat.changer_statut(r, "montee")
        pretes.remove(c)
        pretes.append(r)
        etat.journal(f"{c['id']} (ouvre sur une question du pasteur) remplace la réserve {r['id']} à {c['creneau'][11:16]}")
    pretes.sort(key=lambda i: (not i.get("ouvre_question"), -i["prevision"], i["id"]))
    plan = []
    for item, c in zip(pretes, libres):
        item["creneau"] = c.isoformat()
        etat.changer_statut(item, "programmee")
        plan.append(f"{c:%Hh%M} {item['id']} « {item['titre']} » (note {item['prevision']:+.2f})")
    if plan:
        etat.journal("Plan du jour : " + " · ".join(sorted(plan)))


def pour_instagram(item, cfg):
    """Test du 15/12 (Instagram ne diffuse presque pas nos Reels) : Instagram ne reçoit que N Reels par jour
    (config « instagram_par_jour »), les MIEUX NOTÉS du jour. Le dernier créneau du jour rattrape si aucun
    n'est encore parti. Facebook reçoit toujours tout."""
    if not cfg["plateformes"].get("instagram"):
        return False
    quota = cfg.get("instagram_par_jour")
    if not quota:
        return True
    jour = (item.get("creneau") or etat.maintenant().isoformat())[:10]
    file = etat.lire("file.json", [])
    deja = sum(1 for i in file if i.get("instagram") == "envoye" and (i.get("creneau") or "")[:10] == jour)
    if deja >= quota:
        return False
    restants = [i for i in file if i["statut"] == "programmee" and (i.get("creneau") or "")[:10] == jour
                and i.get("creneau", "") > item.get("creneau", "") and i["id"] != item["id"]]
    if len(restants) < quota - deja:
        return True  # il ne reste pas assez de créneaux après celui-ci : on l'envoie
    meilleure_apres = max((i.get("prevision", 0) for i in restants), default=-99)
    return item.get("prevision", 0) >= meilleure_apres


def envoyer_a_make(item, cfg):
    ig = pour_instagram(item, cfg)
    item["instagram"] = "envoye" if ig else "non (test 1/jour)"
    if item.get("envoye_le"):
        raise RuntimeError("déjà envoyée une fois : jamais de second envoi (doublon évité)")
    try:
        r = requests.post(etat.secret("MAKE_WEBHOOK_URL"), timeout=(15, 240), json={
            "id": item["id"], "titre": item["titre"], "video_url": item["video_url"],
            "legende": legende(item, cfg),
            "commentaire": item.get("commentaire") or f"Quelle phrase t'a le plus touché ? 🙏 {cfg['legende']['appel']}",
            "facebook": bool(cfg["plateformes"].get("facebook")), "instagram": ig,
        })
    except requests.exceptions.ReadTimeout:
        # 31/12/2026 : le 30/12, Make a publié le Reel mais répondu après 60 s ; pris pour un échec, il a été
        # renvoyé 2 fois (3 publications). Une réponse lente veut dire que Make a REÇU la vidéo : c'est un envoi.
        etat.journal(f"{item['id']} : Make a reçu la vidéo mais a répondu lentement — considérée comme envoyée (pas de renvoi)", "alerte")
        return
    if r.status_code >= 300:
        raise RuntimeError(f"Make a répondu {r.status_code} : {r.text[:200]}")


def synchroniser(message=None):
    """Enregistre l'état sur GitHub en FUSIONNANT avec les autres tâches (voir etat.enregistrer)."""
    return etat.enregistrer(message)


AGENDA = [("analyse.yml", "23:30")]  # 29/12/2026 : production d'extraits Sanogo arrêtée (nouvelle DA)  # heures UTC = Abidjan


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
    try:  # nouvelle DA (29/12/2026) : cartes, photo et vidéo MARA du plan du jour
        import jour
        if jour.publier(cfg):
            synchroniser("Grille du jour")
    except Exception as e:
        etat.journal(f"Grille du jour : erreur ({str(e)[:200]})", "erreur")
    file = etat.lire("file.json", [])
    avant = json.dumps(file, sort_keys=True)
    attribuer_creneaux(file, cfg)
    if json.dumps(file, sort_keys=True) != avant:
        etat.ecrire("file.json", file)
        synchroniser("Plan du jour")
    # Plan B des envois : une vidéo dont l'envoi a échoué est renvoyée jusqu'à 3 fois (toutes les 5 min), puis
    # reprogrammée au prochain créneau libre, avec notification.
    for item in file:
        if item["statut"] != "echec_publication":
            continue
        if item.get("envoye_le"):
            etat.changer_statut(item, "publiee"); etat.ecrire("file.json", file); continue
        essais = item.get("essais_envoi", 1)
        dernier = datetime.fromisoformat(item.get("statut_le") or item.get("creneau") or etat.maintenant().isoformat())
        if (etat.maintenant() - dernier).total_seconds() < 300:
            continue
        if essais >= 3:
            etat.changer_statut(item, "montee"); item.pop("creneau", None)
            etat.journal(f"{item['id']} : 3 envois à Make échoués, vidéo reprogrammée au prochain créneau. Vérifie Make (connexion Facebook ?)", "erreur")
        else:
            try:
                envoyer_a_make(item, cfg)
                etat.changer_statut(item, "publiee")
                item["envoye_le"] = etat.maintenant().isoformat(timespec="seconds")
                etat.journal(f"{item['id']} « {item['titre']} » envoyé à Make au {essais + 1}e essai")
            except Exception as e:
                item["essais_envoi"] = essais + 1
                etat.changer_statut(item, "echec_publication")
                etat.journal(f"{item['id']} : nouvel échec d'envoi à Make ({str(e)[:150]})", "alerte")
        etat.ecrire("file.json", file)
        synchroniser(f"Renvoi {item['id']}")
    for item in sorted((i for i in file if i["statut"] == "programmee" and i.get("creneau")),
                       key=lambda i: i["creneau"]):
        now = etat.maintenant()
        if datetime.fromisoformat(item["creneau"]) > now:
            break
        retard = (now - datetime.fromisoformat(item["creneau"])).total_seconds()
        if retard > 90 * 60:
            etat.changer_statut(item, "montee")  # créneau manqué : la vidéo est reprogrammée au prochain créneau libre
            item.pop("creneau", None)
            etat.journal(f"{item['id']} : créneau manqué, reprogrammé", "alerte")
        else:
            try:
                envoyer_a_make(item, cfg)
                etat.changer_statut(item, "publiee")
                item["envoye_le"] = now.isoformat(timespec="seconds")
                etat.journal(f"{item['id']} « {item['titre']} » envoyé à Make pour publication Facebook" + (" + Instagram" if item.get("instagram") == "envoye" else " (Instagram : test 1 Reel/jour)"))
            except Exception as e:
                etat.changer_statut(item, "echec_publication")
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
    """Veille active : CHAQUE MINUTE, surveille tout (surveillance.py : travaux en cours, stock, pannes → réparation)
    et met à jour la page d'accueil de l'appli ; publie pile à l'heure de chaque créneau ; lance l'analyse et la
    production à leur heure. Dure RESTER_MIN minutes puis se relance (RELANCER=1). Une erreur dans un tour ne
    l'arrête jamais : elle est notée, et le tour suivant reprend."""
    import surveillance
    budget = float(os.environ.get("RESTER_MIN") or 40) * 60
    debut = time.time()
    try:
        if os.environ.get("RELANCER"):
            from datetime import timedelta
            maintenant = etat.maintenant()
            etat.ecrire("veille.json", {"debut": maintenant.isoformat(timespec="seconds"),
                                        "fin_prevue": (maintenant + timedelta(seconds=budget)).isoformat(timespec="seconds")})
            synchroniser("Veille démarrée")
        n = 0
        while True:
            try:
                synchroniser()
                orchestrer()
                if os.environ.get("VAPID_PRIVATE") and n % 5 == 0:
                    try:
                        import push
                        if push.recuperer_abonnes():
                            synchroniser("Abonnés aux notifications")
                    except Exception as e:
                        print("Abonnés aux notifications :", e)
                cfg = etat.config()
                if not cfg.get("pause"):
                    publier_dus(cfg)
                surveillance.tour(debut_veille=debut, budget=budget)
                try:  # 31/12 : état de préparation de la journée + relance de la fabrication dès 1 h
                    import preparation
                    if preparation.mettre_a_jour(lancer_workflow if os.environ.get("CI") and os.environ.get("GITHUB_TOKEN") else None):
                        synchroniser("Préparation de la journée")
                except Exception as e:
                    etat.journal(f"Préparation : erreur ({str(e)[:150]})", "alerte")
            except Exception as e:
                etat.journal(f"Veille : erreur pendant un tour, reprise dans 1 min ({str(e)[:200]})", "alerte")
            n += 1
            reste = budget - (time.time() - debut)
            if reste < 60:
                break
            pause = 60
            p = prochain_creneau()
            if p is not None and not etat.config().get("pause"):
                pause = min(pause, max(3, (p - etat.maintenant()).total_seconds() + 2))
            time.sleep(min(pause, reste - 30))
    finally:
        if os.environ.get("RELANCER") and os.environ.get("GITHUB_TOKEN"):
            for essai in range(3):
                try:
                    lancer_workflow("publication.yml")
                    break
                except Exception as e:
                    etat.journal(f"Relance de la veille impossible ({e})", "erreur")
                    time.sleep(20)
            synchroniser("Fin de veille")


if __name__ == "__main__":
    main()
