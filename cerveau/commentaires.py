"""Commentaires Facebook de la Page (consigne du 30/12/2026).

On ne répond PAS par principe : seulement aux commentaires importants (question, demande de prière, détresse)
ou pour atteindre le défi hebdomadaire « Répondre à N commentaires » (donnees/defis.json).

  python cerveau/commentaires.py lister    -> Make (route « lister_commentaires ») -> donnees/commentaires.json
  python cerveau/commentaires.py repondre  -> envoie à Make les réponses "a_envoyer" de donnees/reponses.json

Les réponses sont rédigées par Claude (tâche cloud du matin) dans donnees/reponses.json :
  [{"comment_id": "...", "post_id": "...", "auteur": "...", "commentaire": "...", "message": "...", "statut": "a_envoyer"}]
"""
import datetime as dt
import sys

import requests

import etat

PAGE_ID = "580484165146240"


def lister(nb_posts=8):
    r = requests.post(etat.secret("MAKE_WEBHOOK_URL"), timeout=120,
                      json={"type": "lister_commentaires", "nb_posts": str(nb_posts)})
    r.raise_for_status()
    faits = {x["comment_id"] for x in etat.lire("reponses.json", []) if x.get("statut") in ("envoye", "a_envoyer")}
    limite = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=10)).isoformat()
    out = []
    for ligne in r.text.splitlines():
        p = ligne.split("§", 5)
        if len(p) < 6 or not p[1]:
            continue
        post, cid, de_id, de, quand, texte = p
        if de_id == PAGE_ID or cid in faits or (quand and quand < limite) or not texte.strip():
            continue
        out.append({"comment_id": cid, "post_id": post, "auteur": de, "date": quand, "commentaire": texte.strip()})
    etat.ecrire("commentaires.json", {"lu_le": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
                                      "a_examiner": out})
    print(len(out), "commentaires à examiner")


def repondre():
    rep = etat.lire("reponses.json", [])
    defis = etat.lire("defis.json", {})
    n = 0
    for x in rep:
        if x.get("statut") != "a_envoyer" or not x.get("message") or not x.get("comment_id"):
            continue
        try:
            r = requests.post(etat.secret("MAKE_WEBHOOK_URL"), timeout=120, json={
                "type": "repondre_commentaire", "comment_id": x["comment_id"], "message": x["message"]})
            if r.status_code >= 300 or not r.text.startswith("ok"):
                raise RuntimeError(f"{r.status_code} {r.text[:150]}")
            x["statut"], x["envoye_le"] = "envoye", dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")
            n += 1
        except Exception as e:
            x["statut"], x["erreur"] = "echec", str(e)[:200]
            etat.journal(f"Réponse au commentaire {x['comment_id']} impossible : {str(e)[:150]}", "alerte")
    if n and defis.get("taches", {}).get("reponses_commentaires"):
        t = defis["taches"]["reponses_commentaires"]
        t["fait_par_le_systeme"] = t.get("fait_par_le_systeme", 0) + n
        etat.ecrire("defis.json", defis)
    etat.ecrire("reponses.json", rep)
    if n:
        etat.journal(f"Commentaires : {n} réponse(s) publiée(s) sur la Page")
    print(n, "réponse(s) envoyée(s)")


if __name__ == "__main__":
    {"lister": lister, "repondre": repondre}[sys.argv[1]]()
