"""Agent sélection (le cerveau éditorial).

Pour chaque prédication transcrite pas encore épuisée : l'IA choisit 1 à 3 passages (~55-75 s, sens complet,
Jésus au centre, charte respectée), écrit l'accroche, la légende, le thème, et corrige les erreurs de transcription.
Chaque fiche est ensuite vérifiée mécaniquement (corrections réellement appliquées, durée, segments non réutilisés)
puis relue une seconde fois par l'IA. Une fiche qui échoue est écartée, jamais montée.

Usage : python cerveau/selection.py [--besoin 4]
"""
import json
import os
import sys

import etat
import experiences
import llm

sys.path.insert(0, str(etat.RACINE / "moteur"))
from extrait_avatar import apply_corrections  # noqa: E402

CHARTE = (etat.DONNEES / "CHARTE_CONTENUS.md").read_text(encoding="utf-8")[:9000]

SYSTEME = """Tu es le responsable éditorial de la Page Facebook « Jeune Chrétien » (Côte d'Ivoire, jeunes adultes).
Tu découpes des extraits de prédications du Pasteur Mohammed Sanogo en Reels d'environ une minute.
Règles absolues :
- sens complet : l'extrait se comprend seul, du début à la fin ; il ne coupe jamais une phrase ;
- relier explicitement le message à Jésus (dans l'extrait ou la légende) ;
- vie réelle : argent, travail, famille, discipline, découragement, pureté, foi au quotidien ;
- interdits : passages de délivrance, prophéties ou déclarations (« je déclare… », « au nom de Jésus, reçois… »),
  attaques contre d'autres églises ou religions, politique, collectes d'argent ;
- les sous-titres doivent être en français correct : corrige chaque erreur de transcription (noms bibliques,
  mots déformés) sans changer le sens de ce que dit le pasteur.
Charte de la Page :
""" + CHARTE


def lignes(mots):
    return "\n".join(f"{s['start']:.1f}-{s['end']:.1f} {s['text']}" for s in mots)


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


def proposer(vid, mots, utilises, lecons, consignes):
    demande = f"""Transcription horodatée (secondes) :
{lignes(mots)}

Passages déjà utilisés (à ne pas reprendre) : {utilises}
Leçons tirées des résultats passés : {json.dumps(lecons, ensure_ascii=False)[:3000]}

Nous testons plusieurs stratégies pour devenir viraux. Voici les consignes de test (une par extrait) :
{json.dumps(consignes, ensure_ascii=False, indent=1)}
Propose jusqu'à {len(consignes)} extraits différents, chacun en suivant au mieux UNE consigne (thème, type d'accroche,
durée, style de légende). Si la prédication ne contient pas le thème demandé, choisis le thème le plus proche
présent et indique-le honnêtement dans "etiquettes". Les 3 premières secondes doivent arrêter le pouce.
Pour chacun, renvoie un objet :
{{"titre": "3 à 6 mots", "segments": [[debut, fin], ...] (durée totale selon la consigne, coupes entre deux phrases),
 "hook": {{"src": [debut, fin] (2 à 6 s, la phrase la plus forte, prise dans l'extrait), "txt": "texte d'accroche court selon le type demandé, un *mot clé* entre astérisques"}},
 "legende": "légende selon le style demandé + lien à Jésus + 1 emoji (max 140 caractères)",
 "theme": "un hashtag sans #, ex. famille",
 "etiquettes": {{"theme": "...", "accroche": "...", "duree": "...", "legende": "..."}} (valeurs EXACTES des consignes, thème réellement traité),
 "ambiance": "solennel" | "espoir" | "doux",
 "corrections": [["texte EXACT tel qu'il apparaît dans la transcription", "texte corrigé"], ...]}}
Renvoie {{"extraits": [...]}}. Si rien n'est publiable, renvoie {{"extraits": []}}."""
    return llm.demander_json(SYSTEME, demande).get("extraits", [])


def relire(texte):
    rep = llm.demander_json(SYSTEME, f"""Voici les sous-titres finaux d'un Reel :
« {texte} »
1. Reste-t-il des fautes de transcription ? Donne des corrections [["texte exact", "texte corrigé"], ...].
2. Ce texte respecte-t-il la charte (sens complet, aucun interdit) ?
Renvoie {{"corrections": [...], "conforme": true|false, "raison": "..."}}""")
    return rep.get("corrections", []), bool(rep.get("conforme")), rep.get("raison", "")


