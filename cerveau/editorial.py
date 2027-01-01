"""Cerveau éditorial de la nouvelle DA (décidée le 29/12/2026) : tourne chaque matin dans GitHub Actions, PC éteint.

Pour le jour J+1, il prépare les 4 publications de la grille :
  09 h  texte 1 (carte fond blanc, accroche tout en haut : « Savais-tu ? », « Écoute ça »…)
  12 h  photo de l'admin (brief : décor différent à chaque fois, légende à la 1re personne)
  15 h  texte 2 (actualité / atmosphère du moment ; citation exacte de Sanogo au plus 2 fois par semaine : pas ici)
  18 h  vidéo style MARA (texte de la voix + scènes) -> voix.yml, images.yml puis montage_mara.yml s'enchaînent seuls

Rien n'est publié ici : tout part dans contenus_jour/<date>/plan.json avec le statut « a_valider ».

Usage : python cerveau/editorial.py [AAAA-MM-JJ]
"""
import datetime as dt
import json
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cerveau"))
sys.path.insert(0, str(ROOT / "montage"))
import llm  # noqa: E402

HIST = ROOT / "donnees" / "editorial.json"
VERSETS = {k: {"texte": v["texte"] if isinstance(v, dict) else v}
           for k, v in json.loads((ROOT / "moteur" / "versets_verifies.json").read_text(encoding="utf-8")).items()}

ACCROCHES = ["Savais-tu ?", "Écoute ça", "Sois honnête", "Arrête de faire ça", "Petit rappel", "Question du jour",
             "Lis ça deux fois", "Dis-moi la vérité", "Personne ne te le dit", "À garder pour toi", "Vérité du jour",
             "Pense à ça ce soir"]
DECORS = ["terrasse de café à Cocody, fin d'après-midi", "bord de la lagune Ébrié au coucher du soleil",
          "rue animée du Plateau, immeubles derrière", "marché coloré d'Adjamé, en arrière-plan flou",
          "petite chambre simple, lumière de fenêtre le matin", "toit-terrasse d'immeuble, vue sur Abidjan",
          "plage de Grand-Bassam, ciel nuageux", "salle de sport de quartier, après l'entraînement",
          "bureau en open space, ordinateur portable", "bibliothèque universitaire, livres derrière",
          "arrêt de gbaka, lumière du matin", "jardin public avec palmiers", "cuisine d'appartement, tasse de café",
          "parking devant une église de quartier, sans foule", "pont HKB au loin, soirée"]
CATEGORIES = {0: "actualité", 1: "vécu caché des chrétiens", 2: "actualité", 3: "histoire biblique racontée pour aujourd'hui",
              4: "actualité", 5: "vécu caché des chrétiens", 6: "histoire biblique racontée pour aujourd'hui"}
INTERDITS = ["abonne", "délivrance", "miracle", "prophétie", "prophetie", "sorcellerie", "envoûtement", "garanti"]
STYLE_IMAGES = ("peinture à l'huile sombre et cinématographique, clair-obscur, lumière chaude dorée, tons bruns et ambrés, "
                "personnage : jeune homme noir ivoirien d'environ 25 ans, cheveux courts bouclés, barbe légère, t-shirt "
                "brun foncé, pantalon cargo ; décors d'Abidjan quand la scène est d'aujourd'hui ; aucun texte dans l'image")


def norm(s):
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"[^a-z0-9 ]", "", "".join(c for c in s if not unicodedata.combining(c))).split()


def veille():
    """Titres d'actualité récents (Google News, flux RSS public, sans clé)."""
    titres = []
    for q in ["Côte d'Ivoire", "Abidjan jeunes", "gospel Côte d'Ivoire", "chrétiens Afrique", "tendance réseaux sociaux Côte d'Ivoire"]:
        url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:3d") + "&hl=fr&gl=CI&ceid=CI:fr")
        try:
            xml = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read()
            for it in ET.fromstring(xml).iter("item"):
                t = (it.findtext("title") or "").strip()
                if t and t not in titres:
                    titres.append(t)
                if len(titres) >= 60:
                    break
        except Exception as e:  # la veille ne doit jamais bloquer la production
            print("veille", q, ":", str(e)[:120])
    return titres[:60]


