"""Moteur d'expériences : on teste plusieurs stratégies en même temps, on garde ce qui marche.

Chaque Reel reçoit des étiquettes (thème, accroche, durée, légende). Après publication, l'analyse lui donne un
score relatif (log du score / médiane des 14 derniers jours). Pour chaque variable, on choisit l'option suivante
par échantillonnage de Thompson (méthode « bandit ») : les options qui gagnent sont choisies plus souvent, celles
peu testées gardent une chance d'être essayées (25 % d'exploration), les perdantes confirmées sont mises de côté.

Fichier : donnees/experiences.json
  {"options": {"theme": {"famille": [scores...], ...}, ...}, "mises_de_cote": {"theme": {"x": "2026-12-20"}}}
"""
import math
import random
from datetime import date, timedelta

import etat

VARIABLES = {
    "theme": ["argent", "travail", "famille", "couple et pureté", "découragement", "peur", "prière",
              "identité en Christ", "discipline", "pardon"],
    "accroche": ["phrase-choc du pasteur", "question directe", "promesse (écoute jusqu'au bout)",
                 "émotion (phrase qui touche le cœur)"],
    # Données réelles (Metricool, oct-nov 2026) : temps moyen regardé ~9 s quelle que soit la durée → on ne teste
    # plus les vidéos longues (60-80 s), le public décroche avant.
    "duree": ["courte (30-45 s)", "moyenne (45-60 s)"],
    "format_visuel": ["plein écran"],  # 16/12 : cadre rouge abandonné (364 vues en plein écran contre 190-245)
    "legende": ["question sur une situation vécue", "affirmation forte", "mini-histoire"],
}
BORNES_DUREE = {"courte (30-45 s)": (24, 47), "moyenne (45-60 s)": (43, 63), "longue (60-80 s)": (58, 85)}
EXPLORATION = 0.25
MIN_ESSAIS = 3          # jamais de conclusion avant 3 vidéos
ESSAIS_ABANDON = 8      # perdante confirmée après 8 essais
RETEST_JOURS = 30


def charger():
    exp = etat.lire("experiences.json", {})
    exp.setdefault("options", {})
    exp.setdefault("mises_de_cote", {})
    for var, opts in VARIABLES.items():
        exp["options"].setdefault(var, {})
        for o in opts:
            exp["options"][var].setdefault(o, [])
        exp["mises_de_cote"].setdefault(var, {})
    return exp


def _actives(exp, var):
    aujourd_hui = date.today().isoformat()
    cote = exp["mises_de_cote"][var]
    for o, jusqua in list(cote.items()):
        if jusqua <= aujourd_hui:      # retest mensuel
            del cote[o]
    return [o for o in VARIABLES[var] if o not in cote]


def _tirage(scores):
    n = len(scores)
    moyenne = sum(scores) / n if n else 0.0
    return random.gauss(moyenne * n / (n + 1), 1 / math.sqrt(n + 1))


def choisir(exp, var):
    opts = _actives(exp, var)
    if random.random() < EXPLORATION:
        moins = min(len(exp["options"][var][o]) for o in opts)
        return random.choice([o for o in opts if len(exp["options"][var][o]) == moins])
    return max(opts, key=lambda o: _tirage(exp["options"][var][o]))


def plan(nombre):
    """Combinaisons à produire (une par extrait). Les thèmes sont variés dans un même lot."""
    exp = charger()
    lot, themes = [], set()
    for _ in range(nombre):
        combi = {v: choisir(exp, v) for v in VARIABLES}
        for _essai in range(5):
            if combi["theme"] not in themes:
                break
            combi["theme"] = choisir(exp, "theme")
        themes.add(combi["theme"])
        # Décision du 15/12 (observation de l'utilisateur + 1er test : le plein écran a fait bien plus de vues que
        # le cadre rouge) : plein écran par défaut ; le cadre rouge reste en témoin minoritaire pour continuer à
        # mesurer (config « formats_visuels », ex. {"plein écran": 0.75, "cadre rouge": 0.25}).
        poids = etat.config().get("formats_visuels")
        if poids:
            combi["format_visuel"] = random.choices(list(poids), weights=list(poids.values()))[0]
        lot.append(combi)
    etat.ecrire("experiences.json", exp)
    return lot


def enregistrer(etiquettes, score_relatif):
    """Ajoute le résultat d'un Reel (score_relatif = log(score / médiane)) à chacune de ses options."""
    exp = charger()
    for var, opt in (etiquettes or {}).items():
        if var in exp["options"] and opt in exp["options"][var]:
            exp["options"][var][opt].append(round(score_relatif, 3))
            exp["options"][var][opt] = exp["options"][var][opt][-40:]
    # mise de côté des perdantes confirmées
    for var, opts in exp["options"].items():
        moyennes = {o: sum(s) / len(s) for o, s in opts.items() if len(s) >= MIN_ESSAIS}
        if len(moyennes) < 2:
            continue
        meilleure = max(moyennes.values())
        for o, m in moyennes.items():
            if len(opts[o]) >= ESSAIS_ABANDON and m < meilleure - 0.7 and o not in exp["mises_de_cote"][var]:
                exp["mises_de_cote"][var][o] = (date.today() + timedelta(days=RETEST_JOURS)).isoformat()
                etat.journal(f"Expérience : « {o} » ({var}) mis de côté 30 jours (nettement moins bon)")
    etat.ecrire("experiences.json", exp)


def tableau():
    """Résumé lisible pour le site et le rapport : moyenne, nombre d'essais, statut de chaque option."""
    exp = charger()
    out = {}
    for var, opts in exp["options"].items():
        lignes = []
        for o, s in opts.items():
            statut = ("mis de côté" if o in exp["mises_de_cote"][var]
                      else "en test" if len(s) < MIN_ESSAIS else "mesuré")
            lignes.append({"option": o, "essais": len(s), "moyenne": round(sum(s) / len(s), 2) if s else None,
                           "statut": statut})
        out[var] = sorted(lignes, key=lambda l: (l["moyenne"] is None, -(l["moyenne"] or 0)))
    return out
