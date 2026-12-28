"""Relais intelligent des GRANDS événements du Pasteur Mohammed Sanogo (demande du 28/12/2026).

Chaque jour, après la collecte Metricool de la tâche du soir (donnees/concurrents_publications.json) :
1. Repérer, parmi les publications de la page officielle, celles qui annoncent un vrai événement
   (croisade, campagne, veillée, conférence, nuit de..., stade, dates, villes) et pas les simples citations,
   anniversaires ou extraits de livre.
2. Garder seulement les GRANDS : ceux à forte audience, ou qui ont lieu dans un stade, à plusieurs villes, etc.
3. Ne pas relayer tout de suite. Un calendrier est proposé : une annonce, puis un rappel la veille ou le jour J,
   au plus 1 relais par jour, jamais deux fois le même événement à moins de 5 jours.
4. Écrire des PROPOSITIONS dans donnees/relais_sanogo.json. RIEN n'est publié sans la validation de l'admin
   (règle de la phase 2).
"""
import datetime as dt
import json
import os
import re

RACINE = os.path.join(os.path.dirname(__file__), "..", "donnees")
SOURCE = os.path.join(RACINE, "concurrents_publications.json")
SORTIE = os.path.join(RACINE, "relais_sanogo.json")

MOTS_EVENEMENT = r"croisade|campagne|veill[ée]e|conf[ée]rence|convention|s[ée]minaire|nuit de|culte sp[ée]cial|" \
                 r"stade|palais des sports|en direct de|rendez-vous|rdv|je serai|nous serons|grand rassemblement|tourn[ée]e"
MOTS_EXCLUS = r"anniversaire|tir[ée]e du livre|joyeux no[eë]l|bonne ann[ée]e|^\W*$"
MOIS = {m: i + 1 for i, m in enumerate(["janvier", "f[ée]vrier", "mars", "avril", "mai", "juin", "juillet",
                                         "ao[uû]t", "septembre", "octobre", "novembre", "d[ée]cembre"])}
VILLES = r"abidjan|yamoussoukro|bouak[ée]|san[- ]p[ée]dro|daloa|korhogo|yaound[ée]|douala|ngaound[ée]r[ée]|lom[ée]|" \
         r"cotonou|ouagadougou|bamako|dakar|kinshasa|libreville|paris|bruxelles|montr[ée]al|lyon"


def _dates(texte, ref):
    """Dates d'événement citées dans le texte (« 31 décembre », « du 23 février au 5 mars 2027 »)."""
    trouvees = []
    for motif, num in MOIS.items():
        for m in re.finditer(r"(\d{1,2})(?:er)?\s+" + motif + r"(?:\s+(\d{4}))?", texte, re.I):
            an = int(m.group(2)) if m.group(2) else ref.year
            try:
                d = dt.date(an, num, int(m.group(1)))
            except ValueError:
                continue
            if d < ref - dt.timedelta(days=2) and not m.group(2):
                d = d.replace(year=an + 1)
            trouvees.append(d)
    return sorted(set(trouvees))


def detecter(publications, aujourd_hui):
    sanogo = [p for p in publications if "sanogo" in p.get("concurrent", "").lower()]
    if not sanogo:
        return []
    moy = sum(p.get("reactions", 0) for p in sanogo) / len(sanogo)
    evenements = []
    for p in sanogo:
        t = p.get("texte") or ""
        if not re.search(MOTS_EVENEMENT, t, re.I) or re.search(MOTS_EXCLUS, t, re.I):
            continue
        dates = _dates(t, aujourd_hui)
        futures = [d for d in dates if d >= aujourd_hui]
        if not futures:
            continue  # événement passé ou sans date : rien à relayer
        villes = sorted({v.lower() for v in re.findall(VILLES, t, re.I)})
        score = 0
        score += 2 if re.search(r"stade|croisade|campagne|convention|nuit de", t, re.I) else 0
        score += 2 if len(villes) >= 2 else (1 if villes else 0)
        score += 2 if p.get("reactions", 0) >= moy else 0
        score += 1 if p.get("partages", 0) >= 200 else 0
        score += 1 if re.search(r"officiel|ne rate pas|tous invit", t, re.I) else 0
        if score < 4:
            continue  # pas un « grand » événement
        evenements.append({
            "id": p["id"], "lien": p.get("lien"), "publie_le": p.get("date", "")[:8],
            "debut": futures[0].isoformat(), "fin": dates[-1].isoformat(), "villes": villes,
            "score": score, "reactions": p.get("reactions"), "extrait": t[:240],
        })
    return evenements


def calendrier(evenements, deja, aujourd_hui):
    """Au plus 1 relais par jour, une annonce puis un rappel (la veille ou le jour J), jamais en rafale."""
    pris = {r["jour"] for r in deja.get("propositions", []) if r.get("statut") != "refusé"}
    connus = {r["evenement"] for r in deja.get("propositions", [])}
    nouvelles = []
    for e in sorted(evenements, key=lambda e: e["debut"]):
        if e["id"] in connus:
            continue
        debut = dt.date.fromisoformat(e["debut"])
        ecart = (debut - aujourd_hui).days
        if ecart > 45:
            annonce = debut - dt.timedelta(days=30)  # trop tôt : on garde pour plus tard
        else:
            annonce = aujourd_hui + dt.timedelta(days=1 if ecart > 2 else 0)
        etapes = [("annonce", annonce, "18:00")]
        if ecart >= 3:
            etapes.append(("rappel", debut - dt.timedelta(days=1) if ecart > 7 else debut, "12:00"))
        for type_, jour, heure in etapes:
            while jour.isoformat() in pris and jour < debut:
                jour += dt.timedelta(days=1)
            pris.add(jour.isoformat())
            nouvelles.append({"evenement": e["id"], "type": type_, "jour": jour.isoformat(), "heure": heure,
                              "lien": e["lien"], "debut": e["debut"], "villes": e["villes"],
                              "methode": "Partager la publication officielle sur la Page (crédit conservé)",
                              "statut": "à valider"})
    return nouvelles


def main():
    aujourd_hui = dt.date.today()
    publications = json.load(open(SOURCE, encoding="utf-8")) if os.path.exists(SOURCE) else []
    deja = json.load(open(SORTIE, encoding="utf-8")) if os.path.exists(SORTIE) else {"propositions": []}
    evenements = detecter(publications, aujourd_hui)
    nouvelles = calendrier(evenements, deja, aujourd_hui)
    deja["propositions"] = deja.get("propositions", []) + nouvelles
    deja["evenements"] = evenements
    deja["mis_a_jour"] = aujourd_hui.isoformat()
    json.dump(deja, open(SORTIE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"Relais Sanogo : {len(evenements)} grand(s) événement(s) à venir, {len(nouvelles)} nouvelle(s) proposition(s).")


if __name__ == "__main__":
    main()
