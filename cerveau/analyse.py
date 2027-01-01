"""Agent analyse (1×/jour, 23 h 30) : l'analyste de données.

1. Récupère les statistiques réelles des Reels publiés (sources possibles, toutes facultatives) :
   - le canal Make « statistiques » (secret MAKE_STATS_URL) : renvoie les chiffres Facebook/Instagram ;
   - donnees/stats_manuelles.json : chiffres relevés par Claude dans Meta Business Suite quand le PC est allumé.
2. Calcule le score de chaque Reel 48 h après publication (STRATEGIE.md §1), le compare à la médiane des 14
   derniers jours, et nourrit le moteur d'expériences (ce qui gagne est rejoué, ce qui perd est écarté).
3. Repère les gagnants (> 3× la médiane) : le cerveau éditorial en refera sur le même thème.
4. Écrit les leçons du jour (lecons.json) et, le dimanche, le rapport hebdomadaire (rapports.json).
"""
import json
import math
import statistics
from datetime import datetime, timedelta

import requests

import etat
import experiences
import llm


def score(s):
    vues = s.get("vues") or 0
    retention = min(1.0, s.get("retention") or 0)
    # Pondération « algorithme » (donnees/ALGORITHME.md) : rétention et partages d'abord, les vues seules comptent peu.
    return (vues * (1 + 4 * retention) + 30 * (s.get("partages") or 0) + 50 * (s.get("abonnes") or 0)
            + 5 * (s.get("commentaires") or 0) + (s.get("reactions") or 0))


def collecter(publies):
    """Renvoie {id_reel: {vues, retention, partages, abonnes, commentaires, reactions}} (chiffres FB + IG)."""
    stats = {}
    url = etat.secret_facultatif("MAKE_STATS_URL")
    if url and publies:
        try:
            r = requests.post(url, timeout=120, json={"reels": [
                {"id": i["id"], "legende": i["legende"][:60], "fb_video_id": i.get("fb_video_id", ""),
                 "ig_media_id": i.get("ig_media_id", "")} for i in publies]})
            r.raise_for_status()
            stats.update(r.json() if r.text.strip().startswith("{") else {})
        except Exception as e:
            etat.journal(f"Statistiques Make illisibles : {str(e)[:200]}", "alerte")
    # Chiffres Metricool déposés chaque soir par la tâche cloud (donnees/stats_metricool.json) :
    # [{"plateforme": "facebook"|"instagram", "date": "...", "texte": "légende publiée", "vues": n,
    #   "temps_moyen": secondes, "partages": n, "commentaires": n, "reactions": n}]
    def cle(t):
        # Les 35 premiers caractères suffisent : la légende publiée = légende (+ appel) + hashtags.
        return " ".join((t or "").lower().replace("…", "").split())[:35]
    lignes = etat.lire("stats_metricool.json", [])

    def meme_moment(item, l):
        # Secours si la légende a été retouchée : même plateforme, publié à moins de 20 min d'écart.
        try:
            d = datetime.strptime(str(l.get("date"))[:12], "%Y%m%d%H%M").replace(tzinfo=etat.maintenant().tzinfo)
            return abs((d - datetime.fromisoformat(item["envoye_le"])).total_seconds()) < 1200
        except Exception:
            return False

    for item in publies:
        k = cle(item["legende"])
        trouves = [l for l in lignes if k and cle(l.get("texte")) == k]
        if not trouves:
            trouves = [l for l in lignes if l.get("plateforme") == "facebook" and meme_moment(item, l)][:1]
        for l in trouves:
            if True:
                s = stats.setdefault(item["id"], {"vues": 0, "partages": 0, "commentaires": 0, "reactions": 0})
                for champ in ("vues", "partages", "commentaires", "reactions", "abonnes"):
                    s[champ] = (s.get(champ) or 0) + (l.get(champ) or 0)
                if l.get("plateforme") == "facebook" and l.get("temps_moyen") and item.get("duree"):
                    s["retention"] = l["temps_moyen"] / item["duree"]
    for ident, s in etat.lire("stats_manuelles.json", {}).items():
        stats.setdefault(ident, {}).update(s)
    return stats


