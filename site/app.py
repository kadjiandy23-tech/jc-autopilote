"""Site « Jeune Chrétien — Autopilote » (Render, offre gratuite).

Le site ne fait aucun travail lourd : il affiche l'état (lu dans le dépôt GitHub), connecte les comptes Meta
et envoie les ordres (pause, lancer une production) au dépôt. Le travail est fait par GitHub Actions.

Variables d'environnement (Render) : SITE_MOT_DE_PASSE, SECRET_KEY, BASE_URL, GITHUB_REPO (« compte/depot »),
GITHUB_TOKEN (jeton à droits contents/secrets/actions sur ce seul dépôt), META_APP_ID, META_APP_SECRET.
"""
import base64
import functools
import json
import os
import secrets as sec
from urllib.parse import urlencode

import requests
from flask import Flask, redirect, render_template, request, session, url_for
from nacl import encoding, public

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", sec.token_hex(16))
REPO = os.environ.get("GITHUB_REPO", "")
_EN_ATTENTE = {}
GH = "https://api.github.com"
GRAPH = "https://graph.facebook.com/v22.0"
PERMISSIONS = ",".join([
    "pages_show_list", "pages_read_engagement", "pages_manage_posts", "pages_manage_engagement",
    "read_insights", "publish_video", "business_management",
    "instagram_basic", "instagram_content_publish", "instagram_manage_insights", "instagram_manage_comments",
])


def gh(methode, chemin, **kw):
    r = requests.request(methode, f"{GH}{chemin}", timeout=30, headers={
        "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"}, **kw)
    r.raise_for_status()
    return r.json() if r.text else {}


def lire(nom, defaut):
    """Lit un fichier de donnees/ dans le dépôt (toujours la dernière version)."""
    try:
        d = gh("GET", f"/repos/{REPO}/contents/donnees/{nom}")
        return json.loads(base64.b64decode(d["content"]).decode("utf-8")), d["sha"]
    except requests.HTTPError:
        return defaut, None


