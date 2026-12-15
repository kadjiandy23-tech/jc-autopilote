"""Veille concurrentielle (Mission 2, 15/12/2026).

Données UNIQUEMENT publiques ou autorisées, déposées chaque soir par la tâche cloud Metricool :
  - donnees/concurrents.json            : la liste des pages suivies (ajout/retrait par l'admin) + instantanés quotidiens
  - donnees/concurrents_publications.json : leurs publications des 30 derniers jours (réactions, commentaires, partages)
Limites assumées (jamais simulées) : Metricool ne donne PAS les vues des vidéos des concurrents, ni la rétention ;
TikTok et YouTube concurrents : indisponibles. Tout ce qui manque est écrit « indisponible ».

Ce module :
  1. mesure chaque publication PAR RAPPORT à l'habitude de son propre compte (un post à 4 000 réactions est faible
     pour une page à 3,7 M d'abonnés et énorme pour une page à 87 k) ;
  2. sépare les FAITS (chiffres mesurés) des HYPOTHÈSES (pourquoi ça a marché, avec un niveau de confiance) ;
  3. repère des opportunités pour Jeune Chrétien SANS JAMAIS copier (sujet/angle, pas le texte ni la vidéo) ;
  4. écrit donnees/veille_concurrence.json, lu par le cerveau (selection.py) et l'appli (onglet Concurrence).
"""
import json
import re
import statistics
from collections import defaultdict
from datetime import datetime, timedelta

import etat

# Thèmes de Jeune Chrétien (experiences.VARIABLES["theme"]) et mots qui les signalent dans un texte.
THEMES = {
    "argent": ("argent", "richesse", "pauvre", "dette", "financ", "prospér", "salaire", "business"),
    "travail": ("travail", "emploi", "boulot", "patron", "carrière", "métier", "entrepr", "diligen"),
    "famille": ("famille", "parents", "enfants", "papa", "maman", "ma mère", "ta mère", "mon père", "ton père",
                "frères et sœurs", "foyer"),
    "couple et pureté": ("mari", "femme", "épouse", "époux", "mariage", "couple", "célibat", "fiancé", "pureté",
                         "sexe", "fornication"),
    "découragement": ("découragé", "décourag", "fatigu", "abandonn", "échec", "tomber", "relève", "épreuve",
                      "souffr", "larme", "pleur"),
    "peur": ("peur", "crainte", "angoisse", "inquiét", "anxi"),
    "prière": ("prière", "prier", "prie ", "jeûne", "intercess"),
    "identité en Christ": ("identité", "qui tu es", "enfant de dieu", "valeur", "appel", "destin", "destinée"),
    "discipline": ("discipline", "habitude", "constance", "effort", "paresse", "perdre ton temps", "priorit",
                   "persévér"),
    "pardon": ("pardonne", "pardonn", "rancune", "offense", "blessure", "le pardon"),
}
# Hors charte Jeune Chrétien : on les mesure (c'est un fait), mais ce ne sont jamais des opportunités.
HORS_CHARTE = ("délivr", "démon", "sorcier", "sorcell", "prophét", "miracle", "offrande", "dîme", "envoût")
ANNONCE = ("ce samedi", "ce dimanche", "rendez-vous", "on se retrouve", "en direct", "live", "inscription",
           "programme", "conférence", "venez", "suivez en direct")


def _date(s):
    try:
        return datetime.strptime(str(s)[:14], "%Y%m%d%H%M%S")
    except Exception:
        return None


def _poids(p):
    """Interactions pondérées : un partage vaut plus qu'une réaction (signal fort pour l'algorithme)."""
    return (p.get("reactions") or 0) + 2 * (p.get("commentaires") or 0) + 4 * (p.get("partages") or 0)


def _themes(texte):
    t = (texte or "").lower()
    return [th for th, mots in THEMES.items() if any(m in t for m in mots)] or ["autre"]