def main(besoin=4):
    if etat.config().get("pause") and not os.environ.get("FORCE"):
        print("Pause activée."); return
    reg = etat.lire("sources.json", {})
    file = etat.lire("file.json", [])
    lecons = etat.lire("lecons.json", {})
    numero = 1 + max([int(i["id"].split("-")[-1]) for i in file if i["id"].split("-")[-1].isdigit()] or [0])
    crees = 0
    lot = experiences.plan(besoin)
    # Doubler les gagnants : le premier extrait du lot reprend le thème d'un Reel qui a fait > 3× la médiane.
    for i, g in enumerate(lecons.get("gagnants", [])[:max(1, besoin // 2)]):
        if g.get("theme") in experiences.VARIABLES["theme"] and i < len(lot):
            lot[i]["theme"] = g["theme"]
    for vid, info in reg.items():
        if crees >= besoin or info.get("epuise"):
            continue
        mots = json.loads((etat.DONNEES / "transcriptions" / f"{vid}.json").read_text(encoding="utf-8"))
        try:
            propositions = proposer(vid, mots, info["utilise"], lecons, lot[crees:crees + min(3, besoin - crees)])
        except Exception as err:
            etat.journal(f"Cerveau indisponible pour {vid} : {err}", "erreur")
            continue
        if not propositions:
            info["epuise"] = True
        for p in propositions:
          try:
            clips = [c for c in (caler(mots, a, b) for a, b in p["segments"]) if c]
            hook = caler(mots, *p["hook"]["src"])
            duree = sum(b - a for a, b in clips)
            etiq = {k: v for k, v in (p.get("etiquettes") or {}).items() if v in experiences.VARIABLES.get(k, [])}
            mini, maxi = experiences.BORNES_DUREE.get(etiq.get("duree"), (30, 85))
            if not clips or not hook or not mini <= duree <= maxi or chevauche(clips, info["utilise"]):
                etat.journal(f"Extrait « {p.get('titre')} » écarté (durée {duree:.0f} s ou passage déjà utilisé)")
                continue
            texte, gardees, rejetees = appliquer(mots, [hook] + clips, p.get("corrections", []))
            corr2, conforme, raison = relire(texte)
            texte, gardees2, _ = appliquer(mots, [hook] + clips, gardees + corr2)
            if not conforme:
                etat.journal(f"Extrait « {p.get('titre')} » écarté par la relecture : {raison}")
                continue
            etiq["format_visuel"] = lot[min(crees, len(lot) - 1)].get("format_visuel", "cadre rouge")
            ident = f"JC-AUTO-{numero:04d}"
            numero += 1
            fiche = {"id": ident, "format": "extrait_avatar", "titre": p["titre"],
                     "source": f"sources_externes/auto/{vid}.mp4", "source_id": vid,
                     "hook": {"src": hook, "txt": p["hook"]["txt"]}, "segments": clips,
                     "mots": f"donnees/transcriptions/{vid}.json", "ambiance": p.get("ambiance", "solennel"),
                     "legende": p["legende"], "hashtags": f"{etat.config()['legende']['hashtags_base']} #{p['theme']}",
                     "corrections": gardees2, "texte_final": texte, "etiquettes": etiq,
                     "format_visuel": etiq["format_visuel"]}
            (etat.RACINE / "contenus" / f"{ident}.json").write_text(json.dumps(fiche, ensure_ascii=False, indent=1),
                                                                    encoding="utf-8")
            file.append({"id": ident, "titre": p["titre"], "statut": "fiche", "legende": p["legende"],
                         "hashtags": fiche["hashtags"], "source_id": vid, "etiquettes": etiq})
            info["utilise"] += clips
            crees += 1
            etat.journal(f"Nouvelle fiche {ident} « {p['titre']} » ({duree:.0f} s, {len(rejetees)} corrections écartées)")
          except Exception as err:
            etat.journal(f"Extrait « {p.get('titre')} » abandonné : {str(err)[:200]}", "alerte")
    etat.ecrire("sources.json", reg)
    etat.ecrire("file.json", file)
    if crees < besoin:
        etat.journal(f"Stock insuffisant : {crees}/{besoin} fiches créées — il faut de nouvelles prédications.",
                     "alerte")


if __name__ == "__main__":
    main(int(sys.argv[sys.argv.index("--besoin") + 1]) if "--besoin" in sys.argv else 4)