def historique():
    return json.loads(HIST.read_text(encoding="utf-8")) if HIST.exists() else []


def regles():
    v = "\n".join(f"- {k} : « {x['texte']} »" for k, x in VERSETS.items())
    return f"""Tu es le directeur éditorial de la page Facebook « Jeune Chrétien » (Côte d'Ivoire, jeunes chrétiens 18-35 ans).
Règles OBLIGATOIRES :
- 100 % original, en français naturel et conversationnel (comme on parle à Abidjan, sans argot excessif), aucun mot anglais.
- Jésus au centre de chaque message, explicitement nommé.
- Aucune promesse de délivrance, de miracle, de prophétie ou de richesse. Pas de politique partisane.
- N'invente JAMAIS un événement, un chiffre ou une citation. Si tu parles d'actualité, appuie-toi uniquement sur les titres
  fournis ou sur des moments connus du calendrier (fêtes, rentrée, examens, fin de mois…), sans détail inventé.
- Versets : uniquement ceux-ci, mot pour mot (Louis Segond 1910), ou aucun verset :
{v}
- Jamais « abonne-toi », jamais d'appât à l'engagement (« tape amen », « partage sinon… »). Une vraie question est permise.
- Ne commence jamais une phrase courte par « Tu… » en début de vidéo ; pas d'exclamation d'un seul mot.
Réponds UNIQUEMENT en JSON valide."""


def demande(jour, titres, hist):
    recents = hist[-14:]
    deja = json.dumps([{k: h.get(k) for k in ("date", "sujet_video", "accroches", "decor", "themes")} for h in recents],
                      ensure_ascii=False)
    cat = CATEGORIES[jour.weekday()]
    acc_libres = [a for a in ACCROCHES if all(a not in h.get("accroches", []) for h in recents[-3:])]
    return f"""Date de publication : {jour:%A %d %B %Y} (Côte d'Ivoire).
Titres d'actualité des 3 derniers jours (à utiliser seulement s'ils sont pertinents et sans rien inventer) :
{chr(10).join('- ' + t for t in titres) or '- (aucun titre récupéré : utilise le calendrier et l’atmosphère de saison)'}

Déjà publié ces 14 derniers jours (NE RIEN répéter : ni sujet, ni angle, ni accroche, ni formule) :
{deja}

Prépare les 4 publications de ce jour, toutes sur des thèmes DIFFÉRENTS entre elles :
1. "texte_matin" : carte texte. Au moins un des deux textes réagit à l'actualité ou à l'atmosphère du moment.
2. "photo" : publication photo de l'administrateur (un jeune chrétien d'Abidjan). Légende à la PREMIÈRE PERSONNE (« je »),
   sincère, sur son regard de croyant sur la vie ou l'actualité ; aucun fait inventé sur sa vie (pas de « hier j'ai… »).
3. "texte_apres_midi" : carte texte, autre thème.
4. "video" : idée de vidéo courte style « exhortation » (le script sera écrit ensuite), catégorie : {cat}.

Accroches possibles pour le haut des cartes (en choisir 2 DIFFÉRENTES, de préférence parmi : {', '.join(acc_libres)}).

Format JSON exact :
{{"texte_matin": {{"surtitre": "...", "texte": "phrase forte, 12 à 30 mots", "sous_titre": "phrase courte en italique, 6 à 14 mots",
   "legende": "300 à 600 caractères, naturelle, aérée, 1 ou 2 emojis, finit par une vraie question", "hashtags": ["#jeunechretien", "..."], "theme": "..."}},
 "texte_apres_midi": {{même format}},
 "photo": {{"message": "idée en une phrase", "legende": "300 à 500 caractères, 1re personne", "hashtags": [...], "attitude": "pose et expression sur la photo", "tenue": "tenue jeune et simple", "theme": "..."}},
 "video": {{"sujet": "...", "titre": "...", "titre_ecran": "3 à 5 mots en majuscules", "legende": "max 30 caractères + 1 emoji",
   "hashtags": [...], "miniature": {{"haut": "2 à 4 mots MAJUSCULES", "bas": "4 à 7 mots"}},
   "angle": "l'angle original en 2 phrases, avec la vraie situation humaine de départ"}}}}"""