def _forme(texte):
    """Caractéristiques OBSERVABLES du texte de la publication (pas de la vidéo : indisponible)."""
    t = (texte or "").strip()
    premiere = t.split("\n", 1)[0].strip()
    lettres = [c for c in premiere if c.isalpha()]
    return {
        "accroche": premiere[:140] or "(vidéo sans texte)",
        "question": "?" in premiere,
        "majuscules": bool(lettres) and sum(c.isupper() for c in lettres) / len(lettres) > 0.7,
        "jesus": bool(re.search(r"j[ée]sus|christ", t.lower())),
        "longueur": len(t),
        "annonce": any(a in t.lower() for a in ANNONCE),
        "hors_charte": any(h in t.lower() for h in HORS_CHARTE),
    }


def _confiance(n, ecart):
    if n >= 15 and ecart >= 1.5:
        return "élevée"
    if n >= 6 and ecart >= 1.25:
        return "moyenne"
    return "faible"


def analyser(publications, suivis, instantanes, nos_themes_recents):
    now = etat.maintenant().replace(tzinfo=None)
    par_compte = defaultdict(list)
    for p in publications:
        if p.get("concurrent"):
            par_compte[p["concurrent"]].append(p)
    abonnes = {}
    for s in instantanes:
        abonnes[s["nom"]] = s.get("abonnes")

    comptes, enrichies = [], []
    for nom, posts in par_compte.items():
        poids = [_poids(p) for p in posts]
        med = statistics.median(poids) if poids else 0
        dates = [d for d in (_date(p.get("date")) for p in posts) if d]
        jours = max(1, (max(dates) - min(dates)).days + 1) if dates else 30
        heures = defaultdict(list)
        for p in posts:
            d = _date(p.get("date"))
            rel = _poids(p) / med if med else 0
            f = _forme(p.get("texte"))
            e = {**p, "perf_relative": round(rel, 2), "themes": _themes(p.get("texte")), **f}
            enrichies.append(e)
            if d:
                heures[d.hour].append(rel)
        meilleures = sorted(((h, statistics.median(v)) for h, v in heures.items() if len(v) >= 2),
                            key=lambda x: -x[1])[:3]
        comptes.append({
            "nom": nom, "abonnes": abonnes.get(nom), "publications_30j": len(posts),
            "rythme_par_jour": round(len(posts) / jours, 1),
            "reactions_medianes": round(statistics.median([p.get("reactions") or 0 for p in posts])),
            "partages_medians": round(statistics.median([p.get("partages") or 0 for p in posts])),
            "taux_partage_pour_1000_abonnes": (round(1000 * statistics.median([p.get("partages") or 0 for p in posts])
                                                     / abonnes[nom], 2) if abonnes.get(nom) else "indisponible"),
            "meilleures_heures_utc": [f"{h:02d} h (×{round(v, 1)})" for h, v in meilleures],
            "vues": "indisponible (Metricool ne fournit pas les vues des concurrents)",
        })

    utiles = [e for e in enrichies if not e["annonce"]]
    top = sorted((e for e in utiles if e["perf_relative"] >= 2.5), key=lambda e: -e["perf_relative"])[:25]

    # FAITS : performance relative médiane par thème et par forme d'accroche (tous comptes confondus).
    faits, hypotheses = [], []
    par_theme = defaultdict(list)
    for e in utiles:
        for th in e["themes"]:
            par_theme[th].append(e["perf_relative"])
    themes = sorted(({"theme": th, "publications": len(v), "perf_mediane": round(statistics.median(v), 2)}
                     for th, v in par_theme.items() if len(v) >= 3), key=lambda x: -x["perf_mediane"])
    for t in themes[:5]:
        faits.append(f"Thème « {t['theme']} » : {t['publications']} publications, performance médiane "
                     f"×{t['perf_mediane']} par rapport à l'habitude de chaque page.")

    def compare(nom, cond):
        a = [e["perf_relative"] for e in utiles if cond(e)]
        b = [e["perf_relative"] for e in utiles if not cond(e)]
        if len(a) >= 4 and len(b) >= 4:
            ma, mb = statistics.median(a), statistics.median(b)
            faits.append(f"{nom} : ×{round(ma, 2)} (n={len(a)}) contre ×{round(mb, 2)} sans (n={len(b)}).")
            if ma > mb * 1.2:
                hypotheses.append({"hypothese": f"{nom} aide la performance dans cette niche.",
                                   "confiance": _confiance(min(len(a), len(b)), ma / mb if mb else 2),
                                   "base": f"médiane ×{round(ma, 2)} contre ×{round(mb, 2)}"})
    compare("Accroche en question", lambda e: e["question"])
    compare("Titre en MAJUSCULES", lambda e: e["majuscules"])
    compare("Jésus/Christ nommé", lambda e: e["jesus"])
    compare("Texte court (< 200 caractères)", lambda e: e["longueur"] < 200)
    hors = [e["perf_relative"] for e in enrichies if e["hors_charte"]]
    if hors:
        faits.append(f"{len(hors)} publications hors charte (délivrance, miracles…) mesurées, médiane "
                     f"×{round(statistics.median(hors), 2)} : jamais retenues comme opportunités.")

    # OPPORTUNITÉS : thèmes qui sur-performent chez les autres et que nous avons peu traités ces 14 derniers jours.
    total_nous = sum(nos_themes_recents.values()) or 1
    opportunites = []
    for t in themes:
        if t["theme"] == "autre" or t["perf_mediane"] < 1.15 or t["publications"] < 5:
            continue
        part = nos_themes_recents.get(t["theme"], 0) / total_nous
        exemples = [e for e in top if t["theme"] in e["themes"] and not e["hors_charte"]][:3]
        opportunites.append({
            "theme": t["theme"], "perf_mediane_chez_les_autres": t["perf_mediane"],
            "notre_part_14j": f"{round(100 * part)} %",
            "pourquoi": f"sur-performe chez des pages comparables (×{t['perf_mediane']}, n={t['publications']})"
                        + (" et nous l'avons peu traité" if part < 0.1 else ""),
            "angle_a_explorer": "Traiter ce sujet avec un extrait original de Sanogo, centré sur Jésus, avec une "
                                "situation concrète de la vie active. Ne pas reprendre le texte ni la vidéo des autres.",
            "exemples_observes": [{"page": e["concurrent"], "accroche": e["accroche"], "perf": e["perf_relative"],
                                   "lien": e.get("lien")} for e in exemples],
            "confiance": _confiance(t["publications"], t["perf_mediane"]),
        })
    opportunites.sort(key=lambda o: (o["notre_part_14j"] != "0 %", -o["perf_mediane_chez_les_autres"]))

    return {
        "date": now.isoformat(timespec="minutes"),
        "limites": ["Vues et rétention des concurrents : indisponibles (non publiques via Metricool).",
                    "TikTok concurrents : indisponible (aucun connecteur). YouTube : indisponible sans clé API.",
                    "Plan Metricool gratuit : 5 concurrents Facebook maximum, non modifiables.",
                    "Performance relative = interactions pondérées (réactions + 2×commentaires + 4×partages) "
                    "divisées par la médiane du même compte sur 30 jours."],
        "suivis": suivis, "comptes": sorted(comptes, key=lambda c: -(c["abonnes"] or 0)),
        "top": [{k: e.get(k) for k in ("concurrent", "date", "accroche", "reactions", "commentaires", "partages",
                                       "perf_relative", "themes", "lien", "hors_charte")} for e in top],
        "themes": themes, "faits": faits, "hypotheses": hypotheses, "opportunites": opportunites[:5],
    }


