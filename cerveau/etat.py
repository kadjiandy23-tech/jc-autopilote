"""Mémoire du système : fichiers JSON dans donnees/, versionnés par GitHub (chaque changement = un commit du robot)."""
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

RACINE = Path(__file__).resolve().parent.parent
DONNEES = RACINE / "donnees"


def lire(nom, defaut=None):
    p = DONNEES / nom
    if not p.exists():
        return {} if defaut is None else defaut
    return json.loads(p.read_text(encoding="utf-8"))


def ecrire(nom, data):
    p = DONNEES / nom
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def config():
    return lire("config.json")


def maintenant():
    return datetime.now(ZoneInfo(config().get("fuseau", "Africa/Abidjan")))


def prochains_creneaux(jours=3):
    """Liste des créneaux futurs (datetime avec fuseau) sur `jours` jours."""
    cfg = config()
    tz = ZoneInfo(cfg.get("fuseau", "Africa/Abidjan"))
    now = datetime.now(tz)
    out = []
    for d in range(jours + 1):
        jour = (now + timedelta(days=d)).date()
        for hm in cfg["creneaux"]:
            h, m = map(int, hm.split(":"))
            t = datetime(jour.year, jour.month, jour.day, h, m, tzinfo=tz)
            if t > now:
                out.append(t)
    return out


def journal(message, niveau="info"):
    """Trace lisible sur le site (donnees/journal.json, 300 dernières lignes)."""
    j = lire("journal.json", [])
    if niveau in ("erreur", "alerte"):
        # Notification immédiate sur le téléphone, une seule fois par problème identique sur 6 h.
        limite = (maintenant() - timedelta(hours=6)).isoformat()
        if not any(x.get("message") == message and x.get("t", "") > limite for x in j):
            try:
                import push
                push.notifier("⚠️ Problème" if niveau == "erreur" else "⚠️ À surveiller", message,
                              "https://kadjiandy23-tech.github.io/jc-autopilote/#alertes")
            except Exception as e:
                print("Notification impossible :", e)
    j.append({"t": maintenant().isoformat(timespec="seconds"), "niveau": niveau, "message": message})
    ecrire("journal.json", j[-300:])
    print(f"[{niveau}] {message}", flush=True)


def secret(nom):
    v = os.environ.get(nom, "").strip()
    if not v:
        raise RuntimeError(f"Secret manquant : {nom} (à connecter depuis le site)")
    return v


def secret_facultatif(nom):
    return os.environ.get(nom, "").strip()


def notifier_court(titre, corps, url="https://kadjiandy23-tech.github.io/jc-autopilote/"):
    """Notification sur le téléphone seulement (sans ticket GitHub)."""
    try:
        import push
        push.notifier(titre, corps[:240], url)
    except Exception as e:
        print("Notification impossible :", e)


def notifier(titre, corps):
    """Prévient l'utilisateur : crée un ticket GitHub qui le mentionne (= e-mail + notification de l'appli GitHub
    sur son téléphone) et envoie la notification de l'appli. Renvoie le lien du ticket, ou None si impossible."""
    import requests
    try:
        import push
        push.notifier(titre, corps.replace("*", "")[:240])
    except Exception as e:
        print("Notification impossible :", e)
    jeton = os.environ.get("GITHUB_TOKEN")
    if not jeton or not config().get("tickets_github", False):
        return None  # 01/01/2027 : plus de tickets GitHub (ils envoyaient des e-mails), seulement l'appli JC Pilote
    depot = os.environ.get("GITHUB_REPOSITORY", "kadjiandy23-tech/jc-autopilote")
    qui = config().get("notification_github", "")
    r = requests.post(f"https://api.github.com/repos/{depot}/issues", timeout=30,
                      headers={"Authorization": f"Bearer {jeton}", "Accept": "application/vnd.github+json"},
                      json={"title": titre, "body": (f"@{qui} " if qui else "") + corps})
    return r.json().get("html_url") if r.status_code < 300 else None


