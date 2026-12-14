"""Agent partage : pour chaque Reel publié aujourd'hui, prépare un kit de partage dans les groupes
(un message différent par groupe + lien du Reel). Le partage lui-même reste un geste humain : Meta n'autorise
plus aucune application à publier dans les groupes, et un robot imitant l'utilisateur ferait bloquer son compte.
"""
import etat
import llm


def main():
    cfg = etat.config()
    groupes = cfg.get("groupes_partage", [])
    file = etat.lire("file.json", [])
    kits = etat.lire("kits_partage.json", {})
    aujourd_hui = etat.maintenant().date().isoformat()
    for item in file:
        if item["statut"] != "publiee" or item["id"] in kits or not (item.get("creneau") or "").startswith(aujourd_hui):
            continue
        nb = max(len(groupes), 10)
        try:
            messages = llm.demander_json(
                "Tu écris des messages courts et chaleureux pour partager une vidéo chrétienne dans des groupes "
                "Facebook. Jamais d'appât à l'engagement (« tape amen », « partage sinon… »).",
                f"Vidéo : « {item['titre']} » — {item['legende']}\nÉcris {nb} messages tous différents "
                "(1 à 2 phrases, tutoiement, une question qui donne envie de regarder). "
                "Format : {\"messages\": [\"...\"]}").get("messages", [])
        except Exception:
            messages = [item["legende"]] * nb
        lien = (f"https://www.facebook.com/reel/{item['fb_video_id']}" if item.get("fb_video_id")
                else "https://www.facebook.com/profile.php?id=61573213146140&sk=reels_tab")
        kits[item["id"]] = {"titre": item["titre"], "lien": lien, "date": aujourd_hui,
                            "partages": [{"groupe": (groupes[i]["nom"] if i < len(groupes) else ""),
                                          "url_groupe": (groupes[i].get("url", "") if i < len(groupes) else ""),
                                          "message": m, "fait": False} for i, m in enumerate(messages[:nb])]}
    etat.ecrire("kits_partage.json", dict(list(kits.items())[-60:]))


if __name__ == "__main__":
    main()
