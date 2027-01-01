"""Publication autonome de la grille du jour (nouvelle DA du 29/12/2026), appelée chaque minute par publication.py.

contenus_jour/<AAAA-MM-JJ>/plan.json (écrit par editorial.py) contient 4 publications :
  - texte / photo_admin : à l'heure dite, envoi au scénario Make (même webhook que les Reels) avec "type": "photo" ;
    Make publie la photo sur la Page Facebook et sur Instagram. Activé seulement si config["make_photos"] est vrai
    (le scénario Make doit d'abord savoir traiter "type": "photo").
  - video_mara : dès que la vidéo est montée (videos_mara/<id>/<id>.mp4), elle entre dans file.json au créneau du
    plan ; publication.py l'envoie ensuite à Make comme tous les Reels.
Un plan n'est publié que si son statut est « valide » ou « auto ». L'état des envois est dans donnees/jour_envois.json.
"""
from datetime import datetime, timedelta
from pathlib import Path

import requests

import etat

ROOT = Path(__file__).resolve().parent.parent
BRUT = "https://raw.githubusercontent.com/kadjiandy23-tech/jc-autopilote/main/"
REL = "https://github.com/kadjiandy23-tech/jc-autopilote/releases/download/videos/"  # vidéos compressées (montage_mara.yml)


def _plan(jour):
    p = ROOT / "contenus_jour" / jour.isoformat() / "plan.json"
    import json
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _texte(pub):
    tags = pub.get("hashtags") or []
    return (pub.get("legende", "").strip() + "\n\n" + " ".join(tags if isinstance(tags, list) else [tags])).strip()


def _video_dans_la_file(plan, pub, cfg):
    vid = pub["id"]
    mp4 = ROOT / "videos_mara" / vid / f"{vid}.mp4"
    file = etat.lire("file.json", [])
    if any(i["id"] == vid for i in file) or not mp4.exists():
        return False
    h, m = map(int, pub["heure"].split(":"))
    creneau = datetime.fromisoformat(plan["date"]).replace(hour=h, minute=m, tzinfo=etat.maintenant().tzinfo)
    tags = pub.get("hashtags") or []
    file.append({"id": vid, "titre": pub.get("titre") or vid, "statut": "programmee", "creneau": creneau.isoformat(),
                 "legende": pub.get("legende", ""), "hashtags": " ".join(tags) if isinstance(tags, list) else tags,
                 "video_url": pub.get("video_url") or REL + f"{vid}_compresse.mp4",
                 "commentaire": pub.get("commentaire") or "Qu'est-ce qui t'a le plus parlé ? 🙏",
                 "format": "mara", "nouvelle_da": True, "prevision": 99})
    etat.ecrire("file.json", file)
    etat.journal(f"Nouvelle DA : vidéo {vid} prête, programmée à {pub['heure']} le {plan['date']}")
    return True


COMMENTAIRES = [
    "Si ce message t'a parlé, partage-le à quelqu'un qui en a besoin aujourd'hui 🙏",
    "Ta réponse en commentaire peut encourager quelqu'un qui passe par là 🙏",
    "Un message comme celui-ci chaque jour sur Jeune Chrétien : suis la Page pour ne rien manquer 🙏",
    "Envoie-le à un ami qui traverse une période difficile en ce moment 🙏",
    "Garde-le pour le relire ce soir, et partage-le si Jésus t'a parlé à travers 🙏",
]


def _commentaire(plan, pub):
    """Premier commentaire de la Page sous chaque publication (varie d'un créneau à l'autre)."""
    k = sum(map(ord, plan["date"] + pub["heure"]))
    return COMMENTAIRES[k % len(COMMENTAIRES)]