def nos_themes(jours=14):
    file = etat.lire("file.json", [])
    limite = etat.maintenant() - timedelta(days=jours)
    compte = defaultdict(int)
    for i in file:
        th = (i.get("etiquettes") or {}).get("theme")
        quand = i.get("envoye_le") or i.get("creneau")
        try:
            recent = quand and datetime.fromisoformat(quand) >= limite
        except Exception:
            recent = False
        if th and (recent or i.get("statut") in ("fiche", "montee", "programmee")):
            compte[th] += 1
    return dict(compte)


def traiter_demandes(cfg):
    """Ajout/retrait d'une page par l'admin depuis l'appli (ticket GitHub « Ajouter concurrent : X »).
    Seules les demandes du propriétaire du dépôt sont prises en compte."""
    import os
    import requests
    jeton, depot = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not jeton or not depot:
        return False
    h = {"Authorization": f"Bearer {jeton}", "Accept": "application/vnd.github+json"}
    try:
        tickets = requests.get(f"https://api.github.com/repos/{depot}/issues?state=open&per_page=50", headers=h,
                               timeout=30).json()
    except Exception:
        return False
    change = False
    for t in tickets if isinstance(tickets, list) else []:
        m = re.match(r"\s*(Ajouter|Retirer) concurrent\s*:\s*(.+)", t.get("title", ""), re.I)
        if not m or t.get("author_association") != "OWNER":
            continue
        action, nom = m.group(1).lower(), m.group(2).strip()
        suivis = cfg.setdefault("suivis", [])
        existant = next((x for x in suivis if x["nom"].lower() == nom.lower()), None)
        if action == "ajouter":
            if existant:
                existant["statut"] = "suivi"
            else:
                suivis.append({"nom": nom, "plateforme": "facebook", "lien": (t.get("body") or "").strip(),
                               "statut": "suivi", "ajoute_le": etat.maintenant().date().isoformat(),
                               "pourquoi": "ajoutée par l'admin", "metricool": "à ajouter"})
            reponse = (f"✅ « {nom} » ajoutée à la liste suivie. Ses chiffres arriveront une fois la page ajoutée dans "
                       f"Metricool (places libres : {cfg.get('place_libre_metricool', 0)} sur le plan gratuit).")
            etat.journal(f"Veille : « {nom} » à ajouter dans Metricool (demande de l'admin)", "alerte")
        else:
            if existant:
                existant["statut"] = "retire"
            reponse = (f"✅ « {nom} » n'est plus analysée. (Sur le plan gratuit Metricool, la page reste dans Metricool "
                       f"mais elle est ignorée par l'analyse.)")
        change = True
        try:
            requests.post(t["comments_url"], headers=h, json={"body": reponse}, timeout=30)
            requests.patch(t["url"], headers=h, json={"state": "closed"}, timeout=30)
        except Exception:
            pass
    return change


