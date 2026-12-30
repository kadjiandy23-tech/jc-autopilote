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
ADMIN = ("koudou guy armel", "andy-k")  # comptes de l'administrateur : jamais de réponse


def _reste_defi():
    d = etat.lire("defis.json", {})
    t = d.get("taches", {}).get("reponses_commentaires") or {}
    if d.get("fin") and dt.date.fromisoformat(d["fin"]) < dt.date.today():
        return int(t.get("objectif") or 0)  # semaine pas encore relue : on vise l'objectif reconduit
    return max(0, int(t.get("objectif") or 0) - int(t.get("fait") or 0) - int(t.get("fait_par_le_systeme") or 0))


def lister(nb_posts=None):
    """Petite lecture (8 dernières publications) chaque jour ; grande lecture (60 publications, jusqu'à 6 mois)
    quand le défi demande plus de réponses que la réserve de commentaires déjà trouvés."""
    ancien = etat.lire("commentaires.json", {}).get("a_examiner", [])
    faits = {x["comment_id"] for x in etat.lire("reponses.json", []) if x.get("statut") in ("envoye", "a_envoyer")}
    reserve = [c for c in ancien if c["comment_id"] not in faits and not any(a in c.get("auteur", "").lower() for a in ADMIN)]
    reste = _reste_defi()
    if nb_posts is None and reste <= len(reserve):
        print("défi déjà couvert par la réserve (", len(reserve), ") : pas de lecture, crédits Make économisés")
        return
    grand = False  # les grandes lectures coûtent ~1 crédit Make par publication : seulement à la main (nb explicite)
    nb = nb_posts or 6
    r = requests.post(etat.secret("MAKE_WEBHOOK_URL"), timeout=300,
                      json={"type": "lister_commentaires", "nb_posts": str(nb)})
    r.raise_for_status()
    limite = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=183 if (grand or nb > 8) else 30)).isoformat()
    vus = {c["comment_id"] for c in reserve}
    for ligne in r.text.splitlines():
        p = ligne.split("§", 5)
        if len(p) < 6 or not p[1]:
            continue
        post, cid, de_id, de, quand, texte = p
        if de_id == PAGE_ID or any(a in de.lower() for a in ADMIN) or cid in faits or cid in vus or (quand and quand < limite) or not texte.strip():
            continue
        vus.add(cid)
        reserve.append({"comment_id": cid, "post_id": post, "auteur": de, "date": quand, "commentaire": texte.strip()})
    reserve.sort(key=lambda c: c.get("date") or "", reverse=True)
    etat.ecrire("commentaires.json", {"lu_le": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
                                      "lecture": f"{nb} publications", "reste_defi": reste, "a_examiner": reserve})
    print(len(reserve), "commentaires à examiner (lecture de", nb, "publications, défi restant", reste, ")")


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
    if sys.argv[1] == "lister":
        lister(int(sys.argv[2]) if len(sys.argv) > 2 else None)
    else:
        repondre()