def _envoyer_photo(pub, plan, cfg):
    url = pub.get("image_url") or BRUT + f"contenus_jour/{plan['date']}/{pub['fichier']}"
    import base64
    from pathlib import Path
    local = Path(__file__).resolve().parent.parent / "contenus_jour" / plan["date"] / pub.get("fichier", "")
    if local.is_file():
        donnees = local.read_bytes()
    else:
        rep = requests.get(url, timeout=60)
        rep.raise_for_status()
        donnees = rep.content
    try:
        r = _poster_photo(pub, plan, cfg, url, donnees)
    except requests.exceptions.ReadTimeout:
        etat.journal(f"Carte {plan['date']} {pub['heure']} : Make l'a reçue mais a répondu lentement — considérée comme envoyée", "alerte")
        return
    if r.status_code >= 300:
        raise RuntimeError(f"Make a répondu {r.status_code} : {r.text[:200]}")


def _poster_photo(pub, plan, cfg, url, donnees):
    import base64
    from pathlib import Path
    return requests.post(etat.secret("MAKE_WEBHOOK_URL"), timeout=(15, 240), json={
        "type": "photo", "id": f"{plan['date']}_{pub['heure']}", "image_url": url,
        "nom_fichier": Path(pub.get("fichier") or "carte.jpg").name,
        "image_base64": base64.b64encode(donnees).decode(), "legende": _texte(pub),
        "facebook": True, "instagram": bool(pub.get("instagram", cfg.get("plateformes", {}).get("instagram", True))),
        "commentaire": (pub.get("commentaire") or _commentaire(plan, pub))
        if "cartes" in cfg.get("budget_make", {}).get("commentaire_like_sur", ["cartes"])
        or pub.get("heure") in cfg.get("budget_make", {}).get("commentaire_cartes_heures", []) else ""})


def publier(cfg):
    """Renvoie True si quelque chose a changé (à enregistrer)."""
    now = etat.maintenant()
    change = False
    envois = etat.lire("jour_envois.json", {})
    for jour in (now.date(), now.date() + timedelta(days=1)):
        plan = _plan(jour)
        if not plan or plan.get("statut") not in ("valide", "auto"):
            continue
        for pub in plan["publications"]:
            if pub["format"] == "video_mara":
                change |= _video_dans_la_file(plan, pub, cfg)
                continue
            if jour != now.date() or not cfg.get("make_photos") or pub.get("prive"):
                continue
            cle = f"{plan['date']} {pub['heure']}"
            if envois.get(cle, {}).get("etat") == "envoye":
                continue
            h, m = map(int, pub["heure"].split(":"))
            moment = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if now < moment:
                continue
            if now >= moment + timedelta(minutes=90):
                # Rattrapage (30/12) : un créneau du jour manqué n'est jamais perdu. Il part dès que possible,
                # mais jamais plus d'une publication par heure, pas après 22 h, et pas juste avant un autre créneau.
                faits = [datetime.fromisoformat(v["le"]) for v in envois.values() if v.get("etat") == "envoye" and v.get("le")]
                if now.hour >= 22 or (faits and now - max(faits) < timedelta(minutes=60)):
                    continue
                proche = False
                for autre in plan["publications"]:
                    ah, am = map(int, autre["heure"].split(":"))
                    if now <= now.replace(hour=ah, minute=am, second=0, microsecond=0) < now + timedelta(minutes=45):
                        proche = True
                if proche:
                    continue
            essais = envois.get(cle, {}).get("essais", 0)
            if essais >= 3:
                continue
            try:
                _envoyer_photo(pub, plan, cfg)
                envois[cle] = {"etat": "envoye", "le": now.isoformat(timespec="seconds")}
                etat.journal(f"Nouvelle DA : {pub['format']} de {pub['heure']} envoyé à Make (Facebook + Instagram)")
            except Exception as e:
                envois[cle] = {"etat": "echec", "essais": essais + 1, "erreur": str(e)[:200]}
                etat.journal(f"Nouvelle DA : envoi {pub['format']} {pub['heure']} impossible ({str(e)[:150]})",
                             "erreur" if essais >= 2 else "alerte")
            etat.ecrire("jour_envois.json", envois)
            change = True
    return change