def ma_niche(veille):
    """Où se situe Jeune Chrétien parmi les pages suivies (faits mesurés uniquement)."""
    nous = etat.lire("notre_page.json", {})
    file = etat.lire("file.json", [])
    stats = [s for s in etat.lire("stats_metricool.json", []) if s.get("plateforme") == "facebook"]
    limite = etat.maintenant() - timedelta(days=30)
    publies = [i for i in file if i.get("statut") == "publiee" and i.get("envoye_le")
               and datetime.fromisoformat(i["envoye_le"]) >= limite]
    jours_actifs = len({i["envoye_le"][:10] for i in publies})
    vues = [s.get("vues") or 0 for s in stats]
    temps = [s.get("temps_moyen") or 0 for s in stats if s.get("temps_moyen")]
    abo = nous.get("abonnes")
    pages = [c for c in veille.get("comptes", []) if c.get("abonnes")]
    rang = 1 + sum(1 for c in pages if abo and c["abonnes"] > abo) if abo else None
    proche = min(pages, key=lambda c: abs(c["abonnes"] - (abo or 0))) if pages and abo else None
    hist = nous.get("historique", [])
    evolution = (hist[-1]["abonnes"] - hist[0]["abonnes"]) if len(hist) >= 2 else None
    constats = []
    if abo and proche:
        nb = f"{proche['abonnes']:,}".replace(",", " ")
        constats.append(f"Page la plus proche en taille : {proche['nom']} ({nb} abonnés, "
                        f"{round(proche['abonnes'] / abo, 1)}× nous), {proche['rythme_par_jour']} publications/jour.")
    if evolution is not None:
        constats.append(f"Abonnés : {evolution:+d} depuis le {hist[0]['date']} (gagnés {nous.get('gagnes_30j', '?')}, "
                        f"perdus {nous.get('perdus_30j', '?')} sur 30 jours) : la page stagne.")
    constats.append(f"{len(publies)} Reels publiés par le système sur 30 jours, sur {jours_actifs} jour(s) "
                    f"(les pages suivies publient 2 à 4 fois par jour, tous les jours).")
    if temps:
        constats.append(f"Temps moyen regardé sur nos Reels mesurés : {round(statistics.median(temps))} s.")
    return {
        "definition": "Vie chrétienne et motivation centrée sur Jésus pour jeunes adultes francophones "
                      "(Côte d'Ivoire / Afrique de l'Ouest), à partir d'extraits de prédication du Pasteur Mohammed "
                      "Sanogo, sur les problèmes concrets de la vie active (argent, travail, famille, couple, discipline).",
        "abonnes": abo, "rang_parmi_les_pages_suivies": f"{rang}e sur {len(pages) + 1}" if rang else "indisponible",
        "reels_30j": len(publies), "jours_publies_30j": jours_actifs,
        "vues_medianes": round(statistics.median(vues)) if vues else "indisponible (Metricool en retard de 12-24 h)",
        "temps_moyen_regarde_s": round(statistics.median(temps)) if temps else "indisponible",
        "constats": constats,
        "notre_angle": "Format court sous-titré (30-60 s), une situation de vie précise par vidéo, Jésus nommé, "
                       "crédit au pasteur. Les grandes pages suivies publient beaucoup de cultes, annonces et lives "
                       "(observé dans leurs textes) : la vidéo courte « une situation, une réponse » est notre place.",
    }


