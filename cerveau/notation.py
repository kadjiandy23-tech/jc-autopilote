"""Notation avant production (Mission 2, 15/12/2026).

Chaque extrait reçoit 9 notes SÉPARÉES (0 à 10), chacune justifiée par un critère OBSERVABLE dans la fiche
(texte réellement prononcé, durée, légende, historique de nos vidéos, veille concurrentielle). Ce n'est JAMAIS une
probabilité de viralité : c'est une grille de contrôle qui dit ce qui est solide, ce qui est faible et quoi corriger
avant le montage. Les seuils de blocage sont volontairement bas : on écarte seulement l'évidemment faible.
"""
import re

MOTS_VIDES_DEBUT = ("et", "donc", "alors", "mais", "parce", "euh", "bon", "voilà", "ça", "là", "comme", "ou")
FORTS_DEBUT = ("si", "quand", "pourquoi", "comment", "personne", "jamais", "arrête", "écoute", "dieu", "jésus",
               "tu", "vous", "ton", "votre", "il", "le", "la", "ne", "n'", "aucun", "tout")
CONCRET = ("argent", "travail", "boulot", "salaire", "dette", "famille", "mari", "femme", "enfant", "parents",
           "maison", "patron", "chômage", "école", "études", "mariage", "couple", "ami", "téléphone", "temps",
           "matin", "chaque jour", "décision", "habitude", "business", "commerce", "dépense", "économ")
ACTION = ("fais", "faites", "arrête", "arrêtez", "commence", "prends", "prie", "priez", "lève", "levez",
          "pardonne", "donne", "cherche", "apprends", "choisis", "ne laisse", "décide", "garde", "va ", "allez")
EMOTION = ("cœur", "coeur", "larme", "pleur", "seul", "abandon", "peur", "honte", "blessé", "souffr", "amour",
           "aime", "joie", "paix", "espoir", "mort", "perdu", "trahi", "fatigué", "pardon")
UNIVERSEL = ("tout le monde", "chacun", "personne", "tous", "beaucoup", "les gens", "ton ami", "quelqu'un")


def _phrases(texte):
    return [p.strip() for p in re.split(r"(?<=[.!?…])\s+", texte or "") if len(p.strip().split()) >= 3]


def _note(x):
    return max(0, min(10, round(x)))


def _mots(t):
    return set(re.findall(r"[a-zàâçéèêëîïôûùüÿœ']{4,}", (t or "").lower()))


# Sujets que la charte exclut quand ils sont mis en avant (titre, légende, texte d'ouverture).
HORS_CHARTE_VITRINE = ("miracle", "délivrance", "delivrance", "sorcel", "sorcier", "prophétie", "envoût", "malédiction")


