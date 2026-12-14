"""Agent publication — tourne toutes les heures.

1. Attribue chaque vidéo montée (statut « montee ») au prochain créneau libre (08/12/16/20 h, heure d'Abidjan).
2. Facebook : programme le Reel tout de suite chez Meta (Meta le publiera même si ce système tombe en panne).
3. Instagram : pas de programmation possible par API → publie quand l'heure du créneau est arrivée.
Toute erreur est notée dans le journal et la vidéo est marquée, jamais ignorée en silence.
"""
from datetime import datetime

import etat
import meta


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
        etat.journal(f"{item['id']} « {item['titre']} » → créneau {c:%d/%m %Hh%M}")


def main():
    cfg = etat.config()
    if cfg.get("pause"):
        etat.journal("Pause activée depuis le site : aucune publication.")
        return
    file = etat.lire("file.json", [])
    attribuer_creneaux(file, cfg)
    page_id, ig_id = cfg["page"]["facebook_page_id"], cfg["page"]["instagram_id"]
    token = etat.secret("META_PAGE_TOKEN")
    now = etat.maintenant()

    for item in file:
        if not item.get("creneau") or item["statut"] in ("publiee", "echec"):
            continue
        c = datetime.fromisoformat(item["creneau"])
        texte = legende(item, cfg)

        if cfg["plateformes"].get("facebook") and not item.get("fb_video_id") and (c - now).total_seconds() > 15 * 60:
            try:
                item["fb_video_id"] = meta.publier_reel_facebook(page_id, token, item["video_url"], texte,
                                                                 quand=c.timestamp(),
                                                                 playlist_id=cfg["page"].get("playlist_facebook_id"))
                etat.journal(f"{item['id']} programmé sur Facebook pour {c:%d/%m %Hh%M}")
            except meta.MetaErreur as e:
                item["erreur_fb"] = str(e)[:400]
                etat.journal(f"{item['id']} Facebook : {e}", "erreur")

        if cfg["plateformes"].get("instagram") and ig_id and not item.get("ig_media_id"):
            retard = (now - c).total_seconds()
            if 0 <= retard <= 90 * 60:
                try:
                    item["ig_media_id"] = meta.publier_reel_instagram(ig_id, token, item["video_url"], texte)
                    etat.journal(f"{item['id']} publié sur Instagram")
                except meta.MetaErreur as e:
                    item["erreur_ig"] = str(e)[:400]
                    etat.journal(f"{item['id']} Instagram : {e}", "erreur")

        ig_fini = (not cfg["plateformes"].get("instagram") or not ig_id or item.get("ig_media_id")
                   or (now - c).total_seconds() > 90 * 60)
        if now >= c and ig_fini and (item.get("fb_video_id") or not cfg["plateformes"].get("facebook")):
            item["statut"] = "publiee"
        elif item.get("fb_video_id"):
            item["statut"] = "programmee"

    etat.ecrire("file.json", file)


if __name__ == "__main__":
    main()
