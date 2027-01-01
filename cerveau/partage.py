"""Agent partage : pour chaque Reel publié aujourd'hui, prépare un kit de partage dans les groupes
(un message différent par groupe + lien du Reel). Le partage lui-même reste un geste humain : Meta n'autorise
plus aucune application à publier dans les groupes, et un robot imitant l'utilisateur ferait bloquer son compte.
"""
import os

import requests

import etat
import llm

DEPOT = os.environ.get("GITHUB_REPOSITORY", "kadjiandy23-tech/jc-autopilote")


def notifier(item, kit, cfg):
    """Prévient l'utilisateur à chaque publication : un « ticket » GitHub (= e-mail + notification sur l'appli
    GitHub du téléphone), avec le lien de la vidéo et un message prêt à copier pour chaque groupe."""
    try:
        import push
        push.notifier(f"✅ Publiée : {item['titre']}"[:80],
                      "La vidéo vient de partir sur Facebook et Instagram. Touche ici pour la partager dans les groupes.",
                      "https://kadjiandy23-tech.github.io/jc-autopilote/#partager", tag=item["id"])
    except Exception as e:
        print("Notification impossible :", e)
    jeton = os.environ.get("GITHUB_TOKEN")
    if not jeton or not cfg.get("tickets_github", False):
        return  # 01/01/2027 : plus de tickets GitHub (e-mails) ; le kit est dans l'onglet Partager de JC Pilote
    qui = cfg.get("notification_github", "")
    lignes = [f"@{qui} une nouvelle vidéo vient d'être publiée sur Facebook, Instagram et TikTok.", "",
              f"**Lien de la vidéo :** {kit['lien']}", "",
              "**À partager dans les groupes** (un message différent par groupe, 15 à 20 min d'écart) :", ""]
    for k, p in enumerate(kit["partages"]):
        if k == 0:
            lignes += ["### ⚡ Tout de suite (5 groupes)", ""]
        elif k == 5:
            lignes += ["### ⏳ Plus tard dans la journée (15 à 20 min d'écart)", ""]
        lignes += [f"- **{p['groupe'] or 'Groupe au choix'}** :", f"  > {p['message']}", ""]
    lignes += ["_Ferme ce ticket quand les partages sont faits._"]
    h = {"Authorization": f"Bearer {jeton}", "Accept": "application/vnd.github+json"}
    r = requests.post(f"https://api.github.com/repos/{DEPOT}/issues", headers=h, timeout=30,
                      json={"title": f"📢 À partager : {item['titre']}", "body": "\n".join(lignes)})
    if r.status_code >= 300:
        etat.journal(f"Notification impossible pour {item['id']} : {r.status_code} {r.text[:200]}", "erreur")
        return
    kit["notification"] = r.json().get("html_url")
    # Les tickets de plus de 2 jours sont fermés d'eux-mêmes pour ne pas encombrer.
    vieux = requests.get(f"https://api.github.com/repos/{DEPOT}/issues", headers=h, timeout=30,
                         params={"state": "open", "per_page": 50}).json()
    limite = etat.maintenant().timestamp() - 2 * 86400
    from datetime import datetime
    for v in vieux if isinstance(vieux, list) else []:
        if v.get("title", "").startswith("📢") and \
                datetime.fromisoformat(v["created_at"].replace("Z", "+00:00")).timestamp() < limite:
            requests.patch(v["url"], headers=h, json={"state": "closed"}, timeout=30)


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
        try:
            notifier(item, kits[item["id"]], cfg)
        except Exception as err:
            etat.journal(f"Notification impossible pour {item['id']} : {str(err)[:200]}", "erreur")
    etat.ecrire("kits_partage.json", dict(list(kits.items())[-60:]))


if __name__ == "__main__":
    main()