def noter(texte, duree, titre="", legende="", ouverture="", theme="", recents=(), veille=None):
    t = (texte or "").strip()
    tl = t.lower()
    phrases = _phrases(t)
    premiere = phrases[0] if phrases else t[:120]
    pmots = premiere.lower().split()
    nb_mots = len(t.split())
    debit = nb_mots / duree if duree else 0
    notes, faiblesses, corrections = {}, [], []

    # 1. Accroche (1re seconde) : la première phrase prononcée.
    n = 6
    if pmots and pmots[0].strip(",.") in MOTS_VIDES_DEBUT:
        n -= 3
        faiblesses.append(f"La vidéo commence par « {pmots[0]} » (mot de liaison) : démarrage mou.")
        corrections.append("Couper le début pour démarrer sur la phrase forte suivante.")
    if pmots and pmots[0].strip(",.") in FORTS_DEBUT:
        n += 2
    if len(pmots) <= 14:
        n += 1
    else:
        n -= 2
        faiblesses.append(f"Première phrase longue ({len(pmots)} mots) : l'idée arrive tard.")
    if premiere.rstrip().endswith("?"):
        n += 2
    else:
        n -= 1
        faiblesses.append("La vidéo ne commence pas par une question prononcée par le pasteur (priorité du 15/12).")
        corrections.append("Ouvrir sur une question que le pasteur pose lui-même, à laquelle la suite répond.")
    tout_debut = re.split(r"[.!?…]", t, maxsplit=1)[0].split()
    if 0 < len(tout_debut) <= 2 and len(t.split()) > 10:
        n -= 4
        faiblesses.append(f"Le passage commence au milieu d'une phrase (« {premiere[:40]} ») : coupe mal placée.")
        corrections.append("Démarrer au début d'une phrase complète.")
    notes["accroche"] = (_note(n), f"1re phrase : « {premiere[:90]} » ({len(pmots)} mots)")

    # 2. Clarté du message : phrases complètes, fin propre.
    n = 4 + min(4, len(phrases) // 2) + (2 if re.search(r"[.!?…]$", t) else -1)
    if not re.search(r"[.!?…]$", t):
        faiblesses.append("La dernière phrase ne semble pas terminée.")
        corrections.append("Prolonger ou couper l'extrait à la fin d'une phrase.")
    notes["clarté"] = (_note(n), f"{len(phrases)} phrases complètes ; fin {'nette' if re.search(r'[.!?…]$', t) else 'coupée'}")

    # 3. Utilité concrète (vie active, conseil applicable).
    c = sum(1 for m in CONCRET if m in tl)
    a = sum(1 for m in ACTION if m in tl)
    n = 3 + min(4, c * 1.5) + min(3, a)
    if c == 0:
        faiblesses.append("Aucune situation concrète de la vie active (argent, travail, famille…).")
    notes["utilité concrète"] = (_note(n), f"{c} repère(s) de vie concrète, {a} verbe(s) d'action")

    # 4. Émotion.
    e = sum(1 for m in EMOTION if m in tl)
    notes["émotion"] = (_note(3 + min(7, e * 1.5)), f"{e} mot(s) chargés d'émotion")

    # 5. Jésus au centre / fidélité (règle de la Page).
    j_texte = len(re.findall(r"j[ée]sus|christ", tl))
    j_autour = bool(re.search(r"j[ée]sus|christ", f"{legende} {ouverture}".lower()))
    n = (6 if j_texte else 0) + min(2, j_texte) + (2 if j_autour else 0)
    if not j_texte and not j_autour:
        faiblesses.append("Jésus n'est nommé ni dans l'extrait ni dans la légende.")
        corrections.append("Nommer Jésus dans le texte d'ouverture ou la légende.")
    notes["Jésus au centre"] = (_note(n), f"Jésus/Christ cité {j_texte} fois dans l'extrait"
                                         f"{', et dans la légende/ouverture' if j_autour else ''}")

    # 6. Partageabilité : une phrase courte et citable + un sujet universel.
    citables = [p for p in phrases if 5 <= len(p.split()) <= 14]
    u = any(m in tl for m in UNIVERSEL)
    n = 3 + min(4, len(citables) * 1.5) + (2 if u else 0) + (1 if "?" in (legende or "") else 0)
    notes["partageabilité"] = (_note(n), f"{len(citables)} phrase(s) courte(s) citable(s)"
                                         f"{' ; sujet universel' if u else ''}")

    # 7. Rythme / rétention : débit et durée (temps moyen regardé chez nous ≈ 9-12 s : la densité compte).
    n = 10
    if debit < 1.8:
        n -= 4
        faiblesses.append(f"Débit lent ({debit:.1f} mots/s) : risque de décrochage.")
        corrections.append("Resserrer les silences ou choisir un passage plus dense.")
    elif debit > 3.6:
        n -= 2
        faiblesses.append(f"Débit très rapide ({debit:.1f} mots/s) : sous-titres difficiles à lire.")
    if duree > 60:
        n -= 3
        faiblesses.append(f"Durée {duree:.0f} s : au-delà de 60 s, notre public décroche.")
    elif duree < 25:
        n -= 2
    notes["rythme"] = (_note(n), f"{duree:.0f} s, {debit:.1f} mots/s")

    # 8. Originalité : ne pas répéter nos propres titres récents.
    m = _mots(f"{titre} {premiere}")
    proches = max((len(m & _mots(r)) / max(1, len(m | _mots(r))) for r in recents), default=0)
    n = 10 - round(proches * 12)
    if proches > 0.45:
        faiblesses.append("Très proche d'une de nos vidéos récentes.")
        corrections.append("Changer d'angle ou de passage pour ne pas lasser.")
    notes["originalité"] = (_note(n), f"ressemblance max avec nos 20 derniers titres : {round(100 * proches)} %")

    # 9. Pertinence niche (veille concurrentielle) : le thème marche-t-il chez des pages comparables ?
    perf = None
    for th in (veille or {}).get("themes", []):
        if th.get("theme") == theme:
            perf = th.get("perf_mediane")
    if perf is None:
        notes["pertinence niche"] = (5, "indisponible : pas assez de publications comparables sur ce thème")
    else:
        notes["pertinence niche"] = (_note(3 + 4 * perf), f"thème « {theme} » : ×{perf} chez les pages comparables")

    valeurs = [v for v, _ in notes.values()]
    moyenne = round(sum(valeurs) / len(valeurs), 1)
    bloquant = None
    vitrine = f"{titre} {legende} {ouverture}".lower()
    hors = [m for m in HORS_CHARTE_VITRINE if m in vitrine]
    if hors:
        bloquant = f"hors charte (promesse de {hors[0]} dans le titre ou la légende)"
    elif notes["accroche"][0] <= 2:
        bloquant = "accroche trop faible"
    elif notes["Jésus au centre"][0] == 0:
        bloquant = "Jésus absent"
    elif moyenne < 4.5:
        bloquant = f"moyenne {moyenne}/10"
    return {"notes": {k: {"note": v, "justification": j} for k, (v, j) in notes.items()},
            "moyenne": moyenne, "faiblesses": faiblesses, "corrections": corrections,
            "bloquant": bloquant,
            "avertissement": "Grille de contrôle sur des critères observables, pas une probabilité de viralité."}
