"""Diagnostic (15/12) : pourquoi l'IA ne propose aucun extrait ? Lit UNE prédication jamais utilisée et affiche
la réponse brute de l'IA (prédication entière puis 1er morceau). Ne modifie rien."""
import json
import sys

import etat
import llm
import selection as S

vid = sys.argv[1] if len(sys.argv) > 1 else "fb_1717555723153978"
mots = json.loads((etat.DONNEES / "transcriptions" / f"{vid}.json").read_text(encoding="utf-8"))
print("Segments :", len(mots), "| durée :", round(mots[-1]["end"]), "s")
print("Questions détectées :", [q[2][:80] for q in S.questions_dites(mots)][:8])
consignes = [{"theme": "argent", "accroche": "question", "duree": "30-45 s", "legende": "question"}]
for court, m in ((False, mots), (True, S.fenetres(mots, None, nombre=1)[0])):
    print("\n==== court =", court, "| segments :", len(m))
    try:
        orig = llm.demander_json
        brut = {}
        def espion(s, u, essais=6):
            rep = orig(s, u, essais)
            brut["rep"] = rep
            return rep
        llm.demander_json = espion
        ex = S._proposer(vid, m, [], {}, consignes, None, court=court)
        llm.demander_json = orig
        print("Modèle :", llm.dernier_modele)
        print("Réponse :", json.dumps(brut.get("rep"), ensure_ascii=False)[:2500])
        for p in ex:
            clips = S.fusionner([c for c in (S.caler(mots, a, b) for a, b in p["segments"]) if c])
            clips = S.decouper_en_phrases(mots, clips)
            clips = S.reparer_extrait(mots, clips, None)
            o = S.ouvrir_par_question(mots, clips)
            print("  →", p.get("titre"), "| ouverture question :", S._texte(mots, *o[0]) if o else "AUCUNE",
                  "| contrôle :", S.verifier_paroles_fortes(mots, o or clips, None) or "OK")
    except Exception as e:
        llm.demander_json = orig
        print("ERREUR :", str(e)[:600])
