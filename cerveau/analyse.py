"""Agent analyse (1×/jour) : lit les statistiques réelles de chaque Reel publié, suit les abonnés, et en tire des
leçons (donnees/lecons.json) que le cerveau éditorial utilise dès le lendemain. Le dimanche : rapport hebdomadaire.
"""
import json
import statistics

import etat
import llm
import meta


def main():
    cfg = etat.config()
    try:
        token = etat.secret("META_PAGE_TOKEN")
    except RuntimeError:
        print("Pas d'accès direct aux statistiques Meta : analyse limitée.")
        return
    page_id, ig_id = cfg["page"]["facebook_page_id"], cfg["page"]["instagram_id"]
    file = etat.lire("file.json", [])
    stats = etat.lire("stats.json", {"reels": {}, "abonnes": []})

    for item in file:
        if item["statut"] != "publiee":
            continue
        s = stats["reels"].setdefault(item["id"], {"titre": item["titre"], "theme": item["hashtags"].split("#")[-1],
                                                   "legende": item["legende"], "creneau": item.get("creneau")})
        if item.get("fb_video_id"):
            s["facebook"] = meta.stats_reel_facebook(item["fb_video_id"], token)
        if item.get("ig_media_id"):
            s["instagram"] = meta.stats_media_instagram(item["ig_media_id"], token)

    try:
        a = meta.abonnes_page(page_id, token)
        stats["abonnes"].append({"date": etat.maintenant().date().isoformat(), **a})
        stats["abonnes"] = stats["abonnes"][-400:]
    except meta.MetaErreur as e:
        etat.journal(f"Abonnés illisibles : {e}", "erreur")
    etat.ecrire("stats.json", stats)

    def vues(s):
        fb = s.get("facebook") or {}
        return fb.get("fb_reels_total_plays") or fb.get("blue_reels_play_count") or fb.get("total_video_views") or 0

    par_theme = {}
    for s in stats["reels"].values():
        par_theme.setdefault(s["theme"], []).append(vues(s))
    resume = {t: {"reels": len(v), "vues_moyennes": round(statistics.mean(v))} for t, v in par_theme.items() if v}
    top = sorted(stats["reels"].values(), key=vues, reverse=True)
    lecons = {"themes": resume,
              "meilleurs": [{"titre": s["titre"], "legende": s["legende"], "vues": vues(s)} for s in top[:5]],
              "moins_bons": [{"titre": s["titre"], "legende": s["legende"], "vues": vues(s)} for s in top[-5:]]}
    try:
        lecons["conseils"] = llm.demander_json(
            "Tu analyses les performances des Reels d'une Page chrétienne pour guider le choix des prochains extraits.",
            f"Données : {json.dumps(lecons, ensure_ascii=False)}\nDonne 5 conseils concrets (thèmes à privilégier, "
            "type d'accroche, longueur) sous la forme {\"conseils\": [\"...\"]}.").get("conseils", [])
    except Exception as err:
        etat.journal(f"Analyse IA indisponible : {err}", "alerte")
    etat.ecrire("lecons.json", lecons)
    etat.journal(f"Analyse du jour : {len(stats['reels'])} Reels suivis")

    if etat.maintenant().weekday() == 6:
        rapport_hebdo(stats, lecons)


def rapport_hebdo(stats, lecons):
    rapports = etat.lire("rapports.json", [])
    ab = stats["abonnes"]
    gain = (ab[-1].get("followers_count", 0) - ab[-8].get("followers_count", 0)) if len(ab) >= 8 else None
    rapports.append({"semaine": etat.maintenant().date().isoformat(), "abonnes_gagnes_7j": gain,
                     "meilleurs": lecons.get("meilleurs", [])[:3], "conseils": lecons.get("conseils", [])})
    etat.ecrire("rapports.json", rapports[-60:])
    etat.journal("Rapport hebdomadaire écrit")


if __name__ == "__main__":
    main()
