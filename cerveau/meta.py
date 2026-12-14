"""Accès officiel à Facebook et Instagram (Graph API de Meta).

Le jeton de Page (META_PAGE_TOKEN) est obtenu une fois par le bouton « Connecter Facebook » du site ; un jeton de
Page tiré d'un jeton utilisateur longue durée n'expire pas. Rien ici ne clique dans une interface.
"""
import os
import time

import requests

VERSION = os.environ.get("META_GRAPH_VERSION", "v22.0")
GRAPH = f"https://graph.facebook.com/{VERSION}"
RUPLOAD = f"https://rupload.facebook.com/video-upload/{VERSION}"


class MetaErreur(RuntimeError):
    pass


def _req(methode, url, **kw):
    r = requests.request(methode, url, timeout=120, **kw)
    try:
        data = r.json()
    except ValueError:
        data = {"texte": r.text[:500]}
    if r.status_code >= 400 or (isinstance(data, dict) and "error" in data):
        raise MetaErreur(f"{methode} {url.split('?')[0]} → {r.status_code} {data}")
    return data


def get(chemin, token, **params):
    return _req("GET", f"{GRAPH}/{chemin}", params={"access_token": token, **params})


def post(chemin, token, **params):
    return _req("POST", f"{GRAPH}/{chemin}", data={"access_token": token, **params})


# ---------- Comptes ----------

def pages_de_l_utilisateur(user_token):
    """Pages gérées + compte Instagram professionnel relié + jeton de chaque Page."""
    d = get("me/accounts", user_token, fields="id,name,access_token,instagram_business_account{id,username}")
    return d.get("data", [])


def jeton_longue_duree(app_id, app_secret, jeton_court):
    d = get("oauth/access_token", jeton_court, grant_type="fb_exchange_token", client_id=app_id,
            client_secret=app_secret, fb_exchange_token=jeton_court)
    return d["access_token"]


# ---------- Facebook : Reel ----------

def publier_reel_facebook(page_id, page_token, video_url, description, quand=None, playlist_id=None):
    """Publie (ou programme si `quand` = timestamp UNIX futur) un Reel sur la Page à partir d'une URL publique."""
    start = post(f"{page_id}/video_reels", page_token, upload_phase="start")
    video_id = start["video_id"]
    _req("POST", f"{RUPLOAD}/{video_id}",
         headers={"Authorization": f"OAuth {page_token}", "file_url": video_url})
    fin = {"upload_phase": "finish", "video_id": video_id, "description": description}
    if quand:
        fin.update(video_state="SCHEDULED", scheduled_publish_time=int(quand))
    else:
        fin.update(video_state="PUBLISHED")
    post(f"{page_id}/video_reels", page_token, **fin)
    if playlist_id:
        try:
            post(f"{playlist_id}/videos", page_token, video_id=video_id)
        except MetaErreur:
            pass  # la playlist est un bonus : un échec ici ne doit pas bloquer la publication
    return video_id


# ---------- Instagram : Reel ----------

def publier_reel_instagram(ig_id, page_token, video_url, legende, attente_max=900):
    """Instagram n'a pas de programmation par API : on publie au moment du créneau."""
    c = post(f"{ig_id}/media", page_token, media_type="REELS", video_url=video_url, caption=legende,
             share_to_feed="true")
    cid = c["id"]
    debut = time.time()
    while time.time() - debut < attente_max:
        st = get(cid, page_token, fields="status_code,status").get("status_code")
        if st == "FINISHED":
            return post(f"{ig_id}/media_publish", page_token, creation_id=cid)["id"]
        if st == "ERROR":
            raise MetaErreur(f"Instagram a refusé la vidéo : {get(cid, page_token, fields='status')}")
        time.sleep(15)
    raise MetaErreur("Instagram : traitement de la vidéo trop long")


# ---------- Statistiques ----------

def reels_recents(page_id, page_token, limite=50):
    d = get(f"{page_id}/video_reels", page_token, fields="id,description,created_time,permalink_url", limit=limite)
    return d.get("data", [])


def stats_reel_facebook(video_id, page_token):
    """Vues, temps de visionnage moyen, réactions, partages… (les noms disponibles varient selon Meta)."""
    try:
        d = get(f"{video_id}/video_insights", page_token)
    except MetaErreur:
        return {}
    return {m["name"]: (m.get("values") or [{}])[0].get("value") for m in d.get("data", [])}


def stats_media_instagram(media_id, page_token):
    try:
        d = get(f"{media_id}/insights", page_token, metric="views,reach,likes,comments,shares,saved")
    except MetaErreur:
        return {}
    return {m["name"]: (m.get("values") or [{}])[0].get("value") for m in d.get("data", [])}


def abonnes_page(page_id, page_token):
    return get(page_id, page_token, fields="followers_count,fan_count")