SQUELETTE = ["question à suspense qui accroche (pas en « Tu » court) + promesse de réponse",
             "affirmation forte et surprenante", "ce que la personne vit vraiment (situation concrète)",
             "ce qu'elle ressent ou ce qu'on lui fait croire", "ce qu'elle fait en cachette ou en public",
             "le basculement : la vérité", "premier conseil concret", "deuxième conseil concret",
             "troisième conseil concret, le plus fort", "Jésus nommé : ce qu'il fait pour elle",
             "verset de la liste mot pour mot introduit par « La Bible dit : », OU une phrase forte sur Jésus",
             "phrase qui résume tout", "conclusion apaisante et décision pour aujourd'hui (pas de fin abrupte)"]


def demande_video(jour, v):
    lignes = "\n".join(f"{i + 1:02d}. {x}" for i, x in enumerate(SQUELETTE))
    return f"""Écris le script de la vidéo du {jour:%d/%m/%Y}.
Sujet : {v.get("sujet")} / angle : {v.get("angle")}
EXACTEMENT 13 lignes, chacune de 10 à 18 mots (total 150 à 190 mots), dans cet ordre :
{lignes}
Ton : parlé, chaleureux, direct, comme un grand frère qui parle à un jeune d'Abidjan. Phrases simples à dire à voix haute.
Pour chaque ligne, "scene" décrit UNE image précise et différente qui illustre exactement ce qui est dit
(personnage, lieu, action, lumière), en français.
JSON exact : {{"lignes": [{{"voix": "...", "scene": "...", "jaune": ["1 ou 2 mots exacts de la ligne"]}}, ... 13 objets]}}"""


def controle(p):
    """Contrôles automatiques de la charte. Renvoie la liste des problèmes (vide = OK)."""
    pb = []
    tout = json.dumps(p, ensure_ascii=False).lower()
    pb += [f"mot interdit : {m}" for m in INTERDITS if m in tout]
    lignes = p["video"]["lignes"]
    mots = sum(len(x["voix"].split()) for x in lignes)
    if not 11 <= len(lignes) <= 15 or not 130 <= mots <= 210:
        pb.append(f"vidéo : {len(lignes)} lignes, {mots} mots")
    if "jésus" not in " ".join(x["voix"].lower() for x in lignes):
        pb.append("vidéo : Jésus n'est pas nommé")
    if re.match(r"tu\b", lignes[0]["voix"].strip().lower()) and len(lignes[0]["voix"].split()) < 8:
        pb.append("vidéo : commence par une phrase courte en « Tu »")
    for x in lignes:  # tout verset cité doit être mot pour mot dans la liste vérifiée
        if re.search(r"la bible (dit|déclare)|écrit\s*:", x["voix"].lower()):
            n = " ".join(norm(x["voix"]))
            if not any(" ".join(norm(v["texte"]))[:60] in n for v in VERSETS.values()):
                pb.append(f"verset non vérifié : {x['voix'][:80]}")
    for k in ("texte_matin", "texte_apres_midi"):
        if not 200 <= len(p[k]["legende"]) <= 700:
            pb.append(f"{k} : légende de {len(p[k]['legende'])} caractères")
    if "*" in tout:
        pb.append("astérisques interdits (pas de gras)")
    if not 200 <= len(p["photo"].get("legende", "")) <= 650:
        pb.append(f"photo : légende de {len(p['photo'].get('legende', ''))} caractères")
    if p["texte_matin"]["surtitre"] == p["texte_apres_midi"]["surtitre"]:
        pb.append("les deux cartes ont la même accroche")
    return pb


def cartes(p, dossier, jour):
    from cartes import main as dessiner  # montage/cartes.py
    lot = {"id": f"J{jour:%y%m%d}", "theme": "blanc", "style": "fond", "accent": "#c8101e", "cartes": []}
    for k in ("texte_matin", "texte_apres_midi"):
        c = p[k]
        lot["cartes"].append({"type": "question", "surtitre": c["surtitre"], "texte": c["texte"], "sous_titre": c["sous_titre"],
                              "formats": ["publication"], "legende": c["legende"], "hashtags": c["hashtags"]})
    f = dossier / "cartes.json"
    f.write_text(json.dumps(lot, ensure_ascii=False, indent=1), encoding="utf-8")
    dessiner(f, dossier)


