"""Notifications sur le téléphone (cloche 🔔 de l'appli JC Pilote).

L'appli envoie son « abonnement » (adresse de notification du téléphone) sur un canal ntfy.sh privé ; ce module
les récupère, les garde dans donnees/abonnes_push.json et envoie les notifications (Web Push, clé VAPID secrète).
"""
import json
import os
from pathlib import Path

import requests

import etat

PUSH = Path(__file__).resolve().parent.parent / "docs" / "push.json"
SERVICES = ("https://web.push.apple.com/", "https://fcm.googleapis.com/", "https://updates.push.services.mozilla.com/",
            "https://wns2-", "https://jmt17.google.com/")


def config():
    return json.loads(PUSH.read_text(encoding="utf-8")) if PUSH.exists() else {}


def recuperer_abonnes():
    """Ajoute les nouveaux téléphones abonnés (messages du canal ntfy, gardés 12 h). Envoie un essai à chacun."""
    canal = config().get("canal")
    if not canal:
        return []
    abonnes = etat.lire("abonnes_push.json", [])
    connus = {a["endpoint"] for a in abonnes}
    try:
        r = requests.get(f"https://ntfy.sh/{canal}/json", params={"poll": "1", "since": "all"}, timeout=30)
        lignes = [json.loads(l) for l in r.text.splitlines() if l.strip()]
    except Exception as e:
        print("ntfy indisponible :", e)
        return abonnes
    nouveaux = []
    for l in lignes:
        try:
            abo = json.loads(l.get("message") or "")
        except Exception:
            continue
        ep = abo.get("endpoint", "")
        if ep.startswith(SERVICES) and abo.get("keys", {}).get("p256dh") and ep not in connus:
            abonnes.append(abo)
            connus.add(ep)
            nouveaux.append(abo)
    if nouveaux:
        etat.ecrire("abonnes_push.json", abonnes)
        for abo in nouveaux:
            _envoyer(abo, {"titre": "🔔 Notifications activées",
                           "corps": "Tu seras prévenu à chaque publication, erreur ou action à faire."})
        etat.journal(f"Notifications : {len(nouveaux)} téléphone(s) abonné(s)")
    return abonnes


def _envoyer(abo, donnees):
    from pywebpush import webpush
    webpush(subscription_info=abo, data=json.dumps(donnees, ensure_ascii=False),
            vapid_private_key=os.environ["VAPID_PRIVATE"],
            vapid_claims={"sub": "https://kadjiandy23-tech.github.io/jc-autopilote/"}, ttl=86400)


def notifier(titre, corps="", url="https://kadjiandy23-tech.github.io/jc-autopilote/", tag=None):
    """Envoie une notification à tous les téléphones abonnés. Ne fait jamais échouer la tâche appelante."""
    if not os.environ.get("VAPID_PRIVATE"):
        return 0
    try:
        abonnes = recuperer_abonnes()
    except Exception as e:
        print("Abonnés illisibles :", e)
        abonnes = etat.lire("abonnes_push.json", [])
    gardes, ok = [], 0
    for abo in abonnes:
        try:
            _envoyer(abo, {"titre": titre[:80], "corps": corps[:240], "url": url, "tag": tag})
            gardes.append(abo)
            ok += 1
        except Exception as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            if code not in (404, 410):  # 404/410 = téléphone désabonné : on l'oublie
                gardes.append(abo)
            print("Notification non envoyée :", str(e)[:200])
    if len(gardes) != len(abonnes):
        etat.ecrire("abonnes_push.json", gardes)
    return ok