def main():
    file = etat.lire("file.json", [])
    hist = etat.lire("stats.json", {"reels": {}, "abonnes": []})
    now = etat.maintenant()
    publies = [i for i in file if i["statut"] == "publiee" and i.get("envoye_le")
               and now - datetime.fromisoformat(i["envoye_le"]) < timedelta(days=15)]
    nouvelles = collecter(publies)

    for item in publies:
        s = nouvelles.get(item["id"])
        if not s:
            continue
        h = hist["reels"].setdefault(item["id"], {"titre": item["titre"], "legende": item["legende"],
                                                  "etiquettes": item.get("etiquettes", {}),
                                                  "creneau": item.get("creneau"), "envoye_le": item["envoye_le"]})
        h["stats"] = s
        h["score"] = round(score(s))
        h["mesure_le"] = now.isoformat(timespec="minutes")

    # Apprentissage : chaque Reel compte une seule fois, à 48 h ou plus.
    recents = [h["score"] for h in hist["reels"].values() if h.get("score") is not None
               and now - datetime.fromisoformat(h["envoye_le"]) < timedelta(days=14)]
    mediane = statistics.median(recents) if recents else 0
    gagnants = []
    for ident, h in hist["reels"].items():
        if h.get("score") is None:
            continue
        age = now - datetime.fromisoformat(h["envoye_le"])
        if mediane > 0 and not h.get("appris") and age >= timedelta(hours=48):
            rel = math.log((h["score"] + 1) / (mediane + 1))
            experiences.enregistrer(h.get("etiquettes"), rel)
            h["appris"] = True
            h["score_relatif"] = round(rel, 2)
        if mediane > 0 and h["score"] > 3 * mediane and age < timedelta(days=7):
            gagnants.append({"id": ident, "titre": h["titre"], "theme": h.get("etiquettes", {}).get("theme"),
                             "score": h["score"]})
    etat.ecrire("stats.json", hist)

    classes = sorted((h for h in hist["reels"].values() if h.get("score") is not None),
                     key=lambda h: h["score"], reverse=True)
    lecons = {"date": now.date().isoformat(), "mediane_14j": round(mediane),
              "gagnants": gagnants, "experiences": experiences.tableau(),
              "meilleurs": [{"titre": h["titre"], "legende": h["legende"], "score": h["score"],
                             "etiquettes": h.get("etiquettes")} for h in classes[:5]],
              "moins_bons": [{"titre": h["titre"], "legende": h["legende"], "score": h["score"],
                              "etiquettes": h.get("etiquettes")} for h in classes[-5:]]}
    if classes:
        try:
            lecons["conseils"] = llm.demander_json(
                "Tu es l'équipe stratégique de la Page Facebook chrétienne « Jeune Chrétien » : directeur de stratégie "
                "digitale, data scientist des réseaux sociaux, analyste des algorithmes de recommandation, expert en "
                "viralité, en psychologie de l'attention et en storytelling, growth hacker. Tu es concret, chiffré, "
                "exigeant, et tu ne promets jamais la viralité.",
                f"Données réelles : {json.dumps(lecons, ensure_ascii=False)[:6000]}\n"
                f"Erreurs récentes de fabrication : {json.dumps(__import__('selection').erreurs_recentes(), ensure_ascii=False)}\n"
                "Réponds à : que nous apprennent les dernières performances ? quels sujets touchent le plus ? quels angles "
                "et quelles accroches retiennent dès la 1re seconde ? qu'est-ce qui fait partager et s'abonner ? que "
                "faut-il améliorer pour la prochaine publication ? Donne 5 conseils précis et applicables pour les "
                "prochains extraits (thèmes, angles, accroches, durées, légendes), chacun appuyé sur un chiffre ou un "
                "constat, sous la forme {\"conseils\": [\"...\"]}."
            ).get("conseils", [])
        except Exception as err:
            etat.journal(f"Analyse IA indisponible : {err}", "alerte")
    etat.ecrire("lecons.json", lecons)
    etat.journal(f"Analyse du jour : {len(nouvelles)} Reels mesurés, médiane {round(mediane)}, "
                 f"{len(gagnants)} gagnant(s)")
    if now.weekday() == 6:
        rapport_hebdo(hist, lecons, file)
    try:  # la tâche cloud l'a déjà lancée à 23 h ; on la refait ici au cas où (aucune donnée inventée)
        __import__("concurrence").main()
    except Exception as err:
        etat.journal(f"Veille concurrentielle indisponible : {str(err)[:200]}", "alerte")
    quotas_du_mois(file)
    alertes_du_jour(file)