# ---------------------------------------------------------------------------------------------------------------
# Enregistrement sûr sur GitHub (15/12). Plusieurs tâches (veille, production, analyse, tâche cloud) écrivent en
# même temps : sans fusion, la dernière qui enregistre pouvait écraser l'avancement des autres (ex. une vidéo déjà
# publiée revenue à « programmée » → publiée deux fois). Ici, file.json et journal.json sont FUSIONNÉS avec la
# version en ligne avant chaque enregistrement : pour chaque vidéo, l'état le plus avancé gagne toujours.
RANG = {"fiche": 1, "montee": 2, "programmee": 3, "echec_publication": 3, "publiee": 5, "echec": 6, "rejetee": 6}


def changer_statut(item, statut):
    """Tout changement d'état passe par ici : le numéro de version « v » permet à la fusion de savoir quelle copie
    est la plus récente (ex. une vidéo reprogrammée après un créneau manqué)."""
    item["statut"] = statut
    item["v"] = item.get("v", 0) + 1
    item["statut_le"] = maintenant().isoformat(timespec="seconds")


def _priorite(i):
    return (i.get("v", 0), RANG.get(i.get("statut"), 0))


def fusionner_file(locale, distante):
    # Clés ajoutées par d'autres tâches sans changer l'état (TikTok / stories par la tâche cloud) : toujours gardées.
    ajouts = ("tiktok", "tiktok_url", "stories", "algorithme")
    par_id = {i["id"]: dict(i) for i in distante}
    ordre = [i["id"] for i in distante]
    for i in locale:
        d = par_id.get(i["id"])
        if d is None:
            par_id[i["id"]] = dict(i); ordre.append(i["id"]); continue
        if d.get("statut") == "publiee" and i.get("statut") != "publiee":
            gagnant, perdant = d, i  # une vidéo publiée le reste, quoi qu'il arrive (jamais deux envois)
        elif _priorite(i) >= _priorite(d):
            gagnant, perdant = i, d
        else:
            gagnant, perdant = d, i
        g = dict(gagnant)
        for k in ajouts:
            if k in perdant and k not in g:
                g[k] = perdant[k]
        par_id[i["id"]] = g
    return [par_id[k] for k in ordre]


def fusionner_journal(locale, distante):
    vus, out = set(), []
    for x in sorted(locale + distante, key=lambda x: x.get("t", "")):
        cle = (x.get("t"), x.get("message"))
        if cle not in vus:
            vus.add(cle); out.append(x)
    return out[-300:]


def enregistrer(message=None):
    """Fusionne avec la version en ligne puis enregistre (3 essais). Sans effet hors de GitHub Actions."""
    if not os.environ.get("CI"):
        return True
    import subprocess
    run = lambda *c: subprocess.run(c, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=RACINE)
    if not run("git", "config", "user.email").stdout.strip():
        run("git", "config", "user.name", "jc-autopilote")
        run("git", "config", "user.email", "jc-autopilote@users.noreply.github.com")
    for essai in range(4):
        run("git", "fetch", "-q", "origin", "main")
        for nom, fusion in (("file.json", fusionner_file), ("journal.json", fusionner_journal)):
            r = run("git", "show", f"origin/main:donnees/{nom}")
            if r.returncode == 0:
                try:
                    ecrire(nom, fusion(lire(nom, []), json.loads(r.stdout)))
                except Exception as e:
                    print("Fusion impossible pour", nom, e)
        run("git", "add", "donnees", "contenus")
        if run("git", "diff", "--cached", "--quiet").returncode != 0:
            run("git", "commit", "-q", "-m", message or "Mise à jour de l'état")  # jamais de copie « sale » qui bloque la mise à jour
        if run("git", "pull", "-q", "--rebase", "-X", "theirs", "origin", "main").returncode != 0:
            run("git", "rebase", "--abort")  # conflit imprévu : on annule proprement et on refait un tour
        r = run("git", "push", "-q", "origin", "HEAD:main")
        if r.returncode == 0:
            return True
        print("Enregistrement GitHub refusé, nouvel essai :", r.stderr[-200:], flush=True)
        import time
        time.sleep(5 + 5 * essai)
    return False
