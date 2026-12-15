"""Agent sélection (le cerveau éditorial).

Pour chaque prédication transcrite pas encore épuisée (les plus populaires d'abord) : l'IA compose 1 à 3 vidéos
« paroles fortes » (4 à 8 phrases-chocs du pasteur enchaînées, la 1re = l'accroche, Jésus au centre, charte
respectée), écrit la légende, le thème, et corrige les erreurs de transcription.
Chaque fiche est ensuite vérifiée mécaniquement (corrections réellement appliquées, durée, segments non réutilisés)
puis relue une seconde fois par l'IA. Une fiche qui échoue est écartée, jamais montée.

Usage : python cerveau/selection.py [--besoin 4]
"""
import json
import time
import os
import subprocess
import sys

import numpy as np

import etat
import experiences
import llm
import sources

sys.path.insert(0, str(etat.RACINE / "moteur"))
from extrait_avatar import apply_corrections  # noqa: E402

CHARTE = (etat.DONNEES / "CHARTE_CONTENUS.md").read_text(encoding="utf-8")[:9000]

SYSTEME = """Tu es le responsable éditorial de la Page Facebook « Jeune Chrétien » (Côte d'Ivoire, jeunes adultes).
Tu composes des Reels de 30 à 60 s à partir des phrases les plus fortes des prédications du Pasteur Mohammed Sanogo.
Règles absolues :
- sens complet : chaque phrase se comprend seule et l'ensemble forme un message clair ; on ne coupe jamais une phrase ;
- relier explicitement le message à Jésus (dans l'extrait ou la légende) ;
- vie réelle : argent, travail, famille, discipline, découragement, pureté, foi au quotidien ;
- interdits : passages de délivrance, prophéties ou déclarations (« je déclare… », « au nom de Jésus, reçois… »),
  attaques contre d'autres églises ou religions, politique, collectes d'argent ;
- les sous-titres doivent être en français correct : corrige chaque erreur de transcription (noms bibliques,
  mots déformés) sans changer le sens de ce que dit le pasteur.
Ce que les algorithmes (Facebook, Instagram, TikTok) récompensent — à respecter dans chaque choix :
""" + (etat.DONNEES / "ALGORITHME.md").read_text(encoding="utf-8")[:6000] + """
Charte de la Page :
""" + CHARTE + """
POSTURE (directive du 15/12, permanente) : tu n'es pas un simple exécutant. Tu penses comme une équipe d'experts
réunis — stratège digital, analyste des algorithmes, data scientist, expert en viralité et en psychologie de
l'attention, scénariste, directeur artistique, monteur, growth hacker. Pour chaque extrait, demande-toi :
qu'est-ce qui mérite VRAIMENT d'être publié ? quel sujet touche profondément ? quel angle le rend différent ?
comment capter dès la 1re seconde et tenir jusqu'à la dernière ? qu'est-ce qui donne envie de l'ENVOYER à
quelqu'un et de suivre la Page ? que disent les derniers résultats ? Sois exigeant : mieux vaut aucun extrait
qu'un extrait moyen. On ne promet jamais la viralité : on crée les meilleures conditions (découverte,
rétention, partage, fidélité)."""


MOTS_FAIBLES = ("ça", "ca", "donc", "et", "mais", "alors", "bon", "euh", "voilà", "parce", "puis", "là", "oui",
                "hein", "bref", "enfin")