def quotas_du_mois(file):
    """Chaque soir : vérifie que les quotas gratuits tiennent JUSQU'AU RENOUVELLEMENT (rien ne doit s'arrêter
    en cours de mois). Make : 1 000 crédits/mois (cycle du 14), ~5 crédits par Reel FB+IG, ~3 pour FB seul.
    Metricool : 20 posts/mois (géré par la tâche du matin, au prorata des jours). Si la projection dépasse,
    la cadence est réduite AUTOMATIQUEMENT (moins de créneaux) et l'utilisateur est prévenu."""
    import calendar
    cfg = etat.config()
    q = cfg.get("quotas", {})
    now = etat.maintenant()
    jour_cycle = q.get("make_jour_renouvellement", 14)
    debut = now.replace(day=jour_cycle, hour=0, minute=0, second=0, microsecond=0)
    if now.day < jour_cycle:
        mois_prec = (now.replace(day=1) - timedelta(days=1))
        debut = debut.replace(year=mois_prec.year, month=mois_prec.month)
    fin = (debut + timedelta(days=32)).replace(day=jour_cycle)
    envoyes = [i for i in file if i.get("envoye_le") and i["envoye_le"] >= debut.isoformat()]
    utilises = sum(q.get("make_credits_fb_ig", 5) if i.get("instagram", "envoye") == "envoye"
                   else q.get("make_credits_fb", 3) for i in envoyes)
    jours_restants = max(1, (fin - now).days)
    par_jour = (q.get("make_credits_fb_ig", 5) * min(len(cfg["creneaux"]), cfg.get("instagram_par_jour") or 99)
                + q.get("make_credits_fb", 3) * max(0, len(cfg["creneaux"]) - (cfg.get("instagram_par_jour") or 99)))
    projection = utilises + par_jour * jours_restants
    limite = q.get("make_credits_mois", 1000) * 0.92  # marge de sécurité de 8 %
    msg = (f"Quotas du mois : Make ≈ {utilises} crédits utilisés, projection {projection}/"
           f"{q.get('make_credits_mois', 1000)} au {fin:%d/%m} ({len(cfg['creneaux'])} Reels/jour)")
    if projection > limite and len(cfg["creneaux"]) > 2:
        # On ralentit plutôt que de tomber en panne : on retire le créneau le moins bon.
        ordre = cfg.get("ordre_creneaux", cfg["creneaux"])
        pire = ordre[-1] if ordre[-1] in cfg["creneaux"] else cfg["creneaux"][-1]
        cfg["creneaux"] = [c for c in cfg["creneaux"] if c != pire]
        etat.ecrire("config.json", cfg)
        etat.journal(msg + f" → dépassement prévu : créneau {pire} retiré pour tenir jusqu'au {fin:%d/%m}", "alerte")
        etat.notifier_court("⚖️ Quota Make", f"Pour ne pas tomber en panne avant le {fin:%d/%m}, je passe à "
                            f"{len(cfg['creneaux'])} Reels par jour.")
    else:
        etat.journal(msg + " : OK")


