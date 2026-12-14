"""Agent publication — tourne toutes les heures.

1. Attribue chaque vidéo montée (statut « montee ») au prochain créneau libre (config : 08/10/12/14 h, heure d'Abidjan).
2. Quand l'heure d'un créneau est arrivée (et au plus 90 min après), envoie la vidéo au scénario Make
   « jc-autopilote publication » (secret MAKE_WEBHOOK_URL), qui publie le Reel sur la Page Facebook puis sur
   Instagram, et poste le premier commentaire de la Page sous chaque vidéo avec les comptes connectés dans Make. Aucune clé Meta n'est nécessaire ici.
Une vidéo n'est envoyée qu'une seule fois ; toute erreur est notée dans le journal.
"""
from datetime import datetime

import requests

import etat


def legende(item, cfg):
    return f"{item['legende']} {cfg['legende']['appel']} {item['hashtags']}".strip()


def attribuer_creneaux(file, cfg):
    pris = {i["creneau"] for i in file if i.get("creneau")}
    libres = [c for c in etat.prochains_creneaux(cfg.get("stock_cible_jours", 3)) if c.isoformat() not in pris]
    for item in sorted((i for i in file if i["statut"] == "montee" and not i.get("creneau")), key=lambda i: i["id"]):
        if not libres:
            break
        c = libres.pop(0)
        item["creneau"] = c.isoformat()
        item["statut"] = "programmee"
        etat.journal(f"{item['id']} « {item['titre']} » → créneau {c:%d/%m %Hh%M}")


def envoyer_a_make(item, cfg):
    r = requests.post(etat.secret("MAKE_WEBHOOK_URL"), timeout=60, json={
        "id": item["id"], "titre": item["titre"], "video_url": item["video_url"],
        "legende": legende(item, cfg),
        "commentaire": item.get("commentaire") or f"Quelle phrase t'a le plus touché ? 🙏 {cfg['legende']['appel']}",
        "facebook": bool(cfg["plateformes"].get("facebook")), "instagram": bool(cfg["plateformes"].get("instagram")),
    })
    if r.status_code >= 300:
        raise RuntimeError(f"Make a répondu {r.status_code} : {r.text[:200]}")


def main():
    cfg = etat.config()
    if cfg.get("pause"):
        print("Pause activée : aucune publication.")
        return
    file = etat.lire("file.json", [])
    attribuer_creneaux(file, cfg)
    now = etat.maintenant()
    for item in file:
        if item["statut"] != "programmee" or not item.get("creneau"):
            continue
        retard = (now - datetime.fromisoformat(item["creneau"])).total_seconds()
        if retard < 0:
            continue
        if retard > 90 * 60:
            item["statut"] = "montee"  # créneau manqué : la vidéo est reprogrammée au prochain créneau libre
            item.pop("creneau", None)
            etat.journal(f"{item['id']} : créneau manqué, reprogrammé", "alerte")
            continue
        try:
            envoyer_a_make(item, cfg)
            item["statut"] = "publiee"
            item["envoye_le"] = now.isoformat(timespec="seconds")
            etat.journal(f"{item['id']} « {item['titre']} » envoyé à Make pour publication Facebook + Instagram")
        except Exception as e:
            item["erreur_publication"] = str(e)[:300]
            etat.journal(f"{item['id']} : envoi à Make impossible ({e})", "erreur")
    etat.ecrire("file.json", file)


if __name__ == "__main__":
    main()