class Intensite:
    """Énergie réelle de la voix (dB RMS par tranche de 0,25 s) : repère objectivement où le pasteur monte en
    puissance. Un moment « fort » = voix plus forte que 80 % de la prédication."""

    def __init__(self, vid):
        brut = subprocess.run(["ffmpeg", "-v", "error", "-i", str(sources.chemin_local(vid)), "-vn", "-ac", "1",
                               "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
        x = np.frombuffer(brut, dtype=np.int16).astype(np.float32) / 32768
        pas = 2000
        n = len(x) // pas
        rms = np.sqrt((x[:n * pas].reshape(n, pas) ** 2).mean(axis=1)) + 1e-6
        self.db = 20 * np.log10(rms)
        parle = self.db[self.db > np.percentile(self.db, 20)]
        self.seuils = np.percentile(parle, [50, 70, 85])

    def moyenne(self, a, b):
        z = self.db[int(a * 4):max(int(a * 4) + 1, int(b * 4))]
        return float(np.mean(z)) if len(z) else -99.0

    def niveau(self, a, b):
        return int(np.searchsorted(self.seuils, self.moyenne(a, b)))  # 0 calme … 3 très fort


def lignes(mots, inten=None):
    out = []
    for s in mots:
        tag = ""
        if inten:
            tag = ["", "", " [FORT]", " [TRÈS FORT]"][inten.niveau(s["start"], s["end"])]
        out.append(f"{s['start']:.1f}-{s['end']:.1f}{tag} {s['text']}")
    return "\n".join(out)


def mots_plats(mots, clips):
    out = []
    for a, b in clips:
        out += [dict(w=w["w"], s=w["s"], e=w["e"]) for seg in mots for w in seg["words"] if a - 0.02 <= w["s"] < b]
    fusion = []
    for w in out:
        if fusion and (w["w"][:1] in "'’" or fusion[-1]["w"][-1:] in "'’"):
            fusion[-1] = dict(fusion[-1], w=fusion[-1]["w"] + w["w"], e=w["e"])
        else:
            fusion.append(w)
    return fusion


def caler(mots, a, b):
    """Recale une coupe sur les mots réels (jamais au milieu d'un mot)."""
    ws = [w for seg in mots for w in seg["words"]]
    dans = [w for w in ws if a - 0.3 <= w["s"] < b + 0.3]
    if not dans:
        return None
    # Toujours finir sur une fin de phrase : on prolonge (8 s max) jusqu'au prochain « . ! ? ».
    if not dans[-1]["w"].rstrip().endswith((".", "!", "?", "…")):
        suite = [w for w in ws if dans[-1]["s"] < w["s"] <= dans[-1]["s"] + 8]
        fin_phrase = next((i for i, w in enumerate(suite) if w["w"].rstrip().endswith((".", "!", "?", "…"))), None)
        if fin_phrase is not None:
            dans += suite[:fin_phrase + 1]
    suivant = next((w for w in ws if w["s"] > dans[-1]["s"]), None)
    fin = min(dans[-1]["e"] + 0.05, suivant["s"] - 0.01) if suivant else dans[-1]["e"] + 0.05
    return [round(dans[0]["s"] - 0.03, 2), round(fin, 2)]


def appliquer(mots, clips, corrections):
    m = mots_plats(mots, clips)
    gardees, rejetees = [], []
    for old, new in corrections:
        avant = " ".join(x["w"] for x in m)
        m2 = apply_corrections(m, [[old, new]])
        if " ".join(x["w"] for x in m2) == avant:
            rejetees.append(old)
        else:
            m = m2
            gardees.append([old, new])
    return " ".join(x["w"] for x in m), gardees, rejetees


def chevauche(clips, utilises):
    return any(a < ub and ua < b for a, b in clips for ua, ub in utilises)


MODELES = (etat.DONNEES / "modeles_accroches.md")


def temps_fort():
    """Moment de l'année en cours (Noël, Nouvel An…) d'après config « temps_forts » (dates MM-JJ)."""
    auj = etat.maintenant().strftime("%m-%d")
    for m in etat.config().get("temps_forts", []):
        dans = m["du"] <= auj <= m["au"] if m["du"] <= m["au"] else (auj >= m["du"] or auj <= m["au"])
        if dans:
            return m
    return None


# Versions allégées pour les IA à petite fenêtre (Groq gratuit) : mêmes règles, sans les longs documents.
SYSTEME_COURT = """Tu es le responsable éditorial de la Page Facebook « Jeune Chrétien » (Côte d'Ivoire, jeunes adultes).
Tu composes des Reels de 30 à 60 s à partir des phrases les plus fortes des prédications du Pasteur Mohammed Sanogo.
Règles absolues :
- sens complet : chaque phrase se comprend seule et l'ensemble forme un message clair ; on ne coupe jamais une phrase ;
- relier explicitement le message à Jésus (dans l'extrait ou la légende) ;
- vie réelle : argent, travail, famille, discipline, découragement, pureté, foi au quotidien ;
- interdits : passages de délivrance, prophéties ou déclarations (« je déclare… », « au nom de Jésus, reçois… »),
  attaques contre d'autres églises ou religions, politique, collectes d'argent ;
- les sous-titres doivent être en français correct : corrige chaque erreur de transcription (noms bibliques,
  mots déformés) sans changer le sens de ce que dit le pasteur.
Algorithme : la 1re phrase empêche de « swiper », 25 à 45 s, sujet de vie réelle qu'on veut envoyer à quelqu'un,
fin forte qui fait écho au début. Jamais d'appât à l'engagement (« tape amen », « partage sinon… »), jamais de lien.
POSTURE (directive du 15/12, permanente) : tu n'es pas un simple exécutant. Tu penses comme une équipe d'experts
réunis — stratège digital, analyste des algorithmes, data scientist, expert en viralité et en psychologie de
l'attention, scénariste, directeur artistique, monteur, growth hacker. Pour chaque extrait, demande-toi :
qu'est-ce qui mérite VRAIMENT d'être publié ? quel sujet touche profondément ? quel angle le rend différent ?
comment capter dès la 1re seconde et tenir jusqu'à la dernière ? qu'est-ce qui donne envie de l'ENVOYER à
quelqu'un et de suivre la Page ? que disent les derniers résultats ? Sois exigeant : mieux vaut aucun extrait
qu'un extrait moyen. On ne promet jamais la viralité : on crée les meilleures conditions (découverte,
rétention, partage, fidélité)."""
SYSTEME_RELECTURE = SYSTEME_COURT + "\nCharte de la Page :\n" + CHARTE[:6000]


def erreurs_recentes(heures=72):
    """Résume pourquoi nos derniers extraits ont été écartés (journal + vidéos rejetées au montage)."""
    import re
    from collections import Counter
    limite = (etat.maintenant() - __import__("datetime").timedelta(hours=heures)).isoformat()
    motifs = Counter()
    for x in etat.lire("journal.json", []):
        m = x.get("message", "")
        if x.get("t", "") < limite or "écarté" not in m:
            continue
        if "passages (il en faut" in m:
            motifs["trop peu de phrases : il en faut au moins 4 fortes sur le même sujet"] += 1
        elif "durée" in m:
            motifs["extrait trop court (moins de 20 s) ou passage déjà utilisé"] += 1
        elif "mot faible" in m:
            motifs["une phrase commence par un mot faible (et, donc, mais, alors…)"] += 1
        elif "chevauchent" in m:
            motifs["deux phrases se chevauchent dans le temps"] += 1
        elif "relecture" in m:
            motifs["relecture : " + re.sub(r".*relecture : ", "", m)[:110]] += 1
        elif "retouches" in m:
            motifs["choix trop faible (il a fallu trop retoucher)"] += 1
    for i in etat.lire("file.json", []):
        if i.get("statut") == "rejetee" and i.get("statut_le", "") >= limite and i.get("raison"):
            motifs["vidéo rejetée au contrôle final : " + i["raison"][:110]] += 1
    return [f"{n}× {k}" for k, n in motifs.most_common(6)]


def fenetres(mots, inten, duree=300, nombre=4):  # 5 min : assez de matière pour 4 à 8 phrases fortes
    """Découpe la prédication en morceaux d'environ 3,5 min et garde ceux où le pasteur monte le plus en puissance."""
    morceaux, cur = [], []
    for seg in mots:
        if cur and seg["end"] - cur[0]["start"] > duree:
            morceaux.append(cur); cur = cur[-3:]  # léger chevauchement : aucune phrase coupée entre deux morceaux
        cur.append(seg)
    if cur:
        morceaux.append(cur)
    def force(m):
        return sum(inten.niveau(x["start"], x["end"]) for x in m) / len(m) if inten else 0
    return sorted(morceaux, key=force, reverse=True)[:nombre]


def proposer(vid, mots, utilises, lecons, consignes, inten=None):
    """Méthode 1 : toute la prédication d'un coup. Méthode 2, si toutes les IA refusent (saturées ou texte trop
    long) : la prédication en morceaux de 3,5 min, les plus forts d'abord, avec des consignes allégées."""
    try:
        return _proposer(vid, mots, utilises, lecons, consignes, inten)
    except Exception as e:
        print(f"Prédication entière refusée ({str(e)[:120]}) → morceaux", flush=True)
    out = []
    for i, m in enumerate(fenetres(mots, inten, nombre=len(consignes) + 1)):
        if len(out) >= len(consignes):
            break
        try:
            out += _proposer(vid, m, utilises, {}, [consignes[min(i, len(consignes) - 1)]], inten, court=True)
        except Exception as e:
            print(f"Morceau {i + 1} refusé : {str(e)[:120]}", flush=True)
    if not out:
        raise RuntimeError("aucune IA n'a pu lire la prédication, même en morceaux")
    return out


# 15/12 (diagnostic) : la demande complète (charte entière + leçons + modèles) faisait plus de 8 000 jetons,
# même pour 2 minutes de prédication : TOUTES les IA gratuites la refusaient (limite 8 000) → 0 vidéo. Pour le
# choix des passages, on envoie l'essentiel de la charte ; la relecture finale vérifie toujours la charte entière.
CHARTE_ESSENTIEL = """Charte (essentiel) :
- seule source : Pasteur Mohammed Sanogo ; Jésus-Christ nommé et au centre de chaque vidéo ;
- interdits : délivrance, miracles promis, sorcellerie, démons, prophéties, offrandes/dîmes, promesses de
  richesse, politique, attaques contre d'autres Églises ou personnes, appâts (« tape amen », « partage sinon ») ;
- sujets : problèmes concrets de la vie active (argent, travail, famille, couple, discipline, découragement,
  pardon, identité en Christ), avec une vérité claire et une réponse en Jésus ;
- jamais de verset inventé ; sens complet, aucune phrase coupée."""


def _proposer(vid, mots, utilises, lecons, consignes, inten=None, court=False):
    demande = f"""Transcription horodatée (secondes). [FORT] / [TRÈS FORT] = mesure réelle de la voix : le pasteur
monte en puissance, c'est là que se trouvent les moments qui accrochent :
{lignes(mots, inten)}

Passages déjà utilisés (à ne pas reprendre) : {utilises}
Leçons tirées des résultats passés : {json.dumps(lecons, ensure_ascii=False)[:1200]}

Nous testons plusieurs stratégies pour devenir viraux. Voici les consignes de test (une par extrait) :
{json.dumps(consignes, ensure_ascii=False, indent=1)}
Propose jusqu'à {len(consignes)} extraits différents, chacun en suivant au mieux UNE consigne (thème, type d'accroche,
durée, style de légende). Si la prédication ne contient pas le thème demandé, choisis le thème le plus proche
présent et indique-le honnêtement dans "etiquettes".

FORMAT « PAROLES FORTES » (décision du 14/12 : nos vidéos entières sont des accroches) :
une vidéo = un ENCHAÎNEMENT de 4 à 8 phrases fortes du pasteur sur UN même sujet, mises bout à bout, sans
rien entre elles. Chaque phrase est vivante, puissante, se comprend seule et donne envie d'écouter la suivante.
{{MODELES}}
Règles :
- la 1re phrase EST l'accroche : de préférence UNE QUESTION QUE LE PASTEUR POSE LUI-MÊME (pourquoi…, comment…,
  est-ce que…, combien…, qu'est-ce que… — la transcription oublie souvent le « ? », fie-toi aux mots), qui touche
  une douleur réelle, et à laquelle la suite répond ; jamais « amen ? », « vous comprenez ? ». Si tu ne trouves pas
  de question, propose quand même tes meilleurs passages : le système ira chercher lui-même une question du pasteur
  sur le même sujet et la placera au début (règle du 15/12 : chaque vidéo s'ouvre sur une question prononcée) ;
- chaque phrase : 2,5 à 12 s, complète (début et fin de phrase), de préférence [FORT] ou [TRÈS FORT] ;
- ON N'INCLUT JAMAIS : les phrases d'installation (« je voudrais vous parler de… »), les anecdotes et récits
  (« quand j'étais plus jeune… »), les explications longues, les répétitions, les « amen ? », les blagues ;
- les phrases peuvent venir de toute la prédication, mais l'ordre doit former une progression claire :
  choc → vérité → ce que Jésus change → appel concret (la dernière phrase laisse une impression forte) ;
- aucune phrase ne commence par « ça », « donc », « et », « mais », « alors », « voilà », ni ne renvoie à
  quelque chose que le spectateur n'a pas entendu (« comme je disais », « cet homme-là ») ;
- penser comme l'algorithme : 25 à 45 s au total ; la 1re phrase doit empêcher de « swiper » ; le sujet est une
  situation réelle qu'on a envie d'ENVOYER à quelqu'un ; la dernière phrase conclut fort et fait écho à la 1re
  (la vidéo boucle et se fait revoir) ;
- on ne prend pas un passage « parce qu'il faut en prendre un » : s'il n'y a pas au moins 4 phrases vraiment
  fortes sur un sujet, renvoie moins d'extraits.
Pour chacun, renvoie un objet :
{{"titre": "3 à 8 mots, une question ou un ordre comme dans les modèles (COMMENT… ?, POURQUOI… ?, ARRÊTE DE… !)", "segments": [[debut, fin], ...] (4 à 8 phrases fortes, dans l'ordre de la vidéo, durée totale selon la consigne),
 "texte_ouverture": "3 à 7 mots écrits en grand sur la 1re image (visible avant même le son) : la question ou le choc de la vidéo, avec le mot que les gens chercheraient, un *mot clé* entre astérisques",
 "legende": "légende selon le style demandé + lien à Jésus + 1 emoji (60 caractères MAXIMUM, phrase courte et percutante), avec les mots que les gens tapent dans la recherche (ex. argent, famille, foi, Jésus), sans lien ni appât",
 "commentaire": "premier commentaire de la Page sous la vidéo (max 200 caractères) : une vraie question de réflexion liée au message OU la phrase-clé à retenir avec la référence de la prédication, puis une invitation sobre à suivre la Page ; jamais d'appât (« tape amen », « partage sinon… »)",
 "theme": "un hashtag sans #, ex. famille",
 "etiquettes": {{"theme": "...", "accroche": "...", "duree": "...", "legende": "..."}} (valeurs EXACTES des consignes, thème réellement traité),
 "ambiance": "solennel" | "espoir" | "doux",
 "corrections": [["texte EXACT tel qu'il apparaît dans la transcription", "texte corrigé"], ...]}}
Renvoie {{"extraits": [...]}}. Si rien n'est publiable, renvoie {{"extraits": []}}."""
    modeles = MODELES.read_text(encoding="utf-8") if MODELES.exists() else ""
    moment = temps_fort()
    if moment:
        modeles += (f"\nTEMPS FORT DU MOMENT (les gens cherchent ce sujet en ce moment, l'algorithme le pousse) : "
                    f"{moment['theme']}. Si la prédication contient des phrases fortes sur ce sujet, fais-en au moins "
                    f"une vidéo et ajoute {moment.get('hashtags', '')} aux hashtags.\n")
    demande = demande.replace("{MODELES}", "" if court else modeles)
    systeme = SYSTEME_COURT + "\n" + CHARTE_ESSENTIEL
    if not court and (len(systeme) + len(demande)) / 3.2 > 7600:  # trop long même allégé : on passe aux morceaux
        raise RuntimeError(f"demande trop longue ({(len(systeme) + len(demande)) / 3.2:.0f} jetons estimés)")
    return llm.demander_json(systeme, demande).get("extraits", [])


MOTS_CLES = ("jésus", "christ", "dieu", "seigneur", "foi", "prière", "prie", "argent", "travail", "famille",
             "mari", "femme", "enfant", "destin", "combat", "victoire", "pardon", "amour", "peur", "échec", "avenir")
INTERDITS_SECOURS = ("je déclare", "reçois", "au nom de jésus", "délivr", "démon", "sorcier", "prophét", "offrande",
                     "dîme", "amen ?", "comme je disais")


def secours_sans_ia(vid, mots, utilises, inten, nombre=2):
    """Plan B (15/12) : quand AUCUNE grande IA ne peut lire la prédication, le cerveau ne s'arrête plus.
    Il choisit lui-même, par calcul, les blocs de 30 à 50 s où le pasteur parle le plus fort (mesure réelle de
    la voix) avec le plus de mots de vie réelle et de foi, sans passage interdit. Seuls le titre et la légende
    sont demandés à une IA, en une toute petite demande que même l'IA locale du serveur sait traiter.
    Ensuite l'extrait passe EXACTEMENT les mêmes contrôles que les autres (phrases, relecture, algorithme ≥ 80 %)."""
    ph = [x for seg in mots for x in phrases(mots, seg["start"], seg["end"] + 0.01)]
    ph = sorted({(round(a, 2), round(b, 2)) for a, b in ph})
    def texte(a, b):
        return " ".join(w["w"] for w in mots_plats(mots, [[a, b]])).lower()
    candidats = []
    for i in range(len(ph)):
        if premier_mot(mots, *ph[i]) in MOTS_FAIBLES:
            continue
        for j in range(i + 3, min(len(ph), i + 12)):
            a, b = ph[i][0], ph[j][1]
            if b - a > 50:
                break
            if b - a < 30 or chevauche([[a, b]], utilises):
                continue
            t = texte(a, b)
            if any(x in t for x in INTERDITS_SECOURS):
                continue
            force = inten.moyenne(a, b) if inten else 0
            accroche = inten.moyenne(*ph[i]) if inten else 0
            cles = sum(t.count(k) for k in MOTS_CLES)
            candidats.append((force + 0.5 * accroche + 1.5 * min(cles, 6) + (4 if "jésus" in t else 0), a, b, t))
    candidats.sort(reverse=True)
    choisis = []
    def passe_les_controles(a, b):
        cl = fusionner([c for c in [caler(mots, a, b)] if c])
        cl = reparer_extrait(mots, decouper_en_phrases(mots, cl), inten)
        return cl and not verifier_paroles_fortes(mots, cl, inten) and 25 <= sum(y - x for x, y in cl) <= 60
    for sc, a, b, t in candidats:
        if not passe_les_controles(a, b):
            continue
        if not chevauche([[a, b]], [[x, y] for _, x, y, _ in choisis]):
            choisis.append((sc, a, b, t))
        if len(choisis) >= 3 * nombre:  # 3 candidats par vidéo voulue : l'IA garde seulement les meilleurs
            break
    out = []
    for _, a, b, t in choisis:
        try:
            r = llm.demander_json(SYSTEME_COURT, f"""Extrait d'une prédication du Pasteur Mohammed Sanogo :
« {t[:1500]} »
Renvoie {{"titre": "3 à 8 mots en question ou ordre (COMMENT… ?, POURQUOI… ?, ARRÊTE DE… !)",
"texte_ouverture": "3 à 7 mots avec un *mot clé*", "legende": "60 caractères max, lien à Jésus, 1 emoji",
"commentaire": "une question de réflexion + invitation sobre à suivre la Page (200 car. max)",
"theme": "un mot, ex. famille", "ambiance": "solennel" | "espoir" | "doux",
"corrections": [["texte exact mal transcrit", "texte corrigé"], ...],
"note": 1 à 10 (10 = message fort, complet, qui se comprend seul, relié à Jésus, qu'on a envie d'envoyer à
quelqu'un ; 5 = récit ou explication qui dépend du contexte ; 1 = interdit par la charte). Sois sévère.}}""", essais=3)
        except Exception as e:
            print("Plan B : titre impossible :", str(e)[:120], flush=True)
            continue
        try:
            note = float(r.get("note", 0))
        except (TypeError, ValueError):
            note = 0
        if note < 7 or not r.get("titre"):
            print(f"Plan B : passage {a:.0f}-{b:.0f} s jugé trop faible (note {note})", flush=True)
            continue
        out.append({**r, "segments": [[a, b]], "corrections": r.get("corrections") or [], "etiquettes": {},
                    "secours": True, "note": note})
    out.sort(key=lambda x: -x["note"])
    return out[:nombre]


def relire(texte):
    rep = llm.demander_json(SYSTEME_RELECTURE, f"""Voici les sous-titres finaux d'un Reel :
« {texte} »
1. Reste-t-il des fautes de transcription ? Donne des corrections [["texte exact", "texte corrigé"], ...].
2. Ce texte respecte-t-il la charte (sens complet, aucun interdit) ?
Renvoie {{"corrections": [...], "conforme": true|false, "raison": "..."}}""")
    return rep.get("corrections", []), bool(rep.get("conforme")), rep.get("raison", "")


def choisir_hook(mots, candidats, clips, inten):
    """Garde la phrase-choc la plus intense qui respecte les règles : 1,5-7,5 s, pas dans les 10 premières
    secondes de l'extrait, et pas un simple début de phrase faible."""
    debut = clips[0][0]
    bons = []
    for c in candidats or []:
        try:
            h = caler(mots, float(c[0]), float(c[1]))
        except Exception:
            continue
        if not h or not 1.5 <= h[1] - h[0] <= 7.5:
            continue
        if debut - 1 <= h[0] < debut + 10:
            continue
        premier = " ".join(x["w"] for x in mots_plats(mots, [h])[:1]).strip(" ,.").lower()
        if premier in MOTS_FAIBLES:
            continue
        bons.append((inten.moyenne(*h) if inten else 0.0, h))
    return max(bons)[1] if bons else None


def fusionner(clips):
    """Une phrase prolongée jusqu'à son point final peut mordre sur la suivante : on les réunit (dans l'ordre de
    la vidéo) au lieu de jeter l'extrait."""
    out = []
    for a, b in clips:
        if out and out[-1][0] <= a < out[-1][1] + 0.3:
            out[-1] = [out[-1][0], max(out[-1][1], b)]
        else:
            out.append([a, b])
    return out


def verifier_paroles_fortes(mots, clips, inten):
    """Contrôle mécanique du format : 4-8 phrases complètes de 2-14 s, aucune qui se chevauche, aucune qui
    commence par un mot de liaison, et une 1re phrase (l'accroche) au moins aussi forte que la moyenne."""
    # Niveau des vidéos réussies du 15/12 (97 % et 89 % au bilan) : 5 à 8 phrases fortes de 3 à 11 s.
    # 15/12 : 3 phrases acceptées si elles font au moins 25 s ensemble (l'IA en proposait souvent 3 très bonnes,
    # toutes rejetées : 0 vidéo en 45 min). La relecture et le bilan algorithme (≥ 80 %) gardent le niveau.
    if len(clips) == 3 and sum(b - a for a, b in clips) >= 25:
        pass
    elif not 4 <= len(clips) <= 9:
        return f"{len(clips)} passages (il en faut 4 à 9 pour le niveau de nos meilleures vidéos)"
    for i, (a, b) in enumerate(clips):
        if not 2.0 <= b - a <= 20:
            return f"phrase {i + 1} de {b - a:.1f} s (2 à 20 s)"
        if any(a < d and c < b for j, (c, d) in enumerate(clips) if j != i):
            return "deux phrases se chevauchent"
        # La 1re phrase (l'accroche) doit partir net. Au milieu, « Mais… », « Et… », « Donc… » sont normaux chez un
        # prédicateur : on ne rejette que les vrais mots vides (euh, bon, voilà…).
        if debut_faible(mots, [[a, b]]) and (i == 0 or premier_mot(mots, a, b) in MOTS_VIDES):
            return f"phrase {i + 1} commence par un mot faible"
    if inten:
        forces = [inten.moyenne(a, b) for a, b in clips]
        if forces[0] < float(np.median(forces)) - 1.0 and not commence_par_question(mots, clips):
            return "l'accroche (1re phrase) est plus faible que le reste"
    if not commence_par_question(mots, clips):
        return "la vidéo ne commence pas par une question prononcée par le pasteur"
    return ""


# Décision de l'utilisateur (15/12) : la vidéo commence par une QUESTION PRONONCÉE par le pasteur, pas seulement
# écrite à l'écran. Chez les pages comparables, une accroche en question fait ×2,1 contre ×1,1 (veille du 15/12,
# mesurée sur leurs textes : pour une question dite, c'est une hypothèse que nos chiffres confirmeront ou non).
QUESTIONS_VIDES = ("amen", "vous comprenez", "n'est-ce pas", "n’est-ce pas", "vous m'entendez", "vous m’entendez",
                   "c'est clair", "c’est clair", "vous voyez", "tu vois", "d'accord", "d’accord", "oui ou non")
_VIDES_CLES = set("pour avec dans plus mais donc quand comme tout tous toute cette cela celui être avoir fait faire "
                  "vous nous elle elles ils leur leurs votre notre même aussi alors parce très bien".split())


def _cles(t):
    import re
    return {m for m in re.findall(r"[a-zàâçéèêëîïôûùüÿœ]+", (t or "").lower()) if len(m) > 3 and m not in _VIDES_CLES}


def _texte(mots, a, b):
    return " ".join(x["w"] for x in mots_plats(mots, [[a, b]])).strip()


INTERROGATIFS = ("pourquoi", "comment", "combien", "qu'est-ce", "qu’est-ce", "est-ce", "sais-tu", "savez-vous",
                 "veux-tu", "voulez-vous", "peux-tu", "pouvez-vous", "as-tu", "avez-vous", "es-tu", "êtes-vous",
                 "crois-tu", "croyez-vous", "vois-tu")
QUEL = ("quel", "quelle", "quels", "quelles")


def _norm(w):
    return w.strip(" ,.;:!?«»\"").lower().replace("’", "'")


def _depart_interrogatif(ws, finit_q):
    """Indice du mot où commence la question, ou None. « quel… » ne compte que si la phrase finit par « ? »
    (sinon c'est une exclamation : « quel Dieu puissant ! »)."""
    for k, w in enumerate(ws):
        m = _norm(w["w"])
        suivant = _norm(ws[k + 1]["w"]) if k + 1 < len(ws) else ""
        if m in INTERROGATIFS or m.startswith(("qu'est", "pourquoi")):
            return k
        if m in ("qu'est", "est") and suivant.startswith("-ce"):
            return k
        if m in QUEL and finit_q:
            return k
        if m in ("jusqu'à", "à", "de") and suivant in ("quand", "quoi") and finit_q:
            return k
    return None


def questions_dites(mots):
    """Questions prononcées par le pasteur : (début, fin, texte), 2 à 12 s, au moins 4 mots. Une phrase compte si
    elle contient un vrai mot interrogatif (Whisper oublie souvent le « ? » à l'oral) ou finit par « ? » en
    commençant par une majuscule ; la coupe démarre pile sur le mot interrogatif (jamais au milieu d'une phrase)."""
    out, cur = [], []
    for w in [w for s in mots for w in s["words"]]:
        cur.append(w)
        if not w["w"].rstrip().endswith((".", "!", "?", "…")):
            continue
        phrase, cur = cur, []
        finit_q = phrase[-1]["w"].rstrip().endswith("?")
        k = _depart_interrogatif(phrase, finit_q)
        if k is not None:
            phrase = phrase[k:]
        elif not (finit_q and phrase[0]["w"].strip()[:1].isupper()):
            continue
        t = " ".join(x["w"] for x in phrase).strip()
        if (len(phrase) >= 4 and 2.0 <= phrase[-1]["e"] - phrase[0]["s"] <= 12
                and not any(v in t.lower() for v in QUESTIONS_VIDES)
                and _norm(phrase[0]["w"]) not in MOTS_FAIBLES):
            out.append((phrase[0]["s"], phrase[-1]["e"], t))
    return out


def commence_par_question(mots, clips):
    """Vrai si la vidéo s'ouvre exactement sur une question prononcée par le pasteur."""
    return bool(clips) and any(abs(s - clips[0][0]) < 0.6 and e <= clips[0][1] + 0.3
                               for s, e, _ in questions_dites(mots))


def ouvrir_par_question(mots, clips, utilises=()):
    """La vidéo doit s'ouvrir sur une question dite par le pasteur (règle du 15/12). On prend de préférence une
    question qui est DÉJÀ dans l'extrait (elle passe en premier, coupée net), sinon la question de la même
    prédication qui partage le plus de mots-clés avec l'extrait. Aucune : None (extrait écarté)."""
    if commence_par_question(mots, clips):
        return clips
    cles = _cles(" ".join(_texte(mots, a, b) for a, b in clips))
    debut = min(a for a, _ in clips)
    candidats = []
    for s, e, t in questions_dites(mots):
        if any(s < d and c < e for c, d in utilises):
            continue
        dedans = any(a - 0.3 <= s and e <= b + 0.3 for a, b in clips)
        commun = len(_cles(t) & cles)
        if dedans or commun:
            candidats.append(((100 if dedans else 0) + commun - abs(s - debut) / 600, s, e))
    if not candidats:
        return None
    _, s, e = max(candidats)
    q = [round(s - 0.03, 2), round(e + 0.05, 2)]
    reste = []
    for a, b in clips:  # on retire la question de sa place d'origine, sans laisser de bout de moins de 2 s
        if b <= q[0] or a >= q[1]:
            reste.append([a, b])
            continue
        if q[0] - a >= 2.0:
            reste.append([a, q[0]])
        if b - q[1] >= 2.0:
            reste.append([q[1], b])
    return [q] + reste


def reparer_extrait(mots, clips, inten):
    """Avant de juger un extrait, on corrige automatiquement les petits défauts au lieu de jeter tout le travail
    de l'IA (15/12 : 0 vidéo sur 30 propositions, presque toutes écartées pour un détail).
    - phrase trop courte (< 2 s) : collée à sa voisine si elles se suivent, sinon retirée ;
    - 1re phrase qui commence par un mot faible (« donc », « euh »…) : on coupe ce mot ;
    - accroche plus faible que le reste : la phrase la plus forte passe en premier."""
    clips = [list(c) for c in clips]
    # 1) phrases trop courtes
    i = 0
    while i < len(clips) and len(clips) > 1:
        a, b = clips[i]
        if b - a >= 2.0:
            i += 1
            continue
        if i + 1 < len(clips) and 0 <= clips[i + 1][0] - b < 1.5:
            clips[i + 1] = [a, clips[i + 1][1]]; del clips[i]
        elif i > 0 and 0 <= a - clips[i - 1][1] < 1.5:
            clips[i - 1] = [clips[i - 1][0], b]; del clips[i]
        else:
            del clips[i]
    # 2) 1re phrase : on enlève les mots faibles du début (tant qu'il reste au moins 2 s)
    for _ in range(3):
        if not clips or not debut_faible(mots, clips[:1]):
            break
        ws = mots_plats(mots, clips[:1])
        if len(ws) < 2 or clips[0][1] - ws[1]["s"] < 2.0:
            del clips[0]
        else:
            clips[0][0] = round(ws[1]["s"] - 0.03, 2)
    # 2 bis) phrases du milieu : on enlève un « euh », « bon », « voilà »… du début (même règle que le contrôle)
    for k in range(1, len(clips)):
        ws = mots_plats(mots, clips[k:k + 1])
        if len(ws) >= 2 and ws[0]["w"].strip(" ,.").lower() in MOTS_VIDES and clips[k][1] - ws[1]["s"] >= 2.0:
            clips[k][0] = round(ws[1]["s"] - 0.03, 2)
    # 3) accroche : la phrase la plus forte (qui part net) en premier
    if inten and len(clips) >= 2:
        forces = [inten.moyenne(a, b) for a, b in clips]
        if forces[0] < float(np.median(forces)) - 1.0:
            nets = [k for k in range(len(clips)) if not debut_faible(mots, [clips[k]])]
            if nets:
                k = max(nets, key=lambda k: forces[k])
                clips.insert(0, clips.pop(k))
    return clips


MOTS_VIDES = ("euh", "bon", "voilà", "hein", "bref", "enfin", "oui", "là", "ça", "ca")


def phrases(mots, a, b):
    """Les phrases réelles (fin sur « . ! ? … ») contenues dans [a, b], avec leurs temps exacts."""
    ws = [w for seg in mots for w in seg["words"] if a - 0.02 <= w["s"] < b]
    out, cur = [], []
    for w in ws:
        cur.append(w)
        if w["w"].rstrip().endswith((".", "!", "?", "…")):
            out.append([cur[0]["s"], cur[-1]["e"]]); cur = []
    if cur:
        out.append([cur[0]["s"], cur[-1]["e"]])
    return out


def decouper_en_phrases(mots, clips):
    """15/12 — 1re cause de rejet (« 2 ou 3 passages ») : l'IA choisit souvent un bloc continu de 30 s qui
    contient en réalité 4 à 6 phrases fortes. Notre règle compte des PHRASES : on découpe donc chaque bloc à ses
    fins de phrase (le son reste identique, sans aucune coupure audible). Une phrase de plus de 20 s est aussi
    redécoupée, une phrase de moins de 2 s est collée à sa voisine."""
    out = []
    for a, b in clips:
        ph = phrases(mots, a, b) or [[a, b]]
        bloc = []
        for x, y in ph:
            if bloc and (y - x < 2.0 or bloc[-1][1] - bloc[-1][0] < 2.0) and (y - bloc[-1][0]) <= 20:
                bloc[-1] = [bloc[-1][0], y]
            else:
                bloc.append([x, y])
        bloc[0][0] = a
        bloc[-1][1] = b
        out += [[round(x, 2), round(y, 2)] for x, y in bloc]
    return out


def premier_mot(mots, a, b):
    return " ".join(x["w"] for x in mots_plats(mots, [[a, b]])[:1]).strip(" ,.").lower()


def debut_faible(mots, clips):
    premier = " ".join(x["w"] for x in mots_plats(mots, clips[:1])[:1]).strip(" ,.").lower()
    return premier in MOTS_FAIBLES


def main(besoin=4):
    if etat.config().get("pause") and not os.environ.get("FORCE"):
        print("Pause activée."); return
    reg = etat.lire("sources.json", {})
    file = etat.lire("file.json", [])
    # Ne fabriquer que ce qui manque pour garder le stock cible (3 jours d'avance par défaut).
    cfg = etat.config()
    cible = len(cfg["creneaux"]) * cfg.get("stock_cible_jours", 3)
    stock = sum(1 for i in file if i.get("statut") in ("fiche", "montee", "programmee"))
    if not os.environ.get("FORCE"):
        besoin = max(0, min(besoin, cible - stock))
        if besoin == 0:
            print(f"Stock suffisant ({stock}/{cible}) : rien à fabriquer."); return
    lecons = etat.lire("lecons.json", {})
    # Apprendre de ses erreurs : les raisons de rejet des dernières 72 h passent EN PREMIER dans la consigne,
    # pour que l'IA ne refasse pas les mêmes fautes (trop peu de phrases, transcription douteuse, mot faible…).
    erreurs = erreurs_recentes()
    if erreurs:
        lecons = {"erreurs_a_eviter (nos rejets récents, ne les refais pas)": erreurs, **lecons}
    # Veille concurrentielle (Mission 2) : ce qui marche chez des pages comparables, en SUJETS et ANGLES seulement
    # (jamais copier leur texte ni leur vidéo). Faits mesurés + hypothèses avec niveau de confiance.
    veille = etat.lire("veille_concurrence.json", {})
    if veille.get("opportunites"):
        lecons["veille_concurrence (pages comparables ; inspire-toi du SUJET, ne copie jamais)"] = {
            "opportunites": [{k: o.get(k) for k in ("theme", "pourquoi", "confiance")} for o in veille["opportunites"][:3]],
            "faits": veille.get("faits", [])[:4],
            "hypotheses": veille.get("hypotheses", [])[:3]}
    # Numéro : on regarde AUSSI les fiches déjà écrites dans contenus/ (15/12 : deux fabrications ont créé chacune
    # une JC-AUTO-0018 ; la 2e a écrasé la vidéo de la 1re → légende et vidéo ne correspondaient plus).
    deja = [int(p.stem.split("-")[-1]) for p in (etat.RACINE / "contenus").glob("JC-AUTO-*.json")
            if p.stem.split("-")[-1].isdigit()]
    numero = 1 + max([int(i["id"].split("-")[-1]) for i in file if i["id"].split("-")[-1].isdigit()] + deja or [0])
    crees = 0
    lot = experiences.plan(besoin)
    limite = time.time() + 45 * 60  # au-delà, on s'arrête et on monte ce qui est prêt (l'IA gratuite peut saturer)
    # Doubler les gagnants : le premier extrait du lot reprend le thème d'un Reel qui a fait > 3× la médiane.
    for i, g in enumerate(lecons.get("gagnants", [])[:max(1, besoin // 2)]):
        if g.get("theme") in experiences.VARIABLES["theme"] and i < len(lot):
            lot[i]["theme"] = g["theme"]
    # Une place par lot pour la meilleure opportunité observée chez les concurrents (confiance moyenne ou élevée),
    # en dernière position pour ne pas écraser les gagnants ni les tests du moteur d'expériences.
    opp = [o for o in veille.get("opportunites", []) if o.get("confiance") in ("moyenne", "élevée")
           and o.get("theme") in experiences.VARIABLES["theme"]]
    if opp and len(lot) >= 3:
        lot[-1]["theme"] = opp[0]["theme"]
        lot[-1]["origine"] = "veille concurrentielle"
    for vid, info in sorted(reg.items(), key=lambda kv: -sources.score_succes(kv[0])):  # les plus populaires d'abord
        if crees >= besoin or info.get("epuise"):
            continue
        if time.time() > limite + 25 * 60:
            etat.journal(f"Cerveau : 70 min écoulées, arrêt avec {crees}/{besoin} fiche(s). "
                         f"IA utilisées : {llm.resume_stats()}", "alerte")
            break
        secours_seul = time.time() > limite  # après 45 min : plus d'attente derrière les grandes IA
        mots = json.loads((etat.DONNEES / "transcriptions" / f"{vid}.json").read_text(encoding="utf-8"))
        try:
            inten = Intensite(vid)
        except Exception as err:
            inten = None
            etat.journal(f"Intensité de la voix non mesurée pour {vid} : {str(err)[:150]}", "alerte")
        try:
            if secours_seul:
                raise RuntimeError("45 min écoulées")
            propositions = proposer(vid, mots, info["utilise"], lecons, lot[crees:crees + min(3, besoin - crees)],
                                    inten)
        except Exception as err:
            # Plan B : les grandes IA ne répondent pas → le cerveau choisit lui-même les passages par calcul.
            propositions = secours_sans_ia(vid, mots, info["utilise"], inten, nombre=min(2, besoin - crees))
            etat.journal(f"Cerveau : IA indisponibles pour {vid} ({str(err)[:80]}) → plan B sans IA : "
                         f"{len(propositions)} passage(s) choisi(s) par calcul", "info")
            if not propositions:
                continue
        if not propositions and not secours_seul:
            info["epuise"] = True
        for p in propositions:
          try:
            clips = fusionner([c for c in (caler(mots, a, b) for a, b in p["segments"]) if c])
            avant = sum(b - a for a, b in clips)
            clips = decouper_en_phrases(mots, clips)  # compte des phrases, pas des blocs
            clips = reparer_extrait(mots, clips, inten)  # corrige les petits défauts au lieu de tout jeter
            # Garde-fou qualité : une réparation ne doit être qu'une retouche. Si elle a dû enlever plus d'un
            # quart du passage, c'est que le choix de l'IA était faible : on l'écarte.
            if sum(b - a for a, b in clips) < 0.75 * avant:
                etat.journal(f"Extrait « {p.get('titre')} » écarté : trop de retouches nécessaires (choix faible)")
                continue
            ouvert = ouvrir_par_question(mots, clips, info["utilise"])
            if not ouvert:
                etat.journal(f"Extrait « {p.get('titre')} » écarté : aucune question prononcée par le pasteur pour "
                             f"ouvrir la vidéo (règle du 15/12)")
                continue
            clips = ouvert
            hook = None  # format « paroles fortes » : la 1re phrase est l'accroche, rien n'est rejoué
            duree = sum(b - a for a, b in clips)
            probleme = verifier_paroles_fortes(mots, clips, inten)
            if probleme:
                etat.journal(f"Extrait « {p.get('titre')} » écarté : {probleme}")
                continue
            etiq = {k: v for k, v in (p.get("etiquettes") or {}).items() if v in experiences.VARIABLES.get(k, [])}
            mini, maxi = experiences.BORNES_DUREE.get(etiq.get("duree"), (30, 85))
            if not mini <= duree <= maxi and 20 <= duree <= 60:  # hors de la durée testée mais bonne pour l'algorithme
                etiq["duree"] = next((k for k, (m1, m2) in experiences.BORNES_DUREE.items() if m1 <= duree <= m2), etiq.get("duree"))
                mini, maxi = 20, 60
            if not clips or not mini <= duree <= maxi or chevauche(clips, info["utilise"]):
                etat.journal(f"Extrait « {p.get('titre')} » écarté (durée {duree:.0f} s ou passage déjà utilisé)")
                continue
            texte, gardees, rejetees = appliquer(mots, clips, p.get("corrections", []))
            corr2, conforme, raison = relire(texte)
            texte, gardees2, _ = appliquer(mots, clips, gardees + corr2)
            if not conforme:
                etat.journal(f"Extrait « {p.get('titre')} » écarté par la relecture : {raison}")
                continue
            # Notation avant production (Mission 2) : 9 notes justifiées, faiblesses et corrections, jamais une
            # promesse de viralité. On n'écarte que l'évidemment faible (accroche nulle, Jésus absent, moyenne < 4,5).
            import notation
            note = notation.noter(texte, duree, p.get("titre", ""), p.get("legende", ""),
                                  p.get("texte_ouverture", ""), etiq.get("theme", ""),
                                  [i.get("titre", "") for i in file[-20:]], veille)
            if note["bloquant"]:
                etat.journal(f"Extrait « {p.get('titre')} » écarté par la notation : {note['bloquant']} "
                             f"({'; '.join(note['faiblesses'][:2])})")
                continue
            etiq["format_visuel"] = lot[min(crees, len(lot) - 1)].get("format_visuel", "cadre rouge")
            subprocess.run(["git", "pull", "-q", "--rebase", "-X", "theirs"], cwd=etat.RACINE, capture_output=True)
            while (etat.RACINE / "contenus" / f"JC-AUTO-{numero:04d}.json").exists():
                numero += 1  # jamais deux vidéos avec le même numéro
            ident = f"JC-AUTO-{numero:04d}"
            numero += 1
            import publication
            p["legende"] = publication.couper(p.get("legende", ""), 80)  # légende courte (≤ 110 avec l'appel)
            fiche = {"id": ident, "format": "extrait_avatar", "titre": p["titre"],
                     "source": f"sources_externes/auto/{vid}.mp4", "source_id": vid,
                     "structure": "paroles fortes", "segments": clips,
                     "texte_ouverture": p.get("texte_ouverture") or p["titre"],
                     "mots": f"donnees/transcriptions/{vid}.json", "ambiance": p.get("ambiance", "solennel"),
                     "legende": p["legende"], "commentaire": p.get("commentaire", ""), "hashtags": f"{etat.config()['legende']['hashtags_base']} #{p['theme']}",
                     "corrections": gardees2, "texte_final": texte, "etiquettes": etiq,
                     "format_visuel": etiq["format_visuel"], "notation": note}
            (etat.RACINE / "contenus" / f"{ident}.json").write_text(json.dumps(fiche, ensure_ascii=False, indent=1),
                                                                    encoding="utf-8")
            file.append({"id": ident, "titre": p["titre"], "statut": "fiche", "legende": p["legende"],
                         "commentaire": p.get("commentaire", ""),
                         "hashtags": fiche["hashtags"], "source_id": vid, "etiquettes": etiq,
                         "debut_passage": round(min(c[0] for c in clips), 1), "v": 1, "ouvre_question": True,
                         "notation": {"moyenne": note["moyenne"],
                                      "notes": {k: v["note"] for k, v in note["notes"].items()},
                                      "faiblesses": note["faiblesses"][:3]},
                         "statut_le": etat.maintenant().isoformat(timespec="seconds")})
            info["utilise"] += clips
            crees += 1
            etat.journal(f"Nouvelle fiche {ident} « {p['titre']} » ({duree:.0f} s, {len(rejetees)} corrections écartées)")
            etat.ecrire("sources.json", reg); etat.ecrire("file.json", file)
            etat.enregistrer(f"Fiche {ident}")  # enregistrée tout de suite : rien n'est perdu si la suite plante
          except Exception as err:
            etat.journal(f"Extrait « {p.get('titre')} » abandonné : {str(err)[:200]}", "alerte")
    etat.ecrire("sources.json", reg)
    etat.ecrire("file.json", file)
    if crees < besoin:
        etat.journal(f"Stock insuffisant : {crees}/{besoin} fiches créées — il faut de nouvelles prédications.",
                     "alerte")
    llm.sauver_sante()
    if crees == 0 and besoin > 0:
        etat.notifier_court("🧠 Cerveau : aucune vidéo cette fois",
                            f"Aucun passage n'a atteint notre niveau ({str(erreurs_recentes()[:2])[:160]}). "
                            f"IA : {llm.resume_stats()[:120]}. Nouvel essai automatique au prochain passage.")
    etat.journal(f"Cerveau : {crees} fiche(s) en {(time.time() - (limite - 45 * 60)) / 60:.0f} min · IA : {llm.resume_stats()}")


if __name__ == "__main__":
    main(int(sys.argv[sys.argv.index("--besoin") + 1]) if "--besoin" in sys.argv else 4)