def alertes_du_jour(file):
    """Chaque soir : si quelque chose a bloqué dans les dernières 24 h, l'utilisateur est prévenu (une seule
    notification par jour, et seulement s'il y a un vrai problème)."""
    now = etat.maintenant()
    j = etat.lire("journal.json", [])
    graves = [x for x in j if x.get("niveau") in ("erreur", "alerte")
              and now - datetime.fromisoformat(x["t"]) < timedelta(hours=24)]
    demain = (now + timedelta(days=1)).date()
    # Nouvelle DA : on compare au plan réel de demain (donnees/preparation.json), pas à l'ancien « 4 Reels/jour ».
    jour = etat.lire("preparation.json", {}).get("jours", {}).get(demain.isoformat()) or {}
    manquent = [p for p in jour.get("publications", []) if p.get("etat") != "prete"]
    if not jour.get("plan"):
        graves.append({"t": now.isoformat(), "message": f"Aucun plan de publications pour demain ({demain:%d/%m})."})
    elif manquent:
        graves.append({"t": now.isoformat(), "message": f"Demain ({demain:%d/%m}) : {len(manquent)} publication(s) "
                       "pas encore prête(s) (" + ", ".join(f"{p['heure']} {p.get('detail', '')}" for p in manquent) +
                       "). La fabrication continue seule."})
    stats = etat.lire("stats.json", {"reels": {}}).get("reels", {})
    for i in file:
        if i.get("statut") == "publiee" and i.get("envoye_le"):
            age = now - datetime.fromisoformat(i["envoye_le"])
            if timedelta(hours=26) < age < timedelta(hours=74) and not (stats.get(i["id"], {}).get("stats") or {}).get("vues"):
                etat.journal(f"« {i['titre']} » envoyée il y a {age.days * 24 + age.seconds // 3600} h mais introuvable "
                             "sur Facebook. Ouvre Make et reconnecte Facebook (Connexions › Reauthorize), puis préviens-moi.",
                             "alerte")
    if etat.config().get("pause"):
        graves.append({"t": now.isoformat(), "message": "La publication est en PAUSE : rien ne sort."})
    if not graves:
        return
    lignes = ["Voici ce qui a coincé ces dernières 24 h (le système continue de travailler seul) :", ""]
    vus = set()
    for x in graves[-15:]:
        m = x["message"][:220]
        if m not in vus:
            vus.add(m)
            lignes.append(f"- {x['t'][11:16]} — {m}")
    lignes += ["", "Détails dans l'application JC Pilote, onglet Alertes : "
               "https://kadjiandy23-tech.github.io/jc-autopilote/"]
    etat.notifier(f"⚠️ Problèmes du {now:%d/%m}", "\n".join(lignes))


def rapport_hebdo(hist, lecons, file):
    now = etat.maintenant()
    semaine = [h for h in hist["reels"].values()
               if now - datetime.fromisoformat(h["envoye_le"]) < timedelta(days=7)]
    publies = [i for i in file if i.get("envoye_le")
               and now - datetime.fromisoformat(i["envoye_le"]) < timedelta(days=7)]
    rapports = etat.lire("rapports.json", [])
    rapports.append({
        "semaine_du": (now - timedelta(days=6)).date().isoformat(), "au": now.date().isoformat(),
        "reels_publies": len(publies),
        "vues_totales": sum((h.get("stats") or {}).get("vues") or 0 for h in semaine),
        "meilleurs": lecons.get("meilleurs", [])[:3], "gagnants": lecons.get("gagnants", []),
        "experiences": lecons.get("experiences"), "decisions": lecons.get("conseils", []),
    })
    etat.ecrire("rapports.json", rapports[-60:])
    r = rapports[-1]
    lignes = [f"**Rapport de la semaine du {r['semaine_du']} au {r['au']}**", "",
              f"- Reels publiés : **{r['reels_publies']}**", f"- Vues totales mesurées : **{r['vues_totales']}**", "",
              "**Meilleures vidéos :**"]
    lignes += [f"- {m.get('titre')} (score {m.get('score')})" for m in r["meilleurs"]] or ["- pas encore de mesure"]
    lignes += ["", "**Décisions pour la semaine prochaine :**"]
    lignes += [f"- {c}" for c in r["decisions"]] or ["- continuer les tests en cours"]
    etat.notifier(f"📊 Rapport de la semaine ({r['au']})", "\n".join(lignes))
    etat.journal("Rapport hebdomadaire écrit et envoyé")


if __name__ == "__main__":
    main()
