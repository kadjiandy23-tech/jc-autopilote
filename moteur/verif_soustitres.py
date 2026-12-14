"""Vérifie les sous-titres d'une ou plusieurs fiches extrait_avatar avant rendu.

Usage : PYTHONIOENCODING=utf-8 py -3.14 studio/verif_soustitres.py contenus/JC-xx*.json
Affiche, pour chaque fiche, les corrections qui ne se sont pas appliquées (doit être []) puis le texte final
(accroche + segments) tel qu'il apparaîtra à l'écran.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from extrait_avatar import apply_corrections  # noqa: E402

for cfgp in sys.argv[1:]:
    cfg = json.loads(Path(cfgp).read_text(encoding="utf-8"))
    clips = ([cfg["hook"]["src"]] if cfg.get("hook") else []) + cfg["segments"]
    words = json.loads(Path(cfg["mots"]).read_text(encoding="utf-8"))
    allw = []
    for a, b in clips:
        allw += [dict(w=w["w"], s=w["s"], e=w["e"]) for seg in words for w in seg["words"] if a - 0.02 <= w["s"] < b]
    m = []
    for w in allw:
        if m and (w["w"][:1] in "'’" or m[-1]["w"][-1:] in "'’"):
            m[-1] = dict(m[-1], w=m[-1]["w"] + w["w"], e=w["e"])
        else:
            m.append(w)
    non_appliquees = []
    for old, new in cfg.get("corrections", []):
        avant = " ".join(x["w"] for x in m)
        m = apply_corrections(m, [[old, new]])
        if " ".join(x["w"] for x in m) == avant:
            non_appliquees.append(old)
    print("=====", cfg["id"], "NON APPLIQUEES:", non_appliquees)
    print(" ".join(x["w"] for x in m))