def video(p, jour):
    v = p["video"]
    vid = f"JC-J{jour:%y%m%d}"
    (ROOT / "voix" / f"texte_{vid}.txt").write_text("\n".join(x["voix"].strip() for x in v["lignes"]) + "\n", encoding="utf-8")
    scenes = {"style": STYLE_IMAGES, "largeur": 720, "hauteur": 1280,
              "scenes": [{"nom": f"{i:02d}", "image": x["scene"], "graine": 11 + i} for i, x in enumerate(v["lignes"])]}
    (ROOT / "images" / f"scenes_{vid}.json").write_text(json.dumps(scenes, ensure_ascii=False, indent=1), encoding="utf-8")
    plans = []
    for i, x in enumerate(v["lignes"]):
        pl = {"voix": x["voix"].strip(), "images": [f"images/{vid}/{i:02d}.webp"],
              "jaune": [j for j in x.get("jaune", []) if j.lower() in x["voix"].lower()][:2]}
        if i in (1, len(v["lignes"]) // 2, len(v["lignes"]) - 3):
            pl["impact"] = True
        plans.append(pl)
    musique = json.loads((ROOT / "donnees" / "config.json").read_text(encoding="utf-8")).get("musique_mara") or {
        "url": "https://cdn.pixabay.com/audio/2026/08/16/audio_0d5da259e8.mp3",
        "titre": "Savanna Chants - LunarBoomMusic (Pixabay, licence Pixabay)", "niveau": 0.08, "baisse": 0.7}
    musique = dict(musique, debut=[20, 45, 60, 80][jour.toordinal() % 4])
    fiche = {"id": vid, "titre": v["titre"], "voix_fichier": f"voix/{vid}.wav", "legende": v["legende"],
             "hashtags": v["hashtags"], "theme": v["sujet"], "titre_ecran": v["titre_ecran"],
             "miniature": {"image": f"images/{vid}/00.webp", "haut": v["miniature"]["haut"], "bas": v["miniature"]["bas"]},
             "musique": musique, "plans": plans}
    (ROOT / "contenus_mara" / f"{vid}.json").write_text(json.dumps(fiche, ensure_ascii=False, indent=1), encoding="utf-8")
    return vid


CRENEAUX_EXTRA = ["07:00", "21:00", "10:30", "16:30"]


def besoin_extras(jour):
    """Cartes en plus de la grille pour atteindre le défi « publications » de la semaine (donnees/defis.json)."""
    f = ROOT / "donnees" / "defis.json"
    if not f.exists():
        return 0
    d = json.loads(f.read_text(encoding="utf-8"))
    t = d.get("taches", {}).get("publications") or {}
    obj = int(t.get("objectif") or 0)
    debut = dt.date.fromisoformat(d["semaine"])
    fin = debut + dt.timedelta(days=6)
    if not debut <= jour <= fin:  # nouvelle semaine pas encore relue : on reconduit l'objectif moyen
        return max(0, min(2, -(-obj // 7) - 3))
    lu = dt.datetime.fromisoformat(d["lu_le"].replace("Z", "+00:00"))
    prevues, j = 0, lu.date()
    while j < jour:
        fp = ROOT / "contenus_jour" / j.isoformat() / "plan.json"
        if fp.exists():
            for x in json.loads(fp.read_text(encoding="utf-8"))["publications"]:
                if x["format"] in ("texte", "photo_admin") and (j > lu.date() or x["heure"] > f"{lu:%H:%M}"):
                    prevues += 1
        j += dt.timedelta(days=1)
    reste = obj - int(t.get("fait") or 0) - prevues
    jours = (fin - jour).days + 1
    plafond = json.loads((ROOT / "donnees" / "config.json").read_text(encoding="utf-8")).get("budget_make", {}).get("extras_max_jour", 4)
    return max(0, min(plafond, -(-(reste + 1) // jours) - 3))  # +1 : marge si une publication échoue


def cartes_extra(n, p, jour, hist):
    """n cartes texte supplémentaires (rédigées par Claude dans redaction.json si présentes, sinon IA gratuite)."""
    ex = [c for c in p.get("cartes_extra", []) if c.get("texte")][:n]
    deja = [p[k]["theme"] for k in ("texte_matin", "photo", "texte_apres_midi")] + [p["video"]["sujet"]]
    for _ in range(3):
        if len(ex) >= n:
            break
        try:
            r = llm.lire_json(llm.demander(regles(), f"""Date : {jour:%A %d %B %Y}. Thèmes déjà pris ce jour-là : {deja}.
Déjà publié récemment : {json.dumps([h.get('themes') for h in hist[-7:]], ensure_ascii=False)}.
Écris {n - len(ex)} cartes texte supplémentaires, chacune sur un thème DIFFÉRENT de tout ce qui précède, utiles pour la vie
réelle d'un jeune chrétien (travail, argent, famille, solitude, études, couple, discipline, foi au quotidien), Jésus nommé.
JSON exact : {{"cartes": [{{"surtitre": "2 à 4 mots", "texte": "12 à 25 mots", "sous_titre": "6 à 12 mots",
"legende": "120 à 250 caractères, 1 emoji, finit par une vraie question", "hashtags": ["#jeunechretien", "..."], "theme": "..."}}]}}""",
                                           json_attendu=True))
            for c in r.get("cartes", []):
                txt = " ".join(str(c.get(k, "")) for k in ("surtitre", "texte", "sous_titre", "legende")).lower()
                if c.get("texte") and "jésus" in txt and not any(m in txt for m in INTERDITS):
                    ex.append(c)
        except Exception as e:
            print("cartes extra :", str(e)[:150])
    return ex[:n]


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--controle":  # utilisé par la tâche Claude du soir avant d'enregistrer
        pb = controle(json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")))
        print("\n".join(pb) if pb else "OK")
        raise SystemExit(1 if pb else 0)
    if len(sys.argv) > 1 and sys.argv[1] == "--veille":
        (ROOT / "donnees" / "veille_titres.json").write_text(json.dumps(
            {"date": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "titres": veille()},
            ensure_ascii=False, indent=1), encoding="utf-8")
        return
    jour = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else dt.date.today() + dt.timedelta(days=1)
    dossier = ROOT / "contenus_jour" / jour.isoformat()
    if (dossier / "plan.json").exists():
        print("déjà préparé :", jour)
        return
    dossier.mkdir(parents=True, exist_ok=True)
    titres = veille()
    hist = historique()
    print(len(titres), "titres d'actualité")
    p, pb = None, ["pas encore demandé"]
    redac = dossier / "redaction.json"
    if redac.exists():  # rédigé par Claude (tâche cloud du soir) : prioritaire sur les IA gratuites
        try:
            p = json.loads(redac.read_text(encoding="utf-8"))
            pb = controle(p)
            print("rédaction Claude :", pb or "OK")
        except Exception as e:
            p, pb = None, [f"rédaction illisible : {e}"]
    for essai in range(0 if not pb else 4):
        try:
            corr = f"\n\nCorrige ces problèmes de la version précédente : {pb}" if p else ""
            if not p or any(not x.startswith("vidéo") for x in pb):
                p = llm.lire_json(llm.demander(regles(), demande(jour, titres, hist) + corr, json_attendu=True))
            p["video"]["lignes"] = llm.lire_json(llm.demander(regles(), demande_video(jour, p["video"]) + corr,
                                                              json_attendu=True))["lignes"]
            pb = controle(p)
        except Exception as e:
            pb = [f"réponse illisible : {str(e)[:150]}"]
        print("essai", essai + 1, ":", pb or "OK")
        if not pb:
            break
    if pb:
        raise SystemExit(f"Contenus du {jour} refusés par les contrôles : {pb}")
    utilises = {h.get("decor") for h in hist[-len(DECORS) + 1:]}
    decor = next((d for d in DECORS[jour.toordinal() % len(DECORS):] + DECORS if d not in utilises), DECORS[0])
    p["photo"]["decor"] = p["photo"].get("decor") or decor
    for k in ("texte_matin", "texte_apres_midi", "photo", "video"):  # 5 hashtags maximum (charte)
        p[k]["hashtags"] = ([h for h in p[k].get("hashtags", []) if h.lower() != "#jeunechretien"])[:4]
        p[k]["hashtags"].insert(0, "#jeunechretien")
    cartes(p, dossier, jour)
    vid = video(p, jour)
    plan = {"date": jour.isoformat(), "statut": "auto", "veille": titres[:15], "publications": [
        {"heure": "09:00", "format": "texte", "fichier": f"J{jour:%y%m%d}_01_question_publication.png",
         "legende": p["texte_matin"]["legende"], "hashtags": p["texte_matin"]["hashtags"]},
        {"heure": "12:00", "format": "photo_admin", "prive": True, "brief": p["photo"], "etiquette_ia": True,
         "legende": p["photo"]["legende"], "hashtags": p["photo"]["hashtags"]},
        {"heure": "15:00", "format": "texte", "fichier": f"J{jour:%y%m%d}_02_question_publication.png",
         "legende": p["texte_apres_midi"]["legende"], "hashtags": p["texte_apres_midi"]["hashtags"]},
        {"heure": "18:00", "format": "video_mara", "id": vid, "titre": p["video"]["titre"], "legende": p["video"]["legende"],
         "hashtags": p["video"]["hashtags"]}]}
    n = besoin_extras(jour)
    creneaux = list(CRENEAUX_EXTRA)
    _cfg = json.loads((ROOT / "donnees" / "config.json").read_text(encoding="utf-8"))
    # photo de l'admin : seulement les jours prévus (0 = lundi), tant qu'il y a peu de portraits validés
    if not _cfg.get("photo_admin_active", True) or jour.weekday() not in _cfg.get("photo_admin_jours", range(7)):
        plan["publications"] = [x for x in plan["publications"] if x["format"] != "photo_admin"]
        creneaux.insert(0, "12:00")  # photo de l'admin en pause : une carte de plus à midi
        n += 1
    if n:
        ex = cartes_extra(n, p, jour, hist)
        if ex:
            from cartes import main as dessiner
            lot = {"id": f"X{jour:%y%m%d}", "theme": "blanc", "style": "fond", "accent": "#c8101e", "cartes": [
                {"type": "question", "surtitre": c["surtitre"], "texte": c["texte"], "sous_titre": c.get("sous_titre", ""),
                 "formats": ["publication"], "legende": c["legende"], "hashtags": c.get("hashtags", [])} for c in ex]}
            fx = dossier / "cartes_extra.json"
            fx.write_text(json.dumps(lot, ensure_ascii=False, indent=1), encoding="utf-8")
            dessiner(fx, dossier)
            for i, c in enumerate(ex):
                hs = [h for h in c.get("hashtags", []) if h.lower() != "#jeunechretien"][:3]
                plan["publications"].append({"heure": creneaux[i], "format": "texte", "defi": "publications",
                                             "fichier": f"X{jour:%y%m%d}_{i + 1:02d}_question_publication.png",
                                             "legende": c["legende"], "hashtags": ["#jeunechretien"] + hs, "instagram": creneaux[i] == "12:00"})
            plan["publications"].sort(key=lambda x: x["heure"])
            print(len(ex), "cartes en plus pour le défi de la semaine")
    (dossier / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    hist.append({"date": jour.isoformat(), "sujet_video": p["video"]["sujet"], "decor": decor,
                 "accroches": [p["texte_matin"]["surtitre"], p["texte_apres_midi"]["surtitre"]],
                 "themes": [p[k]["theme"] for k in ("texte_matin", "photo", "texte_apres_midi")]})
    HIST.write_text(json.dumps(hist[-60:], ensure_ascii=False, indent=1), encoding="utf-8")
    print("OK", jour, vid)
    # la voix est lancée par le workflow APRÈS l'enregistrement (sinon voix.yml ne verrait pas le texte)

if __name__ == "__main__":
    main()