def ecrire(nom, data, message):
    _, sha = lire(nom, None)
    corps = {"message": message, "content": base64.b64encode(
        json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")).decode()}
    if sha:
        corps["sha"] = sha
    gh("PUT", f"/repos/{REPO}/contents/donnees/{nom}", json=corps)


def enregistrer_secret(nom, valeur):
    cle = gh("GET", f"/repos/{REPO}/actions/secrets/public-key")
    boite = public.SealedBox(public.PublicKey(cle["key"].encode(), encoding.Base64Encoder()))
    chiffre = base64.b64encode(boite.encrypt(valeur.encode())).decode()
    gh("PUT", f"/repos/{REPO}/actions/secrets/{nom}", json={"encrypted_value": chiffre, "key_id": cle["key_id"]})


def connecte(f):
    @functools.wraps(f)
    def g(*a, **kw):
        if not session.get("ok"):
            return redirect(url_for("entree"))
        return f(*a, **kw)
    return g


@app.route("/entree", methods=["GET", "POST"])
def entree():
    erreur = ""
    if request.method == "POST":
        attendu = os.environ.get("SITE_MOT_DE_PASSE", "")
        if len(attendu) >= 8 and sec.compare_digest(request.form.get("mdp", ""), attendu):
            session["ok"] = True
            return redirect(url_for("accueil"))
        erreur = "Mot de passe incorrect"
    return render_template("entree.html", erreur=erreur)


@app.route("/")
@connecte
def accueil():
    cfg, _ = lire("config.json", {})
    file, _ = lire("file.json", [])
    journal, _ = lire("journal.json", [])
    lecons, _ = lire("lecons.json", {})
    stats, _ = lire("stats.json", {"reels": {}, "abonnes": []})
    kits, _ = lire("kits_partage.json", {})
    rapports, _ = lire("rapports.json", [])
    a_venir = sorted([i for i in file if i["statut"] in ("montee", "programmee") and i.get("creneau")],
                     key=lambda i: i["creneau"])
    return render_template("accueil.html", cfg=cfg, a_venir=a_venir, file=file, journal=journal[-40:][::-1],
                           lecons=lecons, stats=stats, kits=list(kits.items())[-8:][::-1],
                           rapport=(rapports[-1] if rapports else None),
                           stock={s: sum(1 for i in file if i["statut"] == s)
                                  for s in ("fiche", "montee", "programmee", "publiee", "echec")})


@app.post("/pause")
@connecte
def pause():
    cfg, _ = lire("config.json", {})
    cfg["pause"] = not cfg.get("pause")
    ecrire("config.json", cfg, "Pause activée depuis le site" if cfg["pause"] else "Pause levée depuis le site")
    return redirect(url_for("accueil"))


@app.post("/lancer/<tache>")
@connecte
def lancer(tache):
    if tache in ("production", "publication", "analyse"):
        gh("POST", f"/repos/{REPO}/actions/workflows/{tache}.yml/dispatches", json={"ref": "main"})
    return redirect(url_for("accueil"))


@app.post("/kit/<ident>/<int:n>")
@connecte
def kit_fait(ident, n):
    kits, _ = lire("kits_partage.json", {})
    if ident in kits and n < len(kits[ident]["partages"]):
        kits[ident]["partages"][n]["fait"] = True
        ecrire("kits_partage.json", kits, f"Partage groupe fait ({ident})")
    return redirect(url_for("accueil") + "#partage")


# ---------- Connexion Facebook / Instagram ----------

@app.route("/connecter")
@connecte
def connecter():
    session["etat_oauth"] = sec.token_urlsafe(16)
    q = urlencode({"client_id": os.environ["META_APP_ID"], "redirect_uri": f"{os.environ['BASE_URL']}/retour",
                   "state": session["etat_oauth"], "scope": PERMISSIONS, "response_type": "code"})
    return redirect(f"https://www.facebook.com/v22.0/dialog/oauth?{q}")


@app.route("/retour")
@connecte
def retour():
    if request.args.get("state") != session.get("etat_oauth"):
        return "Connexion refusée (état invalide).", 400
    app_id, app_secret = os.environ["META_APP_ID"], os.environ["META_APP_SECRET"]
    court = requests.get(f"{GRAPH}/oauth/access_token", timeout=30, params={
        "client_id": app_id, "client_secret": app_secret, "code": request.args["code"],
        "redirect_uri": f"{os.environ['BASE_URL']}/retour"}).json()["access_token"]
    long_ = requests.get(f"{GRAPH}/oauth/access_token", timeout=30, params={
        "grant_type": "fb_exchange_token", "client_id": app_id, "client_secret": app_secret,
        "fb_exchange_token": court}).json()["access_token"]
    pages = requests.get(f"{GRAPH}/me/accounts", timeout=30, params={
        "access_token": long_, "fields": "id,name,access_token,instagram_business_account{id,username}"}).json()
    pages_trouvees = [{"id": p["id"], "nom": p["name"], "jeton": p["access_token"],
                         "ig": (p.get("instagram_business_account") or {}).get("id", ""),
                         "ig_nom": (p.get("instagram_business_account") or {}).get("username", "")}
                        for p in pages.get("data", [])]
    # Les jetons restent sur le serveur (jamais dans le cookie du navigateur).
    cle = sec.token_urlsafe(16)
    _EN_ATTENTE[cle] = pages_trouvees
    session["attente"] = cle
    return render_template("choisir_page.html", pages=pages_trouvees)


@app.post("/choisir/<page_id>")
@connecte
def choisir(page_id):
    p = next(p for p in _EN_ATTENTE.get(session.get("attente"), []) if p["id"] == page_id)
    enregistrer_secret("META_PAGE_TOKEN", p["jeton"])
    cfg, _ = lire("config.json", {})
    cfg["page"].update(nom=p["nom"], facebook_page_id=p["id"], instagram_id=p["ig"])
    ecrire("config.json", cfg, f"Page connectée : {p['nom']}")
    _EN_ATTENTE.pop(session.pop("attente", None), None)
    return redirect(url_for("accueil"))


@app.route("/sante")
def sante():
    return "ok"