def main():
    cfg = etat.lire("concurrents.json", {"suivis": [], "instantanes": []})
    if traiter_demandes(cfg):
        etat.ecrire("concurrents.json", cfg)
    pubs = etat.lire("concurrents_publications.json", [])
    actifs = {s["nom"] for s in cfg.get("suivis", []) if s.get("statut", "suivi") == "suivi"}
    pubs = [p for p in pubs if not actifs or p.get("concurrent") in actifs]
    if not pubs:
        etat.journal("Veille concurrentielle : aucune publication de concurrent disponible (indisponible ce soir).",
                     "alerte")
        return None
    dernier = {}
    for s in cfg.get("instantanes", []):
        dernier[s["nom"]] = s
    veille = analyser(pubs, cfg.get("suivis", []), list(dernier.values()), nos_themes())
    # Évolution des abonnés (instantanés quotidiens) : +N sur 7 jours quand l'historique existe.
    for c in veille["comptes"]:
        hist = sorted((s for s in cfg.get("instantanes", []) if s["nom"] == c["nom"]), key=lambda s: s["date"])
        if len(hist) >= 2 and hist[-1].get("abonnes") and hist[0].get("abonnes"):
            c["evolution_abonnes"] = f"{hist[-1]['abonnes'] - hist[0]['abonnes']:+,} depuis le {hist[0]['date']}"
        else:
            c["evolution_abonnes"] = "indisponible (historique en cours de constitution)"
    veille["ma_niche"] = ma_niche(veille)
    etat.ecrire("veille_concurrence.json", veille)
    etat.journal(f"Veille concurrentielle : {len(pubs)} publications de {len(veille['comptes'])} pages analysées, "
                 f"{len(veille['top'])} au-dessus de 2,5× leur habitude, {len(veille['opportunites'])} opportunité(s).")
    return veille


if __name__ == "__main__":
    main()
