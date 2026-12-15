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
    if not jeton:
        return None
    depot = os.environ.get("GITHUB_REPOSITORY", "kadjiandy23-tech/jc-autopilote")
    qui = config().get("notification_github", "")
    r = requests.post(f"https://api.github.com/repos/{depot}/issues", timeout=30,
                      headers={"Authorization": f"Bearer {jeton}", "Accept": "application/vnd.github+json"},
                      json={"title": titre, "body": (f"@{qui} " if qui else "") + corps})
    return r.json().get("html_url") if r.status_code < 300 else None
